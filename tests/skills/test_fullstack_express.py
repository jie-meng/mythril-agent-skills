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
    def test_template_finding_states_an_outcome_the_linter_reads(self, lang: str):
        from record_lint import FIXED_RE, parse_findings, review_rounds

        (review_round,) = review_rounds(_template_record(lang))
        ((severity, finding),) = parse_findings(review_round)
        assert severity == "1"
        assert FIXED_RE.search(finding)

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


# --- git_preflight.py (shared; bundled into every skill that branches or ---
# --- commits in a fullstack workspace) -------------------------------------


class TestParsePorcelain:
    """Tests for git_preflight.parse_porcelain."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from git_preflight import parse_porcelain

        self.func = parse_porcelain

    def test_clean(self):
        assert self.func("") == (0, 0, 0, 0, [])

    def test_counts_each_kind(self):
        text = "M  a.py\n M b.py\nMM c.py\n?? d.txt\nUU e.py\n"
        staged, unstaged, untracked, conflicted, paths = self.func(text)
        assert (staged, unstaged, untracked, conflicted) == (2, 2, 1, 1)
        assert paths == ["a.py", "b.py", "c.py", "d.txt", "e.py"]

    def test_rename_reports_new_path(self):
        assert self.func("R  old.py -> new.py\n")[4] == ["new.py"]


class TestDefaultBranchParsing:
    """Tests for git_preflight remote-head parsing and the name guess."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import git_preflight

        self.mod = git_preflight

    def test_symbolic_ref_short(self):
        assert self.mod.parse_remote_head("origin/dev\n", "origin") == "dev"

    def test_symbolic_ref_full(self):
        assert self.mod.parse_remote_head("refs/remotes/origin/main", "origin") == "main"

    def test_symbolic_ref_other_remote(self):
        assert self.mod.parse_remote_head("upstream/main", "origin") == ""

    def test_remote_show(self):
        text = "* remote origin\n  Fetch URL: x\n  HEAD branch: develop\n"
        assert self.mod.parse_remote_show(text) == "develop"

    def test_remote_show_unknown(self):
        assert self.mod.parse_remote_show("  HEAD branch: (unknown)\n") == ""

    def test_guess_prefers_main_over_dev(self):
        assert self.mod.guess_default(["dev", "feat/x", "main"]) == "main"

    def test_guess_none(self):
        assert self.mod.guess_default(["feat/x"]) == ""

    def test_ahead_behind(self):
        assert self.mod.parse_ahead_behind("2\t5\n") == (2, 5)
        assert self.mod.parse_ahead_behind("") == (0, 0)


class TestDetectInProgress:
    """Tests for git_preflight.detect_in_progress."""

    def test_none(self, tmp_path):
        from git_preflight import detect_in_progress

        assert detect_in_progress(tmp_path) == "none"

    def test_rebase(self, tmp_path):
        from git_preflight import detect_in_progress

        (tmp_path / "rebase-merge").mkdir()
        assert detect_in_progress(tmp_path) == "rebase"

    def test_merge(self, tmp_path):
        from git_preflight import detect_in_progress

        (tmp_path / "MERGE_HEAD").write_text("abc")
        assert detect_in_progress(tmp_path) == "merge"


class TestPreflightVerdict:
    """Tests for git_preflight.compute_issues / compute_verdict / should_pull."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import git_preflight

        self.mod = git_preflight

    def _state(self, **kw):
        base = dict(
            default_branch="main",
            default_source="origin_head",
            current_branch="main",
            upstream="origin/main",
            fetch="ok",
        )
        base.update(kw)
        return self.mod.RepoState(**base)

    def _verdict(self, state):
        issues = self.mod.compute_issues(state)
        return issues, self.mod.compute_verdict(issues)

    def test_clean_on_default_is_ready(self):
        assert self._verdict(self._state()) == ([], "READY")

    def test_dirty_asks(self):
        assert self._verdict(self._state(unstaged=1)) == (["dirty"], "ASK")

    def test_off_default_asks(self):
        issues, verdict = self._verdict(self._state(current_branch="feat/x"))
        assert issues == ["not_on_default"] and verdict == "ASK"

    def test_on_target_is_ready_even_dirty(self):
        state = self._state(current_branch="fix/x", target="fix/x", unstaged=2)
        assert self._verdict(state) == ([], "READY")

    def test_docs_mode_ignores_dirty(self):
        assert self._verdict(self._state(untracked=3, docs=True)) == ([], "READY")

    def test_docs_mode_still_flags_off_default(self):
        state = self._state(current_branch="tmp", docs=True)
        assert self._verdict(state)[0] == ["not_on_default"]

    def test_guessed_default_asks(self):
        assert self._verdict(self._state(default_source="guess"))[0] == [
            "default_guessed"
        ]

    def test_blockers_win(self):
        state = self._state(in_progress="rebase", unstaged=1, current_branch="x")
        assert self._verdict(state) == (["blocked:rebase"], "BLOCKED")

    def test_detached_blocks(self):
        assert self._verdict(self._state(current_branch=""))[1] == "BLOCKED"

    def test_conflicts_block(self):
        assert self._verdict(self._state(conflicted=1))[0] == ["blocked:conflicts"]

    def test_diverged_asks(self):
        assert self._verdict(self._state(pull="diverged"))[0] == ["diverged"]

    def test_should_pull_when_behind(self):
        assert self.mod.should_pull(self._state(behind=3)) == "pull"

    def test_should_pull_up_to_date(self):
        assert self.mod.should_pull(self._state()) == "up_to_date"

    def test_should_pull_diverged(self):
        assert self.mod.should_pull(self._state(behind=1, ahead=1)) == "diverged"

    def test_should_pull_skips_dirty_code_repo(self):
        assert self.mod.should_pull(self._state(behind=1, unstaged=1)) == "skipped"

    def test_should_pull_docs_repo_dirty_ok(self):
        state = self._state(behind=1, untracked=1, docs=True)
        assert self.mod.should_pull(state) == "pull"

    def test_should_pull_skips_off_default(self):
        state = self._state(behind=1, current_branch="feat/x")
        assert self.mod.should_pull(state) == "skipped"

    def test_should_pull_skips_failed_fetch(self):
        assert self.mod.should_pull(self._state(behind=1, fetch="failed")) == "skipped"
