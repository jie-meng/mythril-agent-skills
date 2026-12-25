#!/usr/bin/env python3
"""Validate a fullstack workspace and report key configuration in one call.

This script is the single source of truth for the Workspace Validation Gate
shared by the fullstack skill family (propose, apply, archive, explore, and
the issue skills). It replaces ad-hoc
LLM checks of "does fullstack.json exist", "does AGENTS.md exist", etc.
with a deterministic answer.

It also reports the github_repos flag (used by apply for PR creation), the
docs_dir name (used to locate work directories), and the
express_commit_target (where fullstack-express commits: a feature branch +
PR, or straight to the default branch; unset means it asks), so a single
invocation gives the agent everything it needs to start.

A workspace whose `layout_version` differs from `LAYOUT_VERSION` is invalid:
behind, it was set up by an older fullstack-init and re-running init
migrates it; ahead, this skill is older than the workspace. Skills therefore
read only the current layout and carry no fallbacks for older ones.

Usage:
    python3 check_workspace.py [workspace-root]

Output (machine-readable key=value lines):
    WORKSPACE_VALID=true|false
    MISSING=<comma-separated list of missing markers, empty if valid>
    CONFIG_FOUND=true|false
    CONFIG_PATH=<path>
    DOCS_DIR=<name or empty>
    GITHUB_REPOS=true|false
    EXPRESS_COMMIT_TARGET=branch|trunk|unset   (unset: not in fullstack.json)

Exit codes:
    0 — workspace is valid
    1 — workspace is invalid (one or more markers missing, config corrupt,
        or docs_dir unset / not a directory)
    2 — invalid arguments
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

WORKSPACE_MARKERS = ("fullstack.json", "AGENTS.md", ".agents")
COMMIT_TARGET_KEY = "express_commit_target"
# The workspace layout this skill reads. Must equal LAYOUT_VERSION in
# fullstack-init's workspace_migrations.py (a test enforces it): bump both
# when a migration is added.
LAYOUT_VERSION_KEY = "layout_version"
LAYOUT_VERSION = 5
COMMIT_TARGETS = ("branch", "trunk")
# Nobody chose yet. Reported as such, so express asks instead of assuming.
UNSET_COMMIT_TARGET = "unset"


def layout_problem(layout: object) -> str:
    """Say how a `layout_version` value differs from the current one.

    Returns "" when they match. The text holds no comma: MISSING is
    comma-joined.
    """
    if layout == LAYOUT_VERSION:
        return ""
    if isinstance(layout, int) and not isinstance(layout, bool) and (
        layout > LAYOUT_VERSION
    ):
        return (
            f"{LAYOUT_VERSION_KEY} {layout} (newer than this skill knows: "
            f"{LAYOUT_VERSION} — update the fullstack skills)"
        )
    return (
        f"{LAYOUT_VERSION_KEY} {layout} (set up by an older "
        f"fullstack-init — re-run fullstack-init to migrate to "
        f"{LAYOUT_VERSION})"
    )


def check_workspace(root: Path) -> dict[str, str]:
    """Run all workspace gate checks and return a result dict."""
    missing: list[str] = []
    for marker in WORKSPACE_MARKERS:
        path = root / marker
        if marker == ".agents":
            if not path.is_dir():
                missing.append(marker)
        else:
            if not path.is_file():
                missing.append(marker)

    config_path = root / "fullstack.json"
    config_found = config_path.is_file()
    docs_dir = ""
    github_repos = "false"
    commit_target = UNSET_COMMIT_TARGET
    layout = None

    if config_found:
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            docs_dir = str(config.get("docs_dir", ""))
            github_value = config.get("github_repos")
            if isinstance(github_value, bool):
                github_repos = "true" if github_value else "false"
            elif github_value is not None:
                # A hand-edited "false" string is truthy: refuse, never guess
                # whether apply should open PRs.
                missing.append(
                    f"github_repos={github_value!r} in fullstack.json "
                    "(must be true or false without quotes)"
                )
            if config.get(COMMIT_TARGET_KEY) is not None:
                commit_target = str(config[COMMIT_TARGET_KEY])
            layout = config.get(LAYOUT_VERSION_KEY, 0)
        except (json.JSONDecodeError, OSError):
            if "fullstack.json" not in missing:
                missing.append("fullstack.json (corrupt)")

    # Every fullstack skill locates work directories and issues under the
    # docs directory, so a config without one would send later steps to
    # `changes/` at the workspace root. fullstack-init always writes it.
    if config_found and not docs_dir and "fullstack.json (corrupt)" not in missing:
        missing.append("docs_dir (not set in fullstack.json — re-run fullstack-init)")
    # A configured docs directory that is gone (moved, renamed, never
    # cloned) would send every later step to a path that does not exist.
    elif docs_dir and not (root / docs_dir).is_dir():
        missing.append(f"{docs_dir}/ (docs_dir from fullstack.json)")

    # A typo here must not silently commit to the default branch, nor
    # silently ignore a team's trunk-based setting.
    if commit_target not in (*COMMIT_TARGETS, UNSET_COMMIT_TARGET):
        missing.append(
            f"{COMMIT_TARGET_KEY}={commit_target!r} in fullstack.json "
            "(must be 'branch' or 'trunk')"
        )

    if layout is not None:
        problem = layout_problem(layout)
        if problem:
            missing.append(problem)

    return {
        "WORKSPACE_VALID": "true" if not missing else "false",
        "MISSING": ",".join(missing),
        "CONFIG_FOUND": "true" if config_found else "false",
        "CONFIG_PATH": str(config_path),
        "DOCS_DIR": docs_dir,
        "GITHUB_REPOS": github_repos,
        "EXPRESS_COMMIT_TARGET": commit_target,
    }


def main() -> int:
    if len(sys.argv) > 2:
        print(
            "Usage: check_workspace.py [workspace-root]",
            file=sys.stderr,
        )
        return 2

    root = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else Path.cwd()
    if not root.is_dir():
        print(f"ERROR: not a directory: {root}", file=sys.stderr)
        return 2

    result = check_workspace(root)
    for key, value in result.items():
        print(f"{key}={value}")

    return 0 if result["WORKSPACE_VALID"] == "true" else 1


if __name__ == "__main__":
    sys.exit(main())
