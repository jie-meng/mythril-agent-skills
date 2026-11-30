#!/usr/bin/env python3
"""Lint an express work item's `record.md`, or tell a work item's kind.

An express work item is a small one-repo change tracked by a single
document, `record.md`, instead of the four documents of a planned work
item (`analysis.md`, `plan.md`, `progress.md`, `review.md`). Both kinds
live under `changes/<type>/<name>/` and are archived the same way; the
files in the directory are what tells them apart:

| Directory holds                  | KIND     |
|----------------------------------|----------|
| `record.md`, no `plan.md`        | express  |
| `plan.md`, no `record.md`        | full     |
| both                             | conflict |
| neither                          | unknown  |

`conflict` is never guessed away: an express item escalated to a planned
one has its `record.md` folded into the four documents and removed, so a
directory with both means the fold did not finish.

Stages (what must already be true):

- `plan` — before the code is written: a header naming the one repo the
  change touches (`**仓库**：` / `**Repo**:`), Original Requirements (REQ
  ids), Root Cause / Current State, Approach with a mermaid diagram or a
  written exemption, Success Criteria (SC ids), and a Code Map with at
  least one row, every row in that same repo.
- `done` — after the code is committed (and again at archive time):
  everything in `plan`, plus valid Code Map rows, a Verification row for
  every criterion with no `❌`, a closing code-review verdict, a dated
  Change Log entry, and a User Acceptance section.

User acceptance is reported, never failed on: the record waits for the
user at `pending` by design, and archiving decides what to do with it.

Usage:
    python3 record_lint.py --kind <work-dir>
    python3 record_lint.py <work-dir>                 # stage done
    python3 record_lint.py --stage plan <work-dir>

Output (one field per line, machine-readable):
    KIND=express|full|conflict|unknown
    STATUS=PASS|FAIL
    CHECKS=<n>  WARNINGS=<n>
    ACCEPTANCE=pending|accepted|missing
    VERDICT=<newest code-review verdict | none>
    ERROR: <message>
    WARN: <message>

`--kind` prints only the KIND line. Exit codes: 0 = PASS (or, with
`--kind`, any kind was determined), 1 = FAIL or a non-express directory
in lint mode, 2 = bad path or usage.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

RECORD_FILE = "record.md"
PLAN_FILE = "plan.md"

REQUIREMENTS_HEADINGS = ("## 需求原文", "## Original Requirements")
CONTEXT_HEADINGS = ("## 根因", "## 现状", "## Root Cause", "## Current State")
APPROACH_HEADINGS = ("## 方案", "## Approach")
SUCCESS_CRITERIA_HEADINGS = ("## 成功标准", "## Success Criteria")
CODE_MAP_HEADINGS = ("## 代码地图", "## Code Map")
VERIFICATION_HEADINGS = ("## 验证", "## Verification")
CHANGE_LOG_HEADINGS = ("## 变更记录", "## Change Log")
ACCEPTANCE_HEADINGS = ("## 用户验收", "## User Acceptance")

HEADING_RE = re.compile(r"^##\s+(.*)$", re.MULTILINE)
REQ_ID_RE = re.compile(r"\bREQ\d+\b")
SC_ID_RE = re.compile(r"\bSC\d+[a-z]?\b")
MERMAID_FENCE_RE = re.compile(r"^```mermaid\s*$", re.MULTILINE)
# `**图**：不适用——<reason>` / `**Diagram**: n/a — <reason>`: the only way
# to leave the diagram out, and it must say why.
DIAGRAM_EXEMPTION_RE = re.compile(
    r"\*\*\s*(?:图|Diagram)\s*\*\*\s*[:：]\s*(?:不适用|n/?a)\s*"
    r"(?:——|—|–|-|:|：|,|，)?\s*(.*)$",
    re.IGNORECASE | re.MULTILINE,
)
# Longest first: PASS_WITH_RISKS must be matched before PASS.
VERDICTS = ("PASS_WITH_RISKS", "NEEDS_USER_DECISION", "NEEDS_FIXES", "FAIL", "PASS")
VERDICT_RE = re.compile(r"\b(" + "|".join(VERDICTS) + r")\b")
CLOSING_VERDICTS = ("PASS", "PASS_WITH_RISKS")
DATED_ENTRY_RE = re.compile(r"^###\s+\d{4}-\d{2}-\d{2}\b", re.MULTILINE)
STATUS_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?[ \t]*(?:状态|Status)[ \t]*(?:\*\*)?[ \t]*[:：]"
    r"[ \t]*(?:\*\*)?(.*)$",
    re.MULTILINE | re.IGNORECASE,
)
ACCEPTED_MARKERS = ("已通过", "accepted")
PENDING_MARKERS = ("待验收", "pending")
PASS_MARKERS = ("✅",)
FAIL_MARKERS = ("❌",)
SKIP_MARKERS = ("⚠️", "⚠")
PLACEHOLDER_RE = re.compile(r"待确认|待定|\bTBD\b")
# `<用户原话>` / `<One to three sentences>` left over from the template:
# angle brackets around CJK text, or around ASCII words with a space. Code
# spans and fences are removed first, so `Promise<void>` or a mermaid
# `<br/>` never counts; HTML comments are skipped.
TEMPLATE_HOLE_RE = re.compile(
    r"<(?!!--)(?:[^<>\n|]*[\u4e00-\u9fff][^<>\n|]*|[A-Za-z][^<>\n|]*\s[^<>\n|]*)>"
)
CODE_FENCE_RE = re.compile(r"^```.*?^```[ \t]*$", re.MULTILINE | re.DOTALL)
CODE_SPAN_RE = re.compile(r"`[^`\n]*`")
WILDCARD_RE = re.compile(r"[*?\[\]]")
MULTI_PATH_RE = re.compile(r"[,，、]|\.\w+\s+\S+[\w./]*\.\w+")
PLACEHOLDER_PATH_RE = re.compile(
    r"^(?:—|-+|<[^\n>]*>|\{\{?[^\n}]*\}?\}|待定|TBD)$", re.IGNORECASE
)

# `**仓库**：robo-app` / `**Repo**: robo-app` in the header line(s) above
# the first `##` section; the value runs to the next `｜` / `|` field
# separator. The repo is how the user sees the change's scope.
REPO_FIELD_RE = re.compile(
    r"\*\*\s*(?:仓库|Repo(?:sitory)?)\s*\*\*\s*[:：]\s*([^｜|\n]*)",
    re.IGNORECASE,
)

# `**Scope override**: <reason>` / `**范围例外**：<原因>` in the header: the
# user explicitly chose to keep a multi-repo change on the express form
# after being told it exceeds the one-repo rule. It downgrades the
# cross-repo finding to a WARN; an empty or placeholder value does not count.
SCOPE_OVERRIDE_RE = re.compile(
    r"\*\*\s*(?:范围例外|Scope\s+override)\s*\*\*\s*[:：]\s*([^｜|\n]*)",
    re.IGNORECASE,
)

STAGES = ("plan", "done")


@dataclass(frozen=True)
class Finding:
    """One lint result. `level` is "ERROR" or "WARN"."""

    level: str
    message: str


@dataclass(frozen=True)
class LintResult:
    """Everything one lint run reports."""

    findings: list[Finding]
    acceptance: str
    verdict: str | None


def work_kind(work_dir: Path) -> str:
    """Return the work item's kind from the documents its directory holds."""
    has_record = (work_dir / RECORD_FILE).is_file()
    has_plan = (work_dir / PLAN_FILE).is_file()
    if has_record and has_plan:
        return "conflict"
    if has_record:
        return "express"
    if has_plan:
        return "full"
    return "unknown"


def split_sections(text: str) -> list[tuple[str, str]]:
    """Split markdown into (heading_line, body) pairs on `##` headings.

    Text before the first `##` heading is returned under an empty heading.
    Fenced code blocks are not special-cased: a record's fences hold
    mermaid, which never starts a line with `## `.
    """
    matches = list(HEADING_RE.finditer(text))
    if not matches:
        return [("", text)]
    sections: list[tuple[str, str]] = []
    if matches[0].start() > 0:
        sections.append(("", text[: matches[0].start()]))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections.append((match.group(0).strip(), text[match.end() : end]))
    return sections


def find_section_body(text: str, headings: tuple[str, ...]) -> str | None:
    """Return the body of the first section whose heading starts with one of
    `headings`, or None when there is no such section."""
    for heading, body in split_sections(text):
        if heading.startswith(headings):
            return body
    return None


def parse_table_rows(body: str) -> list[list[str]]:
    """Return the data rows of the first markdown tables in `body`.

    Header rows (the row above a `|---|` separator) and separators are
    dropped; cells are stripped of whitespace and backticks.
    """
    lines = [line.strip() for line in body.splitlines()]
    rows: list[list[str]] = []
    for index, line in enumerate(lines):
        if not line.startswith("|") or _is_separator(line):
            continue
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if _is_separator(following):
            continue
        rows.append([c.strip().strip("`").strip() for c in line.strip("|").split("|")])
    return rows


def _is_separator(line: str) -> bool:
    """True for a markdown table separator row such as `|---|:--:|`."""
    if not line.startswith("|"):
        return False
    inner = line.replace("|", "").strip()
    return bool(inner) and set(inner) <= set("-: ")


def parse_code_map_rows(text: str) -> list[dict[str, str]] | None:
    """Return the Code Map rows (repository, path, symbols, change), or None
    when the record has no Code Map section."""
    body = find_section_body(text, CODE_MAP_HEADINGS)
    if body is None:
        return None
    rows: list[dict[str, str]] = []
    for cells in parse_table_rows(body):
        if len(cells) < 2 or not cells[1]:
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


def normalize_repo(value: str) -> str:
    """Normalize a repo name for comparison: no backticks, no trailing slash."""
    return value.strip().strip("`").strip().rstrip("/\\").strip()


def parse_header_repo(text: str) -> str | None:
    """Return the header's repo value (possibly empty), or None when absent.

    Only the header — the text above the first `##` section — is searched,
    so a "Repo:" mention in the body never counts.
    """
    match = HEADING_RE.search(text)
    header = text[: match.start()] if match else text
    field = REPO_FIELD_RE.search(header)
    if field is None:
        return None
    return normalize_repo(field.group(1))


def parse_scope_override(text: str) -> str | None:
    """Return the header's scope-override reason, or None when absent/empty."""
    match = HEADING_RE.search(text)
    header = text[: match.start()] if match else text
    field = SCOPE_OVERRIDE_RE.search(header)
    if field is None:
        return None
    reason = field.group(1).strip()
    if not reason or reason.startswith("<") or PLACEHOLDER_PATH_RE.match(reason):
        return None
    return reason


def _check_repo_scope(text: str, rows: list[dict[str, str]] | None) -> list[Finding]:
    """The header names one repo, and every Code Map row stays inside it."""
    findings: list[Finding] = []
    repo = parse_header_repo(text)
    if repo is None:
        findings.append(
            Finding(
                "ERROR",
                "the header names no repo — add '**仓库**：<repo>' / "
                "'**Repo**: <repo>' to the line under the title; it is how "
                "the user sees the change's scope",
            )
        )
    elif repo.startswith("<"):
        findings.append(
            Finding(
                "WARN",
                f"the header's repo still holds a template placeholder: {repo}",
            )
        )
    elif not repo or PLACEHOLDER_PATH_RE.match(repo):
        findings.append(
            Finding(
                "ERROR",
                f"the header's repo is empty or a placeholder ({repo or 'empty'}) "
                "— name the repo the change touches",
            )
        )
        repo = None
    override = parse_scope_override(text)
    for row in rows or []:
        row_repo = normalize_repo(row["repository"])
        if not row_repo or row_repo in ("—", "-"):
            findings.append(
                Finding(
                    "ERROR",
                    f"Code Map row '{row['path']}' names no repo — fill the "
                    "repository column",
                )
            )
        elif repo and not repo.startswith("<") and row_repo != repo:
            if override:
                findings.append(
                    Finding(
                        "WARN",
                        f"Code Map row '{row['path']}' is in repo '{row_repo}', "
                        f"not the header's '{repo}' — kept on the express form "
                        f"by the user's scope override: {override}",
                    )
                )
            else:
                findings.append(
                    Finding(
                        "ERROR",
                        f"Code Map row '{row['path']}' is in repo '{row_repo}', "
                        f"not the header's '{repo}' — an express item touches "
                        "one repo; a second one means fullstack-propose (or, "
                        "if the user explicitly chose express anyway, record "
                        "'**Scope override**: <their words>' in the header)",
                    )
                )
    return findings


def parse_criteria_ids(text: str) -> list[str]:
    """Return the SC ids that open a Success Criteria list item, in order."""
    body = find_section_body(text, SUCCESS_CRITERIA_HEADINGS)
    if body is None:
        return []
    ids: list[str] = []
    for line in body.splitlines():
        match = re.match(r"^(?:[-*+]|\d+[.)])\s+(?:\*\*)?(SC\d+[a-z]?)\b", line)
        if match and match.group(1) not in ids:
            ids.append(match.group(1))
    return ids


def parse_verification_rows(text: str) -> dict[str, str]:
    """Return {SC id: result cell} for the Verification table rows."""
    body = find_section_body(text, VERIFICATION_HEADINGS)
    if body is None:
        return {}
    results: dict[str, str] = {}
    for cells in parse_table_rows(body):
        if len(cells) < 2:
            continue
        match = SC_ID_RE.search(cells[0])
        if match:
            results[match.group(0)] = cells[1]
    return results


def latest_verdict(text: str) -> str | None:
    """Return the newest code-review verdict in the Verification section.

    Review rounds are listed oldest first, so the last verdict token in
    the section is the newest one.
    """
    body = find_section_body(text, VERIFICATION_HEADINGS)
    if body is None:
        return None
    # Table rows hold criterion evidence, which may quote a test runner's
    # own "PASS"; only the review lines outside the table carry verdicts.
    prose = "\n".join(
        line for line in body.splitlines() if not line.strip().startswith("|")
    )
    found = VERDICT_RE.findall(prose)
    return found[-1] if found else None


def acceptance_state(text: str) -> str:
    """Return `accepted`, `pending`, or `missing` from the User Acceptance
    section's status line."""
    body = find_section_body(text, ACCEPTANCE_HEADINGS)
    if body is None:
        return "missing"
    match = STATUS_LINE_RE.search(body)
    if not match:
        return "missing"
    value = match.group(1).lower()
    if any(marker in value for marker in PENDING_MARKERS):
        return "pending"
    if any(marker in value for marker in ACCEPTED_MARKERS):
        return "accepted"
    return "missing"


def strip_code(text: str) -> str:
    """Return `text` without fenced code blocks and inline code spans."""
    return CODE_SPAN_RE.sub("", CODE_FENCE_RE.sub("", text))


def has_diagram_or_exemption(approach_body: str) -> tuple[bool, bool]:
    """Return (has_mermaid_block, has_exemption_with_reason)."""
    if MERMAID_FENCE_RE.search(approach_body):
        return True, False
    match = DIAGRAM_EXEMPTION_RE.search(approach_body)
    reason = match.group(1).strip() if match else ""
    return False, bool(reason)


def _check_plan_stage(text: str) -> list[Finding]:
    """Checks that hold from the moment the plan half is written."""
    findings: list[Finding] = []

    requirements = find_section_body(text, REQUIREMENTS_HEADINGS)
    if requirements is None:
        findings.append(
            Finding("ERROR", "no '## 需求原文' / '## Original Requirements' section")
        )
    elif not REQ_ID_RE.search(requirements):
        findings.append(
            Finding(
                "ERROR",
                "Original Requirements has no REQ<n> id — quote each ask "
                "verbatim as REQ1, REQ2, …",
            )
        )

    if find_section_body(text, CONTEXT_HEADINGS) is None:
        findings.append(
            Finding(
                "ERROR",
                "no '## 根因' / '## 现状' / '## Root Cause' / '## Current State' "
                "section",
            )
        )

    approach = find_section_body(text, APPROACH_HEADINGS)
    if approach is None:
        findings.append(Finding("ERROR", "no '## 方案' / '## Approach' section"))
    else:
        has_diagram, has_exemption = has_diagram_or_exemption(approach)
        if not has_diagram and not has_exemption:
            findings.append(
                Finding(
                    "ERROR",
                    "Approach has neither a ```mermaid diagram nor a "
                    "'**图**：不适用——<理由>' / '**Diagram**: n/a — <reason>' line",
                )
            )

    criteria = parse_criteria_ids(text)
    if find_section_body(text, SUCCESS_CRITERIA_HEADINGS) is None:
        findings.append(
            Finding("ERROR", "no '## 成功标准' / '## Success Criteria' section")
        )
    elif not criteria:
        findings.append(
            Finding(
                "ERROR",
                "Success Criteria lists no 'SC<n>' item — one verifiable "
                "criterion per list item",
            )
        )

    rows = parse_code_map_rows(text)
    if rows is None:
        findings.append(Finding("ERROR", "no '## 代码地图' / '## Code Map' section"))
    elif not rows:
        findings.append(
            Finding(
                "ERROR",
                "the Code Map has no data row — list the files the change "
                "will touch",
            )
        )
    findings.extend(_check_repo_scope(text, rows))

    for name, headings in (
        ("Root Cause / Current State", CONTEXT_HEADINGS),
        ("Approach", APPROACH_HEADINGS),
        ("Success Criteria", SUCCESS_CRITERIA_HEADINGS),
    ):
        body = find_section_body(text, headings) or ""
        if PLACEHOLDER_RE.search(body):
            findings.append(
                Finding("WARN", f"{name} still holds a TBD / 待定 / 待确认 placeholder")
            )
        hole = TEMPLATE_HOLE_RE.search(strip_code(body))
        if hole:
            findings.append(
                Finding(
                    "WARN",
                    f"{name} still holds a template placeholder: {hole.group(0)}",
                )
            )
    return findings


def _check_code_map_rows(rows: list[dict[str, str]]) -> list[Finding]:
    """Shape checks on Code Map rows, the same rules as a plan's Code Map."""
    findings: list[Finding] = []
    for row in rows:
        path = row["path"]
        label = f"{row['repository']} | {path}"
        if PLACEHOLDER_PATH_RE.match(path):
            findings.append(
                Finding("ERROR", f"Code Map row '{label}' names no file")
            )
        elif WILDCARD_RE.search(path):
            findings.append(
                Finding(
                    "ERROR",
                    f"Code Map row '{label}' is a glob — one row per file",
                )
            )
        elif MULTI_PATH_RE.search(path):
            findings.append(
                Finding(
                    "ERROR",
                    f"Code Map row '{label}' lists more than one file — one "
                    "row per file",
                )
            )
        elif path.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", path):
            findings.append(
                Finding(
                    "ERROR",
                    f"Code Map row '{label}' is not repo-relative",
                )
            )
    return findings


def _check_done_stage(text: str) -> list[Finding]:
    """Checks that hold once the change is implemented and reviewed."""
    findings: list[Finding] = []
    findings.extend(_check_code_map_rows(parse_code_map_rows(text) or []))

    if find_section_body(text, VERIFICATION_HEADINGS) is None:
        findings.append(Finding("ERROR", "no '## 验证' / '## Verification' section"))
    else:
        results = parse_verification_rows(text)
        for sc_id in parse_criteria_ids(text):
            result = results.get(sc_id)
            if result is None:
                findings.append(
                    Finding(
                        "ERROR",
                        f"{sc_id} has no Verification row — every criterion "
                        "needs its evidence",
                    )
                )
            elif any(marker in result for marker in FAIL_MARKERS):
                findings.append(Finding("ERROR", f"{sc_id} is ❌ in Verification"))
            elif any(marker in result for marker in SKIP_MARKERS):
                findings.append(
                    Finding(
                        "WARN",
                        f"{sc_id} is ⚠️ skipped — the reason must be one the "
                        "user accepts",
                    )
                )
            elif not any(marker in result for marker in PASS_MARKERS):
                findings.append(
                    Finding(
                        "ERROR",
                        f"{sc_id}'s Verification result is '{result}' — use "
                        "✅ / ❌ / ⚠️",
                    )
                )
        verdict = latest_verdict(text)
        if verdict is None:
            findings.append(
                Finding(
                    "ERROR",
                    "Verification records no code-review verdict — the "
                    "independent review is mandatory",
                )
            )
        elif verdict not in CLOSING_VERDICTS:
            findings.append(
                Finding(
                    "ERROR",
                    f"the newest code-review verdict is {verdict} — only "
                    "PASS / PASS_WITH_RISKS closes the review",
                )
            )

    log = find_section_body(text, CHANGE_LOG_HEADINGS)
    if log is None:
        findings.append(Finding("ERROR", "no '## 变更记录' / '## Change Log' section"))
    elif not DATED_ENTRY_RE.search(log):
        findings.append(
            Finding(
                "ERROR",
                "the Change Log has no '### YYYY-MM-DD — …' entry",
            )
        )

    if acceptance_state(text) == "missing":
        findings.append(
            Finding(
                "ERROR",
                "no '## 用户验收' / '## User Acceptance' section with a "
                "'**状态**：待验收 | 已通过' / '**Status**: Pending | Accepted' line",
            )
        )
    return findings


def lint_record(text: str, stage: str = "done") -> LintResult:
    """Lint a record's text at the given stage."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage!r} (expected one of {STAGES})")
    findings = _check_plan_stage(text)
    if stage == "done":
        findings.extend(_check_done_stage(text))
    return LintResult(
        findings=findings,
        acceptance=acceptance_state(text),
        verdict=latest_verdict(text),
    )


def format_result(kind: str, result: LintResult) -> str:
    """Render a lint result in the machine-readable output format."""
    errors = [f for f in result.findings if f.level == "ERROR"]
    warnings = [f for f in result.findings if f.level == "WARN"]
    lines = [
        f"KIND={kind}",
        f"STATUS={'FAIL' if errors else 'PASS'}",
        f"CHECKS={len(result.findings)}  WARNINGS={len(warnings)}",
        f"ACCEPTANCE={result.acceptance}",
        f"VERDICT={result.verdict or 'none'}",
    ]
    lines.extend(f"ERROR: {f.message}" for f in errors)
    lines.extend(f"WARN: {f.message}" for f in warnings)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code."""
    parser = argparse.ArgumentParser(
        description="Lint an express work item's record.md, or report a "
        "work item's kind.",
    )
    parser.add_argument("work_dir", help="The work item directory")
    parser.add_argument(
        "--kind",
        action="store_true",
        help="Print only KIND=express|full|conflict|unknown",
    )
    parser.add_argument(
        "--stage",
        choices=STAGES,
        default="done",
        help="plan: before implementation; done: after (default)",
    )
    args = parser.parse_args(argv)

    work_dir = Path(args.work_dir)
    if not work_dir.is_dir():
        print(f"ERROR: not a directory: {work_dir}", file=sys.stderr)
        return 2

    kind = work_kind(work_dir)
    if args.kind:
        print(f"KIND={kind}")
        return 0

    if kind != "express":
        print(f"KIND={kind}")
        print("STATUS=FAIL")
        hint = {
            "full": "a planned work item — lint it with plan_lint.py",
            "conflict": "both record.md and plan.md exist — an escalation "
            "to a planned item did not finish folding record.md in; ask the "
            "user which one is current",
            "unknown": "neither record.md nor plan.md exists",
        }[kind]
        print(f"ERROR: not an express work item: {hint}")
        return 1

    text = (work_dir / RECORD_FILE).read_text(encoding="utf-8")
    result = lint_record(text, args.stage)
    print(format_result(kind, result))
    return 1 if any(f.level == "ERROR" for f in result.findings) else 0


if __name__ == "__main__":
    sys.exit(main())
