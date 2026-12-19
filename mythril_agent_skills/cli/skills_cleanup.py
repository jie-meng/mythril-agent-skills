#!/usr/bin/env python3
"""Skills Cleanup - Interactive remover for installed AI assistant skills.

Scans AI tool config directories for installed skills and deletes the ones
the user selects. Two ways to choose:

- By skill (default): every skill installed in any tool, listed once in
  alphabetical order with the tools that have it. A selected skill is
  removed from all of those tools in one go.
- By tool: pick the tools first, then the skills inside each tool.

Supports macOS, Linux, and Windows (auto-installs windows-curses if needed).

Usage:
    skills-cleanup              # ask which way to choose (default: by skill)
    skills-cleanup --by-skill   # select skills across all tools
    skills-cleanup --by-tool    # select tools, then their skills
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = platform.system() == "Windows"

CLI_DIR = Path(__file__).resolve().parent
PACKAGE_DIR = CLI_DIR.parent
BUILTIN_SKILLS_DIR = PACKAGE_DIR / "skills"

TOOLS: list[tuple[str, str, str]] = [
    ("Copilot CLI", ".copilot", "skills"),
    ("Claude Code", ".claude", "skills"),
    ("Cursor", ".cursor", "skills"),
    ("Codex", ".codex", "skills"),
    ("Gemini CLI", ".gemini", "skills"),
    ("Qwen CLI", ".qwen", "skills"),
    ("Opencode", ".config/opencode", "skills"),
    ("CodeBuddy", ".codebuddy", "skills"),
    ("WorkBuddy AI", ".workbuddy-ai", "skills"),
    ("Cline", ".cline", "skills"),
    ("Grok CLI", ".grok", "skills"),
    ("OpenClaw", ".openclaw", "skills"),
    ("OpenSquilla", ".opensquilla", "skills"),
    ("Hermes", ".hermes", "skills"),
    ("Pi/DSH", ".agents", "skills"),
]


# --- Platform bootstrap ---


def _enable_windows_ansi() -> None:
    """Enable ANSI escape sequences on Windows 10+ terminals."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        kernel32.SetConsoleMode(handle, mode.value | 4)
    except Exception:
        pass


def _ensure_curses() -> None:
    """Import curses, auto-installing windows-curses on Windows if needed."""
    try:
        import curses as _  # noqa: F401
    except ImportError:
        if IS_WINDOWS:
            print("Installing windows-curses ...")
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "windows-curses"],
                stdout=subprocess.DEVNULL,
            )
        else:
            print(
                "Error: curses module not available. "
                "Please install Python with curses support."
            )
            sys.exit(1)


_enable_windows_ansi()
_ensure_curses()

import curses  # noqa: E402

# --- Colors for non-curses output ---

GREEN = "\033[0;32m"
YELLOW = "\033[1;33m"
RED = "\033[0;31m"
BOLD = "\033[1m"
NC = "\033[0m"


# --- Data structures ---


class SkillEntry:
    """A selectable skill under a tool group."""

    def __init__(self, name: str, path: Path, is_builtin: bool = False) -> None:
        self.name = name
        self.path = path
        self.is_builtin = is_builtin
        self.selected = False


class ToolGroup:
    """A tool with its installed skills."""

    def __init__(self, label: str, config_dir: str, skills_dir: Path) -> None:
        self.label = label
        self.config_dir = config_dir
        self.skills_dir = skills_dir
        self.skills: list[SkillEntry] = []

    def scan(self, builtin_names: set[str]) -> None:
        """Populate skills list from the filesystem.

        Each skill is marked is_builtin=True when its name matches a
        bundled skill from this package, so the UI can list bundled and
        third-party skills as separate sections.
        """
        self.skills = sorted(
            (
                SkillEntry(
                    p.name,
                    p,
                    is_builtin=p.name in builtin_names,
                )
                for p in self.skills_dir.iterdir()
                if p.is_dir() and not p.name.startswith(".")
            ),
            key=lambda s: s.name,
        )


class SkillUnion:
    """One skill name, with every tool that has it installed."""

    def __init__(self, name: str, is_builtin: bool) -> None:
        self.name = name
        self.is_builtin = is_builtin
        self.installs: list[tuple[ToolGroup, SkillEntry]] = []
        self.selected = False

    @property
    def tool_labels(self) -> list[str]:
        """Labels of the tools that have this skill, in TOOLS order."""
        return [group.label for group, _ in self.installs]


# --- Scanning ---


def get_builtin_skill_names() -> set[str]:
    """Return the set of skill names bundled with this package."""
    if not BUILTIN_SKILLS_DIR.is_dir():
        return set()
    return {
        p.name
        for p in BUILTIN_SKILLS_DIR.iterdir()
        if p.is_dir() and not p.name.startswith(".")
    }


def scan_installed_tools() -> list[ToolGroup]:
    """Return tool groups that exist and contain at least one skill."""
    builtin_names = get_builtin_skill_names()
    groups: list[ToolGroup] = []
    for label, config_dir, skills_subpath in TOOLS:
        skills_dir = Path.home() / config_dir / skills_subpath
        if not skills_dir.is_dir():
            continue
        group = ToolGroup(label, config_dir, skills_dir)
        group.scan(builtin_names)
        if group.skills:
            groups.append(group)
    return groups


def collect_skills_by_name(groups: list[ToolGroup]) -> list[SkillUnion]:
    """Union of the skills installed across `groups`, sorted by name.

    Each SkillUnion lists the (tool, skill) pairs that hold it, in the order
    of `groups` (TOOLS order), so removing it can reach every copy.
    """
    by_name: dict[str, SkillUnion] = {}
    for group in groups:
        for skill in group.skills:
            union = by_name.get(skill.name)
            if union is None:
                union = SkillUnion(skill.name, skill.is_builtin)
                by_name[skill.name] = union
            union.installs.append((group, skill))
    return sorted(by_name.values(), key=lambda u: u.name)


def format_tool_list(labels: list[str], width: int) -> str:
    """Join tool labels with ", ", ending in "+N more" if it exceeds `width`."""
    full = ", ".join(labels)
    if len(full) <= width:
        return full
    for keep in range(len(labels) - 1, 0, -1):
        text = f"{', '.join(labels[:keep])} +{len(labels) - keep} more"
        if len(text) <= width:
            return text
    return f"{len(labels)} tools"


def parse_mode(argv: list[str]) -> str | None:
    """Return "skill", "tool", or None (ask) from command-line arguments.

    Raises ValueError on an unknown argument.
    """
    mode: str | None = None
    for arg in argv:
        if arg == "--by-skill":
            mode = "skill"
        elif arg == "--by-tool":
            mode = "tool"
        else:
            raise ValueError(arg)
    return mode


# --- Curses UI ---


def _init_colors() -> None:
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_RED, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)
    curses.init_pair(4, curses.COLOR_GREEN, -1)
    curses.init_pair(5, curses.COLOR_MAGENTA, -1)


MODE_OPTIONS: list[tuple[str, str]] = [
    ("skill", "By skill  — pick skills; each is removed from every tool that has it"),
    ("tool", "By tool   — pick AI tools first, then skills inside each tool"),
]


def curses_mode_select(stdscr: curses.window) -> str | None:
    """Single choice between MODE_OPTIONS. Returns the mode or None."""
    _init_colors()
    cursor = 0
    while True:
        stdscr.clear()
        stdscr.addstr(0, 0, "How do you want to choose what to remove?", curses.A_BOLD)
        try:
            stdscr.addstr(
                1, 0, "Up/Down move | Enter choose | q quit", curses.color_pair(3)
            )
        except curses.error:
            pass
        for i, (_, text) in enumerate(MODE_OPTIONS):
            marker = "(*)" if i == cursor else "( )"
            attr = curses.A_REVERSE if i == cursor else 0
            try:
                stdscr.addstr(
                    3 + i, 0, f"  {marker}  {text}", attr | curses.color_pair(1)
                )
            except curses.error:
                pass
        stdscr.refresh()
        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            cursor = (cursor - 1) % len(MODE_OPTIONS)
        elif key in (curses.KEY_DOWN, ord("j")):
            cursor = (cursor + 1) % len(MODE_OPTIONS)
        elif key in (ord("1"), ord("2")):
            return MODE_OPTIONS[key - ord("1")][0]
        elif key in (curses.KEY_ENTER, 10, 13):
            return MODE_OPTIONS[cursor][0]
        elif key in (ord("q"), 27):
            return None


def _build_skill_rows(
    unions: list[SkillUnion],
) -> list[tuple[str, str, SkillUnion | None]]:
    """Rows for the by-skill view: (kind, text, union_or_none).

    Kinds: "section" (not selectable) and "skill". Bundled skills come
    first, then third-party ones, each alphabetical.
    """
    rows: list[tuple[str, str, SkillUnion | None]] = []
    builtin = [u for u in unions if u.is_builtin]
    other = [u for u in unions if not u.is_builtin]
    if builtin:
        rows.append(("section", f"  Builtin Skills ({len(builtin)})", None))
        rows.extend(("skill", u.name, u) for u in builtin)
    if other:
        rows.append(("section", f"  Other Skills ({len(other)})", None))
        rows.extend(("skill", u.name, u) for u in other)
    return rows


def curses_skill_select(
    stdscr: curses.window,
    unions: list[SkillUnion],
) -> bool | None:
    """Multi-select of skills across all tools. True if confirmed, None if
    cancelled."""
    _init_colors()
    rows = _build_skill_rows(unions)
    name_width = min(32, max((len(u.name) for u in unions), default=10))
    cursor = 0
    scroll_offset = 0
    pending_g = False
    total_items = 1 + len(rows)

    def is_selectable(pos: int) -> bool:
        return pos == 0 or rows[pos - 1][0] == "skill"

    def step(pos: int, direction: int) -> int:
        for _ in range(total_items):
            pos = (pos + direction) % total_items
            if is_selectable(pos):
                return pos
        return pos

    def toggle_all() -> None:
        new_val = not all(u.selected for u in unions)
        for u in unions:
            u.selected = new_val

    def draw() -> None:
        nonlocal scroll_offset
        stdscr.clear()
        max_y, max_x = stdscr.getmaxyx()
        title = "Select skills to remove from every tool that has them:"
        stdscr.addstr(0, 0, title, curses.A_BOLD)
        hint = (
            "Up/Down move | Space toggle | a all/none | gg/G top/bottom"
            " | Enter confirm | q quit"
        )
        try:
            stdscr.addstr(1, 0, hint, curses.color_pair(3))
        except curses.error:
            pass

        content_start = 3
        visible_lines = max(1, max_y - content_start - 2)
        total_rows = 2 + len(rows)
        visual_cursor = 0 if cursor == 0 else 2 + (cursor - 1)
        if visual_cursor < scroll_offset:
            scroll_offset = visual_cursor
        elif visual_cursor >= scroll_offset + visible_lines:
            scroll_offset = visual_cursor - visible_lines + 1
        scroll_offset = max(0, min(scroll_offset, max(0, total_rows - visible_lines)))

        def put(line: int, text: str, attr: int) -> None:
            if scroll_offset <= line < scroll_offset + visible_lines:
                try:
                    stdscr.addstr(
                        content_start + line - scroll_offset, 0, text[: max_x - 1], attr
                    )
                except curses.error:
                    pass

        marker = "[x]" if unions and all(u.selected for u in unions) else "[ ]"
        put(
            0,
            f"  {marker}  Select All / Deselect All",
            (curses.A_REVERSE if cursor == 0 else 0) | curses.color_pair(1),
        )
        put(1, "  " + "-" * 36, curses.color_pair(1))

        prefix_width = 4 + 3 + 2 + name_width + 2  # "    [x]  name  "
        tools_width = max(10, max_x - 1 - prefix_width)
        for i, (kind, text, union) in enumerate(rows):
            line = 2 + i
            if kind == "section" or union is None:
                put(line, text, curses.A_BOLD | curses.color_pair(5))
                continue
            marker = "[x]" if union.selected else "[ ]"
            attr = curses.A_REVERSE if cursor == i + 1 else 0
            color = curses.color_pair(2) if union.selected else curses.color_pair(4)
            tools = format_tool_list(union.tool_labels, tools_width)
            put(line, f"    {marker}  {text:<{name_width}}  {tools}", attr | color)

        picked = [u for u in unions if u.selected]
        dirs = sum(len(u.installs) for u in picked)
        footer_row = min(content_start + visible_lines, max_y - 1)
        try:
            stdscr.addstr(
                footer_row,
                0,
                f"  {len(picked)}/{len(unions)} skills selected — "
                f"{dirs} director{'y' if dirs == 1 else 'ies'} will be removed",
                curses.color_pair(3),
            )
        except curses.error:
            pass
        stdscr.refresh()

    while True:
        draw()
        key = stdscr.getch()
        if pending_g:
            pending_g = False
            if key == ord("g"):
                cursor = 0
                continue
        if key in (curses.KEY_UP, ord("k")):
            cursor = step(cursor, -1)
        elif key in (curses.KEY_DOWN, ord("j")):
            cursor = step(cursor, 1)
        elif key == ord("g"):
            pending_g = True
        elif key == ord("G"):
            cursor = total_items - 1
            while cursor > 0 and not is_selectable(cursor):
                cursor -= 1
        elif key == ord(" "):
            if cursor == 0:
                toggle_all()
            else:
                union = rows[cursor - 1][2]
                if union is not None:
                    union.selected = not union.selected
        elif key == ord("a"):
            toggle_all()
        elif key in (curses.KEY_ENTER, 10, 13):
            return True
        elif key in (ord("q"), 27):
            return None


# --- Curses tree-select UI (by tool) ---


def _build_rows(
    groups: list[ToolGroup],
) -> list[tuple[str, str, ToolGroup | None, SkillEntry | None]]:
    """Build a flat list of display rows from the tree structure.

    Each row is (kind, text, group_or_none, skill_or_none).
    Kinds:
    - "tool":    tool header row     (not selectable)
    - "section": section header row  (not selectable) — Builtin / Other
    - "skill":   selectable skill row

    Within each tool, skills are split into two sections mirroring the
    skills-setup UI: bundled skills first, then third-party skills.
    """
    rows: list[tuple[str, str, ToolGroup | None, SkillEntry | None]] = []
    for group in groups:
        rows.append(("tool", group.label, group, None))
        builtin = [s for s in group.skills if s.is_builtin]
        other = [s for s in group.skills if not s.is_builtin]

        if builtin:
            rows.append(("section", f"  Builtin Skills ({len(builtin)})", group, None))
            for skill in builtin:
                rows.append(("skill", skill.name, group, skill))
        if other:
            rows.append(("section", f"  Other Skills ({len(other)})", group, None))
            for skill in other:
                rows.append(("skill", skill.name, group, skill))
    return rows


def curses_tree_select(
    stdscr: curses.window,
    groups: list[ToolGroup],
) -> bool | None:
    """Tree-view multi-select. Returns True if confirmed, None if cancelled."""
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_RED, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)
    curses.init_pair(4, curses.COLOR_GREEN, -1)
    curses.init_pair(5, curses.COLOR_MAGENTA, -1)

    rows = _build_rows(groups)
    cursor = 0
    scroll_offset = 0
    pending_g = False

    # "Select All / Deselect All" is a virtual row at index -1 (drawn at top)
    # cursor == 0 means the all-toggle; cursor >= 1 means rows[cursor - 1]
    total_items = 1 + len(rows)

    def is_selectable(row_idx: int) -> bool:
        return rows[row_idx][0] == "skill"

    def all_skills() -> list[SkillEntry]:
        return [s for g in groups for s in g.skills]

    def selected_count() -> int:
        return sum(1 for s in all_skills() if s.selected)

    def total_skill_count() -> int:
        return len(all_skills())

    def _next_selectable(pos: int, direction: int) -> int:
        """Find next selectable position (skip headers and sections)."""
        pos = (pos + direction) % total_items
        attempts = 0
        while attempts < total_items:
            if pos == 0:
                return pos
            if is_selectable(pos - 1):
                return pos
            pos = (pos + direction) % total_items
            attempts += 1
        return pos

    def _last_selectable() -> int:
        candidate = total_items - 1
        while candidate > 0 and not is_selectable(candidate - 1):
            candidate -= 1
        return candidate

    def draw() -> None:
        nonlocal scroll_offset
        stdscr.clear()
        max_y, max_x = stdscr.getmaxyx()

        stdscr.addstr(0, 0, "Select skills to remove:", curses.A_BOLD)
        hint = "Up/Down move | Space toggle | a all/none | gg/G top/bottom | Enter confirm | q quit"
        try:
            stdscr.addstr(1, 0, hint, curses.color_pair(3))
        except curses.error:
            pass

        content_start = 3
        visible_lines = max_y - content_start - 2  # room for footer

        # All-toggle row + separator + data rows
        all_rows_count = 1 + 1 + len(rows)

        # Adjust scroll so cursor is visible
        if cursor == 0:
            visual_cursor = 0
        else:
            visual_cursor = 2 + (cursor - 1)  # after toggle + separator

        if visual_cursor < scroll_offset:
            scroll_offset = visual_cursor
        elif visual_cursor >= scroll_offset + visible_lines:
            scroll_offset = visual_cursor - visible_lines + 1

        line = 0  # visual line counter

        # --- All-toggle row ---
        if line >= scroll_offset and line < scroll_offset + visible_lines:
            screen_row = content_start + (line - scroll_offset)
            all_selected = all(s.selected for s in all_skills())
            marker = "[x]" if all_selected else "[ ]"
            attr = curses.A_REVERSE if cursor == 0 else 0
            text = f"  {marker}  Select All / Deselect All"
            try:
                stdscr.addstr(screen_row, 0, text, attr | curses.color_pair(1))
            except curses.error:
                pass
        line += 1

        # --- Separator ---
        if line >= scroll_offset and line < scroll_offset + visible_lines:
            screen_row = content_start + (line - scroll_offset)
            try:
                stdscr.addstr(screen_row, 0, "  " + "-" * 36, curses.color_pair(1))
            except curses.error:
                pass
        line += 1

        # --- Tree rows ---
        for row_idx, (kind, text, group, skill) in enumerate(rows):
            if line >= scroll_offset and (line < scroll_offset + visible_lines):
                screen_row = content_start + (line - scroll_offset)
                item_cursor = row_idx + 1  # +1 because 0 is all-toggle

                if kind == "tool":
                    # Tool header — not selectable
                    group_sel = sum(1 for s in group.skills if s.selected)
                    group_total = len(group.skills)
                    header = (
                        f"  {text}  "
                        f"~/{group.config_dir}/skills/ "
                        f"({group_sel}/{group_total})"
                    )
                    try:
                        stdscr.addstr(
                            screen_row,
                            0,
                            header,
                            curses.A_BOLD | curses.color_pair(1),
                        )
                    except curses.error:
                        pass
                elif kind == "section":
                    # Section header — not selectable
                    try:
                        stdscr.addstr(
                            screen_row,
                            0,
                            text,
                            curses.A_BOLD | curses.color_pair(5),
                        )
                    except curses.error:
                        pass
                else:
                    marker = "[x]" if skill.selected else "[ ]"
                    attr = curses.A_REVERSE if cursor == item_cursor else 0
                    color = (
                        curses.color_pair(2) if skill.selected else curses.color_pair(4)
                    )
                    try:
                        stdscr.addstr(
                            screen_row,
                            0,
                            f"    {marker}  {text}",
                            attr | color,
                        )
                    except curses.error:
                        pass
            line += 1

        # --- Footer ---
        count = selected_count()
        total = total_skill_count()
        footer_row = min(
            content_start + visible_lines,
            max_y - 1,
        )
        try:
            stdscr.addstr(
                footer_row,
                0,
                f"  {count}/{total} selected for removal",
                curses.color_pair(3),
            )
        except curses.error:
            pass

        stdscr.refresh()

    while True:
        draw()
        key = stdscr.getch()

        if pending_g:
            pending_g = False
            if key == ord("g"):
                cursor = 0
                continue
        if key == curses.KEY_UP or key == ord("k"):
            cursor = _next_selectable(cursor, -1)
        elif key == curses.KEY_DOWN or key == ord("j"):
            cursor = _next_selectable(cursor, 1)
        elif key == ord("g"):
            pending_g = True
        elif key == ord("G"):
            cursor = _last_selectable()
        elif key == ord(" "):
            if cursor == 0:
                skills = all_skills()
                new_val = not all(s.selected for s in skills)
                for s in skills:
                    s.selected = new_val
            else:
                row_idx = cursor - 1
                _, _, _, skill = rows[row_idx]
                if skill is not None:
                    skill.selected = not skill.selected
        elif key == ord("a"):
            skills = all_skills()
            new_val = not all(s.selected for s in skills)
            for s in skills:
                s.selected = new_val
        elif key in (curses.KEY_ENTER, 10, 13):
            return True
        elif key in (ord("q"), 27):
            return None


# --- Deletion ---


def remove_skill_path(path: Path) -> bool:
    """Remove an installed skill. A symlinked skill loses only its link,
    never the directory it points to. Returns False if nothing was there."""
    if path.is_symlink():
        path.unlink()
        return True
    if path.is_dir():
        shutil.rmtree(path)
        return True
    return False


def delete_selected_unions(unions: list[SkillUnion]) -> None:
    """Delete every installed copy of the selected skills and report."""
    total_deleted = 0
    for union in unions:
        if not union.selected:
            continue
        removed_from: list[str] = []
        for group, skill in union.installs:
            if remove_skill_path(skill.path):
                removed_from.append(group.label)
                total_deleted += 1
        if removed_from:
            tools = ", ".join(removed_from)
            print(f"{GREEN}✓ {union.name}{NC} — removed from {tools}")

    if total_deleted == 0:
        print("No skills were removed.")
    else:
        print(
            f"\n{BOLD}Done.{NC} Removed {GREEN}{total_deleted}{NC} "
            "skill director" + ("y" if total_deleted == 1 else "ies") + " total."
        )


def delete_selected(groups: list[ToolGroup]) -> None:
    """Delete selected skill directories and report results."""
    total_deleted = 0

    for group in groups:
        deleted_names: list[str] = []
        for skill in group.skills:
            if skill.selected and remove_skill_path(skill.path):
                deleted_names.append(skill.name)
                total_deleted += 1

        if deleted_names:
            print(f"{GREEN}✓ [{group.label}] Removed:{NC} {' '.join(deleted_names)}")

    if total_deleted == 0:
        print("No skills were removed.")
    else:
        print(f"\n{BOLD}Done.{NC} Removed {GREEN}{total_deleted}{NC} skill(s) total.")


# --- Main ---


USAGE = """usage: skills-cleanup [--by-skill | --by-tool]

  (no option)   ask how to choose (default: by skill)
  --by-skill    pick skills; each is removed from every tool that has it
  --by-tool     pick AI tools first, then skills inside each tool"""


def run_by_skill(groups: list[ToolGroup]) -> None:
    """Select skills across all tools and remove every installed copy."""
    unions = collect_skills_by_name(groups)
    confirmed = curses.wrapper(curses_skill_select, unions)
    if confirmed is None:
        print("Cancelled.")
        sys.exit(0)
    if not any(u.selected for u in unions):
        print("No skills selected for removal.")
        sys.exit(0)
    print()
    delete_selected_unions(unions)


def run_by_tool(groups: list[ToolGroup]) -> None:
    """Select tools, then skills inside them, and remove those."""
    # Step 1: Select tools to scan
    max_label_len = max(len(g.label) for g in groups)
    tool_items = [
        f"{g.label:<{max_label_len}}  ~/{g.config_dir}  ({len(g.skills)} skills)"
        for g in groups
    ]
    tool_indices = curses.wrapper(
        _curses_tool_select,
        "Select AI tools to scan for cleanup:",
        tool_items,
    )
    if tool_indices is None or len(tool_indices) == 0:
        print("No tools selected. Aborted.")
        sys.exit(0)

    selected_groups = [groups[i] for i in tool_indices]

    # Step 2: Tree-select skills to remove (default: none selected)
    confirmed = curses.wrapper(curses_tree_select, selected_groups)
    if confirmed is None:
        print("Cancelled.")
        sys.exit(0)

    selected_skills = [s for g in selected_groups for s in g.skills if s.selected]
    if not selected_skills:
        print("No skills selected for removal.")
        sys.exit(0)

    # Step 3: Delete
    print()
    delete_selected(selected_groups)


def main() -> None:
    args = sys.argv[1:]
    if any(a in ("-h", "--help") for a in args):
        print(USAGE)
        sys.exit(0)
    try:
        mode = parse_mode(args)
    except ValueError as err:
        print(f"{RED}Unknown argument: {err}{NC}\n{USAGE}")
        sys.exit(2)

    groups = scan_installed_tools()
    if not groups:
        print(f"{YELLOW}No installed skills found in any AI tool directory.{NC}")
        sys.exit(0)

    if mode is None:
        mode = curses.wrapper(curses_mode_select)
        if mode is None:
            print("Cancelled.")
            sys.exit(0)

    if mode == "skill":
        run_by_skill(groups)
    else:
        run_by_tool(groups)


def _curses_tool_select(
    stdscr: curses.window,
    title: str,
    items: list[str],
) -> list[int] | None:
    """Multi-select for tools (reuses the same pattern as skills-setup)."""
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_RED, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)
    curses.init_pair(4, curses.COLOR_GREEN, -1)

    selected = [False] * len(items)
    cursor = 0
    scroll_offset = 0
    pending_g = False
    all_item = "Select All / Deselect All"
    total_items = 1 + len(items)

    def draw() -> None:
        nonlocal scroll_offset
        stdscr.clear()
        max_y, max_x = stdscr.getmaxyx()
        stdscr.addstr(0, 0, title, curses.A_BOLD)

        content_start = 3
        # Visual rows: 0 = all-toggle, 1 = separator, 2.. = items.
        total_rows = 2 + len(items)
        visible_lines = max(1, max_y - content_start - 1)  # last row: footer

        hint = "Up/Down move | Space toggle | a all/none | gg/G top/bottom | Enter confirm | q quit"
        if total_rows > visible_lines:
            hint += " | list scrolls"
        try:
            stdscr.addstr(1, 0, hint, curses.color_pair(3))
        except curses.error:
            pass

        # Adjust scroll so the cursor row stays inside the viewport.
        visual_cursor = 0 if cursor == 0 else 2 + (cursor - 1)
        if visual_cursor < scroll_offset:
            scroll_offset = visual_cursor
        elif visual_cursor >= scroll_offset + visible_lines:
            scroll_offset = visual_cursor - visible_lines + 1
        scroll_offset = max(0, min(scroll_offset, total_rows - visible_lines))

        def _row(line: int) -> int | None:
            """Screen row for a visual line, or None if outside the viewport."""
            if scroll_offset <= line < scroll_offset + visible_lines:
                return content_start + (line - scroll_offset)
            return None

        all_selected = all(selected)
        marker = "[x]" if all_selected else "[ ]"
        attr = curses.A_REVERSE if cursor == 0 else 0
        screen_row = _row(0)
        if screen_row is not None:
            try:
                stdscr.addstr(
                    screen_row, 0, f"  {marker}  {all_item}", attr | curses.color_pair(1)
                )
            except curses.error:
                pass

        screen_row = _row(1)
        if screen_row is not None:
            try:
                stdscr.addstr(screen_row, 0, "  " + "-" * 36, curses.color_pair(1))
            except curses.error:
                pass

        for i, item in enumerate(items):
            screen_row = _row(2 + i)
            if screen_row is None:
                continue
            marker = "[x]" if selected[i] else "[ ]"
            attr = curses.A_REVERSE if cursor == i + 1 else 0
            color = curses.color_pair(2) if selected[i] else curses.color_pair(4)
            try:
                stdscr.addstr(screen_row, 0, f"  {marker}  {item}", attr | color)
            except curses.error:
                pass

        count = sum(selected)
        footer_row = min(content_start + visible_lines, max_y - 1)
        try:
            stdscr.addstr(
                footer_row,
                0,
                f"  {count}/{len(items)} selected",
                curses.color_pair(3),
            )
        except curses.error:
            pass

        stdscr.refresh()

    while True:
        draw()
        key = stdscr.getch()

        if pending_g:
            pending_g = False
            if key == ord("g"):
                cursor = 0
                continue
        if key == curses.KEY_UP or key == ord("k"):
            cursor = (cursor - 1) % total_items
        elif key == curses.KEY_DOWN or key == ord("j"):
            cursor = (cursor + 1) % total_items
        elif key == ord("g"):
            pending_g = True
        elif key == ord("G"):
            cursor = total_items - 1
        elif key == ord(" "):
            if cursor == 0:
                new_val = not all(selected)
                selected = [new_val] * len(items)
            else:
                selected[cursor - 1] = not selected[cursor - 1]
        elif key == ord("a"):
            new_val = not all(selected)
            selected = [new_val] * len(items)
        elif key in (curses.KEY_ENTER, 10, 13):
            return [i for i, s in enumerate(selected) if s]
        elif key in (ord("q"), 27):
            return None


if __name__ == "__main__":
    main()
