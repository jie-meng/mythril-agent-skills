// Pure-function tests for browser-operator's lib.mjs.
// Run: node --test lib.test.mjs   (playwright is NOT needed)

import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";

import {
  BROWSERS,
  CliError,
  DEVICES,
  EXIT,
  boxPosition,
  cacheRoot,
  canAttach,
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
  parseEntry,
  parseXY,
  pickActiveTab,
  playwrightSearchDirs,
  profileDir,
  renderListing,
  requireAttachConsent,
  resolveBrowser,
  runtimeDir,
  sanitizeShotName,
  sliceText,
  stampName,
  stripHash,
  summarizeError,
  truncate,
  unquoteYaml,
  userDataDir,
} from "./lib.mjs";

// A trimmed real `page.ariaSnapshot({ mode: "ai", boxes: true })` output.
const SNAPSHOT = `- generic [active] [ref=e1] [box=8,8,1264,2382]:
  - navigation [ref=e2] [box=8,8,1264,18]:
    - link "Home" [ref=e3] [cursor=pointer] [box=8,8,39,18]:
      - /url: /home
    - link "Docs" [ref=e4] [cursor=pointer] [box=51,8,33,18]:
      - /url: /docs
  - main [ref=e5] [box=8,47,1264,2342]:
    - heading "Sign in" [level=1] [ref=e6] [box=8,47,1264,37]
    - paragraph [ref=e7] [box=8,106,1264,18]: Welcome back to Acme, please sign in.
    - generic [ref=e8] [box=8,140,1264,22]:
      - generic [ref=e9] [box=8,142,195,18]:
        - text: Email
        - textbox "Email" [ref=e10] [box=50,141,153,21]: x@y.z
      - generic [ref=e11] [box=207,142,218,18]:
        - text: Password
        - textbox "Password" [ref=e12] [box=273,141,153,21]: secret123
      - generic [ref=e13] [box=430,142,118,18]:
        - checkbox "Remember me" [checked] [ref=e14] [box=434,143,13,13]
        - text: Remember me
      - combobox "Lang" [ref=e15] [box=551,142,66,19]:
        - option "English" [box=0,0,0,0]
        - option "中文" [selected] [box=0,0,0,0]
      - button "Save" [ref=e16] [box=621,141,46,21]
      - button "Delete" [disabled] [ref=e17] [box=672,141,55,21]
    - generic [ref=e18] [cursor=pointer] [box=8,162,1264,18]: Clickable div
    - list [ref=e30] [box=8,200,300,40]:
      - listitem [ref=e31] [box=8,200,300,20]: Apple
      - listitem [ref=e32] [box=8,220,300,20]:
        - text: Banana
        - button "Buy" [ref=e33] [box=80,220,40,20]
    - paragraph [ref=e20] [box=8,2196,1264,18]: Bottom text
    - button "Far button" [ref=e21] [box=8,2369,77,21]
    - iframe [ref=e22] [box=89,600,304,154]:
      - button "In frame" [ref=f1e2] [box=8,8,65,21]`;

const VIEWPORT = { width: 1280, height: 800 };

function listing(opts = {}) {
  const tree = parseAriaSnapshot(SNAPSHOT);
  return renderListing(tree, { viewport: VIEWPORT, ...opts });
}

// ---------------------------------------------------------------------------
// Paths
// ---------------------------------------------------------------------------

test("cacheRoot follows the per-platform convention", () => {
  assert.equal(
    cacheRoot({ platform: "darwin", env: {}, home: "/Users/u" }),
    "/Users/u/Library/Caches/mythril-skills-cache",
  );
  assert.equal(
    cacheRoot({ platform: "linux", env: { XDG_CACHE_HOME: "/x" }, home: "/h" }),
    "/x/mythril-skills-cache",
  );
  assert.equal(
    cacheRoot({ platform: "linux", env: {}, home: "/h" }),
    "/h/.cache/mythril-skills-cache",
  );
  assert.equal(
    cacheRoot({ platform: "win32", env: { LOCALAPPDATA: "C:\\L" }, home: "C:\\U" }),
    join("C:\\L", "mythril-skills-cache"),
  );
});

test("runtime and profile dirs live under the skill cache dir", () => {
  const opts = { platform: "linux", env: {}, home: "/h" };
  assert.equal(runtimeDir(opts), "/h/.cache/mythril-skills-cache/browser-operator/runtime");
  assert.equal(
    profileDir("chrome", opts),
    "/h/.cache/mythril-skills-cache/browser-operator/profiles/chrome",
  );
  assert.deepEqual(playwrightSearchDirs({ cwd: "/proj", ...opts }), [runtimeDir(opts), "/proj"]);
});

// ---------------------------------------------------------------------------
// Devices and browsers
// ---------------------------------------------------------------------------

test("lookupDevice resolves presets, tolerates case, defaults to desktop", () => {
  assert.equal(lookupDevice("  IPhone-14 ").label, "iPhone 14");
  for (const empty of [undefined, null, "", "  "]) {
    assert.equal(lookupDevice(empty), DEVICES.desktop);
  }
});

test("lookupDevice throws a usage error listing valid names", () => {
  assert.throws(
    () => lookupDevice("ipone-14"),
    (err) => err instanceof CliError && err.code === EXIT.USAGE && /iphone-14/.test(err.message),
  );
});

test("touch device presets carry a mobile UA", () => {
  for (const [name, d] of Object.entries(DEVICES)) {
    if (d.hasTouch) {
      assert.ok(d.userAgent, name);
      assert.equal(d.isMobile, true, name);
    }
  }
});

test("resolveBrowser defaults to chrome and accepts aliases", () => {
  assert.equal(resolveBrowser(undefined), "chrome");
  assert.equal(resolveBrowser("MSEdge"), "edge");
  assert.equal(resolveBrowser("safari"), "webkit");
  assert.throws(() => resolveBrowser("netscape"), /Valid: chrome/);
});

test("attaching needs the user's confirmation", () => {
  const refused = parseArgs("start", ["--attach"]).flags;
  assert.throws(
    () => requireAttachConsent(refused, "Chrome"),
    (err) => err.code === EXIT.CONSENT && /Ask the user first/.test(err.message),
  );
  const confirmed = parseArgs("start", ["--attach", "--user-confirmed"]).flags;
  assert.doesNotThrow(() => requireAttachConsent(confirmed, "Chrome"));
});

test("only Chromium-family browsers can attach", () => {
  assert.ok(canAttach("chrome"));
  assert.ok(canAttach("edge"));
  assert.ok(canAttach("brave"));
  assert.ok(!canAttach("firefox"));
  assert.ok(!canAttach("webkit"));
  assert.equal(inspectUrl("chrome"), "chrome://inspect/#remote-debugging");
  assert.equal(inspectUrl("edge"), "edge://inspect/#remote-debugging");
  assert.equal(inspectUrl("firefox"), null);
});

test("userDataDir resolves per platform", () => {
  assert.equal(
    userDataDir("chrome", { platform: "darwin", env: {}, home: "/Users/u" }),
    "/Users/u/Library/Application Support/Google/Chrome",
  );
  assert.equal(
    userDataDir("edge", { platform: "linux", env: {}, home: "/h" }),
    "/h/.config/microsoft-edge",
  );
  assert.equal(
    userDataDir("chrome", { platform: "win32", env: { LOCALAPPDATA: "C:\\L" }, home: "C:\\U" }),
    join("C:\\L", "Google", "Chrome", "User Data"),
  );
  assert.equal(userDataDir("firefox", { platform: "darwin", env: {}, home: "/u" }), null);
});

test("executableCandidates expands %VARS%", () => {
  const c = executableCandidates("brave", { platform: "win32", env: { PROGRAMFILES: "C:\\PF" } });
  assert.ok(c[0].startsWith("C:\\PF/BraveSoftware"));
  assert.deepEqual(executableCandidates("chrome", { platform: "darwin", env: {} }), []);
});

test("every browser entry names a Playwright engine", () => {
  for (const [key, b] of Object.entries(BROWSERS)) {
    assert.ok(["chromium", "firefox", "webkit"].includes(b.engine), key);
  }
});

// ---------------------------------------------------------------------------
// Endpoints
// ---------------------------------------------------------------------------

test("parseDevToolsActivePort reads port and browser path", () => {
  assert.deepEqual(parseDevToolsActivePort("9222\n/devtools/browser/abc-123\n"), {
    port: 9222,
    path: "/devtools/browser/abc-123",
  });
  assert.deepEqual(parseDevToolsActivePort("9333"), { port: 9333, path: null });
  assert.equal(parseDevToolsActivePort(""), null);
  assert.equal(parseDevToolsActivePort("notaport\n/x"), null);
  assert.equal(parseDevToolsActivePort("70000\n/devtools/browser/x"), null);
});

test("parseCdpTarget accepts ports, host:port, http and ws URLs", () => {
  assert.deepEqual(parseCdpTarget("9222"), { kind: "port", port: 9222 });
  assert.deepEqual(parseCdpTarget("localhost:9333"), { kind: "http", url: "http://localhost:9333" });
  assert.deepEqual(parseCdpTarget("http://127.0.0.1:9222/"), {
    kind: "http",
    url: "http://127.0.0.1:9222",
  });
  assert.equal(parseCdpTarget("ws://127.0.0.1:9222/devtools/browser/x").kind, "ws");
  assert.throws(() => parseCdpTarget("nope"), (e) => e.code === EXIT.USAGE);
});

// ---------------------------------------------------------------------------
// Arguments
// ---------------------------------------------------------------------------

test("parseArgs handles flags, values, = form and --", () => {
  const a = parseArgs("click", ["--text", "Save", "--nth=2", "--double"]);
  assert.deepEqual(a.flags, { text: "Save", nth: 2, double: true });
  const t = parseArgs("type", ["hello", "world", "--into", "Search", "--enter"]);
  assert.deepEqual(t._, ["hello", "world"]);
  assert.equal(t.flags.into, "Search");
  const r = parseArgs("run", ["s.mjs", "--", "--not-a-flag"]);
  assert.deepEqual(r._, ["s.mjs", "--not-a-flag"]);
});

test("parseArgs rejects unknown flags, missing values and bad numbers", () => {
  assert.throws(() => parseArgs("click", ["--bogus"]), (e) => e.code === EXIT.USAGE && /--text/.test(e.message));
  assert.throws(() => parseArgs("click", ["--text"]), /needs a value/);
  assert.throws(() => parseArgs("click", ["--nth", "x"]), /must be a number/);
  assert.throws(() => parseArgs("click", ["--double=1"]), /takes no value/);
  assert.throws(() => parseArgs("nope", []), (e) => e.code === EXIT.USAGE);
});

test("parseXY, parseBox and normalizeRef validate input", () => {
  assert.deepEqual(parseXY("10, 20.5"), { x: 10, y: 20.5 });
  assert.throws(() => parseXY("10"), (e) => e.code === EXIT.USAGE);
  assert.deepEqual(parseBox("1,2,3,4"), { x: 1, y: 2, width: 3, height: 4 });
  assert.throws(() => parseBox("1,2,0,4"), /> 0/);
  assert.equal(normalizeRef("[e12]"), "e12");
  assert.equal(normalizeRef("ref=f1e2"), "f1e2");
  assert.throws(() => normalizeRef("12"), (e) => e.code === EXIT.USAGE);
});

// ---------------------------------------------------------------------------
// Snapshot parsing
// ---------------------------------------------------------------------------

test("parseEntry reads role, name, attributes and inline text", () => {
  const n = parseEntry('textbox "Email" [ref=e10] [box=50,141,153,21]: x@y.z');
  assert.equal(n.role, "textbox");
  assert.equal(n.name, "Email");
  assert.equal(n.attrs.ref, "e10");
  assert.deepEqual(n.attrs.box, { x: 50, y: 141, w: 153, h: 21 });
  assert.equal(n.text, "x@y.z");
  assert.deepEqual(parseEntry("/url: /docs"), { prop: "url", value: "/docs" });
  assert.equal(parseEntry("heading \"T\" [level=2] [ref=e1]").attrs.level, 2);
});

test("parseEntry copes with quotes, colons and escaped names", () => {
  const n = parseEntry('link "Say \\"hi\\": now" [ref=e3]: "a: b"');
  assert.equal(n.name, 'Say "hi": now');
  assert.equal(n.text, "a: b");
  const q = parseEntry("'button \"It''s: ok\" [ref=e9]'");
  assert.equal(q.name, "It's: ok");
  assert.equal(q.attrs.ref, "e9");
  assert.equal(unquoteYaml("'it''s'"), "it's");
});

test("parseAriaSnapshot builds the tree with props on their element", () => {
  const tree = parseAriaSnapshot(SNAPSHOT);
  const nav = tree.children[0].children[0];
  assert.equal(nav.role, "navigation");
  assert.equal(nav.children[0].props.url, "/home");
  assert.equal(tree.children[0].children[1].children.length, 8);
});

test("parseAriaSnapshot joins block-scalar continuation lines", () => {
  const tree = parseAriaSnapshot("- paragraph [ref=e1]: |\n    line one\n    line two");
  assert.equal(tree.children[0].text, "line one line two");
});

// ---------------------------------------------------------------------------
// Listing
// ---------------------------------------------------------------------------

test("renderListing shows elements in view with states and values", () => {
  const text = formatLines(listing().lines);
  assert.match(text, /^navigation:\n {2}\[e3\] link "Home" → \/home/);
  assert.match(text, /# Sign in/);
  assert.match(text, /Welcome back to Acme/);
  assert.match(text, /\[e10\] textbox "Email" = "x@y.z"/);
  assert.match(text, /\[e14\] checkbox "Remember me" checked/);
  assert.match(text, /\[e15\] combobox "Lang" = "中文"/);
  assert.match(text, /\[e17\] button "Delete" disabled/);
  assert.match(text, /\[e18\] clickable "Clickable div"/);
  assert.match(text, /iframe:\n {4}\[f1e2\] button "In frame"/);
});

test("renderListing never prints password values", () => {
  const masked = formatLines(listing({ passwordRefs: new Set(["e12"]) }).lines);
  assert.doesNotMatch(masked, /secret123/);
  assert.match(masked, /\[e12\] textbox "Password" = ••••/);
  // The name alone ("Password") is enough to mask, even without the ref set.
  assert.doesNotMatch(formatLines(listing().lines), /secret123/);
});

test("renderListing drops label text that repeats a sibling's name", () => {
  const lines = listing().lines.map((l) => l.text);
  assert.ok(!lines.includes("Email"));
  assert.ok(!lines.includes("Remember me"));
});

test("renderListing hides out-of-view elements and counts them", () => {
  const { lines, hidden } = listing();
  const text = formatLines(lines);
  assert.doesNotMatch(text, /Far button/);
  assert.doesNotMatch(text, /Bottom text/);
  assert.equal(hidden.below, 1);
  assert.match(hiddenFooter(hidden), /1 below/);
  assert.equal(hiddenFooter({ above: 0, below: 0, side: 0 }), "");
});

test("renderListing --all lists everything and marks off-screen lines", () => {
  const text = formatLines(listing({ all: true }).lines);
  assert.match(text, /\[e21\] button "Far button" \(below\)/);
  assert.match(text, /Bottom text \(below\)/);
});

test("renderListing turns list items into bullets", () => {
  const text = formatLines(listing().lines);
  assert.match(text, /list:\n {4}• Apple\n {4}• Banana\n {6}\[e33\] button "Buy"/);
});

test("renderListing truncates long text unless maxText is 0", () => {
  const long = "x".repeat(400);
  const tree = parseAriaSnapshot(`- paragraph [ref=e1] [box=0,0,10,10]: ${long}`);
  const cut = renderListing(tree, { viewport: VIEWPORT }).lines[0].text;
  assert.equal(cut.length, 160);
  const full = renderListing(tree, { viewport: VIEWPORT, maxText: 0 }).lines[0].text;
  assert.equal(full.length, 400);
});

test("renderListing summarizes table rows", () => {
  const tree = parseAriaSnapshot(`- table [ref=e1] [box=0,0,100,40]:
  - row "Name Qty" [ref=e2] [box=0,0,100,20]:
    - columnheader "Name" [ref=e3] [box=0,0,50,20]
    - columnheader "Qty" [ref=e4] [box=50,0,50,20]
  - row "Pen 3" [ref=e5] [box=0,20,100,20]:
    - cell "Pen" [ref=e6] [box=0,20,50,20]
    - cell "3" [ref=e7] [box=50,20,50,20]`);
  const text = formatLines(renderListing(tree, { viewport: VIEWPORT }).lines);
  assert.equal(text, "table:\n  row: Name | Qty\n  row: Pen | 3");
});

test("formatElement shows focus only on fields, and role for plain nodes", () => {
  const field = parseEntry('textbox "Q" [active] [ref=e1]');
  field.children = [];
  assert.match(formatElement(field), /focused/);
  const button = parseEntry('button "Go" [active] [ref=e2]');
  button.children = [];
  assert.doesNotMatch(formatElement(button), /focused/);
  const para = parseEntry("paragraph [ref=e3]: Hello");
  para.children = [];
  assert.equal(formatElement(para), '[e3] paragraph "Hello"');
});

test("boxPosition classifies boxes against the viewport", () => {
  assert.equal(boxPosition({ x: 0, y: 0, w: 10, h: 10 }, VIEWPORT), "in");
  assert.equal(boxPosition({ x: 0, y: -20, w: 10, h: 10 }, VIEWPORT), "above");
  assert.equal(boxPosition({ x: 0, y: 900, w: 10, h: 10 }, VIEWPORT), "below");
  assert.equal(boxPosition({ x: 1400, y: 0, w: 10, h: 10 }, VIEWPORT), "side");
  assert.equal(boxPosition(null, VIEWPORT), "in");
});

// ---------------------------------------------------------------------------
// Diff
// ---------------------------------------------------------------------------

test("diffLines is a multiset diff", () => {
  const d = diffLines(["a", "b", "b", "c"], ["b", "c", "d"]);
  assert.deepEqual(d.added, ["d"]);
  assert.deepEqual(d.removed, ["a", "b"]);
  assert.deepEqual(diffLines(["x"], ["x"]), { added: [], removed: [] });
});

test("formatDiff caps each side", () => {
  const d = { added: ["1", "2", "3"], removed: ["z"] };
  assert.equal(formatDiff(d, 2), "  + 1\n  + 2\n  + … 1 more\n  - z");
});

test("isNewPage: URL change (ignoring #hash) or most lines replaced", () => {
  const diff = { added: [], removed: [] };
  assert.ok(isNewPage({ urlBefore: "http://a/x", urlAfter: "http://a/y", diff, beforeCount: 1, afterCount: 1 }));
  assert.ok(!isNewPage({ urlBefore: "http://a/x#1", urlAfter: "http://a/x#2", diff, beforeCount: 1, afterCount: 1 }));
  const big = { added: Array(10).fill("n"), removed: Array(10).fill("o") };
  assert.ok(isNewPage({ urlBefore: "u", urlAfter: "u", diff: big, beforeCount: 10, afterCount: 10 }));
  const small = { added: ["n"], removed: ["o"] };
  assert.ok(!isNewPage({ urlBefore: "u", urlAfter: "u", diff: small, beforeCount: 10, afterCount: 10 }));
  assert.equal(stripHash("http://a/b#c"), "http://a/b");
});

// ---------------------------------------------------------------------------
// Matching
// ---------------------------------------------------------------------------

test("matchNodes ranks exact names first and prefers interactive elements", () => {
  const tree = parseAriaSnapshot(SNAPSHOT);
  const save = matchNodes(tree, { text: "save" }, { viewport: VIEWPORT });
  assert.equal(save[0].ref, "e16");
  assert.equal(save[0].score, 0);
  const apple = matchNodes(tree, { text: "Apple" }, { viewport: VIEWPORT });
  assert.equal(apple[0].ref, "e31");
  assert.equal(apple[0].interactive, false);
});

test("matchNodes resolves label text to the owning element", () => {
  const tree = parseAriaSnapshot(SNAPSHOT);
  const div = matchNodes(tree, { text: "Clickable" });
  assert.equal(div[0].ref, "e18");
  assert.equal(div[0].interactive, true);
});

test("matchNodes honours --exact, --role, iframes and zero boxes", () => {
  const tree = parseAriaSnapshot(SNAPSHOT);
  assert.equal(matchNodes(tree, { text: "Sav", exact: true }).length, 0);
  assert.equal(matchNodes(tree, { text: "Home", role: "button" }).length, 0);
  assert.equal(matchNodes(tree, { text: "In frame" })[0].ref, "f1e2");
  // Options of a closed <select> have zero boxes: not targets.
  assert.equal(matchNodes(tree, { text: "English" }).length, 0);
});

test("chooseMatch picks a single best, the only one in view, or nth", () => {
  const c = (ref, score, position, order) => ({ ref, score, position, order, role: "button", label: ref, interactive: true });
  assert.equal(chooseMatch([c("e1", 0, "in", 1)]).pick.ref, "e1");
  assert.equal(chooseMatch([c("e1", 0, "below", 1), c("e2", 0, "in", 2)]).pick.ref, "e2");
  const amb = chooseMatch([c("e1", 0, "in", 1), c("e2", 0, "in", 2), c("e3", 3, "in", 3)]);
  assert.deepEqual(amb.ambiguous.map((x) => x.ref), ["e1", "e2"]);
  assert.equal(chooseMatch([c("e1", 0, "in", 1), c("e2", 0, "in", 2)], 2).pick.ref, "e2");
  assert.ok(chooseMatch([]).none);
  assert.match(formatCandidates(amb.ambiguous), /1\. \[e1\] button "e1"/);
});

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------

test("pickActiveTab picks the tab that was visible before attaching", () => {
  const bg = { n: 9, last: "visible", age: 700 }; // turned visible on attach
  const front = { n: 13, last: "visible", age: 212000 };
  assert.deepEqual(pickActiveTab([bg, front, bg], 100), { index: 1 });
  // Two windows, each with a front tab.
  assert.deepEqual(pickActiveTab([front, bg, front], 100), { ambiguous: [0, 2] });
});

test("pickActiveTab ignores full buffers, missing entries and silent tabs", () => {
  const full = { n: 50, last: "visible", age: 68000000 }; // stale: buffer capped
  const front = { n: 13, last: "visible", age: 212000 };
  assert.deepEqual(pickActiveTab([full, front, null, { n: 0, last: null, age: 0 }], 100), { index: 1 });
  assert.deepEqual(pickActiveTab([full, null], 100), { none: true });
  // A tab hidden before attaching is not the front tab.
  assert.deepEqual(pickActiveTab([{ n: 4, last: "hidden", age: 90000 }], 100), { none: true });
  // The margin covers the attach itself.
  assert.deepEqual(pickActiveTab([{ n: 3, last: "visible", age: 2500 }], 100), { none: true });
});

test("findTab and formatTabs", () => {
  const tabs = [
    { title: "GitHub", url: "https://github.com/" },
    { title: "Docs", url: "https://docs.example.com/" },
    { title: "Docs 2", url: "https://example.com/docs" },
  ];
  assert.deepEqual(findTab(tabs, "github"), { index: 0 });
  assert.deepEqual(findTab(tabs, "docs"), { ambiguous: [1, 2] });
  assert.ok(findTab(tabs, "zzz").none);
  assert.match(formatTabs(tabs, 1), /^ {2}\[1\] GitHub — https:\/\/github.com\/\n\* \[2\] Docs/);
});

// ---------------------------------------------------------------------------
// Misc
// ---------------------------------------------------------------------------

test("summarizeError keeps the first line and the blocking reason", () => {
  const err = new Error(
    "locator.click: Timeout 8000ms exceeded.\nCall log:\n  - waiting for locator\n  - <div class=\"overlay\"></div> intercepts pointer events\n  - retrying",
  );
  assert.equal(
    summarizeError(err),
    'locator.click: Timeout 8000ms exceeded.\n  <div class="overlay"></div> intercepts pointer events',
  );
  assert.equal(summarizeError(new Error("plain")), "plain");
});

test("cleanText and sliceText", () => {
  assert.equal(cleanText("  a  \n\n\n\n b\t\tc "), "a\n\nb c");
  const s = sliceText("abcdefghij", 3, 4);
  assert.deepEqual(s, { chunk: "defg", from: 3, to: 7, total: 10, more: true });
  assert.equal(sliceText("abc", 0, 10).more, false);
});

test("truncate, stampName and sanitizeShotName", () => {
  assert.equal(truncate("a   b", 10), "a b");
  assert.equal(truncate("abcdef", 4), "abc…");
  assert.equal(truncate("abc", 0), "abc");
  assert.equal(stampName("session", new Date(2026, 10, 7, 15, 3, 9)), "session-20261107-150309");
  assert.equal(sanitizeShotName("t1 (after) tap!"), "t1-after-tap");
  assert.equal(sanitizeShotName("///"), "shot");
});
