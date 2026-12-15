"""Tests for the shared express-record linter (record_lint.py).

Covers the work-kind detector that routes archive (express vs planned),
the plan-stage gate written before any code, the done-stage gate written
after it, user-acceptance parsing, and the CLI contract used by
fullstack-express and fullstack-archive.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mythril_agent_skills.shared.express import record_lint
from mythril_agent_skills.shared.express.record_lint import (
    acceptance_state,
    has_diagram_or_exemption,
    latest_verdict,
    lint_record,
    main,
    parse_code_map_rows,
    parse_criteria_ids,
    parse_verification_rows,
    review_rounds,
    work_kind,
)
from mythril_agent_skills.shared.plan import plan_lint

PLAN_HALF_ZH = """# 空语音消息点击播放崩溃

**类型**：fix ｜ **形式**：express

## 涉及仓库

| 仓库 | 分支 | 本仓改动 | 提交 | PR |
|------|------|---------|------|----|
| robo-app | fix/Voice-Empty-Playback | 空 URL 提前返回 | 待实现 | 待实现 |

## 需求原文

- REQ1 — 「点开一条没有音频的语音消息，App 直接闪退」（来源：对话）

## 根因

`VoicePlayer.load()` 把空 URL 交给 `NativePlayer.prepare()`（`crash.log:212`）。

## 方案

`VoicePlayer.load()` 遇到空 URL 返回 `EMPTY`。

**不包含**：服务端补全空 URL。

```mermaid
sequenceDiagram
    participant L as MessageList
    participant P as VoicePlayer.load()
    L->>P: 播放 audioUrl
    P-->>L: 返回 EMPTY
```

## 成功标准

- SC1 — 空 URL 的语音消息点击后不崩溃

## 代码地图（Code Map）

| 仓库 | 路径 | 符号 | 改了什么 |
|------|------|------|---------|
| robo-app | `src/voice/VoicePlayer.kt` | `VoicePlayer.load` | 空 URL 提前返回 |
"""

DONE_HALF_ZH = """
## 验证

| 成功标准 | 结果 | 证据 |
|----------|------|------|
| SC1 | ✅ 通过 | `VoicePlayerTest.emptyUrl` PASS |

**测试**：`./gradlew test` → passed
**代码审查**：
- 第 1 轮（2026-11-29）：NEEDS_FIXES —— 缺少 null 分支
- 第 2 轮（2026-11-29）：PASS —— 已覆盖

## 变更记录

### 2026-11-29 — 实现

**结果**：已提交，等待验收。

## 用户验收

**状态**：待验收
"""

RECORD_ZH = (
    PLAN_HALF_ZH.replace("| 待实现 | 待实现 |", "| a1b2c3d | https://example.com/pr/1 |")
    + DONE_HALF_ZH
)

RECORD_EN = """# Empty voice message crashes on play

**Type**: fix | **Form**: express

## Repositories

| Repo | Branch | What changes here | Commit | PR |
|------|--------|-------------------|--------|----|
| `app/` | fix/Empty-Voice | guard an empty URL | 9f8e7d6 | — (trunk) |

## Original Requirements

- REQ1 — "tapping a voice message with no audio crashes the app"

## Current State

Playback hands an empty URL to the native player.

## Approach

Return early on an empty URL.

**Diagram**: n/a — a single guard clause

## Success Criteria

- SC1 — an empty URL no longer crashes

## Code Map

| Repository | Path | Symbols | Change |
|------------|------|---------|--------|
| app | `src/Player.kt` | `load` | guard |

## Verification

| Success Criterion | Result | Evidence |
|-------------------|--------|----------|
| SC1 | ✅ Pass | `PlayerTest.empty` |

**Code Review**:
- Round 1 (2026-11-29): PASS_WITH_RISKS — device check not run

## Change Log

### 2026-11-29 — Implemented

**Result**: committed.

## User Acceptance

**Status**: Accepted (2026-11-30) — "works on my phone"
"""


def _errors(text: str, stage: str = "done") -> list[str]:
    return [f.message for f in lint_record(text, stage).findings if f.level == "ERROR"]


def _warnings(text: str, stage: str = "done") -> list[str]:
    return [f.message for f in lint_record(text, stage).findings if f.level == "WARN"]


class TestWorkKind:
    def test_record_only_is_express(self, tmp_path: Path):
        (tmp_path / "record.md").write_text("x", encoding="utf-8")
        assert work_kind(tmp_path) == "express"

    def test_plan_only_is_full(self, tmp_path: Path):
        (tmp_path / "plan.md").write_text("x", encoding="utf-8")
        (tmp_path / "analysis.md").write_text("x", encoding="utf-8")
        assert work_kind(tmp_path) == "full"

    def test_both_is_a_conflict(self, tmp_path: Path):
        (tmp_path / "record.md").write_text("x", encoding="utf-8")
        (tmp_path / "plan.md").write_text("x", encoding="utf-8")
        assert work_kind(tmp_path) == "conflict"

    def test_neither_is_unknown(self, tmp_path: Path):
        (tmp_path / "progress.md").write_text("x", encoding="utf-8")
        assert work_kind(tmp_path) == "unknown"


class TestPlanStage:
    def test_complete_plan_half_passes(self):
        assert _errors(PLAN_HALF_ZH, "plan") == []

    def test_plan_stage_ignores_the_unwritten_half(self):
        assert lint_record(PLAN_HALF_ZH, "plan").acceptance == "missing"
        assert _errors(PLAN_HALF_ZH, "plan") == []

    def test_requirements_need_req_ids(self):
        text = PLAN_HALF_ZH.replace("- REQ1 — ", "- ")
        assert any("REQ<n>" in e for e in _errors(text, "plan"))

    def test_missing_context_section_fails(self):
        text = PLAN_HALF_ZH.replace("## 根因", "## 背景")
        assert any("根因" in e for e in _errors(text, "plan"))

    def test_current_state_heading_counts_as_context(self):
        text = PLAN_HALF_ZH.replace("## 根因", "## 现状")
        assert _errors(text, "plan") == []

    def test_approach_without_diagram_or_exemption_fails(self):
        start = PLAN_HALF_ZH.index("```mermaid")
        end = PLAN_HALF_ZH.index("```\n", start + 3) + 4
        text = PLAN_HALF_ZH[:start] + PLAN_HALF_ZH[end:]
        assert any("mermaid" in e for e in _errors(text, "plan"))

    def test_exemption_with_reason_replaces_the_diagram(self):
        start = PLAN_HALF_ZH.index("```mermaid")
        end = PLAN_HALF_ZH.index("```\n", start + 3) + 4
        text = (
            PLAN_HALF_ZH[:start] + "**图**：不适用——纯文案改动\n" + PLAN_HALF_ZH[end:]
        )
        assert _errors(text, "plan") == []

    def test_exemption_without_reason_fails(self):
        start = PLAN_HALF_ZH.index("```mermaid")
        end = PLAN_HALF_ZH.index("```\n", start + 3) + 4
        text = PLAN_HALF_ZH[:start] + "**图**：不适用\n" + PLAN_HALF_ZH[end:]
        assert any("mermaid" in e for e in _errors(text, "plan"))

    def test_criteria_need_sc_items(self):
        text = PLAN_HALF_ZH.replace("- SC1 — ", "- ")
        assert any("SC<n>" in e for e in _errors(text, "plan"))

    def test_code_map_needs_a_row(self):
        text = PLAN_HALF_ZH.split("| robo-app | `src")[0]
        assert any("Code Map has no data row" in e for e in _errors(text, "plan"))

    def test_missing_code_map_fails(self):
        text = PLAN_HALF_ZH.split("## 代码地图")[0]
        assert any("代码地图" in e for e in _errors(text, "plan"))

    def test_template_hole_warns(self):
        text = PLAN_HALF_ZH.replace(
            "`VoicePlayer.load()` 遇到空 URL 返回 `EMPTY`。", "<一到三句：最小改动>"
        )
        assert any("template placeholder" in w for w in _warnings(text, "plan"))

    def test_generic_type_is_not_a_template_hole(self):
        text = PLAN_HALF_ZH.replace("返回 `EMPTY`", "返回 Promise<void>")
        assert not any("template placeholder" in w for w in _warnings(text, "plan"))

    def test_english_template_hole_warns(self):
        text = RECORD_EN.replace(
            "Return early on an empty URL.", "<One to three sentences: the change.>"
        )
        assert any("template placeholder" in w for w in _warnings(text, "plan"))

    def test_code_span_is_not_a_template_hole(self):
        text = RECORD_EN.replace(
            "Return early on an empty URL.", "Return `Map<String, Int>` early."
        )
        assert not any("template placeholder" in w for w in _warnings(text, "plan"))

    def test_one_repo_plan_passes(self):
        assert _errors(PLAN_HALF_ZH, "plan") == []

    def test_missing_repositories_table_fails(self):
        start = PLAN_HALF_ZH.index("## 涉及仓库")
        end = PLAN_HALF_ZH.index("## 需求原文")
        text = PLAN_HALF_ZH[:start] + PLAN_HALF_ZH[end:]
        assert any("涉及仓库" in e for e in _errors(text, "plan"))

    def test_legacy_header_repo_warns_instead(self):
        start = PLAN_HALF_ZH.index("## 涉及仓库")
        end = PLAN_HALF_ZH.index("## 需求原文")
        text = PLAN_HALF_ZH[:start] + PLAN_HALF_ZH[end:]
        text = text.replace("**形式**：express", "**形式**：express ｜ **仓库**：robo-app")
        assert _errors(text, "plan") == []
        assert any("legacy record" in w for w in _warnings(text, "plan"))

    def test_several_repos_pass(self):
        text = PLAN_HALF_ZH.replace(
            "| robo-app | fix/Voice-Empty-Playback |",
            "| robo-server | fix/Voice-Empty-Playback | 返回空 URL 标记 | 待实现 | 待实现 |\n"
            "| robo-app | fix/Voice-Empty-Playback |",
        ) + "| robo-server | `api/voice.py` | `get_voice` | 标记空 URL |\n"
        assert _errors(text, "plan") == []
        assert _warnings(text, "plan") == []

    def test_code_map_repo_not_in_table_fails(self):
        text = PLAN_HALF_ZH + "| robo-server | `api/voice.py` | `get_voice` | x |\n"
        assert any("does not list" in e for e in _errors(text, "plan"))

    def test_table_repo_without_code_map_rows_warns(self):
        text = PLAN_HALF_ZH.replace(
            "| robo-app | fix/Voice-Empty-Playback |",
            "| robo-server | fix/X | y | 待实现 | 待实现 |\n"
            "| robo-app | fix/Voice-Empty-Playback |",
        )
        assert _errors(text, "plan") == []
        assert any("'robo-server' but no Code Map row" in w for w in _warnings(text, "plan"))

    def test_code_map_row_without_repo_fails(self):
        text = PLAN_HALF_ZH.replace("| robo-app | `src", "|  | `src")
        assert any("names no repo" in e for e in _errors(text, "plan"))

    def test_repo_match_ignores_backticks_and_slash(self):
        assert _errors(RECORD_EN, "plan") == []

    def test_pending_commit_fails_when_done(self):
        text = PLAN_HALF_ZH + DONE_HALF_ZH
        assert any("has no commit" in e for e in _errors(text))

    def test_pending_commit_is_fine_in_plan(self):
        assert not any("has no commit" in e for e in _errors(PLAN_HALF_ZH, "plan"))

    def test_no_git_dash_counts_as_commit(self):
        text = PLAN_HALF_ZH.replace("| 待实现 | 待实现 |", "| — | — |") + DONE_HALF_ZH
        assert not any("has no commit" in e for e in _errors(text))

    def test_tbd_warns(self):
        text = PLAN_HALF_ZH.replace("- SC1 — 空 URL", "- SC1 — TBD 空 URL")
        assert any("TBD" in w for w in _warnings(text, "plan"))


class TestDoneStage:
    def test_complete_record_passes(self):
        assert _errors(RECORD_ZH) == []
        assert _errors(RECORD_EN) == []

    def test_plan_half_alone_fails_done_stage(self):
        errors = _errors(PLAN_HALF_ZH)
        assert any("验证" in e for e in errors)
        assert any("变更记录" in e for e in errors)
        assert any("用户验收" in e for e in errors)

    def test_criterion_without_verification_row_fails(self):
        text = RECORD_ZH.replace(
            "- SC1 — 空 URL 的语音消息点击后不崩溃",
            "- SC1 — 空 URL 的语音消息点击后不崩溃\n- SC2 — 显示失效提示",
        )
        assert any("SC2 has no Verification row" in e for e in _errors(text))

    def test_failed_criterion_fails(self):
        text = RECORD_ZH.replace("| SC1 | ✅ 通过 |", "| SC1 | ❌ 未通过 |")
        assert any("SC1 is ❌" in e for e in _errors(text))

    def test_skipped_criterion_only_warns(self):
        text = RECORD_ZH.replace("| SC1 | ✅ 通过 |", "| SC1 | ⚠️ 跳过 |")
        assert _errors(text) == []
        assert any("SC1 is ⚠️" in w for w in _warnings(text))

    def test_unmarked_result_fails(self):
        text = RECORD_ZH.replace("| SC1 | ✅ 通过 |", "| SC1 | 通过 |")
        assert any("use ✅ / ❌ / ⚠️" in e for e in _errors(text))

    def test_newest_verdict_must_close(self):
        text = RECORD_ZH.replace(
            "- 第 2 轮（2026-11-29）：PASS —— 已覆盖\n", ""
        )
        assert any("NEEDS_FIXES" in e for e in _errors(text))

    def test_missing_verdict_fails(self):
        text = RECORD_ZH.replace("NEEDS_FIXES", "待修").replace("：PASS", "：通过")
        assert any("no code-review verdict" in e for e in _errors(text))

    def test_change_log_needs_a_dated_entry(self):
        text = RECORD_ZH.replace("### 2026-11-29 — 实现", "### 实现")
        assert any("YYYY-MM-DD" in e for e in _errors(text))

    def test_glob_code_map_row_fails(self):
        text = RECORD_ZH.replace("`src/voice/VoicePlayer.kt`", "`src/voice/*.kt`")
        assert any("glob" in e for e in _errors(text))

    def test_absolute_code_map_row_fails(self):
        text = RECORD_ZH.replace(
            "`src/voice/VoicePlayer.kt`", "`/Users/me/robo-app/src/voice/VoicePlayer.kt`"
        )
        assert any("not repo-relative" in e for e in _errors(text))

    def test_pending_acceptance_is_not_an_error(self):
        result = lint_record(RECORD_ZH)
        assert result.acceptance == "pending"
        assert _errors(RECORD_ZH) == []

    def test_unknown_stage_raises(self):
        with pytest.raises(ValueError):
            lint_record(RECORD_ZH, "archive")


ROUND_2_ZH = "- 第 2 轮（2026-11-29）：PASS —— 已覆盖\n"


class TestRoundClosedByOutcomes:
    """A `NEEDS_FIXES` round closes when every finding says how it ended."""

    def _record(self, *findings: str) -> str:
        assert ROUND_2_ZH in RECORD_ZH
        return RECORD_ZH.replace(
            ROUND_2_ZH, "".join(f"  - {finding}\n" for finding in findings)
        )

    def test_fixed_p1_closes(self):
        text = self._record(
            "[P1] `VoicePlayer.kt:41` — 缺少 null 分支 — "
            "**已修复**：提前返回；`emptyUrl` 测试 PASS"
        )
        assert _errors(text) == []
        # The verdict stays what the reviewer wrote, whatever a fix quotes.
        assert lint_record(text).verdict == "NEEDS_FIXES"

    def test_rejected_p1_closes(self):
        text = self._record("[P1] 缺少 null 分支 — **已拒绝**：调用方已保证非空")
        assert _errors(text) == []

    def test_english_labels_close(self):
        text = self._record(
            "[P1] a — **Fixed**: guard added; `empty` test",
            "[P1] b — **Rejected**: the caller guarantees it",
        )
        assert _errors(text) == []

    def test_p2_needs_no_outcome(self):
        text = self._record("[P1] a — **已修复**：x", "[P2] 命名可以更清楚")
        assert _errors(text) == []

    def test_p1_without_outcome_fails(self):
        text = self._record("[P1] a — **已修复**：x", "[P1] 缺少 null 分支")
        assert [e for e in _errors(text) if "states no outcome" in e]

    def test_fixed_p0_still_needs_a_round(self):
        text = self._record("[P0] 会丢数据 — **已修复**：加了事务")
        assert any("open P0" in e for e in _errors(text))

    def test_rejected_p0_closes(self):
        text = self._record("[P0] 会丢数据 — **已拒绝**：该表只读")
        assert _errors(text) == []

    def test_risk_warns_and_needs_a_reason(self):
        text = self._record("[P1] 极端并发下会重复提示 — **转为风险**：用户接受")
        assert _errors(text) == []
        assert any("only the user can accept" in w for w in _warnings(text))
        empty = self._record("[P1] 极端并发下会重复提示 — **转为风险**：")
        assert any("states no outcome" in e for e in _errors(empty))

    def test_findings_of_an_older_round_do_not_count(self):
        text = RECORD_ZH.replace(
            ROUND_2_ZH,
            "  - [P1] a — **已修复**：x\n- 第 2 轮（2026-11-29）：NEEDS_FIXES —— 又一处\n",
        )
        assert any("no '- [P0]' / '- [P1]' finding" in e for e in _errors(text))

    def test_fail_verdict_never_closes(self):
        text = self._record("[P1] a — **已修复**：x").replace(
            "：NEEDS_FIXES", "：FAIL"
        )
        assert any("only PASS / PASS_WITH_RISKS" in e for e in _errors(text))

    def test_round_without_a_verdict_fails(self):
        text = RECORD_ZH.replace("：PASS —— 已覆盖", "：已覆盖")
        assert any("newest review round states no" in e for e in _errors(text))

    def test_rounds_are_split_oldest_first(self):
        rounds = review_rounds(RECORD_ZH)
        assert [r.splitlines()[0][:7] for r in rounds] == ["- 第 1 轮", "- 第 2 轮"]


class TestOutcomeLabelsMatchPlanLint:
    """`review.md` and `record.md` close findings with the same labels.

    fullstack-archive bundles record_lint.py without plan_lint.py, so the
    parsing is duplicated; this keeps both copies saying the same thing.
    """

    @pytest.mark.parametrize(
        "name",
        [
            "FIXED_RE",
            "REJECTED_RE",
            "BECAME_RISK_RE",
            "FINDING_START_RE",
            "LIST_ITEM_RE",
        ],
    )
    def test_patterns_are_identical(self, name: str):
        ours, theirs = getattr(record_lint, name), getattr(plan_lint, name)
        assert (ours.pattern, ours.flags) == (theirs.pattern, theirs.flags)

    def test_findings_are_read_the_same_way(self):
        body = (
            "- Round 1: NEEDS_FIXES — two\n"
            "  - [P1] a wrapped\n    line — **Fixed**: x\n"
            "  - [P0] b\n    - **Rejected**: y\n"
            "\n**Left open**: — \n"
        )
        assert record_lint.parse_findings(body) == plan_lint.parse_findings(body)


class TestParsers:
    def test_acceptance_states(self):
        assert acceptance_state(RECORD_ZH) == "pending"
        assert acceptance_state(RECORD_EN) == "accepted"
        assert acceptance_state(PLAN_HALF_ZH) == "missing"
        accepted = RECORD_ZH.replace(
            "**状态**：待验收", "**状态**：已通过（2026-11-30）——「没问题了」"
        )
        assert acceptance_state(accepted) == "accepted"

    def test_acceptance_without_status_line_is_missing(self):
        text = RECORD_ZH.replace("**状态**：待验收", "还没测")
        assert acceptance_state(text) == "missing"

    def test_latest_verdict_takes_the_newest_round(self):
        assert latest_verdict(RECORD_ZH) == "PASS"
        assert latest_verdict(RECORD_EN) == "PASS_WITH_RISKS"

    def test_verdict_inside_the_evidence_table_is_ignored(self):
        text = RECORD_ZH.replace(
            "- 第 2 轮（2026-11-29）：PASS —— 已覆盖\n", ""
        ).replace("`VoicePlayerTest.emptyUrl` PASS", "PASS")
        assert latest_verdict(text) == "NEEDS_FIXES"

    def test_code_map_rows(self):
        rows = parse_code_map_rows(RECORD_ZH)
        assert rows == [
            {
                "repository": "robo-app",
                "path": "src/voice/VoicePlayer.kt",
                "symbols": "VoicePlayer.load",
                "change": "空 URL 提前返回",
            }
        ]
        assert parse_code_map_rows("# no map\n") is None

    def test_criteria_ids_in_order(self):
        text = "## 成功标准\n\n- SC2 — b\n- SC1 — a\n  - SC9 sub-point\n"
        assert parse_criteria_ids(text) == ["SC2", "SC1"]

    def test_verification_rows(self):
        assert parse_verification_rows(RECORD_EN) == {"SC1": "✅ Pass"}

    def test_diagram_detection(self):
        assert has_diagram_or_exemption("```mermaid\nflowchart LR\n```") == (True, False)
        assert has_diagram_or_exemption("**Diagram**: n/a — copy only") == (False, True)
        assert has_diagram_or_exemption("**Diagram**: n/a") == (False, False)


class TestCli:
    def _work(self, tmp_path: Path, text: str) -> Path:
        work = tmp_path / "changes" / "fix" / "voice"
        work.mkdir(parents=True)
        (work / "record.md").write_text(text, encoding="utf-8")
        return work

    def test_kind_mode(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
        work = self._work(tmp_path, RECORD_ZH)
        assert main(["--kind", str(work)]) == 0
        assert capsys.readouterr().out.strip() == "KIND=express"

    def test_done_pass(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
        work = self._work(tmp_path, RECORD_ZH)
        assert main([str(work)]) == 0
        out = capsys.readouterr().out.splitlines()
        assert out[:2] == ["KIND=express", "STATUS=PASS"]
        assert "ACCEPTANCE=pending" in out
        assert "VERDICT=PASS" in out

    def test_plan_stage_flag(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
        work = self._work(tmp_path, PLAN_HALF_ZH)
        assert main(["--stage", "plan", str(work)]) == 0
        assert main([str(work)]) == 1
        assert "STATUS=FAIL" in capsys.readouterr().out

    def test_full_item_is_refused(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
        (tmp_path / "plan.md").write_text("x", encoding="utf-8")
        assert main([str(tmp_path)]) == 1
        out = capsys.readouterr().out
        assert "KIND=full" in out and "plan_lint.py" in out

    def test_conflict_is_refused(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
        (tmp_path / "plan.md").write_text("x", encoding="utf-8")
        (tmp_path / "record.md").write_text(RECORD_ZH, encoding="utf-8")
        assert main([str(tmp_path)]) == 1
        assert "KIND=conflict" in capsys.readouterr().out

    def test_missing_directory_exits_2(self, tmp_path: Path):
        assert main([str(tmp_path / "nope")]) == 2
