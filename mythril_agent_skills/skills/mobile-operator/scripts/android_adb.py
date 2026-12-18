#!/usr/bin/env python3
"""Read and drive an Android device over adb, printing only compact text.

Big outputs (the UI XML, ``dumpsys``) stay inside this script; the agent
gets a numbered element list, the foreground app, and file paths.

Usage:
    android_adb.py devices [--json]
    android_adb.py read --serial <S> [--all]
    android_adb.py screenshot --serial <S> --out <png> [--max-side 1280]
                   [--crop x,y,w,h]
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from screen_image import DEFAULT_MAX_SIDE, parse_crop, shrink
from ui_tree import Element, parse_uiautomator_xml, render, visible_elements

ADB_TIMEOUT = 30
DUMP_TIMEOUT = 25
ADBKEYBOARD_IME = "com.android.adbkeyboard/.AdbIME"

KEYCODES = {
    "back": "KEYCODE_BACK",
    "home": "KEYCODE_HOME",
    "enter": "KEYCODE_ENTER",
    "recent": "KEYCODE_APP_SWITCH",
    "app_switch": "KEYCODE_APP_SWITCH",
    "power": "KEYCODE_POWER",
    "wake": "KEYCODE_WAKEUP",
    "sleep": "KEYCODE_SLEEP",
    "menu": "KEYCODE_MENU",
    "delete": "KEYCODE_DEL",
    "backspace": "KEYCODE_DEL",
    "tab": "KEYCODE_TAB",
    "escape": "KEYCODE_ESCAPE",
    "search": "KEYCODE_SEARCH",
    "volume_up": "KEYCODE_VOLUME_UP",
    "volume_down": "KEYCODE_VOLUME_DOWN",
    "move_end": "KEYCODE_MOVE_END",
}


class AdbError(RuntimeError):
    """An adb command failed; the message is safe to show the user."""


# --- Pure parsing ---------------------------------------------------------


def parse_adb_devices(output: str) -> list[dict[str, str]]:
    """Parse ``adb devices -l`` into device rows.

    Every attached device is returned with its adb state; only rows whose
    ``state`` is ``device`` are usable.
    """
    devices: list[dict[str, str]] = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        fields = line.split()
        if len(fields) < 2:
            continue
        serial, state = fields[0], fields[1]
        props = dict(f.split(":", 1) for f in fields[2:] if ":" in f)
        model = props.get("model", "").replace("_", " ")
        product = props.get("product", "")
        emulator = (
            serial.startswith("emulator-")
            or product.startswith(("sdk", "emulator", "generic"))
            or model.lower().startswith(("sdk ", "android sdk"))
        )
        if "usb" in props:
            transport = "usb"
        elif emulator:
            transport = "emulator"
        else:
            transport = "wifi"
        devices.append(
            {
                "platform": "android",
                "kind": "emulator" if emulator else "physical",
                "id": serial,
                "name": model or serial,
                "model": model,
                "state": state,
                "transport": transport,
            }
        )
    return devices


def parse_focus(dumpsys_window: str) -> str:
    """Return ``package/activity`` of the foreground app from dumpsys window.

    ``mCurrentFocus`` can name a system window (``NotificationShade`` on the
    lock screen), so ``mFocusedApp`` is the fallback.
    """
    for key in ("mCurrentFocus", "mFocusedApp"):
        for match in re.finditer(rf"{key}=\S+\{{[^}}]*\}}", dumpsys_window):
            comp = re.search(r"\s(\S+/\S+?)(?:\s|\})", match.group(0))
            if comp:
                return comp.group(1)
    return ""


def parse_wakefulness(dumpsys_power: str) -> str:
    """Return Awake, Asleep, Dozing or Dreaming ("" when unknown)."""
    match = re.search(r"mWakefulness=([A-Za-z]+)", dumpsys_power)
    return match.group(1) if match else ""


def parse_keyguard(dumpsys_window: str) -> bool:
    """True when the lock screen is showing."""
    patterns = (r"isKeyguardShowing=true", r"mShowingLockscreen=true",
                r"mDreamingLockscreen=true")
    return any(re.search(p, dumpsys_window) for p in patterns)


def parse_wm_size(output: str) -> tuple[int, int] | None:
    """Parse ``wm size``; an override size wins over the physical size."""
    sizes = dict(re.findall(r"(Physical|Override) size:\s*(\d+x\d+)", output))
    value = sizes.get("Override") or sizes.get("Physical")
    if not value:
        return None
    width, height = value.split("x")
    return int(width), int(height)


def input_text_command(text: str) -> str:
    """Build a device-shell ``input text`` command for ASCII text.

    ``input text`` takes ``%s`` for a space; the rest is shell-quoted.
    """
    return "input text " + shlex.quote(text.replace(" ", "%s"))


def needs_unicode_input(text: str) -> bool:
    """``input text`` handles printable ASCII only."""
    return any(ord(ch) > 126 or (ord(ch) < 32) for ch in text)


def keycode(name: str) -> str:
    """Map a friendly key name (or a raw KEYCODE_* / number) to a keycode."""
    lowered = name.strip().lower()
    if lowered in KEYCODES:
        return KEYCODES[lowered]
    if name.upper().startswith("KEYCODE_") or name.isdigit():
        return name.upper()
    raise ValueError(
        f"unknown key {name!r}; use one of: {', '.join(sorted(KEYCODES))}"
    )


def is_connection_error(message: str) -> bool:
    """True when adb failed because the device itself is not reachable."""
    lowered = message.lower()
    return any(s in lowered for s in (
        "not found", "offline", "unauthorized", "no devices", "device still",
    ))


def is_png(data: bytes) -> bool:
    """True when the bytes start with a PNG signature."""
    return data.startswith(b"\x89PNG\r\n\x1a\n")


# --- adb wrappers ---------------------------------------------------------


def adb_available() -> bool:
    """True when ``adb`` is on PATH."""
    return shutil.which("adb") is not None


def run_adb(
    serial: str | None, args: list[str], timeout: int = ADB_TIMEOUT
) -> str:
    """Run adb and return stdout; raise AdbError on failure."""
    cmd = ["adb"] + (["-s", serial] if serial else []) + args
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, check=False,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as exc:
        raise AdbError(f"adb {' '.join(args[:2])} timed out") from exc
    except FileNotFoundError as exc:
        raise AdbError("adb not found — install Android platform-tools") from exc
    if proc.returncode != 0:
        raise AdbError((proc.stderr or proc.stdout).strip() or "adb failed")
    return proc.stdout


def shell(serial: str, command: str, timeout: int = ADB_TIMEOUT) -> str:
    """Run one device-shell command line."""
    return run_adb(serial, ["shell", command], timeout)


def list_devices() -> list[dict[str, str]]:
    """List attached Android devices and emulators."""
    return parse_adb_devices(run_adb(None, ["devices", "-l"]))


def dump_ui_raw(serial: str, attempts: int = 3) -> str:
    """Return the UI hierarchy XML, retrying while the screen animates.

    Streams the dump through ``exec-out`` (no file on the device); falls
    back to dump-to-file + pull on devices that refuse ``/dev/tty``.
    """
    last_error = ""
    for attempt in range(attempts):
        try:
            out = run_adb(serial, ["exec-out", "uiautomator", "dump", "/dev/tty"],
                          DUMP_TIMEOUT)
        except AdbError as exc:
            if is_connection_error(str(exc)):
                raise AdbError(f"{exc} — is the device still connected? "
                               "Run `adb devices`") from exc
            out, last_error = "", str(exc)
        if "<hierarchy" in out:
            return out
        last_error = out.strip() or last_error
        if attempt < attempts - 1:
            time.sleep(0.7)
    remote = "/sdcard/window_dump.xml"
    try:
        shell(serial, f"uiautomator dump {remote}", DUMP_TIMEOUT)
        out = shell(serial, f"cat {remote}")
        shell(serial, f"rm -f {remote}")
    except AdbError as exc:
        last_error = str(exc)
        out = ""
    if "<hierarchy" in out:
        return out
    raise AdbError(
        "uiautomator dump failed"
        + (f": {last_error}" if last_error else "")
        + " — the screen may be animating, playing video, or a game; "
        "use a screenshot instead"
    )


def dump_elements(serial: str) -> list[Element]:
    """Dump and parse the current UI hierarchy."""
    return parse_uiautomator_xml(dump_ui_raw(serial))


def device_status(serial: str) -> dict[str, str | bool]:
    """Foreground app, wakefulness and lock-screen state."""
    status: dict[str, str | bool] = {"app": "", "wakefulness": "", "locked": False}
    try:
        window = shell(serial, "dumpsys window")
        status["app"] = parse_focus(window)
        status["locked"] = parse_keyguard(window)
        status["wakefulness"] = parse_wakefulness(shell(serial, "dumpsys power"))
    except AdbError:
        pass
    return status


def status_line(status: dict[str, str | bool]) -> str:
    """``app: pkg/activity`` plus a warning when the screen is off or locked."""
    line = f"app: {status.get('app') or 'unknown'}"
    wake = status.get("wakefulness")
    if wake and wake != "Awake":
        line += f" | screen {wake} (off) — wake it first (key wake)"
    elif status.get("locked"):
        line += " | lock screen — ask the user to unlock (never type a passcode)"
    return line


def screen_size(serial: str) -> tuple[int, int] | None:
    """Screen size in pixels (the unit ``input tap`` takes)."""
    try:
        return parse_wm_size(shell(serial, "wm size"))
    except AdbError:
        return None


def screenshot(serial: str, out: Path) -> Path:
    """Save a PNG screenshot to ``out``."""
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            ["adb", "-s", serial, "exec-out", "screencap", "-p"],
            capture_output=True, timeout=ADB_TIMEOUT, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AdbError("screencap timed out") from exc
    if proc.returncode != 0 or not is_png(proc.stdout):
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise AdbError(f"screencap failed{': ' + detail if detail else ''}")
    out.write_bytes(proc.stdout)
    return out


def tap(serial: str, x: int, y: int) -> None:
    """Tap a point (pixels)."""
    shell(serial, f"input tap {int(x)} {int(y)}")


def long_press(serial: str, x: int, y: int, ms: int = 800) -> None:
    """Long-press a point: a swipe that does not move."""
    shell(serial, f"input swipe {int(x)} {int(y)} {int(x)} {int(y)} {int(ms)}")


def swipe(serial: str, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
    """Swipe from one point to another."""
    shell(serial, f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(ms)}")


def press_key(serial: str, name: str) -> None:
    """Press a key by friendly name (back, home, enter, ...)."""
    shell(serial, f"input keyevent {keycode(name)}")


def adbkeyboard_installed(serial: str) -> bool:
    """True when the ADBKeyboard IME is installed and enabled."""
    try:
        return ADBKEYBOARD_IME in shell(serial, "ime list -s")
    except AdbError:
        return False


def type_text(serial: str, text: str) -> str:
    """Type into the focused field; return which method was used.

    ASCII goes through ``input text``. Anything else (Chinese, emoji) needs
    the ADBKeyboard IME, which is switched in for the call and restored.
    """
    if not needs_unicode_input(text):
        shell(serial, input_text_command(text))
        return "input text"
    if not adbkeyboard_installed(serial):
        raise AdbError(
            "typing non-ASCII text needs the ADBKeyboard IME: install it from "
            "https://github.com/senzhk/ADBKeyBoard (adb install ADBKeyboard.apk),"
            " then run `adb shell ime enable " + ADBKEYBOARD_IME + "`"
        )
    previous = shell(serial, "settings get secure default_input_method").strip()
    payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
    shell(serial, f"ime set {ADBKEYBOARD_IME}")
    time.sleep(0.4)
    try:
        shell(serial, f"am broadcast -a ADB_INPUT_B64 --es msg {payload}")
        time.sleep(0.3)
    finally:
        if previous and previous != "null" and previous != ADBKEYBOARD_IME:
            shell(serial, f"ime set {shlex.quote(previous)}")
    return "ADBKeyboard"


def launch(serial: str, package: str) -> None:
    """Launch an app by package name through its launcher activity."""
    if not re.fullmatch(r"[A-Za-z0-9_.]+", package):
        raise AdbError(f"not a package name: {package!r}")
    out = shell(serial, f"monkey -p {package} -c android.intent.category.LAUNCHER 1")
    if "No activities found" in out or "monkey aborted" in out:
        raise AdbError(f"no launchable activity for {package}")


def list_packages(serial: str, grep: str = "", third_party: bool = False) -> list[str]:
    """Installed package names, optionally filtered by a substring."""
    out = shell(serial, "pm list packages" + (" -3" if third_party else ""))
    names = sorted(line.split(":", 1)[1].strip()
                   for line in out.splitlines() if line.startswith("package:"))
    needle = grep.casefold()
    return [n for n in names if needle in n.casefold()]


# --- CLI ------------------------------------------------------------------


def format_devices(devices: list[dict[str, str]]) -> str:
    """Numbered table of devices."""
    if not devices:
        return "No Android devices attached."
    return "\n".join(
        f"{i}. [{d['kind']}] {d['name']} serial={d['id']} "
        f"state={d['state']} transport={d['transport']}"
        for i, d in enumerate(devices, start=1)
    )


def cmd_read(serial: str, keep_all: bool) -> int:
    """Print the screen state and compact element list."""
    print(status_line(device_status(serial)))
    try:
        listed = visible_elements(dump_elements(serial), keep_all=keep_all)
    except AdbError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(render(listed))
    return 0


def main() -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_dev = sub.add_parser("devices", help="List attached devices")
    p_dev.add_argument("--json", action="store_true")
    p_read = sub.add_parser("read", help="Print the screen as compact text")
    p_read.add_argument("--serial", required=True)
    p_read.add_argument("--all", action="store_true",
                        help="Keep bare layout containers too")
    p_shot = sub.add_parser("screenshot", help="Capture a downscaled screenshot")
    p_shot.add_argument("--serial", required=True)
    p_shot.add_argument("--out", required=True, type=Path)
    p_shot.add_argument("--max-side", type=int, default=DEFAULT_MAX_SIDE,
                        help="Long side in px; 0 keeps full size")
    p_shot.add_argument("--crop", help="x,y,w,h in device pixels")
    args = parser.parse_args()

    if not adb_available():
        print("ERROR: adb not found — install Android platform-tools "
              "(macOS: brew install android-platform-tools)", file=sys.stderr)
        return 2
    try:
        if args.command == "devices":
            devices = list_devices()
            print(json.dumps(devices, ensure_ascii=False, indent=2) if args.json
                  else format_devices(devices))
            return 0
        if args.command == "read":
            return cmd_read(args.serial, args.all)
        png = screenshot(args.serial, args.out)
        crop = parse_crop(args.crop) if args.crop else None
        print(shrink(png, max_side=args.max_side, crop=crop).describe())
        return 0
    except (AdbError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
