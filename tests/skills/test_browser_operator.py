"""Tests for the browser-operator skill.

The skill's runtime is JavaScript (Playwright), which pytest cannot import.
Its pure functions are unit-tested in the skill's own ``scripts/lib.test.mjs``
(``node --test``), which this file runs when node is available. The rest of
this file checks the skill's structure and registration invariants.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = REPO_ROOT / "mythril_agent_skills" / "skills" / "browser-operator"
SCRIPTS = SKILL_DIR / "scripts"


class TestSkillStructure:
    """SKILL.md frontmatter and required sections."""

    @pytest.fixture(autouse=True)
    def _skill_md(self) -> None:
        path = SKILL_DIR / "SKILL.md"
        assert path.is_file(), f"missing {path}"
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---"), "SKILL.md must start with YAML frontmatter"
        self.text = text
        self.frontmatter = text.split("---", 2)[1]

    def test_frontmatter_fields(self) -> None:
        assert "name: browser-operator" in self.frontmatter
        assert "license: Apache-2.0" in self.frontmatter
        assert "description:" in self.frontmatter

    def test_attach_instructions_name_the_settings_page(self) -> None:
        assert "chrome://inspect/#remote-debugging" in self.frontmatter
        assert "chrome://inspect/#remote-debugging" in self.text
        assert "start --attach" in self.text
        assert "start --launch" in self.text

    def test_commands_use_single_word_variable(self) -> None:
        # zsh does not word-split "$B"; every call must be `node $B …`.
        assert 'B="node' not in self.text
        assert "node $B " in self.text

    def test_testing_reference_linked_and_present(self) -> None:
        assert "references/testing.md" in self.text
        testing = (SKILL_DIR / "references" / "testing.md").read_text(encoding="utf-8")
        for section in ("Test loop", "### Desktop", "### Mobile", "### Canvas", "Report format"):
            assert section in testing


class TestSkillScripts:
    """Scripts and examples."""

    def test_scripts_exist(self) -> None:
        for name in ("browser.mjs", "daemon.mjs", "lib.mjs", "lib.test.mjs"):
            assert (SCRIPTS / name).is_file(), name

    def test_no_setup_sh(self) -> None:
        # Setup is `browser.mjs setup` (cross-platform), not a bash script.
        assert not (SCRIPTS / "setup.sh").exists()

    def test_every_documented_command_is_known_to_the_cli(self) -> None:
        lib = (SCRIPTS / "lib.mjs").read_text(encoding="utf-8")
        skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        documented = set(re.findall(r"node \$B ([a-z-]+)", skill))
        for command in documented:
            assert f'  {command}: {{' in lib or f'  "{command}": {{' in lib, command

    def test_playwright_loaded_from_skill_cache(self) -> None:
        lib = (SCRIPTS / "lib.mjs").read_text(encoding="utf-8")
        assert 'join(skillCacheDir(opts), "runtime")' in lib
        assert 'SKILL_NAME = "browser-operator"' in lib

    def test_examples_are_run_scripts(self) -> None:
        for name in ("canvas-swipe.mjs", "mobile-tap.mjs"):
            text = (SKILL_DIR / "examples" / name).read_text(encoding="utf-8")
            assert "export default async function" in text, name

    @pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
    def test_lib_test_mjs_passes(self) -> None:
        proc = subprocess.run(
            ["node", "--test", "lib.test.mjs"],
            cwd=SCRIPTS,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr

    @pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
    def test_scripts_parse(self) -> None:
        for name in ("browser.mjs", "daemon.mjs", "lib.mjs"):
            proc = subprocess.run(
                ["node", "--check", str(SCRIPTS / name)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            assert proc.returncode == 0, name + proc.stderr

    @pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
    def test_cli_rejects_unknown_flags_without_a_session(self, tmp_path: Path) -> None:
        env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path), "LOCALAPPDATA": str(tmp_path)}
        proc = subprocess.run(
            ["node", str(SCRIPTS / "browser.mjs"), "click", "--bogus"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env=env,
        )
        assert proc.returncode == 2, proc.stderr
        assert "Unknown flag --bogus" in proc.stderr


class TestMarketplaceRegistration:
    """Plugin wrapper symlink and marketplace entry."""

    def test_plugin_wrapper_symlink_resolves_to_skill(self) -> None:
        link = REPO_ROOT / "plugins" / "browser-operator" / "skills" / "browser-operator"
        assert link.is_symlink(), f"missing symlink {link}"
        assert link.resolve() == SKILL_DIR.resolve()

    def test_canonical_marketplace_has_entry(self) -> None:
        catalog = json.loads(
            (REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
        )
        names = [p["name"] for p in catalog["plugins"]]
        assert "web-tester" not in names
        entries = [p for p in catalog["plugins"] if p["name"] == "browser-operator"]
        assert len(entries) == 1
        assert entries[0]["source"] == "./plugins/browser-operator"
        assert entries[0]["strict"] is False
