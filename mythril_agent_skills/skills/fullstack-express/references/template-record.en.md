# `record.md` template (English)

One document is the whole record of an express work item. It is written in
two passes: **before implementation**, up to and including the Code Map
(the files you plan to touch); **after implementation**, the rest. Aim for
40–80 lines — it is written for whoever reads the record later, not for
this session.

Writing rules:

- **Conclusion first, plain words.** Each section's first sentence is the
  conclusion; explain a term in one sentence the first time it appears.
- **Quote requirements verbatim** — the user's words, the Jira text, the
  issue's symptom; one `REQ<n>` per ask. Do not paraphrase: only the
  original wording exposes a narrowed requirement.
- **Only what this change needs.** No background tutorials, no process log
  (subagent runs, gate output) — that stays in the session.
- **A diagram someone can read at a glance.** One diagram, about 12 nodes
  at most; nodes named after real functions / files; mark a changed node
  in its label text (`"bar() — changed"`) when the diagram also shows
  unchanged ones. No colors or styling (`classDef`, `:::`, `style`, a
  theme) unless the user asks. Read `references/MERMAID-RULES.md` before
  drawing.
- **The Repositories table is the scope.** One row per repo the change touches — one repo or several, the record has the same shape. Rows in the order the repos are changed and committed (a callee before its caller). Branch, commit, and PR are per repo, so they live in this table, not the header. Every Code Map row is in a repo the table lists.
  Commit and PR stay `pending` until Step 7; then Commit is the sha (several comma-separated; `—` for a repo without git) and PR the URL (`— (trunk)` when committed straight to the default branch, `— (skipped)` when no PR was created).
- Title the second section by type: `fix` → `## Root Cause`;
  `feat` / `refactor` → `## Current State`.

````markdown
# <one-line title, plain words>

**Type**: <fix | feat | refactor> | **Form**: express
**Source**: <conversation YYYY-MM-DD | Jira KEY | issues/archive/<name>/ | predecessor path>
**Created**: <YYYY-MM-DD>

## Repositories

| Repo | Branch | What changes here | Commit | PR |
|------|--------|-------------------|--------|----|
| <repo> | <feature branch \| <default> (trunk) \| <current> (existing branch)> | <one line> | pending | pending |

## Original Requirements

- REQ1 — "<the user's words, verbatim>" (source: <conversation / Jira / issue>)

## Root Cause

<fix: the cause in one or two sentences, with its evidence anchor — a log
line, `file:line`, a failing test, data.>
<feat / refactor: title this section "## Current State" — today's behavior
or structure, and what is wrong with it.>

## Approach

<One to three sentences: the smallest change.>

**Not included**: <hardening / refactors / related problems deliberately left out — or "—">

```mermaid
flowchart TB
    A["caller foo()"] --> B{"condition"}
    B -->|"failing branch"| C["bar() — changed"]
    B -->|"normal"| D["existing path"]
```

<A pure copy / constant / config change may skip the diagram, but must say
why, in place of the block above:>
<**Diagram**: n/a — copy change only>

## Success Criteria

- SC1 — <one verifiable sentence: fix → the concrete check that the
  symptom is gone; feat → the new behavior; refactor → "behavior
  unchanged: the existing tests pass with no assertion changed">
- SC2 — <only when there is a second, independent check>

## Code Map

| Repository | Path | Symbols | Change |
|------------|------|---------|--------|
| <repo> | `<repo-relative path>` | `<function / class>` | <one line> |

<!-- filled in after implementation -->

## Verification

| Success Criterion | Result | Evidence |
|-------------------|--------|----------|
| SC1 | ✅ Pass | <test name and result, or `file:line`> |

**Tests**: `<test command>` → <passed | failed | unknown (no run command documented) | none>
**Code Review**:
- Round 1 (<YYYY-MM-DD>): <PASS | PASS_WITH_RISKS | NEEDS_FIXES> — <one line: what was checked, what was found>

**Left open**: <issues outside the review's scope, optional follow-up hardening — or "—">

## Change Log

### <YYYY-MM-DD> — Implemented

**Result**: <one or two plain sentences: what was done, where it stands>
- <commit sha: what changed>

## User Acceptance

**Status**: Pending
````

The `## User Acceptance` line:

- When implementation is done: `**Status**: Pending`.
- After the user accepts: `**Status**: Accepted (<YYYY-MM-DD>) — "<the user's words, short>"`.
- Archived without acceptance (the user explicitly asked): the status
  stays `Pending`, and a Change Log entry records the user's decision; the
  archive report says so plainly.

Changes during acceptance (user feedback, a pasted log, PR comments): add
a dated Change Log entry; when the Approach or the diagram is no longer
true, **rewrite** them — never append a note that contradicts the body; a
new ask becomes the next `REQ<n>` with its `SC<n>` and Verification row;
the Code Review list gets the new round.
