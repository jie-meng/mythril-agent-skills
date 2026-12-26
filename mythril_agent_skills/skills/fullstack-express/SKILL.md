---
name: fullstack-express
description: >
  Runs a lightweight change end to end in a fullstack workspace — fix,
  small feature, or small refactor, in one repo or several — with ONE
  record instead of the four planning documents: requirements, root cause
  or current state, approach with a mermaid diagram, success criteria,
  code map, verification. One confirmation (record + review before coding
  — recommended — record straight through, or no record); review mode
  stops with the record's path until approved; then implement, one code
  review, commit / PR. A recorded item waits for the user's acceptance;
  archiving is fullstack-archive. Sticky on an active express item:
  feedback during acceptance runs the same loop. Triggers: "fullstack
  express", "express this", "快速流程", "走快速流程", "小需求", "小修复";
  inside a fullstack workspace (fullstack.json at the root) also
  "fix this", "直接修", "这里不对", "quick fix", "验收通过" — outside one,
  those are ordinary requests, not this skill. Contract, schema, or
  complex work goes to fullstack-propose.
license: Apache-2.0
---

# Fullstack Express

The **lightweight** path: a change that is not complex gets one short
record, the code, one independent review, and its commits in one session —
not four documents and a separate implement step. The record is
`<docs-dir>/changes/<type>/<work-name>/record.md`; a directory holding it
and no `plan.md` is an express item.

**Lifecycle**: confirm → record → implement → review → commit / PR →
**pending acceptance** → the user tests it (feedback loops back) → the user
accepts → `fullstack-archive`. The user may instead choose a **traceless**
fix: no record, the commit message is the only trace, done once committed.
The conditions, the smallest change, the regression test, and the
independent review are the same in both.

| File | Read when |
|------|-----------|
| `references/template-record.<lang>.md` | Step 4, before writing `record.md` |
| `references/check-gate.md` | Step 5: before the first edit in a repo, and before every review |
| `references/acceptance-loop.md` | Feedback on an active express item, or the user accepts it |
| `references/MERMAID-RULES.md` | Only when a `mermaid_lint` error is unclear |

`SKILL_PATH` is this skill's installed directory; `<lang>` is `en` or `zh`.

## When Express Applies — all must hold

The single source of these conditions; other skills and the workspace
`AGENTS.md` summarize them and point here.

1. **The change is understood.** A `fix`: the root cause is established
   with evidence (a log line, a code path, a failing test, data) or obvious
   from the error itself — a guessed cause is not established. A `feat` or
   `refactor`: what should change is specified, with at most one or two
   small design choices left for the card to settle.
2. **No contract change** — no cross-repo interface, persisted data /
   schema / migration, or API consumed outside the repo changes shape.
   Changing behavior *behind* an existing interface is fine.
3. **Light** — one review reads the whole diff in one sitting, and one
   diagram explains it. As a guide, all repos together: up to about 10
   production files and 300 changed production lines; tests do not count.
4. **No active owner** — no active work item owns the code (Step 1).

The number of repos is not a condition: a backend fix plus the matching
frontend tweak, or one rename in several services, stays here. What sends
work to `fullstack-propose` is complexity — a contract the repos must
agree on, a design that needs a plan review, a diff too large for one
review. A condition fails → recommend `fullstack-propose` with the reason
in one line, and stop. An explicit user request wins either way
("走快速流程", "开个正式工作项").

With several repos, every per-repo step runs once per repo in the order of
the record's Repositories table (a callee before its caller), on the same
feature-branch name.

**Type**: `fix` — the old behavior was wrong. `feat` — user-visible
behavior changes, and the old one was not wrong. `refactor` — behavior does
not change; a part that turns out to need a change becomes its own item.

## Workspace Validation Gate

```bash
python3 SKILL_PATH/scripts/check_workspace.py
```

`WORKSPACE_VALID=false` → STOP and relay each `MISSING=` item with
the fix it names. A `layout_version` item means the workspace was found but
does not match this skill: older → re-run `fullstack-init` to migrate it;
newer → update the fullstack skills. Only when `fullstack.json`, `AGENTS.md`
or `.agents` is missing: `cd` to the workspace root and restart the agent,
or run `fullstack-init` for a new workspace.

Otherwise output EXACTLY this line (always English) and continue:

```
Workspace: VALID | docs_dir=<DOCS_DIR> | github_repos=<true|false> | express_commit_target=<branch|trunk|unset>
```

## Language and Comments

Documents and messages match the user's prompt: an explicitly requested
language wins; otherwise any Chinese character → `zh`, else `en`. Work
directory names are lowercase-hyphenated English, branch names English
Title-Case-With-Hyphens; commit messages follow the repo's convention.

Code gets **no comments by default**. The repo's convention wins
(mandatory docstrings, license headers); otherwise only a critical *why* —
a non-obvious trade-off, a workaround and its reason, an order-sensitive
constraint. Keep existing comments unless their lines go.

## Step 1 — Route the Request

1. **Feedback on an active express item**, a log about it, or "验收通过" /
   "accepted" → read its `record.md` together with
   `references/acceptance-loop.md`, and follow that. No commit yet (every
   Repositories row's Commit is `pending` / `待实现`) → it waits for plan
   review: Step 4b.
2. **Find the owner** of every file you expect to touch:

   ```bash
   python3 SKILL_PATH/scripts/plan_lint.py --find <repo>/<repo-relative path> <docs-dir>
   ```

   Only a `CODEMAP:` line under an active `changes/<type>/` directory is an
   owner. An express owner → its acceptance loop. A planned owner → STOP:
   the request is that item's follow-up in `fullstack-apply`. An archived
   owner does not block.
3. **Check the conditions** above.

## Step 2 — Understand

Reuse the session: a cause or an exact change the conversation already
established goes on the card without another investigation. Otherwise the
minimum, inline, per repo involved: its `AGENTS.md`, then
`python3 SKILL_PATH/scripts/graphify_check.py <repo>` (`EXISTS` →
`graphify callers|affected NAME` for who uses a symbol and what a change
reaches — no result is not proof, grep the name then; grep for a known name
or path), then the source.

A `fix` whose cause is still unclear after a short look → the **debugger**
subagent when the host has one. Still unknown → stop, and recommend
`fullstack-issue-create` (record it) or `fullstack-propose` (deep mode).

## Step 3 — Confirm Once, and Choose the Record

Pick the type, a work name (lowercase-hyphenated, e.g.
`voice-empty-playback`; taken by an active or archived item → add `-v2`),
and the feature branch: `<type>/<JIRA-KEY>/<Title-Hyphenated>` with a Jira
key, `<type>/<Title-Hyphenated>` without.

**Git preflight**, once per code repo (read-only apart from `git fetch`):

```bash
python3 SKILL_PATH/scripts/git_preflight.py <repo> --target <feature-branch>
```

- `VERDICT=BLOCKED` (a rebase or merge in progress, conflicts, detached
  HEAD) in any repo → STOP: say which repo and why; nothing is written.
- `VERDICT=NO_GIT` → no branch, commit, or PR for this repo; the review
  uses the changed-file list.
- `ON_TARGET=true` (already on this item's branch) → no git question.
- `DEFAULT_BRANCH` is the repo's real default branch — never assume
  `main`. `default_guessed` in `ISSUES` → mark it `(guessed)` on the card.

**Where it commits** — `express_commit_target` from the `Workspace:` line:
`branch` is the feature branch and one PR per repo, `trunk` is straight to
each repo's default branch with no PR. A saved value is the user's standing
choice: the card shows it, nobody asks. `unset` → question 2. What the user
says in this conversation wins over both.

Show the card:

```
Express (<type>) — <one-line title>
  Repos:    robo-server/ (default: main) — on main, clean, 3 behind origin (pulled after you confirm)
            robo-app/ (default: develop) — on develop, 2 uncommitted files (a.kt, b.kt)
  Commit:   fix/Voice-Empty-Playback → one PR per repo   (trunk: "straight to main / develop, no PR")
  Cause:    <one line with its evidence anchor>   (feat / refactor: "Now: …")
  Change:   <one or two lines — the smallest change>
  Not included: <… or "—">
  Criteria: SC1 <…>; SC2 <…>
  Verify:   <regression test / command, and how the symptom is re-checked>
  Open:     <each decision still open, as a question — or "—">
  Record:   <docs-dir>/changes/fix/voice-empty-playback/record.md
```

**Open decisions always stop the run**, in every mode, whenever they
surface. A decision is open when the request does not settle it and a wrong
guess changes what the user gets: two approaches with a visible difference,
an ambiguous requirement, behavior beyond the request, a default nobody
named. Never settle one by assumption, and never move it to "Not included"
to avoid asking.

Then ask in ONE prompt — the host's choice prompt when it has one (e.g.
`AskUserQuestion`), else numbered lists. Each open decision is its own
question and comes first (over four questions → the decisions alone, the
rest in the next prompt). Then:

**1. Record and review** — always.

| Option | What happens |
|--------|--------------|
| **Keep a record, review it before coding (Recommended)** / **留工作项，先审方案再实现（推荐）** | `record.md`'s plan half is written, then Step 4b stops with its path; code starts once the user approves it |
| **Keep a record and go straight through** / **留工作项，一口气做完** | The same record, no stop after it |
| **Fix without a record** / **无痕修复，开始** | No work directory: the commit message is the only record; nothing to accept or archive |

**2. Where to commit** — only when `express_commit_target=unset`:
**Feature branch + PR (Recommended)** / **开分支 + PR（推荐）**, or
**Straight to `<default>`** / **直接提交到 `<default>`**.

**3. Not on the default branch** — only for a repo with `not_on_default`,
naming it:

- **Switch to `<default>` and pull (Recommended)** / **切回 `<default>` 并拉取最新（推荐）**
- **Stay on `<current>`** / **留在 `<current>` 上** — commit on `<current>`
  itself, whatever the commit target; push it, PR as in Step 7.

**4. Uncommitted changes** — only for a repo with `dirty`, listing the files:

- **Stash them, then go (Recommended)** / **先 stash，再开始（推荐）** —
  `git stash push -u -m "fullstack-express: <work-name>"`; the report
  reminds the user to `git stash pop`.
- **They belong to this change** / **属于这次改动** — they become part of the
  diff, the review, and the commit.

A rejection → stop; nothing was written. A correction in free text → update
the card and ask again.

**Skip what is already decided.** When the user already approved this exact
change ("按你说的改", "go ahead"), ask only the questions their words leave
open ("留个记录", "先给我看方案", "不用确认，直接做完", "无痕修", "开分支",
"直接在 main 上改" each answer one); nothing left → no stop.
Never pick "without a record" on your own; the same holds for "go straight
through" and for anything about the user's uncommitted files.

**Docs repo preflight** (record mode), right after the answer:

```bash
python3 SKILL_PATH/scripts/git_preflight.py <docs-dir> --docs --pull
```

`BLOCKED` or `not_on_default` → stop and say so; nothing is written.
`diverged` / `pull_failed` → say so and continue; the docs commit stays
local. `NO_GIT` → write without committing, and say so. The docs repo never
gets a feature branch. Other people's uncommitted files there are fine:
stage only the paths you write.

## Step 4 — Write the Plan Half of `record.md` (record mode)

Read `references/template-record.<lang>.md`, then write the record from the
header through the Code Map — the card, written down.

- **The smallest change that meets the requirements.** Generalized
  hardening, framework-level fallbacks, and "while we are here" refactors go
  under **Not included**; the user can make each its own item.
- **The diagram is mandatory**, unless the change is pure copy, a constant,
  or config — then the exemption line says why. A diagram that needs more
  than about 12 nodes means this is not an express change.

Both gates pass before any code is written:

```bash
python3 SKILL_PATH/scripts/record_lint.py --stage plan <work-dir>
python3 SKILL_PATH/scripts/mermaid_lint.py <work-dir>/record.md
```

Nothing is committed yet: the docs repo gets one commit, in Step 7. Review
mode → Step 4b; straight through → Step 5.

**A long session hands over here.** When this session already holds a long
investigation (logs, device tests, several hypotheses) or unrelated work,
every later step re-sends all of it — two measured small fixes cost 60–80M
tokens that way — and the record now holds everything the implementation
needs. So recommend a fresh session, once, with the line to paste there:
`implement <absolute path to record.md>`. Review mode → add it to the
Step 4b stop. Straight through → stop for this one question, unless the user
already said not to ask or chose to stay. Put what the investigation found
and the code does not show (how to reach a device, the command that
reproduces the symptom) into the record first; never a credential.

## Step 4b — Plan Review Stop (review mode)

No code, branch, or stash has been touched yet. Stop with the record's
**absolute local file path**, so the user can open it directly, and the
scope they are approving — the repos and files are never left out:

```
Plan ready for review: /abs/path/to/<docs-dir>/changes/<type>/<name>/record.md
  Repos:    <repo> (<branch>) — <what changes here>   (one line per Repositories row)
  Files:    <repo>/<repo-relative path> — <one line>   (one line per Code Map row)
  Approach: <one line>
  Criteria: SC1 <…>; SC2 <…>
  Not included: <… or "—">
  Open:     <questions still open, or "—">

Read it and reply "go" / "可以，开始实现" to implement, or tell me what to change.
```

Approved → Step 5. Changes requested → rewrite the record (never annotate
it), re-run the gates, and stop again. Rejected → stop; say where the
uncommitted draft is, and delete it only when the user asks. A later session
that finds the item waiting shows this stop again before any code, unless the
request itself approves it (`implement <path to record.md>`): then ask only
the git questions of Step 3 that are still open, and go to Step 5.

## Step 5 — Branch and Implement

1. **Git**, in each code repo, in this order (`ON_TARGET=true` → skip it):
   1. `dirty` → stash, or leave the files that belong to the change.
   2. `not_on_default` → `git checkout <default>` (git refuses because of
      kept files → stop and ask), or stay.
   3. On `<default>` →
      `python3 SKILL_PATH/scripts/git_preflight.py <repo> --pull`.
      `PULL=diverged` or `failed` → stop and ask. `PULL=skipped` because of
      kept files → say so in the report.
   4. Commit target `branch` → `git checkout -b <feature-branch>` (it exists
      → check it out). `trunk`, or staying on `<current>` → no new branch.
2. **Know the repo**: read its `AGENTS.md` (binding) and `README.md`;
   `python3 SKILL_PATH/scripts/repo_skills.py <repo>` and the `SKILL.md` of
   each matching repo skill. Find the documented test command — else
   `tests: unknown` (tests exist, no documented command) or `tests: none`.
   Never run a guessed test command. Then find the repo's checks and take
   the baseline: `references/check-gate.md` sections 1–2.
3. **Implement the approach and nothing else.** `fix` → a regression test
   that fails without the fix, in each repo that has tests; `feat` → tests
   for the new behavior; `refactor` → no existing assertion changes. A test
   that proves a criterion exercises the real boundary, never a mock of it.
   **A change outside the repos** — a config line on a server or device, a
   database row, a console setting, also one made while investigating — is
   part of the item: undo it when it was only a probe, otherwise write it
   under **Outside the repos** with how to undo it. Nothing else shows it.
4. **Pass the check gate** (`check-gate.md` section 3): autofix the touched
   files, `git add` the change, run lint → type-check → tests → build as the
   repo supports and the commit hooks on the staged change, fix what is
   new, repeat until green. Keep only failures and summaries in the
   output. No long-running servers or open ports. A failure outside the
   change (a missing tool, a broken environment) → stop and tell the user
   before the review.
5. In record mode the record then catches up with the staged diff, before
   anyone reviews it:

   ```bash
   python3 SKILL_PATH/scripts/plan_lint.py --code-map <repo> <work-dir>
   ```

   Add a Code Map row for every `UNMAPPED:` line (a repo without git →
   compare your changed-file list by hand), and rewrite the Approach and the
   diagram if the code drifted from them.

**Escalate** when a condition stops holding — a contract change, a diff
that outgrew "light", a design change. Stop, say so in one line, and
recommend `fullstack-propose`: it folds `record.md` into the four documents
in the same directory, and the uncommitted code stays where it is for it
(on `<default>` in trunk mode; `fullstack-apply` branches with the code).
A different cause, or a repo the card did not list, while the change is
still light → correct the record first (rewrite, re-run the Step 4 gates),
show the corrected card, and continue once the user confirms.

## Step 6 — Independent Review

ONE fresh **code-reviewer** subagent reviews the whole change, every repo
together. Its brief:

- record mode: the work-dir path and "this is an express item: `record.md`
  is the plan"; traceless: "no work item — the criteria in this brief are
  the plan";
- the Success Criteria quoted, the cause or current state in one line, your
  change summary, and the `tests:`, `checks:` and `baseline:` lines;
- the acceptance line: "the change meets every SC and nothing else changes
  behavior" (`refactor`: "behavior is unchanged"); in record mode "and
  `record.md`'s Approach and diagram match the diff"; with several repos
  "and the repos agree with each other on names, values, and assumptions";
- every repo path — it runs `git diff --cached` in each itself.

Never self-review when a subagent is available. The host cannot load
`code-reviewer` → any fresh read-only subagent with the agent file as its
brief; failing that, self-review and say so in Verification.

- `PASS` / `PASS_WITH_RISKS` → Step 7.
- `NEEDS_FIXES` → fix and pass the check gate again (Step 5, items 4 and
  5). Every finding is a P1 and the tests and the gate prove each fix →
  the review is closed, no new round. A P0, or a fix nothing mechanical
  proves → **one** confirmation round: a fresh reviewer on the previous
  output plus the new diff. Still open after it → stop and ask the user; a
  P0 never closes as a known risk.
- `FAIL`, or a finding that needs a design change → escalate (Step 5).

In record mode every P0 / P1 is listed under its round with how it ended:
`**Fixed**: <what changed; the test that proves it>` or `**Rejected**:
<why>` (`**已修复**：` / `**已拒绝**：`). The reviewer's verdict stays as
written; `record_lint.py` accepts a last round of `NEEDS_FIXES` only with
these outcomes. Findings outside the change's scope go to **Left open**,
not into the diff.

## Step 7 — Commit, Ship, Finish the Record

Once per repo, in the Repositories table's order:

1. **Commit** in the repo's convention. The body: what changed, why (the
   cause with its evidence anchor), how it was verified, the record's path,
   and the other repos this change spans. In a traceless fix this body is
   the only record — never trim it to a subject line. Secrets gate:
   `python3 fullstack.py secrets scan --staged <repo>` (from the workspace
   root) must print `STATUS=PASS` first. A `FINDING=` is a stored
   credential in a staged line: look at the file only through
   `python3 fullstack.py secrets cat <file>` (never `git diff` or a plain
   read), replace the value with an environment lookup, and restage. A
   commit hook still fails → `check-gate.md` section 5: a mechanical fix
   is restaged and committed without a new review; never `--no-verify`.
2. **Push** with `git push -u origin HEAD`. Straight to `<default>` and
   rejected because the remote moved → stop and ask (offer
   `git pull --rebase`, then push).
3. **Pull request** — `trunk` → none. Staying on `<current>` with an open
   PR → it picks the commit up. Otherwise:
   - `github_repos=false` → output EXACTLY this line; do not inspect remotes
     or look for other platform CLIs:

     ```
     PR skipped (github_repos=false — non-GitHub remote, PR creation is the user's responsibility)
     ```

   - `github_repos=true` → the `github-pr-create` skill: base `<default>`,
     title from the branch name, the repo's PR template filled with the
     requirement, cause, change, and verification; leave screenshot and
     unknown-link placeholders as they are. With several repos each PR links
     the others. A failure is recorded, not fatal.

Then once for the item:

4. **Finish `record.md`** (record mode): each Repositories row's Commit (sha;
   `—` without git) and PR (URL, `— (trunk)`, or `— (skipped)`); one
   Verification row per criterion (`✅` with evidence, `❌`, or `⚠️` when only
   an unrun test could prove it — untested is never `✅`); the test line, the
   review rounds, **Left open**, **Outside the repos**; a dated Change Log
   entry; User Acceptance `Pending`. Both gates pass:

   ```bash
   python3 SKILL_PATH/scripts/record_lint.py <work-dir>
   python3 SKILL_PATH/scripts/mermaid_lint.py <work-dir>/record.md
   ```

   Then commit the docs repo on its default branch, only the work directory
   (`git add -- changes/<type>/<name>/`): `docs: express <type> <work-name>`.
5. **From an active issue** under `<docs-dir>/issues/` → close it with
   `fullstack-issue-archive`: mode `proposed`, pointing at the work directory
   (the record's **Source** names the issue's archive path). Traceless → mode
   `resolved`, pointing at the commit / PR and the test result.
6. **`graphify update`** in each repo where `graphify_check.py` reports
   `EXISTS`.

## Report — and stop for acceptance

```
Express <type>: <one sentence, plain words>
Repo: <repo>   Branch: <feature branch | <default> (trunk) | <current> (existing branch)>   Commit: <sha>   PR: <url | skipped | n/a (trunk)>
Verified: <tests: passed | …> — review: <verdict; after NEEDS_FIXES: "<n> findings fixed, proven by tests">
Not included / left open: <… or "—">
Record: <docs-dir>/changes/<type>/<name>/record.md

Please test it. Tell me what is wrong, or "验收通过" / "accepted" — then
"归档" / "archive it" (fullstack-archive) closes it.
```

One `Repo:` line per repo. After a stash add `Stashed: <repo>
"fullstack-express: <work-name>" — git stash pop to restore`. When question
2 was asked, add one line: saving the answer as `express_commit_target` in
`fullstack.json` stops the question. The item stays active until the user
accepts it and archives it.

**Traceless**: the first line reads `Express <type> (no record): …`, and the
report ends after "left open". It is done — do not ask for acceptance or
mention archiving; a later problem with it is a new request.

## Guardrails

- Never stretch express to fit: escalate the moment a condition breaks.
- Never commit code whose review is open (Step 6).
- Git state comes from `git_preflight.py`, never from a guess. Without the
  user's answer never stash, discard, switch branches over uncommitted
  files, merge, rebase, or reset, and never commit to the default branch — a
  saved `trunk` is that answer. Never force-push.
- Never archive, and never write `Accepted` without the user's words.
- Never edit an archived directory; new work on its scope is a new item.
- Requirements: Python 3.10+; `github-pr-create` and an authenticated `gh`
  when `github_repos=true`; `jira`, `gh-operations`, `figma` as the request's
  links need.
