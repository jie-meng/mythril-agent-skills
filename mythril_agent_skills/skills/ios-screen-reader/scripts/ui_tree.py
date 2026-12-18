#!/usr/bin/env python3
"""Turn a mobile UI hierarchy into a short, numbered text listing.

One element model for three sources, so the agent reads the same compact
format whatever the device:

- Android ``uiautomator dump`` XML (bounds in device pixels)
- AXe ``describe-ui`` JSON for iOS simulators (frames in points)
- WebDriverAgent ``/source?format=json`` for iOS devices (rects in points)

Coordinates are always in the unit the device's tap command takes, so a
listed ``@x,y`` can be tapped as-is.

Usage:
    ui_tree.py compact <file|-> --format uiautomator|axe|wda [--all]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MAX_LABEL = 80
BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
# Image file names that WebViews leak into labels ("…D3@2x", "icon.png").
IMAGE_NAME_RE = re.compile(
    r"\s*\b(?:[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
    r"[0-9A-Fa-f]{12}(?:@\dx)?|[\w-]+(?:@\dx)?\.(?:png|jpe?g|webp|gif|svg))\b"
)
AXFRAME_RE = re.compile(
    r"\{\{\s*(-?[\d.]+),\s*(-?[\d.]+)\s*\},\s*\{\s*([\d.]+),\s*([\d.]+)\s*\}\}"
)

IOS_TAPPABLE = {
    "Button", "Link", "Cell", "TextField", "SecureTextField", "SearchField",
    "Switch", "Tab", "TabBarButton", "Key", "MenuItem", "Segment",
    "SegmentedControl", "Slider", "Stepper", "Toggle", "CheckBox",
    "RadioButton", "PopUpButton", "Image", "Icon", "TextView",
}
IOS_EDITABLE = {"TextField", "SecureTextField", "SearchField", "TextView"}
IOS_SCROLLABLE = {"ScrollView", "Table", "CollectionView", "WebView"}


@dataclass
class Element:
    """One on-screen element, in the device's tap coordinate space."""

    kind: str
    text: str = ""
    value: str = ""
    desc: str = ""
    rid: str = ""
    bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
    clickable: bool = False
    in_clickable: bool = False
    enabled: bool = True
    scrollable: bool = False
    editable: bool = False
    checked: bool | None = None
    selected: bool = False
    focused: bool = False
    password: bool = False
    index: int = 0
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def center(self) -> tuple[int, int]:
        """Center point of the element's bounds."""
        x1, y1, x2, y2 = self.bounds
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def label(self) -> str:
        """Best human-readable label: text, then description, then value."""
        return self.text or self.desc or self.value

    @property
    def area(self) -> int:
        """Area of the bounds; 0 for empty or inverted boxes."""
        x1, y1, x2, y2 = self.bounds
        return max(0, x2 - x1) * max(0, y2 - y1)

    def to_dict(self) -> dict[str, Any]:
        """Serialize for the session file."""
        data = asdict(self)
        data["bounds"] = list(self.bounds)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Element:
        """Inverse of ``to_dict``."""
        data = dict(data)
        data["bounds"] = tuple(data.get("bounds", (0, 0, 0, 0)))
        return cls(**data)


# --- Parsers --------------------------------------------------------------


def extract_hierarchy_xml(raw: str) -> str:
    """Cut the ``<hierarchy>`` document out of ``uiautomator dump`` output.

    ``exec-out uiautomator dump /dev/tty`` appends a status line
    (``UI hierchary dumped to: /dev/tty``) after the XML. Returns "" when no
    hierarchy is present (for example ``ERROR: could not get idle state``).
    """
    start = raw.find("<hierarchy")
    if start < 0:
        return ""
    end = raw.rfind("</hierarchy>")
    if end >= 0:
        return raw[start:end + len("</hierarchy>")]
    self_closing = re.match(r"<hierarchy[^>]*/>", raw[start:])
    return self_closing.group(0) if self_closing else ""


def _parse_bounds(value: str) -> tuple[int, int, int, int]:
    match = BOUNDS_RE.search(value or "")
    if not match:
        return (0, 0, 0, 0)
    x1, y1, x2, y2 = (int(g) for g in match.groups())
    return (x1, y1, x2, y2)


def _short_rid(rid: str) -> str:
    """``com.app:id/btn_buy`` → ``btn_buy``."""
    return rid.split(":id/", 1)[1] if ":id/" in rid else rid


def parse_uiautomator_xml(raw: str) -> list[Element]:
    """Parse ``uiautomator dump`` output into elements (document order)."""
    xml = extract_hierarchy_xml(raw)
    if not xml:
        return []
    root = ET.fromstring(xml)
    out: list[Element] = []

    def walk(node: ET.Element, parent_clickable: bool) -> None:
        for child in node:
            if child.tag != "node":
                continue
            a = child.attrib
            clickable = a.get("clickable") == "true" or (
                a.get("long-clickable") == "true"
            )
            cls = a.get("class", "")
            out.append(
                Element(
                    kind=cls.rsplit(".", 1)[-1] or "View",
                    text=a.get("text", "").strip(),
                    desc=a.get("content-desc", "").strip(),
                    rid=_short_rid(a.get("resource-id", "")),
                    bounds=_parse_bounds(a.get("bounds", "")),
                    clickable=clickable,
                    in_clickable=parent_clickable,
                    enabled=a.get("enabled", "true") == "true",
                    scrollable=a.get("scrollable") == "true",
                    editable="EditText" in cls or "AutoComplete" in cls,
                    checked=(a.get("checked") == "true")
                    if a.get("checkable") == "true" else None,
                    selected=a.get("selected") == "true",
                    focused=a.get("focused") == "true",
                    password=a.get("password") == "true",
                    extra={"package": a.get("package", "")},
                )
            )
            walk(child, parent_clickable or clickable)

    walk(root, False)
    return out


def _frame_from_ios(node: dict[str, Any]) -> tuple[int, int, int, int]:
    """Read a frame from AXe (``frame``/``AXFrame``) or WDA (``rect``)."""
    for key in ("frame", "rect"):
        frame = node.get(key)
        if isinstance(frame, dict) and "x" in frame:
            x = float(frame.get("x", 0))
            y = float(frame.get("y", 0))
            w = float(frame.get("width", 0))
            h = float(frame.get("height", 0))
            return (round(x), round(y), round(x + w), round(y + h))
    for key in ("AXFrame", "frame"):
        text = node.get(key)
        if isinstance(text, str):
            match = AXFRAME_RE.search(text)
            if match:
                x, y, w, h = (float(g) for g in match.groups())
                return (round(x), round(y), round(x + w), round(y + h))
    return (0, 0, 0, 0)


def _truthy(value: Any, default: bool = True) -> bool:
    """WDA reports booleans as true/false or "1"/"0"."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return bool(value)


def _str(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _ios_kind(raw: str) -> str:
    kind = raw.replace("XCUIElementType", "")
    return kind[2:] if kind.startswith("AX") else kind


def parse_axe_json(data: Any) -> list[Element]:
    """Parse AXe ``describe-ui`` JSON (a list of root nodes, or one node)."""
    roots = data if isinstance(data, list) else [data]
    out: list[Element] = []

    def walk(node: dict[str, Any], parent_clickable: bool) -> None:
        kind = _ios_kind(_str(node.get("type")) or _str(node.get("role")))
        role = _str(node.get("role"))
        clickable = kind in IOS_TAPPABLE or role in {"AXButton", "AXLink"}
        value = _str(node.get("AXValue") if "AXValue" in node else node.get("value"))
        out.append(
            Element(
                kind=kind or "Other",
                text=_str(node.get("AXLabel") if "AXLabel" in node
                          else node.get("label")) or _str(node.get("title")),
                value=value,
                rid=_str(node.get("AXUniqueId") or node.get("identifier")),
                bounds=_frame_from_ios(node),
                clickable=clickable,
                in_clickable=parent_clickable,
                enabled=_truthy(node.get("enabled")),
                scrollable=kind in IOS_SCROLLABLE,
                editable=kind in IOS_EDITABLE,
                password=kind == "SecureTextField",
            )
        )
        for child in node.get("children") or []:
            if isinstance(child, dict):
                walk(child, parent_clickable or clickable)

    for root in roots:
        if isinstance(root, dict):
            walk(root, False)
    return out


def parse_wda_source(data: Any) -> list[Element]:
    """Parse WebDriverAgent ``GET /source?format=json`` output."""
    if isinstance(data, dict) and "value" in data and isinstance(
        data["value"], dict
    ):
        data = data["value"]
    out: list[Element] = []

    def walk(node: dict[str, Any], parent_clickable: bool) -> None:
        # WDA marks some containers invisible while their children are
        # visible, so skip the node itself but keep walking its subtree.
        visible = _truthy(node.get("isVisible"))
        kind = _ios_kind(_str(node.get("type")))
        label = _str(node.get("label"))
        name = _str(node.get("name"))
        ident = _str(node.get("rawIdentifier"))
        clickable = kind in IOS_TAPPABLE
        if not visible:
            for child in node.get("children") or []:
                if isinstance(child, dict):
                    walk(child, parent_clickable)
            return
        out.append(
            Element(
                kind=kind or "Other",
                text=label or (name if name != ident else ""),
                value=_str(node.get("value")),
                rid=ident,
                bounds=_frame_from_ios(node),
                clickable=clickable,
                in_clickable=parent_clickable,
                enabled=_truthy(node.get("isEnabled")),
                scrollable=kind in IOS_SCROLLABLE,
                editable=kind in IOS_EDITABLE,
                password=kind == "SecureTextField",
            )
        )
        for child in node.get("children") or []:
            if isinstance(child, dict):
                walk(child, parent_clickable or clickable)

    if isinstance(data, dict):
        walk(data, False)
    return out


def parse(raw: str, fmt: str) -> list[Element]:
    """Parse raw dump text in one of the three formats."""
    if fmt == "uiautomator":
        return parse_uiautomator_xml(raw)
    if fmt == "axe":
        return parse_axe_json(json.loads(raw))
    if fmt == "wda":
        return parse_wda_source(json.loads(raw))
    raise ValueError(f"Unknown format: {fmt!r}")


# --- Filtering and rendering ----------------------------------------------


def screen_box(elements: list[Element]) -> tuple[int, int, int, int]:
    """The screen's bounds: the root element's box.

    The root (iOS Application/Window, Android's top node) spans the screen.
    The largest box is not reliable: background and blur views can extend
    far past the screen edge.
    """
    for el in elements:
        if el.kind in {"Application", "Window"} and el.area > 0:
            return el.bounds
    for el in elements:
        if el.area > 0:
            return el.bounds
    return (0, 0, 0, 0)


def _on_screen(el: Element, screen: tuple[int, int, int, int]) -> bool:
    if el.area <= 0:
        return False
    cx, cy = el.center
    sx1, sy1, sx2, sy2 = screen
    if sx2 <= sx1 or sy2 <= sy1:
        return True
    return sx1 <= cx < sx2 and sy1 <= cy < sy2


def is_interesting(el: Element) -> bool:
    """Keep elements that carry text or that the agent can act on."""
    if el.label:
        return True
    if el.editable or el.scrollable:
        return True
    if el.kind in {"Image", "Icon", "ImageView"} and el.in_clickable:
        return False  # a decorative icon (chevron, arrow) inside a button
    return el.clickable and bool(el.rid)


def visible_elements(
    elements: list[Element], keep_all: bool = False
) -> list[Element]:
    """Filter to on-screen elements worth listing and number them from 1.

    A child that only repeats its parent's label (a WebView ``Button``
    wrapping a ``TextView`` with the same text) is folded into the parent.
    With ``keep_all`` every on-screen element is kept, including bare
    layout containers.
    """
    screen = screen_box(elements)
    out: list[Element] = []
    seen: set[tuple[str, str, tuple[int, int, int, int]]] = set()
    for el in elements:
        if not _on_screen(el, screen):
            continue
        if not keep_all and not is_interesting(el):
            continue
        key = (el.kind, el.label, el.bounds)
        if key in seen:
            continue
        if not keep_all and out and _repeats_parent(el, out[-1]):
            continue
        seen.add(key)
        out.append(el)
    for number, el in enumerate(out, start=1):
        el.index = number
    return out


def _contains(outer: tuple[int, int, int, int],
              inner: tuple[int, int, int, int]) -> bool:
    return (outer[0] <= inner[0] and outer[1] <= inner[1]
            and inner[2] <= outer[2] and inner[3] <= outer[3])


def _repeats_parent(el: Element, prev: Element) -> bool:
    """True when ``el`` sits inside ``prev`` and adds nothing new."""
    return (
        bool(el.label) and el.label == prev.label and not el.editable
        and (not el.rid or el.rid == prev.rid)
        and _contains(prev.bounds, el.bounds)
    )


def is_new_screen(before: list[str], after: list[str]) -> bool:
    """True when most of the old screen is gone: a page navigation."""
    if not before or not after:
        return bool(after)
    after_set = set(after)
    kept = sum(1 for s in before if s in after_set)
    return kept <= len(before) * 0.4 and len(after) >= 5


def clean_label(text: str) -> str:
    """Collapse whitespace and drop leaked image file names."""
    return " ".join(IMAGE_NAME_RE.sub(" ", text).split())


def _clip(text: str, limit: int = MAX_LABEL) -> str:
    text = clean_label(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def format_element(el: Element) -> str:
    """Render one element as a single line."""
    parts = [f"[{el.index}] {el.kind}"]
    if el.text:
        parts.append(f'"{_clip(el.text)}"')
    if el.value and el.value != el.text and not el.password:
        parts.append(f'value="{_clip(el.value, 40)}"')
    if el.desc and el.desc != el.text:
        parts.append(f'desc="{_clip(el.desc)}"')
    if el.rid:
        parts.append(f"id={_clip(el.rid, 40)}")
    cx, cy = el.center
    parts.append(f"@{cx},{cy}")
    flags: list[str] = []
    if el.clickable or el.in_clickable:
        flags.append("tap")
    if el.editable:
        flags.append("edit")
    if el.scrollable:
        flags.append("scroll")
    if el.checked is not None:
        flags.append("checked" if el.checked else "unchecked")
    if el.selected:
        flags.append("selected")
    if el.focused:
        flags.append("focused")
    if not el.enabled:
        flags.append("disabled")
    if flags:
        parts.append(" ".join(flags))
    return " ".join(parts)


def looks_incomplete(listed: list[Element]) -> str | None:
    """Return why the listing may miss what is on screen, or None.

    Custom-drawn screens (games, canvas, maps, some WebViews and mini
    programs) expose little or no text through accessibility.
    """
    labelled = [e for e in listed if e.label]
    if not listed:
        return "the hierarchy is empty"
    if len(labelled) < 3:
        return "the hierarchy has almost no text"
    webviews = [e for e in listed if "WebView" in e.kind]
    if webviews and len(labelled) < 8:
        return "a WebView is on screen and little of its text is exposed"
    return None


KEYBOARD_MIN_KEYS = 10


def render_lines(listed: list[Element]) -> list[str]:
    """One line per element; an on-screen keyboard becomes one line.

    With enough ``Key`` elements, everything from the first key onward that
    sits inside the keyboard area (shift, emoji, space, …) is folded.
    """
    keys = [e for e in listed if e.kind == "Key"]
    if len(keys) < KEYBOARD_MIN_KEYS:
        return [format_element(e) for e in listed]
    top = min(k.bounds[1] for k in keys)
    first = listed.index(keys[0])
    folded = [e for e in listed[first:] if e.center[1] >= top]
    folded_ids = {id(e) for e in folded}
    sample = " ".join(k.label for k in keys[:5] if k.label)
    summary = (
        f"[{folded[0].index}-{folded[-1].index}] keyboard: {len(keys)} keys "
        f"({sample} …) — type text with `type`, not key taps"
    )
    lines: list[str] = []
    for el in listed:
        if id(el) not in folded_ids:
            lines.append(format_element(el))
        elif el is folded[0]:
            lines.append(summary)
    return lines


def render(listed: list[Element]) -> str:
    """Render a numbered listing, with a hint when it looks incomplete."""
    lines = render_lines(listed)
    reason = looks_incomplete(listed)
    if reason:
        lines.append(
            f"NOTE: {reason} — take a screenshot if you need what is drawn."
        )
    return "\n".join(lines) if lines else "(no elements)"


# --- Matching and change detection ----------------------------------------


def find_elements(
    listed: list[Element],
    text: str | None = None,
    rid: str | None = None,
    exact: bool = False,
) -> list[Element]:
    """Find elements by visible text/description/value or by resource id.

    Exact matches come first; with ``exact`` only exact matches are kept.
    Text matching ignores case and surrounding whitespace.
    """
    if rid:
        return [e for e in listed if e.rid == rid or e.rid.endswith("/" + rid)]
    if not text:
        return []
    needle = " ".join(text.split()).casefold()
    exact_hits: list[Element] = []
    partial_hits: list[Element] = []
    for el in listed:
        fields = [" ".join(f.split()).casefold()
                  for f in (el.text, el.desc, el.value) if f]
        if needle in fields:
            exact_hits.append(el)
        elif not exact and any(needle in f for f in fields):
            partial_hits.append(el)
    return exact_hits + partial_hits


def signature(listed: list[Element]) -> list[str]:
    """Order-preserving list of element descriptions, for diffs."""
    out = []
    for el in listed:
        if el.label:
            line = f'{el.kind} "{_clip(el.label, 60)}"'
            if el.checked is not None:
                line += " checked" if el.checked else " unchecked"
            out.append(line)
    return out


def diff_summary(
    before: list[str], after: list[str], max_lines: int = 12
) -> str:
    """Summarize how the screen changed between two signatures."""
    if before == after:
        return "no visible change"
    before_set, after_set = set(before), set(after)
    added = [s for s in after if s not in before_set]
    removed = [s for s in before if s not in after_set]
    if not added and not removed:
        return "same elements, different order (scrolled or re-laid out)"
    lines = [f"screen changed: +{len(added)} / -{len(removed)} elements"]
    budget = max_lines
    for prefix, items in (("+", added), ("-", removed)):
        shown = items[: max(0, budget)]
        lines.extend(f"  {prefix} {s}" for s in shown)
        budget -= len(shown)
        if len(items) > len(shown):
            lines.append(f"  {prefix} … {len(items) - len(shown)} more")
    return "\n".join(lines)


def main() -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_compact = sub.add_parser("compact", help="Print a numbered element list")
    p_compact.add_argument("source", help="Dump file, or - for stdin")
    p_compact.add_argument(
        "--format", required=True, choices=["uiautomator", "axe", "wda"]
    )
    p_compact.add_argument(
        "--all", action="store_true", help="Keep bare layout containers too"
    )
    args = parser.parse_args()
    raw = (sys.stdin.read() if args.source == "-"
           else Path(args.source).read_text(encoding="utf-8"))
    try:
        elements = parse(raw, args.format)
    except (ET.ParseError, json.JSONDecodeError) as exc:
        print(f"ERROR: could not parse {args.format} dump: {exc}", file=sys.stderr)
        return 1
    print(render(visible_elements(elements, keep_all=args.all)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
