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
   round must end in `PASS` or `PASS_WITH_RISKS`, or be a `NEEDS_FIXES`
   round whose every `[P1]` finding states its outcome on the finding
   itself: `**Fixed**` / `**已修复**`, `**Rejected**` / `**已拒绝**`, or
   `**Risk**: R<n>` / `**转为风险**：R<n>` citing a row of `plan.md`. A
   finding without one was dropped silently. An open `[P0]` never closes
   this way: its fix needs another round, or a rejection with its reason.
   Older items close with a `## Plan Review Closure` / `## 方案审查收口`
   record after the round instead; it is still read (verdict
   `PASS_WITH_RISKS`, a `**Residual**` / `**残留**` line citing rows of
   `plan.md`, no open `[P0]`).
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
10. *Retired* (the Document Sync line). Before a code review the documents
    are brought up to the diff — `--code-map` finds unlisted files — and the
    reviewer checks `analysis.md` against the code, so a self-written line
    claiming it was done adds nothing.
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
12. **Summary freshness** — the `**状态**` / `**Status**` line of
    `plan.md`'s `## 摘要` / `## Summary` is the only place an item's
    position is written, which makes it the line a revision forgets and
    the first one a decision-maker reads. While the item is being planned
    it must name the newest plan-review round and the verdict that round
    returned. Once a code-review round exists it must no longer describe
    the item as planning or waiting to be implemented. A summary in the
    older prose shape has no status field, so nothing goes stale.
13. *Retired* (the same-loop round cap), with the `review.md` status
    overview it read.
14. *Retired* (the Repo Skills line): the skill index is part of every
    implementer's and reviewer's instructions.
15. **Criterion ids** — every top-level bullet of `plan.md`'s
    `## 成功标准` / `## Success Criteria` section carries an `SC<n>` id.
    Check 1 matches Evidence rows to criteria by id, so a criterion
    written as "Criterion 1" is invisible to it: the Evidence table could
    drop that row and nothing would fail. An unlabelled criterion is
    therefore an error, not a style issue.
16. **Task ids** — a checkbox task in `## 实现计划` / `## Implementation
    Plan` with no `T<n>` id is a warning: checks 4 and 11 resolve task
    references by id, so an unnumbered task cannot be cited or checked.
17. **Evidence closed at the end** — once the summary's status says the
    item is done, no Evidence row may still read `待核验` / `Pending` or
    `部分` / `Partial`. A row filled by an early phase and never revisited
    is how an unproven criterion ships; what cannot be proven is
    `⚠️ 跳过` / `⚠️ Skipped` with its reason.

Checks 5, 7, 8, 12 and 16 are warnings: they check how a document is
written or kept, and none of them breaks the chain — a stale summary line
is worth fixing but must not block a commit. Checks 1-4, 6, 9, 11, 15 and 17
are errors: each one lets an unverifiable claim enter the definition of
done, or leaves the work item untraceable from its own code. Check 6 stays
silent for work items that have neither the section nor a coverage matrix,
so legacy items do not generate noise. The lint only runs on active
work-item gates, so it never re-scans archived items. Sections the older
formats carried (a status overview, a final verdict, Document Sync and
Repo Skills lines) are ignored.

## Reverse lookup mode

`--find <path-or-symbol>` answers the other direction of the same
question: given a file or function someone just reported a problem with,
which work item owns it. It scans every work directory under the docs
dir — active and archived — and reports Code Map hits first, then prose
mentions as candidates. A planned item's Code Map lives in `plan.md`; an
express item (fullstack-express) keeps the same table in its single
`record.md`, and both are read. This is what makes "update the docs" executable
rather than something the user has to say twice.

## Stages

`--stage pre-review` is the gate **before** a plan review round. What only
a review can supply is not checked yet: that every `REQ` has a row in a
coverage matrix (check 6), and that the review is closed (checks 2, 12).
Everything else must already hold. The default stage, `final`, checks
all of it: before a plan is reported ready, and before a work item is
finalized or archived.

## Code Map mode

`--code-map <repo>` compares a work item's Code Map with what a repo
actually changed: the staged diff, plus the commits of `--range A...B`
when given. `UNMAPPED:` lines are changed files no row lists — each needs
one. With `--range`, `UNTOUCHED:` lines are rows of that repo the diff
never touched: planned paths to drop, unless an earlier round changed
them. Deleted and binary files need no row. It reads `plan.md`, or an
express item's `record.md`.

Usage:
    python3 plan_lint.py <work-dir>
    python3 plan_lint.py --stage pre-review <work-dir>
    python3 plan_lint.py --quiet <work-dir>
    python3 plan_lint.py --code-map <repo> <work-dir>
    python3 plan_lint.py --code-map <repo> --range main...HEAD <work-dir>
    python3 plan_lint.py --find api/src/preferences/dark_mode.py
    python3 plan_lint.py --find ThemePreference <docs-dir>

Output (one field per line, machine-readable):
    STATUS=PASS|FAIL
    CHECKS=<n>  WARNINGS=<n>
    ERROR: <message>
    WARN: <message>

`--code-map` output:
    STATUS=PASS|FAIL
    CHANGED=<n>  UNMAPPED=<n>
    UNMAPPED: <repo> | <path>
    UNTOUCHED: <repo> | <path>

`--find` output:
    STATUS=OWNER|CANDIDATE|NONE
    CODEMAP: <work-dir> | <repo> | <path> | <symbols> | <change>
    SUBSTRING: <work-dir> | <repo> | <path> | <symbols> | <change>
    MENTION: <work-dir> | <file>:<line> | <text>
    HITS=<n>

Only `CODEMAP:` lines are ownership. `SUBSTRING:` rows matched a bare
name or a substring, and `MENTION:` lines are prose — both are places to
look, not claims that the item owns the file.

Exit codes: in lint and Code Map mode 0=PASS, 1=FAIL, 2=bad path or usage
(in Code Map mode also: not a git repo, or no Code Map to compare). In `--find`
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
import subprocess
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
# A status that still describes the item as not yet implemented. Only the
# text before the first dash or full stop is the position; what follows is
# detail ("in progress — planning took two rounds").
PLANNING_STATUS_RE = re.compile(
    r"规划中|待实施|\bplanning\b|\bready to implement\b", re.IGNORECASE
)
STATUS_DETAIL_RE = re.compile(r"[—–。\n]|\s-\s")
# A status whose position is "finished". One that names a part of the item
# ("phase 1 done") is still under way.
DONE_STATUS_RE = re.compile(
    r"^\W*(?:实施完成|已完成|已实施|done\b|completed?\b|implemented\b|"
    r"shipped\b|deployed\b)(?!.*(?:阶段|进行中|\bphase\b|\bwave\b))",
    re.IGNORECASE,
)
# An Evidence result that is not a result yet.
OPEN_RESULT_RE = re.compile(
    r"^\W*(?:待核验|部分|pending\b|partial\b)", re.IGNORECASE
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
# keying only on the prefix would miss it.
LEGACY_CODE_REVIEW_RE = re.compile(r"^##\s.*\bReview Round\b", re.IGNORECASE)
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
# How older items end a loop that stopped without converging: a record
# after the last round. It is not a round: no number, no findings.
PLAN_REVIEW_CLOSURE_RE = re.compile(
    r"^##\s+(?:Plan Review Closure|方案审查收口)", re.IGNORECASE
)
RESIDUAL_RE = re.compile(
    r"\*\*\s*(?:Residual|残留)\s*\*\*\s*[:：]\s*(.+)", re.IGNORECASE
)
RISK_ID_RE = re.compile(r"\b[RA]\d+\b")
# How a finding ended, written on the finding itself as a bold label. The
# label must be the whole bold run (plus a parenthetical or a colon), so
# "**Fixed-size buffer**" or "the API rejected it" is not an outcome.
_LABEL_END = r"\s*(?:[(（][^)）*\n]*[)）])?\s*[:：。.]?\s*\*\*"
FIXED_RE = re.compile(
    r"\*\*\s*(?:Fixed|Fix applied|已修复|已修订|已修|已解决|已采纳)" + _LABEL_END,
    re.IGNORECASE,
)
REJECTED_RE = re.compile(
    r"\*\*\s*(?:Rejected|已拒绝)" + _LABEL_END, re.IGNORECASE
)
BECAME_RISK_RE = re.compile(
    r"\*\*\s*(?:Risk|转为风险)" + _LABEL_END + r"(.*)",
    re.IGNORECASE | re.DOTALL,
)
FINDING_START_RE = re.compile(r"^(\s*)[-*]\s*\[P([0-9])\]")
LIST_ITEM_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s")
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

CLOSING_VERDICTS = ("PASS", "PASS_WITH_RISKS")

# When the lint runs. `pre-review` leaves out what only the coming review
# round can supply; `final` checks everything.
STAGE_PRE_REVIEW = "pre-review"
STAGE_FINAL = "final"
STAGES = (STAGE_PRE_REVIEW, STAGE_FINAL)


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


def parse_open_evidence(review_text: str) -> list[tuple[str, str]]:
    """Return (SC id, result) for Evidence rows that hold no result yet."""
    body = find_section_body(review_text, EVIDENCE_HEADINGS) or ""
    found: list[tuple[str, str]] = []
    for line in body.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not OPEN_RESULT_RE.match(cells[1]):
            continue
        found.extend((sc, cells[1]) for sc in SC_ID_RE.findall(cells[0]))
    return found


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


def parse_findings(round_body: str) -> list[tuple[str, str]]:
    """Return (severity, whole text) for every `- [P<n>]` finding.

    A finding runs from its bullet to the next bullet at the same or a
    shallower indent, the next heading, or a paragraph that follows a
    blank line at that indent — so an outcome written on a wrapped line or
    in a sub-bullet still belongs to its finding.
    """
    findings: list[tuple[str, list[str]]] = []
    indent: int | None = None
    after_blank = False
    for line in round_body.splitlines():
        start = FINDING_START_RE.match(line)
        if start:
            indent = len(start.group(1))
            findings.append((start.group(2), [line]))
            after_blank = False
            continue
        if indent is None:
            continue
        if not line.strip():
            after_blank = True
            continue
        depth = len(line) - len(line.lstrip())
        ends = line.lstrip().startswith("#") or (
            depth <= indent and (after_blank or LIST_ITEM_RE.match(line))
        )
        after_blank = False
        if ends:
            indent = None
            continue
        findings[-1][1].append(line)
    return [(severity, "\n".join(lines).strip()) for severity, lines in findings]


def open_p0_findings(round_body: str) -> list[str]:
    """Return the `[P0]` findings of a round that were not rejected.

    A P0 marked fixed is still open: whether the fix works is what the
    next round establishes.
    """
    return [
        text
        for severity, text in parse_findings(round_body)
        if severity == "0" and not REJECTED_RE.search(text)
    ]


def open_p1_findings(round_body: str) -> list[str]:
    """Return the `[P1]` findings of a round that state no outcome."""
    return [
        text
        for severity, text in parse_findings(round_body)
        if severity == "1"
        and not FIXED_RE.search(text)
        and not REJECTED_RE.search(text)
        and not BECAME_RISK_RE.search(text)
    ]


def _outcome_findings(last: PlanReviewRound, plan_text: str) -> list[Finding]:
    """Validate a `NEEDS_FIXES` round that no later round follows.

    It is closed when every blocking finding states how it ended. A round
    whose findings cannot be read (no `- [P0]` / `- [P1]` bullet) is never
    closed this way: nothing on the page says what was done about it.
    """
    blocking = [f for f in parse_findings(last.body) if f[0] in ("0", "1")]
    prefix = f"plan review is not closed: last round {last.number} ended in "
    if not blocking:
        return [
            Finding(
                "ERROR",
                f"{prefix}{last.verdict} and lists no '- [P0]' / '- [P1]' "
                "finding — nothing states what was fixed; run another round",
            )
        ]
    findings: list[Finding] = []
    p0 = open_p0_findings(last.body)
    if p0:
        findings.append(
            Finding(
                "ERROR",
                f"{prefix}{last.verdict} with {len(p0)} open P0 finding(s) — "
                "a P0 fix is verified by another round, and a P0 never "
                "closes as a known risk: " + p0[0][:80],
            )
        )
    p1 = open_p1_findings(last.body)
    if p1:
        findings.append(
            Finding(
                "ERROR",
                f"{prefix}{last.verdict} and {len(p1)} P1 finding(s) state no "
                "outcome — end each with '**Fixed**: <what changed>' / "
                "'**已修复**：…', '**Rejected**: <why>' / '**已拒绝**：…', or "
                "'**Risk**: R<n>' / '**转为风险**：R<n>': " + p1[0][:80],
            )
        )
    declared = set(RISK_ID_RE.findall(plan_text))
    for severity, text in blocking:
        match = BECAME_RISK_RE.search(text)
        if severity != "1" or match is None:
            continue
        cited = set(RISK_ID_RE.findall(match.group(1)))
        if not cited or cited - declared:
            findings.append(
                Finding(
                    "ERROR",
                    f"round {last.number} turns a P1 into a risk that "
                    f"{PLAN_FILE} does not declare ("
                    + (", ".join(sorted(cited - declared)) or "no R<n> cited")
                    + ") — add the row to its Risks table: " + text[:80],
                )
            )
    return findings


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


def lint_work_dir(work_dir: Path, stage: str = STAGE_FINAL) -> list[Finding]:
    """Lint one work directory. Returns findings (errors and warnings).

    `stage` is `pre-review` before a plan review round, which leaves out
    what only that round can supply, and `final` otherwise.
    """
    findings: list[Finding] = []
    final = stage == STAGE_FINAL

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
    findings.extend(_check_plan_review_rounds(review_text, plan_text, stage))
    findings.extend(_check_task_ids(plan_text, review_text))
    findings.extend(_check_task_refs_in_plan(plan_text))
    findings.extend(_check_task_list_ids(plan_text))
    findings.extend(
        _check_requirements_of_record(analysis_text, review_text, stage)
    )
    findings.extend(_check_placeholders(plan_text, analysis_text))
    findings.extend(_check_finding_discipline(review_text))
    findings.extend(_check_summary_section(plan_text))
    if final:
        findings.extend(_check_summary_freshness(plan_text, review_text))
        findings.extend(_check_evidence_closed(plan_text, review_text))
    findings.extend(_check_code_map(plan_text))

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
    review_text: str, plan_text: str = "", stage: str = STAGE_FINAL
) -> list[Finding]:
    """Checks 2 and 3 — the review loop is closed and numbered.

    Before a round there is nothing to close: round 1 has not run, and a
    `NEEDS_FIXES` round is exactly what the next one follows. Only the
    numbering and the presence of a verdict are checked then.
    """
    rounds = parse_plan_review_rounds(review_text)
    if not rounds:
        if stage == STAGE_PRE_REVIEW:
            return []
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
    elif last.verdict in CLOSING_VERDICTS or stage == STAGE_PRE_REVIEW:
        return findings
    elif last.verdict == "NEEDS_FIXES":
        closure = parse_plan_review_closure(review_text)
        if closure is not None:
            findings.extend(_closure_findings(closure, last, plan_text))
        else:
            findings.extend(_outcome_findings(last, plan_text))
    else:
        findings.append(
            Finding(
                "ERROR",
                f"plan review is not closed: last round {last.number} ended in "
                f"{last.verdict} — apply the user's answer, then run another "
                "round on it",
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
    analysis_text: str, review_text: str, stage: str = STAGE_FINAL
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
    if uncited and stage == STAGE_FINAL:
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
    """Check 12 — the summary, the item's one status, is not left behind."""
    body = find_section_body(plan_text, SUMMARY_HEADINGS)
    if body is None:
        return []  # check 8 owns the missing-section case
    status = _summary_status_field(body)
    if status is None:
        # Older prose summaries carry no status field, so nothing is
        # claiming a position. Same legacy escape as checks 6 and 8.
        return []

    if _has_code_review_round(review_text):
        # Planning is over, so its last round is history; the status must
        # have moved on with the item.
        position = STATUS_DETAIL_RE.split(status.strip(), maxsplit=1)[0]
        stale = PLANNING_STATUS_RE.search(position)
        if stale is None:
            return []
        return [
            Finding(
                "WARN",
                f"{PLAN_FILE}'s '## 摘要' / '## Summary' status still says "
                f"'{stale.group(0)}' although code has been reviewed — it is "
                "the only place the item's status is written; state where the "
                "implementation stands",
            )
        ]

    rounds = parse_plan_review_rounds(review_text)
    if not rounds:
        return []  # nothing reviewed yet, so there is no position to state

    newest = rounds[-1]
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


def _check_evidence_closed(plan_text: str, review_text: str) -> list[Finding]:
    """Check 17 — a finished item has no Evidence row without a result."""
    status = _summary_status_field(
        find_section_body(plan_text, SUMMARY_HEADINGS) or ""
    )
    if status is None:
        return []
    position = STATUS_DETAIL_RE.split(status.strip(), maxsplit=1)[0]
    if not DONE_STATUS_RE.match(position):
        return []
    still_open = parse_open_evidence(review_text)
    if not still_open:
        return []
    return [
        Finding(
            "ERROR",
            f"{PLAN_FILE}'s status says the item is done, but the Evidence "
            "table has no final result for: "
            + ", ".join(f"{sc} ({result[:40]})" for sc, result in still_open)
            + " — write ✅, ❌, or ⚠️ Skipped / ⚠️ 跳过 with the reason",
        )
    ]


def _is_dir(path: Path) -> bool:
    """`Path.is_dir()`, with an unreadable location counted as absent."""
    try:
        return path.is_dir()
    except OSError:
        return False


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
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue
        for child in children:
            if child.name.startswith("."):
                continue
            changes = child / "changes"
            if _is_dir(changes) and any(
                _is_dir(changes / work_type) for work_type in WORK_ITEM_TYPES
            ):
                return child
    return None


def parse_numstat(text: str) -> list[str]:
    """Return the text files of a `git diff --numstat -z --no-renames`.

    Binary files (counted as `-`) are left out: nobody looks up an image
    by symbol, and asset rows would bury the ones a lookup needs.
    """
    paths: list[str] = []
    for record in text.split("\0"):
        parts = record.split("\t", 2)
        if len(parts) == 3 and parts[0] != "-":
            paths.append(parts[2])
    return paths


def repo_names(repo: Path, work_dir: Path) -> list[str]:
    """Return the names a Code Map may use for a repo, preferred first.

    The workspace-relative directory comes first (what the templates ask
    for); the bare directory name is accepted too.
    """
    resolved = repo.resolve()
    names = [resolved.name]
    for root in work_dir.resolve().parents:
        if (root / CONFIG_FILENAME).is_file():
            if root in resolved.parents:
                names.insert(0, resolved.relative_to(root).as_posix())
            break
    return list(dict.fromkeys(names))


def compare_code_map(
    rows: list[dict[str, str]],
    names: list[str],
    changed: list[str],
    touched: list[str],
) -> tuple[list[str], list[str]]:
    """Compare a repo's changed files with its Code Map rows.

    `changed` are the files that need a row; `touched` adds the deleted
    and binary ones, so their rows are not called untouched. Returns
    (changed files no row lists, row paths the diff never touched).
    """
    known = {normalize_path(name) for name in names}
    own_rows = [
        row
        for row in rows
        if normalize_path(row["repository"]) in known
        or row["repository"] in {"—", "-"}
    ]

    def spellings(path: str) -> set[str]:
        plain = normalize_path(path)
        return {plain, *(f"{name}/{plain}" for name in known)}

    mapped = {c for row in own_rows for c in code_map_row_candidates(row)}
    seen = {s for path in touched for s in spellings(path)}
    unmapped = [path for path in changed if not spellings(path) & mapped]
    untouched = [
        row["path"]
        for row in own_rows
        if not set(code_map_row_candidates(row)) & seen
    ]
    return unmapped, untouched


def _git(repo: Path, *args: str) -> str:
    """Return a git command's output. Raises ValueError on failure."""
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        reason = result.stderr.strip().splitlines() or ["git failed"]
        raise ValueError(reason[0])
    return result.stdout


def _changed_files(
    repo: Path, commit_range: str | None
) -> tuple[list[str], list[str]]:
    """Return (files that need a Code Map row, every file touched).

    `--relative` keeps paths relative to `repo` even when it is a
    directory inside a larger git repo; `--no-renames` reports a moved
    file under its new path.
    """
    # Outside a git repo `git diff` silently switches to comparing files.
    _git(repo, "rev-parse", "--git-dir")
    diff = ("diff", "--relative", "--no-renames", "-z")
    scopes = [["--cached"]]
    if commit_range:
        scopes.append([commit_range])
    changed: list[str] = []
    touched: list[str] = []
    for scope in scopes:
        changed += parse_numstat(
            _git(repo, *diff, "--numstat", "--diff-filter=d", *scope)
        )
        names = _git(repo, *diff, "--name-only", *scope)
        touched += [path for path in names.split("\0") if path]
    return sorted(set(changed)), sorted(set(touched))


def run_code_map(repo: Path, work_dir: Path, commit_range: str | None) -> int:
    """`--code-map`: print the changed files the Code Map does not list."""
    rows: list[dict[str, str]] | None = None
    for name in CODE_MAP_FILES:
        rows = parse_code_map_rows(read(work_dir / name))
        if rows is not None:
            break
    if rows is None:
        print(
            f"ERROR: no Code Map table in {work_dir} ({' or '.join(CODE_MAP_FILES)})",
            file=sys.stderr,
        )
        return 2
    try:
        changed, touched = _changed_files(repo, commit_range)
    except (OSError, ValueError) as error:
        print(f"ERROR: cannot read changes in {repo}: {error}", file=sys.stderr)
        return 2
    if not touched:
        # A comparison with nothing would pass without having checked anything.
        print(
            f"ERROR: nothing is staged in {repo}"
            + (f" and {commit_range} is empty" if commit_range else "")
            + " — stage the change first, or pass --range A...B for commits",
            file=sys.stderr,
        )
        return 2
    names = repo_names(repo, work_dir)
    unmapped, untouched = compare_code_map(rows, names, changed, touched)
    print(f"STATUS={'FAIL' if unmapped else 'PASS'}")
    print(f"CHANGED={len(changed)}  UNMAPPED={len(unmapped)}")
    for path in unmapped:
        print(f"UNMAPPED: {names[0]} | {path}")
    if commit_range:
        for path in untouched:
            print(f"UNTOUCHED: {names[0]} | {path}")
    return 1 if unmapped else 0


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
        "--stage",
        choices=STAGES,
        default=STAGE_FINAL,
        help="Lint stage: pre-review before a plan review round, final "
        "(default) before reporting, finalizing, or archiving",
    )
    parser.add_argument(
        "--code-map",
        metavar="REPO",
        help="Code Map mode: list the changed files of this repo (staged, "
        "plus --range) that the work item's Code Map does not list",
    )
    parser.add_argument(
        "--range",
        metavar="A...B",
        help="Commits to include in --code-map, e.g. main...HEAD",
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
    if args.range and not args.code_map:
        parser.error("--range is only meaningful with --code-map")
    if not args.work_dir:
        parser.error("work_dir is required unless --find is used")

    work_dir = Path(args.work_dir)
    if not work_dir.is_dir():
        print(f"ERROR: not a directory: {work_dir}", file=sys.stderr)
        return 2

    if args.code_map:
        return run_code_map(Path(args.code_map), work_dir, args.range)

    findings = lint_work_dir(work_dir, args.stage)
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
