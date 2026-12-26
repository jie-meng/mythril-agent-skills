"""Tests for the shared graphify_check.py: only a real graph counts."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent
          / "mythril_agent_skills/shared/graphify/graphify_check.py")


def _check(repo: Path) -> tuple[int, str]:
    result = subprocess.run([sys.executable, str(SCRIPT), str(repo)],
                            capture_output=True, text=True)
    return result.returncode, result.stdout.strip()


def test_graph_json_exists(tmp_path):
    (tmp_path / "graphify-out").mkdir()
    (tmp_path / "graphify-out/graph.json").write_text("{}")
    assert _check(tmp_path) == (0, "EXISTS")


def test_output_directory_without_graph(tmp_path):
    (tmp_path / "graphify-out/cache").mkdir(parents=True)
    assert _check(tmp_path) == (1, "NOT_FOUND")


def test_no_output_directory(tmp_path):
    assert _check(tmp_path) == (1, "NOT_FOUND")
