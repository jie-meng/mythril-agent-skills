#!/usr/bin/env python3
"""Size a repo's staged change for review and say how many reviewers it needs.

`git diff --cached --stat` overstates a change: a moved file counts as a
full delete plus a full add, and tests, docs, and lock files count as much
as production code. This script runs `git diff --cached -M --numstat` (rename
detection on, so a pure move counts zero lines and an edited move counts
only its edits), sorts every file into production / test / docs / generated,
and sizes the review on production lines alone.

Usage:
    python3 review_size.py <repo> [--depth N]

Output (machine-readable key=value lines, then module lines):
    PRODUCTION_LINES=<added+deleted in production files>
    TEST_LINES=<...>
    DOCS_LINES=<...>
    GENERATED_LINES=<lock files, snapshots, minified bundles>
    RENAMED_FILES=<files detected as moved>
    PURE_RENAMES=<moved files with no edits — 0 lines>
    REVIEWERS=<0-3>       (0 only for an empty staged diff)
    OVER_CAP=true|false   (more than 3 reviewers' worth: review sooner)
    MODULE=<dir>\t<production lines>   (one per module, largest first)

Exit codes:
    0 — sized (including an empty staged diff: REVIEWERS=0)
    1 — not a git repository, or git failed
"""

from __future__ import annotations

import argparse
import math
import subprocess
import sys
from pathlib import Path, PurePosixPath

# Up to this many changed production lines, one reviewer covers the change.
SINGLE_REVIEW_MAX = 800
# Once split by module, a reviewer covers about this many lines in depth
# (measured: module slices of 2-4k lines still found the real P0/P1s).
LINES_PER_REVIEWER = 3000
# Past this many reviewers the review is not split further; the repo should
# have been reviewed at an earlier phase boundary instead.
MAX_REVIEWERS = 3

DOC_SUFFIXES = {".md", ".markdown", ".rst", ".adoc", ".txt"}
DOC_DIRS = {"docs", "doc", "documentation"}
DOC_STEMS = {"readme", "changelog", "changes", "agents", "claude", "contributing"}

TEST_DIRS = {
    "test", "tests", "__tests__", "spec", "specs", "testing",
    "androidtest", "unittest", "uitest", "uitests", "e2e",
}
TEST_NAME_PREFIXES = ("test_",)
TEST_NAME_MARKERS = ("_test.", ".test.", ".spec.", "_spec.")

GENERATED_NAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "pipfile.lock", "cargo.lock", "go.sum", "gemfile.lock", "podfile.lock",
    "composer.lock", "dependencies.lock", "uv.lock", "flake.lock",
}
GENERATED_SUFFIXES = (".lock", ".snap", ".min.js", ".min.css", ".map")
GENERATED_DIRS = {"__snapshots__"}


def classify(path: str) -> str:
    """Return 'generated', 'test', 'docs', or 'production' for a repo path."""
    p = PurePosixPath(path)
    name = p.name.lower()
    dirs = {part.lower() for part in p.parts[:-1]}

    if name in GENERATED_NAMES or name.endswith(GENERATED_SUFFIXES):
        return "generated"
    if dirs & GENERATED_DIRS:
        return "generated"

    if (
        dirs & TEST_DIRS
        or name.startswith(TEST_NAME_PREFIXES)
        or any(marker in name for marker in TEST_NAME_MARKERS)
        or _camel_test_stem(p.name)
    ):
        return "test"

    stem = name.split(".", 1)[0]
    suffix = p.suffix.lower()
    if suffix in DOC_SUFFIXES and (dirs & DOC_DIRS or stem in DOC_STEMS):
        return "docs"
    if suffix in {".md", ".markdown", ".rst", ".adoc"}:
        return "docs"
    return "production"


def _camel_test_stem(name: str) -> bool:
    """True for `FooTest.kt` / `FooTests.swift`; not `Test.java` or `latest.c`."""
    stem = name.split(".", 1)[0]
    return any(
        stem.endswith(suffix) and len(stem) > len(suffix)
        for suffix in ("Tests", "Test")
    )


def parse_numstat_z(raw: str) -> list[tuple[int, int, str, bool]]:
    """Parse `git diff --numstat -M -z` into (added, deleted, path, renamed).

    With -z a plain entry is `A\\tD\\tpath\\0`; a rename is `A\\tD\\t\\0old\\0new\\0`.
    Binary files report `-` counts and are taken as zero lines.
    """
    entries: list[tuple[int, int, str, bool]] = []
    tokens = raw.split("\0")
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if not token:
            continue
        fields = token.split("\t", 2)
        if len(fields) != 3:
            continue
        added_s, deleted_s, path = fields
        renamed = False
        if path == "":
            # Rename: the next two tokens are the old and the new path.
            path = tokens[i + 1] if i + 1 < len(tokens) else ""
            i += 2
            renamed = True
        added = int(added_s) if added_s.isdigit() else 0
        deleted = int(deleted_s) if deleted_s.isdigit() else 0
        entries.append((added, deleted, path, renamed))
    return entries


def reviewers_for(production_lines: int) -> tuple[int, bool]:
    """Return (reviewer count, over_cap) for a production line count."""
    if production_lines <= 0:
        return 0, False
    if production_lines <= SINGLE_REVIEW_MAX:
        return 1, False
    wanted = math.ceil(production_lines / LINES_PER_REVIEWER)
    return max(2, min(MAX_REVIEWERS, wanted)), wanted > MAX_REVIEWERS


def module_of(path: str, depth: int) -> str:
    """The directory a path belongs to, cut to `depth` components."""
    parts = PurePosixPath(path).parts[:-1]
    if not parts:
        return "."
    return "/".join(parts[:depth])


def summarize(
    entries: list[tuple[int, int, str, bool]], depth: int = 3
) -> tuple[dict[str, str], list[tuple[str, int]]]:
    """Totals per category, the reviewer count, and production lines per module."""
    totals = {"production": 0, "test": 0, "docs": 0, "generated": 0}
    modules: dict[str, int] = {}
    renamed = pure = 0
    for added, deleted, path, was_renamed in entries:
        lines = added + deleted
        if was_renamed:
            renamed += 1
            if lines == 0:
                pure += 1
        kind = classify(path)
        totals[kind] += lines
        if kind == "production" and lines:
            key = module_of(path, depth)
            modules[key] = modules.get(key, 0) + lines
    count, over_cap = reviewers_for(totals["production"])
    if count == 0 and entries:
        count = 1  # tests or docs only: still one review
    result = {
        "PRODUCTION_LINES": str(totals["production"]),
        "TEST_LINES": str(totals["test"]),
        "DOCS_LINES": str(totals["docs"]),
        "GENERATED_LINES": str(totals["generated"]),
        "RENAMED_FILES": str(renamed),
        "PURE_RENAMES": str(pure),
        "REVIEWERS": str(count),
        "OVER_CAP": "true" if over_cap else "false",
    }
    ordered = sorted(modules.items(), key=lambda item: (-item[1], item[0]))
    return result, ordered


def staged_numstat(repo: Path) -> str:
    """Run git in the repo and return the raw -z numstat of the staged diff."""
    check = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--git-dir"],
        capture_output=True,
        text=True,
        check=False,
    )
    if check.returncode != 0:
        raise RuntimeError(f"not a git repository: {repo}")
    proc = subprocess.run(
        ["git", "-C", str(repo), "diff", "--cached", "-M", "--numstat", "-z"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        first = proc.stderr.strip().splitlines()[:1]
        raise RuntimeError(first[0] if first else "git diff failed")
    return proc.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repo", type=Path)
    parser.add_argument(
        "--depth", type=int, default=3,
        help="path components that name a module (default 3)",
    )
    args = parser.parse_args()
    try:
        raw = staged_numstat(args.repo)
    except RuntimeError as exc:
        print(f"ERROR={exc}")
        return 1
    result, modules = summarize(parse_numstat_z(raw), max(1, args.depth))
    for key, value in result.items():
        print(f"{key}={value}")
    for name, lines in modules:
        print(f"MODULE={name}\t{lines}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
