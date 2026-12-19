"""Shared fixtures for skill script tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SKILLS_DIR = Path(__file__).resolve().parent.parent / "mythril_agent_skills" / "skills"


def _add_scripts_to_path(skill_name: str) -> Path:
    """Add a skill's scripts/ directory to sys.path and return it."""
    scripts_dir = SKILLS_DIR / skill_name / "scripts"
    path_str = str(scripts_dir)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)
    return scripts_dir


@pytest.fixture(scope="session", autouse=True)
def _setup_skill_paths() -> None:
    """Add all skill script directories to sys.path once per session."""
    for skill_dir in SKILLS_DIR.iterdir():
        scripts_dir = skill_dir / "scripts"
        if scripts_dir.is_dir():
            _add_scripts_to_path(skill_dir.name)


@pytest.fixture(autouse=True)
def _isolated_secrets_store(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep fullstack-init's per-user secrets store out of the real home.

    `bootstrap_workspace` creates a store under the user data directory;
    `MYTHRIL_SECRETS_HOME` points it at a fresh temporary directory instead.
    """
    monkeypatch.setenv(
        "MYTHRIL_SECRETS_HOME", str(tmp_path_factory.mktemp("secrets-home"))
    )


@pytest.fixture(autouse=True)
def _no_shell_config_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep credential skills from loading real tokens out of the user's rc files.

    `env_loader.ensure_env` would otherwise run the developer's own shell
    config whenever a test clears a token, and find the real one.
    """
    monkeypatch.setenv("MYTHRIL_SKILLS_NO_SHELL_ENV", "1")
