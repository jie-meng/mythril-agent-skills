"""Tests for the shared mobile UI-tree helper (shared/mobile/ui_tree.py).

Covers the three parsers (uiautomator XML, AXe JSON, WDA JSON), filtering
and numbering, the one-line rendering, matching, and change summaries.
"""

from __future__ import annotations

import json

import pytest

UIAUTOMATOR_XML = (
    "<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>"
    '<hierarchy rotation="0">'
    '<node index="0" text="" resource-id="" class="android.widget.FrameLayout" '
    'package="com.app" content-desc="" checkable="false" checked="false" '
    'clickable="false" enabled="true" focused="false" scrollable="false" '
    'long-clickable="false" password="false" selected="false" '
    'bounds="[0,0][1080,2400]">'
    '<node index="0" text="" resource-id="com.app:id/row" '
    'class="android.widget.LinearLayout" package="com.app" content-desc="" '
    'checkable="false" checked="false" clickable="true" enabled="true" '
    'focused="false" scrollable="false" long-clickable="false" password="false" '
    'selected="false" bounds="[0,100][1080,300]">'
    '<node index="0" text="老人意外险" resource-id="" class="android.widget.TextView" '
    'package="com.app" content-desc="" checkable="false" checked="false" '
    'clickable="false" enabled="true" focused="false" scrollable="false" '
    'long-clickable="false" password="false" selected="false" '
    'bounds="[40,150][400,250]" />'
    "</node>"
    '<node index="1" text="" resource-id="com.app:id/wifi" '
    'class="android.widget.Switch" package="com.app" content-desc="Wi-Fi" '
    'checkable="true" checked="true" clickable="true" enabled="true" '
    'focused="false" scrollable="false" long-clickable="false" password="false" '
    'selected="false" bounds="[900,400][1040,480]" />'
    '<node index="2" text="搜索" resource-id="com.app:id/search" '
    'class="android.widget.EditText" package="com.app" content-desc="" '
    'checkable="false" checked="false" clickable="true" enabled="true" '
    'focused="true" scrollable="false" long-clickable="false" password="false" '
    'selected="false" bounds="[40,500][1040,600]" />'
    '<node index="3" text="" resource-id="" class="android.view.View" '
    'package="com.app" content-desc="" checkable="false" checked="false" '
    'clickable="false" enabled="true" focused="false" scrollable="false" '
    'long-clickable="false" password="false" selected="false" '
    'bounds="[0,700][1080,800]" />'
    '<node index="4" text="Offscreen" resource-id="" class="android.widget.TextView" '
    'package="com.app" content-desc="" checkable="false" checked="false" '
    'clickable="false" enabled="true" focused="false" scrollable="false" '
    'long-clickable="false" password="false" selected="false" '
    'bounds="[0,2600][1080,2700]" />'
    "</node></hierarchy>UI hierchary dumped to: /dev/tty"
)

AXE_JSON = [
    {
        "AXLabel": "Settings",
        "type": "Application",
        "role": "AXApplication",
        "frame": {"x": 0, "y": 0, "width": 402, "height": 874},
        "enabled": True,
        "children": [
            {
                "AXLabel": "General",
                "AXValue": None,
                "AXUniqueId": "com.apple.settings.general",
                "type": "Button",
                "frame": {"x": 16, "y": 300, "width": 370, "height": 44},
                "enabled": True,
                "children": [],
            },
            {
                "AXLabel": "Wi-Fi",
                "AXValue": "1",
                "type": "Switch",
                "AXFrame": "{{330, 250}, {51, 31}}",
                "enabled": False,
                "children": [],
            },
        ],
    }
]

WDA_JSON = {
    "value": {
        "type": "XCUIElementTypeApplication",
        "label": "Settings",
        "name": "Settings",
        "rect": {"x": 0, "y": 0, "width": 390, "height": 844},
        "isEnabled": "1",
        "isVisible": "1",
        "children": [
            {
                "type": "XCUIElementTypeButton",
                "label": "Done",
                "name": "doneButton",
                "rawIdentifier": "doneButton",
                "rect": {"x": 300, "y": 50, "width": 80, "height": 40},
                "isEnabled": "1",
                "isVisible": "1",
            },
            {
                "type": "XCUIElementTypeTextField",
                "label": "",
                "name": "",
                "value": "hello",
                "rect": {"x": 20, "y": 120, "width": 350, "height": 40},
                "isEnabled": True,
                "isVisible": True,
            },
            {
                "type": "XCUIElementTypeStaticText",
                "label": "Hidden",
                "rect": {"x": 0, "y": 0, "width": 10, "height": 10},
                "isVisible": "0",
            },
        ],
    }
}


class TestExtractHierarchyXml:
    """Tests for ui_tree.extract_hierarchy_xml."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import extract_hierarchy_xml
        self.func = extract_hierarchy_xml

    def test_strips_status_line(self):
        out = self.func(UIAUTOMATOR_XML)
        assert out.startswith("<hierarchy") and out.endswith("</hierarchy>")

    def test_self_closing_empty(self):
        assert self.func('<?xml?><hierarchy rotation="0" />') == (
            '<hierarchy rotation="0" />'
        )

    def test_error_output(self):
        assert self.func("ERROR: could not get idle state.") == ""


class TestParseUiautomatorXml:
    """Tests for ui_tree.parse_uiautomator_xml."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import parse_uiautomator_xml
        self.func = parse_uiautomator_xml

    def test_fields(self):
        els = self.func(UIAUTOMATOR_XML)
        text = next(e for e in els if e.text == "老人意外险")
        assert text.kind == "TextView"
        assert text.bounds == (40, 150, 400, 250)
        assert text.center == (220, 200)
        assert not text.clickable and text.in_clickable

    def test_switch_state_and_short_id(self):
        switch = next(e for e in self.func(UIAUTOMATOR_XML) if e.kind == "Switch")
        assert switch.rid == "wifi"
        assert switch.desc == "Wi-Fi"
        assert switch.checked is True

    def test_edit_text(self):
        edit = next(e for e in self.func(UIAUTOMATOR_XML) if e.rid == "search")
        assert edit.editable and edit.focused

    def test_non_checkable_has_no_checked_state(self):
        row = next(e for e in self.func(UIAUTOMATOR_XML) if e.rid == "row")
        assert row.checked is None

    def test_empty_and_error(self):
        assert self.func('<hierarchy rotation="0" />') == []
        assert self.func("ERROR: could not get idle state.") == []


class TestParseAxeJson:
    """Tests for ui_tree.parse_axe_json."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import parse_axe_json
        self.func = parse_axe_json

    def test_frames_dict_and_string(self):
        els = self.func(AXE_JSON)
        general = next(e for e in els if e.text == "General")
        wifi = next(e for e in els if e.text == "Wi-Fi")
        assert general.bounds == (16, 300, 386, 344)
        assert wifi.bounds == (330, 250, 381, 281)

    def test_roles(self):
        els = self.func(AXE_JSON)
        general = next(e for e in els if e.text == "General")
        wifi = next(e for e in els if e.text == "Wi-Fi")
        assert general.clickable and general.rid == "com.apple.settings.general"
        assert wifi.value == "1" and not wifi.enabled

    def test_single_root_dict(self):
        assert self.func(AXE_JSON[0])[0].kind == "Application"


class TestParseWdaSource:
    """Tests for ui_tree.parse_wda_source."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import parse_wda_source
        self.func = parse_wda_source

    def test_strips_type_prefix_and_reads_ids(self):
        els = self.func(WDA_JSON)
        done = next(e for e in els if e.text == "Done")
        assert done.kind == "Button" and done.rid == "doneButton"
        assert done.center == (340, 70)

    def test_text_field_value(self):
        field = next(e for e in self.func(WDA_JSON) if e.kind == "TextField")
        assert field.value == "hello" and field.editable

    def test_skips_invisible(self):
        assert all(e.text != "Hidden" for e in self.func(WDA_JSON))

    def test_accepts_unwrapped_tree(self):
        assert self.func(WDA_JSON["value"])[0].text == "Settings"


class TestParse:
    """Tests for ui_tree.parse dispatch."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import parse
        self.func = parse

    def test_dispatch(self):
        assert self.func(json.dumps(AXE_JSON), "axe")[0].text == "Settings"
        assert self.func(json.dumps(WDA_JSON), "wda")[0].text == "Settings"
        assert self.func(UIAUTOMATOR_XML, "uiautomator")

    def test_unknown_format(self):
        with pytest.raises(ValueError):
            self.func("", "png")


class TestVisibleElements:
    """Tests for ui_tree.visible_elements."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import parse_uiautomator_xml, visible_elements
        self.func = visible_elements
        self.elements = parse_uiautomator_xml(UIAUTOMATOR_XML)

    def test_drops_offscreen_and_bare_containers(self):
        listed = self.func(self.elements)
        labels = [e.label for e in listed]
        assert "Offscreen" not in labels
        assert all(e.kind != "View" for e in listed)

    def test_keeps_clickable_with_id(self):
        assert any(e.rid == "row" for e in self.func(self.elements))

    def test_numbers_from_one(self):
        listed = self.func(self.elements)
        assert [e.index for e in listed] == list(range(1, len(listed) + 1))

    def test_keep_all(self):
        assert len(self.func(self.elements, keep_all=True)) > len(
            self.func(self.elements)
        )


class TestFormatElement:
    """Tests for ui_tree.format_element."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import Element, format_element
        self.Element = Element
        self.func = format_element

    def test_full_line(self):
        el = self.Element(kind="Switch", desc="Wi-Fi", rid="wifi",
                          bounds=(900, 400, 1040, 480), clickable=True,
                          checked=True, index=3)
        assert self.func(el) == '[3] Switch desc="Wi-Fi" id=wifi @970,440 tap checked'

    def test_hides_password_value(self):
        el = self.Element(kind="SecureTextField", value="secret",
                          password=True, bounds=(0, 0, 10, 10), index=1)
        assert "secret" not in self.func(el)

    def test_clips_long_text(self):
        el = self.Element(kind="TextView", text="x" * 200, bounds=(0, 0, 10, 10))
        assert len(self.func(el)) < 120

    def test_disabled_flag(self):
        el = self.Element(kind="Button", text="Pay", enabled=False,
                          bounds=(0, 0, 10, 10), clickable=True, index=1)
        assert self.func(el).endswith("tap disabled")


class TestLooksIncomplete:
    """Tests for ui_tree.looks_incomplete."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import Element, looks_incomplete
        self.Element = Element
        self.func = looks_incomplete

    def test_empty(self):
        assert "empty" in self.func([])

    def test_little_text(self):
        els = [self.Element(kind="View", text="a", bounds=(0, 0, 1, 1))]
        assert "almost no text" in self.func(els)

    def test_webview(self):
        els = [self.Element(kind="WebView", bounds=(0, 0, 9, 9), scrollable=True)]
        els += [self.Element(kind="TextView", text=str(i), bounds=(0, 0, 1, 1))
                for i in range(4)]
        assert "WebView" in self.func(els)

    def test_complete(self):
        els = [self.Element(kind="TextView", text=str(i), bounds=(0, 0, 1, 1))
               for i in range(5)]
        assert self.func(els) is None


class TestFindElements:
    """Tests for ui_tree.find_elements."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import Element, find_elements
        self.func = find_elements
        self.els = [
            Element(kind="TextView", text="我的保单 详情", bounds=(0, 0, 1, 1)),
            Element(kind="TextView", text="我的保单", bounds=(0, 0, 1, 1)),
            Element(kind="Button", desc="OK", rid="ok_btn", bounds=(0, 0, 1, 1)),
        ]

    def test_exact_first(self):
        hits = self.func(self.els, text="我的保单")
        assert [h.text for h in hits] == ["我的保单", "我的保单 详情"]

    def test_exact_only(self):
        assert len(self.func(self.els, text="我的保单", exact=True)) == 1

    def test_case_and_space_insensitive(self):
        assert self.func(self.els, text="  ok ")[0].rid == "ok_btn"

    def test_by_id(self):
        assert self.func(self.els, rid="ok_btn")[0].desc == "OK"

    def test_nothing(self):
        assert self.func(self.els) == []


class TestDiffSummary:
    """Tests for ui_tree.signature and ui_tree.diff_summary."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from ui_tree import Element, diff_summary, signature
        self.Element = Element
        self.func = diff_summary
        self.sig = signature

    def test_no_change(self):
        assert self.func(["a"], ["a"]) == "no visible change"

    def test_added_and_removed(self):
        out = self.func(['TextView "A"', 'TextView "B"'],
                        ['TextView "B"', 'TextView "C"'])
        assert out.splitlines() == [
            "screen changed: +1 / -1 elements",
            '  + TextView "C"',
            '  - TextView "A"',
        ]

    def test_reordered(self):
        assert "order" in self.func(["a", "b"], ["b", "a"])

    def test_truncates(self):
        out = self.func([], [f"x{i}" for i in range(20)], max_lines=5)
        assert "… 15 more" in out

    def test_signature_tracks_toggle(self):
        on = self.Element(kind="Switch", text="Wi-Fi", checked=True)
        off = self.Element(kind="Switch", text="Wi-Fi", checked=False)
        assert self.sig([on]) != self.sig([off])


class TestElementRoundTrip:
    """Tests for Element.to_dict / Element.from_dict."""

    def test_round_trip(self):
        from ui_tree import Element
        el = Element(kind="Button", text="Go", bounds=(1, 2, 3, 4), index=5)
        again = Element.from_dict(json.loads(json.dumps(el.to_dict())))
        assert again == el


class TestRepeatsParent:
    """Tests for folding duplicate child labels in visible_elements."""

    def test_folds_child_with_same_label(self):
        from ui_tree import Element, visible_elements
        els = [
            Element(kind="View", bounds=(0, 0, 1000, 2000)),
            Element(kind="Button", text="全部保单", bounds=(0, 100, 500, 200),
                    clickable=True),
            Element(kind="TextView", text="全部保单", bounds=(10, 110, 490, 190),
                    in_clickable=True),
            Element(kind="TextView", text="全部保单", bounds=(0, 900, 500, 1000)),
        ]
        listed = visible_elements(els)
        assert [(e.kind, e.bounds[1]) for e in listed] == [
            ("Button", 100), ("TextView", 900),
        ]


class TestIsNewScreen:
    """Tests for ui_tree.is_new_screen."""

    def test_navigation(self):
        from ui_tree import is_new_screen
        before = [f"old{i}" for i in range(10)]
        assert is_new_screen(before, [f"new{i}" for i in range(8)])
        assert not is_new_screen(before, before[:8] + ["new"])
        assert not is_new_screen(before, ["new"])
        assert is_new_screen([], ["a"])


class TestCleanLabel:
    """Tests for ui_tree.clean_label."""

    def test_drops_image_names(self):
        from ui_tree import clean_label
        assert clean_label("未保障 8C01EF67-304C-465C-BFE3-6D9C53F88E3D@2x") == "未保障"
        assert clean_label("icon_close@3x.png 关闭") == "关闭"
        assert clean_label("  a \n b ") == "a b"
        assert clean_label("Version 2.0") == "Version 2.0"


class TestScreenBox:
    """Tests for ui_tree.screen_box."""

    def test_root_beats_oversized_background(self):
        from ui_tree import Element, screen_box, visible_elements
        els = [
            Element(kind="Application", text="设置", bounds=(0, 0, 414, 896)),
            Element(kind="Other", bounds=(-12, 797, 426, 2680)),
            Element(kind="StaticText", text="词典", bounds=(38, 75, 114, 103)),
        ]
        assert screen_box(els) == (0, 0, 414, 896)
        assert any(e.text == "词典" for e in visible_elements(els))

    def test_android_first_node(self):
        from ui_tree import Element, screen_box
        els = [Element(kind="FrameLayout", bounds=(0, 0, 1080, 2400)),
               Element(kind="View", bounds=(0, 0, 1080, 5000))]
        assert screen_box(els) == (0, 0, 1080, 2400)

    def test_empty(self):
        from ui_tree import screen_box
        assert screen_box([]) == (0, 0, 0, 0)


class TestRenderKeyboard:
    """Tests for collapsing an on-screen keyboard in render_lines."""

    def test_collapses_key_run(self):
        from ui_tree import Element, render_lines
        keys = [Element(kind="Key", text=c, bounds=(0, 600, 10, 640), index=i + 2)
                for i, c in enumerate("qwertyuiopas")]
        shift = Element(kind="Button", text="shift", bounds=(0, 650, 10, 690),
                        index=14)
        above = Element(kind="Button", text="OK", bounds=(0, 0, 10, 10), index=1)
        lines = render_lines([above] + keys + [shift])
        assert len(lines) == 2
        assert lines[1].startswith("[2-14] keyboard: 12 keys (q w e r t …)")

    def test_keeps_few_keys(self):
        from ui_tree import Element, render_lines
        keys = [Element(kind="Key", text=c, bounds=(0, 0, 1, 1), index=i + 1)
                for i, c in enumerate("abc")]
        assert len(render_lines(keys)) == 3
