#!/usr/bin/env python3
"""Locate an installed skill's script, for commands written into a workspace.

The generated workspace `AGENTS.md` orders agents to run skill scripts from
the workspace root, where no `SKILL_PATH` exists. The command therefore has
to name the script's real location on this machine, probed where it is
written. Used by `workspace_init.py` and `workspace_migrations.py`.
"""

from __future__ import annotations

from pathlib import Path


def resolve_skill_script(
    skill: str, script: str, home: Path | None = None
) -> str:
    """Return a `~`-relative path to an installed skill script, or "".

    The generated AGENTS.md orders agents to run the gate themselves,
    without being asked — so a script path that does not exist on this
    machine makes the mandate decorative. Skills install per tool
    (`~/.claude/skills/…`), in the cross-tool shared directory
    (`~/.agents/skills/…`), and in nested config dirs
    (`~/.config/opencode/skills/…`), so the location is not knowable from
    the template and has to be probed where it is written.
    """
    root = home or Path.home()
    for pattern in (".agents/skills", ".claude/skills", "*/skills", "*/*/skills"):
        for candidate in sorted(root.glob(f"{pattern}/{skill}/scripts/{script}")):
            if candidate.is_file():
                return f"~/{candidate.relative_to(root)}"
    return ""


def skill_command(
    skill: str, script: str, args: str, home: Path | None = None
) -> tuple[str, str]:
    """Return (command, caveat) for a script the reader must be able to run."""
    resolved = resolve_skill_script(skill, script, home)
    if resolved:
        return f"python3 {resolved} {args}".strip(), ""
    placeholder = f"~/.<agent>/skills/{skill}/scripts/{script}"
    return (
        f"python3 {placeholder} {args}".strip(),
        "`<agent>` is unresolved — no skill install was found on this "
        "machine. Install the skills, then re-run fullstack-init to write "
        "the real path.",
    )
