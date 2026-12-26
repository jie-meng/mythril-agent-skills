#!/usr/bin/env node
// browser-operator CLI — operate a web browser from the shell, one command at
// a time, with compact text output instead of screenshots.
//
//   node browser.mjs setup [chromium] [firefox] [webkit]
//   node browser.mjs doctor
//   node browser.mjs start --attach --user-confirmed [--browser chrome] [--tab TEXT]
//   node browser.mjs start --launch [--browser chrome|edge|brave|chromium|firefox|webkit]
//                          [--url URL] [--device iphone-14] [--headless] [--fresh]
//   node browser.mjs ui | click --text "Save" | type "hi" --into "Search" | …
//   node browser.mjs stop
//
// `start` spawns daemon.mjs, which keeps one live connection to the browser
// (an attached Chrome asks the user to "Allow" each new connection, so it must
// not reconnect per command). Every other command is sent to that daemon over
// a token-protected 127.0.0.1 socket. See SKILL.md for the full command list.

import { spawn, spawnSync } from "node:child_process";
import { createConnection } from "node:net";
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import {
  BROWSERS,
  COMMANDS,
  CliError,
  EXIT,
  canAttach,
  inspectUrl,
  lookupDevice,
  parseArgs,
  parseCdpTarget,
  parseDevToolsActivePort,
  playwrightSearchDirs,
  requireAttachConsent,
  resolveBrowser,
  runtimeDir,
  skillCacheDir,
  userDataDir,
} from "./lib.mjs";

const SCRIPT_DIR = dirname(fileURLToPath(import.meta.url));
const CACHE = skillCacheDir();
const SESSION_PATH = join(CACHE, "session.json");
const ERROR_PATH = join(CACHE, "start-error.json");
const LOG_PATH = join(CACHE, "daemon.log");
const LOCAL = new Set(["setup", "doctor", "start", "stop", "help"]);

function print(text) {
  if (text) process.stdout.write(`${text}\n`);
}

function pidAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err?.code === "EPERM";
  }
}

/** The running session, or null (a stale session file is removed). */
function readSession() {
  let s;
  try {
    s = JSON.parse(readFileSync(SESSION_PATH, "utf8"));
  } catch {
    return null;
  }
  if (!s?.pid || !pidAlive(s.pid)) {
    rmSync(SESSION_PATH, { force: true });
    return null;
  }
  return s;
}

function noSession() {
  return new CliError(
    "No browser session. Start one first:\n" +
      "  start --launch   (a browser this skill opens)\n" +
      "  start --attach   (the user's own Chrome — ask them first)",
    EXIT.NO_SESSION,
  );
}

/** Send one command to the daemon; resolves { code, out }. */
function request(session, cmd, argv) {
  return new Promise((resolve, reject) => {
    const socket = createConnection(session.port, "127.0.0.1");
    let buf = "";
    socket.setEncoding("utf8");
    socket.on("connect", () => {
      socket.write(`${JSON.stringify({ token: session.token, cmd, argv, cwd: process.cwd() })}\n`);
    });
    socket.on("data", (d) => {
      buf += d;
    });
    socket.on("end", () => {
      try {
        resolve(JSON.parse(buf.trim()));
      } catch {
        reject(new CliError(`Bad reply from the session daemon (see ${LOG_PATH}).`));
      }
    });
    socket.on("error", (err) => {
      if (err?.code === "ECONNREFUSED") {
        rmSync(SESSION_PATH, { force: true });
        reject(noSession());
      } else reject(new CliError(`Session daemon unreachable: ${err?.message ?? err}`));
    });
  });
}

function playwrightInstalled() {
  for (const dir of playwrightSearchDirs()) {
    try {
      createRequire(join(dir, "package.json")).resolve("playwright");
      return true;
    } catch {
      // next
    }
  }
  return false;
}

function loadPlaywright() {
  for (const dir of playwrightSearchDirs()) {
    try {
      return createRequire(join(dir, "package.json"))("playwright");
    } catch {
      // next
    }
  }
  return null;
}

// ---------------------------------------------------------------------------
// setup / doctor
// ---------------------------------------------------------------------------

function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, {
    stdio: "inherit",
    shell: process.platform === "win32",
    ...opts,
  });
  if (r.status !== 0) {
    throw new CliError(`Command failed: ${cmd} ${args.join(" ")}`, EXIT.ERROR);
  }
}

function setup(args) {
  const engines = args._.map((e) => e.toLowerCase());
  for (const e of engines) {
    if (!["chromium", "firefox", "webkit"].includes(e)) {
      throw new CliError(`setup: unknown engine '${e}' (chromium, firefox, webkit).`, EXIT.USAGE);
    }
  }
  const dir = runtimeDir();
  mkdirSync(dir, { recursive: true });
  if (!existsSync(join(dir, "package.json"))) run("npm", ["init", "-y"], { cwd: dir, stdio: "ignore" });
  print(`Installing playwright into ${dir} …`);
  run("npm", ["install", "--no-audit", "--no-fund", "playwright"], { cwd: dir });
  if (engines.length) {
    const cli = join(dir, "node_modules", "playwright", "cli.js");
    print(`Downloading Playwright browser builds: ${engines.join(", ")} …`);
    run(process.execPath, [cli, "install", ...engines], { cwd: dir });
  }
  print(
    `Setup complete. Runtime: ${dir}\n` +
      "Attaching to the user's Chrome and `start --launch` with an installed Chrome or Edge " +
      "need no browser download; run `setup chromium|firefox|webkit` only for those engines.",
  );
}

function probePort(port) {
  return new Promise((resolve) => {
    const s = createConnection(port, "127.0.0.1");
    const done = (v) => {
      s.destroy();
      resolve(v);
    };
    s.once("connect", () => done(true));
    s.once("error", () => done(false));
    setTimeout(() => done(false), 1000);
  });
}

async function attachStatus(key) {
  const dir = userDataDir(key);
  if (!dir || !existsSync(dir)) return null; // not installed / never run
  let note;
  try {
    const parsed = parseDevToolsActivePort(readFileSync(join(dir, "DevToolsActivePort"), "utf8"));
    if (parsed && (await probePort(parsed.port))) return `remote debugging ON (port ${parsed.port})`;
    note = "remote debugging OFF (stale port file — browser closed or switch off)";
  } catch (err) {
    if (err?.code !== "ENOENT") {
      // macOS may block reading another app's data; the port still answers.
      if (await probePort(9222)) return "remote debugging likely ON (port 9222 answers)";
      return `remote debugging OFF? (port file unreadable: ${err?.code}) → turn on at ${inspectUrl(key)}`;
    }
    note = "remote debugging OFF";
  }
  return `${note} → turn on at ${inspectUrl(key)}`;
}

async function doctor(args) {
  const lines = [];
  const major = Number(process.versions.node.split(".")[0]);
  lines.push(`node ${process.versions.node}${major < 18 ? "  ✗ needs >= 18" : "  ✓"}`);
  const pw = loadPlaywright();
  if (!pw) {
    lines.push(`playwright: NOT INSTALLED → node ${join(SCRIPT_DIR, "browser.mjs")} setup`);
  } else {
    let version = "?";
    try {
      version = createRequire(join(runtimeDir(), "package.json"))("playwright/package.json").version;
    } catch {
      // version unknown (resolved from cwd)
    }
    lines.push(`playwright ${version}  ✓`);
    for (const engine of ["chromium", "firefox", "webkit"]) {
      let ok = false;
      try {
        ok = existsSync(pw[engine].executablePath());
      } catch {
        ok = false;
      }
      lines.push(`  ${engine} build: ${ok ? "downloaded ✓" : `not downloaded (setup ${engine})`}`);
    }
  }
  const only = args.flags.browser ? resolveBrowser(args.flags.browser) : null;
  for (const key of Object.keys(BROWSERS)) {
    if (only && key !== only) continue;
    if (!canAttach(key) || BROWSERS[key].bundled) continue;
    const status = await attachStatus(key);
    if (status) lines.push(`${BROWSERS[key].label}: ${status}`);
    else if (only) lines.push(`${BROWSERS[key].label}: not found (no profile directory)`);
  }
  if (await probePort(9222)) lines.push("port 9222: a browser is listening");
  const s = readSession();
  lines.push(s ? `session: running (${s.mode}, ${s.browser}, pid ${s.pid})` : "session: none");
  print(lines.join("\n"));
}

// ---------------------------------------------------------------------------
// start / stop
// ---------------------------------------------------------------------------

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function tailLog(n = 15) {
  try {
    return readFileSync(LOG_PATH, "utf8").trim().split("\n").slice(-n).join("\n");
  } catch {
    return "";
  }
}

async function start(args) {
  const f = args.flags;
  if (f.attach && f.launch) throw new CliError("Use --attach or --launch, not both.", EXIT.USAGE);
  const mode = f.attach ? "attach" : "launch";
  const browserKey = resolveBrowser(f.browser);
  if (f.cdp !== undefined) parseCdpTarget(f.cdp); // validate early
  if (f.device !== undefined) lookupDevice(f.device);

  if (mode === "attach") {
    if (!canAttach(browserKey)) {
      throw new CliError(
        `${BROWSERS[browserKey].label} cannot be attached to (only Chromium-family browsers: ` +
          "chrome, edge, brave, chromium). Use --launch for it.",
        EXIT.USAGE,
      );
    }
    for (const flag of ["device", "headless", "fresh", "landscape", "video", "executable"]) {
      if (f[flag] !== undefined) {
        throw new CliError(`--${flag} only applies to --launch (attach uses the user's browser as is).`, EXIT.USAGE);
      }
    }
    requireAttachConsent(f, BROWSERS[browserKey].label);
  } else if (f.cdp !== undefined || f.tab !== undefined || f["user-confirmed"]) {
    throw new CliError("--cdp, --tab and --user-confirmed only apply to --attach.", EXIT.USAGE);
  }

  const existing = readSession();
  if (existing) {
    const res = await request(existing, "status", []);
    if (existing.mode === mode && existing.browser === browserKey && f.url === undefined) {
      print(`A session is already running — keep using it (or \`stop\` first to restart).\n${res.out}`);
      return EXIT.OK;
    }
    throw new CliError(
      `Another session is running (${existing.mode}, ${existing.browser}). Run \`stop\` first.\n${res.out}`,
      EXIT.ERROR,
    );
  }

  if (!playwrightInstalled()) {
    throw new CliError(
      `SETUP NEEDED (playwright): run \`node ${join(SCRIPT_DIR, "browser.mjs")} setup\` ` +
        `(installs into ${runtimeDir()}; nothing is added to the current project).`,
      EXIT.SETUP,
    );
  }

  mkdirSync(CACHE, { recursive: true });
  rmSync(ERROR_PATH, { force: true });
  const connectTimeoutSec = f.timeout ?? 90;
  const config = {
    mode,
    browserKey,
    cdp: f.cdp,
    url: f.url,
    tab: f.tab,
    device: f.device,
    landscape: Boolean(f.landscape),
    headless: Boolean(f.headless),
    fresh: Boolean(f.fresh),
    video: Boolean(f.video),
    evidenceDir: f["evidence-dir"],
    executable: f.executable,
    idleMinutes: f["idle-minutes"] ?? 30,
    connectTimeoutSec,
    cwd: process.cwd(),
    sessionPath: SESSION_PATH,
    errorPath: ERROR_PATH,
  };
  const logFd = openSync(LOG_PATH, "w");
  const child = spawn(process.execPath, [join(SCRIPT_DIR, "daemon.mjs"), JSON.stringify(config)], {
    detached: true,
    stdio: ["ignore", logFd, logFd],
    windowsHide: true,
  });
  child.unref();
  closeSync(logFd);

  const deadline = Date.now() + (connectTimeoutSec + 30) * 1000;
  while (Date.now() < deadline) {
    await sleep(200);
    if (existsSync(ERROR_PATH)) {
      const err = JSON.parse(readFileSync(ERROR_PATH, "utf8"));
      rmSync(ERROR_PATH, { force: true });
      throw new CliError(err.message, err.code ?? EXIT.ERROR);
    }
    const s = readSession();
    if (s && s.pid === child.pid) {
      const res = await request(s, "__started", []);
      print(res.out);
      return res.code;
    }
    if (!pidAlive(child.pid)) {
      throw new CliError(`The session daemon exited during start. Log:\n${tailLog()}`, EXIT.ERROR);
    }
  }
  try {
    process.kill(child.pid);
  } catch {
    // already gone
  }
  throw new CliError(`Timed out starting the session. Log:\n${tailLog()}`, EXIT.ERROR);
}

async function stop() {
  const s = readSession();
  if (!s) {
    print("No session running.");
    return EXIT.OK;
  }
  const res = await request(s, "stop", []).catch(() => ({ code: EXIT.OK, out: "stopped" }));
  for (let i = 0; i < 50 && pidAlive(s.pid); i++) await sleep(100);
  print(res.out);
  return EXIT.OK;
}

function help() {
  const rows = Object.entries(COMMANDS).map(([name, spec]) => {
    const flags = [...spec.bool, ...spec.string, ...spec.number].map((x) => `--${x}`).join(" ");
    return `  ${name} ${spec.args}${flags ? `   [${flags}]` : ""}`;
  });
  print(
    "usage: node browser.mjs <command> [args]\n" +
      `${rows.join("\n")}\n` +
      "Exit codes: 0 ok, 1 error, 2 usage, 3 ambiguous (ask/narrow), 4 setup needed, 5 no session.",
  );
}

async function main() {
  const [cmd, ...argv] = process.argv.slice(2);
  if (!cmd || cmd === "help" || cmd === "--help" || cmd === "-h") {
    help();
    return EXIT.OK;
  }
  const args = parseArgs(cmd, argv); // validates flags for every command
  if (LOCAL.has(cmd)) {
    if (cmd === "setup") return setup(args) ?? EXIT.OK;
    if (cmd === "doctor") return (await doctor(args)) ?? EXIT.OK;
    if (cmd === "start") return start(args);
    if (cmd === "stop") return stop();
  }
  const s = readSession();
  if (!s) throw noSession();
  const res = await request(s, cmd, argv);
  print(res.out);
  return res.code;
}

main().then(
  (code) => process.exit(code ?? EXIT.OK),
  (err) => {
    if (err instanceof CliError) {
      process.stderr.write(`${err.message}\n`);
      process.exit(err.code);
    }
    process.stderr.write(`${err?.stack ?? err}\n`);
    process.exit(EXIT.ERROR);
  },
);
