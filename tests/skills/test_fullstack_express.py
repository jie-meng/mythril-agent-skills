"""Tests for fullstack-express skill scripts and templates.

The record template is what the agent copies; the bundled record_lint.py
is what gates it. These tests keep the two in step: a record written
straight from either language's template must carry every section the
linter requires, so the only remaining work is replacing placeholders.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SKILL_DIR = (
    Path(__file__).resolve().parents[2]
    / "mythril_agent_skills"
    / "skills"
    / "fullstack-express"
)


def _template_record(lang: str) -> str:
    """Return the ````markdown record skeleton from the template file."""
    text = (SKILL_DIR / "references" / f"template-record.{lang}.md").read_text(
        encoding="utf-8"
    )
    match = re.search(r"^````markdown\n(.*?)^````$", text, re.MULTILINE | re.DOTALL)
    assert match, f"template-record.{lang}.md has no ````markdown block"
    return match.group(1)


class TestTemplateMatchesLinter:
    """The template skeleton passes the gate up to its placeholders."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from record_lint import lint_record

        self.lint = lint_record

    @pytest.mark.parametrize("lang", ["en", "zh"])
    def test_plan_stage_has_every_required_section(self, lang: str):
        findings = self.lint(_template_record(lang), "plan").findings
        errors = [f.message for f in findings if f.level == "ERROR"]
        assert errors == []

    @pytest.mark.parametrize("lang", ["en", "zh"])
    def test_unfilled_template_is_flagged(self, lang: str):
        findings = self.lint(_template_record(lang), "plan").findings
        assert any("template placeholder" in f.message for f in findings)

    @pytest.mark.parametrize("lang", ["en", "zh"])
    def test_template_starts_pending_acceptance(self, lang: str):
        assert self.lint(_template_record(lang), "done").acceptance == "pending"

    @pytest.mark.parametrize("lang", ["en", "zh"])
    def test_template_diagram_passes_mermaid_lint(self, lang: str):
        from mermaid_lint import extract_mermaid_blocks, lint_block

        blocks = extract_mermaid_blocks(_template_record(lang))
        assert len(blocks) == 1
        assert lint_block(blocks[0], f"template-record.{lang}.md") == []


class TestSkillFileReferences:
    """Every script and reference SKILL.md tells the agent to use exists."""

    def test_named_scripts_are_bundled(self):
        text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        for script in set(re.findall(r"SKILL_PATH/scripts/([\w.]+\.py)", text)):
            assert (SKILL_DIR / "scripts" / script).is_file(), script

    def test_named_references_exist(self):
        text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        for name in set(re.findall(r"references/([\w.<>-]+\.md)", text)):
            for lang in ("en", "zh"):
                path = SKILL_DIR / "references" / name.replace("<lang>", lang)
                assert path.is_file(), path


class TestKindDetection:
    """Archive routes on the bundled detector; pin its contract here too."""

    def test_record_only_directory_is_express(self, tmp_path: Path):
        from record_lint import work_kind

        (tmp_path / "record.md").write_text("# x\n", encoding="utf-8")
        assert work_kind(tmp_path) == "express"
