#!/usr/bin/env python3
"""Check whether a repo has a usable graph: `graphify-out/graph.json`.

This uses `pathlib.Path.is_file()`, which is immune to `.gitignore` filtering.
Some AI coding tools' Glob/file-search tools silently skip `.gitignore`-ignored
paths, so a direct filesystem check is the only reliable way to detect
the graph. An output directory without `graph.json` (an interrupted build, a
leftover cache) counts as no graph.

Usage: python3 graphify_check.py <repo-path>
Exit codes:
  0 — graphify-out/graph.json exists at the given path
  1 — it does NOT exist at the given path
  2 — usage error
"""

import sys
from pathlib import Path


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: graphify_check.py <repo-path>", file=sys.stderr)
        sys.exit(2)

    graph = Path(sys.argv[1]) / "graphify-out" / "graph.json"

    if graph.is_file():
        print("EXISTS")
        sys.exit(0)
    else:
        print("NOT_FOUND")
        sys.exit(1)


if __name__ == "__main__":
    main()
