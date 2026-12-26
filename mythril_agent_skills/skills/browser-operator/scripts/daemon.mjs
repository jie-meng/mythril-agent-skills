#!/usr/bin/env node
// browser-operator daemon — holds ONE Playwright connection to a browser and
// serves the CLI's commands over a token-protected localhost socket.
//
// Why a daemon: a browser attached through Chrome's remote-debugging switch
// (chrome://inspect/#remote-debugging) asks the user to click "Allow" for
// every new connection, and console/page errors are only collected while a
// connection stays open. So `browser.mjs start` spawns this process once; it
// connects (attach) or launches (launch), writes the session file and then
// runs every command against the same live connection until `stop`, the idle
// timeout, or the browser going away.
//
// Started only by browser.mjs: `node daemon.mjs '<config json>'`.

import { createServer, connect as netConnect } from "node:net";
import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { isAbsolute, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

import {
  BROWSERS,
  CliError,
  EXIT,
  chooseMatch,
  cleanText,
  diffLines,
  executableCandidates,
  findTab,
  formatCandidates,
  formatDiff,
  formatElement,
  formatLines,
  formatTabs,
  hiddenFooter,
  inspectUrl,
  isNewPage,
  lookupDevice,
  matchNodes,
  normalizeRef,
  parseArgs,
  parseAriaSnapshot,
  parseBox,
  parseCdpTarget,
  parseDevToolsActivePort,
  parseXY,
  pickActiveTab,
  playwrightSearchDirs,
  profileDir,
  renderListing,
  runtimeDir,
  sanitizeShotName,
  shortUrl,
  skillCacheDir,
  stripHash,
  sliceText,
  stampName,
  summarizeError,
  truncate,
  userDataDir,
  walk,
} from "./lib.mjs";

const config = JSON.parse(process.argv[2] ?? "{}");
const CACHE = skillCacheDir();
const SESSION_PATH = config.sessionPath ?? join(CACHE, "session.json");
const ERROR_PATH = config.errorPath ?? join(CACHE, "start-error.json");
const ACTION_TIMEOUT = 8000;

const state = {
  pw: null,
  browser: null,
  contexts: [],
  persistent: null, // launchPersistentContext result
  mode: config.mode,
  browserKey: config.browserKey,
  via: "",
  device: null,
  deviceName: config.device || null,
  current: null,
  previous: null, // working tab before the current one (restored on close-tab)
  last: null, // { page, url, lines: string[] }
  ownPages: new WeakSet(), // tabs this session opened (safe to close)
  instrumented: new WeakSet(),
  logs: new WeakMap(),
  pwCache: new Map(), // `${url}#${ref}` → isPassword
  dialog: null,
  dialogWaiters: new Set(),
  shotsDir: "",
  shotCount: 0,
  idleTimer: null,
  stopping: false,
  ambiguousTabs: null,
  tabNote: "",
  attachedAt: 0,
};

function log(...parts) {
  process.stdout.write(`[${new Date().toISOString()}] ${parts.join(" ")}\n`);
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function withTimeout(promise, ms, fallback = null) {
  return Promise.race([promise, sleep(ms).then(() => fallback)]).catch(() => fallback);
}

// ---------------------------------------------------------------------------
// Startup
// ---------------------------------------------------------------------------

function loadPlaywright() {
  for (const dir of playwrightSearchDirs()) {
    try {
      return createRequire(join(dir, "package.json"))("playwright");
    } catch {
      // try the next directory
    }
  }
  throw new CliError(
    `SETUP NEEDED (playwright): playwright is not installed in ${runtimeDir()}.\n` +
      "Run: node SKILL_PATH/scripts/browser.mjs setup",
    EXIT.SETUP,
  );
}

function portOpen(port, host = "127.0.0.1", ms = 1500) {
  return new Promise((res) => {
    const s = netConnect(port, host);
    const done = (v) => {
      s.destroy();
      res(v);
    };
    s.once("connect", () => done(true));
    s.once("error", () => done(false));
    setTimeout(() => done(false), ms);
  });
}

async function httpVersion(base) {
  try {
    const r = await fetch(`${base}/json/version`, { signal: AbortSignal.timeout(3000) });
    if (!r.ok) return { status: r.status };
    return { status: r.status, json: await r.json() };
  } catch {
    return { status: 0 };
  }
}

function remoteDebuggingOff(key, detail) {
  const b = BROWSERS[key];
  const url = inspectUrl(key);
  return new CliError(
    `SETUP NEEDED (remote-debugging): ${b.label} is not accepting remote debugging connections` +
      `${detail ? ` (${detail})` : ""}.\n` +
      `Ask the user to open ${b.label}, go to ${url} , turn on remote debugging ` +
      "(needs version 144 or later), then run the same start command again.\n" +
      "Older browsers: start a separate instance with --remote-debugging-port=9222 " +
      "--user-data-dir=<a non-default dir>, then add `--cdp 9222` to the start command.",
    EXIT.SETUP,
  );
}

/** Resolve the CDP endpoint to connect to. Order: --cdp, the browser's
 * DevToolsActivePort file, then a probe of the default port 9222. */
async function resolveAttachEndpoint(key) {
  const fromPort = async (host, port, via) => {
    const base = `http://${host}:${port}`;
    const v = await httpVersion(base);
    if (v.status === 200) return { url: base, via: `${via} (port ${port}, HTTP)` };
    // Chrome's remote-debugging switch serves no /json endpoints; the
    // browser websocket answers on /devtools/browser.
    return { url: `ws://${host}:${port}/devtools/browser`, via: `${via} (port ${port})` };
  };

  if (config.cdp) {
    const t = parseCdpTarget(config.cdp);
    if (t.kind === "ws") return { url: t.url, via: "--cdp websocket" };
    if (t.kind === "port") {
      if (!(await portOpen(t.port))) throw remoteDebuggingOff(key, `nothing listens on port ${t.port}`);
      return fromPort("127.0.0.1", t.port, "--cdp");
    }
    const u = new URL(t.url);
    const v = await httpVersion(t.url);
    if (v.status === 200) return { url: t.url, via: "--cdp HTTP" };
    return { url: `ws://${u.host}/devtools/browser`, via: "--cdp" };
  }

  let note = "";
  const dir = userDataDir(key);
  if (dir) {
    try {
      const parsed = parseDevToolsActivePort(readFileSync(join(dir, "DevToolsActivePort"), "utf8"));
      if (parsed && (await portOpen(parsed.port))) {
        if (parsed.path) {
          return {
            url: `ws://127.0.0.1:${parsed.port}${parsed.path}`,
            via: `DevToolsActivePort (port ${parsed.port})`,
          };
        }
        return fromPort("127.0.0.1", parsed.port, "DevToolsActivePort");
      }
      note = "DevToolsActivePort is stale";
    } catch (err) {
      note =
        err?.code === "ENOENT"
          ? "remote debugging has not been turned on"
          : `DevToolsActivePort unreadable: ${err?.code ?? err}`;
    }
  }
  if (await portOpen(9222)) return fromPort("127.0.0.1", 9222, "probe");
  throw remoteDebuggingOff(key, note);
}

async function attach() {
  const key = config.browserKey;
  const endpoint = await resolveAttachEndpoint(key);
  log("connecting to", endpoint.url);
  const timeout = (config.connectTimeoutSec ?? 90) * 1000;
  try {
    // noDefaults: leave the user's browser as it is — no forced light color
    // scheme, no redirected downloads, no font overrides on their tabs.
    state.browser = await state.pw.chromium.connectOverCDP(endpoint.url, {
      timeout,
      noDefaults: true,
      isLocal: true,
    });
  } catch (err) {
    const msg = String(err?.message ?? err);
    if (/timeout/i.test(msg)) {
      throw new CliError(
        `Timed out after ${timeout / 1000}s waiting for ${BROWSERS[key].label} to accept the ` +
          'connection. The user must click "Allow" in the browser\'s remote debugging ' +
          "dialog (if several are queued from earlier attempts, deny the old ones and allow " +
          "the newest); then run the same start command again.",
        EXIT.SETUP,
      );
    }
    throw new CliError(
      `Could not connect to ${BROWSERS[key].label} at ${endpoint.via}: ${summarizeError(err)}\n` +
        `If the user denied the connection, ask them to allow it. Check ${inspectUrl(key)} .`,
      EXIT.SETUP,
    );
  }
  state.via = endpoint.via;
  state.attachedAt = Date.now();
  state.browser.on("disconnected", () => shutdown("browser disconnected", false));
}

function launchError(err, key) {
  const msg = String(err?.message ?? err);
  const b = BROWSERS[key];
  if (/distribution .* is not found|Chromium distribution/i.test(msg)) {
    return new CliError(
      `SETUP NEEDED (${key}): ${b.label} is not installed. Install it, or use ` +
        "`--browser chromium` (after `setup chromium`).",
      EXIT.SETUP,
    );
  }
  if (/Executable doesn't exist|browserType\.launch.*install/i.test(msg)) {
    return new CliError(
      `SETUP NEEDED (${b.engine}): the Playwright ${b.engine} build is not downloaded.\n` +
        `Run: node SKILL_PATH/scripts/browser.mjs setup ${b.engine}`,
      EXIT.SETUP,
    );
  }
  if (/ProcessSingleton|profile.*in use|SingletonLock|already running/i.test(msg)) {
    return new CliError(
      `The launch profile ${profileDir(key)} is in use by another browser window ` +
        "(an earlier session?). Close that window, or start with --fresh.",
      EXIT.ERROR,
    );
  }
  return new CliError(`Could not launch ${b.label}: ${summarizeError(err)}`, EXIT.ERROR);
}

async function launch() {
  const key = config.browserKey;
  const b = BROWSERS[key];
  const type = state.pw[b.engine];
  const launchOpts = { headless: Boolean(config.headless) };
  if (b.channel) launchOpts.channel = b.channel;
  let exe = config.executable || null;
  if (!exe && b.executables) {
    exe = executableCandidates(key).find((p) => existsSync(p)) ?? null;
    if (!exe) {
      throw new CliError(
        `SETUP NEEDED (${key}): ${b.label} was not found. Pass --executable <path>.`,
        EXIT.SETUP,
      );
    }
  }
  if (exe) {
    launchOpts.executablePath = exe;
    delete launchOpts.channel;
  }

  const ctxOpts = {};
  if (config.device) {
    const d = lookupDevice(config.device);
    let viewport = { ...d.viewport };
    if (config.landscape) viewport = { width: viewport.height, height: viewport.width };
    Object.assign(ctxOpts, {
      viewport,
      deviceScaleFactor: d.deviceScaleFactor,
      hasTouch: d.hasTouch,
      ...(b.engine === "firefox" ? {} : { isMobile: d.isMobile }),
      ...(d.userAgent ? { userAgent: d.userAgent } : {}),
    });
    state.device = { ...d, viewport };
  } else {
    ctxOpts.viewport = config.headless ? { width: 1280, height: 800 } : null;
  }
  if (config.video) ctxOpts.recordVideo = { dir: state.shotsDir };

  try {
    if (config.fresh) {
      state.browser = await type.launch(launchOpts);
      const ctx = await state.browser.newContext(ctxOpts);
      state.contexts = [ctx];
      state.browser.on("disconnected", () => shutdown("browser closed", false));
    } else {
      const dir = profileDir(key);
      mkdirSync(dir, { recursive: true });
      state.persistent = await type.launchPersistentContext(dir, { ...launchOpts, ...ctxOpts });
      state.contexts = [state.persistent];
      state.persistent.on("close", () => shutdown("browser closed", false));
    }
  } catch (err) {
    throw launchError(err, key);
  }
  state.via = exe ? `executable ${exe}` : b.channel ? `channel ${b.channel}` : `Playwright ${b.engine}`;
}

function contexts() {
  if (state.browser && state.mode === "attach") return state.browser.contexts();
  return state.contexts;
}

function allPages() {
  return contexts().flatMap((c) => c.pages());
}

function mainContext() {
  const list = contexts();
  if (!list.length) throw new CliError("The browser has no window open.", EXIT.ERROR);
  return list[0];
}

function hasTouch() {
  return Boolean(state.device?.hasTouch);
}

// ---------------------------------------------------------------------------
// Page bookkeeping
// ---------------------------------------------------------------------------

function pushCapped(list, item, cap = 300) {
  list.push(item);
  if (list.length > cap) list.splice(0, list.length - cap);
}

function instrument(page) {
  if (state.instrumented.has(page)) return;
  state.instrumented.add(page);
  const entries = { list: [], seq: 0, readSeq: 0 };
  state.logs.set(page, entries);
  const add = (kind, text) => {
    entries.seq++;
    pushCapped(entries.list, { seq: entries.seq, kind, text: truncate(text, 400) });
  };
  page.on("console", (m) => add(`console.${m.type()}`, m.text()));
  page.on("pageerror", (e) => add("pageerror", e?.message ?? String(e)));
  page.on("requestfailed", (r) =>
    add("network", `${r.method()} ${shortUrl(r.url(), 120)} — ${r.failure()?.errorText ?? "failed"}`),
  );
  page.on("response", (r) => {
    const status = r.status();
    const type = r.request().resourceType();
    if (status >= 500 || (status >= 400 && ["document", "xhr", "fetch"].includes(type))) {
      add("network", `${status} ${r.request().method()} ${shortUrl(r.url(), 120)}`);
    }
  });
  page.on("dialog", (d) => {
    state.dialog = { dialog: d, page, type: d.type(), message: d.message() };
    for (const w of state.dialogWaiters) w();
  });
  page.on("close", () => {
    if (state.current === page) state.current = null;
  });
}

function setCurrent(page) {
  instrument(page);
  if (state.current && state.current !== page) state.previous = state.current;
  state.current = page;
  state.last = null;
}

function tabIndex(page) {
  return allPages().indexOf(page);
}

async function tabInfo(page) {
  const title = await withTimeout(page.title(), 1500, "");
  return { title, url: page.url() };
}

async function tabsList() {
  const pages = allPages();
  return Promise.all(pages.map(tabInfo));
}

async function makeVisible(page) {
  // Chrome pauses rendering in hidden tabs, which stalls clicks and
  // screenshots; bring the working tab to the front first.
  const vis = await withTimeout(page.evaluate(() => document.visibilityState), 1500, null);
  if (vis === "hidden") {
    await page.bringToFront().catch(() => {});
    return true;
  }
  return false;
}

async function ensurePage({ visible = false, allowDialog = false } = {}) {
  const page = state.current;
  if (!page || page.isClosed()) {
    throw new CliError("The working tab is gone. Run `tabs`, then `tab N` or `open URL --new-tab`.");
  }
  if (state.dialog && !allowDialog) {
    throw new CliError(dialogText() + "\nAnswer it first: `dialog accept` or `dialog dismiss`.");
  }
  if (visible) await makeVisible(page);
  return page;
}

function dialogText() {
  const d = state.dialog;
  if (!d) return "";
  return `dialog open (${d.type}): ${JSON.stringify(truncate(d.message, 300))}`;
}

// ---------------------------------------------------------------------------
// Snapshots and listings
// ---------------------------------------------------------------------------

async function passwordRefs(page, tree, url) {
  const refs = [];
  walk(tree, (n) => {
    if ((n.role === "textbox" || n.role === "searchbox") && n.attrs.ref && n.text) {
      refs.push(n.attrs.ref);
    }
  });
  const out = new Set();
  await Promise.all(
    refs.map(async (ref) => {
      const key = `${url}#${ref}`;
      let isPw = state.pwCache.get(key);
      if (isPw === undefined) {
        isPw = await page
          .locator(`aria-ref=${ref}`)
          .evaluate((e) => e instanceof HTMLInputElement && e.type === "password", null, {
            timeout: 1000,
          })
          .catch(() => true); // unknown → mask, never leak
        state.pwCache.set(key, isPw);
      }
      if (isPw) out.add(ref);
    }),
  );
  return out;
}

async function metrics(page) {
  return withTimeout(
    page.evaluate(() => ({
      w: window.innerWidth,
      h: window.innerHeight,
      sx: Math.round(window.scrollX),
      sy: Math.round(window.scrollY),
      sh: document.documentElement.scrollHeight,
      sw: document.documentElement.scrollWidth,
    })),
    3000,
    null,
  );
}

async function snapshot(page) {
  let text;
  for (let attempt = 0; ; attempt++) {
    try {
      text = await page.ariaSnapshot({ mode: "ai", boxes: true });
      break;
    } catch (err) {
      if (attempt < 2 && /context was destroyed|navigat|Target closed/i.test(String(err?.message))) {
        await page.waitForLoadState("domcontentloaded", { timeout: 8000 }).catch(() => {});
        continue;
      }
      throw new CliError(`Could not read the page: ${summarizeError(err)}`);
    }
  }
  const m = await metrics(page);
  const url = page.url();
  const tree = parseAriaSnapshot(text);
  const pw = await passwordRefs(page, tree, url);
  return { tree, m, url, passwordRefs: pw };
}

function listingOf(snap, { all = false, fullText = false } = {}) {
  const viewport = snap.m ? { width: snap.m.w, height: snap.m.h } : null;
  return renderListing(snap.tree, {
    viewport,
    all,
    maxText: fullText ? 0 : 160,
    passwordRefs: snap.passwordRefs,
  });
}

async function header(page, snap) {
  const pages = allPages();
  const idx = pages.indexOf(page);
  const title = await withTimeout(page.title(), 1500, "");
  const lines = [`tab [${idx + 1}/${pages.length}] ${JSON.stringify(truncate(title, 80))} — ${shortUrl(snap.url, 120)}`];
  const m = snap.m;
  if (m) {
    const scrollable = m.sh > m.h + 4;
    lines.push(
      `viewport ${m.w}x${m.h}` +
        (scrollable ? `, scrolled ${m.sy} of ${m.sh - m.h} px` : "") +
        (state.device ? `, device ${state.deviceName}` : ""),
    );
  }
  return lines.join("\n");
}

async function fullListing(page, opts = {}) {
  const snap = await snapshot(page);
  const listing = listingOf(snap, opts);
  const body = formatLines(listing.lines) || "(no readable content in view — try `shot`)";
  const footer = opts.all ? "" : hiddenFooter(listing.hidden);
  remember(page, snap, opts.all ? listingOf(snap) : listing);
  return { snap, text: [await header(page, snap), body, footer].filter(Boolean).join("\n") };
}

function remember(page, snap, listing) {
  state.last = { page, url: snap.url, lines: listing.lines.map((l) => l.text), snap };
}

function findNode(tree, ref) {
  let hit = null;
  walk(tree, (n) => {
    if (!hit && n.attrs?.ref === ref) hit = n;
  });
  return hit;
}

function describeRef(snap, ref) {
  const node = snap ? findNode(snap.tree, ref) : null;
  return node ? formatElement(node, { passwordRefs: snap.passwordRefs }) : `[${ref}]`;
}

// ---------------------------------------------------------------------------
// Targets
// ---------------------------------------------------------------------------

/** Resolve a target from flags. `prefix` is "" (click), "into" (type,
 * upload) or "in" (select): --into T, --into-ref, --into-selector. */
async function resolveTarget(page, snap, flags, prefix = "", { required = true } = {}) {
  const k = (name) => (prefix ? (name === "text" ? prefix : `${prefix}-${name}`) : name);
  const text = flags[k("text")];
  const ref = flags[k("ref")];
  const selector = flags[k("selector")];
  const xy = prefix ? undefined : flags.xy;
  const given = [text, ref, selector, xy].filter((v) => v !== undefined).length;
  if (given === 0) {
    if (!required) return null;
    const p = prefix ? `--${prefix}` : "--text";
    throw new CliError(
      `Name a target: ${p} T, ${prefix ? `--${prefix}-ref` : "--ref"} eN, ` +
        `${prefix ? `--${prefix}-selector` : "--selector"} CSS${prefix ? "" : " or --xy X,Y"}.`,
      EXIT.USAGE,
    );
  }
  if (given > 1) throw new CliError("Give only one target.", EXIT.USAGE);

  if (xy !== undefined) {
    const p = parseXY(xy);
    return { point: p, desc: `point (${p.x},${p.y})` };
  }
  if (ref !== undefined) {
    const r = normalizeRef(ref);
    const loc = page.locator(`aria-ref=${r}`);
    if ((await loc.count().catch(() => 0)) === 0) {
      throw new CliError(`[${r}] is no longer on the page — run \`ui\` for current refs.`);
    }
    return { locator: loc, ref: r, desc: describeRef(snap, r) };
  }
  if (selector !== undefined) {
    let loc = page.locator(selector);
    const n = await loc.count().catch((e) => {
      throw new CliError(`Bad selector: ${summarizeError(e)}`, EXIT.USAGE);
    });
    if (n === 0) throw new CliError(`No element matches selector ${JSON.stringify(selector)}.`);
    if (n > 1) {
      if (!flags.nth) {
        throw new CliError(
          `${n} elements match ${JSON.stringify(selector)} — add --nth N (1-based) or use a ref.`,
          EXIT.AMBIGUOUS,
        );
      }
      loc = loc.nth(flags.nth - 1);
    }
    return { locator: loc, desc: `selector ${JSON.stringify(selector)}` };
  }
  const viewport = snap.m ? { width: snap.m.w, height: snap.m.h } : null;
  const cands = matchNodes(snap.tree, { text, role: flags.role ?? null, exact: Boolean(flags.exact) }, { viewport });
  const choice = chooseMatch(cands, flags.nth ?? null);
  if (choice.none) {
    throw new CliError(
      `No element with text ${JSON.stringify(text)}${flags.role ? ` and role ${flags.role}` : ""}. ` +
        "Run `ui` (or `ui --all`): the text may differ, be below the fold (`scroll-to`), " +
        "or be drawn on a canvas (`shot`).",
    );
  }
  if (choice.ambiguous) {
    throw new CliError(
      `Several elements match ${JSON.stringify(text)}:\n${formatCandidates(choice.ambiguous)}\n` +
        "Pick one with --ref eN or --nth N, or ask the user which they mean.",
      EXIT.AMBIGUOUS,
    );
  }
  const r = choice.pick.ref;
  return { locator: page.locator(`aria-ref=${r}`), ref: r, desc: describeRef(snap, r) };
}

async function refuseSecretField(target, page) {
  const isPw = target
    ? await target.locator.evaluate((e) => e instanceof HTMLInputElement && e.type === "password").catch(() => false)
    : await page
        .evaluate(() => {
          const e = document.activeElement;
          return e instanceof HTMLInputElement && e.type === "password";
        })
        .catch(() => false);
  if (isPw) {
    throw new CliError(
      "That is a password field. Never type passwords: ask the user to type it in the browser.",
    );
  }
}

// ---------------------------------------------------------------------------
// Actions
// ---------------------------------------------------------------------------

async function settle(page) {
  await sleep(150);
  await page.waitForLoadState("domcontentloaded", { timeout: 8000 }).catch(() => {});
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      // Wait until the DOM has been quiet for 300 ms (max 2.5 s). Read-only:
      // a MutationObserver changes nothing on the page.
      await page.evaluate(
        ({ quiet, max }) =>
          new Promise((done) => {
            let t = null;
            const finish = () => {
              obs.disconnect();
              clearTimeout(t);
              clearTimeout(cap);
              done(true);
            };
            const obs = new MutationObserver(() => {
              clearTimeout(t);
              t = setTimeout(finish, quiet);
            });
            obs.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
            t = setTimeout(finish, quiet);
            const cap = setTimeout(finish, max);
          }),
        { quiet: 300, max: 2500 },
      );
      return;
    } catch (err) {
      if (/context was destroyed|navigat/i.test(String(err?.message))) {
        await page.waitForLoadState("domcontentloaded", { timeout: 8000 }).catch(() => {});
        continue;
      }
      return;
    }
  }
}

function newLogLines(page, sinceSeq) {
  const entries = state.logs.get(page);
  if (!entries) return "";
  const fresh = entries.list.filter(
    (e) => e.seq > sinceSeq && (e.kind === "pageerror" || e.kind === "console.error" || e.kind === "network"),
  );
  if (!fresh.length) return "";
  const shown = fresh.slice(-5).map((e) => `  [${e.kind}] ${e.text}`);
  return `new errors (${fresh.length}):\n${shown.join("\n")}${fresh.length > 5 ? "\n  … see `console`" : ""}`;
}

/** Run one state-changing action and report what changed.
 * `fn(page, snap)` performs it and returns a one-line description, or
 * { text, quiet: true } when "no visible change" is an expected outcome
 * (wait, hover, scroll-to). */
async function act(fn, flags = {}, { needsVisible = true } = {}) {
  const page = await ensurePage({ visible: needsVisible });
  const before = await snapshot(page);
  const beforeListing = listingOf(before);
  const sinceSeq = state.logs.get(page)?.seq ?? 0;
  const pagesBefore = new Set(allPages());

  let onDialog;
  const dialogPromise = new Promise((r) => {
    onDialog = () => r({ dialog: true });
    state.dialogWaiters.add(onDialog);
  });
  let result;
  try {
    result = await Promise.race([fn(page, before).then((v) => ({ v })), dialogPromise]);
  } finally {
    state.dialogWaiters.delete(onDialog);
  }
  const quiet = typeof result.v === "object" && result.v?.quiet;
  if (result.v && typeof result.v === "object") result.v = result.v.text;
  if (result.dialog) {
    return `${dialogText()}\nThe page is waiting: run \`dialog accept\` or \`dialog dismiss\` (ask the user if unsure).`;
  }

  await settle(page);
  const out = [result.v];
  let target = page;
  const opened = allPages().filter((p) => !pagesBefore.has(p));
  if (opened.length) {
    target = opened[opened.length - 1];
    for (const p of opened) state.ownPages.add(p);
    setCurrent(target);
    await target.waitForLoadState("domcontentloaded", { timeout: 10000 }).catch(() => {});
    await settle(target);
    out.push(`opened a new tab [${tabIndex(target) + 1}] — now working in it`);
  } else if (page.isClosed()) {
    state.current = null;
    out.push("the tab closed itself — run `tabs`, then `tab N`");
    return out.join("\n");
  }

  const after = await snapshot(target);
  const afterListing = listingOf(after);
  const diff = diffLines(
    beforeListing.lines.map((l) => l.text),
    afterListing.lines.map((l) => l.text),
  );
  const m0 = before.m;
  const m1 = after.m;
  const scrolled = Boolean(m0 && m1 && (m0.sy !== m1.sy || m0.sx !== m1.sx));
  const changed = diff.added.length + diff.removed.length;
  const fresh =
    target !== page ||
    flags.show ||
    // The view moved (scroll, focus jump): a full listing beats a long diff.
    (scrolled && changed > Math.max(8, afterListing.lines.length / 2)) ||
    isNewPage({
      urlBefore: before.url,
      urlAfter: after.url,
      diff,
      beforeCount: beforeListing.lines.length,
      afterCount: afterListing.lines.length,
    });
  if (fresh) {
    const label = target === page && !flags.show && stripHash(before.url) === stripHash(after.url) && scrolled
      ? "view moved:"
      : "new page:";
    out.push(`${label}\n${await header(target, after)}`);
    out.push(formatLines(afterListing.lines) || "(no readable content in view — try `shot`)");
    const footer = hiddenFooter(afterListing.hidden);
    if (footer) out.push(footer);
  } else if (!changed) {
    if (scrolled) out.push(`scrolled to ${m1.sy} of ${m1.sh - m1.h} px — no new elements in view`);
    else if (!quiet) out.push("no visible change (missed? disabled? still loading? → `ui`, `wait`, or `shot`)");
  } else {
    out.push(`page changed: +${diff.added.length} / -${diff.removed.length} lines`);
    out.push(formatDiff(diff));
  }
  remember(target, after, afterListing);
  const errs = newLogLines(target, target === page ? sinceSeq : 0);
  if (errs) out.push(errs);
  return out.join("\n");
}

async function locatorAction(desc, run) {
  try {
    await run();
  } catch (err) {
    throw new CliError(`Could not act on ${desc}: ${summarizeError(err)}`);
  }
}

async function doClick(flags, mode) {
  return act(async (page, snap) => {
    const t = await resolveTarget(page, snap, flags);
    if (t.point) {
      const { x, y } = t.point;
      if (mode === "hover") await page.mouse.move(x, y);
      else if (mode === "tap" && hasTouch()) await page.touchscreen.tap(x, y);
      else {
        await page.mouse.click(x, y, {
          button: flags.right ? "right" : "left",
          clickCount: flags.double ? 2 : 1,
        });
      }
    } else {
      await locatorAction(t.desc, async () => {
        if (mode === "hover") await t.locator.hover({ timeout: ACTION_TIMEOUT });
        else if (mode === "tap" && hasTouch()) await t.locator.tap({ timeout: ACTION_TIMEOUT });
        else if (flags.double) await t.locator.dblclick({ timeout: ACTION_TIMEOUT });
        else {
          await t.locator.click({ timeout: ACTION_TIMEOUT, button: flags.right ? "right" : "left" });
        }
      });
    }
    const verb = mode === "hover" ? "hovered" : mode === "tap" ? "tapped" : flags.double ? "double-clicked" : flags.right ? "right-clicked" : "clicked";
    return mode === "hover" ? { text: `${verb} ${t.desc}`, quiet: true } : `${verb} ${t.desc}`;
  }, flags);
}

async function doType(args, flags) {
  const text = args._.join(" ");
  if (!text && !flags.enter && !flags.clear) {
    throw new CliError("type needs the text to type.", EXIT.USAGE);
  }
  return act(async (page, snap) => {
    const t = await resolveTarget(page, snap, flags, "into", { required: false });
    if (t?.point) throw new CliError("type targets an element, not a point.", EXIT.USAGE);
    await refuseSecretField(t, page);
    const delay = flags.slow ? 60 : 0;
    await locatorAction(t ? t.desc : "the focused element", async () => {
      if (t && flags.clear) {
        await t.locator.fill(text, { timeout: ACTION_TIMEOUT });
      } else {
        if (t) {
          await t.locator.focus({ timeout: ACTION_TIMEOUT });
          // Append: put the caret at the end instead of where focus lands.
          // Some inputs (email, number) reject setSelectionRange, and the End
          // key scrolls the page on macOS: fill old value + new text instead.
          const moved = await t.locator
            .evaluate((e) => {
              if (typeof e.value !== "string") return "none";
              try {
                e.setSelectionRange(e.value.length, e.value.length);
                return "moved";
              } catch {
                return e.value;
              }
            })
            .catch(() => "none");
          if (moved !== "moved" && moved !== "none") {
            await t.locator.fill(moved + text, { timeout: ACTION_TIMEOUT });
            if (flags.enter) await page.keyboard.press("Enter");
            return;
          }
        } else if (flags.clear) {
          await page.keyboard.press(process.platform === "darwin" ? "Meta+A" : "Control+A");
          await page.keyboard.press("Backspace");
        }
        if (text) await page.keyboard.type(text, { delay });
      }
      if (flags.enter) await page.keyboard.press("Enter");
    });
    const what = text ? `typed ${JSON.stringify(truncate(text, 60))}` : "cleared";
    return `${what}${t ? ` into ${t.desc}` : " into the focused element"}${flags.enter ? " + Enter" : ""}`;
  }, flags);
}

async function doSelect(args, flags) {
  const option = args._.join(" ");
  if (!option) throw new CliError("select needs the option label or value.", EXIT.USAGE);
  return act(async (page, snap) => {
    const t = await resolveTarget(page, snap, flags, "in");
    let picked;
    try {
      picked = await t.locator.selectOption({ label: option }, { timeout: 3000 });
    } catch {
      try {
        picked = await t.locator.selectOption(option, { timeout: 3000 });
      } catch (err) {
        throw new CliError(
          `Could not select ${JSON.stringify(option)} in ${t.desc}: ${summarizeError(err)}\n` +
            "Custom dropdowns are not <select>: click the control, then click the option.",
        );
      }
    }
    return `selected ${JSON.stringify(option)} (${picked.join(", ")}) in ${t.desc}`;
  }, flags);
}

async function doUpload(args, flags) {
  const files = args._.map((f) => resolve(f));
  if (!files.length) throw new CliError("upload needs at least one file path.", EXIT.USAGE);
  for (const f of files) {
    if (!existsSync(f)) throw new CliError(`No such file: ${f}`, EXIT.USAGE);
  }
  return act(async (page, snap) => {
    const t = await resolveTarget(page, snap, flags, "into");
    try {
      await t.locator.setInputFiles(files, { timeout: 3000 });
    } catch {
      await locatorAction(t.desc, async () => {
        const [chooser] = await Promise.all([
          page.waitForEvent("filechooser", { timeout: ACTION_TIMEOUT }),
          t.locator.click({ timeout: ACTION_TIMEOUT }),
        ]);
        await chooser.setFiles(files);
      });
    }
    return `uploaded ${files.length} file(s) via ${t.desc}`;
  }, flags);
}

async function doKey(args, flags) {
  const key = args._[0];
  if (!key) throw new CliError("key needs a key name, e.g. Enter, Escape, Tab, ArrowDown, Control+A.", EXIT.USAGE);
  const times = Math.max(1, Math.floor(flags.times ?? 1));
  return act(async (page) => {
    for (let i = 0; i < times; i++) {
      try {
        await page.keyboard.press(key);
      } catch (err) {
        throw new CliError(`Unknown key ${JSON.stringify(key)}: ${summarizeError(err)}`, EXIT.USAGE);
      }
    }
    return `pressed ${key}${times > 1 ? ` x${times}` : ""}`;
  }, flags);
}

async function doScroll(args, flags) {
  const dir = (args._[0] ?? "down").toLowerCase();
  if (!["down", "up", "left", "right", "top", "bottom"].includes(dir)) {
    throw new CliError("scroll direction: down, up, left, right, top or bottom.", EXIT.USAGE);
  }
  return act(async (page, snap) => {
    const m = snap.m ?? { w: 1280, h: 800 };
    let cx = m.w / 2;
    let cy = m.h / 2;
    let where = "the page";
    if (flags.ref) {
      const t = await resolveTarget(page, snap, { ref: flags.ref });
      const box = await t.locator.boundingBox().catch(() => null);
      if (box) {
        cx = box.x + box.width / 2;
        cy = box.y + box.height / 2;
      }
      where = t.desc;
    }
    if (dir === "top" || dir === "bottom") {
      await page.mouse.move(cx, cy);
      await page.mouse.wheel(0, dir === "top" ? -1e6 : 1e6);
      return `scrolled ${where} to the ${dir}`;
    }
    const frac = flags.distance ?? 0.8;
    const dy = dir === "down" ? m.h * frac : dir === "up" ? -m.h * frac : 0;
    const dx = dir === "right" ? m.w * frac : dir === "left" ? -m.w * frac : 0;
    await page.mouse.move(cx, cy);
    await page.mouse.wheel(dx, dy);
    return `scrolled ${where} ${dir}`;
  }, flags);
}

async function doScrollTo(args, flags) {
  const text = args._.join(" ");
  if (!text) throw new CliError("scroll-to needs the text to find.", EXIT.USAGE);
  const max = Math.max(1, Math.floor(flags.max ?? 10));
  return act(async (page, snap) => {
    let current = snap;
    for (let round = 0; round <= max; round++) {
      const cands = matchNodes(current.tree, { text, role: flags.role ?? null, exact: Boolean(flags.exact) });
      if (cands.length) {
        const best = cands[0];
        await page.locator(`aria-ref=${best.ref}`).scrollIntoViewIfNeeded({ timeout: ACTION_TIMEOUT }).catch(() => {});
        return {
          text: `scrolled to ${describeRef(current, best.ref)}${round ? ` after ${round} scroll(s)` : ""}`,
          quiet: true,
        };
      }
      if (round === max) break;
      const m = current.m ?? { w: 1280, h: 800 };
      await page.mouse.move(m.w / 2, m.h / 2);
      await page.mouse.wheel(0, m.h * 0.8);
      await sleep(400);
      const next = await snapshot(page);
      if (next.m && current.m && next.m.sy === current.m.sy) {
        throw new CliError(`${JSON.stringify(text)} not found — reached the end of the page.`);
      }
      current = next;
    }
    throw new CliError(`${JSON.stringify(text)} not found after ${max} scrolls.`);
  }, flags);
}

async function doWait(flags) {
  const timeoutMs = Math.max(1, flags.timeout ?? 20) * 1000;
  if (!flags.text && !flags.url && !flags.load) {
    throw new CliError("wait needs --text T [--gone], --url SUBSTR or --load.", EXIT.USAGE);
  }
  return act(async (page) => {
    const start = Date.now();
    if (flags.url) {
      try {
        await page.waitForURL((u) => u.href.includes(flags.url), { timeout: timeoutMs, waitUntil: "domcontentloaded" });
      } catch {
        throw new CliError(`Timed out: URL still ${page.url()}`);
      }
      return { text: `URL now ${shortUrl(page.url(), 120)}`, quiet: true };
    }
    if (flags.load) {
      await page.waitForLoadState("load", { timeout: timeoutMs }).catch(() => {});
      await page.waitForLoadState("networkidle", { timeout: Math.min(timeoutMs, 5000) }).catch(() => {});
      return { text: `page loaded (${Math.round((Date.now() - start) / 100) / 10}s)`, quiet: true };
    }
    for (;;) {
      const snap = await snapshot(page);
      const present = matchNodes(snap.tree, { text: flags.text }).length > 0;
      if (present !== Boolean(flags.gone)) {
        const secs = Math.round((Date.now() - start) / 100) / 10;
        return { text: `${JSON.stringify(flags.text)} ${flags.gone ? "is gone" : "appeared"} after ${secs}s`, quiet: true };
      }
      if (Date.now() - start > timeoutMs) {
        throw new CliError(
          `Timed out after ${timeoutMs / 1000}s: ${JSON.stringify(flags.text)} ${flags.gone ? "is still there" : "did not appear"}.`,
        );
      }
      await sleep(500);
    }
  }, flags, { needsVisible: false });
}

// Touch gestures — real touch sequences through CDP on Chromium, mouse drags
// elsewhere.

async function touchCdp(page) {
  if (!hasTouch() || BROWSERS[state.browserKey]?.engine !== "chromium") return null;
  return page.context().newCDPSession(page);
}

async function swipeGesture(page, { fromX, fromY, toX, toY, durationMs = 400, steps = 12 }) {
  const n = Math.max(2, Math.floor(steps));
  const delay = Math.max(0, Math.floor(durationMs / n));
  const cdp = await touchCdp(page);
  if (cdp) {
    const pt = (x, y) => [{ x: Math.round(x), y: Math.round(y) }];
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: pt(fromX, fromY) });
    for (let i = 1; i <= n; i++) {
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchMove",
        touchPoints: pt(fromX + ((toX - fromX) * i) / n, fromY + ((toY - fromY) * i) / n),
      });
      if (delay) await sleep(delay);
    }
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await cdp.detach();
    return;
  }
  await page.mouse.move(fromX, fromY);
  await page.mouse.down();
  for (let i = 1; i <= n; i++) {
    await page.mouse.move(fromX + ((toX - fromX) * i) / n, fromY + ((toY - fromY) * i) / n);
    if (delay) await sleep(delay);
  }
  await page.mouse.up();
}

async function longPressGesture(page, x, y, ms = 600) {
  const cdp = await touchCdp(page);
  if (cdp) {
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: Math.round(x), y: Math.round(y) }],
    });
    await sleep(ms);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await cdp.detach();
    return;
  }
  await page.mouse.move(x, y);
  await page.mouse.down();
  await sleep(ms);
  await page.mouse.up();
}

async function tapGesture(page, x, y) {
  if (hasTouch()) await page.touchscreen.tap(x, y);
  else await page.mouse.click(x, y);
}

async function doSwipe(args, flags) {
  if (args._.length < 2) throw new CliError("swipe needs X1,Y1 X2,Y2.", EXIT.USAGE);
  const a = parseXY(args._[0], "from");
  const b = parseXY(args._[1], "to");
  return act(async (page) => {
    await swipeGesture(page, { fromX: a.x, fromY: a.y, toX: b.x, toY: b.y, durationMs: flags.duration ?? 400 });
    return `swiped (${a.x},${a.y}) → (${b.x},${b.y})${hasTouch() ? " (touch)" : " (mouse drag)"}`;
  }, flags);
}

async function doLongPress(flags) {
  return act(async (page, snap) => {
    let x;
    let y;
    let desc;
    if (flags.ref) {
      const t = await resolveTarget(page, snap, { ref: flags.ref });
      const box = await t.locator.boundingBox();
      if (!box) throw new CliError(`${t.desc} has no box on screen.`);
      x = box.x + box.width / 2;
      y = box.y + box.height / 2;
      desc = t.desc;
    } else if (flags.xy) {
      ({ x, y } = parseXY(flags.xy));
      desc = `point (${x},${y})`;
    } else {
      throw new CliError("long-press needs --xy X,Y or --ref eN.", EXIT.USAGE);
    }
    await longPressGesture(page, x, y, flags.ms ?? 600);
    return `long-pressed ${desc}`;
  }, flags);
}

async function doNavigate(kind, args, flags) {
  return act(async (page) => {
    const opts = { waitUntil: "domcontentloaded", timeout: 30000 };
    try {
      if (kind === "back") {
        await page.goBack(opts);
        return "went back";
      }
      if (kind === "forward") {
        await page.goForward(opts);
        return "went forward";
      }
      await page.reload(opts);
      return "reloaded";
    } catch (err) {
      throw new CliError(`${kind} failed: ${summarizeError(err)}`);
    }
  }, flags);
}

function normalizeUrl(raw) {
  const v = String(raw ?? "").trim();
  if (!v) throw new CliError("open needs a URL.", EXIT.USAGE);
  if (/^[a-z][a-z0-9+.-]*:/i.test(v)) return v;
  if (/^(localhost|127\.|\[::1\]|0\.0\.0\.0|\d+\.\d+\.\d+\.\d+)(:\d+)?(\/|$)/i.test(v)) return `http://${v}`;
  if (existsSync(v)) return pathToFileURL(resolve(v)).href;
  return `https://${v}`;
}

async function doOpen(args, flags) {
  const url = normalizeUrl(args._[0]);
  if (flags["new-tab"] || !state.current || state.current.isClosed()) {
    const page = await mainContext().newPage();
    state.ownPages.add(page);
    setCurrent(page);
    try {
      await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 });
    } catch (err) {
      throw new CliError(`Could not open ${url}: ${summarizeError(err)}`);
    }
    await settle(page);
    const { text } = await fullListing(page);
    return `opened ${url} in a new tab [${tabIndex(page) + 1}]\n${text}`;
  }
  return act(async (page) => {
    try {
      await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 });
    } catch (err) {
      throw new CliError(`Could not open ${url}: ${summarizeError(err)}`);
    }
    return `opened ${url}`;
  }, { ...flags, show: true });
}

// ---------------------------------------------------------------------------
// Read-only commands
// ---------------------------------------------------------------------------

async function doTabs() {
  const tabs = await tabsList();
  if (!tabs.length) return "No tabs open.";
  return `${formatTabs(tabs, allPages().indexOf(state.current))}\n(* = working tab; switch with \`tab N\`)`;
}

async function doTab(args, flags) {
  const pages = allPages();
  let idx;
  if (flags.match) {
    const r = findTab(await tabsList(), flags.match);
    if (r.none) throw new CliError(`No tab title or URL contains ${JSON.stringify(flags.match)}.`);
    if (r.ambiguous) {
      const tabs = await tabsList();
      const lines = r.ambiguous.map((i) => `  [${i + 1}] ${truncate(tabs[i].title, 60)} — ${shortUrl(tabs[i].url, 80)}`);
      throw new CliError(`Several tabs match:\n${lines.join("\n")}\nUse \`tab N\`.`, EXIT.AMBIGUOUS);
    }
    idx = r.index;
  } else {
    idx = Number(args._[0]) - 1;
    if (!Number.isInteger(idx) || idx < 0 || idx >= pages.length) {
      throw new CliError(`tab needs a number from 1 to ${pages.length} (see \`tabs\`), or --match TEXT.`, EXIT.USAGE);
    }
  }
  const page = pages[idx];
  setCurrent(page);
  await page.bringToFront().catch(() => {});
  const { text } = await fullListing(page);
  return `working in tab [${idx + 1}]\n${text}`;
}

async function doCloseTab(args, flags) {
  const pages = allPages();
  let page = state.current;
  if (args._[0] !== undefined) {
    const idx = Number(args._[0]) - 1;
    if (!Number.isInteger(idx) || idx < 0 || idx >= pages.length) {
      throw new CliError(`close-tab needs a number from 1 to ${pages.length}.`, EXIT.USAGE);
    }
    page = pages[idx];
  }
  if (!page) throw new CliError("No working tab to close.");
  if (state.mode === "attach" && !state.ownPages.has(page) && !flags.force) {
    throw new CliError(
      "That tab was open before this session — it belongs to the user. Close it only if " +
        "the user asked: add --force.",
    );
  }
  const wasCurrent = state.current === page || !state.current;
  await page.close().catch(() => {});
  if (wasCurrent || state.current?.isClosed()) {
    const left = allPages().filter((p) => p !== page && !p.isClosed());
    const back = state.previous && left.includes(state.previous) ? state.previous : left[left.length - 1];
    state.current = null;
    state.last = null;
    if (back) {
      setCurrent(back);
      await back.bringToFront().catch(() => {});
    }
  }
  return `closed the tab\n${await doTabs()}`;
}

async function doUi(flags) {
  const page = await ensurePage();
  const { text } = await fullListing(page, { all: flags.all, fullText: flags["full-text"] });
  return text;
}

async function doRead(flags) {
  const page = await ensurePage();
  let region = "page";
  let text;
  if (flags.links) {
    const links = await page.evaluate((sel) => {
      const scope = (sel && document.querySelector(sel)) || document;
      const seen = new Set();
      const out = [];
      for (const a of scope.querySelectorAll("a[href]")) {
        const href = a.href;
        const label = (a.innerText || a.getAttribute("aria-label") || a.title || "").replace(/\s+/g, " ").trim();
        const key = `${label} ${href}`;
        if (!href || seen.has(key) || href.startsWith("javascript:")) continue;
        seen.add(key);
        out.push(`${label || "(no text)"} — ${href}`);
      }
      return out;
    }, flags.selector ?? null);
    const s = sliceText(links.join("\n"), flags.from ?? 0, flags.max ?? 8000);
    const more = s.more ? `\n… more: read --links --from ${s.to}` : "";
    return `links: ${links.length}\n${s.chunk}${more}`;
  }
  if (flags.ref) {
    const r = normalizeRef(flags.ref);
    text = await page.locator(`aria-ref=${r}`).innerText({ timeout: 3000 }).catch(() => null);
    if (text === null) throw new CliError(`[${r}] is no longer on the page — run \`ui\`.`);
    region = `[${r}]`;
  } else if (flags.selector) {
    const loc = page.locator(flags.selector).first();
    text = await loc.innerText({ timeout: 3000 }).catch(() => null);
    if (text === null) throw new CliError(`No element matches selector ${JSON.stringify(flags.selector)}.`);
    region = `selector ${JSON.stringify(flags.selector)}`;
  } else {
    const r = await page.evaluate(() => {
      const body = document.body ? document.body.innerText : "";
      const main = document.querySelector("main, [role=main], article");
      const mainText = main ? main.innerText : "";
      if (mainText && mainText.length >= 0.4 * body.length) return { region: "main content", text: mainText };
      return { region: "page", text: body };
    });
    region = r.region;
    text = r.text;
  }
  const clean = cleanText(text);
  const s = sliceText(clean, flags.from ?? 0, flags.max ?? 8000);
  const title = await withTimeout(page.title(), 1500, "");
  const head = `read ${region} of ${JSON.stringify(truncate(title, 80))} — chars ${s.from}-${s.to} of ${s.total}`;
  const more = s.more ? `\n… more: read --from ${s.to}${flags.ref ? ` --ref ${flags.ref}` : ""}` : "";
  return `${head}\n${s.chunk || "(no text)"}${more}`;
}

async function doShot(flags) {
  const page = await ensurePage({ visible: true });
  state.shotCount++;
  const ext = flags.png ? "png" : "jpg";
  const base = `${String(state.shotCount).padStart(3, "0")}-${sanitizeShotName(flags.name ?? "shot")}`;
  const file = join(state.shotsDir, `${base}.${ext}`);
  const opts = { path: file, type: flags.png ? "png" : "jpeg", scale: "css", timeout: 15000 };
  if (!flags.png) opts.quality = 80;
  let note;
  try {
    if (flags.ref) {
      const r = normalizeRef(flags.ref);
      await page.locator(`aria-ref=${r}`).screenshot(opts);
      note = `element [${r}] only`;
    } else {
      if (flags.crop) {
        opts.clip = parseBox(flags.crop);
        note = `crop: image (0,0) = page (${opts.clip.x},${opts.clip.y})`;
      } else if (flags.full) {
        opts.fullPage = true;
        note = "full page: image y = page y (not viewport)";
      } else {
        note = "image pixels = CSS pixels: a point (x,y) here is `click --xy x,y`";
      }
      await page.screenshot(opts);
    }
  } catch (err) {
    throw new CliError(`Screenshot failed: ${summarizeError(err)}`);
  }
  return `${file}\n(${note})`;
}

async function doConsole(flags) {
  const page = await ensurePage({ allowDialog: true });
  const entries = state.logs.get(page);
  if (!entries) return "No log for this tab.";
  let list = entries.list;
  if (flags.network) list = list.filter((e) => e.kind === "network");
  else if (!flags.all) {
    list = list.filter((e) => ["pageerror", "console.error", "console.warning", "network"].includes(e.kind));
  }
  const fresh = list.filter((e) => e.seq > entries.readSeq);
  const shown = fresh.length ? fresh : [];
  if (flags.clear) entries.readSeq = entries.seq;
  if (!shown.length) {
    return "No new entries since the last `console --clear` (collection starts when the session attaches to a tab).";
  }
  const lines = shown.slice(-60).map((e) => `[${e.kind}] ${e.text}`);
  return `${shown.length} entr${shown.length === 1 ? "y" : "ies"}${shown.length > 60 ? " (last 60)" : ""}:\n${lines.join("\n")}`;
}

async function doDialog(args, flags) {
  const what = (args._[0] ?? "").toLowerCase();
  if (!["accept", "dismiss"].includes(what)) throw new CliError("dialog accept | dialog dismiss", EXIT.USAGE);
  if (!state.dialog) return "No dialog is open.";
  const d = state.dialog;
  state.dialog = null;
  try {
    if (what === "accept") await d.dialog.accept(flags.text);
    else await d.dialog.dismiss();
  } catch (err) {
    return `The dialog was already closed (${summarizeError(err)}).`;
  }
  if (d.page.isClosed()) return `${what}ed the ${d.type} dialog; the tab closed.`;
  await settle(d.page);
  const { text } = await fullListing(d.page);
  return `${what}ed the ${d.type} dialog\n${text}`;
}

async function doEval(args) {
  const expr = args._.join(" ");
  if (!expr) throw new CliError("eval needs a JavaScript expression.", EXIT.USAGE);
  const page = await ensurePage();
  try {
    const value = await page.evaluate(expr);
    const json = JSON.stringify(value, null, 2);
    return truncate(json === undefined ? "undefined" : json, 6000);
  } catch (err) {
    throw new CliError(`eval failed: ${summarizeError(err)}`);
  }
}

async function doRun(args) {
  const file = args._[0];
  if (!file) throw new CliError("run needs a script path.", EXIT.USAGE);
  const path = isAbsolute(file) ? file : resolve(config.cwd ?? process.cwd(), file);
  if (!existsSync(path)) throw new CliError(`No such script: ${path}`, EXIT.USAGE);
  const page = await ensurePage({ visible: true });
  const mod = await import(`${pathToFileURL(path).href}?t=${Date.now()}`);
  if (typeof mod.default !== "function") {
    throw new CliError("The script must `export default async function ({ page, helpers, args }) { … }`.", EXIT.USAGE);
  }
  const sinceSeq = state.logs.get(page)?.seq ?? 0;
  let shots = 0;
  const helpers = {
    tap: (x, y) => tapGesture(page, x, y),
    swipe: (o) => swipeGesture(page, o),
    longPress: (x, y, ms) => longPressGesture(page, x, y, ms),
    sleep,
    shot: async (name = "run") => {
      shots++;
      const p = join(state.shotsDir, `${String(++state.shotCount).padStart(3, "0")}-${sanitizeShotName(name)}.png`);
      await page.screenshot({ path: p, scale: "css" });
      return p;
    },
    hasTouch: hasTouch(),
  };
  let value;
  try {
    value = await mod.default({
      page,
      context: page.context(),
      browser: state.browser,
      helpers,
      args: args._.slice(1),
      shotsDir: state.shotsDir,
    });
  } catch (err) {
    const stack = String(err?.stack ?? err).split("\n").slice(0, 6).join("\n");
    throw new CliError(`Script failed:\n${stack}`);
  }
  state.last = null;
  const json = value === undefined ? "" : truncate(JSON.stringify(value, null, 2), 6000);
  const errs = newLogLines(page, sinceSeq);
  return [`ran ${path}${shots ? ` (${shots} screenshot(s))` : ""}`, json, errs].filter(Boolean).join("\n");
}

async function doStatus() {
  const b = BROWSERS[state.browserKey];
  const page = state.current && !state.current.isClosed() ? state.current : null;
  const info = page ? await tabInfo(page) : null;
  return [
    `session: ${state.mode} — ${b.label} via ${state.via}`,
    state.device ? `device: ${state.deviceName}${config.landscape ? " (landscape)" : ""}` : null,
    `tabs: ${allPages().length}`,
    info ? `working tab: [${tabIndex(page) + 1}] ${truncate(info.title, 60)} — ${shortUrl(info.url, 100)}` : "working tab: none",
    state.dialog ? dialogText() : null,
    `screenshots: ${state.shotsDir}`,
    config.idleMinutes ? `auto-stop after ${config.idleMinutes} idle minutes` : "no idle auto-stop",
  ]
    .filter(Boolean)
    .join("\n");
}

async function doStarted() {
  const b = BROWSERS[state.browserKey];
  const head = `${state.mode === "attach" ? "attached to" : "launched"} ${b.label} via ${state.via}` +
    (state.device ? `, emulating ${state.deviceName}` : "");
  if (state.ambiguousTabs) {
    const tabs = await tabsList();
    const all = state.ambiguousTabs.length === tabs.length;
    const shown = state.ambiguousTabs.slice(0, 20);
    const lines = shown.map((i) => `  [${i + 1}] ${truncate(tabs[i].title, 60)} — ${shortUrl(tabs[i].url, 80)}`);
    if (state.ambiguousTabs.length > shown.length) lines.push(`  … ${state.ambiguousTabs.length - shown.length} more (\`tabs\`)`);
    throw new CliError(
      `${head}\n` +
        (state.tabNote
          ? `${state.tabNote}\n`
          : all
            ? "Could not tell which tab the user is looking at. Tabs:\n"
            : "Several windows each show a tab — which one should I work in?\n") +
        `${lines.join("\n")}\nAsk the user, then run \`tab N\` or \`tab --match TEXT\`.`,
      EXIT.AMBIGUOUS,
    );
  }
  if (!state.current) {
    return `${head}\nNo tab selected. ${await doTabs()}\nRun \`tab N\` or \`open URL --new-tab\`.`;
  }
  const { text } = await fullListing(state.current);
  return `${head}\nworking in tab [${tabIndex(state.current) + 1}]\n${text}`;
}

// ---------------------------------------------------------------------------
// Dispatch, server, lifecycle
// ---------------------------------------------------------------------------

async function dispatch(cmd, argv) {
  if (cmd === "__started") return doStarted();
  const args = parseArgs(cmd, argv);
  const f = args.flags;
  switch (cmd) {
    case "status":
      return doStatus();
    case "tabs":
      return doTabs();
    case "tab":
      return doTab(args, f);
    case "open":
      return doOpen(args, f);
    case "back":
    case "forward":
    case "reload":
      return doNavigate(cmd, args, f);
    case "close-tab":
      return doCloseTab(args, f);
    case "ui":
      return doUi(f);
    case "read":
      return doRead(f);
    case "click":
      return doClick(f, "click");
    case "tap":
      return doClick(f, "tap");
    case "hover":
      return doClick(f, "hover");
    case "type":
      return doType(args, f);
    case "select":
      return doSelect(args, f);
    case "upload":
      return doUpload(args, f);
    case "key":
      return doKey(args, f);
    case "scroll":
      return doScroll(args, f);
    case "scroll-to":
      return doScrollTo(args, f);
    case "wait":
      return doWait(f);
    case "swipe":
      return doSwipe(args, f);
    case "long-press":
      return doLongPress(f);
    case "shot":
      return doShot(f);
    case "console":
      return doConsole(f);
    case "dialog":
      return doDialog(args, f);
    case "eval":
      return doEval(args);
    case "run":
      return doRun(args);
    case "stop":
      setTimeout(() => shutdown("stop requested", true), 50);
      return stopMessage();
    default:
      throw new CliError(`'${cmd}' is not a session command.`, EXIT.USAGE);
  }
}

function stopMessage() {
  if (state.mode === "attach") {
    return `disconnected from ${BROWSERS[state.browserKey].label} (its tabs stay open)`;
  }
  return `closing ${BROWSERS[state.browserKey].label}` + (config.video ? ` — videos in ${state.shotsDir}` : "");
}

let queue = Promise.resolve();

function armIdle() {
  clearTimeout(state.idleTimer);
  const minutes = config.idleMinutes ?? 30;
  if (minutes > 0) {
    state.idleTimer = setTimeout(() => shutdown(`idle for ${minutes} minutes`, true), minutes * 60000);
  }
}

function serve(token) {
  const server = createServer((socket) => {
    let buf = "";
    socket.setEncoding("utf8");
    socket.on("data", (chunk) => {
      buf += chunk;
      const nl = buf.indexOf("\n");
      if (nl < 0) return;
      const line = buf.slice(0, nl);
      buf = "";
      let req;
      try {
        req = JSON.parse(line);
      } catch {
        socket.end(`${JSON.stringify({ code: EXIT.USAGE, out: "bad request" })}\n`);
        return;
      }
      if (req.token !== token) {
        socket.end(`${JSON.stringify({ code: EXIT.ERROR, out: "bad token" })}\n`);
        return;
      }
      armIdle();
      queue = queue.then(async () => {
        let res;
        try {
          if (req.cwd) config.cwd = req.cwd;
          res = { code: EXIT.OK, out: await dispatch(req.cmd, req.argv ?? []) };
        } catch (err) {
          if (err instanceof CliError) res = { code: err.code, out: err.message };
          else {
            log("error:", err?.stack ?? err);
            res = { code: EXIT.ERROR, out: `Error: ${summarizeError(err)}` };
          }
        }
        if (!socket.destroyed) socket.end(`${JSON.stringify(res)}\n`);
      });
    });
    socket.on("error", () => {});
  });
  return new Promise((res, rej) => {
    server.once("error", rej);
    server.listen(0, "127.0.0.1", () => res(server));
  });
}

function writeJsonAtomic(path, data) {
  const tmp = `${path}.${process.pid}.tmp`;
  writeFileSync(tmp, JSON.stringify(data, null, 2), { mode: 0o600 });
  renameSync(tmp, path);
}

function removeSessionFile() {
  try {
    const s = JSON.parse(readFileSync(SESSION_PATH, "utf8"));
    if (s.pid === process.pid) rmSync(SESSION_PATH, { force: true });
  } catch {
    // already gone
  }
}

async function shutdown(reason, closeBrowser) {
  if (state.stopping) return;
  state.stopping = true;
  log("shutting down:", reason);
  removeSessionFile();
  try {
    if (closeBrowser) {
      if (state.mode === "attach") await state.browser?.close(); // disconnect only
      else if (state.persistent) await state.persistent.close();
      else {
        for (const c of state.contexts) await c.close().catch(() => {});
        await state.browser?.close();
      }
    }
  } catch (err) {
    log("close error:", err?.message ?? err);
  }
  setTimeout(() => process.exit(0), 100);
}

async function pickInitialTab() {
  const pages = allPages();
  if (config.url) {
    const page = await mainContext().newPage();
    state.ownPages.add(page);
    setCurrent(page);
    await page.goto(normalizeUrl(config.url), { waitUntil: "domcontentloaded", timeout: 30000 }).catch((e) => {
      log("goto failed:", e?.message);
    });
    await settle(page);
    return;
  }
  if (state.mode !== "attach") {
    const page = pages[0] ?? (await mainContext().newPage());
    setCurrent(page);
    return;
  }
  if (!pages.length) return;
  if (config.tab) {
    const tabs = await tabsList();
    const r = findTab(tabs, config.tab);
    if (r.index !== undefined) {
      setCurrent(pages[r.index]);
      return;
    }
    if (r.ambiguous) {
      state.ambiguousTabs = r.ambiguous;
      state.tabNote = `Several tabs match ${JSON.stringify(config.tab)}:`;
      return;
    }
    // Never fall back to another tab when the user named one.
    state.ambiguousTabs = pages.map((_, i) => i);
    state.tabNote = `No tab title or URL contains ${JSON.stringify(config.tab)}. Tabs:`;
    return;
  }
  const sinceAttach = Date.now() - state.attachedAt;
  const states = await Promise.all(
    pages.map((p) =>
      withTimeout(
        p.evaluate(() => {
          const e = performance.getEntriesByType("visibility-state");
          const last = e[e.length - 1];
          return last
            ? { n: e.length, last: last.name, age: performance.now() - last.startTime }
            : { n: 0, last: null, age: 0 };
        }),
        2500,
        null,
      ),
    ),
  );
  const r = pickActiveTab(states, sinceAttach);
  if (r.index !== undefined) setCurrent(pages[r.index]);
  else state.ambiguousTabs = r.ambiguous ?? pages.map((_, i) => i);
}

async function main() {
  mkdirSync(CACHE, { recursive: true });
  process.on("unhandledRejection", (err) => log("unhandled:", err?.stack ?? err));
  process.on("SIGTERM", () => shutdown("SIGTERM", true));
  process.on("SIGINT", () => shutdown("SIGINT", true));

  state.shotsDir = config.evidenceDir
    ? resolve(config.evidenceDir)
    : join(CACHE, "shots", stampName("session"));
  mkdirSync(state.shotsDir, { recursive: true });

  try {
    state.pw = loadPlaywright();
    if (config.mode === "attach") await attach();
    else await launch();
    for (const c of contexts()) c.setDefaultTimeout(10000);
    await pickInitialTab();
    const token = randomBytes(24).toString("hex");
    const server = await serve(token);
    writeJsonAtomic(SESSION_PATH, {
      pid: process.pid,
      port: server.address().port,
      token,
      mode: state.mode,
      browser: state.browserKey,
      startedAt: new Date().toISOString(),
      shotsDir: state.shotsDir,
    });
    armIdle();
    log("ready on port", server.address().port, "via", state.via);
  } catch (err) {
    const code = err instanceof CliError ? err.code : EXIT.ERROR;
    const message = err instanceof CliError ? err.message : `Start failed: ${summarizeError(err)}`;
    log("start failed:", err?.stack ?? err);
    writeJsonAtomic(ERROR_PATH, { pid: process.pid, code, message });
    try {
      await state.browser?.close();
      await state.persistent?.close();
    } catch {
      // nothing to clean
    }
    process.exit(1);
  }
}

main();
