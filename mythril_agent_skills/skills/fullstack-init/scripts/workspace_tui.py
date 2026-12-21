#!/usr/bin/env python3
"""Curses helpers shared by the interactive screens of `fullstack.py`.

`fullstack-init` copies this file to `<workspace>/.agents/fullstack-cli/`
beside the other modules of the workspace tool; it imports nothing but the
standard library. `curses` is imported inside each function, so importing
this module never fails on a Python without curses.
"""

from __future__ import annotations

import unicodedata

ENTER_KEYS = (10, 13, 343)  # 343 = curses.KEY_ENTER
BACK_KEYS = (27, ord("q"))


def fit(text: str, width: int) -> str:
    """Cut `text` to `width` terminal cells; CJK characters take two."""
    def cells(part: str) -> int:
        return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in part)

    if cells(text) <= width:
        return text
    while text and cells(text) > width - 1:
        text = text[:-1]
    return text + "…" if width > 0 else ""


def draw(
    stdscr,
    title: str,
    hint: str,
    rows: list[str],
    cursor: int,
    status: str,
    attrs: list[int] | None = None,
):
    """Draw one screen, scrolled so the cursor row is visible.

    `attrs`, when given, holds one extra curses attribute per row (e.g. a
    color pair); the cursor row adds reverse video on top of it.
    """
    import curses

    def put(y: int, text: str, attr: int = 0) -> None:
        try:
            stdscr.addstr(y, 0, fit(text, width - 1), attr)
        except curses.error:
            pass  # the window shrank while drawing

    height, width = stdscr.getmaxyx()
    visible = max(1, height - 5)
    top = max(0, min(cursor - visible // 2, len(rows) - visible))
    stdscr.erase()
    put(0, title, curses.A_BOLD)
    put(1, hint, curses.A_DIM)
    for offset, row in enumerate(rows[top:top + visible]):
        index = top + offset
        attr = attrs[index] if attrs and index < len(attrs) else 0
        put(3 + offset, row, attr | (curses.A_REVERSE if index == cursor else 0))
    if status:
        put(height - 1, status, curses.A_BOLD)
    stdscr.refresh()


def read_key(stdscr) -> int:
    """Read one key; decode arrows that curses left as a raw Esc sequence.

    Some terminals send `Esc [ A` where terminfo announces `Esc O A`. Taken
    as a bare Esc, an arrow would leave the screen and drop the ticks.
    """
    import curses

    key = stdscr.getch()
    if key != 27:
        return key
    stdscr.timeout(25)
    try:
        if stdscr.getch() not in (ord("["), ord("O")):
            return 27
        final = stdscr.getch()
    finally:
        stdscr.timeout(-1)
    return {ord("A"): curses.KEY_UP, ord("B"): curses.KEY_DOWN}.get(final, -1)


def move(key: int, cursor: int, count: int) -> int:
    """Move the cursor with the arrow keys or j/k, wrapping around."""
    import curses

    if count <= 0:
        return 0
    if key in (curses.KEY_UP, ord("k")):
        return (cursor - 1) % count
    if key in (curses.KEY_DOWN, ord("j")):
        return (cursor + 1) % count
    return min(cursor, count - 1)
