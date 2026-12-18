"""Tests for mobile-operator's mobile.py (selection, geometry, targeting)."""

from __future__ import annotations

import pytest

DEVICES = [
    {"platform": "android", "kind": "physical", "id": "ABCD1234",
     "name": "PHONE_X1", "model": "PHONE_X1", "state": "device"},
    {"platform": "android", "kind": "emulator", "id": "emulator-5554",
     "name": "sdk gphone64", "model": "sdk gphone64", "state": "device"},
    {"platform": "ios", "kind": "physical", "id": "00008030-IPAD",
     "name": "My iPad", "model": "iPad (9th generation)", "state": "ready"},
    {"platform": "ios", "kind": "simulator", "id": "4FA3",
     "name": "iPhone 17", "model": "iPhone 17", "state": "ready"},
    {"platform": "ios", "kind": "physical", "id": "00008030-PHONE",
     "name": "Old iPhone", "model": "iPhone 11", "state": "unreachable"},
]


class TestSelectDevices:
    """Tests for mobile.select_devices."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from mobile import select_devices
        self.func = select_devices

    def ids(self, **kwargs):
        return [d["id"] for d in self.func(DEVICES, **kwargs)]

    def test_number(self):
        assert self.ids(selector="3") == ["00008030-IPAD"]

    def test_exact_id_wins(self):
        assert self.ids(selector="4FA3") == ["4FA3"]

    def test_name_substring_case_insensitive(self):
        assert self.ids(selector="ipad") == ["00008030-IPAD"]

    def test_platform(self):
        assert self.ids(platform_name="android") == ["ABCD1234", "emulator-5554"]

    def test_emulator_and_simulator_are_one_kind(self):
        assert self.ids(kind="simulator") == ["emulator-5554", "4FA3"]
        assert self.ids(kind="emulator", platform_name="ios") == ["4FA3"]

    def test_no_filter(self):
        assert len(self.ids()) == len(DEVICES)


class TestIsUsableAndBackend:
    """Tests for mobile.is_usable and mobile.choose_backend."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import mobile
        self.mod = mobile

    def test_usable(self):
        assert [self.mod.is_usable(d) for d in DEVICES] == [
            True, True, True, True, False,
        ]
        assert not self.mod.is_usable({"platform": "android", "state": "offline"})

    def test_backends(self):
        choose = self.mod.choose_backend
        assert choose(DEVICES[0], False, False) == "adb"
        assert choose(DEVICES[3], True, False) == "axe"
        assert choose(DEVICES[3], False, True) == "wda"
        assert choose(DEVICES[2], True, True) == "wda"
        assert choose(DEVICES[2], True, False) == "screenshot"

    def test_describe(self):
        text = self.mod.describe_backend(DEVICES[3], "screenshot", "http://x:8100")
        assert "AXe" in text
        text = self.mod.describe_backend(DEVICES[2], "screenshot", "http://x:8100")
        assert "WebDriverAgent" in text and "http://x:8100" in text


class TestDeclined:
    """Tests for mobile.is_declined."""

    def test_ttl(self):
        from mobile import DECLINE_TTL_SECONDS, is_declined
        session = {"declined": {"wda": 1000.0}}
        assert is_declined(session, "wda", 1000.0 + 60)
        assert not is_declined(session, "wda", 1000.0 + DECLINE_TTL_SECONDS + 1)
        assert not is_declined(session, "axe", 1000.0)
        assert not is_declined({}, "wda", 0)


class TestSession:
    """Tests for mobile.load_session and save_session."""

    def test_round_trip_and_corrupt(self, tmp_path):
        from mobile import load_session, save_session
        path = tmp_path / "session.json"
        assert load_session(path) == {}
        save_session(path, {"backend": "adb"})
        data = load_session(path)
        assert data["backend"] == "adb" and "updated" in data
        path.write_text("{not json", encoding="utf-8")
        assert load_session(path) == {}


class TestGeometry:
    """Tests for parse_xy, scroll_vector and edge_back_vector."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import mobile
        self.mod = mobile

    def test_parse_xy(self):
        assert self.mod.parse_xy("10, 20.5") == (10.0, 20.5)
        with pytest.raises(self.mod.OpError):
            self.mod.parse_xy("10")
        with pytest.raises(self.mod.OpError):
            self.mod.parse_xy("a,b")

    def test_scroll_down_moves_finger_up(self):
        assert self.mod.scroll_vector("down", (0, 0, 1000, 2000), 0.5) == (
            500, 1500, 500, 500,
        )

    def test_scroll_up_and_sideways(self):
        box = (0, 0, 1000, 2000)
        assert self.mod.scroll_vector("up", box, 0.5) == (500, 500, 500, 1500)
        assert self.mod.scroll_vector("right", box, 0.5) == (750, 1000, 250, 1000)
        assert self.mod.scroll_vector("left", box, 0.5) == (250, 1000, 750, 1000)

    def test_distance_is_clamped(self):
        x1, y1, x2, y2 = self.mod.scroll_vector("down", (0, 0, 100, 1000), 5)
        assert (y1, y2) == (900, 100)

    def test_bad_direction(self):
        with pytest.raises(self.mod.OpError):
            self.mod.scroll_vector("diagonal", (0, 0, 1, 1))

    def test_edge_back(self):
        assert self.mod.edge_back_vector((0, 0, 400, 800)) == (2, 400, 280, 400)


class TestResolveTarget:
    """Tests for mobile.resolve_target."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import mobile
        from ui_tree import Element
        self.mod = mobile
        self.listed = [
            Element(kind="TextView", text="确定", bounds=(0, 0, 10, 10), index=1),
            Element(kind="Button", text="确定", bounds=(0, 20, 10, 30),
                    clickable=True, index=2),
            Element(kind="TextView", text="我的保单", bounds=(0, 40, 10, 50),
                    in_clickable=True, index=3),
            Element(kind="TextView", text="我的保单详情", bounds=(0, 60, 10, 70),
                    index=4),
            Element(kind="Button", text="下一步", bounds=(0, 80, 10, 90),
                    clickable=True, index=5),
            Element(kind="Button", text="下一步", bounds=(0, 100, 10, 110),
                    clickable=True, index=6),
        ]

    def test_single_tappable_wins_among_duplicates(self):
        assert self.mod.resolve_target(self.listed, text="确定").index == 2

    def test_exact_beats_partial(self):
        assert self.mod.resolve_target(self.listed, text="我的保单").index == 3

    def test_ambiguous_raises_choice(self):
        with pytest.raises(self.mod.NeedsChoice) as exc:
            self.mod.resolve_target(self.listed, text="下一步")
        assert "--nth" in str(exc.value)

    def test_nth(self):
        assert self.mod.resolve_target(self.listed, text="下一步", nth=2).index == 6
        with pytest.raises(self.mod.OpError):
            self.mod.resolve_target(self.listed, text="下一步", nth=3)

    def test_missing(self):
        with pytest.raises(self.mod.OpError):
            self.mod.resolve_target(self.listed, text="支付")


class TestRelocate:
    """Tests for mobile.relocate."""

    def test_nearest_same_element(self):
        from mobile import relocate
        from ui_tree import Element
        old = Element(kind="Button", text="Go", bounds=(0, 100, 10, 110))
        fresh = [
            Element(kind="Button", text="Go", bounds=(0, 500, 10, 510)),
            Element(kind="Button", text="Go", bounds=(0, 120, 10, 130)),
            Element(kind="TextView", text="Go", bounds=(0, 100, 10, 110)),
        ]
        assert relocate(old, fresh).bounds == (0, 120, 10, 130)
        assert relocate(old, fresh[2:]) is None


class TestFilterApps:
    """Tests for mobile.filter_apps."""

    def test_grep_id_and_name(self):
        from mobile import filter_apps
        pairs = [("com.apple.Preferences", "Settings"), ("com.example.app", ""),
                 ("", "no id")]
        assert filter_apps(pairs, "settings") == ["com.apple.Preferences  (Settings)"]
        assert filter_apps(pairs, "") == [
            "com.apple.Preferences  (Settings)", "com.example.app",
        ]


class TestParser:
    """Tests for mobile.build_parser."""

    def test_tap_target_is_required_and_exclusive(self):
        from mobile import build_parser
        parser = build_parser()
        assert parser.parse_args(["tap", "--text", "OK"]).text == "OK"
        with pytest.raises(SystemExit):
            parser.parse_args(["tap"])
        with pytest.raises(SystemExit):
            parser.parse_args(["tap", "--text", "OK", "--index", "2"])

    def test_swipe_from_to(self):
        from mobile import build_parser
        args = build_parser().parse_args(["swipe", "--from", "1,2", "--to", "3,4"])
        assert (args.start, args.end) == ("1,2", "3,4")


class TestResolveTargetEditable:
    """Tests for resolve_target(prefer_editable=True)."""

    def test_search_field_wins_when_typing(self):
        import mobile
        from ui_tree import Element
        listed = [
            Element(kind="Button", text="搜索", clickable=True, index=1),
            Element(kind="SearchField", text="搜索", clickable=True,
                    editable=True, index=2),
            Element(kind="Image", text="搜索", clickable=True, index=3),
        ]
        with pytest.raises(mobile.NeedsChoice):
            mobile.resolve_target(listed, text="搜索")
        assert mobile.resolve_target(listed, text="搜索",
                                     prefer_editable=True).index == 2
