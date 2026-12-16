"""Tests for the shared work-tracking document linter (plan_lint.py).

Covers Success-Criteria ↔ Evidence-row reconciliation, plan-review closure
and round numbering, task-id references (review→plan and plan→task-list),
placeholder detection, the Code Map reverse index, the freshness of the
summary's status line, sections only older items carry, and the CLI
contract (lint mode and `--find` lookup mode) used by the fullstack
skills.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mythril_agent_skills.shared.plan import plan_lint
from mythril_agent_skills.shared.plan.plan_lint import (
    compare_code_map,
    detect_verdict,
    discover_docs_dir,
    find_in_docs_dir,
    find_placeholders,
    format_findings,
    lint_work_dir,
    match_code_map_row,
    normalize_path,
    parse_code_map_rows,
    parse_coverage_rows,
    parse_evidence_rows,
    parse_findings,
    parse_numstat,
    parse_plan_review_rounds,
    parse_req_ids,
    parse_sc_ids,
    parse_task_ids,
    repo_names,
)


def _work_dir(tmp_path: Path, plan: str = "", review: str = "", analysis: str = ""):
    """Write a work directory with the given document contents."""
    if plan:
        (tmp_path / "plan.md").write_text(plan, encoding="utf-8")
    if review:
        (tmp_path / "review.md").write_text(review, encoding="utf-8")
    if analysis:
        (tmp_path / "analysis.md").write_text(analysis, encoding="utf-8")
    return tmp_path


SUMMARY_BLOCK = """## 摘要（给人读的——全工作项唯一允许原地更新的章节）

**一句话**：给 demo 工作项一个可以核验的最小骨架。
**状态**：第 1 轮方案审查 PASS，规划完成。
**需要你决策的事**：无
**没解决的事**：无
**读哪里**：问题细节→analysis.md；怎么实施→本文件正文；审查与证据→review.md

"""

CODE_MAP_BLOCK = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|------|------|------|---------|
| api | `src/preferences/dark_mode.py` | `ThemePreference` | 新增偏好接口 |

"""

PLAN_OK = f"""# Plan: demo

{SUMMARY_BLOCK}## 成功标准

- [ ] SC1 works
- [ ] SC2 also works

{CODE_MAP_BLOCK}## 实现计划

- [ ] T1 do the thing
"""

PLAN_NO_SUMMARY = PLAN_OK.replace(SUMMARY_BLOCK, "")

REVIEW_OK = """# 审查：demo

## 证据核验

| 成功标准 | 结果 | 证据 |
|---------|------|------|
| SC1 | 待核验 | |
| SC2 | 待核验 | |

## 方案审查 — 第 1 轮 — 2026-09-21

机械门禁：Mermaid **PASS**

### 判定

PASS — no blocking findings.
"""

ANALYSIS_REQS = """# 分析：demo

## 需求原文

- **REQ1**「跟周围的人聊聊天。」（用户原话，未指定话题）
- **REQ2**「你和周围的人聊聊这个问题呗」要先聊刚才那件事

## 根因

正文。
"""

REVIEW_COV = """# 审查：demo

## 证据核验

| 成功标准 | 结果 | 证据 |
|---------|------|------|
| SC1 | 待核验 | |
| SC2 | 待核验 | |

## 方案审查 — 第 1 轮 — 2026-09-21

### 需求覆盖

| 需求 | 标准 | 状态 |
|---|---|---|
| REQ1 | SC1 | 覆盖 |
| REQ2 | SC2 | 覆盖 |

### 判定

PASS — 无阻塞问题。
"""

# A coverage matrix that names requirements in prose instead of by id —
# the shape every work item wrote before requirements got an id namespace.
REVIEW_COV_NOREQ = REVIEW_COV.replace("| REQ1 |", "| 聊天指令 |").replace(
    "| REQ2 |", "| 回指场景 |"
)


def _review_with_findings(p0: int = 0, p1: int = 0, p2: int = 0) -> str:
    """REVIEW_OK's round 1 carrying the given number of severity bullets."""
    bullets = "\n".join(
        f"- [P{level}] finding {index}"
        for level, count in (("0", p0), ("1", p1), ("2", p2))
        for index in range(count)
    )
    return REVIEW_OK.replace(
        "机械门禁：Mermaid **PASS**",
        f"### 问题清单\n\n{bullets}\n\n机械门禁：Mermaid **PASS**"
        if bullets
        else "机械门禁：Mermaid **PASS**",
    )


def _errors(findings) -> list[str]:
    return [f.message for f in findings if f.level == "ERROR"]


def _warnings(findings) -> list[str]:
    return [f.message for f in findings if f.level == "WARN"]


class TestParseIds:
    def test_sc_ids(self):
        assert parse_sc_ids("SC1 SC10 and SC4a, but not SUPERSC2") == {
            "SC1",
            "SC10",
            "SC4a",
        }

    def test_task_ids(self):
        assert parse_task_ids("T0, T3b and T14 — not TODO") == {"T0", "T3b", "T14"}

    def test_req_ids(self):
        assert parse_req_ids("REQ1 REQ12 but not REQUEST2") == {"REQ1", "REQ12"}

    def test_severity_bullets(self):
        from mythril_agent_skills.shared.plan.plan_lint import count_severities

        body = (
            "- [P0] block\n- [P1] a\n- [P1] b\n* [P2] c\n"
            "- plain bullet, no severity\n"
        )
        assert count_severities(body) == {"0": 1, "1": 2, "2": 1}


class TestParseEvidenceRows:
    def test_reads_table_rows_only(self):
        text = (
            "## 证据核验\n\n"
            "| 成功标准 | 结果 | 证据 |\n"
            "|---------|------|------|\n"
            "| SC1 | 通过 | x |\n"
            "| SC2 | 待核验 | |\n"
        )
        assert parse_evidence_rows(text) == {"SC1", "SC2"}

    def test_prose_mention_does_not_count_as_row(self):
        text = "## 证据核验\n\nSC3 is discussed in prose but has no row.\n"
        assert parse_evidence_rows(text) == set()

    def test_english_heading(self):
        text = "## Evidence\n\n| Criterion | Result |\n|---|---|\n| SC7 | Pass |\n"
        assert parse_evidence_rows(text) == {"SC7"}

    def test_missing_section_returns_none(self):
        assert parse_evidence_rows("# 审查：demo\n\nno table here\n") is None


class TestParseCoverageRows:
    def test_reads_matrix_rows_across_rounds(self):
        text = (
            "## Plan Review - Round 1 - 2026-09-21\n"
            "### Requirements Coverage\n"
            "| Requirement | Criterion | Status |\n"
            "|---|---|---|\n"
            "| REQ1 | SC1 | OK |\n"
            "| REQ2 | SC2 | OK |\n"
            "### Verdict\n"
            "PASS\n"
            "## Plan Review - Round 2 - 2026-09-22\n"
            "### Requirements Coverage\n"
            "| Requirement | Criterion | Status |\n"
            "|---|---|---|\n"
            "| REQ3 | SC3 | OK |\n"
            "### Verdict\n"
            "PASS\n"
        )
        assert parse_coverage_rows(text) == {"REQ1", "REQ2", "REQ3"}

    def test_prose_mention_does_not_count_as_row(self):
        text = (
            "## Plan Review - Round 1 - 2026-09-21\n"
            "### Requirements Coverage\n"
            "REQ1 is discussed in prose but has no row.\n"
        )
        assert parse_coverage_rows(text) == set()

    def test_missing_matrix_returns_none(self):
        assert parse_coverage_rows("# 审查：demo\n\nno matrix here\n") is None


class TestDetectVerdict:
    def test_verdict_heading_wins_over_gate_results(self):
        # A real pattern: the section reports "Mermaid PASS" before its
        # verdict. Reading the last token would call this a PASS.
        body = (
            "机械门禁：Mermaid **PASS**、DAG PASS\n\n"
            "### 判定：NEEDS_FIXES\n\n| 级别 | 问题 |\n|---|---|\n"
        )
        assert detect_verdict(body) == "NEEDS_FIXES"

    def test_english_verdict_heading(self):
        body = "### Verdict\n\nPASS_WITH_RISKS — see risks below.\n"
        assert detect_verdict(body) == "PASS_WITH_RISKS"

    def test_falls_back_to_last_token(self):
        assert detect_verdict("Round 1: NEEDS_FIXES ... later PASS") == "PASS"

    def test_no_token(self):
        assert detect_verdict("nothing to see here") is None


class TestParsePlanReviewRounds:
    def test_english_and_chinese_headings(self):
        text = (
            "## Plan Review — Round 1 — 2026-01-01\n\n### Verdict\nNEEDS_FIXES\n\n"
            "## 方案审查 — 第 2 轮 — 2026-01-02\n\n### 结论\nPASS\n"
        )
        rounds = parse_plan_review_rounds(text)
        assert [r.number for r in rounds] == [1, 2]
        assert [r.verdict for r in rounds] == ["NEEDS_FIXES", "PASS"]

    def test_ignores_unrelated_sections(self):
        text = "## 证据核验\n\n| SC1 |\n\n## 设计复核\n\nNEEDS_FIXES-ish\n"
        assert parse_plan_review_rounds(text) == []


class TestFindPlaceholders:
    def test_finds_placeholder_lines(self):
        text = "| D7 | strategy | **待确认** |\n"
        assert len(find_placeholders(text)) == 1

    def test_skips_heading_naming_the_section(self):
        assert find_placeholders("## 风险 / 待确认问题\n") == []

    def test_skips_negated_mention(self):
        text = "- 设计与决策已全部拍板：**开工前无待确认问题。**\n"
        assert find_placeholders(text) == []


class TestLintWorkDir:
    def test_clean_item_passes(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, REVIEW_OK))
        assert _errors(findings) == []

    def test_missing_evidence_row_is_an_error(self, tmp_path: Path):
        review = REVIEW_OK.replace("| SC2 | 待核验 | |\n", "")
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        assert any("SC2" in message for message in _errors(findings))

    def test_stale_evidence_row_is_an_error(self, tmp_path: Path):
        review = REVIEW_OK.replace(
            "| SC2 | 待核验 | |", "| SC2 | 待核验 | |\n| SC9 | 待核验 | |"
        )
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        assert any("SC9" in message for message in _errors(findings))

    def test_unclosed_review_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, REVIEW_OK))
        assert _errors(findings) == []

        review = REVIEW_OK.replace("PASS — no blocking", "NEEDS_FIXES — blockers")
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        assert any("not closed" in message for message in _errors(findings))

    def test_round_numbering_gap_is_an_error(self, tmp_path: Path):
        review = (
            REVIEW_OK
            + "\n## 方案审查 — 第 3 轮 — 2026-01-02\n\n### 结论\nPASS\n"
        )
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        assert any("numbered 1..N" in message for message in _errors(findings))

    def test_unknown_task_id_is_an_error(self, tmp_path: Path):
        review = REVIEW_OK + "\nTask T7 was revised.\n"
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        assert any("T7" in message for message in _errors(findings))

    def test_error_wins_over_warning_status(self, tmp_path: Path):
        review = REVIEW_OK.replace("PASS — no blocking", "NEEDS_FIXES — blockers")
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, review, analysis="D7 待确认\n")
        )
        assert "STATUS=FAIL" in format_findings(findings)
        assert 'WARNINGS=2' in format_findings(findings)

    def test_summary_section_present_no_warning(self, tmp_path: Path):
        # The heading carries a parenthetical suffix on purpose: the
        # prefix match in find_section_body must still hit it.
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, REVIEW_OK))
        assert _warnings(findings) == []

    def test_missing_summary_warns_but_status_stays_pass(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_NO_SUMMARY, REVIEW_OK))
        assert any("'## 摘要'" in m for m in _warnings(findings))
        assert "STATUS=PASS" in format_findings(findings)

    def test_legacy_item_without_evidence_table_warns(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, "# 审查：demo\n\nnothing\n")
        )
        messages = _warnings(findings)
        assert any("no Evidence table" in m for m in messages)
        assert any("no plan review round" in m for m in messages)
        assert _errors(findings) == []

    def test_missing_documents_are_errors(self, tmp_path: Path):
        findings = lint_work_dir(tmp_path)
        assert len(_errors(findings)) == 2


    def test_requirements_round_trip_is_clean(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_COV, analysis=ANALYSIS_REQS)
        )
        assert _errors(findings) == []
        assert _warnings(findings) == []

    def test_coverage_matrix_without_baseline_warns(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(
                tmp_path, PLAN_OK, REVIEW_COV_NOREQ, analysis="# 分析\n\n无此节\n"
            )
        )
        assert _errors(findings) == []
        assert any("judged" in m for m in _warnings(findings))

    def test_legacy_item_with_neither_is_silent(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, REVIEW_OK))
        assert not any("需求原文" in m for m in _warnings(findings))

    def test_req_cited_without_a_section_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_COV, analysis="# 分析\n\n正文\n")
        )
        assert any("REQ ids" in m for m in _errors(findings))

    def test_undeclared_req_is_an_error(self, tmp_path: Path):
        analysis = ANALYSIS_REQS.replace("- **REQ2**", "- **REQ9**")
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_COV, analysis=analysis)
        )
        assert any("not declared" in m for m in _errors(findings))

    def test_declared_but_never_reviewed_req_is_an_error(self, tmp_path: Path):
        # REQ3 must sit inside the requirements section, not after it.
        analysis = ANALYSIS_REQS.replace(
            "\n## 根因",
            "- **REQ3** 第三条从未被任何轮次引用\n\n## 根因",
        )
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_COV, analysis=analysis)
        )
        assert any("REQ3" in m and "never appear" in m for m in _errors(findings))

    def test_prose_mention_does_not_fake_a_matrix_row(self, tmp_path: Path):
        # REQ3 is declared and discussed in a finding bullet, but the
        # coverage matrix has no row for it. Discussing a requirement is
        # not the same as asserting its coverage.
        analysis = ANALYSIS_REQS.replace(
            "\n## 根因",
            "- **REQ3** 第三条只在发现里被讨论过\n\n## 根因",
        )
        review = REVIEW_COV.replace(
            "### 判定",
            "- [P1] REQ3 已讨论，见结论\n\n### 判定",
        )
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, review, analysis=analysis)
        )
        assert any("REQ3" in m and "never appear" in m for m in _errors(findings))

    def test_empty_requirements_section_is_an_error(self, tmp_path: Path):
        analysis = "# 分析：demo\n\n## 需求原文\n\n（略）\n"
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_OK, analysis=analysis)
        )
        empty = "requirements-of-record section is empty"
        assert any(empty in m for m in _errors(findings))

    def test_p2_above_the_cap_warns(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, _review_with_findings(p1=1, p2=6))
        )
        assert any("6 P2 findings" in m for m in _warnings(findings))
        assert _errors(findings) == []

    def test_p2_at_the_cap_stays_silent(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, _review_with_findings(p1=1, p2=5))
        )
        assert not any("P2 findings" in m for m in _warnings(findings))

    def test_oscillating_rounds_warn(self, tmp_path: Path):
        round_two = (
            "\n## 方案审查 — 第 2 轮 — 2026-09-22\n\n"
            "- [P1] new one\n- [P1] another\n- [P1] third\n\n"
            "### 判定\n\nPASS — no blocking findings.\n"
        )
        findings = lint_work_dir(
            _work_dir(
                tmp_path, PLAN_OK, _review_with_findings(p1=1) + round_two
            )
        )
        assert any("oscillating" in m for m in _warnings(findings))

    def test_converging_rounds_do_not_warn(self, tmp_path: Path):
        round_two = (
            "\n## 方案审查 — 第 2 轮 — 2026-09-22\n\n"
            "第 1 轮问题全部闭环。\n\n"
            "### 判定\n\nPASS_WITH_RISKS — no blocking findings.\n"
        )
        findings = lint_work_dir(
            _work_dir(
                tmp_path, PLAN_OK, _review_with_findings(p1=4, p2=3) + round_two
            )
        )
        assert not any("oscillating" in m for m in _warnings(findings))


class TestFormatFindings:
    def test_status_line_is_first(self):
        text = format_findings([])
        assert text.splitlines()[0] == "STATUS=PASS"

    def test_counts(self):
        from mythril_agent_skills.shared.plan.plan_lint import Finding

        text = format_findings([Finding("ERROR", "x"), Finding("WARN", "y")])
        assert "CHECKS=2  WARNINGS=1" in text


class TestCli:
    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                str(
                    Path(__file__).resolve().parent.parent
                    / "mythril_agent_skills/shared/plan/plan_lint.py"
                ),
                *args,
            ],
            capture_output=True,
            text=True,
        )

    def test_pass_exit_code(self, tmp_path: Path):
        _work_dir(tmp_path, PLAN_OK, REVIEW_OK)
        result = self._run(str(tmp_path))
        assert result.returncode == 0
        assert result.stdout.startswith("STATUS=PASS")

    def test_fail_exit_code(self, tmp_path: Path):
        review = REVIEW_OK.replace("| SC2 | 待核验 | |\n", "")
        _work_dir(tmp_path, PLAN_OK, review)
        result = self._run(str(tmp_path))
        assert result.returncode == 1
        assert result.stdout.startswith("STATUS=FAIL")

    def test_quiet_prints_status_and_errors_only(self, tmp_path: Path):
        _work_dir(tmp_path, PLAN_OK, "# 审查：demo\n", analysis="D7 待确认\n")
        result = self._run(str(tmp_path), "--quiet")
        assert "WARN" not in result.stdout

    def test_missing_directory_exits_2(self, tmp_path: Path):
        result = self._run(str(tmp_path / "nope"))
        assert result.returncode == 2


# ---------------------------------------------------------------------------
# Check 9 — Code Map
# ---------------------------------------------------------------------------

PLAN_NO_CODE_MAP = PLAN_OK.replace(CODE_MAP_BLOCK, "")

PLAN_CODE_MAP_NO_ROWS = """## 代码地图（Code Map）

还没填。
"""

PLAN_CODE_MAP_GLOB = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|------|------|------|---------|
| api | `src/preferences/*` | — | 偏好相关全部文件 |
"""

PLAN_CODE_MAP_ABSOLUTE = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|------|------|------|---------|
| api | `/Users/me/ws/api/src/dark_mode.py` | `ThemePreference` | 新增偏好接口 |
"""


def _plan_with(code_map: str) -> str:
    """PLAN_OK with its Code Map block replaced by `code_map`."""
    return PLAN_OK.replace(CODE_MAP_BLOCK, code_map)


class TestParseCodeMapRows:
    def test_reads_rows_and_skips_header(self):
        rows = parse_code_map_rows(PLAN_OK)
        assert rows == [
            {
                "repository": "api",
                "path": "src/preferences/dark_mode.py",
                "symbols": "ThemePreference",
                "change": "新增偏好接口",
            }
        ]

    def test_absent_section_returns_none(self):
        assert parse_code_map_rows(PLAN_NO_CODE_MAP) is None

    def test_prose_under_the_heading_is_not_a_row(self):
        assert parse_code_map_rows(_plan_with(PLAN_CODE_MAP_NO_ROWS)) == []

    def test_english_heading_matches(self):
        text = (
            "## Code Map\n\n"
            "| Repository | Path | Symbols | What changed |\n"
            "|---|---|---|---|\n"
            "| web | `src/App.tsx` | `App` | Toggle row |\n"
        )
        assert parse_code_map_rows(text)[0]["path"] == "src/App.tsx"


class TestCheckCodeMap:
    def test_clean_item_has_no_code_map_finding(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, REVIEW_OK))
        assert not [f for f in findings if "Code Map" in f.message]

    def test_missing_map_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_NO_CODE_MAP, REVIEW_OK)
        )
        assert any(
            "Code Map" in m and "file path" in m for m in _errors(findings)
        )

    def test_empty_table_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, _plan_with(PLAN_CODE_MAP_NO_ROWS), REVIEW_OK)
        )
        assert any("has no data row" in m for m in _errors(findings))

    def test_glob_row_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, _plan_with(PLAN_CODE_MAP_GLOB), REVIEW_OK)
        )
        assert any("glob or range" in m for m in _errors(findings))

    def test_machine_path_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, _plan_with(PLAN_CODE_MAP_ABSOLUTE), REVIEW_OK)
        )
        assert any("repo-relative" in m for m in _errors(findings))


# ---------------------------------------------------------------------------
# Retired checks 10, 13, 14 — sections only older items carry
# ---------------------------------------------------------------------------


def _code_round(repo: str, round_no: int, extra: str = "") -> str:
    """One `## 代码审查` section, with `extra` appended to it."""
    return (
        f"\n## 代码审查 — {repo} — 第 {round_no} 轮 — 2026-09-2{round_no}\n\n"
        "### 结论\n\nPASS — 无阻塞。\n\n" + extra
    )


# What a round written before the retirement looks like: a commit table, a
# Repo Skills line naming one of two skills, and a Document Sync line that
# answers three of the four documents.
OLD_ROUND_TAIL = (
    "### 提交记录\n\n| Hash | Message |\n|---|---|\n| `abc1234` | feat: x |\n\n"
    "### 仓库技能\n\n**仓库技能**：deploy-helper —— 已加载\n\n"
    "### 文档同步\n\n**文档同步**：`analysis.md` —— 无；`plan.md`；"
    "`review.md` —— 本节\n"
)
OLD_STATUS_OVERVIEW = (
    "## 状态速览\n\n"
    "**最新结论**：方案审查 PASS（第 1 轮）\n\n"
    "**审查轮次**：方案审查 4 轮（同一循环，上限 3 轮）\n\n"
)


class TestRetiredSections:
    """The three self-attested records are gone; no item is asked for them."""

    def _workspace(self, tmp_path: Path) -> Path:
        """A work dir in a workspace whose `api` repo ships two skills."""
        root = tmp_path / "ws"
        work = root / "docs" / "changes" / "fix" / "demo"
        work.mkdir(parents=True)
        (root / "fullstack.json").write_text(
            '{"docs_dir": "docs"}', encoding="utf-8"
        )
        for skill in ("deploy-helper", "release-helper"):
            skill_md = root / "api" / ".agents" / "skills" / skill / "SKILL.md"
            skill_md.parent.mkdir(parents=True)
            skill_md.write_text(f"---\nname: {skill}\n---\n", encoding="utf-8")
        return work

    def test_a_round_without_attestations_is_clean(self, tmp_path: Path):
        work = self._workspace(tmp_path)
        findings = lint_work_dir(
            _work_dir(work, PLAN_OK, REVIEW_OK + _code_round("api", 1))
        )
        assert findings == []

    def test_an_older_item_still_lints_clean(self, tmp_path: Path):
        work = self._workspace(tmp_path)
        review = REVIEW_OK.replace(
            "# 审查：demo\n\n", "# 审查：demo\n\n" + OLD_STATUS_OVERVIEW, 1
        )
        review += _code_round("api", 1, OLD_ROUND_TAIL) + _code_round("api", 2)
        assert lint_work_dir(_work_dir(work, PLAN_OK, review)) == []


# ---------------------------------------------------------------------------
# --find reverse lookup
# ---------------------------------------------------------------------------


class TestMatchCodeMapRow:
    def setup_method(self):
        self.row = {
            "repository": "api",
            "path": "src/preferences/dark_mode.py",
            "symbols": "ThemePreference, GET /pref",
            "change": "新增偏好接口",
        }

    def test_repo_relative_and_workspace_paths_both_score_3(self):
        assert match_code_map_row("src/preferences/dark_mode.py", self.row) == 3
        assert match_code_map_row("api/src/preferences/dark_mode.py", self.row) == 3

    def test_trailing_segment_scores_2(self):
        assert match_code_map_row("preferences/dark_mode.py", self.row) == 2

    def test_bare_file_name_is_only_a_candidate(self):
        """`index.ts` exists in every repo; naming it does not say which."""
        assert match_code_map_row("dark_mode.py", self.row) == 1

    def test_path_containing_a_symbol_token_is_not_an_owner(self):
        row = {
            "repository": "api",
            "path": "src/index.ts",
            "symbols": "config",
            "change": "x",
        }
        assert match_code_map_row("web/lib/config.js", row) == 0

    def test_path_shaped_symbol_matches_when_spelled_whole(self):
        assert match_code_map_row("GET /pref", self.row) == 2

    def test_symbol_scores_2(self):
        assert match_code_map_row("ThemePreference", self.row) == 2

    def test_unrelated_path_scores_0(self):
        assert match_code_map_row("src/orders/dark_mode.py", self.row) == 0

    def test_case_and_separators_are_ignored(self):
        assert match_code_map_row("./API/src/Preferences/Dark_Mode.PY", self.row) == 3

    def test_normalize_path(self):
        assert normalize_path(".\\src//preferences\\") == "src/preferences"
        assert normalize_path("/abs/path.py") == "abs/path.py"

    def _symbol_row(self, symbols: str) -> dict[str, str]:
        return {
            "repository": "robo",
            "path": "src/BleClientIntent.kt",
            "symbols": symbols,
            "change": "修复蓝牙意图",
        }

    def test_split_token_does_not_match_a_longer_identifier(self):
        """`action` out of `state/action` is not a substring claim."""
        row = self._symbol_row("state/action")
        assert match_code_map_row("not_a_real_symbol_action_xyz", row) == 0

    def test_split_token_still_matches_its_own_symbol(self):
        assert match_code_map_row("action", self._symbol_row("state/action")) == 2

    def test_qualified_symbol_suffix_matches(self):
        row = self._symbol_row("repo.find_many_by_device_ids")
        assert match_code_map_row("find_many_by_device_ids", row) == 2

    def test_class_method_token_and_full_lookup_both_match(self):
        row = self._symbol_row("Class/method")
        assert match_code_map_row("method", row) == 2
        assert match_code_map_row("Class/method", row) == 2

    def test_chinese_gloss_after_the_symbol_still_matches(self):
        row = self._symbol_row("onWakeUp（深睡唤醒）")
        assert match_code_map_row("onWakeUp", row) == 2


def _docs_dir_with(tmp_path: Path, items: dict[str, str]) -> Path:
    """Build `<tmp>/central-docs/changes/<key>/plan.md` for each item."""
    docs = tmp_path / "central-docs"
    for key, plan in items.items():
        work = docs / "changes" / Path(key)
        work.mkdir(parents=True, exist_ok=True)
        (work / "plan.md").write_text(plan, encoding="utf-8")
    return docs


# The row that produced the false owner: `state/action` splits into two
# short tokens, and `action` used to match any identifier containing it.
CODE_MAP_STATE_ACTION = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|---|---|---|---|
| robo | `src/BleClientIntent.kt` | `state/action` | 蓝牙意图分发 |
"""


class TestFindInDocsDir:
    def test_split_token_does_not_claim_an_unrelated_needle(self, tmp_path: Path):
        docs = _docs_dir_with(
            tmp_path, {"feat/ble": _plan_with(CODE_MAP_STATE_ACTION)}
        )
        hits, weak, mentions = find_in_docs_dir(
            docs, "not_a_real_symbol_action_xyz"
        )
        assert hits == []
        assert not any(hit.startswith("CODEMAP:") for hit in weak + mentions)

    def test_split_token_needle_still_finds_the_item(self, tmp_path: Path):
        docs = _docs_dir_with(
            tmp_path, {"feat/ble": _plan_with(CODE_MAP_STATE_ACTION)}
        )
        hits, _, _ = find_in_docs_dir(docs, "action")
        assert len(hits) == 1
        assert hits[0].startswith("CODEMAP: changes/feat/ble | robo |")

    def test_finds_the_owning_work_item(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_OK})
        hits, _, mentions = find_in_docs_dir(docs, "api/src/preferences/dark_mode.py")
        assert len(hits) == 1
        assert hits[0].startswith("CODEMAP: changes/feat/dark-mode | api |")

    def test_symbol_lookup_finds_the_item(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_OK})
        hits, _, _ = find_in_docs_dir(docs, "ThemePreference")
        assert len(hits) == 1

    def test_archived_items_are_scanned(self, tmp_path: Path):
        docs = _docs_dir_with(
            tmp_path, {"archive/2026-09-01-feat/dark-mode": PLAN_OK}
        )
        hits, _, _ = find_in_docs_dir(docs, "src/preferences/dark_mode.py")
        assert len(hits) == 1

    def test_no_owner_falls_back_to_prose_mentions(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_NO_CODE_MAP})
        (docs / "changes/feat/dark-mode/analysis.md").write_text(
            "## 目标架构\n\n`src/preferences/dark_mode.py` 承载偏好读写。\n",
            encoding="utf-8",
        )
        hits, _, mentions = find_in_docs_dir(docs, "src/preferences/dark_mode.py")
        assert hits == []
        assert len(mentions) == 1
        assert mentions[0].startswith(
            "MENTION: changes/feat/dark-mode | analysis.md:3 |"
        )

    def test_exact_owner_ranks_above_substring_owner(self, tmp_path: Path):
        loose = _plan_with(
            "## 代码地图（Code Map）\n\n"
            "| 仓库 | 路径 | 符号 | 改了什么 |\n|---|---|---|---|\n"
            "| docs | `notes/dark_mode.py` | — | 文档脚本 |\n"
        )
        docs = _docs_dir_with(tmp_path, {"feat/precise": PLAN_OK, "feat/loose": loose})
        hits, _, _ = find_in_docs_dir(docs, "src/preferences/dark_mode.py")
        assert len(hits) == 1
        assert "precise" in hits[0]

    def test_express_record_code_map_is_ownership(self, tmp_path: Path):
        docs = tmp_path / "central-docs"
        work = docs / "changes" / "fix" / "voice-empty"
        work.mkdir(parents=True)
        (work / "record.md").write_text(
            "# 空语音崩溃\n\n" + CODE_MAP_STATE_ACTION, encoding="utf-8"
        )
        hits, _, _ = find_in_docs_dir(docs, "robo/src/BleClientIntent.kt")
        assert len(hits) == 1
        assert hits[0].startswith("CODEMAP: changes/fix/voice-empty | robo |")

    def test_archived_express_record_is_scanned(self, tmp_path: Path):
        docs = tmp_path / "central-docs"
        work = docs / "changes" / "archive" / "2026-11-29-fix-voice-empty"
        work.mkdir(parents=True)
        (work / "record.md").write_text(CODE_MAP_STATE_ACTION, encoding="utf-8")
        hits, _, _ = find_in_docs_dir(docs, "src/BleClientIntent.kt")
        assert len(hits) == 1
        assert "changes/archive/2026-11-29-fix-voice-empty" in hits[0]

    def test_express_and_planned_owners_both_reported(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_OK})
        work = docs / "changes" / "fix" / "dark-mode-crash"
        work.mkdir(parents=True)
        (work / "record.md").write_text(
            "## Code Map\n\n| Repository | Path | Symbols | Change |\n"
            "|---|---|---|---|\n"
            "| api | `src/preferences/dark_mode.py` | — | null guard |\n",
            encoding="utf-8",
        )
        hits, _, _ = find_in_docs_dir(docs, "api/src/preferences/dark_mode.py")
        labels = sorted(hit.split(" | ")[0] for hit in hits)
        assert labels == [
            "CODEMAP: changes/feat/dark-mode",
            "CODEMAP: changes/fix/dark-mode-crash",
        ]

    def test_git_directories_are_skipped(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_OK})
        junk = docs / "changes/feat/dark-mode/.git/plan.md"
        junk.parent.mkdir(parents=True, exist_ok=True)
        junk.write_text(PLAN_OK, encoding="utf-8")
        hits, _, _ = find_in_docs_dir(docs, "src/preferences/dark_mode.py")
        assert len(hits) == 1


class TestDiscoverDocsDir:
    def test_reads_docs_dir_from_config(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/x": PLAN_OK})
        (tmp_path / "fullstack.json").write_text(
            json.dumps({"docs_dir": docs.name}), encoding="utf-8"
        )
        assert discover_docs_dir(tmp_path / "api" / "src") == docs.resolve()

    def test_falls_back_to_a_directory_holding_changes(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/x": PLAN_OK})
        assert discover_docs_dir(docs / "changes/feat/x") == docs.resolve()

    def test_unreadable_sibling_directory_is_skipped(self, tmp_path: Path):
        locked = tmp_path / "locked"
        locked.mkdir()
        locked.chmod(0)
        try:
            (tmp_path / "work" / "changes" / "feat").mkdir(parents=True)
            assert discover_docs_dir(tmp_path) == tmp_path / "work"
        finally:
            locked.chmod(0o700)

    def test_returns_none_when_nothing_matches(self, tmp_path: Path):
        assert discover_docs_dir(tmp_path) is None


class TestFindCli:
    def _run(self, *args: str, cwd: Path | None = None):
        return subprocess.run(
            [
                sys.executable,
                str(
                    Path(__file__).resolve().parent.parent
                    / "mythril_agent_skills/shared/plan/plan_lint.py"
                ),
                *args,
            ],
            capture_output=True,
            text=True,
            cwd=str(cwd) if cwd else None,
        )

    def test_match_exits_0(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_OK})
        result = self._run("--find", "src/preferences/dark_mode.py", str(docs))
        assert result.returncode == 0
        assert result.stdout.startswith("STATUS=OWNER")
        assert "CODEMAP:" in result.stdout

    def test_no_match_exits_1_and_tells_the_agent_to_ask(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_OK})
        result = self._run("--find", "src/unrelated/thing.py", str(docs))
        assert result.returncode == 1
        assert "STATUS=NONE" in result.stdout
        assert "never edit code silently" in result.stdout

    def test_split_token_does_not_fake_an_owner(self, tmp_path: Path):
        docs = _docs_dir_with(
            tmp_path, {"feat/ble": _plan_with(CODE_MAP_STATE_ACTION)}
        )
        result = self._run("--find", "not_a_real_symbol_action_xyz", str(docs))
        assert result.returncode == 1
        assert "STATUS=NONE" in result.stdout
        assert "CODEMAP:" not in result.stdout

    def test_split_token_needle_is_a_real_owner(self, tmp_path: Path):
        docs = _docs_dir_with(
            tmp_path, {"feat/ble": _plan_with(CODE_MAP_STATE_ACTION)}
        )
        result = self._run("--find", "action", str(docs))
        assert result.returncode == 0
        assert "STATUS=OWNER" in result.stdout

    def test_discovery_from_the_workspace_root(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_OK})
        (tmp_path / "fullstack.json").write_text(
            json.dumps({"docs_dir": "central-docs"}), encoding="utf-8"
        )
        result = self._run("--find", "ThemePreference", cwd=tmp_path)
        assert result.returncode == 0
        assert f"DOCS_DIR={docs}" in result.stdout

    def test_bad_docs_dir_exits_2(self, tmp_path: Path):
        result = self._run("--find", "x", str(tmp_path / "nope"))
        assert result.returncode == 2

    def test_lint_mode_still_requires_work_dir(self):
        result = self._run("--quiet")
        assert result.returncode == 2


# ---------------------------------------------------------------------------
# Round 3 — the gate must accept the format it ships, reject rows it cannot
# look up, and never let a weak row pass as ownership
# ---------------------------------------------------------------------------

CODE_MAP_MULTI_PATH = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|---|---|---|---|
| api | `src/preferences/dark_mode.py`, `src/preferences/theme.py` | — | 一格两个文件 |
"""
CODE_MAP_DIR = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|---|---|---|---|
| api | `src/preferences/` | — | 整个偏好目录 |
"""
CODE_MAP_PLACEHOLDER = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|---|---|---|---|
| api | — | — | 待补 |
"""
CODE_MAP_ROOT_FILE = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|---|---|---|---|
| api | `README.md` | — | 仓库根的说明 |
"""


def _warnings(findings) -> list[str]:
    return [f.message for f in findings if f.level == "WARN"]


class TestCodeMapRowQuality:
    def test_multi_file_cell_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, _plan_with(CODE_MAP_MULTI_PATH), REVIEW_OK)
        )
        assert any("more than one file" in m for m in _errors(findings))

    def test_directory_row_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, _plan_with(CODE_MAP_DIR), REVIEW_OK)
        )
        assert any("names no file" in m for m in _errors(findings))

    def test_placeholder_row_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, _plan_with(CODE_MAP_PLACEHOLDER), REVIEW_OK)
        )
        assert any("names no file" in m for m in _errors(findings))

    def test_bare_root_file_warns_without_blocking(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, _plan_with(CODE_MAP_ROOT_FILE), REVIEW_OK)
        )
        assert any("no directory" in m for m in _warnings(findings))
        assert not [f for f in findings if f.level == "ERROR" and "README" in f.message]


class TestFindOwnershipStrength:
    def test_bare_name_row_is_a_substring_not_an_owner(self, tmp_path: Path):
        """A name-only row cannot claim another repo's same-named file."""
        loose = _plan_with(CODE_MAP_ROOT_FILE).replace(
            "| api | `README.md` | — | 仓库根的说明 |",
            "| beta | `dark_mode.py` | — | 裸文件名 |",
        )
        docs = _docs_dir_with(tmp_path, {"feat/loose": loose})
        hits, weak, mentions = find_in_docs_dir(
            docs, "web/ui/dark_mode.py"
        )
        assert hits == []
        assert len(weak) == 1
        assert weak[0].startswith("SUBSTRING: changes/feat/loose |")

    def test_owner_is_exit_0_and_a_candidate_is_exit_1(self, tmp_path: Path):
        """Exit 0 must mean "the owner is known", never "something matched"."""
        docs = _docs_dir_with(tmp_path, {"feat/dark-mode": PLAN_NO_CODE_MAP})
        (docs / "changes/feat/dark-mode/analysis.md").write_text(
            "## 目标架构\n\n`src/preferences/dark_mode.py` 承载偏好读写。\n",
            encoding="utf-8",
        )
        result = subprocess.run(
            [
                sys.executable,
                str(
                    Path(__file__).resolve().parent.parent
                    / "mythril_agent_skills/shared/plan/plan_lint.py"
                ),
                "--find",
                "src/preferences/dark_mode.py",
                str(docs),
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 1
        assert "STATUS=CANDIDATE" in result.stdout
        assert "no Code Map owns this" in result.stdout


# ---------------------------------------------------------------------------
# Check 11 — plan.md task references resolve to its own task list
# ---------------------------------------------------------------------------

# Task list declares T1–T3; a narrative section cites T5, which the list
# never defines — the dangling reference check 11 exists to catch.
PLAN_DANGLING_TASK_REF = (
    PLAN_OK.replace(
        "- [ ] T1 do the thing",
        "- [ ] T1 do the thing\n- [ ] T2 follow-up\n- [ ] T3 wrap-up",
    )
    + "\n## 依赖关系\n\n执行顺序见 T5 的说明——T5 是唯一的入口任务。\n"
)

# The narrative only cites ids the task list declares — no dangling ref.
PLAN_ALIGNED_TASK_REF = (
    PLAN_OK.replace(
        "- [ ] T1 do the thing",
        "- [ ] T1 do the thing\n- [ ] T2 verify the thing",
    )
    + "\n## 依赖关系\n\nT2 依赖 T1 的产出。\n"
)

# "任务 1"-style list, no T-id anywhere in plan.md — check 11 stays silent.
PLAN_NO_TASK_IDS = PLAN_OK.replace(
    "## 实现计划\n\n- [ ] T1 do the thing\n",
    "## 实现计划\n\n- [ ] 任务 1：do the thing\n",
)


class TestTaskRefsInPlan:
    def test_dangling_task_reference_is_an_error(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_DANGLING_TASK_REF, REVIEW_OK)
        )
        dangling = [m for m in _errors(findings) if "task list" in m]
        assert len(dangling) == 1
        assert "T5" in dangling[0]
        assert "add the task or fix the reference" in dangling[0]
        assert "T2" not in dangling[0].split("task list: ")[1]
        assert "STATUS=FAIL" in format_findings(findings)

    def test_aligned_task_reference_is_silent(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_ALIGNED_TASK_REF, REVIEW_OK)
        )
        assert _errors(findings) == []

    def test_plan_without_task_ids_only_warns(self, tmp_path: Path):
        """Check 11 has nothing to resolve; check 16 asks for T<n> ids."""
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_NO_TASK_IDS, REVIEW_OK))
        assert _errors(findings) == []
        unnumbered = [m for m in _warnings(findings) if "T<n> id" in m]
        assert len(unnumbered) == 1
        assert "任务 1" in unnumbered[0]


# ---------------------------------------------------------------------------
# Check 12 — the status line of plan.md's summary is not left behind
# ---------------------------------------------------------------------------

FRESH_STATUS = "**状态**：第 1 轮方案审查 PASS，规划完成。"

# Round 1 closed, round 2 is in the record with PASS_WITH_RISKS.
REVIEW_TWO_ROUNDS = (
    REVIEW_OK
    + "\n## 方案审查 — 第 2 轮 — 2026-09-22\n\n### 结论\n\n"
    "PASS_WITH_RISKS — no blocking findings.\n"
)

# The status line still reads "awaiting round 2" while round 2 has already
# returned PASS_WITH_RISKS — the summary reports a position the record has
# moved past. This is the drift the check exists for: the round number is
# there, the verdict it returned is not.
PLAN_STALE_SUMMARY = PLAN_OK.replace(
    FRESH_STATUS,
    "**状态**：第 2 轮提案完成；机械门禁通过；待 plan-reviewer 第 2 轮审查。",
)

# The summary moved forward with the review loop.
PLAN_SUMMARY_ROUND_TWO = PLAN_OK.replace(
    FRESH_STATUS,
    "**状态**：第 2 轮方案审查 PASS_WITH_RISKS，待用户追认 D1。",
)


class TestSummaryFreshness:
    def test_stale_summary_is_a_warning(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_STALE_SUMMARY, REVIEW_TWO_ROUNDS)
        )
        stale = [
            m for m in _warnings(findings) if "newest plan-review round" in m
        ]
        assert len(stale) == 1
        assert "PASS_WITH_RISKS" in stale[0]
        assert "STATUS=PASS" in format_findings(findings)

    def test_unnamed_round_is_reported_by_number(self, tmp_path: Path):
        # The summary stops at round 1 while round 2 is in the record.
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_TWO_ROUNDS)
        )
        stale = [
            m for m in _warnings(findings) if "newest plan-review round" in m
        ]
        assert len(stale) == 1
        assert "round 2" in stale[0]
        assert "PASS_WITH_RISKS" in stale[0]

    def test_fresh_summary_is_silent(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_SUMMARY_ROUND_TWO, REVIEW_TWO_ROUNDS)
        )
        assert not [m for m in _errors(findings) if "newest plan-review" in m]

    def test_later_field_does_not_count_as_the_status(self, tmp_path: Path):
        # Only the status field claims the current position; a round named
        # in a neighbouring field is not the summary reporting its state.
        plan = PLAN_OK.replace(
            FRESH_STATUS,
            "**状态**：规划中。\n"
            "**读哪里**：第 2 轮 PASS_WITH_RISKS 见 review.md",
        )
        findings = lint_work_dir(_work_dir(tmp_path, plan, REVIEW_TWO_ROUNDS))
        assert any("newest plan-review round" in m for m in _warnings(findings))

    def test_summary_without_a_status_field_stays_silent(self, tmp_path: Path):
        # Older prose summaries carry no status field, so nothing claims a
        # position — same legacy escape as the other checks.
        plan = PLAN_OK.replace(FRESH_STATUS, "")
        findings = lint_work_dir(_work_dir(tmp_path, plan, REVIEW_TWO_ROUNDS))
        assert not [m for m in _errors(findings) if "newest plan-review" in m]

    def test_missing_summary_section_stays_silent(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_NO_SUMMARY, REVIEW_OK))
        assert not [m for m in _errors(findings) if "newest plan-review" in m]

    def test_no_plan_review_round_stays_silent(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, "# 审查：demo\n\nnothing\n")
        )
        assert not [m for m in _errors(findings) if "newest plan-review" in m]

    def test_code_review_round_ends_the_plan_round_check(self, tmp_path: Path):
        # Once code review starts, the status line reports implementation;
        # a summary that no longer names the plan round is not drift.
        findings = lint_work_dir(
            _work_dir(
                tmp_path,
                PLAN_STALE_SUMMARY,
                REVIEW_TWO_ROUNDS + _code_round("api", 1),
            )
        )
        assert not [m for m in _warnings(findings) if "newest plan-review" in m]

    @pytest.mark.parametrize(
        "status",
        [
            "**状态**：审查通过待实施——小规模、低风险——方案审查第 1 轮 PASS",
            "**状态**：规划中——小规模、低风险",
            "**Status**: ready to implement — small, low risk — round 1 PASS",
            "**Status**: planning — large, high risk",
        ],
    )
    def test_planning_status_after_a_code_review_is_a_warning(
        self, tmp_path: Path, status: str
    ):
        plan = PLAN_OK.replace(FRESH_STATUS, status)
        findings = lint_work_dir(
            _work_dir(tmp_path, plan, REVIEW_OK + _code_round("api", 1))
        )
        assert len(findings) == 1
        assert "code has been reviewed" in _warnings(findings)[0]

    @pytest.mark.parametrize(
        "status",
        [
            "**状态**：实施中——小规模、低风险——规划中提出的 3 个问题已全部解决",
            "**状态**：已完成——大规模、高风险——3 个仓库全部合入",
            "**Status**: in progress — small, low risk — planning took 2 rounds",
            "**Status**: done — small, low risk — shipped in 2 repos",
        ],
    )
    def test_status_that_moved_on_is_silent(self, tmp_path: Path, status: str):
        plan = PLAN_OK.replace(FRESH_STATUS, status)
        # Two of these items are done, so their Evidence is closed (check 17).
        review = REVIEW_OK.replace("| 待核验 |", "| ✅ 通过 |")
        findings = lint_work_dir(
            _work_dir(tmp_path, plan, review + _code_round("api", 1))
        )
        assert findings == []

    def test_legacy_round_heading_is_still_a_code_round(self, tmp_path: Path):
        """A follow-up round inherits the item's own heading style."""
        plan = PLAN_OK.replace(FRESH_STATUS, "**状态**：规划中——第 1 轮 PASS")
        review = (
            REVIEW_OK
            + "\n## api — Review Round 3 — 2026-09-28\n\n"
            "### Verdict\n\nPASS — no blockers.\n"
        )
        findings = lint_work_dir(_work_dir(tmp_path, plan, review))
        assert any("code has been reviewed" in m for m in _warnings(findings))


# ---------------------------------------------------------------------------
# Checks 15–16 — criteria and tasks carry ids
# ---------------------------------------------------------------------------

PLAN_UNLABELLED_CRITERIA = PLAN_OK.replace(
    "- [ ] SC1 works\n- [ ] SC2 also works\n",
    "- [ ] 标准 1：works\n- [ ] 标准 2：also works\n",
)

PLAN_ONE_UNLABELLED_CRITERION = PLAN_OK.replace(
    "- [ ] SC2 also works\n",
    "- [ ] SC2 also works\n  - sub-point without an id is fine\n"
    "- [ ] a third criterion nobody numbered\n",
)


class TestEvidenceClosed:
    """Check 17: a finished item has a result in every Evidence row."""

    def _lint(self, tmp_path: Path, status: str, result: str) -> list[str]:
        plan = PLAN_OK.replace("第 1 轮方案审查 PASS，规划完成。", status)
        review = REVIEW_OK.replace("| SC1 | 待核验 |", f"| SC1 | {result} |")
        review = review.replace("| SC2 | 待核验 |", "| SC2 | ✅ 通过 |")
        findings = lint_work_dir(_work_dir(tmp_path, plan, review))
        return [m for m in _errors(findings) if "no final result" in m]

    @pytest.mark.parametrize(
        "result",
        ["待核验", "部分（下单属阶段三）", "⚠️ 部分", "Pending", "⚠️ Partial"],
    )
    def test_open_row_fails_a_finished_item(self, tmp_path: Path, result: str):
        errors = self._lint(tmp_path, "实施完成（待真机验收）——大规模", result)
        assert len(errors) == 1
        assert "SC1" in errors[0]
        assert "SC2" not in errors[0]

    @pytest.mark.parametrize(
        "result", ["✅ 通过", "❌ 未通过", "⚠️ 跳过（部分）", "⚠️ Skipped (partial)"]
    )
    def test_final_results_pass(self, tmp_path: Path, result: str):
        assert self._lint(tmp_path, "done — all shipped", result) == []

    @pytest.mark.parametrize(
        "status", ["实施中——阶段二", "已完成阶段一", "phase 1 done", "规划完成"]
    )
    def test_item_under_way_may_have_open_rows(
        self, tmp_path: Path, status: str
    ):
        assert self._lint(tmp_path, status, "待核验") == []


class TestCriterionIds:
    def test_unlabelled_criteria_are_an_error(self, tmp_path: Path):
        """Without ids, check 1 cannot see criteria and goes silent."""
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_UNLABELLED_CRITERIA, REVIEW_OK)
        )
        errors = [m for m in _errors(findings) if "SC<n> id" in m]
        assert len(errors) == 1
        assert errors[0].startswith("2 Success Criteria")

    def test_one_unlabelled_criterion_among_labelled_ones(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_ONE_UNLABELLED_CRITERION, REVIEW_OK)
        )
        errors = [m for m in _errors(findings) if "SC<n> id" in m]
        assert len(errors) == 1
        assert "a third criterion" in errors[0]
        assert "sub-point" not in errors[0]

    def test_labelled_criteria_are_silent(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, REVIEW_OK))
        assert not [m for m in _errors(findings) if "SC<n> id" in m]
        assert not [m for m in _warnings(findings) if "T<n> id" in m]

    def test_hyphenated_id_is_not_an_id(self, tmp_path: Path):
        """`SC-1` is not matched by the Evidence check, so it must not pass."""
        plan = PLAN_OK.replace("- [ ] SC1 works", "- [ ] SC-1 works")
        findings = lint_work_dir(_work_dir(tmp_path, plan, REVIEW_OK))
        assert [m for m in _errors(findings) if "SC<n> id" in m]


# ---------------------------------------------------------------------------
# Check 2 — a loop that stopped without converging closes with a record
# ---------------------------------------------------------------------------

PLAN_WITH_RISK = PLAN_OK + """
## 风险 / 待确认问题

| # | 风险 | 可能性 | 影响 | 应对 |
|---|------|--------|------|------|
| R1 | 主题缓存可能过期 | 中 | 低 | 监控 |
"""

REVIEW_UNCONVERGED = REVIEW_OK + """
## 方案审查 — 第 2 轮 — 2026-09-22

### 问题清单

- [P1] plan.md §成功标准 — SC2 的阈值没写 — 影响：返工 — 建议：写上

### 结论

NEEDS_FIXES — one P1 remains.
"""

CLOSURE = """
## 方案审查收口 — 2026-09-22

**原因**：lean 确认轮未收敛

**残留**：R1 — SC2 阈值未定，已记为风险

### 结论

PASS_WITH_RISKS — 由 orchestrator 收口
"""


class TestPlanReviewClosure:
    def _lint(self, tmp_path: Path, review: str, plan: str = PLAN_WITH_RISK):
        return lint_work_dir(_work_dir(tmp_path, plan, review))

    def test_unconverged_round_without_closure_fails(self, tmp_path: Path):
        errors = _errors(self._lint(tmp_path, REVIEW_UNCONVERGED))
        assert any("plan review is not closed" in m for m in errors)

    def test_closure_record_closes_the_loop(self, tmp_path: Path):
        findings = self._lint(tmp_path, REVIEW_UNCONVERGED + CLOSURE)
        assert _errors(findings) == []

    def test_closure_is_not_a_round(self, tmp_path: Path):
        rounds = parse_plan_review_rounds(REVIEW_UNCONVERGED + CLOSURE)
        assert [r.number for r in rounds] == [1, 2]

    def test_english_closure_heading_is_not_a_round(self, tmp_path: Path):
        text = REVIEW_UNCONVERGED + CLOSURE.replace(
            "## 方案审查收口", "## Plan Review Closure"
        )
        assert [r.number for r in parse_plan_review_rounds(text)] == [1, 2]
        assert _errors(self._lint(tmp_path, text)) == []

    def test_closure_cannot_claim_pass(self, tmp_path: Path):
        review = REVIEW_UNCONVERGED + CLOSURE.replace(
            "PASS_WITH_RISKS — 由", "PASS — 由"
        )
        errors = _errors(self._lint(tmp_path, review))
        assert any("must close as PASS_WITH_RISKS" in m for m in errors)

    def test_closure_needs_residual_risk_ids(self, tmp_path: Path):
        review = REVIEW_UNCONVERGED + CLOSURE.replace(
            "**残留**：R1 — SC2 阈值未定，已记为风险", "**残留**：见上"
        )
        errors = _errors(self._lint(tmp_path, review))
        assert any("Residual" in m for m in errors)

    def test_residual_must_exist_in_plan(self, tmp_path: Path):
        review = REVIEW_UNCONVERGED + CLOSURE.replace("**残留**：R1", "**残留**：R7")
        errors = _errors(self._lint(tmp_path, review))
        assert any("does not declare: R7" in m for m in errors)

    def test_open_p0_never_closes(self, tmp_path: Path):
        review = REVIEW_UNCONVERGED.replace("- [P1]", "- [P0]") + CLOSURE
        errors = _errors(self._lint(tmp_path, review))
        assert any("open P0" in m for m in errors)

    def test_rejected_p0_does_not_block_closure(self, tmp_path: Path):
        review = (
            REVIEW_UNCONVERGED.replace(
                "- [P1] plan.md §成功标准 — SC2 的阈值没写 — 影响：返工 — 建议：写上",
                "- [P0] 误报 — **已拒绝**：接口已存在\n"
                "- [P1] plan.md §成功标准 — SC2 的阈值没写",
            )
            + CLOSURE
        )
        assert _errors(self._lint(tmp_path, review)) == []

    def test_closure_before_a_later_round_does_not_count(self, tmp_path: Path):
        review = (
            REVIEW_UNCONVERGED
            + CLOSURE
            + REVIEW_UNCONVERGED.split("\n## 方案审查 — 第 2 轮")[1]
            .join(["\n## 方案审查 — 第 3 轮", ""])
        )
        errors = _errors(self._lint(tmp_path, review))
        assert any("plan review is not closed" in m for m in errors)

    def test_closure_does_not_rescue_needs_user_decision(self, tmp_path: Path):
        review = REVIEW_UNCONVERGED.replace(
            "NEEDS_FIXES — one P1", "NEEDS_USER_DECISION — one P1"
        ) + CLOSURE
        errors = _errors(self._lint(tmp_path, review))
        assert any("plan review is not closed" in m for m in errors)

    def test_summary_names_the_closure_verdict(self, tmp_path: Path):
        plan = PLAN_WITH_RISK.replace(
            "**状态**：第 1 轮方案审查 PASS，规划完成。",
            "**状态**：第 2 轮方案审查 PASS_WITH_RISKS（收口），规划完成。",
        )
        findings = self._lint(tmp_path, REVIEW_UNCONVERGED + CLOSURE, plan)
        assert not [m for m in _warnings(findings) if "newest plan-review" in m]


# ---------------------------------------------------------------------------
# Check 6 — a follow-up requirement is covered by its code-review round
# ---------------------------------------------------------------------------

ANALYSIS_FOLLOW_UP_REQ = ANALYSIS_REQS.replace(
    "## 根因",
    "- **REQ3**「夜里十点后别主动搭话」— Source: follow-up 2026-09-25\n\n## 根因",
)

CODE_ROUND_FOLLOW_UP = """
## 代码审查 — api — 第 2 轮 — 2026-09-25

### 结论

PASS — 夜间静默已实现（REQ3，对应 SC3）。
"""

FOLLOW_UP_COVERAGE = """
### 需求覆盖

| 需求 | 对应成功标准 | 对应任务 | 状态 |
|------|------------|---------|------|
| REQ3 | SC3 | T1 | 覆盖 — ✅ |
"""


class TestFollowUpRequirementCoverage:
    def _lint(self, tmp_path: Path, review: str):
        plan = PLAN_OK.replace(
            "- [ ] SC2 also works\n", "- [ ] SC2 also works\n- [ ] SC3 quiet hours\n"
        )
        review = review.replace("| SC2 | 待核验 | |", "| SC2 | 待核验 | |\n| SC3 | ✅ | t |")
        return lint_work_dir(
            _work_dir(tmp_path, plan, review, ANALYSIS_FOLLOW_UP_REQ)
        )

    def test_follow_up_req_without_coverage_fails(self, tmp_path: Path):
        errors = _errors(self._lint(tmp_path, REVIEW_COV + CODE_ROUND_FOLLOW_UP))
        assert any("REQ3" in m and "code-review round" in m for m in errors)

    def test_code_review_round_coverage_counts(self, tmp_path: Path):
        review = REVIEW_COV + CODE_ROUND_FOLLOW_UP + FOLLOW_UP_COVERAGE
        assert _errors(self._lint(tmp_path, review)) == []
        assert parse_coverage_rows(review) == {"REQ1", "REQ2", "REQ3"}

    def test_prose_mention_in_code_round_is_not_coverage(self, tmp_path: Path):
        """REQ3 named in the round's verdict is not a matrix row."""
        review = REVIEW_COV + CODE_ROUND_FOLLOW_UP
        assert "REQ3" in review
        assert parse_coverage_rows(review) == {"REQ1", "REQ2"}


class TestFindFalseOwners:
    """`--find` must not report ownership from a bare name or a symbol token."""

    CODE_MAP_INDEX = """## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|---|---|---|---|
| api | `src/index.ts` | `config` | 入口 |
"""

    def test_common_file_name_claims_no_owner(self, tmp_path: Path):
        docs = _docs_dir_with(
            tmp_path,
            {
                "feat/a": _plan_with(self.CODE_MAP_INDEX),
                "feat/b": _plan_with(self.CODE_MAP_INDEX),
            },
        )
        hits, weak, _ = find_in_docs_dir(docs, "index.ts")
        assert hits == []
        assert len(weak) == 2

    def test_other_repo_file_with_symbol_token_claims_no_owner(
        self, tmp_path: Path
    ):
        docs = _docs_dir_with(tmp_path, {"feat/a": _plan_with(self.CODE_MAP_INDEX)})
        hits, weak, _ = find_in_docs_dir(docs, "web/lib/config.js")
        assert hits == [] and weak == []

    def test_full_path_still_finds_the_owner(self, tmp_path: Path):
        docs = _docs_dir_with(tmp_path, {"feat/a": _plan_with(self.CODE_MAP_INDEX)})
        hits, _, _ = find_in_docs_dir(docs, "api/src/index.ts")
        assert len(hits) == 1


# ---------------------------------------------------------------------------
# Check 2 — a P1-only round closes when every P1 states its outcome
# ---------------------------------------------------------------------------


def _unconverged(outcome: str, severity: str = "P1") -> str:
    """REVIEW_UNCONVERGED with `outcome` appended to its one finding."""
    return REVIEW_UNCONVERGED.replace(
        "- [P1] plan.md §成功标准 — SC2 的阈值没写 — 影响：返工 — 建议：写上",
        f"- [{severity}] plan.md §成功标准 — SC2 的阈值没写 — 影响：返工{outcome}",
    )


class TestParseFindings:
    def test_wrapped_line_and_sub_bullet_belong_to_the_finding(self):
        body = (
            "- [P0] first line\n  wrapped line\n  - sub-bullet\n"
            "- [P1] second\nlazy wrap\n"
        )
        assert parse_findings(body) == [
            ("0", "- [P0] first line\n  wrapped line\n  - sub-bullet"),
            ("1", "- [P1] second\nlazy wrap"),
        ]

    def test_paragraph_heading_and_plain_bullet_end_a_finding(self):
        for tail in ("\nAfterwards.\n", "### Verdict\n", "- a plain bullet\n"):
            assert parse_findings("- [P1] x\n" + tail) == [("1", "- [P1] x")]

    def test_indented_paragraph_after_a_blank_line_still_belongs(self):
        body = "- [P1] x\n\n  **Fixed**: y\n"
        assert parse_findings(body) == [("1", "- [P1] x\n  **Fixed**: y")]


class TestRoundClosedByOutcomes:
    def _lint(self, tmp_path: Path, review: str, plan: str = PLAN_WITH_RISK):
        return lint_work_dir(_work_dir(tmp_path, plan, review))

    @pytest.mark.parametrize(
        "outcome",
        [
            " — **已修复**：补上阈值",
            " — **Fixed**: threshold added",
            " — **Fix applied:** threshold added",
            " — **已修复（契约侧）**：补上阈值",
            " — **已拒绝**：接口已有默认值",
            " — **Rejected**: covered by SC1",
            " — **转为风险**：R1",
            " — **Risk**: R1",
            "\n  **已修复**：写在折行上",
            "\n  - **已修复**：写在子项上",
        ],
    )
    def test_p1_with_an_outcome_closes_the_round(self, tmp_path: Path, outcome: str):
        assert _errors(self._lint(tmp_path, _unconverged(outcome))) == []

    @pytest.mark.parametrize(
        "text",
        ["", " — **Fixed-size buffer** 太小", " — 服务端 rejected 了请求", " — **未修复**"],
    )
    def test_p1_without_an_outcome_stays_open(self, tmp_path: Path, text: str):
        errors = _errors(self._lint(tmp_path, _unconverged(text)))
        assert any("1 P1 finding(s) state no outcome" in m for m in errors)

    def test_fixed_p0_still_needs_another_round(self, tmp_path: Path):
        review = _unconverged(" — **已修复**：补上", severity="P0")
        errors = _errors(self._lint(tmp_path, review))
        assert any("open P0" in m for m in errors)

    def test_rejected_p0_closes(self, tmp_path: Path):
        review = _unconverged(" — **已拒绝**：接口已存在", severity="P0")
        assert _errors(self._lint(tmp_path, review)) == []

    def test_p0_rejected_only_in_prose_stays_open(self, tmp_path: Path):
        review = _unconverged(" — 上游会返回 rejected", severity="P0")
        errors = _errors(self._lint(tmp_path, review))
        assert any("open P0" in m for m in errors)

    def test_risk_must_be_declared_in_the_plan(self, tmp_path: Path):
        errors = _errors(self._lint(tmp_path, _unconverged(" — **转为风险**：R7")))
        assert any("does not declare (R7)" in m for m in errors)

    def test_risk_without_an_id_is_an_error(self, tmp_path: Path):
        errors = _errors(self._lint(tmp_path, _unconverged(" — **转为风险**：以后再说")))
        assert any("no R<n> cited" in m for m in errors)

    def test_round_without_readable_findings_stays_open(self, tmp_path: Path):
        review = _unconverged("").replace("- [P1] ", "- 问题：")
        errors = _errors(self._lint(tmp_path, review))
        assert any("lists no '- [P0]' / '- [P1]' finding" in m for m in errors)

    def test_outcomes_do_not_close_needs_user_decision(self, tmp_path: Path):
        review = _unconverged(" — **已修复**：补上").replace(
            "NEEDS_FIXES — one P1", "NEEDS_USER_DECISION — one P1"
        )
        errors = _errors(self._lint(tmp_path, review))
        assert any("plan review is not closed" in m for m in errors)


# ---------------------------------------------------------------------------
# --stage pre-review — the gate before a round checks only what can hold
# ---------------------------------------------------------------------------

REVIEW_NOT_STARTED = REVIEW_OK.split("## 方案审查")[0]


class TestPreReviewStage:
    def _lint(self, tmp_path: Path, review: str, plan: str = PLAN_OK, stage=None):
        work_dir = _work_dir(tmp_path, plan, review, ANALYSIS_REQS)
        return lint_work_dir(work_dir, stage or "pre-review")

    def test_passes_before_round_one(self, tmp_path: Path):
        """A finished plan nobody has reviewed yet has nothing to fix."""
        assert self._lint(tmp_path, REVIEW_NOT_STARTED) == []
        assert _errors(self._lint(tmp_path, REVIEW_NOT_STARTED, stage="final"))

    def test_passes_before_round_two(self, tmp_path: Path):
        review = REVIEW_COV.replace("PASS — 无阻塞问题。", "NEEDS_FIXES — 一处 P0。")
        assert self._lint(tmp_path, review) == []
        assert _errors(self._lint(tmp_path, review, stage="final"))

    def test_other_errors_still_fail(self, tmp_path: Path):
        plan = PLAN_OK.replace("**没解决的事**：无", "**没解决的事**：见 T9")
        review = REVIEW_NOT_STARTED.replace("| SC2 | 待核验 | |\n", "")
        errors = _errors(self._lint(tmp_path, review, plan))
        assert any("SC2" in m for m in errors)
        assert any("T9" in m for m in errors)

    def test_undeclared_requirement_still_fails(self, tmp_path: Path):
        review = REVIEW_COV.replace("| REQ2 |", "| REQ9 |")
        errors = _errors(self._lint(tmp_path, review))
        assert any("REQ9" in m for m in errors)

    def test_round_without_a_verdict_still_fails(self, tmp_path: Path):
        review = REVIEW_COV.replace("PASS — 无阻塞问题。", "还没写。")
        errors = _errors(self._lint(tmp_path, review))
        assert any("has no verdict" in m for m in errors)


# ---------------------------------------------------------------------------
# --code-map — changed files the map does not list
# ---------------------------------------------------------------------------

CODE_MAP_ROWS = [
    {"repository": "api", "path": "src/a.py", "symbols": "", "change": ""},
    {"repository": "api", "path": "api/src/b.py", "symbols": "", "change": ""},
    {"repository": "web", "path": "src/c.py", "symbols": "", "change": ""},
]


class TestParseNumstat:
    def test_paths_with_spaces_and_unicode(self):
        text = "1\t0\tsrc/a b.py\x003\t2\tdocs/说明.md\x00"
        assert parse_numstat(text) == ["src/a b.py", "docs/说明.md"]

    def test_binary_files_are_left_out(self):
        assert parse_numstat("-\t-\timg/logo.png\x00") == []

    def test_empty(self):
        assert parse_numstat("") == []


class TestCompareCodeMap:
    def _run(self, changed, touched=None, names=("api",)):
        return compare_code_map(
            CODE_MAP_ROWS, list(names), changed, touched or changed
        )

    def test_listed_files_match_with_or_without_the_repo_prefix(self):
        assert self._run(["src/a.py", "src/b.py"]) == ([], [])

    def test_unlisted_file_is_unmapped(self):
        assert self._run(["src/a.py", "src/b.py", "src/new.py"])[0] == ["src/new.py"]

    def test_another_repos_row_does_not_cover_the_file(self):
        assert self._run(["src/c.py"])[0] == ["src/c.py"]

    def test_same_file_name_in_another_directory_is_unmapped(self):
        assert self._run(["lib/a.py"])[0] == ["lib/a.py"]

    def test_row_the_diff_never_touched(self):
        assert self._run(["src/a.py"])[1] == ["api/src/b.py"]

    def test_deleted_file_counts_as_touched(self):
        changed, touched = ["src/a.py"], ["src/a.py", "src/b.py"]
        assert self._run(changed, touched) == ([], [])


class TestRepoNames:
    def test_workspace_relative_name_comes_first(self, tmp_path: Path):
        (tmp_path / "fullstack.json").write_text("{}", encoding="utf-8")
        repo = tmp_path / "packages" / "ui"
        work_dir = tmp_path / "docs" / "changes" / "feat" / "x"
        repo.mkdir(parents=True)
        work_dir.mkdir(parents=True)
        assert repo_names(repo, work_dir) == ["packages/ui", "ui"]

    def test_directory_name_outside_a_workspace(self, tmp_path: Path):
        repo = tmp_path / "api"
        repo.mkdir()
        assert repo_names(repo, tmp_path / "item") == ["api"]


class TestRunCodeMap:
    """The mode's output and exit codes; git itself is stubbed out."""

    def _run(self, tmp_path: Path, monkeypatch, changed, touched, commits=None):
        monkeypatch.setattr(
            plan_lint, "_changed_files", lambda *_: (changed, touched)
        )
        repo = tmp_path / "api"
        repo.mkdir(exist_ok=True)
        return plan_lint.run_code_map(repo, tmp_path, commits)

    def test_unmapped_file_fails(self, tmp_path: Path, monkeypatch, capsys):
        _work_dir(tmp_path, PLAN_OK, REVIEW_OK)
        new = ["src/preferences/dark_mode.py", "src/new.py"]
        assert self._run(tmp_path, monkeypatch, new, new) == 1
        out = capsys.readouterr().out.splitlines()
        assert out[:2] == ["STATUS=FAIL", "CHANGED=2  UNMAPPED=1"]
        assert out[2:] == ["UNMAPPED: api | src/new.py"]

    def test_express_record_is_read(self, tmp_path: Path, monkeypatch, capsys):
        (tmp_path / "record.md").write_text(CODE_MAP_BLOCK, encoding="utf-8")
        listed = ["src/preferences/dark_mode.py"]
        assert self._run(tmp_path, monkeypatch, listed, listed) == 0
        assert capsys.readouterr().out.startswith("STATUS=PASS")

    def test_untouched_rows_only_with_a_range(
        self, tmp_path: Path, monkeypatch, capsys
    ):
        _work_dir(tmp_path, PLAN_OK, REVIEW_OK)
        assert self._run(tmp_path, monkeypatch, [], ["img/a.png"]) == 0
        assert "UNTOUCHED" not in capsys.readouterr().out
        assert self._run(tmp_path, monkeypatch, [], ["img/a.png"], "a...b") == 0
        out = capsys.readouterr().out
        assert "UNTOUCHED: api | src/preferences/dark_mode.py" in out

    def test_nothing_to_compare_is_not_a_pass(
        self, tmp_path: Path, monkeypatch, capsys
    ):
        _work_dir(tmp_path, PLAN_OK, REVIEW_OK)
        assert self._run(tmp_path, monkeypatch, [], []) == 2
        assert "nothing is staged" in capsys.readouterr().err

    def test_missing_map_exits_2(self, tmp_path: Path, monkeypatch, capsys):
        _work_dir(tmp_path, PLAN_NO_CODE_MAP, REVIEW_OK)
        assert self._run(tmp_path, monkeypatch, ["a.py"], ["a.py"]) == 2
        assert "no Code Map table" in capsys.readouterr().err
