#!/usr/bin/env python3
"""`fullstack.py secrets manage`: the curses screens for the secrets store.

Three screens: every workspace's store (by path), the groups of one store,
and the keys of one group. Values are hidden everywhere; `v` shows one for
five seconds or until the next key. Every change goes through the
format-preserving edits in `secret_store.py`, so comments and layout in the
file survive.

Copied by `fullstack-init` to `<workspace>/.agents/fullstack-cli/`.
"""

from __future__ import annotations

import locale
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from secret_store import (  # noqa: E402
    Binding,
    SecretsError,
    add_group,
    attach_store,
    delete_group,
    delete_key,
    describe,
    editor_command,
    is_claimed,
    parent_chain,
    parse_store,
    read_store_text,
    purge_store,
    rename_group,
    set_value,
    split_store,
    store_infos,
    write_store_text,
)
from workspace_tui import ENTER_KEYS, draw, fit, move, read_key  # noqa: E402

REVEAL_SECONDS = 5
# Outside a typing prompt: b or Esc goes up one screen, q leaves at once.
BACK_KEYS = (27, ord("b"))
QUIT_KEY = ord("q")


class _Quit(Exception):
    """Raised by q on any screen to leave `secrets manage`."""


@dataclass(frozen=True)
class StoreRow:
    """One store on the first screen."""

    store_id: str
    path: str
    exists: bool
    current: bool
    summary: str
    last_used: str
    # Some live workspace uses this store; an unclaimed one can be attached.
    claimed: bool = True
    # Keys still to fill in, across its groups: the row is shown in yellow.
    empty: int = 0


def store_rows(store_root: Path, current: Binding) -> list[StoreRow]:
    """List every store, the current workspace's first."""
    rows = []
    for info in store_infos(store_root):
        mine = info.store_id == current.workspace_id
        path = str(current.root) if mine else (
            info.owner or (info.paths[0] if info.paths else "(unknown path)")
        )
        summary = info.error or (
            f"{info.groups} groups, {info.keys} keys, {info.empty} empty"
        )
        rows.append(
            StoreRow(
                info.store_id, path, Path(path).is_dir(), mine, summary,
                info.last_used, mine or bool(info.owner), info.empty,
            )
        )
    rows.sort(key=lambda r: (not r.current, not r.exists, r.path))
    return rows


def group_rows(groups: dict[str, dict[str, str]]) -> list[tuple[str, str, bool]]:
    """(name, row text, has empty keys) per group, in display order."""
    rows = []
    for name in sorted_keys(groups):
        empty = sum(1 for v in groups[name].values() if not v)
        text = f"  [{name}]  {len(groups[name])} keys, {empty} empty"
        rows.append((name, text, empty > 0))
    return rows


def delete_store(store_root: Path, store_id: str) -> list[str]:
    """Remove one store, and its values copied into workspace files."""
    return purge_store(store_root, store_id)


def sorted_keys(values: dict[str, object]) -> list[str]:
    """Order a mapping's names alphabetically, case-insensitively.

    Used for a group's keys and for a store's groups: the file keeps them in
    the order they were added; the screen sorts them so one is easy to find
    however long the list grows.
    """
    return sorted(values, key=lambda k: (k.lower(), k))


def clipboard_command() -> list[str] | None:
    """Return the platform's copy-to-clipboard command, if there is one."""
    if sys.platform == "darwin":
        return ["pbcopy"]
    if sys.platform == "win32":
        return ["clip"]
    for command in (["wl-copy"], ["xclip", "-selection", "clipboard"],
                    ["xsel", "--clipboard", "--input"]):
        if shutil.which(command[0]):
            return command
    return None


# ---------------------------------------------------------------------------
# Small curses widgets
# ---------------------------------------------------------------------------

INPUT_PAIR = 1  # curses color pair of a line that waits for typed text
EMPTY_PAIR = 2  # curses color pair of a key that has no value yet
_input_attr_value: int | None = None
_empty_attr_value: int = 0


def _init_colors() -> None:
    """Set up colors once, before the first screen is drawn.

    `use_default_colors()` also changes how plain text is drawn (terminal
    default instead of curses white), so calling it later, at the first
    prompt, made the rest of the screen change color mid-session.
    """
    import curses

    global _input_attr_value, _empty_attr_value
    _input_attr_value = curses.A_BOLD
    _empty_attr_value = curses.A_BOLD
    try:
        if not curses.has_colors():
            return
        try:
            curses.use_default_colors()
            background = -1
        except curses.error:
            background = curses.COLOR_BLACK
        curses.init_pair(INPUT_PAIR, curses.COLOR_YELLOW, background)
        _input_attr_value = curses.color_pair(INPUT_PAIR) | curses.A_BOLD
        curses.init_pair(EMPTY_PAIR, curses.COLOR_YELLOW, background)
        _empty_attr_value = curses.color_pair(EMPTY_PAIR)
    except curses.error:
        pass


def _input_attr() -> int:
    """Return the attribute of a typing prompt: bold yellow where colors work.

    Choosing an option keeps the plain bold line, so a yellow status line
    always means "type something now" (yellow list rows hold empty keys).
    """
    if _input_attr_value is None:
        _init_colors()
    return _input_attr_value if _input_attr_value is not None else 0


def _status_line(stdscr, text: str, attr: int | None = None) -> None:
    import curses

    height, width = stdscr.getmaxyx()
    try:
        stdscr.move(height - 1, 0)
        stdscr.clrtoeol()
        stdscr.addstr(
            height - 1, 0, fit(text, width - 1),
            curses.A_BOLD if attr is None else attr,
        )
    except curses.error:
        pass
    stdscr.refresh()


def prompt(stdscr, label: str, hidden: bool = False) -> str | None:
    """Read a line at the bottom, in yellow; Esc cancels.

    Hidden input shows a count.
    """
    import curses

    text, attr = "", _input_attr()
    while True:
        shown = f"({len(text)} chars)" if hidden else text
        _status_line(stdscr, f"{label} {shown}", attr)
        try:
            char = stdscr.get_wch()
        except curses.error:
            continue
        if char in ("\n", "\r") or char == curses.KEY_ENTER:
            return text
        if char == "\x1b":
            return None
        if char in ("\x7f", "\b") or char == curses.KEY_BACKSPACE:
            text = text[:-1]
        elif isinstance(char, str) and char.isprintable():
            text += char


def confirm(stdscr, question: str) -> bool:
    """Ask a yes/no question; only `y` says yes."""
    _status_line(stdscr, f"{question} [y/N]")
    return stdscr.getch() in (ord("y"), ord("Y"))


def reveal(stdscr, key: str, value: str) -> None:
    """Show a value until a key is pressed or REVEAL_SECONDS pass."""
    flat = value.replace("\n", " ⏎ ")
    _status_line(stdscr, f"{key} = {flat}   (any key hides)")
    stdscr.timeout(REVEAL_SECONDS * 1000)
    try:
        stdscr.getch()
    finally:
        stdscr.timeout(-1)


def _edit_outside(stdscr, binding: Binding) -> str:
    import curses

    curses.endwin()
    try:
        subprocess.run(editor_command(binding.file))
    except SecretsError as exc:
        return str(exc)
    finally:
        stdscr.refresh()
    if sys.platform != "win32" and binding.file.exists():
        binding.file.chmod(0o600)
    return "Saved the file."


def _change(binding: Binding, edit) -> str:
    """Apply one text edit to the store; return a status message."""
    text = read_store_text(binding)
    try:
        parse_store(text)
        write_store_text(binding, edit(text))
    except SecretsError as exc:
        return str(exc)
    return ""


# ---------------------------------------------------------------------------
# Screens
# ---------------------------------------------------------------------------

def _keys_screen(stdscr, binding: Binding, group: str) -> None:
    cursor, status = 0, ""
    focus: str | None = None  # a key just added: put the cursor on it
    hint = ("↑/↓ move · Enter set value · a add key · d delete · v show 5s · "
            "c copy · b back · q quit")
    while True:
        try:
            groups = parse_store(read_store_text(binding))
        except SecretsError as exc:
            _status_line(stdscr, f"{exc} (any key)")
            stdscr.getch()
            return
        if group not in groups:
            return
        values = groups[group]
        keys = sorted_keys(values)
        if focus in keys:
            cursor, focus = keys.index(focus), None
        width = max((len(k) for k in keys), default=0)
        rows = [f"  {k:<{width}}  {describe(values[k])}" for k in keys] or [
            "  (no keys — press a to add one)"
        ]
        # Empty keys: plain yellow, like a warning — not the bold yellow of a
        # typing prompt (bold alone without colors).
        attrs = [0 if values[k] else _empty_attr_value for k in keys]
        parents = [p for p in parent_chain(group)[:-1] if p in groups]
        title = f"[{group}]" + (f"  inherits {', '.join(parents)}" if parents else "")
        draw(stdscr, title, hint, rows, cursor, status, attrs)
        key, status = read_key(stdscr), ""
        selected = keys[cursor] if keys else None
        if key == QUIT_KEY:
            raise _Quit
        if key in BACK_KEYS:
            return
        if key in ENTER_KEYS + (ord("e"),) and selected:
            label = f"New value for {selected} (hidden, Esc cancels):"
            value = prompt(stdscr, label, True)
            if value:
                status = _change(
                    binding, lambda t: set_value(t, group, selected, value)
                ) or f"Saved {selected} ({len(value)} chars)."
        elif key == ord("a"):
            name = prompt(stdscr, "New key name (Esc cancels):")
            if name:
                label = f"Value for {name} (hidden, Enter = empty):"
                value = prompt(stdscr, label, True)
                status = _change(
                    binding, lambda t: set_value(t, group, name, value or "")
                ) or f"Added {name}."
                focus = name
        elif key == ord("d") and selected:
            if confirm(stdscr, f"Delete {selected} from [{group}]?"):
                status = _change(
                    binding, lambda t: delete_key(t, group, selected)
                ) or f"Deleted {selected}."
        elif key == ord("v") and selected:
            if values[selected]:
                reveal(stdscr, selected, values[selected])
            else:
                status = f"{selected} is empty."
        elif key == ord("c") and selected:
            command = clipboard_command()
            if not values[selected]:
                status = f"{selected} is empty."
            elif command is None:
                status = "No clipboard tool found (pbcopy, wl-copy, xclip, xsel)."
            else:
                subprocess.run(command, input=values[selected].encode("utf-8"))
                status = f"Copied {selected} to the clipboard."
        cursor = move(key, cursor, max(1, len(keys)))


def _groups_screen(stdscr, binding: Binding, where: str) -> None:
    cursor, status = 0, ""
    focus: str | None = None  # a group just added or renamed: put the cursor on it
    hint = ("↑/↓ move · Enter open · a add · r rename · d delete · E edit file · "
            "b back · q quit")
    while True:
        try:
            groups = parse_store(read_store_text(binding))
        except SecretsError as exc:
            groups, status = {}, f"{exc} — press E to fix it"
        listed = group_rows(groups)
        names = [name for name, _, _ in listed]
        if focus in names:
            cursor, focus = names.index(focus), None
        rows = [text for _, text, _ in listed] or [
            "  (no groups — press a to add one)"
        ]
        # A group with empty keys: the same plain yellow as those keys.
        attrs = [_empty_attr_value if empty else 0 for _, _, empty in listed]
        draw(stdscr, f"Secrets of {where}", hint, rows, cursor, status, attrs)
        key, status = read_key(stdscr), ""
        selected = names[cursor] if names else None
        if key == QUIT_KEY:
            raise _Quit
        if key in BACK_KEYS:
            return
        if key in ENTER_KEYS and selected:
            _keys_screen(stdscr, binding, selected)
        elif key == ord("a"):
            name = prompt(stdscr, "New group name (Esc cancels):")
            if name:
                status = _change(binding, lambda t: add_group(t, name)) or (
                    f"Added [{name}]."
                )
                focus = name
        elif key == ord("r") and selected:
            name = prompt(stdscr, f"Rename [{selected}] to:")
            if name:
                status = _change(
                    binding, lambda t: rename_group(t, selected, name)
                ) or f"Renamed to [{name}]."
                focus = name
        elif key == ord("d") and selected:
            count = len(groups[selected])
            if confirm(stdscr, f"Delete [{selected}] and its {count} keys?"):
                status = _change(
                    binding, lambda t: delete_group(t, selected)
                ) or f"Deleted [{selected}]."
        elif key == ord("E"):
            status = _edit_outside(stdscr, binding)
        cursor = move(key, cursor, max(1, len(names)))


def _stores_screen(stdscr, binding: Binding) -> None:
    import curses

    _init_colors()
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    cursor, status = 0, ""
    hint = ("↑/↓ move · Enter open · a attach to this workspace · "
            "d delete the whole store · q quit")
    while True:
        rows = store_rows(binding.store_root, binding)
        lines = []
        for row in rows:
            if row.current:
                mark = "this workspace"
            elif not row.claimed:
                mark = f"no workspace uses it, last used {row.last_used}"
            else:
                mark = f"used {row.last_used}"
            lines.append(f"  {row.path}  — {row.summary} ({mark})")
        if not lines:
            return
        attrs = [_empty_attr_value if row.empty else 0 for row in rows]
        draw(
            stdscr, "Secrets stores (one per workspace)", hint, lines, cursor,
            status, attrs,
        )
        key, status = read_key(stdscr), ""
        row = rows[cursor]
        if key == QUIT_KEY:
            raise _Quit
        if key in BACK_KEYS:
            return
        if key in ENTER_KEYS:
            target = binding if row.current else Binding(
                Path(row.path), binding.store_root, row.store_id
            )
            _groups_screen(stdscr, target, row.path)
        elif key == ord("a") and not row.current:
            if row.claimed:
                status = f"{row.path} still uses that store."
            elif confirm(stdscr, f"Use this store for {binding.root}? "
                         "The current one stays listed."):
                try:
                    binding = attach_store(binding, row.store_id)
                    status = "Attached. The old store is listed; delete it if unused."
                except SecretsError as exc:
                    status = str(exc)
        elif key == ord("d"):
            if confirm(stdscr, f"Delete every secret of {row.path}?"):
                cleaned = delete_store(binding.store_root, row.store_id)
                status = f"Deleted the store of {row.path}" + (
                    f" and cleaned {len(cleaned)} written file(s)." if cleaned else "."
                )
        cursor = move(key, cursor, len(rows))


def ask_split(binding: Binding) -> Binding | None:
    """Before the screens: settle a store shared with a copied workspace."""
    print(f"This workspace ({binding.root}) uses the same secrets store as")
    print(f"{binding.shared_with} — probably a copy of it.")
    print("  [s] keep sharing one store   [c] copy into a store of its own")
    print("  [n] start an empty store     [q] quit")
    answer = input("Choice: ").strip().lower()[:1]
    modes = {"s": "share", "c": "copy", "n": "empty"}
    if answer not in modes:
        return None
    return split_store(binding, modes[answer])


def run_manage(binding: Binding) -> int:
    """Entry point of `secrets manage`."""
    try:
        import curses
    except ImportError:
        print(
            "Error: Python has no curses module here. On Windows: "
            "python -m pip install windows-curses",
            file=sys.stderr,
        )
        return 2
    if binding.shared_with:
        split = ask_split(binding)
        if split is None:
            return 0
        binding = split
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    os.environ.setdefault("ESCDELAY", "25")
    try:
        curses.wrapper(_stores_screen, binding)
    except (KeyboardInterrupt, _Quit):
        pass
    return 0
