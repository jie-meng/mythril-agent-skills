"""Tests for the shared work-tracking document linter (plan_lint.py).

Covers Success-Criteria ↔ Evidence-row reconciliation, plan-review closure
and round numbering, task-id references (review→plan and plan→task-list),
placeholder detection, the Code
Map reverse index, the per-round document-sync attestation, the summary's
freshness against the newest plan-review round, and the CLI
contract (lint mode and `--find` lookup mode) used by the fullstack
skills.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from mythril_agent_skills.shared.plan.plan_lint import (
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
    parse_plan_review_rounds,
    parse_req_ids,
    parse_sc_ids,
    parse_task_ids,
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
# Check 10 — document-sync attestation
# ---------------------------------------------------------------------------

ATTESTATION = (
    "**文档同步**：`analysis.md` —— 目标架构图随之更新；"
    "`plan.md` —— 无（仅实现细节）；`progress.md` —— 新增当日条目；"
    "`review.md` —— 本节"
)


def _code_round(repo: str, round_no: int, attestation: str = "") -> str:
    """One `## 代码审查` section, optionally carrying the attestation."""
    return (
        f"\n## 代码审查 — {repo} — 第 {round_no} 轮 — 2026-09-2{round_no}\n\n"
        "### 结论\n\nPASS — 无阻塞。\n\n"
        "### 提交记录\n\n| Hash | Message |\n|---|---|\n| `abc1234` | feat: x |\n\n"
        "### 文档同步\n\n" + (attestation + "\n" if attestation else "")
    )


class TestDocumentSync:
    def test_plan_only_item_is_silent(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, REVIEW_OK))
        assert not [f for f in findings if "文档同步" in f.message]

    def test_newest_round_without_attestation_is_a_warning(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_OK + _code_round("api", 1))
        )
        assert any(
            "newest code review round" in m for m in _warnings(findings)
        )

    def test_older_rounds_are_not_back_filled(self, tmp_path: Path):
        # two rounds, neither attested: only the newest is demanded
        review = REVIEW_OK + _code_round("api", 1) + _code_round("api", 2)
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        missing = [m for m in _warnings(findings) if "文档同步" in m]
        assert len(missing) == 1
        assert "第 2 轮" in missing[0]

    def test_earlier_rounds_need_no_backfill(self, tmp_path: Path):
        review = REVIEW_OK + _code_round("api", 1) + _code_round("api", 2, ATTESTATION)
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        assert not [f for f in findings if "文档同步" in f.message]

    def test_round_after_the_first_attestation_must_attest(self, tmp_path: Path):
        review = (
            REVIEW_OK
            + _code_round("api", 1, ATTESTATION)
            + _code_round("web", 1)
            + _code_round("web", 2)
        )
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        errors = _warnings(findings)
        assert any(
            "changes code but carries no" in m and "web — 第 1 轮" in m
            for m in errors
        )
        assert any("newest code review round" in m for m in errors)

    def test_attestation_naming_three_of_four_is_a_warning(self, tmp_path: Path):
        partial = ATTESTATION.replace("`progress.md` —— 新增当日条目；", "")
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_OK + _code_round("api", 1, partial))
        )
        errors = _warnings(findings)
        assert any("omits progress.md" in m for m in errors)

    def test_heading_without_line_is_not_an_attestation(self, tmp_path: Path):
        review = REVIEW_OK + _code_round("api", 1).replace(
            "### 文档同步\n\n", "### 文档同步\n\n本轮改了些东西。\n\n"
        )
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        assert any(
            "newest code review round" in m for m in _warnings(findings)
        )


# ---------------------------------------------------------------------------
# Check 14 — repo skills index
# ---------------------------------------------------------------------------

REPO_SKILLS_LINE = (
    "### 仓库技能\n\n"
    "**仓库技能**：deploy-helper、release-helper —— deploy-helper 与本轮相关并已加载\n\n"
)


def _workspace_work_dir(tmp_path: Path, skills: list[str]) -> Path:
    """Create a work dir inside a workspace whose `api` repo ships skills."""
    root = tmp_path / "ws"
    work = root / "docs" / "changes" / "fix" / "demo"
    work.mkdir(parents=True)
    (root / "fullstack.json").write_text(
        '{"docs_dir": "docs"}', encoding="utf-8"
    )
    for skill in skills:
        skill_md = root / "api" / ".agents" / "skills" / skill / "SKILL.md"
        skill_md.parent.mkdir(parents=True)
        skill_md.write_text(f"---\nname: {skill}\n---\n", encoding="utf-8")
    return work


def _lint_in_workspace(work: Path, review: str) -> list:
    (work / "plan.md").write_text(PLAN_OK, encoding="utf-8")
    (work / "review.md").write_text(review, encoding="utf-8")
    return lint_work_dir(work)


class TestRepoSkills:
    def test_missing_line_is_a_warning(self, tmp_path: Path):
        work = _workspace_work_dir(tmp_path, ["deploy-helper", "release-helper"])
        review = REVIEW_OK + _code_round("api", 1, ATTESTATION)
        errors = _warnings(_lint_in_workspace(work, review))
        assert any(
            "Repo Skills" in message and "deploy-helper" in message
            for message in errors
        )

    def test_line_covering_every_indexed_skill_passes(self, tmp_path: Path):
        work = _workspace_work_dir(tmp_path, ["deploy-helper", "release-helper"])
        review = (
            REVIEW_OK
            + _code_round("api", 1, ATTESTATION)
            + REPO_SKILLS_LINE
        )
        errors = _errors(_lint_in_workspace(work, review))
        assert not [message for message in errors if "Repo Skills" in message]

    def test_partial_line_names_the_missing_skill(self, tmp_path: Path):
        work = _workspace_work_dir(tmp_path, ["deploy-helper", "release-helper"])
        partial = "### 仓库技能\n\n**仓库技能**：deploy-helper —— 已加载\n\n"
        review = REVIEW_OK + _code_round("api", 1, ATTESTATION) + partial
        errors = _warnings(_lint_in_workspace(work, review))
        assert any("release-helper" in message for message in errors)

    def test_repo_without_skills_is_silent(self, tmp_path: Path):
        work = _workspace_work_dir(tmp_path, [])
        review = REVIEW_OK + _code_round("api", 1, ATTESTATION)
        errors = _errors(_lint_in_workspace(work, review))
        assert not [message for message in errors if "Repo Skills" in message]

    def test_legacy_heading_repo_is_recognized(self, tmp_path: Path):
        work = _workspace_work_dir(tmp_path, ["deploy-helper"])
        review = (
            REVIEW_OK
            + "\n## api — Review Round 1 — 2026-09-21\n\n### 结论\n\nPASS\n\n"
            + "### 文档同步\n\n"
            + ATTESTATION
            + "\n"
        )
        errors = _warnings(_lint_in_workspace(work, review))
        assert any(
            "Repo Skills" in message and "deploy-helper" in message
            for message in errors
        )

    def test_work_dir_outside_a_workspace_is_silent(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(tmp_path, PLAN_OK, REVIEW_OK + _code_round("api", 1, ATTESTATION))
        )
        assert not [
            message
            for message in _errors(findings)
            if "Repo Skills" in message
        ]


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

ATTESTATION_WRAPPED = (
    "**文档同步**：`analysis.md` —— 目标架构图随之更新；\n"
    "`plan.md` —— 无（仅实现细节）；`progress.md` —— 新增当日条目；\n"
    "`review.md` —— 本节\n"
)
ATTESTATION_NAMES_ONLY = (
    "**文档同步**：`analysis.md` `plan.md` `progress.md` `review.md`"
)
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


class TestAttestationFormat:
    def test_template_wrapped_paragraph_is_read(self, tmp_path: Path):
        """The shipped template soft-wraps its clauses; that must count."""
        findings = lint_work_dir(
            _work_dir(
                tmp_path,
                PLAN_OK,
                REVIEW_OK + _code_round("api", 1, ATTESTATION_WRAPPED),
            )
        )
        assert not [f for f in findings if "文档同步" in f.message]

    def test_four_bare_names_are_not_an_answer(self, tmp_path: Path):
        findings = lint_work_dir(
            _work_dir(
                tmp_path,
                PLAN_OK,
                REVIEW_OK + _code_round("api", 1, ATTESTATION_NAMES_ONLY),
            )
        )
        assert any("no clause" in m for m in _warnings(findings))

    def test_legacy_review_round_heading_is_still_a_code_round(
        self, tmp_path: Path
    ):
        """A follow-up round inherits the item's own heading style."""
        review = (
            REVIEW_OK
            + "\n## api — Review Round 3 — 2026-09-28\n\n"
            "### Verdict\n\nPASS — no blockers.\n"
        )
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        named = [m for m in _warnings(findings) if "newest code review round" in m]
        assert named and "Review Round 3" in named[0]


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


class TestAttestationLocation:
    """A round that only quotes the label has not attested anything."""

    QUOTING_TABLE = (
        "\n## 代码审查 — api — 第 5 轮 — 2026-09-28\n\n"
        "### 结论\n\nPASS — 无阻塞。\n\n"
        "| # | 缺陷 | 证据 |\n|---|---|---|\n"
        "| D2 | 空话可满足声明 | `**文档同步**：analysis.md plan.md progress.md "
        "review.md` → PASS |\n"
    )

    def test_table_quote_does_not_count_as_attestation(self, tmp_path: Path):
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, REVIEW_OK + self.QUOTING_TABLE))
        named = [m for m in _warnings(findings) if "newest code review round" in m]
        assert named and "第 5 轮" in named[0]

    def test_real_paragraph_after_a_quoting_table_is_read(self, tmp_path: Path):
        review = (
            REVIEW_OK
            + self.QUOTING_TABLE
            + "\n### 文档同步\n\n"
            + ATTESTATION_WRAPPED
        )
        findings = lint_work_dir(_work_dir(tmp_path, PLAN_OK, review))
        assert not [f for f in findings if "文档同步" in f.message]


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
# Check 12 — plan.md's summary reflects the newest plan-review round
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

    def test_code_review_round_ends_the_check(self, tmp_path: Path):
        # Once code review starts, the status line reports implementation and
        # the live plan-review position is review.md's status overview — a
        # summary that no longer names the round is not drift.
        findings = lint_work_dir(
            _work_dir(
                tmp_path,
                PLAN_STALE_SUMMARY,
                REVIEW_TWO_ROUNDS + _code_round("api", 1, ATTESTATION),
            )
        )
        assert not [m for m in _errors(findings) if "newest plan-review" in m]


# ---------------------------------------------------------------------------
# Check 13 — the same-loop plan-review pass count in the status overview
# ---------------------------------------------------------------------------


def _plan_for_round(total: int) -> str:
    """PLAN_OK whose summary names the final plan-review round."""
    return PLAN_OK.replace(
        FRESH_STATUS,
        f"**状态**：第 {total} 轮方案审查 PASS，规划完成。",
    )


def _review_with_loop_line(rounds_line: str, total: int) -> str:
    """A review with `total` closed rounds and `rounds_line` in its overview."""
    review = REVIEW_OK
    for number in range(2, total + 1):
        review += (
            f"\n## 方案审查 — 第 {number} 轮 — 2026-09-2{number}\n\n"
            "### 结论\n\nPASS — no blocking findings.\n"
        )
    overview = (
        "## 状态速览\n\n"
        f"**最新结论**：方案审查 PASS（第 {total} 轮）\n\n"
        f"**审查轮次**：{rounds_line}\n\n"
        "**活风险**：无\n\n"
        "**待决策**：无\n\n"
    )
    return review.replace("# 审查：demo\n\n", "# 审查：demo\n\n" + overview, 1)


class TestLoopCap:
    def _findings(self, tmp_path: Path, rounds_line: str, total: int):
        return lint_work_dir(
            _work_dir(
                tmp_path,
                _plan_for_round(total),
                _review_with_loop_line(rounds_line, total),
            )
        )

    def test_four_passes_in_one_loop_warn(self, tmp_path: Path):
        findings = self._findings(
            tmp_path, "方案审查 4 轮（同一循环，上限 3 轮）", 4
        )
        assert _errors(findings) == []
        assert any(
            "one loop" in m and "cap 3" in m for m in _warnings(findings)
        )

    def test_range_of_three_same_loop_passes_stays_silent(
        self, tmp_path: Path
    ):
        findings = self._findings(
            tmp_path, "方案审查 4 轮（第 2–4 轮同一循环，上限 3 轮）", 4
        )
        assert not any("one loop" in m for m in _warnings(findings))

    def test_full_width_tilde_range_stays_silent(self, tmp_path: Path):
        # CJK input methods emit U+FF5E for the range dash.
        findings = self._findings(
            tmp_path, "方案审查 4 轮（第 2～4 轮同一循环，上限 3 轮）", 4
        )
        assert _errors(findings) == []
        assert not any("one loop" in m for m in _warnings(findings))

    def test_full_width_hyphen_range_stays_silent(self, tmp_path: Path):
        # CJK input methods emit U+FF0D for the range dash.
        findings = self._findings(
            tmp_path, "方案审查 4 轮（第 2－4 轮同一循环，上限 3 轮）", 4
        )
        assert _errors(findings) == []
        assert not any("one loop" in m for m in _warnings(findings))

    def test_three_same_loop_passes_stay_silent(self, tmp_path: Path):
        findings = self._findings(
            tmp_path, "方案审查 3 轮（同一循环，已达上限 3 轮）", 3
        )
        assert not any("one loop" in m for m in _warnings(findings))

    def test_total_four_without_the_annotation_stays_silent(
        self, tmp_path: Path
    ):
        findings = self._findings(tmp_path, "方案审查 4 轮。", 4)
        assert not any("one loop" in m for m in _warnings(findings))

    def test_english_range_stays_silent(self, tmp_path: Path):
        findings = self._findings(
            tmp_path,
            "plan review 4 rounds (rounds 2–4 same loop, cap 3)",
            4,
        )
        assert not any("one loop" in m for m in _warnings(findings))

    def test_english_four_same_loop_passes_warn(self, tmp_path: Path):
        findings = self._findings(
            tmp_path, "plan review 4 rounds (same loop, cap 3)", 4
        )
        assert any(
            "one loop" in m and "cap 3" in m for m in _warnings(findings)
        )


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

PASS — 夜间静默已实现。

### 文档同步

**文档同步**：`analysis.md` —— 追加 REQ3；`plan.md` —— 新增 SC3；
`progress.md` —— 新条目；`review.md` —— 本轮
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
        """REQ3 named in the Document Sync line is not a matrix row."""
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
