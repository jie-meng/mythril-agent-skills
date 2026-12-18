"""Tests for the shared adb helper (shared/mobile/android_adb.py).

Only the parsing and command-building functions; nothing here runs adb.
"""

from __future__ import annotations

import shlex

import pytest

ADB_DEVICES = """List of devices attached
ABCD1234               device usb:1-2 product:phonex model:PHONE_X1 device:phonex transport_id:10
emulator-5554          device product:sdk_gphone64_arm64 model:sdk_gphone64_arm64 device:emu64a transport_id:2
192.168.1.20:5555      device product:panther model:Pixel_7 device:panther transport_id:3
R3CT704XXXX            unauthorized usb:1-1 transport_id:4

"""


class TestParseAdbDevices:
    """Tests for android_adb.parse_adb_devices."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from android_adb import parse_adb_devices
        self.devices = parse_adb_devices(ADB_DEVICES)

    def test_all_rows(self):
        assert [d["id"] for d in self.devices] == [
            "ABCD1234", "emulator-5554", "192.168.1.20:5555", "R3CT704XXXX",
        ]

    def test_physical_usb(self):
        assert self.devices[0] == {
            "platform": "android", "kind": "physical", "id": "ABCD1234",
            "name": "PHONE X1", "model": "PHONE X1", "state": "device",
            "transport": "usb",
        }

    def test_emulator(self):
        assert self.devices[1]["kind"] == "emulator"
        assert self.devices[1]["transport"] == "emulator"

    def test_wifi_and_model_spaces(self):
        assert self.devices[2]["transport"] == "wifi"
        assert self.devices[2]["name"] == "Pixel 7"

    def test_unauthorized_state(self):
        assert self.devices[3]["state"] == "unauthorized"


class TestParseFocus:
    """Tests for android_adb.parse_focus."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from android_adb import parse_focus
        self.func = parse_focus

    def test_current_focus(self):
        text = ("  mCurrentFocus=Window{1a2b u0 com.android.settings/"
                "com.android.settings.Settings}\n")
        assert self.func(text) == "com.android.settings/com.android.settings.Settings"

    def test_falls_back_to_focused_app_on_lock_screen(self):
        text = ("  mCurrentFocus=Window{6a6a00a u0 NotificationShade}\n"
                "  mFocusedApp=ActivityRecord{1845 u0 com.eg.android.AlipayGphone/"
                "com.alipay.Main t16347}\n")
        assert self.func(text) == "com.eg.android.AlipayGphone/com.alipay.Main"

    def test_unknown(self):
        assert self.func("nothing here") == ""


class TestScreenParsers:
    """Tests for parse_wakefulness, parse_keyguard and parse_wm_size."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import android_adb
        self.mod = android_adb

    def test_wakefulness(self):
        assert self.mod.parse_wakefulness("  mWakefulness=Dozing\n") == "Dozing"
        assert self.mod.parse_wakefulness("") == ""

    def test_keyguard(self):
        assert self.mod.parse_keyguard("isKeyguardShowing=true")
        assert not self.mod.parse_keyguard("isKeyguardShowing=false")

    def test_wm_size_override_wins(self):
        out = "Physical size: 1156x2510\nOverride size: 1080x2340\n"
        assert self.mod.parse_wm_size(out) == (1080, 2340)
        assert self.mod.parse_wm_size("Physical size: 1156x2510") == (1156, 2510)
        assert self.mod.parse_wm_size("") is None


class TestStatusLine:
    """Tests for android_adb.status_line."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from android_adb import status_line
        self.func = status_line

    def test_awake(self):
        assert self.func({"app": "a/b", "wakefulness": "Awake",
                          "locked": False}) == "app: a/b"

    def test_off(self):
        assert "key wake" in self.func({"app": "", "wakefulness": "Asleep"})

    def test_locked(self):
        assert "unlock" in self.func({"app": "x", "wakefulness": "Awake",
                                      "locked": True})


class TestInputText:
    """Tests for input_text_command and needs_unicode_input."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import android_adb
        self.mod = android_adb

    def test_spaces_become_percent_s(self):
        assert self.mod.input_text_command("hello world") == "input text hello%sworld"

    def test_shell_quoted(self):
        cmd = self.mod.input_text_command("a'b;rm -rf")
        assert shlex.split(cmd) == ["input", "text", "a'b;rm%s-rf"]

    def test_unicode_detection(self):
        assert self.mod.needs_unicode_input("老人意外险")
        assert self.mod.needs_unicode_input("tab\there")
        assert not self.mod.needs_unicode_input("hello@example.com")


class TestKeycode:
    """Tests for android_adb.keycode."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from android_adb import keycode
        self.func = keycode

    def test_friendly_names(self):
        assert self.func("back") == "KEYCODE_BACK"
        assert self.func("Enter") == "KEYCODE_ENTER"

    def test_raw_values(self):
        assert self.func("keycode_camera") == "KEYCODE_CAMERA"
        assert self.func("66") == "66"

    def test_unknown(self):
        with pytest.raises(ValueError):
            self.func("jump")


class TestIsPng:
    """Tests for android_adb.is_png."""

    def test_signature(self):
        from android_adb import is_png
        assert is_png(b"\x89PNG\r\n\x1a\nrest")
        assert not is_png(b"error: device offline")


class TestIsConnectionError:
    """Tests for android_adb.is_connection_error."""

    def test_messages(self):
        from android_adb import is_connection_error
        assert is_connection_error("adb: device 'ABCD1234' not found")
        assert is_connection_error("error: device offline")
        assert is_connection_error("error: device unauthorized.")
        assert not is_connection_error("ERROR: could not get idle state.")
