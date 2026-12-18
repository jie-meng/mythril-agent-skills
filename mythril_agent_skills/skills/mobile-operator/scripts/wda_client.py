#!/usr/bin/env python3
"""Minimal WebDriverAgent (WDA) HTTP client, standard library only.

WDA is the XCUITest server Appium uses to drive iOS. Once it runs on an
iPhone/iPad (or simulator) and its port is reachable from this Mac, it
gives the accessibility tree, taps, swipes, typing (any Unicode text) and
screenshots. This client never builds or launches WDA; see the setup
reference of the skill that bundles it.

The URL comes from ``--url`` or the ``MOBILE_WDA_URL`` environment
variable, default ``http://127.0.0.1:8100`` (``iproxy 8100 8100`` over USB,
or ``http://<device-ip>:8100`` on the same Wi-Fi).

Usage:
    wda_client.py status [--url URL]
    wda_client.py source [--url URL] [--all]
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ui_tree import Element, parse_wda_source, render, visible_elements

DEFAULT_URL = "http://127.0.0.1:8100"
TIMEOUT = 30
STATUS_TIMEOUT = 4


class WdaError(RuntimeError):
    """A WDA request failed."""


def default_url() -> str:
    """The configured WDA URL."""
    return os.environ.get("MOBILE_WDA_URL", "").strip() or DEFAULT_URL


def normalize_url(url: str) -> str:
    """Validate an http(s) base URL and drop the trailing slash."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WdaError(f"WDA URL must be http(s)://host:port, got {url!r}")
    return url.strip().rstrip("/")


def tap_actions(x: float, y: float, hold_ms: int = 80) -> dict[str, Any]:
    """W3C pointer actions for a tap (or long press with a longer hold)."""
    return {
        "actions": [
            {
                "type": "pointer",
                "id": "finger1",
                "parameters": {"pointerType": "touch"},
                "actions": [
                    {"type": "pointerMove", "duration": 0,
                     "x": round(x), "y": round(y)},
                    {"type": "pointerDown", "button": 0},
                    {"type": "pause", "duration": hold_ms},
                    {"type": "pointerUp", "button": 0},
                ],
            }
        ]
    }


def swipe_actions(
    x1: float, y1: float, x2: float, y2: float, ms: int = 300
) -> dict[str, Any]:
    """W3C pointer actions for a swipe."""
    return {
        "actions": [
            {
                "type": "pointer",
                "id": "finger1",
                "parameters": {"pointerType": "touch"},
                "actions": [
                    {"type": "pointerMove", "duration": 0,
                     "x": round(x1), "y": round(y1)},
                    {"type": "pointerDown", "button": 0},
                    {"type": "pause", "duration": 50},
                    {"type": "pointerMove", "duration": ms,
                     "x": round(x2), "y": round(y2)},
                    {"type": "pointerUp", "button": 0},
                ],
            }
        ]
    }


def error_message(payload: Any) -> str:
    """Pull a readable message out of a WDA error response."""
    if isinstance(payload, dict):
        value = payload.get("value")
        if isinstance(value, dict):
            return str(value.get("message") or value.get("error") or value)
        if value:
            return str(value)
    return str(payload)


class WdaClient:
    """Talks to one WDA server; keeps one session id."""

    def __init__(self, url: str | None = None, session_id: str = "") -> None:
        self.url = normalize_url(url or default_url())
        self.session_id = session_id

    def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: int = TIMEOUT,
    ) -> Any:
        """Send one JSON request and return the decoded response."""
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self.url + path, data=data, method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read() or b"{}")
            except json.JSONDecodeError:
                payload = {}
            raise WdaError(f"WDA {method} {path} → {exc.code}: "
                           f"{error_message(payload)}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise WdaError(f"WDA not reachable at {self.url}: {exc}") from exc
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError as exc:
            raise WdaError(f"WDA {method} {path} returned non-JSON") from exc

    def status(self) -> dict[str, Any] | None:
        """``GET /status``, or None when WDA is not reachable."""
        try:
            data = self.request("GET", "/status", timeout=STATUS_TIMEOUT)
        except WdaError:
            return None
        return data if isinstance(data, dict) else None

    def device_info(self) -> dict[str, Any]:
        """``GET /wda/device/info``: idiom (0 phone, 1 pad), isSimulator, ..."""
        try:
            value = self.request("GET", "/wda/device/info",
                                 timeout=STATUS_TIMEOUT).get("value", {})
        except WdaError:
            return {}
        return value if isinstance(value, dict) else {}

    def ensure_session(self) -> str:
        """Reuse the current session, or create one."""
        if self.session_id:
            try:
                self.request("GET", f"/session/{self.session_id}/window/size")
                return self.session_id
            except WdaError:
                self.session_id = ""
        data = self.request("POST", "/session", {
            "capabilities": {"alwaysMatch": {}, "firstMatch": [{}]}
        })
        sid = data.get("sessionId") or (data.get("value") or {}).get("sessionId")
        if not sid:
            raise WdaError("WDA did not return a session id")
        self.session_id = str(sid)
        return self.session_id

    def source(self) -> list[Element]:
        """The accessibility tree as elements."""
        return parse_wda_source(self.request("GET", "/source?format=json"))

    def window_size(self) -> tuple[int, int]:
        """Screen size in points (the unit taps take)."""
        sid = self.ensure_session()
        value = self.request("GET", f"/session/{sid}/window/size").get("value", {})
        return int(value.get("width", 0)), int(value.get("height", 0))

    def tap(self, x: float, y: float, hold_ms: int = 80) -> None:
        """Tap (or long-press) a point in points."""
        sid = self.ensure_session()
        self.request("POST", f"/session/{sid}/actions", tap_actions(x, y, hold_ms))

    def swipe(self, x1: float, y1: float, x2: float, y2: float, ms: int = 300) -> None:
        """Swipe between two points."""
        sid = self.ensure_session()
        self.request("POST", f"/session/{sid}/actions",
                     swipe_actions(x1, y1, x2, y2, ms))

    def type_text(self, text: str) -> None:
        """Type into the focused element (any Unicode)."""
        sid = self.ensure_session()
        self.request("POST", f"/session/{sid}/wda/keys", {"value": list(text)})

    def home(self) -> None:
        """Go to the home screen."""
        self.request("POST", "/wda/homescreen")

    def press_button(self, name: str) -> None:
        """Press a hardware button: home, volumeUp, volumeDown."""
        sid = self.ensure_session()
        self.request("POST", f"/session/{sid}/wda/pressButton", {"name": name})

    def launch(self, bundle_id: str) -> None:
        """Launch (or activate) an app by bundle id."""
        sid = self.ensure_session()
        self.request("POST", f"/session/{sid}/wda/apps/launch",
                     {"bundleId": bundle_id})

    def active_app(self) -> str:
        """Bundle id of the foreground app ("" when unknown)."""
        try:
            value = self.request("GET", "/wda/activeAppInfo").get("value", {})
        except WdaError:
            return ""
        return str(value.get("bundleId", "")) if isinstance(value, dict) else ""

    def screenshot(self, out: Path) -> Path:
        """Save a PNG screenshot."""
        value = self.request("GET", "/screenshot").get("value", "")
        if not value:
            raise WdaError("WDA returned an empty screenshot")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(base64.b64decode(value))
        return out


def describe_status(status: dict[str, Any] | None, url: str) -> str:
    """One line about whether WDA is usable."""
    if status is None:
        return f"WDA: not reachable at {url}"
    value = status.get("value") or {}
    ready = value.get("ready", True) if isinstance(value, dict) else True
    ios = value.get("ios", {}) if isinstance(value, dict) else {}
    ip = ios.get("ip", "") if isinstance(ios, dict) else ""
    text = f"WDA: {'ready' if ready else 'not ready'} at {url}"
    return text + (f" (device ip {ip})" if ip else "")


def main() -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_status = sub.add_parser("status", help="Check that WDA is reachable")
    p_status.add_argument("--url")
    p_source = sub.add_parser("source", help="Print the screen as compact text")
    p_source.add_argument("--url")
    p_source.add_argument("--all", action="store_true")
    args = parser.parse_args()
    try:
        client = WdaClient(args.url)
        if args.command == "status":
            status = client.status()
            print(describe_status(status, client.url))
            return 0 if status is not None else 1
        app = client.active_app()
        print(f"app: {app or 'unknown'}")
        print(render(visible_elements(client.source(), keep_all=args.all)))
        return 0
    except WdaError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
