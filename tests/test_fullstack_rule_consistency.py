"""Cross-file consistency of the fullstack family's routing rules.

The express conditions (a light change, in one repo or several, with one
record.md) and the tier conditions (size and risk) are stated in several
places — the canonical source plus short summaries in other skills and in
the generated workspace AGENTS.md. Prose duplication drifts silently; these
tests pin the load-bearing terms so a change made in one place and forgotten
in another fails the suite instead of reaching a workspace.
"""

from __future__ import annotations

from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parent.parent / "mythril_agent_skills" / "skills"

EXPRESS_TERMS = ("root cause", "one repo", "contract", "schema", "small")
EXPRESS_CANONICAL = "fullstack-express/SKILL.md"


def _read(relative: str) -> str:
    return (SKILLS / relative).read_text(encoding="utf-8").lower()


def _workspace_agents_md() -> str:
    from workspace_init import generate_agents_md

    return generate_agents_md("proj", "| t |", "docs").lower()


class TestExpressConditions:
    """Every place that routes to express names all of its conditions."""

    @pytest.mark.parametrize(
        "relative",
        [
            EXPRESS_CANONICAL,
            "fullstack-apply/SKILL.md",
            "fullstack-propose/SKILL.md",
            "fullstack-explore/SKILL.md",
        ],
    )
    def test_skill_files_name_every_condition(self, relative: str):
        text = _read(relative)
        missing = [term for term in EXPRESS_TERMS if term not in text]
        assert not missing, f"{relative} omits express terms: {missing}"

    def test_workspace_agents_md_names_every_condition(self):
        text = _workspace_agents_md()
        missing = [term for term in EXPRESS_TERMS if term not in text]
        assert not missing, f"workspace AGENTS.md omits express terms: {missing}"

    def test_repo_count_is_not_an_express_condition(self):
        """Generated workspace docs must not reintroduce a one-repo limit."""
        from workspace_init import (
            _generate_readme_en,
            _generate_readme_zh,
            generate_docs_agents_md,
        )

        assert "number of repos is not a condition" in _read(EXPRESS_CANONICAL)
        generated = {
            "workspace AGENTS.md": _workspace_agents_md(),
            "README (en)": _generate_readme_en("proj", "docs").lower(),
            "docs AGENTS.md": generate_docs_agents_md("docs").lower(),
        }
        for name, text in generated.items():
            assert "one repo or several" in text, name
            assert "one-repo" not in text, name
            assert "; one repo;" not in text, name
        zh = _generate_readme_zh("proj", "docs")
        assert "单仓多仓都行" in zh
        assert "只涉及一个仓库" not in zh

    def test_active_owner_blocks_express_everywhere(self):
        for relative in (EXPRESS_CANONICAL, "fullstack-propose/SKILL.md"):
            assert "active work item" in _read(relative), relative
        assert "active work item owns" in _workspace_agents_md()

    def test_summaries_point_at_the_canonical_source(self):
        for relative in (
            "fullstack-propose/SKILL.md",
            "fullstack-apply/SKILL.md",
            "fullstack-explore/SKILL.md",
        ):
            assert "fullstack-express" in _read(relative), relative
        assert "when express applies" in _read(EXPRESS_CANONICAL)

    def test_no_skill_routes_to_the_retired_quick_fix(self):
        assert not (SKILLS / "fullstack-apply/references/quick-fix.md").exists()
        for skill_md in sorted(SKILLS.glob("fullstack-*/SKILL.md")):
            assert "quick-fix.md" not in skill_md.read_text(encoding="utf-8"), skill_md
        assert "quick fix (" not in _workspace_agents_md()


class TestExpressLifecycle:
    """Express waits for the user's acceptance; archive enforces it."""

    def test_express_never_archives(self):
        text = _read(EXPRESS_CANONICAL)
        assert "never archive" in text
        assert "never write `accepted` without the user's words" in text

    def test_traceless_is_the_users_choice_and_record_is_recommended(self):
        text = _read(EXPRESS_CANONICAL)
        recommended = "keep a record, review it before coding (recommended)"
        assert recommended in text
        assert "keep a record and go straight through" in text
        assert "fix without a record" in text
        assert "never pick \"without a record\" on your own" in text
        assert (
            text.index(recommended)
            < text.index("keep a record and go straight through")
            < text.index("fix without a record")
        )

    def test_review_mode_stops_with_the_record_path(self):
        text = _read(EXPRESS_CANONICAL)
        assert "step 4b — plan review stop" in text
        assert "absolute local file path" in text
        assert "open decisions always stop the run" in text

    def test_workspace_agents_md_offers_the_traceless_fix(self):
        text = _workspace_agents_md()
        assert "traceless fix" in text and "record recommended" in text

    def test_archive_routes_by_kind_and_gates_acceptance(self):
        text = _read("fullstack-archive/SKILL.md")
        assert "record_lint.py --kind" in text
        assert "acceptance=accepted" in text
        assert "never your inference" in text

    def test_archive_and_express_bundle_the_same_detector(self):
        for skill in ("fullstack-archive", "fullstack-express"):
            assert (SKILLS / skill / "scripts" / "record_lint.py").is_file(), skill

    def test_propose_folds_an_escalated_record(self):
        text = _read("fullstack-propose/SKILL.md")
        assert "git rm record.md" in text


class TestTierConditions:
    """Propose decides size and risk, apply re-checks them — same conditions."""

    BOTH = ("fullstack-propose/SKILL.md", "fullstack-apply/SKILL.md")

    def _when(self, relative: str, part: str) -> str:
        """Return the `When` cell of one row of the size or risk table."""
        row = next(
            line
            for line in _read(relative).splitlines()
            if line.startswith(f"| **{part}** |")
        )
        return row.split("|")[2].strip()

    @pytest.mark.parametrize("part", ["small", "large", "high", "low"])
    def test_both_skills_state_the_same_condition(self, part: str):
        propose, apply = (self._when(relative, part) for relative in self.BOTH)
        assert propose == apply

    def test_high_risk_names_every_condition(self):
        when = self._when(self.BOTH[0], "high")
        for term in (
            "cross-repo contract",
            "persisted-data",
            "schema",
            "migration",
            "external api",
            "auth",
            "security",
            "architectural refactor",
            "spike",
        ):
            assert term in when, term

    @pytest.mark.parametrize("relative", BOTH)
    def test_older_items_keep_their_meaning(self, relative: str):
        """Items planned before the split say `lean` or `full`."""
        text = " ".join(_read(relative).split())
        assert "`lean` means small and low risk" in text
        assert "`full` means large and high risk" in text

    def test_propose_never_lowers_the_tier_for_speed(self):
        text = _read("fullstack-propose/SKILL.md")
        assert "never lower the tier to answer a wish for speed" in text
        assert "that choice is theirs, never your\nrecommendation" in text


class TestStatusHasOnePlace:
    """`plan.md` §Summary is the status; the retired records stay retired."""

    RETIRED = ("document sync", "文档同步", "status overview", "状态速览")
    WRITERS = [
        "fullstack-propose/SKILL.md",
        "fullstack-apply/SKILL.md",
        "fullstack-apply/references/developer-loop.md",
        "fullstack-apply/references/follow-up.md",
        "fullstack-apply/references/cross-repo-review.md",
        "fullstack-init/agents/planner.md",
        "fullstack-init/agents/plan-reviewer.md",
        "fullstack-init/agents/developer.md",
        "fullstack-init/agents/code-reviewer.md",
        *(
            f"fullstack-apply/references/template-{part}.{lang}.md"
            for part in ("plan", "progress", "analysis", "review")
            for lang in ("en", "zh")
        ),
    ]

    @pytest.mark.parametrize("relative", WRITERS)
    def test_no_writer_is_asked_for_a_retired_record(self, relative: str):
        text = _read(relative)
        assert not [term for term in self.RETIRED if term in text]

    def test_workspace_agents_md_names_the_one_place(self):
        text = _workspace_agents_md()
        assert not [term for term in self.RETIRED if term in text]
        assert "`plan.md` §summary — the only place its status is written" in text


class TestContextBudgetRules:
    """Round 4 rules that keep agent contexts short; pinned against drift."""

    def test_apply_sends_fix_rounds_to_a_fresh_developer(self):
        text = _read("fullstack-apply/references/developer-loop.md")
        assert "fix rounds go to a fresh developer" in text
        assert "one developer per phase" in text
        assert "back to that repo's developer" not in text
        assert "fix rounds go to\na fresh developer" in _read(
            "fullstack-apply/SKILL.md"
        )

    def test_apply_skill_points_at_the_developer_loop(self):
        assert "references/developer-loop.md" in _read("fullstack-apply/SKILL.md")

    def test_developer_reads_its_brief_and_uses_real_paths(self):
        text = _read("fullstack-init/agents/developer.md")
        assert "read your brief, not the whole plan" in text
        assert "evidence tests use the real path" in text
        assert "differential check" in text

    def test_code_reviewer_rejects_mocked_evidence(self):
        text = _read("fullstack-init/agents/code-reviewer.md")
        assert "does not prove the criterion" in text

    @pytest.mark.parametrize("lang", ["en", "zh"])
    def test_analysis_template_has_no_risk_table(self, lang: str):
        text = _read(f"fullstack-propose/references/template-analysis.{lang}.md")
        assert "## risks & mitigations" not in text
        assert "## 风险与应对" not in text


class TestReviewSplit:
    """High risk alone never splits a repo's review; its size does."""

    @pytest.mark.parametrize(
        "relative",
        [
            "fullstack-apply/SKILL.md",
            "fullstack-propose/SKILL.md",
            "fullstack-init/agents/planner.md",
        ],
    )
    def test_high_risk_phase_is_tied_to_the_size_limit(self, relative: str):
        text = " ".join(_read(relative).split())
        assert "about 800 changed production lines" in text
        assert "reviewed on its own" not in text
        assert "committed on its own" not in text

    def test_split_slices_production_modules_only(self):
        apply = " ".join(_read("fullstack-apply/SKILL.md").split())
        assert "review_size.py" in apply
        assert "never give docs, manifests, or \"compliance\" a reviewer" in apply
        assert "phases are reviewed together, not one by one." in apply
        reviewer = " ".join(_read("fullstack-init/agents/code-reviewer.md").split())
        assert "no reviewer owns docs alone" in reviewer
        loop = " ".join(_read("fullstack-apply/references/developer-loop.md").split())
        assert "review_size.py" in loop

    def test_repo_docs_carry_no_progress(self):
        apply = " ".join(_read("fullstack-apply/SKILL.md").split())
        assert "never this work item's progress" in apply
        reviewer = " ".join(_read("fullstack-init/agents/code-reviewer.md").split())
        assert "phase or task status — that belongs in `progress.md`" in reviewer

    def test_no_progress_entry_before_the_review(self):
        text = " ".join(_read("fullstack-apply/references/developer-loop.md").split())
        assert "gets no `progress.md` entry of its own" in text


class TestRound8Rules:
    """Rules added after the first day of real use; pinned against drift."""

    def test_copied_defect_keeps_its_severity(self):
        text = " ".join(_read("fullstack-init/agents/code-reviewer.md").split())
        assert "never lowers a severity" in text
        assert "can happen twice is data corruption" in text

    def test_express_hands_a_long_session_over(self):
        text = " ".join(_read("fullstack-express/SKILL.md").split())
        assert "a long session hands over here" in text
        # The fresh session must not ask for the approval it was given.
        assert "unless the request itself approves it" in text

    @pytest.mark.parametrize(
        ("lang", "field"), [("en", "outside the repos"), ("zh", "仓库外改动")]
    )
    def test_record_has_a_place_for_changes_outside_the_repos(
        self, lang: str, field: str
    ):
        template = _read(f"fullstack-express/references/template-record.{lang}.md")
        assert f"**{field}**" in template
        assert "outside the repos" in _read("fullstack-express/SKILL.md")
        assert "outside the repos" in _read("fullstack-apply/SKILL.md")


class TestApplyFinalizeOrder:
    """Nothing leaves the machine — push or PR — before the finalize gates."""

    def test_finalize_gates_precede_pull_requests(self):
        text = _read("fullstack-apply/SKILL.md")
        gates = text.index("## step 6 — finalize the documents")
        prs = text.index("## step 7 — push, pull requests, report")
        assert gates < prs
        assert "plan_lint.py" in text[gates:prs]
        assert "pr-creation.md" in text[prs:]
        assert "pr-creation.md" not in text[gates:prs]

    def test_generic_fix_triggers_are_scoped_to_a_workspace(self):
        text = _read(EXPRESS_CANONICAL)
        description = text.split("---")[1]
        assert "inside a fullstack" in description
        assert description.index("inside a fullstack") < description.index(
            "fix this"
        )

    def test_apply_no_longer_claims_generic_fix_triggers(self):
        description = _read("fullstack-apply/SKILL.md").split("---")[1]
        assert '"fix this"' not in description
        assert "fullstack-express" in description
