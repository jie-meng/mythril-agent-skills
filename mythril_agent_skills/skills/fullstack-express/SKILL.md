---
name: fullstack-express
description: >
  Runs a lightweight change end to end in a fullstack workspace — fix,
  small feature, or small refactor, in one repo or several — with ONE
  record
  instead of the four planning documents: requirements, root cause or
  current state, approach with a mermaid diagram, success criteria, code
  map, verification. One confirmation (record + review before coding —
  recommended — record straight through, or no record; feature branch or
  default branch); review mode stops with the record's path until
  approved; implement, one code review, commit / PR; a recorded item then waits for the user's
  acceptance, and archiving is fullstack-archive. Sticky on an active
  express item: feedback during acceptance runs the same loop. Triggers: "fullstack express", "express
  this", "快速流程", "走快速流程", "小需求", "小修复"; inside a fullstack
  workspace (fullstack.json at the root) also "fix this", "直接修", "这里不对",
  "quick fix", "验收通过" — outside one, those are ordinary requests, not this
  skill. Contract, schema, or complex work goes to fullstack-propose.
license: Apache-2.0
---

# Fullstack Express

Express is the **lightweight** path. A change that is not complex still
deserves a record — what was asked, why, how, and how it was proven — but
not four documents, repeated plan-review and code-review rounds, and a
separate implement step. This skill takes such a change — in one repo or
across several — through a quick record, implementation, one review, and
commits in one session, then hands it to archive after acceptance. It
writes a single document as it goes:

```text
<docs-dir>/changes/<type>/<work-name>/
└── record.md   repositories · requirements · root cause / current state · approach + diagram
                · success criteria · code map · verification · change log
                · user acceptance
```

It lives where planned work items live, so ownership lookup
(`plan_lint.py --find`), `fullstack-explore`, and `fullstack-archive` all
see it. The file is the marker: a directory holding `record.md` and no
`plan.md` is an express item (`record_lint.py --kind` answers it).

**Lifecycle**: confirm → implement → review → commit / PR → **Pending
acceptance** → the user tests it (fixes loop back here) → the user accepts
→ `fullstack-archive` moves it to `changes/archive/`. This skill never
archives: the user's acceptance is the gate.

**Two modes, the user's choice at the confirmation** (Step 3):

| Mode | Record | Ends at |
|------|--------|---------|
| **Record** (recommended) | `record.md` as above | Pending acceptance → archive |
| **Traceless** | None — the commit message is the record | The commit / PR; no work item exists |

Everything else — the conditions, the smallest change, the regression
test, the independent review — is the same in both.

**Reading discipline.**

| File | Read when |
|------|-----------|
| `references/template-record.<lang>.md` | Step 4 (record mode), before writing `record.md` |
| `references/MERMAID-RULES.md` | Step 4 (record mode), before drawing the diagram |

`SKILL_PATH` is this skill's installed directory. `<lang>` is `en` or `zh`.

## When Express Applies — all must hold

This section is the single source of these conditions; other skills and
the workspace `AGENTS.md` summarize them and point here.

1. **The change is understood.** A `fix`: the root cause is established
   with evidence (log lines, a code path, a failing test, data) or obvious
   from the error itself — a symptom with a guessed cause is not
   established. A `feat` or `refactor`: what should change is specified;
   at most one or two small design choices remain, and the confirmation
   card settles them.
2. **No contract change** — no cross-repo interface, persisted data /
   schema / migration, or API consumed outside the repo changes shape.
   Changing behavior *behind* an existing interface is fine — in as many
   repos as the change needs.
3. **Light** — one review reads the whole diff, across every repo, in one
   sitting, and one diagram explains it. As a guide: about ~5 production
   files and ~150 changed production lines per repo; tests do not count.
4. **No active owner** — the code is not owned by an active work item
   (Step 1). An archived owner does not block.

The number of repos is not a condition: a light change that touches two
or three repos (a backend fix plus the matching frontend tweak, the same
rename in several services) stays here. What sends work to
`fullstack-propose` is complexity — a contract the repos must agree on
and change in order, a design that needs a plan review, or a diff too
large for one review.

Any condition fails → recommend `fullstack-propose` and stop. An explicit
user request wins either way ("走快速流程", "开个正式工作项").

**Several repos** — every per-repo step (git preflight, branch, tests,
commit, push, PR) runs once per repo, in the order of the record's
Repositories table (a callee before its caller when one depends on the
other). That table — one row per repo with its branch, commit, and PR —
is the item's scope, the same shape for one repo or several. The feature
branch has the same name in every repo.

| Type | When | Second section | The criterion it must carry |
|------|------|----------------|-----------------------------|
| `fix` | Behavior is wrong and should be corrected | Root Cause, with evidence | The reported symptom no longer occurs (plus a regression test where the repo has tests) |
| `feat` | User-visible behavior is added or adjusted, and the old one was not wrong | Current State | The new behavior, verifiably |
| `refactor` | Structure changes, behavior does not | Current State | Behavior unchanged: existing tests pass with no assertion changed |

Unsure between fix and feat: did the user-visible behavior change, and was
the old behavior wrong? Changed and wrong → `fix`; changed, not wrong →
`feat`; unchanged → `refactor`. A refactor that turns out to need a
behavior change splits off that change as its own express item.

## Workspace Validation Gate

```bash
python3 SKILL_PATH/scripts/check_workspace.py
```

- `WORKSPACE_VALID=false` → STOP: list the `MISSING=` markers; ask the user
  to `cd` to the workspace root or run `fullstack-init` first.
- `WORKSPACE_VALID=true` → output EXACTLY this line (always English), then
  continue:

  ```
  Workspace: VALID | docs_dir=<DOCS_DIR> | github_repos=<true|false> | express_commit_target=<branch|trunk>
  ```

## Language

Documents and messages match the user's prompt: an explicitly requested
language wins; otherwise any Chinese character → Chinese (`zh`); otherwise
English (`en`). Work directory names are lowercase-hyphenated English;
branch names English Title-Case-With-Hyphens; commit messages follow the
repo's convention.

## Code Comment Policy

Generated and modified code has **no comments by default**. Exceptions,
in order: (1) the repo's convention wins (mandatory docstrings, license
headers); (2) otherwise only critical **why** comments — a non-obvious
trade-off, a workaround and its reason, an order-sensitive constraint.
Never explain *what*. Keep existing comments unless their lines go.

## Step 1 — Route the Request

1. **An active express item is in play** — the user is giving feedback on
   one, pasting a log about it, or saying it passed ("验收通过",
   "accepted") → **Acceptance Loop** below. Its `record.md` has no
   commits yet (every Repositories row's Commit still `pending` / `待实现`) → it is waiting for
   plan review → **Step 4b**.
2. **Find the owner** of every file you expect to touch, spelled
   `<repo>/<repo-relative path>`:

   ```bash
   python3 SKILL_PATH/scripts/plan_lint.py --find <repo>/<path> <docs-dir>
   ```

   Only a `CODEMAP:` line under an active `changes/<type>/` directory is an
   owner. Owner is an express item → its Acceptance Loop. Owner is a
   planned item → STOP: it is that item's follow-up in `fullstack-apply`.
   An archived owner does not block (new work on its scope is a new item).
3. **Check the conditions** above. One fails → recommend
   `fullstack-propose` with the reason in one line, and stop.

## Step 2 — Understand

Reuse the session. When the conversation already established the cause or
the exact change, do not investigate again — put it on the Step 3 card.
Otherwise investigate the minimum, inline, per repo involved: its
`AGENTS.md`, then `python3 SKILL_PATH/scripts/graphify_check.py <repo>`
(`EXISTS` → `graphify query` before reading files), then the source.

List the repos the change will touch — they become the card's `Repos:`
line and the record's Code Map.

A `fix` whose cause is still not established after a short look → the
**debugger** subagent when the host has one; if it stays unknown, stop
and recommend `fullstack-issue-create` (record it) or `fullstack-propose`
(deep mode).

## Step 3 — Confirm Once, and Choose the Record

The only stop before the work is done. Pick the type and a work name
(lowercase-hyphenated, e.g. `voice-empty-playback`; an existing active or
archived `changes/<type>/<name>/` → add `-v2`) and the feature branch name
(`<type>/<JIRA-KEY>/<Title-Hyphenated>` with a Jira key,
`<type>/<Title-Hyphenated>` without).

**Git preflight** — read each code repo's state before showing the card
(read-only apart from `git fetch`); run it once per repo:

```bash
python3 SKILL_PATH/scripts/git_preflight.py <repo> --target <feature-branch>
```

- `VERDICT=BLOCKED` (a rebase / merge in progress, conflicts, detached
  HEAD) in any repo → STOP: say which repo and why, in one line; nothing
  is written.
- `VERDICT=NO_GIT` → no branch, commit, or PR for this repo; the review
  uses the changed-file list (Step 5).
- `DEFAULT_BRANCH` is the repo's real default branch — never assume
  `main`. `default_guessed` in `ISSUES` → mark it `(guessed)` on the card
  so the user can correct it.
- `ON_TARGET=true` (this item's branch is already checked out) → no git
  question.

Then show the card:

```
Express (<type>) — <one-line title>
  Repos:   robo-server/          Default branch: main
           robo-app/             Default branch: develop
  Git:     robo-server — on main, clean, 3 behind origin (pulled after you confirm)
           robo-app — on develop, clean
  Commit:  fix/Voice-Empty-Playback → one PR per repo   (or: default branch directly — trunk)
  Cause:   <one line with the evidence anchor>   (feat/refactor: "Now: …")
  Change:  <one or two lines — the smallest change>
  Not included: <…, or "—">
  Criteria: SC1 <…>; SC2 <…>
  Verify:  <regression test / command, and how the symptom is re-checked>
  Open:    <each decision still open, as a question — or "—">
  Record:  <docs-dir>/changes/fix/voice-empty-playback/record.md (with a diagram)
```

**Open decisions always stop the run.** A decision is open when the
request does not settle it and a wrong guess changes what the user gets:
two viable approaches with a visible difference, an ambiguous
requirement, a behavior change beyond the request, a default value
nobody named. Each goes on the `Open:` line and is asked as its own
question in the prompt below, before the other questions; more than four
questions in all → ask the decisions first, the rest in the next prompt.
Never settle one by assumption, and never move it to "Not included" to
avoid asking. An open decision found later — while writing the record or
implementing — stops the run the same way, in every mode.

`Repos:` and `Git:` have one line per repo. The `Git:` line states the
preflight in plain words: the current branch, clean or `N uncommitted
files (a.py, b.py, …)` from `DIRTY_FILES`, and how far behind its remote
it is.

Then ask in ONE prompt — the host's choice prompt when it has one (e.g.
`AskUserQuestion`, several questions in one call), the recommended option
first; otherwise numbered lists in one text message. Always questions 1
and 2 (question 2 answers for every repo); questions 3 and 4 only when a
repo's preflight `ISSUES` names them, asked per repo and naming it:

**1. Record and review**

| Option | What happens |
|--------|--------------|
| **Keep a record, review it before coding (Recommended)** / **留工作项，先审方案再实现（推荐）** | Step 4 writes `record.md`'s plan half, then Step 4b stops with the record's file path; code starts only after the user approves it. The item then waits for acceptance; `fullstack-archive` archives it |
| **Keep a record and go straight through** / **留工作项，一口气做完** | Same record, no stop after it — Step 4 runs straight into Step 5. Open decisions still stop the run |
| **Fix without a record** / **无痕修复，开始** | No work directory: the commit message is the only record (Step 7). Done once committed — nothing to accept or archive |

**2. Where to commit** — the option matching `express_commit_target` is first
and marked recommended (`branch` when unset):

| Option | What happens |
|--------|--------------|
| **Feature branch + PR** / **开分支 + PR** | A new branch from the up-to-date default branch; push; PR when `github_repos=true` |
| **Straight to `<default>`** / **直接提交到 `<default>`** | Trunk-based: commit on the up-to-date default branch and push it; no PR |

**3. Not on the default branch** (`not_on_default`) — the user is on
`<current>`:

| Option | What happens |
|--------|--------------|
| **Switch to `<default>` and pull (Recommended)** / **切回 `<default>` 并拉取最新（推荐）** | Then question 2 applies as answered |
| **Stay on `<current>`** / **留在 `<current>` 上** | Commit on `<current>` itself — no new branch; question 2 does not apply. Push it; PR as in Step 7 |

**4. Uncommitted changes** (`dirty`) — list the files:

| Option | What happens |
|--------|--------------|
| **Stash them, then go (Recommended)** / **先 stash，再开始（推荐）** | `git stash push -u -m "fullstack-express: <work-name>"`; the report reminds the user to `git stash pop` |
| **They belong to this change** / **属于这次改动** | They stay in the working tree and become part of the diff, the review, and the commit |

None of these fits, or a rejection → stop; nothing was written. The user
may also answer with corrections (free text) → update the card and ask
again.

**Skip what is already decided.** The user already chose ("留个记录",
"先给我看方案", "不用确认，直接做完", "不用留记录", "无痕修", "开分支",
"直接在 main 上改") and already approved
this exact change ("按你说的改", "go ahead") → no stop for that question.
Approved but a choice not stated → ask only the open questions.
Never pick "without a record" on your own; the same holds for "go
straight through", for "straight to `<default>`", and for anything about
the user's uncommitted files — `express_commit_target` decides only which
option is recommended.

The **Record** line is for record mode; in a traceless fix the work name
only names the branch.

**Docs repo preflight** (record mode — the docs repo gets a commit) — run
it right after the answer, before writing anything:

```bash
python3 SKILL_PATH/scripts/git_preflight.py <docs-dir> --docs --pull
```

The docs repo has no feature branches. `BLOCKED` or `not_on_default` in
`ISSUES` → stop and tell the user in one line; nothing is written.
`diverged` or `pull_failed` → tell the user in one line and continue; the
docs commit stays local. Other people's uncommitted files there are fine:
stage only the paths you write. `NO_GIT` → write without committing, and
say so.

## Step 4 — Write the Plan Half of `record.md` (record mode)

Traceless fix → skip to Step 5.

1. Read `references/template-record.<lang>.md` and
   `references/MERMAID-RULES.md`, then write `record.md` from the header
   through the Code Map: the header, the **Repositories** table (one row
   per repo: branch, what changes there, Commit / PR `pending` — the scope
   the user approves), requirements verbatim, root cause / current
   state, approach with **Not included**, the diagram, success criteria,
   and the files you plan to touch — the card, written down.
2. **The smallest change that meets the requirements.** For a `fix`, the
   smallest one that removes the symptom. Generalized hardening,
   framework-level fallbacks, and "while we are here" refactors go under
   **Not included** — the user can make each its own item.
3. **The diagram is mandatory** unless the change is pure copy / a
   constant / config, and then the exemption line says why. One diagram,
   ~12 nodes at most, real function and file names, changed nodes marked
   in their label text when unchanged ones are shown too. More than that
   does not fit → this is not an express change. `flowchart TB` unless
   the longest chain is 4 nodes or fewer (MERMAID-RULES rule 9); no
   colors or styling unless the user asks (rule 7).
4. Gates — both must pass before any code is written:

   ```bash
   python3 SKILL_PATH/scripts/record_lint.py --stage plan <work-dir>
   python3 SKILL_PATH/scripts/mermaid_lint.py <work-dir>/record.md
   ```

Nothing is committed yet: the docs repo gets one commit, in Step 7.
Review mode → Step 4b; straight through → Step 5.

## Step 4b — Plan Review Stop (review mode)

Stop and show the record's **absolute local file path**, so the user can
open it directly, with a short summary — no code, branch, or stash has
been touched yet:

```
Plan ready for review: /abs/path/to/<docs-dir>/changes/<type>/<name>/record.md
  Repos:    <repo> (<branch>) — <what changes here>   (one line per Repositories row)
  Files:    <repo>/<repo-relative path> — <one line>   (one line per Code Map row)
  Approach: <one line>
  Criteria: SC1 <…>; SC2 <…>
  Not included: <…, or "—">
  Open: <questions still open, or "—">

Read it and reply "go" / "可以，开始实现" to implement, or tell me what to change.
```

The `Repos:` and `Files:` lines are the scope the user approves — never
leave them out; they come from the record's Repositories table and
Code Map.

- **Approved** → Step 5. Add nothing to the record for the approval.
- **Changes requested** → revise the record (rewrite, do not annotate),
  re-run the Step 4 gates, and stop again with the same path.
- **Rejected** → stop. The draft is uncommitted; say where it is, and
  delete it only when the user asks.
- A later session that finds the item waiting (Step 1) shows this stop
  again before any code.

## Step 5 — Branch and Implement

1. **Git** in each code repo, applying the Step 3 answers in this order
   (`<default>` is that repo's preflight `DEFAULT_BRANCH`):
   1. Uncommitted changes: stash → `git stash push -u -m
      "fullstack-express: <work-name>"`; "belong to this change" → leave
      them.
   2. Not on the default branch: switch → `git checkout <default>` (git
      refuses because of kept files → stop and ask); stay → nothing.
   3. On `<default>`: fast-forward it —
      `python3 SKILL_PATH/scripts/git_preflight.py <repo> --pull`.
      `PULL=diverged` or `failed` → stop and ask; never merge, rebase, or
      reset on your own. `PULL=skipped` because of kept files → say so in
      the report.
   4. Feature branch + PR → `git checkout -b <feature-branch>` (it
      already exists → `git checkout <feature-branch>`). Straight to
      `<default>`, or stay on `<current>` → no new branch.

   `ON_TARGET=true` → none of this; continue on that branch. Never branch
   the docs repo.
2. **Inside each repo**: read its `AGENTS.md` (binding) and `README.md`;
   `python3 SKILL_PATH/scripts/repo_skills.py <repo>` and read the
   `SKILL.md` of each matching repo skill; find the test command — the
   documented one, else `tests: unknown` (a test layout but no documented
   command) or `tests: none`. Never run a guessed test command.
3. **Implement** the approach and nothing else. `fix` → add a regression
   test that fails without the fix in each repo that has tests; `feat` →
   tests for the new behavior; `refactor` → do not change existing
   assertions. A test that proves a criterion exercises the real
   boundary, never a mock of it.
4. Run lint → type-check → tests → build as each repo supports, keeping
   only the summary and failures. No long-running servers or open ports.
5. `git add` the change in each repo. Not a repo with git → stage
   nothing; the review uses the changed-file list.

**Escalate mid-way.** When a condition stops holding — a contract change,
the diff outgrowing "light", a cause that turns out to be different —
stop and say so in one line. Recommend `fullstack-propose`: it
folds `record.md` into the four documents in the same directory, and the
uncommitted code stays on the branches for it (on `<default>` in trunk mode:
say so — `fullstack-apply` branches with `git checkout -b`, which carries
the uncommitted code over). A changed cause that keeps
the change light → show the corrected card again (record mode: rewrite
Root Cause and Approach and re-run the Step 4 gates first). A repo the
card did not list is not by itself a reason to escalate: show the
corrected card (record mode: add its Repositories row and Code Map rows
first) and continue
once the user confirms.

## Step 6 — Independent Review

Delegate to ONE fresh **code-reviewer** subagent — the whole change,
every repo in one review. Its brief:

- record mode: the work-dir path and "this is an express item:
  `record.md` is the plan — its Success Criteria and Approach are the
  slice, its Code Map is the Code Map"; traceless: "no work item — the
  criteria in this brief are the plan";
- the Success Criteria quoted, the root cause or current state in one
  line, your change summary and test result;
- the acceptance line "the change meets every SC and nothing else changes
  behavior" (for `refactor`: "behavior is unchanged"), plus in record
  mode "and `record.md`'s Approach and diagram match the diff";
- every repo path — it runs `git diff --cached` in each itself; with
  several repos, add "check that the repos' changes agree with each
  other — the same names, values, and assumptions on both sides".

Never self-review when a subagent is available. If the host cannot load
`code-reviewer`, use any fresh read-only subagent with the agent file as
its brief; failing that, self-review and say so in Verification.

- `PASS` / `PASS_WITH_RISKS` → Step 7.
- `NEEDS_FIXES` → fix. Every finding P1 and each fix proven by tests /
  lint / build → re-run those, no new round. A P0, or a fix nothing
  mechanical proves → **one** confirmation round with a fresh reviewer on
  the previous output plus the new diff. Still open → stop and ask the
  user (a P0 never closes as a known risk).
- `FAIL`, or findings that need a design change → escalate (Step 5).

Findings outside the change's scope go to **Left open**, not into the
diff.

## Step 7 — Commit, Ship, Finish the Record

Items 1–3 and 8 run in both modes; 4–7 are record mode. A traceless fix
that came from an active issue closes it with `fullstack-issue-archive`,
mode `resolved` (pointer: the commit / PR; verification: the test result).

Items 1–3 run once per repo, in the Repositories table's order.

1. **Commit** each code repo in its convention. The body: what changed,
   why (the cause, with its evidence anchor), how it was verified, in
   record mode the record's path, and with several repos the other repos
   this change spans. In a traceless fix this body is the only record —
   never trim it to a subject line.
2. **Push** (`git push -u origin HEAD`; skip a repo without git). Straight
   to `<default>`: rejected because the remote moved → stop and ask
   (offer `git pull --rebase` then push); never force-push.
3. **Pull request** — straight to `<default>` → no PR; the report says
   `PR: n/a (trunk)`. Stay on `<current>` with an open PR → it picks the
   commit up; without one → as below, base = `<default>`. Otherwise read
   the `Workspace:` line you announced.
   - `github_repos=false` → output EXACTLY this line; do not inspect
     remotes or look for other platform CLIs:

     ```
     PR skipped (github_repos=false — non-GitHub remote, PR creation is the user's responsibility)
     ```

   - `github_repos=true` → the `github-pr-create` skill: base = the
     default branch, title from the branch name, body from the repo's PR
     template filled with what you know (the record's requirement, cause,
     change, verification); leave screenshot and unknown-link
     placeholders as they are. With several repos, each PR body links the
     others (edit the earlier ones once the later URLs exist). A failure
     is recorded, not fatal.
4. **Finish `record.md`**: each Repositories row's Commit (sha; `—`
   without git) and PR (URL, `— (trunk)`, or `— (skipped)`); the Code Map
   with the paths actually changed
   (`git show --name-only` in each repo), one file per row;
   Verification — one row per criterion (`✅` with evidence, `❌`, or
   `⚠️` when only an unrun test could prove it; untested is never `✅`),
   the test line, the review rounds with verdicts, **Left open**; a dated
   Change Log entry; User Acceptance `Pending`. Update the Approach and
   diagram if the code drifted from them — rewrite, do not annotate.
5. **Gates** — both must pass:

   ```bash
   python3 SKILL_PATH/scripts/record_lint.py <work-dir>
   python3 SKILL_PATH/scripts/mermaid_lint.py <work-dir>/record.md
   ```

6. **Commit the docs repo** (straight to its default branch), staging
   only the work directory (`git add -- changes/<type>/<name>/`):
   `docs: express <type> <work-name>`.
7. **Issue-sourced** (the request came from an active issue under
   `<docs-dir>/issues/`): close it with `fullstack-issue-archive`, mode
   `proposed`, pointing at this work directory; the record's **Source**
   names the issue's archive path.
8. **`graphify update`** in each repo where `graphify_check.py` reports
   `EXISTS`.

## Report — and stop for acceptance

Traceless fix:

`Branch:` is the feature branch, `<default> (trunk)`, or `<current>
(existing branch)`. One `Repo:` line per repo. A stash adds a line per
stashed repo:
`Stashed: <repo> "fullstack-express: <work-name>" — git stash pop to restore`.

```
Express <type> (no record): <one sentence, plain words>
Repo: <repo>   Branch: <branch>   Commit: <sha>   PR: <url | skipped | n/a (trunk)>
Verified: <tests: passed | …> — review: <PASS | PASS_WITH_RISKS>
Not included / left open: <…, or "—">
```

It is done — no work item exists. A later problem with it is a new
request (a new express run). Do not ask for acceptance ("验收通过") or
mention archiving — there is nothing to accept or archive.

Record mode:

```
Express <type>: <one sentence, plain words>
Repo: <repo>   Branch: <branch>   Commit: <sha>   PR: <url | skipped | n/a (trunk)>
Verified: <tests: passed | …> — review: <PASS | PASS_WITH_RISKS>
Not included / left open: <…, or "—">
Record: <docs-dir>/changes/<type>/<name>/record.md

Please test it. Tell me what is wrong, or "验收通过" / "accepted" — then
"归档" / "archive it" (fullstack-archive) closes it.
```

The work item stays active until the user accepts and archives it.

## Acceptance Loop — feedback on an active express item

Locate the item (named, in this session, or the only active express item;
several candidates → ask). Read `record.md` only.

**Feedback, a log, a PR comment** → a round:

1. Smallest fix for what was reported. Still inside the conditions above?
   If not, escalate (Step 5). A new ask (a rule, a copy change) inside the
   same scope → append the next `REQ<n>` verbatim with its `SC<n>` (a repo
   not yet in the record → add its Repositories row and Code Map rows); anything
   else is its own item.
2. Same branch — the Repositories row's Branch, in each repo the round
   touches; new commits are appended to that row's Commit cell.
   First the preflight with
   `--target <that branch>` (trunk: `--target <default> --pull`, so the
   round starts from the latest default branch); `BLOCKED` → stop; any
   other issue → ask the matching Step 3 git question. Then implement
   (Step 5, items 2–5) → review (Step 6, quoting the new or affected
   criteria) → commit and push (the open PRs pick it up; a newly added
   repo gets its own PR, linked to the others).
3. Update `record.md` in the same pass: a dated Change Log entry, the new
   review round, Verification rows it changed, Code Map rows for new
   files, and Approach / diagram rewritten if they stopped being true.
   Run the Step 7 gates, commit the docs repo, report the round, and wait
   for acceptance again.

**"验收通过" / "accepted"** → set User Acceptance to
`Accepted (<date>) — "<the user's words, short>"` (`已通过` in Chinese),
add a Change Log entry, run `record_lint.py`, commit the docs repo, then
offer `fullstack-archive`. When the same message says to archive, hand
straight to `fullstack-archive` — it records the acceptance itself.

## Guardrails

- Lightweight: no contract change, one review, one diagram — or it is a
  planned work item. The number of repos alone never decides it. Escalate
  the moment a condition breaks; never stretch express to fit.
- Record mode is recommended and never skipped on your own: traceless
  happens only when the user picks it. Review mode is recommended too:
  going straight through happens only when the user picks it, and open
  decisions stop the run in every mode. One document per item, written
  before the code (the plan half) and finished with it; code and record
  move in the same pass.
- Every commit is preceded by an independent code review; never commit
  on `NEEDS_FIXES`.
- Git state is read by `git_preflight.py`, never guessed. Never commit to
  the default branch unless the user chose it; never stash, discard,
  switch branches over uncommitted files, merge, rebase, or force-push
  without the user's answer.
- The diagram is part of the record; it passes `mermaid_lint.py` and
  matches the committed code.
- Never archive. Never write `Accepted` without the user's words.
- Never edit an archived directory; new work on its scope is a new item.
- Requirements: Python 3.10+; `github-pr-create` and an authenticated `gh`
  when `github_repos=true`; `jira`, `gh-operations`, `figma` as the
  request's links need.
