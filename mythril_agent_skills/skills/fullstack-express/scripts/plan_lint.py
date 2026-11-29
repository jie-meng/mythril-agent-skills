#!/usr/bin/env python3
"""Lint the work-tracking documents for cross-document consistency.

The four documents are a causal chain (analysis → plan → progress →
review) and each one is edited independently during planning and
implementation, so they drift. This script checks the drift that LLM
reviewers routinely miss, deterministically and cheaply.

Checks:

1. **Success Criteria ↔ Evidence rows** — `review.md`'s Evidence table
   must hold exactly one row per Success Criterion id in `plan.md`. A
   revision that adds a criterion and forgets the table is the classic
   case (an unverifiable criterion enters the definition of done).
2. **Plan-review closure** — the last `## Plan Review` / `## 方案审查`
   round must end in `PASS` or `PASS_WITH_RISKS`. A `NEEDS_FIXES` round
   with no successor round means review-driven revisions were self-
   attested and never independently verified — unless a `## Plan Review
   Closure` / `## 方案审查收口` record follows it. That record is how the
   loop ends when it stops without converging (the lean confirmation
   pass, the 3-pass cap, oscillation): verdict `PASS_WITH_RISKS`, a
   `**Residual**` / `**残留**` line citing the `R<n>` / `A<n>` rows the
   open findings became in `plan.md`, and no unrejected `[P0]` in the
   round it closes — a P0 never closes as a known risk.
3. **Round numbering** — plan-review rounds must run 1..N ascending
   without gaps or duplicates, so "round 2+" can be scoped to the
   previous findings.
4. **Task ids** — every task id cited in `review.md` must exist in
   `plan.md`; a review that references a removed task cannot be acted on.
5. **Unresolved placeholders** — `待确认` / `待定` / `TBD` in `analysis.md`
   or `plan.md` are warnings: they must become a formal
   `NEEDS_USER_DECISION`, not stay a parenthetical nobody answers.
6. **Requirements of record** — `analysis.md` carries a `## 需求原文` /
   `## Original Requirements` section holding the user's words verbatim,
   each under a `REQ<n>` id. That section is the baseline the
   requirements-coverage matrix is falsified against; without it,
   "was a requirement dropped or narrowed?" has nothing to compare to
   except the planner's own summary — the party being audited. Every
   `REQ` cited in a review round's coverage matrix must exist there, and
   every declared `REQ` must have a row in at least one round's matrix —
   a prose mention never counts as coverage. Plan-review rounds and
   code-review rounds both count: a requirement added by a follow-up
   during implementation never gets a plan review, so the code-review
   round that verifies it carries its coverage row instead.
7. **Finding discipline** — a round listing more than five P2 findings,
   or a later round carrying more P0/P1 than the round before it
   (oscillation). Both are capped in prose by the reviewer's brief;
   neither is checkable by a reader scanning the document.
8. **Decision-reader summary** — `plan.md` should open with a
   `## 摘要` / `## Summary` section: the one place a person can read in
   30 seconds what the problem is, what the approach is, what needs
   deciding, and where to read next. Heading matching reuses
   `find_section_body`'s prefix match, so a parenthetical suffix
   (`## 摘要（给人读的——…）`) still hits.
9. **Code Map** — `plan.md` carries a `## 代码地图` / `## Code Map` table
   of the files this work item owns, one row per file, as
   `<repo> | <repo-relative path> | <symbols> | <what changed>`. It is
   the reverse index: a later reader holding a file path or a function
   name uses it to find which document authorized that code. A path that
   changed but is not listed cannot be traced back, so the follow-up
   that invalidates the design never finds the document it should have
   updated. Rows that a lookup cannot hit are rejected: a wildcard
   (`src/ui/*`), a directory, a placeholder, and more than one file in
   the path cell — each silently drops traceability for the files it
   pretends to cover. A path with no directory is a warning, since only a
   file at the repo root can honestly be written that way.
10. **Document sync attestation** — every code-review round must carry a
    `**文档同步**` / `**Document Sync**` paragraph naming all four documents,
    each followed by a clause stating what this round did to it (or why
    nothing changed). Code-touching rounds are the moments the documents
    go stale, and "did I break a diagram in analysis.md by moving this
    responsibility?" is exactly the question a fast fix round does not ask
    itself. The line forces the answer to be written down, so naming the
    four files with no clause after them does not pass. Rounds are
    recognized in both heading styles the format doc sanctions —
    `## 代码审查` / `## Code Review` and the legacy `## <repo> — Review
    Round N` — because a follow-up round is written in whatever style the
    item already uses. The **newest** round is always required — it is the
    one being written now, and it is the round a follow-up fix produces;
    earlier rounds are never back-filled, so an item that predates the
    convention is not asked to invent history it did not record.
11. **Task-list integrity** — every task id (`T<n>`) cited anywhere in
    `plan.md` must be declared in its `## 实现计划` / `## Implementation
    Plan` task list. A narrative section (summary, dependencies, risks)
    that references a task the list does not define sends an implementer
    after work that was never planned: the reference cannot be acted on,
    which is why this is an error — a broken chain inside the plan itself.
    Check 4 guards review→plan task references; this guards the
    plan→task-list direction, so "act on the task number" is checked from
    both sides. All dangling ids are reported in one aggregate error. A
    plan with no task ids at all stays silent, so legacy items written
    with "任务 1"-style lists generate no noise (same design as check 6).
12. **Summary freshness** — when `plan.md` carries a decision-reader
    `## 摘要` / `## Summary` section — one with a `**状态**` / `**Status**`
    field — and `review.md` holds plan-review rounds, that status line
    must name the newest round and the verdict it returned. The summary
    is the only section updated in place as the item evolves — everything
    else is append-only — which makes it the one a revision forgets and
    the first one a decision-maker reads. A summary still reading
    "awaiting round 2" while round 2 has already returned `NEEDS_FIXES`
    reports a state the documents no longer hold, and the reader who acts
    on it is acting on a plan that was already falsified. No other check
    catches that: every other one reads the rounds themselves, not the
    summary's claim about them. The check applies while the item is still
    being planned — once a code-review round exists the status line
    reports implementation, and the live position belongs to `review.md`'s
    status overview.
13. **Same-loop plan-review cap** — `review.md`'s `## 状态速览` /
    `## Status Overview` is the one section updated in place. When its
    review-rounds line explicitly writes `同一循环` / `same loop`, the
    number of plan-review passes in that loop must not exceed 3. A range
    (`第 2–4 轮同一循环` / `rounds 2–4 same loop`) is counted as Y−X+1;
    otherwise the `方案审查 N 轮` / `plan review N rounds` total is used.
    Items that do not write the annotation stay silent, because a total
    round count alone says nothing about a loop. Exceeding the cap is a
    warning: either the flow re-planned past its cap or the loop boundary
    is recorded wrong, and neither is visible to a reader otherwise.
14. **Repo skills indexed** — repo-private skills live in
    `<repo>/.agents/skills/` and are invisible to the agent's skill
    registry from the workspace root. When the newest code-review round
    for a repo exists and that repo ships skills, the round must carry a
    `**Repo Skills**` / `**仓库技能**` line naming every indexed skill. An
    unrecorded index is indistinguishable from one that was never run, so
    a matching instruction can be missed without anyone noticing — the
    line forces the judgement to be written down. Repos with no skills
    are silent, and so is a work directory outside a fullstack workspace.
15. **Criterion ids** — every top-level bullet of `plan.md`'s
    `## 成功标准` / `## Success Criteria` section carries an `SC<n>` id.
    Check 1 matches Evidence rows to criteria by id, so a criterion
    written as "Criterion 1" is invisible to it: the Evidence table could
    drop that row and nothing would fail. An unlabelled criterion is
    therefore an error, not a style issue.
16. **Task ids** — a checkbox task in `## 实现计划` / `## Implementation
    Plan` with no `T<n>` id is a warning: checks 4 and 11 resolve task
    references by id, so an unnumbered task cannot be cited or checked.

Checks 5, 7, 8, 10, 12, 13, 14 and 16 are warnings: they check how a document
is written or kept, and none of them breaks the chain — a missing
attestation, a stale summary line, or an unrecorded skill index is worth
fixing but must not block a commit. Checks 1-4, 6, 9, 11 and 15 are errors:
each one lets an unverifiable claim enter the definition of done, or leaves
the work item untraceable from its own code. Item 6 stays silent for work items that
have neither the section nor a coverage matrix, so legacy items do not
generate noise. Items 8 and 12 are silent in mirror image: a work item
written before the summary existed has no section to find — item 8
reports that absence as a warning, item 12 has nothing to compare — and
item 12 additionally stays silent for a summary written in the older
prose shape, which carries no status field to go stale, and until a
plan-review round exists. The lint only runs on active work-item gates,
so it never re-scans archived items.

## Reverse lookup mode

`--find <path-or-symbol>` answers the other direction of the same
question: given a file or function someone just reported a problem with,
which work item owns it. It scans every work directory under the docs
dir — active and archived — and reports Code Map hits first, then prose
mentions as candidates. A planned item's Code Map lives in `plan.md`; an
express item (fullstack-express) keeps the same table in its single
`record.md`, and both are read. This is what makes "update the docs" executable
rather than something the user has to say twice.

Usage:
    python3 plan_lint.py <work-dir>
    python3 plan_lint.py --quiet <work-dir>
    python3 plan_lint.py --find api/src/preferences/dark_mode.py
    python3 plan_lint.py --find ThemePreference <docs-dir>

Output (one field per line, machine-readable):
    STATUS=PASS|FAIL
    CHECKS=<n>  WARNINGS=<n>
    ERROR: <message>
    WARN: <message>

`--find` output:
    STATUS=OWNER|CANDIDATE|NONE
    CODEMAP: <work-dir> | <repo> | <path> | <symbols> | <change>
    SUBSTRING: <work-dir> | <repo> | <path> | <symbols> | <change>
    MENTION: <work-dir> | <file>:<line> | <text>
    HITS=<n>

Only `CODEMAP:` lines are ownership. `SUBSTRING:` rows matched a bare
name or a substring, and `MENTION:` lines are prose — both are places to
look, not claims that the item owns the file.

Exit codes: in lint mode 0=PASS, 1=FAIL, 2=bad path or usage. In `--find`
mode 0 is returned only for STATUS=OWNER; CANDIDATE and NONE both exit 1,
and 2 means no docs directory could be found. A nonzero lookup exit always
means "ask before editing", so reading exit 0 as "owner found" is safe.
Findings are emitted in
check order; the STATUS line always comes first.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

PLAN_FILE = "plan.md"
ANALYSIS_FILE = "analysis.md"
PROGRESS_FILE = "progress.md"
REVIEW_FILE = "review.md"
DOC_FILES = (ANALYSIS_FILE, PLAN_FILE, PROGRESS_FILE, REVIEW_FILE)
# The express work item's one document; it carries a Code Map in the same
# table shape as `plan.md`.
RECORD_FILE = "record.md"
CODE_MAP_FILES = (PLAN_FILE, RECORD_FILE)

SC_ID_RE = re.compile(r"\bSC\d+[a-z]?\b")
TASK_ID_RE = re.compile(r"\bT\d+[a-z]?\b")
REQ_ID_RE = re.compile(r"\bREQ\d+\b")
ROUND_NUMBER_RE = re.compile(r"(?:Round|第)\s*(\d+)")

# Longest first: PASS_WITH_RISKS must be matched before PASS.
VERDICTS = ("PASS_WITH_RISKS", "NEEDS_USER_DECISION", "NEEDS_FIXES", "PASS")
VERDICT_RE = re.compile(r"\b(" + "|".join(VERDICTS) + r")\b")

PLACEHOLDER_RE = re.compile(r"待确认|待定|\bTBD\b")

EVIDENCE_HEADINGS = ("## 证据核验", "## Evidence")
REQUIREMENTS_HEADINGS = ("## 需求原文", "## Original Requirements")
SUMMARY_HEADINGS = ("## 摘要", "## Summary")
# The status field of the summary: the line that states the item's current
# position, and the one a revision forgets to move forward.
SUMMARY_STATUS_RE = re.compile(
    r"^[ \t]*(?:\*\*)?[ \t]*(?:状态|Status)[ \t]*(?:\*\*)?[ \t]*[:：]",
    re.MULTILINE,
)
CODE_MAP_HEADINGS = ("## 代码地图", "## Code Map")
SUCCESS_CRITERIA_HEADINGS = ("## 成功标准", "## Success Criteria")
# A top-level list item (no indentation): a criterion or a task line.
# Indented bullets are sub-points of the item above them.
TOP_LEVEL_ITEM_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*)$")
CHECKBOX_ITEM_RE = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s*(.*)$")
IMPLEMENTATION_PLAN_HEADINGS = ("## 实现计划", "## Implementation Plan")
CODE_REVIEW_HEADINGS = ("## 代码审查", "## Code Review")
# Items written before the prefixed convention title their code rounds
# `## <repo> — Review Round 3`. A follow-up round inherits that style, so
# keying only on the prefix would let the newest round escape check 10.
LEGACY_CODE_REVIEW_RE = re.compile(r"^##\s.*\bReview Round\b", re.IGNORECASE)
ATTESTATION_RE = re.compile(
    r"\*\*\s*(?:文档同步|Document Sync|Docs ?Synced?)\s*\*\*", re.IGNORECASE
)
# The sub-section the format puts the attestation in.
ATTESTATION_HEAD_RE = re.compile(
    r"^#{2,4}\s*(?:文档同步|Document Sync)\b", re.IGNORECASE
)
# A document name counts as answered only when a clause follows it.
ATTESTED_DOC_RES = {
    doc: re.compile(re.escape(doc) + r"[`'\"”]\s*(?:——|—|–|:|：|-)\s*(\S.*)", re.IGNORECASE)
    for doc in DOC_FILES
}
WILDCARD_RE = re.compile(r"[*?\[\]]")
MULTI_PATH_RE = re.compile(r"[,，、]|\.\w+\s+\S+[\w./]*\.\w+")
PLACEHOLDER_PATH_RE = re.compile(r"^(?:—|-+|<[^\n>]*>|\{\{?[^\n}]*\}?\}|待定|TBD)$", re.IGNORECASE)
CONFIG_FILENAME = "fullstack.json"
WORK_ITEM_TYPES = ("feat", "refactor", "fix")
MAX_MENTIONS_PER_ITEM = 3
MAX_DOCS_DIR_WALK_UP = 6
PLAN_REVIEW_HEADING_RE = re.compile(
    r"^##\s+(?:Plan Review|方案审查)\b(?!\s*(?:Closure|收口))", re.MULTILINE
)
# The orchestrator's record that ends a loop which stopped without
# converging. It is not a round: it carries no number and no findings.
PLAN_REVIEW_CLOSURE_RE = re.compile(
    r"^##\s+(?:Plan Review Closure|方案审查收口)", re.IGNORECASE
)
RESIDUAL_RE = re.compile(
    r"\*\*\s*(?:Residual|残留)\s*\*\*\s*[:：]\s*(.+)", re.IGNORECASE
)
RISK_ID_RE = re.compile(r"\b[RA]\d+\b")
REJECTED_RE = re.compile(r"Rejected|已拒绝", re.IGNORECASE)
VERDICT_HEADING_RE = re.compile(
    r"^#{3,}\s*(?:Verdict|判定|结论)", re.MULTILINE
)
COVERAGE_HEADING_RE = re.compile(
    r"^#{3,}\s*(?:Requirements Coverage|需求覆盖)", re.MULTILINE
)
HEADING_RE = re.compile(r"^##\s+(.*)$", re.MULTILINE)

# A finding bullet is `- [P0] ...` / `* [P1] ...` per the reviewer's output
# contract in agents/plan-reviewer.md.
SEVERITY_BULLET_RE = re.compile(r"^\s*[-*]\s*\[P([0-9])\]", re.MULTILINE)
MAX_P2_PER_ROUND = 5

STATUS_OVERVIEW_HEADINGS = ("## 状态速览", "## Status Overview")
# The rounds-line annotation that scopes the round cap to one loop. Items
# that do not write it predate the convention and stay silent.
SAME_LOOP_MARKERS = ("同一循环", "same loop")
PLAN_ROUNDS_COUNT_RE = re.compile(
    r"(?:方案审查|plan review)\s*(\d+)\s*(?:轮|rounds?)", re.IGNORECASE
)
# `第 2–4 轮同一循环` / `rounds 2–4 same loop` — the recommended spelling
# of a loop that consumed three of its passes. The separator class also
# covers the full-width forms (`～`, `－`) that CJK input methods produce.
SAME_LOOP_RANGE_RE = re.compile(
    r"(?:第\s*(\d+)\s*[–—\-~～－]\s*(\d+)\s*轮\s*同一循环"
    r"|rounds?\s*(\d+)\s*[–—\-~～－]\s*(\d+)\s*same loop)",
    re.IGNORECASE,
)
MAX_SAME_LOOP_PASSES = 3

# Check 14 — the repo-skill index a code round considered. The line is
# bold-labelled so a skill name quoted in a review body or a table cell
# cannot satisfy it by accident.
REPO_SKILLS_RE = re.compile(
    r"\*\*\s*(?:Repo Skills|仓库技能)\s*\*\*\s*[:：]\s*(.+)", re.IGNORECASE
)
# The prefixed code-review heading carries the repo between its first two
# dashes. Only em/en dashes are separators: a repo name may contain an
# ASCII hyphen (`mythril-agent-skills`).
CODE_REVIEW_REPO_RE = re.compile(
    r"^##\s*(?:代码审查|Code Review)\s*[—–]\s*(.+?)\s*[—–]\s*"
    r"(?:第\s*\d+\s*轮|Round\s*\d+)",
    re.IGNORECASE,
)
LEGACY_REVIEW_REPO_RE = re.compile(
    r"^##\s*(.+?)\s*[—–]\s*Review Round\b", re.IGNORECASE
)
REPO_SKILL_ROOTS = (".agents/skills", ".claude/skills")

CLOSING_VERDICTS = ("PASS", "PASS_WITH_RISKS")


@dataclass(frozen=True)
class Finding:
    """One lint result. `level` is "ERROR" or "WARN"."""

    level: str
    message: str


@dataclass(frozen=True)
class PlanReviewRound:
    """One `## Plan Review — Round N` section."""

    number: int
    heading: str
    body: str
    verdict: str | None


def read(path: Path) -> str:
    """Return a file's text, or "" when it does not exist."""
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def split_sections(text: str) -> list[tuple[str, str]]:
    """Split markdown into (heading_line, body) pairs on `##` headings.

    Content before the first `##` heading is returned under an empty
    heading, so callers can still search it.
    """
    matches = list(HEADING_RE.finditer(text))
    if not matches:
        return [("", text)]
    sections: list[tuple[str, str]] = []
    if matches[0].start() > 0:
        sections.append(("", text[: matches[0].start()]))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections.append((match.group(0).strip(), text[match.start() : end]))
    return sections


def parse_sc_ids(text: str) -> set[str]:
    """Return every `SC<n>` id used in the text."""
    return set(SC_ID_RE.findall(text))


def parse_task_ids(text: str) -> set[str]:
    """Return every `T<n>` id used in the text."""
    return set(TASK_ID_RE.findall(text))


def parse_req_ids(text: str) -> set[str]:
    """Return every `REQ<n>` id used in the text."""
    return set(REQ_ID_RE.findall(text))


def find_section_body(text: str, headings: tuple[str, ...]) -> str | None:
    """Return the body of the first section matching one of `headings`."""
    for heading, body in split_sections(text):
        if heading.startswith(headings):
            return body
    return None


def count_severities(body: str) -> dict[str, int]:
    """Return how many `- [P<n>]` bullets a review round carries."""
    counts = {"0": 0, "1": 0, "2": 0}
    for severity in SEVERITY_BULLET_RE.findall(body):
        counts[severity] = counts.get(severity, 0) + 1
    return counts


def parse_evidence_rows(review_text: str) -> set[str] | None:
    """Return the SC ids in the Evidence table, or None when absent.

    Only rows of a markdown table inside the Evidence section count, so a
    criterion mentioned in prose does not mask a missing row.
    """
    for heading, body in split_sections(review_text):
        if heading.startswith(EVIDENCE_HEADINGS):
            rows: set[str] = set()
            for line in body.splitlines():
                if not line.lstrip().startswith("|"):
                    continue
                first_cell = line.lstrip().lstrip("|").split("|")[0]
                rows.update(SC_ID_RE.findall(first_cell))
            return rows
    return None


def parse_coverage_rows(review_text: str) -> set[str] | None:
    """Return the REQ ids rowed in every review round's coverage matrix.

    Only table rows inside a `### 需求覆盖` / `### Requirements Coverage`
    section of a plan-review or code-review round count, so a REQ named
    in a finding bullet or in prose does not. A code-review round carries
    a matrix only when a follow-up added a requirement mid-implementation
    — that requirement never goes back through a plan review. Returns
    None when no coverage matrix exists in any round.
    """
    found = False
    ids: set[str] = set()
    for heading, body in split_sections(review_text):
        if not heading.startswith("## "):
            continue
        if not (
            PLAN_REVIEW_HEADING_RE.match(heading) or _is_code_review_round(heading)
        ):
            continue
        in_matrix = False
        for line in body.splitlines():
            if COVERAGE_HEADING_RE.match(line.strip()):
                found = True
                in_matrix = True
                continue
            if line.lstrip().startswith("#"):
                in_matrix = False
                continue
            if in_matrix and line.lstrip().startswith("|"):
                first_cell = line.lstrip().lstrip("|").split("|")[0]
                ids.update(REQ_ID_RE.findall(first_cell))
    return ids if found else None


def detect_verdict(section_body: str) -> str | None:
    """Return the verdict a plan-review section ends on.

    Prefers the token that follows the last verdict heading
    (`### Verdict` / `### 判定` / `### 结论`); a section that writes the
    gate results ("Mermaid PASS") before its verdict must not be read as
    a PASS. Falls back to the last verdict token in the section.
    """
    headings = list(VERDICT_HEADING_RE.finditer(section_body))
    if headings:
        tail = section_body[headings[-1].end() :]
        match = VERDICT_RE.search(tail)
        if match:
            return match.group(1)
    matches = list(VERDICT_RE.finditer(section_body))
    return matches[-1].group(1) if matches else None


def parse_plan_review_rounds(review_text: str) -> list[PlanReviewRound]:
    """Return every plan-review round in document order."""
    rounds: list[PlanReviewRound] = []
    for heading, body in split_sections(review_text):
        if not heading.startswith("## ") or not PLAN_REVIEW_HEADING_RE.match(heading):
            continue
        number_match = ROUND_NUMBER_RE.search(heading)
        number = int(number_match.group(1)) if number_match else 0
        rounds.append(
            PlanReviewRound(
                number=number,
                heading=heading,
                body=body,
                verdict=detect_verdict(body),
            )
        )
    return rounds


def parse_plan_review_closure(review_text: str) -> str | None:
    """Return the closure record that follows the last plan-review round.

    The body is returned so the caller can read its verdict and residual
    line; None when no closure follows the newest round (a closure written
    before a later round no longer closes anything).
    """
    closure: str | None = None
    for heading, body in split_sections(review_text):
        if PLAN_REVIEW_HEADING_RE.match(heading):
            closure = None
        elif PLAN_REVIEW_CLOSURE_RE.match(heading):
            closure = body
    return closure


def open_p0_findings(round_body: str) -> list[str]:
    """Return the `[P0]` finding lines of a round that were not rejected."""
    return [
        line.strip()
        for line in round_body.splitlines()
        if re.match(r"^\s*[-*]\s*\[P0\]", line) and not REJECTED_RE.search(line)
    ]


def _closure_findings(
    closure: str, last: PlanReviewRound, plan_text: str
) -> list[Finding]:
    """Validate a closure record against the round it closes."""
    findings: list[Finding] = []
    verdict = detect_verdict(closure)
    if verdict != "PASS_WITH_RISKS":
        findings.append(
            Finding(
                "ERROR",
                f"the plan review closure after round {last.number} must "
                f"close as PASS_WITH_RISKS, found {verdict or 'no verdict'} — "
                "a loop that stopped without converging cannot claim PASS",
            )
        )
    residual = ""
    for line in closure.splitlines():
        match = RESIDUAL_RE.search(line)
        if match:
            residual = match.group(1)
            break
    cited = set(RISK_ID_RE.findall(residual))
    declared = set(RISK_ID_RE.findall(plan_text))
    if not cited:
        findings.append(
            Finding(
                "ERROR",
                f"the plan review closure after round {last.number} has no "
                "'**Residual**' / '**残留**' line citing R<n> / A<n> rows — "
                "the open findings must become risks in plan.md §Risks",
            )
        )
    elif cited - declared:
        findings.append(
            Finding(
                "ERROR",
                "the plan review closure cites residual risks that plan.md "
                "does not declare: " + ", ".join(sorted(cited - declared)),
            )
        )
    p0 = open_p0_findings(last.body)
    if p0:
        findings.append(
            Finding(
                "ERROR",
                f"round {last.number} still has {len(p0)} open P0 finding(s); "
                "a P0 never closes as a known risk — fix it and re-review, or "
                "escalate it as NEEDS_USER_DECISION: " + p0[0][:80],
            )
        )
    return findings


def find_placeholders(text: str) -> list[str]:
    """Return the distinct lines carrying an unresolved placeholder.

    Two false positives are filtered out, because flagging them trains the
    reader to ignore the check: a heading that merely names the section
    ("## Risks / Open Questions") states nothing, and a *negated* mention
    ("无待确认问题", "no TBD") declares the opposite of a placeholder.
    """
    hits: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        for match in PLACEHOLDER_RE.finditer(line):
            before = line[max(0, match.start() - 3) : match.start()]
            if "无" in before or "no " in before.lower():
                continue
            hits.append(stripped)
            break
    return hits


def parse_code_map_rows(plan_text: str) -> list[dict[str, str]] | None:
    """Return the Code Map data rows of `plan.md`, or None when absent.

    One dict per table row: repository, path, symbols, change. Header and
    separator rows are dropped, and a row without both a repository and a
    path is not counted — a prose paragraph under the heading is not a
    map.
    """
    body = find_section_body(plan_text, CODE_MAP_HEADINGS)
    if body is None:
        return None

    rows: list[dict[str, str]] = []
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip().strip("`") for c in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if all(not c or set(c) <= set("-: ") for c in cells):
            continue
        if cells[0].lower() in {"repository", "仓库"} or cells[1].lower() in {
            "path",
            "路径",
        }:
            continue
        if not cells[0] or not cells[1]:
            continue
        rows.append(
            {
                "repository": cells[0],
                "path": cells[1],
                "symbols": cells[2] if len(cells) > 2 else "",
                "change": cells[3] if len(cells) > 3 else "",
            }
        )
    return rows


def normalize_path(value: str) -> str:
    """Return a path comparable across the ways a reader may spell it."""
    text = value.strip().strip("`").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    text = re.sub(r"/{2,}", "/", text)
    return text.lower().lstrip("/").rstrip("/")


def code_map_row_candidates(row: dict[str, str]) -> list[str]:
    """Return the spellings a Code Map row answers to (repo-relative and not)."""
    path = normalize_path(row["path"])
    repo = normalize_path(row["repository"])
    candidates = [path]
    if repo and repo not in {"—", "-", "—"}:
        candidates.append(f"{repo}/{path}")
    return candidates


def _contains_whole_identifier(haystack: str, needle: str) -> bool:
    """True when `needle` occurs in `haystack` as a whole identifier.

    `_` is an identifier character, so a short token split out of a
    qualified symbol (`action` from `state/action`) matches its own symbol
    and a `repo.`-qualified spelling, but not a longer identifier that
    merely contains it (`not_a_real_symbol_action_xyz`). Without the
    boundary, a common token claims every identifier it appears in and a
    miss is reported as a Code Map owner.
    """
    if not needle:
        return False
    pattern = (
        r"(?<![A-Za-z0-9_])" + re.escape(needle) + r"(?![A-Za-z0-9_])"
    )
    return re.search(pattern, haystack) is not None


def match_code_map_row(needle: str, row: dict[str, str]) -> int:
    """Score one Code Map row against a lookup needle.

    3 = whole path, 2 = trailing path segment or symbol, 1 = substring
    or bare file name, 0 = no match. The score exists so a lookup for
    `src/x.py` does not rank a `docs/x.py` row beside the real owner.

    Two spellings are deliberately weak (1, never ownership): a bare file
    name (`index.ts` exists in every repo, so naming it does not say
    which one), and a path whose only link to the row is a symbol token
    it happens to contain (`web/lib/config.js` is not owned by a row whose
    symbol is `config`). A needle with a `/` matches a symbol only when it
    spells the whole symbol (`Class/method`, `GET /pref`).
    """
    target = normalize_path(needle)
    if not target:
        return 0
    is_path = "/" in target
    candidates = code_map_row_candidates(row)
    if target in candidates:
        return 3
    if is_path and any(c.endswith("/" + target) for c in candidates):
        return 2
    symbols = row.get("symbols", "")
    if is_path:
        for symbol in re.split(r"[,，、;；]+", symbols):
            if normalize_path(symbol) == target:
                return 2
    else:
        for symbol in re.split(r"[,，、;；/]+", symbols):
            cleaned = normalize_path(symbol)
            if cleaned and (
                cleaned == target
                or _contains_whole_identifier(cleaned, target)
                or _contains_whole_identifier(target, cleaned)
            ):
                return 2
    for candidate in candidates:
        if target in candidate or candidate in target:
            return 1
    return 0


def _check_code_map(plan_text: str) -> list[Finding]:
    """Check 9 — plan.md carries a usable reverse index of owned files."""
    rows = parse_code_map_rows(plan_text)
    if rows is None:
        return [
            Finding(
                "ERROR",
                f"{PLAN_FILE} has no '## 代码地图' / '## Code Map' table — the "
                "work item cannot be found from a file path, so a follow-up "
                "fix has no way to learn which document it invalidates. Add "
                "one row per file: repo | repo-relative path | symbols | what "
                "changed",
            )
        ]
    if not rows:
        return [
            Finding(
                "ERROR",
                f"the Code Map section in {PLAN_FILE} has no data row — a "
                "path lookup finds nothing even though the section exists",
            )
        ]

    findings: list[Finding] = []
    for row in rows:
        label = f"{row['repository']}/{row['path']}"
        if WILDCARD_RE.search(row["path"]):
            findings.append(
                Finding(
                    "ERROR",
                    f"Code Map row '{label}' is a glob or range — one row per "
                    "file. A range cannot be matched by a path lookup, so it "
                    "silently drops traceability for every file it covers",
                )
            )
        if row["path"].startswith(("/", "~")):
            findings.append(
                Finding(
                    "ERROR",
                    f"Code Map row '{label}' is not repo-relative — paths must "
                    "start at the repo root, not at a machine location",
                )
            )
        if MULTI_PATH_RE.search(row["path"]):
            findings.append(
                Finding(
                    "ERROR",
                    f"Code Map row '{label}' lists more than one file — one "
                    "row per file, because a lookup matches rows, not cells",
                )
            )
        if row["path"].endswith("/") or PLACEHOLDER_PATH_RE.match(row["path"]):
            findings.append(
                Finding(
                    "ERROR",
                    f"Code Map row '{label}' names no file (a directory or a "
                    "placeholder) — a path lookup can never hit it, so every "
                    "file it stands for is untraceable to this item",
                )
            )
        if "/" not in row["path"] and not row["path"].startswith("."):
            findings.append(
                Finding(
                    "WARN",
                    f"Code Map row '{label}' has no directory — fine for a "
                    "file at the repo root, but a nested file written by name "
                    "alone makes `--find` guess, and it cannot be told apart "
                    "from another repo's same-named file",
                )
            )
    return findings


def _has_code_review_round(review_text: str) -> bool:
    """True once `fullstack-apply` has reviewed code for this item."""
    return any(
        _is_code_review_round(heading)
        for heading, _ in split_sections(review_text)
    )


def _is_code_review_round(heading: str) -> bool:
    """Return whether a `## ` heading is a code-review round.

    Both the prefixed form and the legacy `## <repo> — Review Round N`
    shape count, because a follow-up round inherits whatever style the
    item already uses. Plan-review rounds do not: they review the plan and
    change no code.
    """
    if heading.startswith(CODE_REVIEW_HEADINGS):
        return True
    return bool(
        LEGACY_CODE_REVIEW_RE.match(heading)
    ) and not PLAN_REVIEW_HEADING_RE.match(heading)


def _attestation_line(body: str) -> str:
    """Return the Document Sync paragraph of a review round, or "" when absent.

    The round's own `### Document Sync` / `### 文档同步` sub-section is the
    place the format puts the attestation, so it is searched first; a line
    outside a table row counts when no such sub-section exists. A table row
    that merely quotes the bold label — which a round reviewing this very
    check will contain — is not an attestation.

    The label line and the lines wrapped under it are read as one paragraph:
    the shipped template soft-wraps its four clauses, so reading only the
    label line would reject a round that copied the template verbatim. Text
    outside that paragraph does not count — a round cannot satisfy the check
    by naming documents somewhere else in the section.
    """
    lines = body.splitlines()
    start = 0
    for index, line in enumerate(lines):
        if ATTESTATION_HEAD_RE.match(line.strip()):
            start = index
            break

    for index in range(start, len(lines)):
        line = lines[index]
        if line.strip().startswith("|") or not ATTESTATION_RE.search(line):
            continue
        paragraph = [line]
        for following in lines[index + 1 :]:
            if not following.strip():
                break
            paragraph.append(following)
        return " ".join(part.strip() for part in paragraph)
    return ""


def _documents_without_clause(paragraph: str) -> list[str]:
    """Return the document names that are named but never answered.

    The line exists to force a judgement per document, so a bare name is
    not an answer; the separator the templates use (—— / — / : / -) must be
    followed by text.
    """
    unanswered = []
    for doc, pattern in ATTESTED_DOC_RES.items():
        answered = False
        for match in pattern.finditer(paragraph):
            tail = match.group(1).strip().strip("`'\"”")
            if tail:
                answered = True
                break
        if not answered:
            unanswered.append(doc)
    return unanswered


def _check_document_sync(review_text: str) -> list[Finding]:
    """Check 10 — each code-review round attests what it did to the docs."""
    rounds = [
        (heading, body)
        for heading, body in split_sections(review_text)
        if _is_code_review_round(heading)
    ]
    if not rounds:
        return []

    lines = [_attestation_line(body) for _, body in rounds]
    marked = [index for index, line in enumerate(lines) if line]
    newest = len(rounds) - 1
    findings: list[Finding] = []

    # The newest round is the one being written right now, so it has no
    # legacy excuse — and it is the round a follow-up fix produces, which
    # is where the documents actually go stale.
    if not lines[newest]:
        findings.append(
            Finding(
                "WARN",
                f"'{rounds[newest][0]}' is the newest code review round and "
                "carries no '**文档同步**' / '**Document Sync**' line — state "
                "for each of analysis.md, plan.md, progress.md, review.md "
                "what this round did to it, or why nothing changed (earlier "
                "rounds are not back-filled)",
            )
        )

    # Once the convention is in use inside the item, no later round opts out.
    if marked and marked[0] < newest:
        for index in range(marked[0] + 1, newest):
            if not lines[index]:
                findings.append(
                    Finding(
                        "WARN",
                        f"'{rounds[index][0]}' changes code but carries no "
                        "'**文档同步**' / '**Document Sync**' line, while an "
                        "earlier round does — state the outcome for each of "
                        "the four documents",
                    )
                )

    for index in marked:
        missing = [doc for doc in DOC_FILES if doc not in lines[index]]
        if missing:
            findings.append(
                Finding(
                    "WARN",
                    f"'{rounds[index][0]}' Document Sync line omits "
                    + ", ".join(missing)
                    + " — all four documents must be answered, each with one "
                    "clause; an omitted document is the one nobody checked",
                )
            )
        silent = _documents_without_clause(lines[index])
        if silent:
            findings.append(
                Finding(
                    "WARN",
                    f"'{rounds[index][0]}' Document Sync line names "
                    + ", ".join(silent)
                    + " with no clause after it — the line exists to force the "
                    "judgement, not to be filled in; state what the round did "
                    "to each document or why nothing changed",
                )
            )
    return findings


def lint_work_dir(work_dir: Path) -> list[Finding]:
    """Lint one work directory. Returns findings (errors and warnings)."""
    findings: list[Finding] = []

    plan_text = read(work_dir / PLAN_FILE)
    review_text = read(work_dir / REVIEW_FILE)
    analysis_text = read(work_dir / ANALYSIS_FILE)

    if not plan_text:
        findings.append(Finding("ERROR", f"{PLAN_FILE} is missing or empty"))
    if not review_text:
        findings.append(Finding("ERROR", f"{REVIEW_FILE} is missing or empty"))
    if findings:
        return findings

    findings.extend(_check_criteria_ids(plan_text))
    findings.extend(_check_evidence_coverage(plan_text, review_text))
    findings.extend(_check_plan_review_rounds(review_text, plan_text))
    findings.extend(_check_task_ids(plan_text, review_text))
    findings.extend(_check_task_refs_in_plan(plan_text))
    findings.extend(_check_task_list_ids(plan_text))
    findings.extend(_check_requirements_of_record(analysis_text, review_text))
    findings.extend(_check_placeholders(plan_text, analysis_text))
    findings.extend(_check_finding_discipline(review_text))
    findings.extend(_check_summary_section(plan_text))
    findings.extend(_check_summary_freshness(plan_text, review_text))
    findings.extend(_check_code_map(plan_text))
    findings.extend(_check_document_sync(review_text))
    findings.extend(_check_loop_cap(review_text))
    findings.extend(_check_repo_skills(work_dir, review_text))

    return findings


def _check_criteria_ids(plan_text: str) -> list[Finding]:
    """Check 15 — every Success Criterion carries an `SC<n>` id."""
    body = find_section_body(plan_text, SUCCESS_CRITERIA_HEADINGS)
    if body is None:
        return []
    unlabelled: list[str] = []
    for line in body.splitlines()[1:]:
        match = TOP_LEVEL_ITEM_RE.match(line)
        if match and not SC_ID_RE.search(match.group(1)):
            unlabelled.append(line.strip())
    if not unlabelled:
        return []
    return [
        Finding(
            "ERROR",
            f"{len(unlabelled)} Success Criteria in {PLAN_FILE} carry no "
            "SC<n> id (write `- [ ] **SC1** — <criterion>`; no hyphen) — the "
            "Evidence table is matched to criteria by id, so an unlabelled "
            "criterion can lose its Evidence row unnoticed: "
            + unlabelled[0][:80],
        )
    ]


def _check_task_list_ids(plan_text: str) -> list[Finding]:
    """Check 16 — every checkbox task in the task list carries a `T<n>` id."""
    body = find_section_body(plan_text, IMPLEMENTATION_PLAN_HEADINGS)
    if body is None:
        return []
    unnumbered = [
        line.strip()
        for line in body.splitlines()
        if (match := CHECKBOX_ITEM_RE.match(line))
        and not TASK_ID_RE.search(match.group(1))
    ]
    if not unnumbered:
        return []
    return [
        Finding(
            "WARN",
            f"{len(unnumbered)} task(s) in {PLAN_FILE}'s task list carry no "
            "T<n> id (write `- [ ] **T1** (repo) — <task>`) — review rounds "
            "and the coverage matrix cite tasks by id: " + unnumbered[0][:80],
        )
    ]


def _check_evidence_coverage(plan_text: str, review_text: str) -> list[Finding]:
    """Check 1 — every Success Criterion has exactly one Evidence row."""
    criteria = parse_sc_ids(plan_text)
    rows = parse_evidence_rows(review_text)

    if rows is None:
        return [
            Finding(
                "WARN",
                f"no Evidence table section found in {REVIEW_FILE}; "
                "Success Criteria cannot be tracked (legacy work item?)",
            )
        ]
    if not criteria and not rows:
        return []

    missing = sorted(criteria - rows, key=_natural_key)
    extra = sorted(rows - criteria, key=_natural_key)
    findings: list[Finding] = []
    if missing:
        findings.append(
            Finding(
                "ERROR",
                "Evidence table is missing a row for: "
                + ", ".join(missing)
                + f" ({len(criteria)} criteria in {PLAN_FILE}, "
                f"{len(rows)} rows)",
            )
        )
    if extra:
        findings.append(
            Finding(
                "ERROR",
                "Evidence table has rows for criteria not in "
                f"{PLAN_FILE}: " + ", ".join(extra),
            )
        )
    return findings


def _check_plan_review_rounds(
    review_text: str, plan_text: str = ""
) -> list[Finding]:
    """Checks 2 and 3 — the review loop is closed and numbered."""
    rounds = parse_plan_review_rounds(review_text)
    if not rounds:
        return [
            Finding(
                "WARN",
                f"no plan review round found in {REVIEW_FILE}; the plan was "
                "never audited (legacy work item, or the gate was skipped)",
            )
        ]

    findings: list[Finding] = []
    expected = list(range(1, len(rounds) + 1))
    numbers = [r.number for r in rounds]
    if numbers != expected:
        findings.append(
            Finding(
                "ERROR",
                "plan review rounds must be numbered 1..N without gaps: "
                f"found {numbers}",
            )
        )

    last = rounds[-1]
    if last.verdict is None:
        findings.append(
            Finding(
                "ERROR",
                f"plan review round {last.number} has no verdict "
                "(expected PASS / PASS_WITH_RISKS / NEEDS_FIXES / "
                "NEEDS_USER_DECISION)",
            )
        )
    elif last.verdict not in CLOSING_VERDICTS:
        closure = parse_plan_review_closure(review_text)
        if closure is not None and last.verdict == "NEEDS_FIXES":
            findings.extend(_closure_findings(closure, last, plan_text))
            return findings
        findings.append(
            Finding(
                "ERROR",
                f"plan review is not closed: last round {last.number} ended in "
                f"{last.verdict} — the revisions were never independently "
                "verified",
            )
        )
    return findings


def _check_task_ids(plan_text: str, review_text: str) -> list[Finding]:
    """Check 4 — review.md only cites tasks that exist in plan.md."""
    tasks = parse_task_ids(plan_text)
    cited = parse_task_ids(review_text)
    unknown = sorted(cited - tasks, key=_natural_key)
    if not unknown:
        return []
    return [
        Finding(
            "ERROR",
            f"{REVIEW_FILE} cites task ids that are not in {PLAN_FILE}: "
            + ", ".join(unknown),
        )
    ]


def _check_task_refs_in_plan(plan_text: str) -> list[Finding]:
    """Check 11 — plan.md only cites tasks its own task list declares."""
    cited = parse_task_ids(plan_text)
    if not cited:
        # A plan with no T-ids anywhere (e.g. "任务 1"-style legacy lists)
        # has no reference to dangle — stay silent.
        return []
    declared_body = find_section_body(plan_text, IMPLEMENTATION_PLAN_HEADINGS)
    declared = parse_task_ids(declared_body) if declared_body is not None else set()
    dangling = sorted(cited - declared, key=_natural_key)
    if not dangling:
        return []
    return [
        Finding(
            "ERROR",
            f"{PLAN_FILE} cites task ids that are not in its '## 实现计划' / "
            "'## Implementation Plan' task list: "
            + ", ".join(dangling)
            + " — a narrative reference to a task that does not exist "
            "cannot be acted on; add the task or fix the reference",
        )
    ]


def _check_placeholders(plan_text: str, analysis_text: str) -> list[Finding]:
    """Check 5 — unresolved placeholders must become a real decision."""
    findings: list[Finding] = []
    for name, text in ((PLAN_FILE, plan_text), (ANALYSIS_FILE, analysis_text)):
        hits = find_placeholders(text)
        if hits:
            findings.append(
                Finding(
                    "WARN",
                    f"{name} has {len(hits)} unresolved placeholder(s) "
                    "(待确认 / 待定 / TBD) — convert them into a formal "
                    "NEEDS_USER_DECISION or resolve them: " + hits[0][:80],
                )
            )
    return findings


def _check_requirements_of_record(
    analysis_text: str, review_text: str
) -> list[Finding]:
    """Check 6 — the coverage matrix must be falsified against a baseline.

    A work item with neither the section nor a coverage matrix is simply
    older than this check, so it stays silent — a warning that fires on
    every legacy item trains the reader to ignore it. The moment a round
    asserts requirement coverage, though, it must say against what — and
    only a row in the coverage matrix counts as having said it.
    """
    body = find_section_body(analysis_text, REQUIREMENTS_HEADINGS)
    if body is None:
        if parse_req_ids(review_text):
            return [
                Finding(
                    "ERROR",
                    f"{REVIEW_FILE} cites REQ ids but {ANALYSIS_FILE} has no "
                    "'## 需求原文' / '## Original Requirements' section to "
                    "check them against",
                )
            ]
        if COVERAGE_HEADING_RE.search(review_text):
            return [
                Finding(
                    "WARN",
                    f"{REVIEW_FILE} asserts a requirements-coverage matrix "
                    f"but {ANALYSIS_FILE} has no '## 需求原文' / '## Original "
                    "Requirements' section — coverage is being judged "
                    "against the planner's own summary, and a narrowing of "
                    "a user-stated requirement cannot be told apart from a "
                    "documented limitation",
                )
            ]
        return []

    declared = parse_req_ids(body)
    if not declared:
        return [
            Finding(
                "ERROR",
                "the requirements-of-record section is empty — no REQ<n> id "
                f"declared in {ANALYSIS_FILE}",
            )
        ]

    # Coverage is asserted row by row, in the matrix — a REQ named in a
    # finding bullet is one that was discussed, not one whose coverage
    # was asserted.
    covered = parse_coverage_rows(review_text) or set()
    findings: list[Finding] = []
    unknown = sorted(covered - declared, key=_natural_key)
    if unknown:
        findings.append(
            Finding(
                "ERROR",
                f"{REVIEW_FILE} coverage-matrix rows cite requirement ids "
                f"that are not declared in {ANALYSIS_FILE}: "
                + ", ".join(unknown),
            )
        )
    uncited = sorted(declared - covered, key=_natural_key)
    if uncited:
        findings.append(
            Finding(
                "ERROR",
                "declared requirements never appear in any review round's "
                "coverage matrix, so nobody asserted their coverage: "
                + ", ".join(uncited)
                + " — a requirement added during implementation gets its row "
                "in the '### Requirements Coverage' / '### 需求覆盖' table of "
                "the code-review round that verifies it",
            )
        )
    return findings


def _check_finding_discipline(review_text: str) -> list[Finding]:
    """Check 7 — P2 inflation and oscillation, both capped in prose only."""
    findings: list[Finding] = []
    blocking_previous: int | None = None
    for plan_round in parse_plan_review_rounds(review_text):
        counts = count_severities(plan_round.body)
        if counts["2"] > MAX_P2_PER_ROUND:
            findings.append(
                Finding(
                    "WARN",
                    f"round {plan_round.number} lists {counts['2']} P2 findings "
                    f"(the reviewer's brief caps P2 at {MAX_P2_PER_ROUND}; "
                    "P2 must never block)",
                )
            )
        blocking = counts["0"] + counts["1"]
        if blocking_previous is not None and blocking > blocking_previous:
            findings.append(
                Finding(
                    "WARN",
                    f"round {plan_round.number} carries {blocking} P0/P1 "
                    f"findings against {blocking_previous} in the previous "
                    "round — the loop may be oscillating; stop and hand the "
                    "residual disagreement to the user",
                )
            )
        if blocking or counts["2"]:
            blocking_previous = blocking
    return findings


def _check_summary_section(plan_text: str) -> list[Finding]:
    """Check 8 — plan.md carries the decision-reader summary section."""
    if find_section_body(plan_text, SUMMARY_HEADINGS) is None:
        return [
            Finding(
                "WARN",
                f"{PLAN_FILE} has no '## 摘要' / '## Summary' section — a "
                "reader has no 30-second entry point into the work item "
                "(legacy work item?)",
            )
        ]
    return []


def _summary_status_field(body: str) -> str | None:
    """Return the summary's status field, or None when it has none.

    A summary with no status field is written in the older prose shape
    (or is malformed); either way it makes no claim about the item's
    current position, so there is nothing for check 12 to compare.

    The field runs to the next blank line or the next bold field label, so
    a status written across two lines is read whole. A bold token inside
    the status itself (a verdict, say) does not end it — only a `**` at
    the start of a line does.
    """
    match = SUMMARY_STATUS_RE.search(body)
    if match is None:
        return None
    rest = body[match.end() :]
    end = len(rest)
    for stop in (
        re.search(r"\n[ \t]*\n", rest),
        re.search(r"\n[ \t]*\*\*", rest),
    ):
        if stop is not None:
            end = min(end, stop.start())
    return rest[:end]


def _mentions_round(text: str, number: int) -> bool:
    """True when `text` refers to plan-review round `number`.

    Accepts the shapes a summary actually uses in either language:
    `第 4 轮`, `Round 4`, `4 轮`, `4 rounds`.
    """
    return (
        re.search(
            rf"(?:第\s*{number}\s*轮|Round\s*{number}\b"
            rf"|\b{number}\s*轮|\b{number}\s*rounds?\b)",
            text,
            re.IGNORECASE,
        )
        is not None
    )


def _check_summary_freshness(plan_text: str, review_text: str) -> list[Finding]:
    """Check 12 — the summary states the newest plan-review position."""
    body = find_section_body(plan_text, SUMMARY_HEADINGS)
    if body is None:
        return []  # check 8 owns the missing-section case

    rounds = parse_plan_review_rounds(review_text)
    if not rounds:
        return []  # nothing reviewed yet, so there is no position to state

    if _has_code_review_round(review_text):
        # Planning is over: the status line now reports implementation, and
        # the live plan-review position is review.md's status overview. The
        # drift this check catches is a summary left behind at the propose
        # gate, so the check stops where that gate does.
        return []

    newest = rounds[-1]
    status = _summary_status_field(body)
    if status is None:
        # Older prose summaries carry no status field, so nothing is
        # claiming a position. Same legacy escape as checks 6 and 8.
        return []

    verdict = newest.verdict
    closure = parse_plan_review_closure(review_text)
    if closure is not None and verdict == "NEEDS_FIXES":
        verdict = detect_verdict(closure) or verdict
    missing: list[str] = []
    if not _mentions_round(status, newest.number):
        missing.append(f"round {newest.number}")
    if verdict and verdict not in VERDICT_RE.findall(status):
        missing.append(verdict)
    if not missing:
        return []

    return [
        Finding(
            "WARN",
            f"{PLAN_FILE}'s '## 摘要' / '## Summary' does not reflect the "
            "newest plan-review round — missing "
            + " and ".join(missing)
            + ". The summary is the one section updated in place as the item "
            "evolves, so a revision that leaves it behind reports a state the "
            "documents no longer hold; state the round and its verdict in its "
            "status line.",
        )
    ]


def _check_loop_cap(review_text: str) -> list[Finding]:
    """Check 13 — one loop must not exceed the plan-review pass cap.

    `review.md`'s `## 状态速览` / `## Status Overview` is the one section
    updated in place, and its review-rounds line is the only place that
    says which round cap applies. It is checked only when that line
    explicitly writes `同一循环` / `same loop`: a total round count alone
    says nothing about a loop, so items written before the annotation
    stay silent. A range (`第 2–4 轮同一循环` / `rounds 2–4 same loop`) is
    counted as Y−X+1 — the recommended spelling of a legal 3-pass loop —
    otherwise the stated `方案审查 N 轮` / `plan review N rounds` total
    is used.
    """
    body = find_section_body(review_text, STATUS_OVERVIEW_HEADINGS)
    if body is None:
        return []

    line = ""
    for candidate in body.splitlines():
        if not PLAN_ROUNDS_COUNT_RE.search(candidate):
            continue
        if any(marker in candidate.lower() for marker in SAME_LOOP_MARKERS):
            line = candidate
            break
    if not line:
        return []

    span = SAME_LOOP_RANGE_RE.search(line)
    if span is not None:
        start = span.group(1) if span.group(1) else span.group(3)
        end = span.group(2) if span.group(2) else span.group(4)
        passes = int(end) - int(start) + 1
    else:
        total = PLAN_ROUNDS_COUNT_RE.search(line)
        if total is None:
            return []
        passes = int(total.group(1))

    if passes <= MAX_SAME_LOOP_PASSES:
        return []
    return [
        Finding(
            "WARN",
            f"the status overview records {passes} plan-review passes in one "
            "loop (cap 3) — fullstack-propose caps a loop at 3 rounds, so "
            "either the cap was exceeded or the loop boundary is recorded "
            "wrong; record which rounds belong to the current loop, or close "
            "the item with the residual items as known risks",
        )
    ]


def _code_review_repo(heading: str) -> str | None:
    """Return the repo a code-review heading belongs to, or None."""
    match = CODE_REVIEW_REPO_RE.match(heading)
    if match:
        return match.group(1).strip().strip("`") or None
    match = LEGACY_REVIEW_REPO_RE.match(heading)
    if match:
        repo = match.group(1).strip().strip("`")
        if repo.startswith(CODE_REVIEW_HEADINGS):
            return None
        return repo or None
    return None


def _repo_skill_names(repo_path: Path) -> list[str]:
    """Return the skill names a repo ships, deduped across skill roots.

    `.claude` is often a symlink to `.agents`; the realpath dedupe keeps
    those from being counted twice. Directory names are used rather than
    frontmatter `name` because the directory is what the reader opens.
    """
    seen: set[Path] = set()
    names: set[str] = set()
    for relative in REPO_SKILL_ROOTS:
        base = repo_path / relative
        if not base.is_dir():
            continue
        for skill_md in base.glob("*/SKILL.md"):
            if not skill_md.is_file():
                continue
            real = skill_md.resolve()
            if real in seen:
                continue
            seen.add(real)
            names.add(skill_md.parent.name)
    return sorted(names)


def _repo_skills_line(body: str) -> str:
    """Return the `**Repo Skills**` value of a review round, or "".

    Table rows are skipped: a round that documents this check may quote
    the label in a table, and a quoted label is not a record of the
    index.
    """
    for line in body.splitlines():
        if line.strip().startswith("|"):
            continue
        match = REPO_SKILLS_RE.search(line)
        if match:
            return match.group(1).strip()
    return ""


def _newest_code_round_per_repo(
    review_text: str,
) -> list[tuple[str, str, str]]:
    """Return `(repo, heading, body)` for each repo's newest code round."""
    latest: dict[str, tuple[str, str]] = {}
    order: list[str] = []
    for heading, body in split_sections(review_text):
        if not _is_code_review_round(heading):
            continue
        repo = _code_review_repo(heading)
        if not repo:
            continue
        if repo not in latest:
            order.append(repo)
        latest[repo] = (heading, body)
    return [(repo, *latest[repo]) for repo in order]


def _check_repo_skills(work_dir: Path, review_text: str) -> list[Finding]:
    """Check 14 — a repo's private skills were indexed, not ignored."""
    rounds = _newest_code_round_per_repo(review_text)
    if not rounds:
        return []
    docs_dir = discover_docs_dir(work_dir)
    if docs_dir is None:
        return []
    workspace_root = docs_dir.parent

    findings: list[Finding] = []
    for repo, heading, body in rounds:
        repo_path = workspace_root / repo
        if not repo_path.is_dir():
            continue
        skills = _repo_skill_names(repo_path)
        if not skills:
            continue
        line = _repo_skills_line(body)
        if not line:
            findings.append(
                Finding(
                    "WARN",
                    f"'{heading}' is the newest code review round for "
                    f"'{repo}', which ships repo skills, and carries no "
                    "'**Repo Skills**' / '**仓库技能**' line — the index was "
                    "never recorded, so a matching instruction may have been "
                    "missed. List the skills the index reported: "
                    + ", ".join(skills),
                )
            )
            continue
        missing = [
            skill
            for skill in skills
            if not re.search(
                r"(?<![A-Za-z0-9_-])"
                + re.escape(skill)
                + r"(?![A-Za-z0-9_-])",
                line,
            )
        ]
        if missing:
            findings.append(
                Finding(
                    "WARN",
                    f"'{heading}' Repo Skills line does not account for "
                    + ", ".join(missing)
                    + f" — the repo's index lists: {', '.join(skills)}. Name "
                    "every indexed skill (say which matched), or record why "
                    "none matched; a line that omits a skill records an "
                    "index that was not read",
                )
            )
    return findings


def discover_docs_dir(start: Path) -> Path | None:
    """Walk up from `start` to locate the workspace's shared docs directory.

    Prefers `fullstack.json`'s `docs_dir` (the workspace's own record), and
    falls back to any child directory that holds `changes/<type>/`. So a
    lookup run from the workspace root or from inside a repo resolves
    without the caller having to pass a path.
    """
    resolved = start.resolve()
    for root in [resolved, *resolved.parents][:MAX_DOCS_DIR_WALK_UP]:
        if not root.is_dir():
            continue
        config_path = root / CONFIG_FILENAME
        if config_path.is_file():
            try:
                saved = json.loads(config_path.read_text(encoding="utf-8")).get(
                    "docs_dir"
                )
            except (json.JSONDecodeError, OSError):
                saved = None
            if saved and (root / saved / "changes").is_dir():
                return root / saved
        for child in sorted(root.iterdir()):
            if child.name.startswith("."):
                continue
            changes = child / "changes"
            if changes.is_dir() and any(
                (changes / work_type).is_dir() for work_type in WORK_ITEM_TYPES
            ):
                return child
    return None


def find_doc_mentions(
    work_dir: Path,
    needle: str,
    label: str = "",
    max_mentions: int = MAX_MENTIONS_PER_ITEM,
) -> list[str]:
    """Return prose lines in a work item that mention `needle`.

    Candidates, not ownership: a path named in an `analysis.md` option
    table does not mean that file belongs to the item. `label` is the
    item's path under `changes/`, so an archived item is visible as one
    and the "never reopen an archived item" rule can be applied here too.
    """
    lines: list[str] = []
    lowered = needle.lower()
    shown = label or work_dir.name
    for doc in sorted(work_dir.glob("*.md")):
        for number, line in enumerate(read(doc).splitlines(), start=1):
            if lowered not in line.lower():
                continue
            lines.append(
                f"MENTION: {shown} | {doc.name}:{number} | {line.strip()[:120]}"
            )
            if len(lines) >= max_mentions:
                return lines
    return lines


def find_in_docs_dir(
    docs_dir: Path, needle: str
) -> tuple[list[str], list[str]]:
    """Look up `needle` across every work item under the docs dir.

    Returns (Code Map ownership hits, bare-name/substring hits, prose
    mentions) — only the first bucket is ownership. Archived items are
    scanned too: a bug reported against shipped code is often owned by
    work that has already been archived, and that is exactly the case
    where the reader needs to be told not to reopen it. Both a planned
    item's `plan.md` and an express item's `record.md` carry a Code Map.
    """
    changes_dir = docs_dir / "changes"
    codemap_hits: list[tuple[int, str]] = []
    weak_hits: list[str] = []
    mentions: list[str] = []

    map_files = sorted(
        path for name in CODE_MAP_FILES for path in changes_dir.rglob(name)
    )
    for plan_path in map_files:
        work_dir = plan_path.parent
        if any(part.startswith(".") for part in plan_path.relative_to(changes_dir).parts):
            continue
        label = f"{work_dir.relative_to(docs_dir)}"
        rows = parse_code_map_rows(read(plan_path)) or []
        best = 0
        best_rows: list[dict[str, str]] = []
        for row in rows:
            score = match_code_map_row(needle, row)
            if score > best:
                best, best_rows = score, [row]
            elif score == best and score:
                best_rows.append(row)
        if best >= 2:
            for row in best_rows:
                codemap_hits.append(
                    (
                        best,
                        f"CODEMAP: {label} | {row['repository']} | {row['path']} | "
                        f"{row['symbols'] or '—'} | {row['change'] or '—'}",
                    )
                )
        elif best == 1:
            # A bare-name or substring row is a hint, not ownership: two
            # repos can both carry `dark_mode.py`, and the lookup cannot
            # tell which one the needle meant.
            for row in best_rows:
                weak_hits.append(
                    f"SUBSTRING: {label} | {row['repository']} | "
                    f"{row['path']} | {row['symbols'] or '—'} | "
                    f"{row['change'] or '—'}"
                )
        else:
            mentions.extend(find_doc_mentions(work_dir, needle, label))

    codemap_hits.sort(key=lambda item: (-item[0], item[1]))
    return [line for _, line in codemap_hits], weak_hits, mentions


def format_find_result(
    docs_dir: Path,
    needle: str,
    codemap_hits: list[str],
    weak_hits: list[str],
    mentions: list[str],
) -> str:
    """Render the reverse lookup in the script's machine-readable style.

    STATUS answers ownership directly rather than "did anything match":
    OWNER means a Code Map row claims the needle, CANDIDATE means only
    weak rows or prose pointed here, and NONE means no work item knows
    about it. An agent that reads exit 0 as "owner found" would treat a
    mention as a specification, which is the mistake this lookup exists to
    prevent.
    """
    candidates = len(weak_hits) + len(mentions)
    if codemap_hits:
        status = "OWNER"
    elif candidates:
        status = "CANDIDATE"
    else:
        status = "NONE"
    lines = [
        f"STATUS={status}",
        f"HITS={len(codemap_hits) + candidates}",
        f"NEEDLE={needle}",
        f"DOCS_DIR={docs_dir}",
    ]
    lines.extend(codemap_hits)
    lines.extend(weak_hits)
    lines.extend(mentions)
    if not codemap_hits and (weak_hits or mentions):
        lines.append(
            "NOTE: no Code Map owns this — SUBSTRING rows matched on a bare "
            "name and MENTION lines are prose. Confirm ownership before "
            "treating a candidate as the spec"
        )
    if status == "NONE":
        lines.append(
            "NOTE: no work item owns this path or symbol. Ask the user "
            "whether the change belongs to an existing item or needs a new "
            "one; never edit code silently on the grounds that no doc applies"
        )
    return "\n".join(lines)


def _natural_key(value: str) -> tuple[str, int]:
    """Sort SC2 before SC10."""
    match = re.match(r"([A-Z]+)(\d+)([a-z]?)", value)
    if not match:
        return (value, 0)
    return (match.group(1) + match.group(3), int(match.group(2)))


def format_findings(findings: list[Finding]) -> str:
    """Render findings in the machine-readable output format."""
    errors = [f for f in findings if f.level == "ERROR"]
    warnings = [f for f in findings if f.level == "WARN"]
    lines = [
        f"STATUS={'FAIL' if errors else 'PASS'}",
        f"CHECKS={len(findings)}  WARNINGS={len(warnings)}",
    ]
    lines.extend(f"ERROR: {f.message}" for f in errors)
    lines.extend(f"WARN: {f.message}" for f in warnings)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code."""
    parser = argparse.ArgumentParser(
        description="Lint the work-tracking documents for consistency, or "
        "look up which work item owns a code path.",
    )
    parser.add_argument(
        "work_dir",
        nargs="?",
        help="Work directory holding the four docs (lint mode)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Print only the STATUS line and the errors",
    )
    parser.add_argument(
        "--find",
        metavar="NEEDLE",
        help="Reverse lookup mode: which work item owns this path, file, or "
        "symbol",
    )
    parser.add_argument(
        "--docs-dir",
        metavar="DIR",
        help="Shared docs directory for --find (default: discover from "
        f"{CONFIG_FILENAME} upward from the current directory)",
    )
    args = parser.parse_args(argv)

    if args.find:
        docs_arg = args.docs_dir or args.work_dir
        if args.docs_dir and args.work_dir:
            parser.error("--find takes one docs directory, not two")
        if docs_arg:
            docs_dir: Path | None = Path(docs_arg)
            if not docs_dir.is_dir():
                print(f"ERROR: not a directory: {docs_dir}", file=sys.stderr)
                return 2
        else:
            docs_dir = discover_docs_dir(Path.cwd())
            if docs_dir is None:
                print(
                    "ERROR: could not locate the shared docs directory — pass "
                    "--docs-dir <dir>",
                    file=sys.stderr,
                )
                return 2
        changes_dir = docs_dir / "changes"
        if not changes_dir.is_dir():
            print(
                f"ERROR: no changes/ under {docs_dir} — is this the workspace's "
                "shared docs directory?",
                file=sys.stderr,
            )
            return 2
        hits, weak, mentions = find_in_docs_dir(docs_dir, args.find)
        print(format_find_result(docs_dir, args.find, hits, weak, mentions))
        # 0 only when a Code Map row claims the needle. Candidates and
        # misses both exit 1, so "the lookup succeeded" can never be read
        # as "the owner is known".
        return 0 if hits else 1

    if args.docs_dir:
        parser.error("--docs-dir is only meaningful with --find")
    if not args.work_dir:
        parser.error("work_dir is required unless --find is used")

    work_dir = Path(args.work_dir)
    if not work_dir.is_dir():
        print(f"ERROR: not a directory: {work_dir}", file=sys.stderr)
        return 2

    findings = lint_work_dir(work_dir)
    if args.quiet:
        errors = [f for f in findings if f.level == "ERROR"]
        print(f"STATUS={'FAIL' if errors else 'PASS'}")
        for finding in errors:
            print(f"ERROR: {finding.message}")
    else:
        print(format_findings(findings))

    return 1 if any(f.level == "ERROR" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
