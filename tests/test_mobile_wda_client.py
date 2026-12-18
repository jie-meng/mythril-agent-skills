"""Tests for the shared WebDriverAgent client (shared/mobile/wda_client.py).

Covers URL validation and the request payloads; nothing here opens a socket.
"""

from __future__ import annotations

import pytest


class TestNormalizeUrl:
    """Tests for wda_client.normalize_url and default_url."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import wda_client
        self.mod = wda_client

    def test_strips_trailing_slash(self):
        assert self.mod.normalize_url("http://192.168.1.5:8100/") == (
            "http://192.168.1.5:8100"
        )

    @pytest.mark.parametrize("url", ["file:///etc/passwd", "192.168.1.5:8100", ""])
    def test_rejects_non_http(self, url):
        with pytest.raises(self.mod.WdaError):
            self.mod.normalize_url(url)

    def test_default_and_env(self, monkeypatch):
        monkeypatch.delenv("MOBILE_WDA_URL", raising=False)
        assert self.mod.default_url() == "http://127.0.0.1:8100"
        monkeypatch.setenv("MOBILE_WDA_URL", "http://10.0.0.2:8100")
        assert self.mod.default_url() == "http://10.0.0.2:8100"


class TestActions:
    """Tests for wda_client.tap_actions and swipe_actions."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import wda_client
        self.mod = wda_client

    def test_tap(self):
        steps = self.mod.tap_actions(10.4, 20.6)["actions"][0]["actions"]
        assert steps[0] == {"type": "pointerMove", "duration": 0, "x": 10, "y": 21}
        assert [s["type"] for s in steps] == [
            "pointerMove", "pointerDown", "pause", "pointerUp",
        ]

    def test_long_press_hold(self):
        steps = self.mod.tap_actions(1, 1, hold_ms=1000)["actions"][0]["actions"]
        assert steps[2]["duration"] == 1000

    def test_swipe(self):
        steps = self.mod.swipe_actions(0, 500, 0, 100, ms=250)["actions"][0]["actions"]
        assert steps[3] == {"type": "pointerMove", "duration": 250, "x": 0, "y": 100}


class TestErrorMessage:
    """Tests for wda_client.error_message."""

    def test_variants(self):
        from wda_client import error_message
        assert error_message({"value": {"message": "boom"}}) == "boom"
        assert error_message({"value": {"error": "invalid session id"}}) == (
            "invalid session id"
        )
        assert error_message({"value": "plain"}) == "plain"


class TestDescribeStatus:
    """Tests for wda_client.describe_status."""

    def test_states(self):
        from wda_client import describe_status
        url = "http://127.0.0.1:8100"
        assert "not reachable" in describe_status(None, url)
        status = {"value": {"ready": True, "ios": {"ip": "192.168.1.9"}}}
        assert describe_status(status, url) == (
            "WDA: ready at http://127.0.0.1:8100 (device ip 192.168.1.9)"
        )
