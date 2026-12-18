#!/usr/bin/env python3
"""Operate an Android or iOS device (phone, tablet, emulator, simulator).

One CLI for every device kind. Each action finds its target in a fresh UI
dump, acts, waits for the screen to settle, dumps again and prints only
what changed, so the agent works from short text instead of screenshots.

Backends, chosen per device by ``use``:

    adb         Android device or emulator           full control
    axe         iOS simulator with AXe installed     full control
    wda         iOS device/simulator, WDA reachable  full control
    screenshot  iOS without AXe/WDA                  screenshots, launch apps

State lives in ``<cache>/mobile-operator/session.json``.

Exit codes: 0 ok, 1 error, 3 the user must choose (candidates printed),
4 a tool must be set up first (AXe, WebDriverAgent, ADBKeyboard).

Usage:
    mobile.py devices [--platform android|ios] [--json]
    mobile.py use [SELECTOR] [--platform P] [--kind K] [--wda-url URL] [--no-ui]
    mobile.py status
    mobile.py ui [--all]
    mobile.py tap (--text T | --id ID | --index N | --xy X,Y | --img-xy X,Y)
                  [--nth K] [--exact] [--long] [--show]
    mobile.py type TEXT [--into T | --into-id ID | --into-index N]
                  [--clear] [--enter]
    mobile.py key NAME
    mobile.py scroll up|down|left|right [--distance 0.5] [--in-index N]
    mobile.py swipe --from X,Y --to X,Y [--ms 300]
    mobile.py scroll-to TEXT [--dir down] [--max 8]
    mobile.py wait --text T [--gone] [--timeout 15]
    mobile.py launch APP_ID
    mobile.py apps [--grep WORD]
    mobile.py shot [--max-side 1280] [--crop x,y,w,h]
    mobile.py setup-declined axe|wda|adbkeyboard
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import android_adb  # noqa: E402
import ios_devices  # noqa: E402
from screen_image import (  # noqa: E402
    DEFAULT_MAX_SIDE,
    image_to_device,
    parse_crop,
    png_size,
    shrink,
)
from ui_tree import (  # noqa: E402
    Element,
    diff_summary,
    find_elements,
    format_element,
    is_new_screen,
    render,
    screen_box,
    signature,
    visible_elements,
)
from wda_client import WdaClient, WdaError, default_url  # noqa: E402

EXIT_ERROR = 1
EXIT_CHOOSE = 3
EXIT_SETUP = 4
DECLINE_TTL_SECONDS = 8 * 3600
DEVICE_LIST_TTL_SECONDS = 600
SETTLE_SECONDS = 1.0
SETUP_TOOLS = ("axe", "wda", "adbkeyboard")
SCROLL_DIRECTIONS = ("up", "down", "left", "right")


class OpError(RuntimeError):
    """An operation failed; the message is shown to the agent."""


class NeedsChoice(OpError):
    """Several candidates match; the agent must ask the user or narrow down."""


class NeedsSetup(OpError):
    """A tool must be installed or started before this works."""

    def __init__(self, tool: str, message: str) -> None:
        super().__init__(message)
        self.tool = tool


# --- Session --------------------------------------------------------------


def cache_dir() -> Path:
    """Per-user cache directory of this skill."""
    home = Path.home()
    system = platform.system()
    if system == "Darwin":
        root = home / "Library" / "Caches" / "mythril-skills-cache"
    elif system == "Windows":
        local = os.environ.get("LOCALAPPDATA")
        root = (Path(local) if local else home / "AppData" / "Local")
        root = root / "mythril-skills-cache"
    else:
        xdg = os.environ.get("XDG_CACHE_HOME")
        root = (Path(xdg) if xdg else home / ".cache") / "mythril-skills-cache"
    path = root / "mobile-operator"
    path.mkdir(parents=True, exist_ok=True)
    return path


def session_path() -> Path:
    """Location of the session file."""
    return cache_dir() / "session.json"


def load_session(path: Path) -> dict[str, Any]:
    """Read the session file ({} when missing or corrupt)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_session(path: Path, data: dict[str, Any]) -> None:
    """Write the session file atomically."""
    data["updated"] = time.time()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def is_declined(session: dict[str, Any], tool: str, now: float) -> bool:
    """True when the user declined setting up ``tool`` recently."""
    when = session.get("declined", {}).get(tool)
    return isinstance(when, (int, float)) and now - when < DECLINE_TTL_SECONDS


# --- Device selection (pure) ----------------------------------------------


def is_usable(device: dict[str, str]) -> bool:
    """Android needs adb state ``device``; iOS needs ready or locked."""
    if device.get("platform") == "android":
        return device.get("state") == "device"
    return device.get("state") in {"ready", "locked", "unknown"}


def wda_matches(device: dict[str, str], info: dict[str, Any] | None) -> bool:
    """Whether the reachable WDA may be running on this device.

    WDA does not expose the UDID, and iOS reports a generic device name,
    so match on what it does report: simulator or not, phone or pad.
    ``info`` None means WDA is not reachable; {} means reachable, details
    unknown.
    """
    if info is None or device.get("platform") != "ios":
        return False
    if "isSimulator" in info and bool(info["isSimulator"]) != (
        device.get("kind") == "simulator"
    ):
        return False
    idiom = info.get("userInterfaceIdiom")
    family = f"{device.get('model', '')} {device.get('name', '')}".lower()
    if idiom == 0:
        return "ipad" not in family
    if idiom == 1:
        return "ipad" in family
    return True


def choose_backend(
    device: dict[str, str], axe_ok: bool, wda_ok: bool
) -> str:
    """Pick the control backend for a device."""
    if device.get("platform") == "android":
        return "adb"
    if device.get("kind") == "simulator" and axe_ok:
        return "axe"
    if wda_ok:
        return "wda"
    return "screenshot"


def describe_backend(device: dict[str, str], backend: str, wda_url: str) -> str:
    """Human summary of what the backend allows."""
    if backend in {"adb", "axe", "wda"}:
        return f"operate via {backend}"
    if device.get("kind") == "simulator":
        return ("read-only: screenshots (AXe not installed — "
                "brew install cameroncooke/axe/axe enables taps and the UI tree)")
    return f"read-only: screenshots (WebDriverAgent not reachable at {wda_url})"


def device_label(device: dict[str, str]) -> str:
    """``[ios physical] mj-iph11 — iPhone 11 (27.2) id=...``."""
    name = device.get("name", "")
    model = device.get("model", "")
    text = f"[{device.get('platform')} {device.get('kind')}] {name}"
    if model and model != name:
        text += f" — {model}"
    if device.get("os"):
        text += f" ({device['os']})"
    return text + f" id={device.get('id')}"


def select_devices(
    devices: list[dict[str, str]],
    selector: str | None = None,
    platform_name: str | None = None,
    kind: str | None = None,
) -> list[dict[str, str]]:
    """Filter devices by number, id, name substring, platform and kind.

    A number is a 1-based position in ``devices`` (the last listing). An
    exact id wins over substring matches.
    """
    pool = devices
    if selector and selector.isdigit() and 1 <= int(selector) <= len(devices):
        pool = [devices[int(selector) - 1]]
        selector = None
    if platform_name:
        pool = [d for d in pool if d.get("platform") == platform_name]
    if kind:
        wanted = {"emulator", "simulator"} if kind in {"emulator", "simulator"} \
            else {kind}
        pool = [d for d in pool if d.get("kind") in wanted]
    if selector:
        exact = [d for d in pool if d.get("id") == selector]
        if exact:
            return exact
        needle = selector.casefold()
        pool = [
            d for d in pool
            if any(needle in str(d.get(k, "")).casefold()
                   for k in ("id", "name", "model"))
        ]
    return pool


# --- Geometry and targeting (pure) ----------------------------------------


def parse_xy(text: str) -> tuple[float, float]:
    """Parse ``X,Y``."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 2:
        raise OpError(f"expected X,Y, got {text!r}")
    try:
        return float(parts[0]), float(parts[1])
    except ValueError as exc:
        raise OpError(f"expected numbers in X,Y, got {text!r}") from exc


def scroll_vector(
    direction: str,
    box: tuple[int, int, int, int],
    distance: float = 0.5,
) -> tuple[int, int, int, int]:
    """Finger path that scrolls content in ``direction`` inside ``box``.

    ``down`` reveals what is below, so the finger moves up. The path stays
    centered and away from the box edges (status bar, gesture areas).
    """
    if direction not in SCROLL_DIRECTIONS:
        raise OpError(f"direction must be one of {', '.join(SCROLL_DIRECTIONS)}")
    distance = min(max(distance, 0.1), 0.8)
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    half_h = round((y2 - y1) * distance / 2)
    half_w = round((x2 - x1) * distance / 2)
    if direction == "down":
        return cx, cy + half_h, cx, cy - half_h
    if direction == "up":
        return cx, cy - half_h, cx, cy + half_h
    if direction == "right":
        return cx + half_w, cy, cx - half_w, cy
    return cx - half_w, cy, cx + half_w, cy


def edge_back_vector(box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """iOS back gesture: swipe right from the left edge."""
    x1, y1, x2, y2 = box
    cy = (y1 + y2) // 2
    return x1 + 2, cy, x1 + round((x2 - x1) * 0.7), cy


def _candidates(items: list[Element], limit: int = 8) -> str:
    lines = [format_element(e) for e in items[:limit]]
    if len(items) > limit:
        lines.append(f"… {len(items) - limit} more")
    return "\n".join(lines)


def resolve_target(
    listed: list[Element],
    text: str | None = None,
    rid: str | None = None,
    nth: int | None = None,
    exact: bool = False,
    prefer_editable: bool = False,
) -> Element:
    """Pick exactly one element by text or id.

    Exact text matches beat partial ones; among several, a single editable
    one wins when typing (``prefer_editable``), then a single tappable or
    editable one. Still ambiguous → NeedsChoice (use --nth/--index).
    """
    hits = find_elements(listed, text=text, rid=rid, exact=exact)
    what = f'id "{rid}"' if rid else f'text "{text}"'
    if not hits:
        raise OpError(f"no element with {what} on screen")
    if nth is not None:
        if not 1 <= nth <= len(hits):
            raise OpError(f"--nth {nth} out of range: {len(hits)} match(es)")
        return hits[nth - 1]
    if text and not rid:
        needle = " ".join(text.split()).casefold()
        exact_hits = [
            e for e in hits
            if needle in {" ".join(f.split()).casefold()
                          for f in (e.text, e.desc, e.value) if f}
        ]
        hits = exact_hits or hits
    if len(hits) == 1:
        return hits[0]
    if prefer_editable:
        editable = [e for e in hits if e.editable]
        if len(editable) == 1:
            return editable[0]
    actionable = [e for e in hits if e.clickable or e.editable]
    if len(actionable) == 1:
        return actionable[0]
    raise NeedsChoice(
        f"{len(hits)} elements match {what}; add --nth K (1-based, in this "
        f"order) or use --index N:\n{_candidates(hits)}"
    )


def relocate(old: Element, listed: list[Element]) -> Element | None:
    """Find an element from an earlier listing in a fresh one."""
    same = [
        e for e in listed
        if e.kind == old.kind and e.label == old.label and e.rid == old.rid
    ]
    if not same:
        return None
    ox, oy = old.center
    return min(same, key=lambda e: abs(e.center[0] - ox) + abs(e.center[1] - oy))


# --- Backends -------------------------------------------------------------


class Backend:
    """Common interface; subclasses implement what their device supports."""

    name = "base"

    def __init__(self, device: dict[str, str], session: dict[str, Any]) -> None:
        self.device = device
        self.session = session
        self.id = device["id"]

    def unsupported(self, action: str) -> NeedsSetup:
        """Error for an action this backend cannot do."""
        return NeedsSetup("", f"{action} is not supported by the {self.name} backend")

    def header(self) -> str:
        """First line of a listing: foreground app and screen state."""
        return ""

    def dump(self) -> list[Element]:
        raise self.unsupported("reading the UI tree")

    def tap(self, x: float, y: float) -> None:
        raise self.unsupported("tapping")

    def long_press(self, x: float, y: float) -> None:
        raise self.unsupported("long press")

    def swipe(self, x1: float, y1: float, x2: float, y2: float, ms: int) -> None:
        raise self.unsupported("swiping")

    def type_text(self, text: str) -> str:
        raise self.unsupported("typing")

    def delete_chars(self, count: int) -> None:
        raise self.unsupported("deleting text")

    def key(self, name: str, box: tuple[int, int, int, int]) -> str:
        raise self.unsupported("pressing keys")

    def launch(self, app_id: str) -> None:
        raise self.unsupported("launching apps")

    def apps(self, grep: str) -> list[str]:
        raise self.unsupported("listing apps")

    def screenshot(self, out: Path) -> Path:
        raise self.unsupported("screenshots")

    def coord_ratio(self, png_width: int) -> float:
        """Screenshot pixels → tap units."""
        return 1.0

    def screen_bounds(self) -> tuple[int, int, int, int]:
        """Screen box in tap units, when no UI dump is available."""
        raise OpError("unknown screen size — the UI tree is unavailable")


class AdbBackend(Backend):
    """Android over adb."""

    name = "adb"

    def header(self) -> str:
        return android_adb.status_line(android_adb.device_status(self.id))

    def dump(self) -> list[Element]:
        try:
            return android_adb.dump_elements(self.id)
        except android_adb.AdbError as exc:
            raise OpError(str(exc)) from exc

    def _call(self, func: Any, *args: Any) -> Any:
        try:
            return func(self.id, *args)
        except android_adb.AdbError as exc:
            if "ADBKeyboard" in str(exc):
                if is_declined(self.session, "adbkeyboard", time.time()):
                    raise NeedsSetup(
                        "adbkeyboard",
                        "typing non-ASCII text needs ADBKeyboard, which the user "
                        "declined — do not ask again; ask the user to type it",
                    ) from exc
                raise NeedsSetup("adbkeyboard", str(exc)) from exc
            raise OpError(str(exc)) from exc

    def tap(self, x: float, y: float) -> None:
        self._call(android_adb.tap, round(x), round(y))

    def long_press(self, x: float, y: float) -> None:
        self._call(android_adb.long_press, round(x), round(y))

    def swipe(self, x1: float, y1: float, x2: float, y2: float, ms: int) -> None:
        self._call(android_adb.swipe, round(x1), round(y1), round(x2), round(y2), ms)

    def type_text(self, text: str) -> str:
        return self._call(android_adb.type_text, text)

    def delete_chars(self, count: int) -> None:
        codes = " ".join(["KEYCODE_MOVE_END"] + ["KEYCODE_DEL"] * count)
        self._call(android_adb.shell, f"input keyevent {codes}")

    def key(self, name: str, box: tuple[int, int, int, int]) -> str:
        try:
            self._call(android_adb.press_key, name)
        except ValueError as exc:
            raise OpError(str(exc)) from exc
        return name

    def launch(self, app_id: str) -> None:
        self._call(android_adb.launch, app_id)

    def apps(self, grep: str) -> list[str]:
        return self._call(android_adb.list_packages, grep)

    def screenshot(self, out: Path) -> Path:
        return self._call(android_adb.screenshot, out)

    def screen_bounds(self) -> tuple[int, int, int, int]:
        size = android_adb.screen_size(self.id)
        if not size:
            raise OpError("could not read the screen size (wm size)")
        return (0, 0, size[0], size[1])


def _run(cmd: list[str], timeout: int = 30, stdin: str | None = None) -> str:
    """Run a command; raise OpError with its stderr on failure."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, input=stdin,
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise OpError(f"{cmd[0]} {cmd[1]} timed out") from exc
    except FileNotFoundError as exc:
        raise OpError(f"{cmd[0]} not found") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise OpError(f"{' '.join(cmd[:2])} failed: {detail}")
    return proc.stdout


def simulator_apps(udid: str, grep: str) -> list[str]:
    """Installed apps of a simulator as ``bundle-id  (name)``."""
    plist = _run(["xcrun", "simctl", "listapps", udid])
    data = json.loads(_run(["plutil", "-convert", "json", "-o", "-", "-"],
                           stdin=plist))
    return filter_apps(
        [(bid, info.get("CFBundleDisplayName") or info.get("CFBundleName") or "")
         for bid, info in data.items() if isinstance(info, dict)],
        grep,
    )


def physical_ios_apps(udid: str, grep: str) -> list[str]:
    """Installed apps of a physical iOS device via devicectl."""
    raw = _run(["xcrun", "devicectl", "device", "info", "apps", "--device", udid,
                "--include-all-apps", "-j", "-"], timeout=60)
    start = raw.find("{")
    data = json.loads(raw[start:]) if start >= 0 else {}
    apps = data.get("result", {}).get("apps", [])
    return filter_apps(
        [(a.get("bundleIdentifier", ""), a.get("name", "")) for a in apps], grep
    )


def filter_apps(pairs: list[tuple[str, str]], grep: str) -> list[str]:
    """``bundle-id  (name)`` lines whose id or name contains ``grep``."""
    needle = grep.casefold()
    items = sorted((str(b), str(n or "")) for b, n in pairs if b)
    return [f"{b}  ({n})" if n else b for b, n in items
            if needle in b.casefold() or needle in n.casefold()]


class IosBase(Backend):
    """Pieces shared by the iOS backends."""

    kind = "simulator"

    def launch(self, app_id: str) -> None:
        if self.device.get("kind") == "simulator":
            _run(["xcrun", "simctl", "launch", self.id, app_id])
        else:
            _run(["xcrun", "devicectl", "device", "process", "launch",
                  "--device", self.id, app_id], timeout=60)

    def apps(self, grep: str) -> list[str]:
        if self.device.get("kind") == "simulator":
            return simulator_apps(self.id, grep)
        return physical_ios_apps(self.id, grep)

    def screenshot(self, out: Path) -> Path:
        code = ios_devices.take_screenshot(
            self.id, self.device.get("kind", "simulator"), out, quiet=True
        )
        if code != 0:
            raise OpError("screenshot failed — is the device awake and unlocked?")
        return out


AXE_KEYS = {"enter": ["key", "40"], "return": ["key", "40"],
            "delete": ["key", "42"], "backspace": ["key", "42"],
            "tab": ["key", "43"], "escape": ["key", "41"],
            "home": ["button", "home"], "lock": ["button", "lock"],
            "siri": ["button", "siri"]}


class AxeBackend(IosBase):
    """iOS simulator through the AXe CLI."""

    name = "axe"

    def __init__(self, device: dict[str, str], session: dict[str, Any]) -> None:
        super().__init__(device, session)
        self.app = ""

    def axe(self, *args: str, stdin: str | None = None) -> str:
        return _run(["axe", *args, "--udid", self.id], stdin=stdin)

    def header(self) -> str:
        return f"app: {self.app or 'unknown'}" if self.app else ""

    def dump(self) -> list[Element]:
        try:
            elements = ios_devices.axe_elements(self.id)
        except ios_devices.UiUnavailable as exc:
            raise OpError(str(exc)) from exc
        apps = [e for e in elements if e.kind == "Application"]
        self.app = apps[0].label if apps else ""
        return elements

    def tap(self, x: float, y: float) -> None:
        self.axe("tap", "-x", str(round(x)), "-y", str(round(y)))

    def long_press(self, x: float, y: float) -> None:
        self.axe("touch", "-x", str(round(x)), "-y", str(round(y)),
                 "--down", "--up", "--delay", "1.0")

    def swipe(self, x1: float, y1: float, x2: float, y2: float, ms: int) -> None:
        self.axe("swipe", "--start-x", str(round(x1)), "--start-y", str(round(y1)),
                 "--end-x", str(round(x2)), "--end-y", str(round(y2)))

    def type_text(self, text: str) -> str:
        if all(32 <= ord(ch) < 127 for ch in text):
            self.axe("type", "--stdin", stdin=text)
            return "axe type"
        # AXe types through the keyboard layout, which has no keys for CJK
        # or emoji: paste from the simulator pasteboard instead.
        _run(["xcrun", "simctl", "pbcopy", self.id], stdin=text)
        self.axe("key-combo", "--modifiers", "227", "--key", "25")
        return "paste (simctl pbcopy + Cmd+V)"

    def delete_chars(self, count: int) -> None:
        self.axe("key-sequence", "--keycodes", ",".join(["42"] * count))

    def key(self, name: str, box: tuple[int, int, int, int]) -> str:
        lowered = name.lower()
        if lowered == "back":
            self.axe("gesture", "swipe-from-left-edge")
            return "back (edge swipe)"
        if lowered not in AXE_KEYS:
            raise OpError(f"unknown key {name!r}; iOS keys: back, "
                          + ", ".join(sorted(AXE_KEYS)))
        self.axe(*AXE_KEYS[lowered])
        return lowered

    def coord_ratio(self, png_width: int) -> float:
        box = screen_box(self.dump())
        width = box[2] - box[0]
        return width / png_width if width > 0 and png_width else 1.0


class WdaBackend(IosBase):
    """iOS device or simulator through WebDriverAgent."""

    name = "wda"

    def __init__(self, device: dict[str, str], session: dict[str, Any]) -> None:
        super().__init__(device, session)
        self.client = WdaClient(session.get("wda_url"),
                                session.get("wda_session", ""))

    def _wrap(self, func: Any, *args: Any) -> Any:
        try:
            result = func(*args)
        except WdaError as exc:
            raise OpError(str(exc)) from exc
        self.session["wda_session"] = self.client.session_id
        return result

    def header(self) -> str:
        app = self.client.active_app()
        return f"app: {app}" if app else ""

    def dump(self) -> list[Element]:
        return self._wrap(self.client.source)

    def tap(self, x: float, y: float) -> None:
        self._wrap(self.client.tap, x, y)

    def long_press(self, x: float, y: float) -> None:
        self._wrap(self.client.tap, x, y, 1000)

    def swipe(self, x1: float, y1: float, x2: float, y2: float, ms: int) -> None:
        self._wrap(self.client.swipe, x1, y1, x2, y2, ms)

    def type_text(self, text: str) -> str:
        self._wrap(self.client.type_text, text)
        return "wda keys"

    def delete_chars(self, count: int) -> None:
        self._wrap(self.client.type_text, "\b" * count)

    def key(self, name: str, box: tuple[int, int, int, int]) -> str:
        lowered = name.lower()
        if lowered == "back":
            if box[2] <= box[0]:
                box = self.screen_bounds()
            self.swipe(*edge_back_vector(box), 300)
            return "back (edge swipe)"
        if lowered == "home":
            self._wrap(self.client.home)
        elif lowered in {"volume_up", "volume_down"}:
            self._wrap(self.client.press_button,
                       "volumeUp" if lowered == "volume_up" else "volumeDown")
        elif lowered in {"enter", "return"}:
            self._wrap(self.client.type_text, "\n")
        elif lowered in {"delete", "backspace"}:
            self._wrap(self.client.type_text, "\b")
        else:
            raise OpError(f"unknown key {name!r}; iOS keys: back, home, enter, "
                          "delete, volume_up, volume_down")
        return lowered

    def launch(self, app_id: str) -> None:
        self._wrap(self.client.launch, app_id)

    def screenshot(self, out: Path) -> Path:
        return self._wrap(self.client.screenshot, out)

    def coord_ratio(self, png_width: int) -> float:
        width, _ = self._wrap(self.client.window_size)
        return width / png_width if width and png_width else 1.0

    def screen_bounds(self) -> tuple[int, int, int, int]:
        width, height = self._wrap(self.client.window_size)
        return (0, 0, width, height)


class ScreenshotBackend(IosBase):
    """iOS without AXe or WDA: screenshots and app launch only."""

    name = "screenshot"

    def unsupported(self, action: str) -> NeedsSetup:
        now = time.time()
        if self.device.get("kind") == "simulator":
            tool, how = "axe", "install AXe (brew install cameroncooke/axe/axe)"
        else:
            tool, how = "wda", "set up WebDriverAgent (references/setup.md)"
        if is_declined(self.session, tool, now):
            return NeedsSetup(
                tool,
                f"{action} needs {tool.upper()}, which the user declined to set "
                "up — do not ask again; read screenshots (`shot`) and tell the "
                "user which step to do by hand",
            )
        return NeedsSetup(
            tool,
            f"{action} on this {self.device.get('kind')} iOS device needs a "
            f"control tool: {how}. Ask the user once whether to set it up; if "
            f"they decline, run `setup-declined {tool}` and use `shot`.",
        )


BACKENDS: dict[str, type[Backend]] = {
    "adb": AdbBackend, "axe": AxeBackend, "wda": WdaBackend,
    "screenshot": ScreenshotBackend,
}


# --- Operator -------------------------------------------------------------


class Operator:
    """Runs commands against the session's device."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.session = load_session(path)

    def save(self) -> None:
        save_session(self.path, self.session)

    # devices / use ------------------------------------------------------

    def list_devices(self, platform_name: str | None) -> list[dict[str, str]]:
        devices: list[dict[str, str]] = []
        if platform_name in (None, "android") and android_adb.adb_available():
            try:
                devices.extend(android_adb.list_devices())
            except android_adb.AdbError as exc:
                print(f"WARNING: adb: {exc}", file=sys.stderr)
        if platform_name in (None, "ios") and ios_devices.preflight() is None:
            for dev in ios_devices.list_devices(probe=True):
                dev = dict(dev)
                dev["id"] = dev.pop("udid")
                devices.append(dev)
        return devices

    def capabilities(self, devices: list[dict[str, str]], wda_url: str) -> None:
        axe_ok = ios_devices.axe_available()
        needs_wda = any(d.get("platform") == "ios" and not (
            d.get("kind") == "simulator" and axe_ok) for d in devices)
        info: dict[str, Any] | None = None
        if needs_wda:
            client = WdaClient(wda_url)
            if client.status() is not None:
                info = client.device_info()
        for dev in devices:
            dev["backend"] = choose_backend(dev, axe_ok, wda_matches(dev, info))

    def cmd_devices(self, platform_name: str | None, as_json: bool) -> int:
        wda_url = self.session.get("wda_url") or default_url()
        devices = self.list_devices(platform_name)
        self.capabilities(devices, wda_url)
        self.session["devices"] = devices
        self.session["devices_at"] = time.time()
        self.save()
        if as_json:
            print(json.dumps(devices, ensure_ascii=False, indent=2))
            return 0
        if not devices:
            print("No devices found. Android: connect with USB debugging on, or "
                  "start an emulator. iOS: connect and unlock a paired device, "
                  "or boot a simulator (open -a Simulator).")
            return EXIT_ERROR
        for i, dev in enumerate(devices, start=1):
            if is_usable(dev):
                status = describe_backend(dev, dev["backend"], wda_url)
            else:
                status = f"unusable: {dev.get('state')}"
            print(f"{i}. {device_label(dev)} → {status}")
        return 0

    def cmd_use(self, selector: str | None, platform_name: str | None,
                kind: str | None, wda_url: str | None, show_ui: bool) -> int:
        if wda_url:
            self.session["wda_url"] = wda_url
            self.session.pop("wda_session", None)
        url = self.session.get("wda_url") or default_url()
        listed_at = self.session.get("devices_at", 0)
        fresh = time.time() - listed_at < DEVICE_LIST_TTL_SECONDS
        devices = self.session.get("devices") if fresh and not wda_url else None
        if not devices:
            devices = self.list_devices(platform_name)
            self.session["devices_at"] = time.time()
        # Recompute even for a cached listing: the user may just have
        # installed AXe or started WebDriverAgent.
        self.capabilities(devices, url)
        self.session["devices"] = devices
        matches = [d for d in select_devices(devices, selector, platform_name, kind)
                   if is_usable(d)]
        if not matches:
            self.save()
            raise OpError("no usable device matches; run `devices` and check "
                          "the connection / unlock state")
        if len(matches) > 1:
            self.save()
            raise NeedsChoice(
                "several devices match — ask the user which one, then run "
                "`use <number|id>`:\n" + "\n".join(
                    f"{devices.index(d) + 1}. {device_label(d)} → "
                    f"{describe_backend(d, d['backend'], url)}" for d in matches)
            )
        device = matches[0]
        run_dir = Path(tempfile.mkdtemp(dir=cache_dir()))
        self.session.update({
            "device": device, "backend": device["backend"],
            "run_dir": str(run_dir), "elements": [], "shots": 0,
        })
        self.session.pop("image_map", None)
        self.save()
        print(f"using {device_label(device)} → "
              f"{describe_backend(device, device['backend'], url)}")
        if show_ui and device["backend"] != "screenshot":
            return self.cmd_ui(False)
        return 0

    # helpers --------------------------------------------------------------

    def backend(self) -> Backend:
        device = self.session.get("device")
        if not device:
            raise OpError("no device selected — run `use` first")
        return BACKENDS[self.session.get("backend", "screenshot")](
            device, self.session)

    def remember(self, listed: list[Element]) -> None:
        self.session["elements"] = [e.to_dict() for e in listed]
        self.session["elements_at"] = time.time()

    def last_listing(self) -> list[Element]:
        return [Element.from_dict(d) for d in self.session.get("elements", [])]

    def fresh(self, backend: Backend) -> list[Element]:
        listed = visible_elements(backend.dump())
        self.remember(listed)
        return listed

    def settle(self, backend: Backend, before: list[Element],
               settle: float, show: bool) -> None:
        """Wait, re-dump, print what changed; one extra wait if nothing did."""
        time.sleep(settle)
        try:
            after = self.fresh(backend)
            if signature(after) == signature(before):
                time.sleep(1.0)
                after = self.fresh(backend)
        except OpError as exc:
            print(f"(could not verify: {exc})")
            return
        header = backend.header()
        if header:
            print(header)
        old_sig, new_sig = signature(before), signature(after)
        if show or is_new_screen(old_sig, new_sig):
            if not show:
                print("new screen:")
            print(render(after))
        else:
            print(diff_summary(old_sig, new_sig))

    def try_fresh(self, backend: Backend) -> list[Element]:
        """Fresh listing, or [] when the tree is unavailable (game, video).

        A missing control tool (NeedsSetup) still propagates.
        """
        try:
            return self.fresh(backend)
        except NeedsSetup:
            raise
        except OpError as exc:
            print(f"(no UI tree: {exc})")
            return []

    @staticmethod
    def bounds(backend: Backend, listed: list[Element]) -> tuple[int, int, int, int]:
        """Screen box from the listing, else from the device."""
        box = screen_box(listed)
        return box if box[2] > box[0] else backend.screen_bounds()

    # commands -------------------------------------------------------------

    def cmd_status(self) -> int:
        device = self.session.get("device")
        if not device:
            print("no device selected — run `devices`, then `use`")
            return 0
        url = self.session.get("wda_url") or default_url()
        print(f"device: {device_label(device)}")
        backend = self.session.get("backend", "")
        print(f"backend: {describe_backend(device, backend, url)}")
        now = time.time()
        declined = [t for t in SETUP_TOOLS if is_declined(self.session, t, now)]
        if declined:
            print(f"setup declined (do not ask again): {', '.join(declined)}")
        age = now - self.session.get("elements_at", 0)
        if self.session.get("elements"):
            print(f"last listing: {len(self.session['elements'])} elements, "
                  f"{age:.0f}s ago")
        return 0

    def cmd_ui(self, keep_all: bool) -> int:
        backend = self.backend()
        header = backend.header()
        listed = visible_elements(backend.dump(), keep_all=keep_all)
        self.remember(listed)
        self.save()
        if header:
            print(header)
        print(render(listed))
        return 0

    def target(self, backend: Backend, args: argparse.Namespace,
               before: list[Element]) -> tuple[float, float, str]:
        """Resolve tap/type target options into a point and a label."""
        if getattr(args, "xy", None):
            x, y = parse_xy(args.xy)
            return x, y, f"@{round(x)},{round(y)}"
        if getattr(args, "img_xy", None):
            image_map = self.session.get("image_map")
            if not image_map:
                raise OpError("no screenshot mapping — run `shot` first")
            ix, iy = parse_xy(args.img_xy)
            x, y = image_to_device(ix, iy, image_map["scale"],
                                   tuple(image_map["offset"]), image_map["ratio"])
            return x, y, f"image {ix:g},{iy:g} → @{x},{y}"
        if args.index is not None:
            old = next((e for e in self.last_listing() if e.index == args.index), None)
            if old is None:
                raise OpError(f"no element [{args.index}] in the last listing"
                              " — run `ui`")
            el = relocate(old, before)
            if el is None:
                raise OpError(f"element [{args.index}] is no longer on screen — "
                              "the screen changed; run `ui` again")
        else:
            el = resolve_target(before, text=args.text, rid=args.id,
                                nth=args.nth, exact=args.exact,
                                prefer_editable=getattr(args, "editable", False))
        if not el.enabled:
            print(f"WARNING: target is disabled: {format_element(el)}")
        x, y = el.center
        return x, y, format_element(el)

    def cmd_tap(self, args: argparse.Namespace) -> int:
        backend = self.backend()
        if args.xy or args.img_xy:
            before = self.try_fresh(backend)
        else:
            before = self.fresh(backend)
        x, y, label = self.target(backend, args, before)
        if args.long:
            backend.long_press(x, y)
        else:
            backend.tap(x, y)
        print(f"{'long-pressed' if args.long else 'tapped'} {label}")
        self.settle(backend, before, args.settle, args.show)
        self.save()
        return 0

    def cmd_type(self, args: argparse.Namespace) -> int:
        backend = self.backend()
        before = self.fresh(backend)
        field_el: Element | None = None
        if args.into or args.into_id or args.into_index is not None:
            ns = argparse.Namespace(text=args.into, id=args.into_id,
                                    index=args.into_index, nth=args.nth,
                                    exact=args.exact, xy=None, img_xy=None,
                                    editable=True)
            x, y, label = self.target(backend, ns, before)
            field_el = next((e for e in before if e.center == (x, y)), None)
            backend.tap(x, y)
            print(f"focused {label}")
            time.sleep(0.6)
        if args.clear:
            count = len(field_el.text) + 2 if field_el and field_el.text else 40
            backend.delete_chars(min(count, 200))
        method = backend.type_text(args.text)
        print(f"typed {len(args.text)} chars via {method}")
        if args.enter:
            backend.key("enter", screen_box(before))
            print("pressed enter")
        self.settle(backend, before, args.settle, args.show)
        self.save()
        return 0

    def cmd_key(self, name: str, settle: float, show: bool) -> int:
        backend = self.backend()
        screen_off_keys = {"wake", "power", "sleep"}
        before = [] if name.lower() in screen_off_keys else self.try_fresh(backend)
        done = backend.key(name, screen_box(before))
        print(f"pressed {done}")
        if name.lower() in screen_off_keys:
            time.sleep(settle)
            header = backend.header()
            if header:
                print(header)
        else:
            self.settle(backend, before, settle, show)
        self.save()
        return 0

    def cmd_scroll(self, direction: str, distance: float,
                   in_index: int | None, settle: float, show: bool) -> int:
        backend = self.backend()
        before = self.try_fresh(backend)
        box = self.bounds(backend, before)
        if in_index is not None:
            old = next((e for e in self.last_listing() if e.index == in_index), None)
            if old is None:
                raise OpError(f"no element [{in_index}] — run `ui`")
            box = old.bounds
        x1, y1, x2, y2 = scroll_vector(direction, box, distance)
        backend.swipe(x1, y1, x2, y2, 350)
        print(f"scrolled {direction}")
        self.settle(backend, before, settle, show)
        self.save()
        return 0

    def cmd_swipe(self, start: str, end: str, ms: int, settle: float) -> int:
        backend = self.backend()
        before = self.try_fresh(backend)
        (x1, y1), (x2, y2) = parse_xy(start), parse_xy(end)
        backend.swipe(x1, y1, x2, y2, ms)
        print(f"swiped {round(x1)},{round(y1)} → {round(x2)},{round(y2)}")
        self.settle(backend, before, settle, False)
        self.save()
        return 0

    def cmd_scroll_to(self, text: str, direction: str, max_swipes: int) -> int:
        backend = self.backend()
        listed = self.fresh(backend)
        for attempt in range(max_swipes + 1):
            hits = find_elements(listed, text=text)
            if hits:
                print(f"found after {attempt} scroll(s):")
                print(_candidates(hits, 5))
                self.save()
                return 0
            if attempt == max_swipes:
                break
            backend.swipe(*scroll_vector(direction, screen_box(listed), 0.5), 350)
            time.sleep(0.8)
            previous = signature(listed)
            listed = self.fresh(backend)
            if signature(listed) == previous:
                self.save()
                raise OpError(f'"{text}" not found — reached the end scrolling '
                              f"{direction}")
        self.save()
        raise OpError(f'"{text}" not found after {max_swipes} scrolls')

    def cmd_wait(self, text: str, gone: bool, timeout: float) -> int:
        backend = self.backend()
        deadline = time.time() + timeout
        while True:
            try:
                listed = self.fresh(backend)
                hits = find_elements(listed, text=text)
            except OpError:
                hits, listed = [], []
            if bool(hits) != gone:
                self.save()
                print(f'"{text}" {"gone" if gone else "appeared"}')
                if hits:
                    print(_candidates(hits, 3))
                return 0
            if time.time() >= deadline:
                self.save()
                goal = "disappear" if gone else "appear"
                raise OpError(f'timed out after {timeout:g}s waiting for "{text}" '
                              f"to {goal}")
            time.sleep(1.0)

    def cmd_launch(self, app_id: str, settle: float) -> int:
        backend = self.backend()
        backend.launch(app_id)
        print(f"launched {app_id}")
        if self.session.get("backend") != "screenshot":
            time.sleep(max(settle, 2.0))
            return self.cmd_ui(False)
        return 0

    def cmd_apps(self, grep: str) -> int:
        names = self.backend().apps(grep)
        shown = names[:50]
        print("\n".join(shown) if shown else "no matching apps")
        if len(names) > len(shown):
            print(f"… {len(names) - len(shown)} more — narrow with --grep")
        return 0

    def cmd_shot(self, max_side: int, crop_text: str | None) -> int:
        backend = self.backend()
        run_dir = Path(self.session.get("run_dir") or tempfile.mkdtemp(dir=cache_dir()))
        run_dir.mkdir(parents=True, exist_ok=True)
        self.session["shots"] = int(self.session.get("shots", 0)) + 1
        png = backend.screenshot(run_dir / f"shot-{self.session['shots']}.png")
        width, _ = png_size(png.read_bytes())
        crop = parse_crop(crop_text) if crop_text else None
        result = shrink(png, max_side=max_side, crop=crop)
        ratio = backend.coord_ratio(width) if self.session.get("backend") != \
            "screenshot" else 1.0
        self.session["image_map"] = {"scale": result.scale,
                                     "offset": list(result.offset), "ratio": ratio}
        self.save()
        print(result.describe())
        if self.session.get("backend") != "screenshot":
            print("tap a point on this image with: tap --img-xy X,Y")
        return 0

    def cmd_setup_declined(self, tool: str) -> int:
        self.session.setdefault("declined", {})[tool] = time.time()
        self.save()
        print(f"recorded: user declined {tool} setup — not asking again for 8 h")
        return 0


# --- CLI ------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Argument parser for every subcommand."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("devices", help="List devices and what each allows")
    p.add_argument("--platform", choices=["android", "ios"])
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("use", help="Select the device to operate")
    p.add_argument("selector", nargs="?",
                   help="Number from `devices`, an id, or part of the name")
    p.add_argument("--platform", choices=["android", "ios"])
    p.add_argument("--kind", choices=["physical", "emulator", "simulator"])
    p.add_argument("--wda-url", help="WebDriverAgent URL for iOS")
    p.add_argument("--no-ui", action="store_true", help="Skip the first listing")

    sub.add_parser("status", help="Show the selected device and backend")

    p = sub.add_parser("ui", help="Print the screen as a numbered list")
    p.add_argument("--all", action="store_true")

    def add_target(p: argparse.ArgumentParser, required: bool) -> None:
        group = p.add_mutually_exclusive_group(required=required)
        group.add_argument("--text", help="Visible text / description to match")
        group.add_argument("--id", help="Resource id / accessibility id")
        group.add_argument("--index", type=int, help="Number from the last `ui`")
        group.add_argument("--xy", help="Device coordinates X,Y")
        group.add_argument("--img-xy", help="Coordinates on the last `shot` image")

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--settle", type=float, default=SETTLE_SECONDS,
                       help="Seconds to wait before verifying")
        p.add_argument("--show", action="store_true",
                       help="Print the full new listing instead of the diff")

    p = sub.add_parser("tap", help="Tap an element and report what changed")
    add_target(p, True)
    p.add_argument("--nth", type=int, help="Pick the Nth match (1-based)")
    p.add_argument("--exact", action="store_true", help="Exact text match only")
    p.add_argument("--long", action="store_true", help="Long press")
    add_common(p)

    p = sub.add_parser("type", help="Type text, optionally into a field")
    p.add_argument("text")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--into", help="Tap the field with this text first")
    group.add_argument("--into-id", help="Tap the field with this id first")
    group.add_argument("--into-index", type=int, help="Tap field [N] first")
    p.add_argument("--nth", type=int)
    p.add_argument("--exact", action="store_true")
    p.add_argument("--clear", action="store_true", help="Delete existing text first")
    p.add_argument("--enter", action="store_true", help="Press enter afterwards")
    add_common(p)

    p = sub.add_parser("key", help="Press a key: back, home, enter, ...")
    p.add_argument("name")
    add_common(p)

    p = sub.add_parser("scroll", help="Scroll content in a direction")
    p.add_argument("direction", choices=SCROLL_DIRECTIONS)
    p.add_argument("--distance", type=float, default=0.5,
                   help="Fraction of the area to move (0.1–0.8)")
    p.add_argument("--in-index", type=int, help="Scroll inside element [N]")
    add_common(p)

    p = sub.add_parser("swipe", help="Swipe between two device points")
    p.add_argument("--from", dest="start", required=True)
    p.add_argument("--to", dest="end", required=True)
    p.add_argument("--ms", type=int, default=300)
    p.add_argument("--settle", type=float, default=SETTLE_SECONDS)

    p = sub.add_parser("scroll-to", help="Scroll until text is on screen")
    p.add_argument("text")
    p.add_argument("--dir", default="down", choices=SCROLL_DIRECTIONS)
    p.add_argument("--max", type=int, default=8)

    p = sub.add_parser("wait", help="Wait for text to appear or disappear")
    p.add_argument("--text", required=True)
    p.add_argument("--gone", action="store_true")
    p.add_argument("--timeout", type=float, default=15)

    p = sub.add_parser("launch", help="Launch an app by package / bundle id")
    p.add_argument("app_id")
    p.add_argument("--settle", type=float, default=2.0)

    p = sub.add_parser("apps", help="List installed apps")
    p.add_argument("--grep", default="")

    p = sub.add_parser("shot", help="Screenshot, downscaled for reading")
    p.add_argument("--max-side", type=int, default=DEFAULT_MAX_SIDE)
    p.add_argument("--crop", help="x,y,w,h in screenshot pixels")

    p = sub.add_parser("setup-declined", help="Record that the user said no")
    p.add_argument("tool", choices=SETUP_TOOLS)
    return parser


def dispatch(op: Operator, args: argparse.Namespace) -> int:
    """Run one parsed command."""
    cmd = args.command
    if cmd == "devices":
        return op.cmd_devices(args.platform, args.json)
    if cmd == "use":
        return op.cmd_use(args.selector, args.platform, args.kind, args.wda_url,
                          not args.no_ui)
    if cmd == "status":
        return op.cmd_status()
    if cmd == "ui":
        return op.cmd_ui(args.all)
    if cmd == "tap":
        return op.cmd_tap(args)
    if cmd == "type":
        return op.cmd_type(args)
    if cmd == "key":
        return op.cmd_key(args.name, args.settle, args.show)
    if cmd == "scroll":
        return op.cmd_scroll(args.direction, args.distance, args.in_index,
                             args.settle, args.show)
    if cmd == "swipe":
        return op.cmd_swipe(args.start, args.end, args.ms, args.settle)
    if cmd == "scroll-to":
        return op.cmd_scroll_to(args.text, args.dir, args.max)
    if cmd == "wait":
        return op.cmd_wait(args.text, args.gone, args.timeout)
    if cmd == "launch":
        return op.cmd_launch(args.app_id, args.settle)
    if cmd == "apps":
        return op.cmd_apps(args.grep)
    if cmd == "shot":
        return op.cmd_shot(args.max_side, args.crop)
    return op.cmd_setup_declined(args.tool)


def main() -> int:
    """CLI entry point."""
    args = build_parser().parse_args()
    op = Operator(session_path())
    try:
        return dispatch(op, args)
    except NeedsChoice as exc:
        print(str(exc))
        return EXIT_CHOOSE
    except NeedsSetup as exc:
        op.save()
        print(f"SETUP NEEDED{f' ({exc.tool})' if exc.tool else ''}: {exc}",
              file=sys.stderr)
        return EXIT_SETUP
    except (OpError, ValueError, OSError) as exc:
        op.save()
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
