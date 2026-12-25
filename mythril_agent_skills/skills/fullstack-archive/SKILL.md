---
name: fullstack-archive
description: >
  Archives a finished work item — planned (four documents) or express (one
  record.md from fullstack-express) — by moving its directory from
  changes/TYPE/ to changes/archive/YYYY-MM-DD-TYPE-NAME/; the directory
  location is its lifecycle state. Refuses unfinished work (failing Success
  Criteria, an open code review, an express item the user has not
  accepted) unless an override is recorded. Triggers: "fullstack archive",
  "archive it", "归档", "验收通过，归档", "做完了", "ship it", "merged", "收尾".
  NOT for workspace issues: issues/ belongs to fullstack-issue-archive; on a
  bare "archive it", list both and ask.
license: Apache-2.0
---

# Fullstack Archive

Move a completed work item out of the active listing and into the
archive. This is the **only** state transition a work item makes —
one directory move, atomic and unambiguous.

## Core Principle — The Move Is the State

A work item's lifecycle state is its directory location:

| Location | State |
|----------|-------|
| `changes/feat\|refactor\|fix/<work-name>/` | Active (in progress) |
| `changes/archive/YYYY-MM-DD-<type>-<work-name>/` | **Archived** (done) |

There is no `Status` field to update. Archiving IS the status change.
After archiving, the work item is closed for good — no further edits.

## Two Kinds of Work Item

Both kinds live under `changes/<type>/<name>/` and archive the same way;
the files in the directory tell them apart, and only the done gate
differs:

| Kind | Directory holds | Created by | Done gate |
|------|-----------------|------------|-----------|
| **full** | `analysis.md`, `plan.md`, `progress.md`, `review.md` | `fullstack-propose` → `fullstack-apply` | 2a-full |
| **express** | `record.md` only | `fullstack-express` | 2a-express — includes the user's acceptance |

Never guess the kind from the name or the conversation — ask the script:

```bash
python3 SKILL_PATH/scripts/record_lint.py --kind <work-dir>
```

`KIND=full` or `KIND=express` → that gate. `KIND=conflict` (both
`record.md` and `plan.md`: an escalation to a planned item that did not
finish) or `KIND=unknown` → STOP, show the directory listing, and ask.

## Prerequisites — Workspace Validation Gate

Do not proceed until this gate passes: run `check_workspace.py` and
inspect its output. Later steps need the docs dir it reports.

```bash
python3 SKILL_PATH/scripts/check_workspace.py
```

`SKILL_PATH` is this skill's own installed directory (the folder holding
this `SKILL.md`), wherever the host installed it.

- `WORKSPACE_VALID=true` → proceed to Step 1
- `WORKSPACE_VALID=false` → STOP and relay each `MISSING=` item with
  the fix it names. A `layout_version` item means the workspace was found but
  does not match this skill: older → re-run `fullstack-init` to migrate it;
  newer → update the fullstack skills. Only when `fullstack.json`, `AGENTS.md`
  or `.agents` is missing: `cd` to the workspace root and restart the agent,
  or run `fullstack-init` for a new workspace.

Record `DOCS_DIR` for the archive path.

## Docs Repo Preflight

Before writing anything to the docs repo (it has no feature branches —
every commit lands on its default branch):

```bash
python3 SKILL_PATH/scripts/git_preflight.py <docs-dir> --docs --pull
```

- `VERDICT=BLOCKED`, or `not_on_default` in `ISSUES` → STOP and tell the
  user in one line (the branch it is on, or the rebase / merge in
  progress); nothing is written.
- `diverged` or `pull_failed` → tell the user in one line and continue;
  the commit stays local.
- `NO_GIT` → write without committing, and say so.
- Other people's uncommitted files in the docs repo are fine: commit only
  the paths this skill touched
  — never `git add -A` or `git add .` at the docs root.

## Language Selection

The archive report, changelog entry text, and user-facing messages should
match the language of the user's prompt.

1. If the user **explicitly requests a language** → use that language.
2. If the user's prompt contains **any Chinese characters** → use Chinese.
3. Otherwise → use English (default).

This does NOT affect archive directory names or moved file names (always
lowercase-hyphenated English). Text written into an existing document
(the `### Verdict` / `### 结论` section check, changelog entries) follows
that document's own language.

## Step 1 — Route by Target Type, Then Identify the Work Item

There are two archives in a fullstack workspace: work items under
`changes/` and issues under `issues/`. Check the first matching row
BEFORE doing anything else:

| # | Signal | Target | Action |
|---|--------|--------|--------|
| 1 | Path under `<docs-dir>/changes/archive/` | Work item, already archived | Report it is already archived; stop. |
| 2 | Path under `<docs-dir>/changes/{feat,refactor,fix}/` | Work item | Continue with this skill |
| 3 | Path under `<docs-dir>/issues/archive/` | Issue, already closed | Report it is already closed; stop. |
| 4 | Path under `<docs-dir>/issues/` | Issue | STOP — hand off to `fullstack-issue-archive` |
| 5 | Bare name matching exactly one active work item | Work item | Continue; confirm the match with the user |
| 6 | Bare name matching exactly one active issue | Issue | STOP — hand off to `fullstack-issue-archive` |
| 7 | Bare "archive it" / "归档一下" with no name | Ambiguous | List active work items AND active issues, then ask which one; route by the answer |

Rules:

- **Path beats prose.** When the user gave a path, the tree it lives in
  decides the type — never the user's wording. `changes/` → this skill;
  `issues/` → `fullstack-issue-archive`.
- **Context counts.** Work item names, plans, branch names, Progress/
  Review references point at a work item. Issue names, symptoms (现象),
  `log/` evidence, or an `issues/…` back-reference point at an issue.
- **One match or ask.** If a bare name matches more than one candidate,
  list the candidates with their paths and ask — do not guess.
- Never close an issue from this skill, and never archive a work item
  from `fullstack-issue-archive` — say what you found and invoke the
  right skill.

Then identify the work item:

1. **If the user named a work item** (e.g. "archive add-dark-mode"),
   locate it under `<docs-dir>/changes/<type>/<work-name>/`.
2. **If the user said "archive it" without naming it**, list the active
   work items under `changes/{feat,refactor,fix}/` and ask which one. Show
   each item's kind, and for express items its acceptance
   (`ACCEPTANCE=` from `record_lint.py <work-dir>`):

   ```
   fix/voice-empty-playback   (express · pending acceptance)
   feat/dark-mode             (planned)
   ```
3. **If the named item is already archived**, report that it's already
   in the archive and stop.

Confirm the type (feat / refactor / fix) — it comes from the parent
directory name — and determine the kind (see "Two Kinds of Work Item").

## Step 2 — Verify Done State and Check Integrity

### 2a-full — Done gate (BLOCKING): planned item

**"Archive it" is not proof that the work is finished.** Read `plan.md`,
`review.md`, and `progress.md` and verify all of the following:

| Check | Done when | Not done when |
|-------|-----------|---------------|
| Success Criteria | every criterion in `plan.md` has an Evidence row in `review.md` marked `✅ Pass` / `✅ 通过`, or is explicitly waived (`⚠️ Skipped` / `⚠️ 跳过`) with a documented reason the user has accepted | any `❌ Fail` / `❌ 未通过`, `待核验` / `Pending`, missing row, or an unaccepted `⚠️ Skipped` / `⚠️ 跳过` |
| Code review | the newest code-review round (the last `### Verdict` / `### 结论`; an older item may state it only in a Status Overview) is closed: `PASS` / `PASS_WITH_RISKS`, or `NEEDS_FIXES` with no P0 open and every P1 marked **Fixed** / **Rejected** / **Risk** (`已修复` / `已拒绝` / `转为风险`) on its own line | `NEEDS_FIXES` with a finding that does not say how it ended, `FAIL`, `NEEDS_USER_DECISION`, or no code-review verdict at all |
| Open work | `plan.md` §Summary says done, every task is ticked or dropped with a reason, and whatever it still lists under "needed from you" has happened (ask in one question when you cannot tell); an older item says this at the end of `progress.md` | in progress, an open blocker, or an unresolved decision |

If any row is "not done", **STOP** — report `NOT DONE` with the failing
checks and do not archive. Ask the user to finish the work or to
explicitly confirm an early archive.

**Informed override.** If the user explicitly says to archive anyway
after hearing the failures, append a dated entry to `progress.md` BEFORE
the move, recording the unmet checks and the user's decision (e.g.
`Archived with SC3 ⚠️ Skipped by user decision`). Then continue. An
archived item must read as unfinished when it is unfinished — the move
must never imply completion.

### 2a-express — Done gate (BLOCKING): express item

Run the record's own gate — it checks what the full gate checks across
four documents, in one file:

```bash
python3 SKILL_PATH/scripts/record_lint.py <work-dir>
```

| Check | Done when | Not done when |
|-------|-----------|---------------|
| Record | `STATUS=PASS` — every criterion has a `✅` Verification row (a `⚠️` row needs a reason the user accepted), the newest review round is closed (`VERDICT=NEEDS_FIXES` passes only when every finding says how it ended), the Change Log has an entry | `STATUS=FAIL` — report its `ERROR:` lines |
| **User acceptance** | `ACCEPTANCE=accepted` — `## 用户验收` / `## User Acceptance` reads `已通过` / `Accepted` with a date and the user's words | `ACCEPTANCE=pending` or `missing` |
| Open work | the newest Change Log entry is not an open fix round or an unresolved decision | an in-progress tail |

A failing Record or Open-work row → **STOP**, report `NOT DONE` with the
failing checks, and do not archive. Acceptance is handled as follows.

**Acceptance is the user's statement, never your inference** — and "archive
it" alone is not one. With `ACCEPTANCE=pending`:

- The user's message says it passed ("验收通过，归档", "tested, all good —
  archive it") → set the status line to `**状态**：已通过（<date>）——「<their
  words, short>」` / `**Status**: Accepted (<date>) — "<their words>"`, add
  a dated Change Log entry, re-run `record_lint.py`, then continue.
- Otherwise ask once: "`record.md` shows pending acceptance — has the
  change passed your testing?" Yes → as above. No → stop; feedback goes to
  `fullstack-express`.

**Informed override** (archive without acceptance, or with a failing
check, because the user explicitly says so): append a dated Change Log
entry BEFORE the move, recording what is unmet and the user's decision;
leave the acceptance status as it is. The record must read as unaccepted
when it is.

### 2b — Document integrity (advisory, non-blocking)

**Express item**: `record_lint.py` already checked the record's sections
and Code Map; only the issue back-reference below remains (its
**来源** / **Source** header line).

**Planned item** — check the four work-tracking documents exist:

- `analysis.md`, `plan.md`, `progress.md`, `review.md`
- `plan.md` carries a `## 代码地图` / `## Code Map` table listing the files
  the item ended up actually owning. Archiving is the last moment that
  table can be corrected: nothing re-lints an archived item, and a stale
  map sends every later `--find` for those files to the wrong place. The
  archive stays in `--find`'s scope, so the map keeps working after the
  move — it is just never fixed again.

Also check `review.md` has at least one `### Verdict` (English) or
`### 结论` (Chinese) section.

Also check the issue back-reference: when `plan.md`'s **Source** /
**来源** points at an issue (an `issues/…` path), that issue directory
must already live under `<docs-dir>/issues/archive/`. If it is still in
the active area (`<docs-dir>/issues/<name>/`), report it and suggest
closing it first via `fullstack-issue-archive` — an archived work item
pointing at an active issue is a dangling reference — but archive
proceeds regardless.

**These integrity checks are advisory, not blocking.** Report any
deficiency to the user so they can fix the record or consciously accept
it. Completion is decided by the 2a done gate, not by document count.

## Step 3 — Optional Changelog Entry

If `<docs-dir>/` contains a changelog directory (e.g.
`robocontrol-changelog/`, `changelog/`), append an entry following that
directory's existing naming convention. Otherwise skip this step.

If a changelog entry is written, it is committed with the docs repo in
Step 5.

## Step 4 — Compute the Archive Target

Archive directory name:

```text
YYYY-MM-DD-<type>-<work-name>
```

Rules:

- **`<type>`**: from the source parent directory — `feat`, `fix`, or
  `refactor`.
- **`<date>`**: **today** (the archive day). This differs from
  `fullstack-docs-migration`, which uses the last-active day to
  preserve historical timestamps.
- **Idempotence**: if the source work-name already starts with
  `YYYY-MM-DD-` (a migration leftover), do NOT stack a second date —
  keep the existing date and insert the type after it:
  `2026-01-02-login-fix` → `2026-01-02-fix-login-fix`.
- **Collision**: if `<docs-dir>/changes/archive/YYYY-MM-DD-<type>-<work-name>/`
  already exists, **FAIL HARD** — do not overwrite. Report the collision
  and ask the user how to proceed.

## Step 5 — Archive

Move with `git mv` when the item is tracked, so the old path's deletion is
staged together with the new path (a plain `mv` followed by
`git add <new-path>` leaves the deletion unstaged):

```bash
cd <docs-dir>
mkdir -p changes/archive
SRC=changes/<type>/<work-name>
DST=changes/archive/YYYY-MM-DD-<type>-<work-name>
if git ls-files --error-unmatch "$SRC" >/dev/null 2>&1; then
  git mv "$SRC" "$DST"
else
  mv "$SRC" "$DST"
fi
```

Then stage everything this archive touched — the moved directory (with
any uncommitted edits inside it, such as an override entry in
`progress.md` or an acceptance written into `record.md`) and the changelog
entry from Step 3 — and commit:

```bash
git add -A -- "$DST" <changelog-file-if-written>
git status --short   # the old path must show as renamed/deleted, nothing left unstaged for it
git commit -m "docs: archive <work-name>"
```

## Step 6 — Report

Output a summary. A planned item:

```
Archived: <work-name> (<type>)
From: <docs-dir>/changes/<type>/<work-name>/
To:   <docs-dir>/changes/archive/YYYY-MM-DD-<type>-<work-name>/
Date: <YYYY-MM-DD>

Contents:
- analysis.md   ✓ / missing
- plan.md       ✓ / missing
- progress.md   ✓ / missing
- review.md     ✓ / missing  (verdict: present / missing)

Notes:
- <done-gate failures + any integrity warnings from Step 2>
- <informed override recorded in progress.md: yes/no>
- <changelog entry written: yes/no>
```

An express item:

```
Archived: <work-name> (<type>, express)
From: <docs-dir>/changes/<type>/<work-name>/
To:   <docs-dir>/changes/archive/YYYY-MM-DD-<type>-<work-name>/
Date: <YYYY-MM-DD>

record.md: lint PASS | verdict <VERDICT=, plus "all findings fixed or rejected" after NEEDS_FIXES>
Accepted: <YYYY-MM-DD — "<the user's words>" | NO — archived by override>

Notes:
- <override recorded in the Change Log: yes/no>
- <changelog entry written: yes/no>
```

## After Archiving

- **No further edits** to the archived directory. Future work on the
  same scope is a NEW work item.
- If the user later wants to continue the archived work, suggest
  `fullstack-propose` to create a successor (`<work-name>-vN`), which
  will reference the archived predecessor under `**Predecessor**:`.

## Requirements

- Python 3.10+
- Workspace initialized by `fullstack-init` (must pass workspace
  validation gate)
- A work item under `changes/{feat,refactor,fix}/` that the user
  confirms is done — for an express item, that the user has accepted

## Guardrails

- Archive is a move, not a copy. The work item leaves the active
  listing.
- Never overwrite an existing archive directory — fail hard on collision.
- Never reopen an archived directory. Successors are new work items.
- The 2a done gate is blocking: never archive an item with failing
  Success Criteria or an open code review, or an express item the user has
  not accepted. An informed override must be
  recorded before the move — in `progress.md`, or in an express item's
  `record.md` Change Log.
- Never write an express item's acceptance without the user's own words.
- Document integrity checks are advisory — report deficiencies, don't
  block.
- The docs repo is the only repo touched. No code repos are modified.
