#!/usr/bin/env python3
"""Skills Secrets - review and delete fullstack workspace secrets stores.

`fullstack-init` gives every workspace a credentials store outside it:
    macOS:   ~/Library/Application Support/mythril-skills/secrets/<id>/
    Linux:   ${XDG_DATA_HOME:-~/.local/share}/mythril-skills/secrets/<id>/
    Windows: %APPDATA%\\mythril-skills\\secrets\\<id>\\
(`MYTHRIL_SECRETS_HOME` replaces the `.../secrets` path.)

A store is "in use" while a workspace's `fullstack.json` names its id, and
"not referenced" once that workspace is deleted or its config no longer
names it. This command lists them all — counts only, never a value — and
deletes the ones you choose, together with the values `env-file` copied
into that workspace's files. Run it when a project ends.

Deleting cannot be undone. A workspace whose store was deleted gets a new,
empty one the next time `fullstack-init` runs there.

Usage:
    skills-secrets               # Interactive: tick stores, Enter to delete
    skills-secrets --list        # Print every store and exit
    skills-secrets --prune       # Delete every store not referenced (asks)
    skills-secrets --prune --yes # ... without asking
"""

from __future__ import annotations

import argparse
import platform
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The store logic ships with the fullstack-init skill, inside this package.
STORE_SCRIPTS = (
    Path(__file__).resolve().parent.parent / "skills" / "fullstack-init" / "scripts"
)
sys.path.insert(0, str(STORE_SCRIPTS))
from secret_store import (  # noqa: E402
    SecretsError,
    StoreInfo,
    default_store_root,
    purge_store,
    store_infos,
)

IS_WINDOWS = platform.system() == "Windows"

GREEN = "\033[0;32m"
YELLOW = "\033[1;33m"
RED = "\033[0;31m"
BOLD = "\033[1m"
DIM = "\033[2m"
NC = "\033[0m"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


@dataclass
class StoreEntry:
    """One row of the picker."""

    info: StoreInfo
    selected: bool = False

    @property
    def referenced(self) -> bool:
        return bool(self.info.owner)

    @property
    def path(self) -> str:
        if self.info.owner:
            return self.info.owner
        if self.info.paths:
            return self.info.paths[0]
        return f"(store {self.info.store_id})"

    @property
    def status(self) -> str:
        if self.referenced:
            return "in use"
        live = [Path(p) for p in self.info.paths if Path(p).is_dir()]
        if not live:
            return "not referenced (workspace gone)"
        if any((p / "fullstack.json").is_file() for p in live):
            return "not referenced (its fullstack.json names another store)"
        return "not referenced (no fullstack.json there)"

    @property
    def tag(self) -> str:
        """Fixed-width label shown before the path, so cutting never hides it."""
        return "in use" if self.referenced else "UNUSED"

    @property
    def reason(self) -> str:
        """Why an unused store is unused; empty for one in use."""
        return "" if self.referenced else self.status.split("(", 1)[1].rstrip(")")

    @property
    def summary(self) -> str:
        info = self.info
        text = info.error or (
            f"{_count(info.groups, 'group')}, {_count(info.keys, 'key')}"
        )
        if info.files:
            text += f", {_count(info.files, 'written file')}"
        if info.last_used:
            text += f", used {info.last_used}"
        return text


def load_entries(store_root: Path) -> list[StoreEntry]:
    """Every store, not-referenced ones first, then by path."""
    entries = [StoreEntry(info) for info in store_infos(store_root)]
    entries.sort(key=lambda e: (e.referenced, e.path))
    return entries


def format_entry(entry: StoreEntry) -> str:
    """One line for the picker, --list and the confirmation: tag, path, detail.

    The tag comes first so a long path, cut at the terminal edge, never hides
    whether the store is in use.
    """
    detail = f"{entry.reason}; {entry.summary}" if entry.reason else entry.summary
    return f"{entry.tag:<6}  {entry.path}  — {detail}"


def delete_entries(store_root: Path, entries: list[StoreEntry]) -> list[str]:
    """Delete the stores; return report lines."""
    lines = []
    for entry in entries:
        try:
            cleaned = purge_store(store_root, entry.info.store_id)
        except (OSError, SecretsError) as exc:
            lines.append(f"{RED}Failed: {entry.path}: {exc}{NC}")
            continue
        lines.append(f"{GREEN}Deleted{NC} the store of {entry.path}")
        lines += [f"    {item}" for item in cleaned]
    return lines


def _ensure_curses() -> bool:
    try:
        import curses as _  # noqa: F401
    except ImportError:
        if IS_WINDOWS:
            print("Installing windows-curses ...")
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "windows-curses"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print("Installed. Please re-run the command.")
        else:
            print("Error: curses module not available.")
        return False
    return True


def _picker(stdscr: Any, entries: list[StoreEntry], store_root: Path) -> bool:
    """Multi-select screen. True: delete the ticked ones; False: cancelled."""
    import curses

    try:
        curses.curs_set(0)
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_RED, -1)
        curses.init_pair(2, curses.COLOR_GREEN, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
    except curses.error:
        pass
    cursor, top = 0, 0
    header = 5
    hint = ("Up/Down move | Space tick | u tick not referenced | a all/none | "
            "Enter delete ticked | q quit")

    def put(y: int, text: str, attr: int = 0) -> None:
        try:
            stdscr.addstr(y, 0, text[: max(0, width - 1)], attr)
        except curses.error:
            pass

    while True:
        height, width = stdscr.getmaxyx()
        visible = max(1, height - header - 1)
        top = min(max(top, cursor - visible + 1), cursor)
        stdscr.erase()
        put(0, "=== Workspace Secrets Stores ===", curses.A_BOLD)
        put(1, f"  Location: {store_root}", curses.A_DIM)
        ticked = sum(e.selected for e in entries)
        unused = sum(not e.referenced for e in entries)
        put(2, f"  {len(entries)} stores, {unused} UNUSED, {ticked} ticked — "
            "deleting cannot be undone", curses.A_DIM)
        put(3, f"  {hint}", curses.color_pair(3))
        for row, entry in enumerate(entries[top:top + visible]):
            index = top + row
            mark = "[x]" if entry.selected else "[ ]"
            color = curses.color_pair(2 if entry.referenced else 1)
            attr = curses.A_REVERSE if index == cursor else 0
            put(header + row, f"  {mark}  {format_entry(entry)}", attr | color)
        stdscr.refresh()

        key = stdscr.getch()
        if key in (ord("q"), 27):
            return False
        if key in (10, 13, curses.KEY_ENTER):
            return any(e.selected for e in entries)
        if key in (curses.KEY_UP, ord("k")):
            cursor = (cursor - 1) % len(entries)
        elif key in (curses.KEY_DOWN, ord("j")):
            cursor = (cursor + 1) % len(entries)
        elif key == ord(" "):
            entries[cursor].selected = not entries[cursor].selected
        elif key == ord("a"):
            state = not all(e.selected for e in entries)
            for entry in entries:
                entry.selected = state
        elif key == ord("u"):
            for entry in entries:
                entry.selected = entry.selected or not entry.referenced


def _confirm(entries: list[StoreEntry]) -> bool:
    print(f"\n{BOLD}About to delete {len(entries)} store(s):{NC}")
    for entry in entries:
        print(f"  - {format_entry(entry)}")
        if entry.referenced:
            print(f"    {YELLOW}still in use: the next fullstack-init there creates "
                  f"an empty store{NC}")
    print(f"{DIM}Values copied into workspace files by `env-file` are removed "
          f"too.{NC}")
    try:
        answer = input(f"\n{YELLOW}Delete? This cannot be undone.{NC} [y/N] ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip().lower() == "y"


def main(argv: list[str] | None = None) -> int:
    """Entry point of `skills-secrets`."""
    parser = argparse.ArgumentParser(
        prog="skills-secrets",
        description="Review and delete fullstack workspace secrets stores.",
    )
    parser.add_argument("--list", action="store_true", help="print stores and exit")
    parser.add_argument(
        "--prune", action="store_true", help="delete every store not referenced"
    )
    parser.add_argument("--yes", action="store_true", help="with --prune: do not ask")
    args = parser.parse_args(argv)

    store_root = default_store_root()
    entries = load_entries(store_root)
    if not entries:
        print(f"No secrets stores in {store_root}.")
        return 0

    if args.list or (not args.prune and not sys.stdin.isatty()):
        print(f"{BOLD}Secrets stores in {store_root}{NC}")
        for entry in entries:
            print(f"  {format_entry(entry)}")
        return 0

    if args.prune:
        chosen = [e for e in entries if not e.referenced]
        if not chosen:
            print("Every store is in use; nothing to prune.")
            return 0
        if not args.yes and not _confirm(chosen):
            print("Cancelled.")
            return 0
    else:
        if not _ensure_curses():
            return 1
        import curses

        try:
            confirmed = curses.wrapper(_picker, entries, store_root)
        except KeyboardInterrupt:
            confirmed = False
        chosen = [e for e in entries if e.selected]
        if not confirmed or not _confirm(chosen):
            print("Cancelled.")
            return 0

    for line in delete_entries(store_root, chosen):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
