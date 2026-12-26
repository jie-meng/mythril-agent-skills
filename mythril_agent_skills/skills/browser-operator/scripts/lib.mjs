// browser-operator — pure helpers shared by the CLI (browser.mjs), the daemon
// (daemon.mjs) and the unit tests (lib.test.mjs).
//
// Nothing in this module imports playwright, opens a socket or launches a
// process, so `node --test lib.test.mjs` runs on any machine with Node >= 18.
//
// The page listing is built from Playwright's AI aria snapshot
// (`page.ariaSnapshot({ mode: "ai", boxes: true })`): a YAML-like tree whose
// elements carry stable `[ref=eN]` ids and viewport boxes. parseAriaSnapshot
// turns it into a tree, renderListing turns the tree into the compact text the
// agent reads, and matchNodes resolves `--text` targets against it.

import { homedir } from "node:os";
import { join } from "node:path";

export const SKILL_NAME = "browser-operator";

/** Exit codes shared by the CLI and the daemon (documented in SKILL.md). */
export const EXIT = {
  OK: 0,
  ERROR: 1,
  USAGE: 2,
  AMBIGUOUS: 3,
  SETUP: 4,
  NO_SESSION: 5,
  CONSENT: 6,
};

/** An error that carries the exit code the CLI should end with. */
export class CliError extends Error {
  constructor(message, code = EXIT.ERROR) {
    super(message);
    this.code = code;
  }
}

// ---------------------------------------------------------------------------
// Cache paths
// ---------------------------------------------------------------------------

/** Per-user mythril-skills-cache root (same rules as the Python skills).
 * All inputs injectable for tests. */
export function cacheRoot({
  platform = process.platform,
  env = process.env,
  home = homedir(),
} = {}) {
  if (platform === "darwin") {
    return join(home, "Library", "Caches", "mythril-skills-cache");
  }
  if (platform === "win32") {
    const base = env.LOCALAPPDATA || join(home, "AppData", "Local");
    return join(base, "mythril-skills-cache");
  }
  const base = env.XDG_CACHE_HOME || join(home, ".cache");
  return join(base, "mythril-skills-cache");
}

/** `<cache>/browser-operator`: session file, daemon log, runtime, profiles. */
export function skillCacheDir(opts = {}) {
  return join(cacheRoot(opts), SKILL_NAME);
}

/** Directory `setup` installs playwright into. */
export function runtimeDir(opts = {}) {
  return join(skillCacheDir(opts), "runtime");
}

/** Directories searched for `playwright`, in order: the skill runtime dir,
 * then `cwd` (a project that already ships playwright). */
export function playwrightSearchDirs({ cwd = process.cwd(), ...opts } = {}) {
  return [runtimeDir(opts), cwd];
}

/** Persistent browser profile used by `start --launch` (keeps logins). */
export function profileDir(browserKey, opts = {}) {
  return join(skillCacheDir(opts), "profiles", browserKey);
}

// ---------------------------------------------------------------------------
// Devices (launch mode emulation)
// ---------------------------------------------------------------------------

/** Device presets. `hasTouch` + real UA matter: touch emulation without a
 * touch UA misreports mobile behavior. */
export const DEVICES = {
  desktop: {
    label: "Desktop 1280x800",
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1,
    isMobile: false,
    hasTouch: false,
    userAgent: null,
  },
  "iphone-14": {
    label: "iPhone 14",
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 3,
    isMobile: true,
    hasTouch: true,
    userAgent:
      "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
  },
  "iphone-se": {
    label: "iPhone SE (3rd gen)",
    viewport: { width: 375, height: 667 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    userAgent:
      "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
  },
  "pixel-7": {
    label: "Pixel 7",
    viewport: { width: 412, height: 915 },
    deviceScaleFactor: 2.625,
    isMobile: true,
    hasTouch: true,
    userAgent:
      "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/116.0.0.0 Mobile Safari/537.36",
  },
  ipad: {
    label: "iPad (9th gen)",
    viewport: { width: 810, height: 1080 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    userAgent:
      "Mozilla/5.0 (iPad; CPU OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
  },
};

/** Resolve a device preset by name. Empty/undefined → desktop. Unknown names
 * throw (a silent desktop fallback would make touch checks lie). */
export function lookupDevice(name) {
  if (name === undefined || name === null || String(name).trim() === "") {
    return DEVICES.desktop;
  }
  const key = String(name).trim().toLowerCase();
  const device = DEVICES[key];
  if (!device) {
    throw new CliError(
      `Unknown device '${name}'. Valid devices: ${Object.keys(DEVICES).join(", ")}`,
      EXIT.USAGE,
    );
  }
  return device;
}

// ---------------------------------------------------------------------------
// Browsers
// ---------------------------------------------------------------------------

/** Supported browsers. `engine` is the Playwright browser type; `channel`
 * launches an installed branded build; `executables` locate browsers that
 * have no Playwright channel; `dataDir` is the default user data dir (where
 * DevToolsActivePort appears once remote debugging is on), per platform:
 * darwin is under ~/Library/Application Support, linux under
 * $XDG_CONFIG_HOME (~/.config), win32 under %LOCALAPPDATA%. `scheme` builds
 * the remote-debugging settings page; browsers without one cannot attach. */
export const BROWSERS = {
  chrome: {
    label: "Google Chrome",
    engine: "chromium",
    channel: "chrome",
    scheme: "chrome",
    dataDir: {
      darwin: "Google/Chrome",
      linux: "google-chrome",
      win32: "Google/Chrome/User Data",
    },
  },
  "chrome-beta": {
    label: "Google Chrome Beta",
    engine: "chromium",
    channel: "chrome-beta",
    scheme: "chrome",
    dataDir: {
      darwin: "Google/Chrome Beta",
      linux: "google-chrome-beta",
      win32: "Google/Chrome Beta/User Data",
    },
  },
  "chrome-canary": {
    label: "Google Chrome Canary",
    engine: "chromium",
    channel: "chrome-canary",
    scheme: "chrome",
    dataDir: {
      darwin: "Google/Chrome Canary",
      linux: "google-chrome-canary",
      win32: "Google/Chrome SxS/User Data",
    },
  },
  edge: {
    label: "Microsoft Edge",
    engine: "chromium",
    channel: "msedge",
    scheme: "edge",
    dataDir: {
      darwin: "Microsoft Edge",
      linux: "microsoft-edge",
      win32: "Microsoft/Edge/User Data",
    },
  },
  brave: {
    label: "Brave",
    engine: "chromium",
    scheme: "brave",
    executables: {
      darwin: ["/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"],
      linux: ["/usr/bin/brave-browser", "/usr/bin/brave", "/snap/bin/brave"],
      win32: [
        "%PROGRAMFILES%/BraveSoftware/Brave-Browser/Application/brave.exe",
        "%LOCALAPPDATA%/BraveSoftware/Brave-Browser/Application/brave.exe",
      ],
    },
    dataDir: {
      darwin: "BraveSoftware/Brave-Browser",
      linux: "BraveSoftware/Brave-Browser",
      win32: "BraveSoftware/Brave-Browser/User Data",
    },
  },
  chromium: {
    label: "Chromium (Playwright build)",
    engine: "chromium",
    bundled: true,
    scheme: "chrome",
    dataDir: { darwin: "Chromium", linux: "chromium", win32: "Chromium/User Data" },
  },
  firefox: { label: "Firefox (Playwright build)", engine: "firefox", bundled: true },
  webkit: {
    label: "WebKit (Playwright build, Safari's engine)",
    engine: "webkit",
    bundled: true,
  },
};

const BROWSER_ALIASES = {
  "google-chrome": "chrome",
  msedge: "edge",
  "microsoft-edge": "edge",
  ff: "firefox",
  safari: "webkit",
};

/** Resolve a browser name (case-insensitive, aliases allowed). Empty → chrome. */
export function resolveBrowser(name) {
  if (name === undefined || name === null || String(name).trim() === "") {
    return "chrome";
  }
  const key = String(name).trim().toLowerCase();
  const resolved = BROWSER_ALIASES[key] ?? key;
  if (!BROWSERS[resolved]) {
    throw new CliError(
      `Unknown browser '${name}'. Valid: ${Object.keys(BROWSERS).join(", ")}`,
      EXIT.USAGE,
    );
  }
  return resolved;
}

/** Refuse to touch the user's own browser unless the caller states that the
 * user agreed to it. */
export function requireAttachConsent(flags, label) {
  if (flags["user-confirmed"]) return;
  throw new CliError(
    `CONFIRMATION NEEDED: --attach takes control of the user's own ${label}, with their open ` +
      "tabs and logged-in accounts.\n" +
      "Ask the user first and wait for their answer. Only after an explicit yes, add " +
      "--user-confirmed. If they decline or do not answer, do not attach; `start --launch` " +
      "opens a separate browser instead.",
    EXIT.CONSENT,
  );
}

/** True when the browser can be attached to over CDP (Chromium family with a
 * remote-debugging page). */
export function canAttach(browserKey) {
  const b = BROWSERS[browserKey];
  return Boolean(b && b.engine === "chromium" && b.scheme);
}

/** The settings page the user opens to turn remote debugging on. */
export function inspectUrl(browserKey) {
  const b = BROWSERS[browserKey];
  return b?.scheme ? `${b.scheme}://inspect/#remote-debugging` : null;
}

/** Default user data dir of a browser, or null when unknown. */
export function userDataDir(
  browserKey,
  { platform = process.platform, env = process.env, home = homedir() } = {},
) {
  const rel = BROWSERS[browserKey]?.dataDir?.[platform];
  if (!rel) return null;
  if (platform === "darwin") {
    return join(home, "Library", "Application Support", ...rel.split("/"));
  }
  if (platform === "win32") {
    const base = env.LOCALAPPDATA || join(home, "AppData", "Local");
    return join(base, ...rel.split("/"));
  }
  const base = env.XDG_CONFIG_HOME || join(home, ".config");
  return join(base, ...rel.split("/"));
}

/** Candidate executable paths for browsers without a Playwright channel,
 * with %VAR% expanded from `env`. */
export function executableCandidates(
  browserKey,
  { platform = process.platform, env = process.env } = {},
) {
  const list = BROWSERS[browserKey]?.executables?.[platform] ?? [];
  return list.map((p) =>
    p.replace(/%([A-Z_]+)%/g, (_, v) => env[v] ?? `%${v}%`),
  );
}

/** Parse a DevToolsActivePort file: line 1 is the port, line 2 the browser
 * websocket path. Returns { port, path } or null when malformed. */
export function parseDevToolsActivePort(text) {
  const lines = String(text ?? "")
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  const port = Number(lines[0]);
  if (!Number.isInteger(port) || port < 1 || port > 65535) return null;
  const path = lines[1] && lines[1].startsWith("/devtools/browser") ? lines[1] : null;
  return { port, path };
}

/** Normalize a `--cdp` value: a port ("9222"), host:port, http(s) or ws(s)
 * URL. Returns { kind: "port"|"http"|"ws", port?, url? }. */
export function parseCdpTarget(value) {
  const v = String(value ?? "").trim();
  if (/^\d+$/.test(v)) {
    const port = Number(v);
    if (port >= 1 && port <= 65535) return { kind: "port", port };
  }
  if (/^wss?:\/\//i.test(v)) return { kind: "ws", url: v };
  if (/^https?:\/\//i.test(v)) return { kind: "http", url: v.replace(/\/+$/, "") };
  if (/^[\w.-]+:\d+$/.test(v)) return { kind: "http", url: `http://${v}` };
  throw new CliError(
    `Invalid --cdp '${value}'. Use a port (9222), http://host:port or ws://… URL.`,
    EXIT.USAGE,
  );
}

// ---------------------------------------------------------------------------
// Arguments
// ---------------------------------------------------------------------------

/** Flag specs per command. Types: bool, string, number. The client validates
 * arguments with these before anything is sent to the daemon. */
export const COMMANDS = {
  setup: { args: "[chromium] [firefox] [webkit]", bool: [], string: [], number: [] },
  doctor: { args: "", bool: [], string: ["browser"], number: [] },
  start: {
    args: "--attach --user-confirmed | --launch",
    bool: ["attach", "user-confirmed", "launch", "headless", "fresh", "landscape", "video"],
    string: ["browser", "cdp", "url", "tab", "device", "evidence-dir", "executable"],
    number: ["idle-minutes", "timeout"],
  },
  stop: { args: "", bool: [], string: [], number: [] },
  status: { args: "", bool: [], string: [], number: [] },
  tabs: { args: "", bool: [], string: [], number: [] },
  tab: { args: "<n> | --match TEXT", bool: [], string: ["match"], number: [] },
  open: { args: "<url>", bool: ["new-tab", "show"], string: [], number: [] },
  back: { args: "", bool: ["show"], string: [], number: [] },
  forward: { args: "", bool: ["show"], string: [], number: [] },
  reload: { args: "", bool: ["show"], string: [], number: [] },
  "close-tab": { args: "[n]", bool: ["force"], string: [], number: [] },
  ui: { args: "", bool: ["all", "full-text"], string: [], number: [] },
  read: {
    args: "",
    bool: ["links"],
    string: ["ref", "selector"],
    number: ["from", "max"],
  },
  click: {
    args: "--text T | --ref eN | --selector CSS | --xy X,Y",
    bool: ["exact", "double", "right", "show"],
    string: ["text", "role", "ref", "selector", "xy"],
    number: ["nth"],
  },
  tap: {
    args: "--text T | --ref eN | --selector CSS | --xy X,Y",
    bool: ["exact", "show"],
    string: ["text", "role", "ref", "selector", "xy"],
    number: ["nth"],
  },
  hover: {
    args: "--text T | --ref eN | --selector CSS | --xy X,Y",
    bool: ["exact", "show"],
    string: ["text", "role", "ref", "selector", "xy"],
    number: ["nth"],
  },
  type: {
    args: "<text> [--into T | --into-ref eN | --into-selector CSS]",
    bool: ["clear", "enter", "slow", "exact", "show"],
    string: ["into", "into-ref", "into-selector", "role"],
    number: ["nth"],
  },
  select: {
    args: "<option> --in T | --in-ref eN | --in-selector CSS",
    bool: ["exact", "show"],
    string: ["in", "in-ref", "in-selector"],
    number: ["nth"],
  },
  upload: {
    args: "<file>... --into T | --into-ref eN | --into-selector CSS",
    bool: ["exact", "show"],
    string: ["into", "into-ref", "into-selector"],
    number: ["nth"],
  },
  key: { args: "<key>", bool: ["show"], string: [], number: ["times"] },
  scroll: {
    args: "down|up|left|right|top|bottom",
    bool: ["show"],
    string: ["ref"],
    number: ["distance"],
  },
  "scroll-to": { args: "<text>", bool: ["exact", "show"], string: ["role"], number: ["max"] },
  wait: {
    args: "--text T [--gone] | --url SUBSTR | --load",
    bool: ["gone", "load", "show"],
    string: ["text", "url"],
    number: ["timeout"],
  },
  swipe: { args: "X1,Y1 X2,Y2", bool: ["show"], string: [], number: ["duration"] },
  "long-press": {
    args: "--xy X,Y | --ref eN",
    bool: ["show"],
    string: ["xy", "ref"],
    number: ["ms"],
  },
  shot: {
    args: "",
    bool: ["full", "png"],
    string: ["ref", "crop", "name"],
    number: [],
  },
  console: { args: "", bool: ["all", "network", "clear"], string: [], number: [] },
  dialog: { args: "accept|dismiss", bool: [], string: ["text"], number: [] },
  eval: { args: "<js expression>", bool: [], string: [], number: [] },
  run: { args: "<script.mjs> [-- args...]", bool: [], string: [], number: [] },
};

/** Parse argv for `command` against COMMANDS. Returns { _: positional,
 * flags }. Supports `--flag value`, `--flag=value` and `--` (rest
 * positional). Throws CliError(USAGE) on unknown flags or bad values. */
export function parseArgs(command, argv) {
  const spec = COMMANDS[command];
  if (!spec) {
    throw new CliError(
      `Unknown command '${command}'. Commands: ${Object.keys(COMMANDS).join(", ")}`,
      EXIT.USAGE,
    );
  }
  const out = { _: [], flags: {} };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--") {
      out._.push(...argv.slice(i + 1));
      break;
    }
    if (!a.startsWith("--") || a === "--") {
      out._.push(a);
      continue;
    }
    let name = a.slice(2);
    let inline = null;
    const eq = name.indexOf("=");
    if (eq >= 0) {
      inline = name.slice(eq + 1);
      name = name.slice(0, eq);
    }
    if (spec.bool.includes(name)) {
      if (inline !== null) {
        throw new CliError(`--${name} takes no value`, EXIT.USAGE);
      }
      out.flags[name] = true;
      continue;
    }
    const isString = spec.string.includes(name);
    const isNumber = spec.number.includes(name);
    if (!isString && !isNumber) {
      const known = [...spec.bool, ...spec.string, ...spec.number]
        .map((f) => `--${f}`)
        .join(" ");
      throw new CliError(
        `Unknown flag --${name} for '${command}'.${known ? ` Flags: ${known}` : ""}`,
        EXIT.USAGE,
      );
    }
    let value = inline;
    if (value === null) {
      if (i + 1 >= argv.length) {
        throw new CliError(`--${name} needs a value`, EXIT.USAGE);
      }
      value = argv[++i];
    }
    if (isNumber) {
      const n = Number(value);
      if (!Number.isFinite(n)) {
        throw new CliError(`--${name} must be a number, got '${value}'`, EXIT.USAGE);
      }
      out.flags[name] = n;
    } else {
      out.flags[name] = value;
    }
  }
  return out;
}

/** Parse "X,Y" into numbers. */
export function parseXY(value, flag = "--xy") {
  const m = /^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/.exec(String(value ?? ""));
  if (!m) throw new CliError(`${flag} expects X,Y (got '${value}')`, EXIT.USAGE);
  return { x: Number(m[1]), y: Number(m[2]) };
}

/** Parse "X,Y,W,H" into a positive-size box. */
export function parseBox(value, flag = "--crop") {
  const parts = String(value ?? "").split(",").map((s) => Number(s.trim()));
  if (parts.length !== 4 || parts.some((n) => !Number.isFinite(n))) {
    throw new CliError(`${flag} expects X,Y,W,H (got '${value}')`, EXIT.USAGE);
  }
  const [x, y, width, height] = parts;
  if (width <= 0 || height <= 0) {
    throw new CliError(`${flag} width and height must be > 0`, EXIT.USAGE);
  }
  return { x, y, width, height };
}

/** Normalize a ref given as "e12", "[e12]" or "ref=e12". */
export function normalizeRef(value) {
  const v = String(value ?? "").trim().replace(/^\[|\]$/g, "").replace(/^ref=/, "");
  if (!/^(?:f\d+)?e\d+$/.test(v)) {
    throw new CliError(`Invalid ref '${value}' — use one printed by ui, e.g. e12`, EXIT.USAGE);
  }
  return v;
}

// ---------------------------------------------------------------------------
// Naming
// ---------------------------------------------------------------------------

/** Run directory name: `<prefix>-YYYYMMDD-HHMMSS` (local time). */
export function stampName(prefix = "session", now = new Date()) {
  const p = String(prefix || "session").trim() || "session";
  const pad = (n, w = 2) => String(n).padStart(w, "0");
  const stamp =
    pad(now.getFullYear(), 4) +
    pad(now.getMonth() + 1) +
    pad(now.getDate()) +
    "-" +
    pad(now.getHours()) +
    pad(now.getMinutes()) +
    pad(now.getSeconds());
  return `${p}-${stamp}`;
}

/** Sanitize a screenshot base name to [A-Za-z0-9._-]. */
export function sanitizeShotName(name) {
  const cleaned = String(name ?? "shot")
    .trim()
    .replace(/[^A-Za-z0-9._-]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return cleaned || "shot";
}

// ---------------------------------------------------------------------------
// Aria snapshot parsing
// ---------------------------------------------------------------------------

/** Find the index of the first `:` that ends a YAML key: outside double
 * quotes and brackets, followed by a space or end of string. -1 if none. */
function keyColon(s) {
  let inQuote = false;
  let depth = 0;
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (inQuote) {
      if (c === "\\") i++;
      else if (c === '"') inQuote = false;
      continue;
    }
    if (c === '"') inQuote = true;
    else if (c === "[") depth++;
    else if (c === "]") depth = Math.max(0, depth - 1);
    else if (c === ":" && depth === 0 && (i + 1 === s.length || s[i + 1] === " ")) {
      return i;
    }
  }
  return -1;
}

/** Unquote a YAML scalar: "json-ish", 'single' (with '' escapes) or plain. */
export function unquoteYaml(s) {
  const v = String(s ?? "").trim();
  if (v.length >= 2 && v.startsWith('"') && v.endsWith('"')) {
    try {
      return JSON.parse(v);
    } catch {
      return v.slice(1, -1);
    }
  }
  if (v.length >= 2 && v.startsWith("'") && v.endsWith("'")) {
    return v.slice(1, -1).replace(/''/g, "'");
  }
  return v;
}

function parseAttrs(text) {
  const attrs = {};
  const re = /\[([^\]=]+)(?:=([^\]]*))?\]/g;
  let m;
  while ((m = re.exec(text))) {
    const k = m[1].trim();
    const v = m[2] === undefined ? true : m[2].trim();
    if (k === "box" && typeof v === "string") {
      const [x, y, w, h] = v.split(",").map(Number);
      attrs.box = { x, y, w, h };
    } else if (k === "level" && typeof v === "string") {
      attrs.level = Number(v);
    } else {
      attrs[k] = v;
    }
  }
  return attrs;
}

/** Parse one snapshot entry (the text after "- "). */
export function parseEntry(content) {
  let s = content;
  // A whole entry may be YAML-quoted when it contains special characters.
  if (s.startsWith("'")) {
    let i = 1;
    while (i < s.length) {
      if (s[i] === "'" && s[i + 1] === "'") i += 2;
      else if (s[i] === "'") break;
      else i++;
    }
    s = s.slice(1, i).replace(/''/g, "'") + s.slice(i + 1);
  }

  const prop = /^\/([\w-]+):\s?(.*)$/.exec(s);
  if (prop) return { prop: prop[1], value: unquoteYaml(prop[2]) };

  const colon = keyColon(s);
  const key = colon >= 0 ? s.slice(0, colon) : s;
  const rest = colon >= 0 ? s.slice(colon + 1).trim() : null;

  const roleMatch = /^([A-Za-z][\w-]*)/.exec(key);
  const role = roleMatch ? roleMatch[1] : "generic";
  let tail = key.slice(role.length).trim();

  let name = "";
  if (tail.startsWith('"')) {
    let i = 1;
    while (i < tail.length) {
      if (tail[i] === "\\") i += 2;
      else if (tail[i] === '"') break;
      else i++;
    }
    const raw = tail.slice(0, i + 1);
    try {
      name = JSON.parse(raw);
    } catch {
      name = raw.slice(1, -1);
    }
    tail = tail.slice(i + 1).trim();
  }

  const node = { role, name, attrs: parseAttrs(tail), text: "", props: {} };
  if (role === "text" && rest !== null) {
    node.text = unquoteYaml(rest);
  } else if (rest) {
    if (rest === "|" || rest === "|-" || rest === "|+") node.block = true;
    else node.text = unquoteYaml(rest);
  }
  return node;
}

/** Parse an AI aria snapshot into a tree: { role: "root", children }. Each
 * node: { role, name, text, attrs: { ref, box, checked, ... }, props: { url,
 * placeholder, ... }, children }. */
export function parseAriaSnapshot(text) {
  const root = { role: "root", name: "", text: "", attrs: {}, props: {}, children: [] };
  const stack = [{ node: root, indent: -1 }];
  let last = null;
  for (const raw of String(text ?? "").split("\n")) {
    if (!raw.trim()) continue;
    const m = /^(\s*)- (.*)$/.exec(raw);
    if (!m) {
      // Continuation line of a block scalar (multi-line text).
      if (last?.block) last.text = (last.text ? `${last.text} ` : "") + raw.trim();
      continue;
    }
    const indent = m[1].length;
    while (stack.length > 1 && stack[stack.length - 1].indent >= indent) stack.pop();
    const parent = stack[stack.length - 1].node;
    const entry = parseEntry(m[2]);
    if (entry.prop) {
      parent.props[entry.prop] = entry.value;
      continue;
    }
    entry.children = [];
    parent.children.push(entry);
    stack.push({ node: entry, indent });
    last = entry;
  }
  return root;
}

/** Depth-first walk; `fn(node, parent)`. */
export function walk(node, fn, parent = null) {
  fn(node, parent);
  for (const child of node.children ?? []) walk(child, fn, node);
}

// ---------------------------------------------------------------------------
// Listing
// ---------------------------------------------------------------------------

/** Roles a user acts on. Elements with [cursor=pointer] count too. */
export const INTERACTIVE_ROLES = new Set([
  "button",
  "link",
  "textbox",
  "searchbox",
  "checkbox",
  "radio",
  "combobox",
  "listbox",
  "option",
  "menuitem",
  "menuitemcheckbox",
  "menuitemradio",
  "tab",
  "switch",
  "slider",
  "spinbutton",
  "treeitem",
]);

/** Roles shown as a labelled group header with their children indented. */
const GROUP_ROLES = new Set([
  "navigation",
  "main",
  "banner",
  "contentinfo",
  "complementary",
  "search",
  "dialog",
  "alertdialog",
  "alert",
  "menu",
  "menubar",
  "tablist",
  "tabpanel",
  "toolbar",
  "table",
  "grid",
  "tree",
  "list",
]);

/** Roles shown as a header only when they carry a name. */
const NAMED_GROUP_ROLES = new Set(["region", "form", "group", "article", "figure"]);

const VALUE_ROLES = new Set(["textbox", "searchbox", "combobox", "spinbutton", "slider"]);

const SECRET_NAME = /pass(word|code|phrase)?\b|密码|口令|\bpin\b|\bcvv\b|\bcvc\b|验证码|otp/i;

export function isInteractive(node) {
  return INTERACTIVE_ROLES.has(node.role) || node.attrs?.cursor === "pointer";
}

/** Collapse whitespace and cut to `max` characters with an ellipsis. */
export function truncate(s, max = 160) {
  const v = String(s ?? "").replace(/\s+/g, " ").trim();
  if (!max || v.length <= max) return v;
  return `${v.slice(0, Math.max(1, max - 1))}…`;
}

function quote(s) {
  return JSON.stringify(s);
}

/** Shorten a URL for display: same-site paths stay, long ones are cut. */
export function shortUrl(url, max = 60) {
  return truncate(String(url ?? ""), max);
}

/** Text of a node and its descendants (names and inline text). */
export function nodeText(node, max = 0) {
  const parts = [];
  walk(node, (n) => {
    if (n.role === "root") return;
    const t = n.text || (n === node ? n.name : "");
    if (t) parts.push(t);
  });
  const joined = parts.join(" ");
  return max ? truncate(joined, max) : joined.replace(/\s+/g, " ").trim();
}

function hasInteractiveDescendant(node) {
  let found = false;
  for (const c of node.children ?? []) {
    walk(c, (n) => {
      if (isInteractive(n)) found = true;
    });
    if (found) break;
  }
  return found;
}

/** Where a box sits relative to the viewport: in, above, below or side. */
export function boxPosition(box, viewport) {
  if (!box || !viewport) return "in";
  if (box.y + box.h <= 0) return "above";
  if (box.y >= viewport.height) return "below";
  if (box.x + box.w <= 0 || box.x >= viewport.width) return "side";
  return "in";
}

function isSecret(node, passwordRefs) {
  if (node.attrs?.ref && passwordRefs?.has(node.attrs.ref)) return true;
  return SECRET_NAME.test(node.name || "") || SECRET_NAME.test(node.props?.placeholder || "");
}

/** The value shown for a form control, or null. Secrets are masked. */
function controlValue(node, passwordRefs) {
  if (!VALUE_ROLES.has(node.role)) return null;
  let value = node.text;
  if (node.role === "combobox" && !value) {
    const sel = node.children.find((c) => c.role === "option" && c.attrs.selected);
    value = sel ? sel.name || sel.text : "";
  }
  if (!value) return null;
  if (isSecret(node, passwordRefs)) return "••••";
  return quote(truncate(value, 60));
}

/** One line for an interactive element: `[e12] button "Save" disabled`. */
export function formatElement(node, { passwordRefs, maxText = 80 } = {}) {
  const a = node.attrs;
  const parts = [];
  if (a.ref) parts.push(`[${a.ref}]`);
  const label = node.name || (node.role === "text" ? "" : node.text);
  if (INTERACTIVE_ROLES.has(node.role)) {
    parts.push(node.role);
    if (label && !(VALUE_ROLES.has(node.role) && !node.name)) {
      parts.push(quote(truncate(label, maxText)));
    }
  } else {
    // A plain element: "clickable" when it has cursor: pointer, else its role.
    parts.push(node.attrs?.cursor === "pointer" ? "clickable" : node.role);
    const t = label || nodeText(node, maxText);
    if (t) parts.push(quote(truncate(t, maxText)));
  }
  const value = controlValue(node, passwordRefs);
  if (value) parts.push(`= ${value}`);
  else if (VALUE_ROLES.has(node.role) && node.props.placeholder) {
    parts.push(`placeholder=${quote(truncate(node.props.placeholder, 40))}`);
  }
  if (node.role === "link" && node.props.url) parts.push(`→ ${shortUrl(node.props.url)}`);
  if (a.checked === true) parts.push("checked");
  else if (a.checked === "mixed") parts.push("mixed");
  if (a.pressed === true) parts.push("pressed");
  if (a.selected === true) parts.push("selected");
  if (a.expanded === true) parts.push("expanded");
  else if (a.expanded === "false") parts.push("collapsed");
  if (a.disabled === true) parts.push("disabled");
  // Focus matters where typing goes; on buttons and links it is noise.
  if (a.active === true && VALUE_ROLES.has(node.role)) parts.push("focused");
  return parts.join(" ");
}

/** Render the parsed snapshot as listing lines.
 *
 * opts: viewport ({ width, height } — only elements inside it are listed
 * unless `all`), all, maxText (text cut, 0 = none), passwordRefs (Set of refs
 * of password inputs; their values are masked).
 *
 * Returns { lines: [{ text, indent, ref, kind }], hidden: { above, below,
 * side } } where hidden counts interactive elements left out by the
 * viewport filter. */
export function renderListing(root, opts = {}) {
  const viewport = opts.viewport ?? null;
  const all = Boolean(opts.all) || !viewport;
  const maxText = opts.maxText ?? 160;
  const passwordRefs = opts.passwordRefs ?? new Set();
  const hidden = { above: 0, below: 0, side: 0 };

  const line = (text, kind, ref = null) => ({ text, indent: 0, ref, kind });
  const indentAll = (lines, by = 1) =>
    lines.map((l) => ({ ...l, indent: l.indent + by }));

  function visible(box, pos, countIt) {
    if (all) return true;
    if (pos === "in") return true;
    if (countIt) hidden[pos]++;
    return false;
  }

  function renderChildren(node, ctx) {
    const siblingNames = new Set(
      node.children.filter((c) => c.role !== "text" && c.name).map((c) => c.name.trim()),
    );
    const out = [];
    for (const child of node.children) {
      out.push(...render(child, { ...ctx, siblingNames }));
    }
    return out;
  }

  function render(node, ctx) {
    const raw = node.attrs.box;
    const box = raw
      ? { x: raw.x + ctx.dx, y: raw.y + ctx.dy, w: raw.w, h: raw.h }
      : ctx.box;
    const zero = raw && (raw.w === 0 || raw.h === 0);
    if (zero && node.children.length === 0) return [];
    const pos = boxPosition(box, viewport);
    const offMark = all && viewport && pos !== "in" ? ` (${pos === "side" ? "off-screen" : pos})` : "";
    const here = { ...ctx, box };

    if (node.role === "iframe") {
      const inner = renderChildren(node, {
        ...here,
        dx: box ? box.x : ctx.dx,
        dy: box ? box.y : ctx.dy,
        inInteractive: false,
      });
      return inner.length ? [line("iframe:", "group"), ...indentAll(inner)] : [];
    }

    if (isInteractive(node)) {
      if (zero) return renderChildren(node, here);
      const kids = renderChildren(node, { ...here, inInteractive: true });
      const show = visible(box, pos, true);
      // Options of a closed <select> have zero boxes and were dropped above.
      if (!show) return kids;
      const own = line(
        formatElement(node, { passwordRefs, maxText: Math.min(maxText || 80, 80) }) + offMark,
        "element",
        node.attrs.ref ?? null,
      );
      return [own, ...indentAll(kids)];
    }

    if (ctx.inInteractive) {
      // Text inside a button or link is already its name.
      return renderChildren(node, here);
    }

    if (node.role === "heading") {
      if (!visible(box, pos, false)) return [];
      const t = truncate(node.name || node.text || nodeText(node), maxText);
      if (!t) return [];
      const level = Math.min(Math.max(node.attrs.level || 2, 1), 6);
      return [line(`${"#".repeat(level)} ${t}${offMark}`, "heading")];
    }

    if (node.role === "img") {
      const t = node.name || node.text;
      if (!t || !visible(box, pos, false)) return [];
      return [line(`img ${quote(truncate(t, maxText))}${offMark}`, "text")];
    }

    if (node.role === "row" && !hasInteractiveDescendant(node)) {
      if (!visible(box, pos, false)) return [];
      const cells = node.children
        .map((c) => truncate(c.name || nodeText(c), 60))
        .filter(Boolean);
      const t = cells.length ? cells.join(" | ") : truncate(node.name, maxText);
      return t ? [line(`row: ${truncate(t, maxText * 2)}${offMark}`, "text")] : [];
    }

    if (node.role === "text") {
      const t = truncate(node.text, maxText);
      if (!t || ctx.siblingNames?.has(node.text.trim())) return [];
      if (!visible(box, pos, false)) return [];
      return [line(t + offMark, "text")];
    }

    const isGroup =
      GROUP_ROLES.has(node.role) || (NAMED_GROUP_ROLES.has(node.role) && node.name);
    const own = [];
    if (node.text && visible(box, pos, false)) {
      own.push(line(truncate(node.text, maxText) + offMark, "text"));
    }
    const kids = renderChildren(node, here);

    if (node.role === "listitem") {
      const body = [...own, ...kids];
      if (!body.length) return [];
      return [{ ...body[0], text: `• ${body[0].text}` }, ...indentAll(body.slice(1))];
    }

    if (isGroup) {
      if (!own.length && !kids.length) return [];
      const header = `${node.role}${node.name ? ` ${quote(truncate(node.name, 60))}` : ""}:`;
      return [line(header, "group"), ...indentAll([...own, ...kids])];
    }
    return [...own, ...kids];
  }

  const lines = renderChildren(root, { dx: 0, dy: 0, box: null, inInteractive: false });
  return { lines, hidden };
}

/** Join listing lines into printable text (2-space indentation). */
export function formatLines(lines) {
  return lines.map((l) => `${"  ".repeat(l.indent)}${l.text}`).join("\n");
}

/** Footer for elements the viewport filter left out. */
export function hiddenFooter(hidden) {
  const parts = [];
  if (hidden.below) parts.push(`${hidden.below} below`);
  if (hidden.above) parts.push(`${hidden.above} above`);
  if (hidden.side) parts.push(`${hidden.side} off to the side`);
  if (!parts.length) return "";
  return `… more interactive elements: ${parts.join(", ")} — scroll, or ui --all for the whole page`;
}

/** Multiset diff of two line lists (compared without indentation). Returns
 * { added, removed } in the order they appear. */
export function diffLines(before, after) {
  const count = new Map();
  for (const l of before) count.set(l, (count.get(l) ?? 0) + 1);
  const added = [];
  for (const l of after) {
    const n = count.get(l) ?? 0;
    if (n > 0) count.set(l, n - 1);
    else added.push(l);
  }
  const count2 = new Map();
  for (const l of after) count2.set(l, (count2.get(l) ?? 0) + 1);
  const removed = [];
  for (const l of before) {
    const n = count2.get(l) ?? 0;
    if (n > 0) count2.set(l, n - 1);
    else removed.push(l);
  }
  return { added, removed };
}

/** URL without its #fragment. */
export function stripHash(url) {
  const s = String(url ?? "");
  const i = s.indexOf("#");
  return i >= 0 ? s.slice(0, i) : s;
}

/** Whether an action produced a new page rather than an update: the URL
 * (without #fragment) changed, or most of the listing was replaced. */
export function isNewPage({ urlBefore, urlAfter, diff, beforeCount, afterCount }) {
  if (stripHash(urlBefore) !== stripHash(urlAfter)) return true;
  const changed = diff.added.length + diff.removed.length;
  const size = Math.max(beforeCount, afterCount);
  return size >= 8 && changed > 1.2 * size;
}

/** Format a diff for output, capping each side at `max` lines. */
export function formatDiff(diff, max = 30) {
  const out = [];
  const add = (sign, list) => {
    for (const l of list.slice(0, max)) out.push(`  ${sign} ${l}`);
    if (list.length > max) out.push(`  ${sign} … ${list.length - max} more`);
  };
  add("+", diff.added);
  add("-", diff.removed);
  return out.join("\n");
}

// ---------------------------------------------------------------------------
// Target matching
// ---------------------------------------------------------------------------

function norm(s) {
  return String(s ?? "").replace(/\s+/g, " ").trim().toLowerCase();
}

/** Find elements whose name or text matches `text`.
 *
 * Every candidate gets a score (lower is better): exact name 0, exact text 1,
 * prefix 2, substring 3; non-interactive candidates add 10. Text nodes and
 * other ref-less nodes resolve to their nearest ancestor with a ref. Returns
 * candidates sorted by score, then document order: [{ ref, role, label,
 * score, position, interactive }]. */
export function matchNodes(root, { text, role = null, exact = false }, { viewport = null } = {}) {
  const want = norm(text);
  if (!want) return [];
  const found = new Map();
  let order = 0;

  function visit(node, refOwner, dx, dy) {
    const raw = node.attrs?.box;
    const box = raw ? { x: raw.x + dx, y: raw.y + dy, w: raw.w, h: raw.h } : null;
    const owner = node.attrs?.ref ? { node, box } : refOwner;
    order++;
    if (node.role !== "root" && owner && !(raw && (raw.w === 0 || raw.h === 0))) {
      const fields = [
        [norm(node.name), 0],
        [norm(node.text), 1],
      ];
      let best = null;
      for (const [value, base] of fields) {
        if (!value) continue;
        let score = null;
        if (value === want) score = base;
        else if (!exact && value.startsWith(want)) score = 2;
        else if (!exact && value.includes(want)) score = 3;
        if (score !== null && (best === null || score < best)) best = score;
      }
      if (best !== null) {
        const target = owner.node;
        const interactive = isInteractive(target);
        if (!role || target.role === role) {
          const score = best + (interactive ? 0 : 10);
          const ref = target.attrs.ref;
          const prev = found.get(ref);
          if (!prev || score < prev.score) {
            found.set(ref, {
              ref,
              role: target.role,
              label: truncate(target.name || target.text || node.text || node.name, 60),
              score,
              position: boxPosition(owner.box, viewport),
              interactive,
              order: prev?.order ?? order,
            });
          }
        }
      }
    }
    const ndx = node.role === "iframe" && box ? box.x : dx;
    const ndy = node.role === "iframe" && box ? box.y : dy;
    for (const c of node.children ?? []) visit(c, owner, ndx, ndy);
  }

  visit(root, null, 0, 0);
  return [...found.values()].sort((a, b) => a.score - b.score || a.order - b.order);
}

/** Choose one candidate. With `nth` (1-based) pick from the best-scoring
 * tier in document order. Otherwise the best tier must hold one element, or
 * exactly one of them must be inside the viewport.
 * Returns { pick } | { ambiguous: [...] } | { none: true }. */
export function chooseMatch(candidates, nth = null) {
  if (!candidates.length) return { none: true };
  const bestScore = candidates[0].score;
  const tier = candidates
    .filter((c) => c.score === bestScore)
    .sort((a, b) => a.order - b.order);
  if (nth !== null && nth !== undefined) {
    const i = Number(nth) - 1;
    if (i >= 0 && i < tier.length) return { pick: tier[i] };
    return { ambiguous: tier };
  }
  if (tier.length === 1) return { pick: tier[0] };
  const inView = tier.filter((c) => c.position === "in");
  if (inView.length === 1) return { pick: inView[0] };
  return { ambiguous: tier };
}

/** Lines describing ambiguous candidates for the agent. */
export function formatCandidates(cands, max = 10) {
  const out = cands
    .slice(0, max)
    .map(
      (c, i) =>
        `  ${i + 1}. [${c.ref}] ${c.interactive ? c.role : "text"} ${quote(c.label)}${
          c.position === "in" ? "" : ` (${c.position})`
        }`,
    );
  if (cands.length > max) out.push(`  … ${cands.length - max} more`);
  return out.join("\n");
}

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------

/** Buffer cap of `performance.getEntriesByType("visibility-state")`: a tab
 * with this many entries has dropped its newer ones, so its last entry is
 * stale. */
export const VISIBILITY_BUFFER_CAP = 50;

/** Pick the tab the user was looking at when the session attached.
 *
 * Attaching makes Chrome render every tab as visible (Playwright's focus
 * emulation), so `document.visibilityState` and `hasFocus()` say "visible"
 * everywhere. Each tab's visibility history still tells: background tabs
 * turned visible at the moment of attaching, while the tab in front of the
 * user was already visible before. `states[i]` is the tab's last
 * visibility-state entry — { n (entry count), last ("visible"|"hidden"),
 * age (ms since it) } — or null when the tab did not answer.
 * `sinceAttachMs` is the time since the connection was made.
 *
 * Returns { index } | { ambiguous: [indices] } (one front tab per window) |
 * { none: true } (no reliable signal). */
export function pickActiveTab(states, sinceAttachMs, marginMs = 3000) {
  const before = states.flatMap((s, i) => {
    if (!s || !s.n || s.n >= VISIBILITY_BUFFER_CAP) return [];
    return s.last === "visible" && s.age > sinceAttachMs + marginMs ? [i] : [];
  });
  if (before.length === 1) return { index: before[0] };
  if (before.length > 1) return { ambiguous: before };
  return { none: true };
}

/** Tab list lines: `* [2] Title — https://…` (`*` marks the current tab). */
export function formatTabs(tabs, current) {
  return tabs
    .map((t, i) => {
      const mark = i === current ? "*" : " ";
      const title = truncate(t.title || "(untitled)", 60);
      return `${mark} [${i + 1}] ${title} — ${shortUrl(t.url, 80)}`;
    })
    .join("\n");
}

/** Index of the single tab whose title or URL contains `text`, or a
 * { ambiguous } / { none } result. */
export function findTab(tabs, text) {
  const want = norm(text);
  const hits = tabs.flatMap((t, i) =>
    norm(t.title).includes(want) || norm(t.url).includes(want) ? [i] : [],
  );
  if (hits.length === 1) return { index: hits[0] };
  if (hits.length > 1) return { ambiguous: hits };
  return { none: true };
}

// ---------------------------------------------------------------------------
// Errors and reading
// ---------------------------------------------------------------------------

/** Shorten a Playwright error to what the agent needs: the first line plus
 * the most telling call-log line (what blocked the action). */
export function summarizeError(err) {
  const msg = String(err?.message ?? err ?? "error");
  const lines = msg.split("\n").map((l) => l.trim()).filter(Boolean);
  const first = lines[0] ?? "error";
  const telling = [...lines]
    .reverse()
    .find((l) =>
      /intercepts pointer events|not visible|not enabled|not editable|not stable|detached|outside of the viewport|not attached/.test(
        l,
      ),
    );
  return telling && telling !== first ? `${first}\n  ${telling.replace(/^-\s*/, "")}` : first;
}

/** Collapse page text for `read`: trim lines, squeeze blank runs. */
export function cleanText(text) {
  return String(text ?? "")
    .split("\n")
    .map((l) => l.replace(/[ \t\u00a0]+/g, " ").trim())
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

/** A window of `text` starting at `from` with at most `max` characters.
 * Returns { chunk, from, to, total, more }. */
export function sliceText(text, from = 0, max = 8000) {
  const total = text.length;
  const start = Math.max(0, Math.min(Number(from) || 0, total));
  const end = Math.min(total, start + Math.max(1, Number(max) || 8000));
  return { chunk: text.slice(start, end), from: start, to: end, total, more: end < total };
}
