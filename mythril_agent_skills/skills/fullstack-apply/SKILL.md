---
name: fullstack-apply
description: >
  Implements a planned work item across a multi-repo fullstack workspace:
  repos in dependency-order waves, staged and cross-repo reviews against the
  plan's Success Criteria, PRs, and the four tracking documents. Input is a
  work dir from fullstack-propose. Sticky on an active planned work item —
  follow-up fixes from feedback or pasted logs run the same review loop.
  Triggers: "fullstack implement", "全栈实现", "implement this plan",
  "实现这个方案", or a fix request on code an active planned item owns. A
  lightweight change with no plan (root-caused bug, small feature or
  refactor, in one repo or several) goes to fullstack-express, not this
  skill.
license: Apache-2.0
---

# Fullstack Apply

Implement a planned work item in a workspace initialized by
`fullstack-init`. The input is a work directory created by
`fullstack-propose`:

```text
<docs-dir>/changes/<type>/<work-name>/
├── analysis.md   # why and how (may include spike findings)
├── plan.md       # Summary, Success Criteria, repos, Code Map, tasks
├── progress.md   # dated change log
└── review.md     # Evidence table + plan and code review rounds
```

This skill does NOT plan. No work directory for the request → tell the
user to run `fullstack-propose` first — except a small change: a bug whose
root cause is already established, or a specified small feature or
refactor, light enough for one review, with no contract or schema change,
and code no active work item owns — in one repo or several — goes to
**`fullstack-express`** (its "When
Express Applies" section holds the conditions). An express item — a
directory holding a single `record.md` — is never implemented here; its
follow-ups belong to `fullstack-express` too.

## How this skill works

The tier in `plan.md` §Summary has two parts. Size decides who writes the
code; risk decides how deep the reviews go:

| Size | When | Who writes the code |
|---|---|---|
| **Small** | At most 2 repos and about 15 production files in the Code Map (tests, docs, and assets do not count) | You, repo by repo — you already hold the plan, and a developer would have to rebuild it |
| **Large** | Anything bigger | **developer** subagents, one per repo or phase, the repos of a wave in parallel |

| Risk | When | Code review |
|---|---|---|
| **High** | Any of: a cross-repo contract; a persisted-data, schema, or migration change; an external API (one consumed outside the repo); auth or security; an architectural refactor; deep (spike) mode | One per repo, up to 3 rounds; in a repo too large for one review, a high-risk phase is reviewed first |
| **Low** | None of them — a single repo, or several that share no new or changed contract | One per repo, plus at most one confirmation |

At any size and risk: an independent code review before every commit, one
cross-repo review when there are several repos, every gate of Step 6, and
documents updated in the same pass as the code — the user never has to ask
for them.

**Reading discipline — load only what the current step needs.**

| File | Read when |
|------|-----------|
| `references/template-progress.<lang>.md` | Writing a `progress.md` entry |
| `references/template-plan.<lang>.md` | Updating `plan.md` §Summary or Code Map |
| `references/template-analysis.<lang>.md` | Rewriting an `analysis.md` section the code invalidated |
| `references/template-rules.<lang>.md` | Writing document prose or the final report |
| `references/review-formats.<lang>.md` | Writing a code review or cross-repo section in `review.md` |
| `references/cross-repo-review.md` | After the final wave of a multi-repo item |
| `references/check-gate.md` | Step 4: before the first edit in a repo, and before every review or re-review |
| `references/developer-loop.md` | Step 4, only for a large item |
| `references/pr-creation.md` | Step 7, only when `github_repos=true` |
| `references/no-vcs-repos.md` | A repo in scope has no git metadata |
| `references/follow-up.md` | Feedback, a log, or a fix request on an implemented item; resuming |
| `references/lessons-learned.md` | Step 8, only when a lesson clears its value bar |
| `references/MERMAID-RULES.md` | Only when a `mermaid_lint` error is unclear — the drawing rules are in `template-rules` |

`SKILL_PATH` is this skill's installed directory. `<lang>` is `en` or `zh`.

## Workspace Validation Gate

Before reading any work directory (later steps need the values it prints):

```bash
python3 SKILL_PATH/scripts/check_workspace.py
```

It prints `WORKSPACE_VALID`, `MISSING`, `DOCS_DIR`, `GITHUB_REPOS`. Never
substitute a manual file check — later steps need `docs_dir` and
`github_repos` from it.

- `WORKSPACE_VALID=false` → STOP and relay each `MISSING=` item with
  the fix it names. A `layout_version` item means the workspace was found but
  does not match this skill: older → re-run `fullstack-init` to migrate it;
  newer → update the fullstack skills. Only when `fullstack.json`, `AGENTS.md`
  or `.agents` is missing: `cd` to the workspace root and restart the agent,
  or run `fullstack-init` for a new workspace.
- `WORKSPACE_VALID=true` → output EXACTLY this line (always English), then
  continue:

  ```
  Workspace: VALID | docs_dir=<DOCS_DIR> | github_repos=<true|false>
  ```

This line commits you: `github_repos` decides Step 7, `docs_dir` locates
work directories. If you lose track mid-session, re-run the script once and
re-announce — never guess.

## Language

Documents and user-facing messages match the user's prompt: an explicitly
requested language wins; otherwise any Chinese character → Chinese;
otherwise English. Branch names are English Title-Case-With-Hyphens; commit
messages follow each repo's convention.

## Code Comment Policy

Generated and modified code has **no comments by default** — the code says
what it does. Exceptions, in order: (1) **repo convention wins** —
mandatory docstrings, license headers, a comment language; (2) without a
convention, only critical **why** comments — a non-obvious trade-off, a
workaround and its reason, a bug reference, an order-sensitive constraint.
Never explain *what*. Keep existing comments unless their lines are
removed. This policy goes verbatim into every developer brief.

## Step 1 — Identify the Work Item

1. Named item ("implement add-dark-mode") → find it under
   `<docs-dir>/changes/<type>/<name>/`.
2. Unnamed reference → list active items under `changes/{feat,refactor,fix}/`
   and ask.
3. A bug fix or small change with no work directory → if it meets the
   `fullstack-express` conditions (root cause or change understood, no
   contract / schema change, light, code not owned by an active work
   item — any number of repos), hand it to `fullstack-express`. Any other new requirement →
   STOP; `fullstack-propose` first. A named item whose directory holds
   `record.md` instead of `plan.md` is an express item → `fullstack-express`.
4. Feedback / a log / a fix on an already-implemented item → read
   `references/follow-up.md` and follow it instead of Steps 2–7.

**Start clean — ask once, before anything else.** When this session already
holds the planning of this item, exploration, or unrelated discussion, stop
and recommend a fresh session: every orchestration step re-sends that
history (in one measured run it was nearly half of apply's tokens), and the
work directory is the complete handoff. Give the line to paste there
(`implement <work-dir>`), and continue here only if the user says so. Do not
ask when they already chose to stay, when the session started with this
request, or when a run already under way is resumed.

**Read what you need, not everything.** Read `plan.md` and `analysis.md` in
full — they are the spec, and the Summary's status line is the item's
current position. From `review.md` read the Evidence table and the newest
round; from `progress.md` the latest entry. Open older rounds or entries
only when a step needs them; the history is on disk.

**Tier.** Use the size and risk in the Summary's status line. An older
item's `lean` means small and low risk; its `full` means large and high
risk. None recorded → decide by the tables above. An explicit user request
wins. Work that outgrows either part (a third repo, a cross-repo contract,
persisted data) moves up: update the status line and note it in
`progress.md`.

Partially complete → see "Resuming" in `references/follow-up.md`.

## Step 2 — Check Repos, Branches, and Waves

For multi-repo items, first compute the waves (do not layer repos by eye —
transitive dependencies and cycles hide there):

```bash
python3 SKILL_PATH/scripts/compute_waves.py <work-dir>
```

`REPOS=<n>` / `WAVES=<k>` / `WAVE_i=a,b` → the wave plan. Any `ERROR_*` or
`CYCLE_REPOS` → STOP and send the item back to `fullstack-propose`; never
hand-patch the order.

Then the **git preflight** on every affected code repo (branch names per
Step 3's naming; read-only apart from `git fetch`):

```bash
python3 SKILL_PATH/scripts/git_preflight.py <repo> --target <branch>
```

- `VERDICT=BLOCKED` in any repo (a rebase / merge in progress, conflicts,
  detached HEAD) → STOP before asking anything: name the repo and the
  state; nothing is changed.
- `VERDICT=NO_GIT` → that repo follows `references/no-vcs-repos.md`.
- `DEFAULT_BRANCH` is each repo's real default branch — never assume
  `main`; `default_guessed` → mark it `(guessed)` in the table.
- `ON_TARGET=true` (resumed work) → no git question for that repo.

Then show one table for all repos, never one per repo:

```
Based on the plan, I'll modify these repositories:

  1. shared-lib/ — Add theme constants      Branch: feat/Dark-Mode-Toggle
  2. api/ — Add user preference endpoint     Branch: feat/BE-450/Dark-Mode-Toggle
  3. web/ — Settings toggle                  Branch: feat/WEB-77/Dark-Mode-Toggle

Git (default branch · state):
  1. shared-lib/  main · clean, up to date
  2. api/         main · clean, 2 behind (pulled before branching)
  3. web/         dev  · ⚠ on feat/Old-Thing, 3 uncommitted files (src/a.ts, …)

Wave plan:  W1 shared-lib → W2 api → W3 web
Tier: large, high risk
```

**Stop only when there is something to decide.** Every repo `READY` or
`NO_GIT`, the repos and branches the ones `plan.md` records, and nothing
open under the Summary's "needed from you" → say "starting" under the table
and continue in the same turn: the user confirmed this scope when it was
planned and has now asked for it. Otherwise ask everything in one prompt
and wait (the host's choice prompt when it has one — e.g.
`AskUserQuestion`, one question per repo and issue, at most 4 per call —
otherwise numbered lists in one message), the recommended option first:

- **Not on the default branch** — **Switch to `<default>` and pull
  (Recommended)**: the new branch starts from the latest default branch ·
  **Branch from `<current>`**: stacked on the user's branch — name it in
  `progress.md`; its PR base is `<current>`.
- **Uncommitted changes** — **Stash them (Recommended)**:
  `git stash push -u -m "fullstack-apply: <work-name>"`, and the final
  report reminds the user to `git stash pop` · **Stop — I'll handle
  them**: the run stops before any branch is created.
- **A default branch that is guessed or has diverged from its remote** —
  which branch to start from.
- **A repo or branch that differs from the plan, or a decision the plan
  still leaves to the user** — state it and ask.

Never decide any of these on your own; any other answer → stop.

**Docs repo preflight** — the documents are written from here on:

```bash
python3 SKILL_PATH/scripts/git_preflight.py <docs-dir> --docs --pull
```

The docs repo has no feature branches. `BLOCKED` or `not_on_default` →
stop and tell the user in one line. `diverged` or `pull_failed` → tell
the user in one line and continue; docs commits stay local. Other
people's uncommitted files there are fine: every docs commit stages only
this work directory (`git add -- changes/<type>/<name>/`), never
`git add -A` or `git add .`.

## Step 3 — Branches

**Naming:** `<type>/<JIRA-KEY>/<Title-Hyphenated>` with a Jira key,
`<type>/<Title-Hyphenated>` without, `-vN` appended for a successor. Take
branch names from `plan.md`; derive any that are missing. With several Jira
tickets, match each ticket to its repo by platform / component (ask if
ambiguous) and record each repo's branch in `plan.md`.

**Always a feature branch** — apply never commits to a default branch,
whatever `express_commit_target` says (that setting is for `fullstack-express`).

**For each affected code repo** (never the docs repo — it commits straight
to its default branch), applying the Step 2 answers; `<default>` is the
preflight's `DEFAULT_BRANCH`:

1. `ON_TARGET=true` → stay; nothing else.
2. The target branch exists → stash if the user chose it, then
   `git checkout <branch>`.
3. Otherwise: stash if chosen; switch → `git checkout <default>`, then
   `python3 SKILL_PATH/scripts/git_preflight.py <repo> --pull`
   (`PULL=diverged` or `failed` → stop and ask; never merge, rebase, or
   reset on your own); branch from `<current>` → stay. Then
   `git checkout -b <branch>`.

A repo without git metadata → read `references/no-vcs-repos.md`.

## Step 4 — Implement

Take the repos in the wave order of Step 2; a single repo is one wave. A
wave is a barrier: the next starts only when every repo of the current one
has committed.

### The implementer checklist

Whoever writes the code — you on a small item, the developer on a large
one — inside the repo:

1. Read the repo's `AGENTS.md` (mandatory conventions), then `README.md`
   (build / test / lint). `AGENTS.md` wins where both speak.
2. Load repo skills: `python3 SKILL_PATH/scripts/repo_skills.py <repo>`
   prints the index (repo-private skills are invisible from the workspace
   root). Read the `SKILL.md` of each skill matching the task and treat it
   as binding; run its commands from the repo root. Skip non-matching ones.
3. Repo-level agents in `<repo>/.agents/agents/` handle that repo's
   internals when present.
4. `python3 SKILL_PATH/scripts/graphify_check.py <repo>` — when
   `EXISTS`, `graphify callers|affected|tests NAME` answers who uses a symbol
   and what a change reaches; no result is not proof, so grep the name then.
   For a known name or path, grep.
5. Find the test command: documented in README/AGENTS → use it; a test
   layout but no documented command → `tests: unknown`; nothing → `tests:
   none`. Never invent or run a guessed test command.
6. Set up the environment (venv, nvm, …). Then find the repo's checks and
   take the baseline: `references/check-gate.md` sections 1–2.
7. Implement per the plan and the Code Comment Policy. While iterating, run
   the tests of the touched modules. A test that proves a Success Criterion
   exercises the boundary the criterion names — never a mock of it.
   Porting existing logic → a differential check (original vs port on the
   same generated inputs), kept as a test or re-runnable script.
8. Repo docs (README, `docs/`, architecture notes) that describe what you
   changed are updated in the same change. They describe the design as it
   now stands, never this work item's progress ("Phase 1 done", "T12
   landed"): that lives in `progress.md`, and in a repo doc every later
   phase has to rewrite it.
9. No long-running dev servers or listening ports.
10. Pass the check gate (`check-gate.md` section 3): autofix the touched
    files, stage everything (`git add .`), run the checks and the commit
    hooks, fix what is new, repeat until green. Result: changed files
    (repo-relative), test result (`tests: passed | failed | unknown (no run
    command documented) | none`), the `checks:` and `baseline:` lines, any
    drift from a frozen contract, a commit message in the repo's
    convention.

### Small item — you write the code

For each wave:

1. Run the implementer checklist yourself, one repo after another.
2. Bring the documents up to the diff ("Before each review" below).
3. **Independent review** — delegate each repo to a fresh
   **code-reviewer** subagent, all repos of the wave in one turn, mode
   per-repo, with: the repo's tasks and the Success Criteria it proves
   (quote them), the relevant `analysis.md` section paths, your change
   summary, the `tests:`, `checks:` and `baseline:` lines, the repo skills
   you followed, and the work-dir path. It runs `git diff --cached` itself.
   Never self-review when a subagent is available — you wrote the code and
   carry its assumptions.
4. `NEEDS_FIXES` → fix, then pass the check gate again. If every finding
   is P1 and each fix is proven by tests and the gate, that replaces a
   review round. A P0, or a fix nothing mechanical proves, gets a
   confirmation review — a fresh code-reviewer on the round-2+ brief
   below; one at low risk, up to two at high. Still open after it →
   escalate to the user (a P0 never closes as a known risk). `FAIL` → stop
   that repo and take it to the user.
5. The review is closed (below) → record and commit (4e), then the wave
   gate.

### Large item — developers write the code

**Read `references/developer-loop.md`**; it replaces the five steps above.
Each repo — or each phase of a large repo slice — gets a fresh
**developer** subagent, the repos of a wave in parallel; fix rounds go to
a fresh developer. Phases only stage: the repo is reviewed and committed
after its last one, except where "Reviews and commits" below says
otherwise. You write only the tracking documents, commits, and PRs.

### Reviews and commits (any size)

**One review per repo**, once everything it has to do is staged — at any
risk, and however many phases the plan marks high-risk. Size it first:

```bash
python3 SKILL_PATH/scripts/review_size.py <repo>
```

It counts changed **production** lines — moves detected, tests, docs, and
lock files left out (`git diff --stat` counts a moved file twice and a test
like code) — and prints `REVIEWERS`, `OVER_CAP`, and the production lines
per `MODULE`.

- **`REVIEWERS=1`** (up to about 800 production lines) → one reviewer.
- **`REVIEWERS=2` or `3`** → split by module among that many fresh
  reviewers in parallel, because one reviewer reads about the same amount
  however large the diff is. Slice production modules only, from the
  `MODULE` lines; each module's tests and the repo docs describing it go to
  its reviewer. **Never give docs, manifests, or "compliance" a reviewer
  of their own**: in one measured refactor that slice took 28% of the
  review tokens and found almost only docs that had not caught up with the
  code, which "Before each review" below exists to prevent. Each brief
  names the files it owns and lists the rest, so a call that crosses the
  split is still followed. Record their output as **one** round; the
  strictest verdict counts.
- **Phases are reviewed together, not one by one.** Each review round
  costs its reviewers plus a fix round, so ten small rounds cost far more
  than three large ones; a phase never gets its own review just because it
  finished. Two exceptions, both reviewed and committed at the phase
  boundary before work continues:
  - **A high-risk phase that later phases build on** — it builds a frozen
    contract, migrates persisted data, or changes auth or security — in a
    repo whose whole change passes about 800 changed production lines (before the
    last phase, judge from what is staged and the tasks left).
    Consecutive high-risk phases share one review.
  - **`OVER_CAP=true`** — more than three reviewers' worth (about 9000
    production lines) is staged. Run `review_size.py` after each phase of
    a large repo slice; when the next phase would cross the cap, review
    and commit what is staged first.

**Before each review — the documents catch up with the diff.** With the
repo's change staged:

```bash
python3 SKILL_PATH/scripts/plan_lint.py --code-map <repo> <work-dir>
```

Add a Code Map row (path, symbols, what changed) for every `UNMAPPED:`
line and re-run until `STATUS=PASS`. A diff that moved a responsibility,
changed a call order, added or removed a component, or altered a contract
has made `analysis.md` false: rewrite that section and its diagram now.
The same goes for the repo's own docs: a section describing a module this
diff changed is brought up to it now, and phase or task status found
there moves to `progress.md` (implementer checklist, item 7).
The reviewer then spends its attention on behavior, not on missing rows.

If the host cannot load `code-reviewer`, use any fresh-context read-only
subagent with the agent file as its brief; failing that, self-review and
**say so in `review.md`**.

**Round 2+ briefs.** Every re-review runs as a **fresh** code-reviewer on
ONLY: the previous round's output with each finding's outcome, the Evidence
table, this round's change list, and the instruction to read the staged
diff. No document history — it lives on disk.

**When a review is closed.** `PASS` / `PASS_WITH_RISKS`, or `NEEDS_FIXES`
with no P0 open and, on every P1's own line in `review.md`, its outcome:
`**Fixed**: <what changed; the test that proves it>`, `**Rejected**:
<why>`, or — only for a P1 the user accepted after the last round —
`**Risk**: R<n>`, a row of `plan.md` §Risks (`**已修复**：` / `**已拒绝**：`
/ `**转为风险**：`). Never rewrite the reviewer's text or verdict, and never
commit a repo whose review is open.

**4e. Record and commit, per repo, as each review closes** (never hold a
green repo hostage to a red sibling):

1. `review.md` — the round (format: `review-formats.<lang>.md`) with every
   outcome, and the reviewer's Evidence rows copied into the one table at
   the top. Copy only the sections that format has: a re-review's check of
   settled findings stays out, their outcome is already on their own line.
2. `git commit -m "<message>"` — in the repo's convention. One commit per
   review, unless the user asks for more. Secrets gate:
   `python3 fullstack.py secrets scan --staged <repo>` (from the workspace
   root) must print `STATUS=PASS` first. A `FINDING=` is a stored
   credential in a staged line: look at the file only through
   `python3 fullstack.py secrets cat <file>` (never `git diff` or a plain
   read), replace the value with an environment lookup, and restage.
   A commit hook still fails → `check-gate.md` section 5: a mechanical
   fix is restaged and committed without a new review; never
   `--no-verify`.
3. `progress.md` — one dated entry per commit: the result first
   (`**Result**:` / `**结果**：`), then the commit line; see the template.
   No separate entry for "implemented, awaiting review". A change made
   outside the repos (a server or device config, a database row, a console
   setting) goes in the entry too, with how to undo it.
4. `plan.md` — tick the repo's tasks; §Summary's status line, the only
   place the status is written, says where the implementation stands.
5. `graphify_check.py <repo>` → if present, `graphify update` in the repo.

**Wave gate — before the next wave.** Every repo of this wave is committed,
not merely done, and each frozen contract it owns was compared with what
was built: drift is fixed upstream now, or frozen as an explicit amendment
in `analysis.md` that the downstream work follows.

## Step 5 — Cross-Repo Consistency Review (multi-repo only)

Single-repo items skip this. Multi-repo: read
`references/cross-repo-review.md` and run it — once, over all repos' final
diffs. Per-repo reviews never substitute for it.

## Step 6 — Finalize the documents

Runs before anything leaves the machine — no push, no PR while a gate
fails.

1. Bring the documents to their final state: `analysis.md` updated in
   place if the approach, structure, or flow changed (the dated note goes
   in `progress.md`), the final `progress.md` entry, `plan.md` tasks
   checked off, the Evidence table closed, and §Summary rewritten to the
   final state: what shipped, what is not solved, what is left for the user.
2. Run the gates — all must pass; fix and re-run, never reason around one:
   - **Review completion** — `review.md` has a closed code review
     (`### Verdict` / `### 结论`; "When a review is closed", Step 4) for every
     repo, and a cross-repo verdict for multi-repo items. A plan-review
     verdict does not count — it predates the code.
   - **Code Map** — per repo, over everything the item committed:
     `python3 SKILL_PATH/scripts/plan_lint.py --code-map <repo> --range
     <base>...HEAD <work-dir>` → `STATUS=PASS` (`<base>`: the branch Step 3
     branched from). Drop an `UNTOUCHED:` row — a planned path nothing
     changed — unless an earlier merged round changed it.
   - **Success Criteria** — every criterion is `✅ Pass` with evidence,
     `❌ Fail`, or waived with a documented reason. A criterion only a test
     run can prove, with no verified run, is `⚠️ Skipped (no verified test run
     in <repo>)` — never `✅`. `Pending` and `Partial` are not results at
     this point, and `plan_lint.py` fails a finished item that has one: an
     early phase's row is brought up to date once the later phase proves the
     rest. A criterion changed during implementation syncs its Evidence row
     in the same edit.
   - **Documents match the code** — `analysis.md`'s approach, structure, flow,
     and diagrams describe what was committed (contradicted sections are
     rewritten, not annotated); `plan.md` tasks match what shipped.
   - **Mermaid** — `python3 SKILL_PATH/scripts/mermaid_lint.py <file>...` on
     every work-dir file with a ` ```mermaid ` block → `STATUS=PASS`.
   - **Consistency** — `python3 SKILL_PATH/scripts/plan_lint.py <work-dir>` →
     `STATUS=PASS` (run it last; a stale Evidence table is its most common
     failure).
3. Commit the docs repo.

## Step 7 — Push, Pull Requests, Report

1. Push each code repo's branch (`git push -u origin HEAD`; skip repos
   without git).
2. Pull requests — read the `Workspace:` line you announced (re-run
   `check_workspace.py` once if it is not in the transcript).
   - `github_repos=false` → output EXACTLY this line. Do not inspect
     remotes, look for other platform CLIs, or build compare URLs:

     ```
     Step 7: PRs skipped (github_repos=false — non-GitHub remote, PR creation is the user's responsibility)
     ```

   - `github_repos=true` → read `references/pr-creation.md` and follow it.
3. Report: with `github_repos=true`, the PR URL per repo; with `false`, the
   pushed branch per repo and "PR creation is your responsibility". A repo
   stashed in Step 3 → `Stashed in <repo>: "fullstack-apply: <work-name>"
   — git stash pop to restore`. Note
   any `tests: unknown` gap and offer to add the test command to that
   repo's `AGENTS.md` (never edit a repo document without approval).
4. Remind: "Tell me 'archive it' when you're ready (fullstack-archive)."

## Step 8 — Lessons Learned (optional)

Skip by default — most items produce no transferable lesson. Only for a
non-obvious trap, a cross-repo constraint future work will hit, a
hard-won design rationale, or a corrected recurring mistake: read
`references/lessons-learned.md`.

## Error Handling

- Test failures → fix them yourself (small) or a fresh developer on a fix
  brief (large: `references/developer-loop.md` 4c); non-obvious failures →
  debugger first, never "try and see".
- Environment setup fails → follow the repo README; if still failing, note
  it in `progress.md` and ask.
- Contract mismatch → fix upstream first, re-validate downstream (wave
  gate).
- Pre-existing failures → document in `progress.md`, do not block.
- Unexpected blockers → record in `progress.md` and ask.

## Guardrails

- Git state comes from `git_preflight.py`, never guessed. Never stash,
  discard, switch branches over uncommitted files, merge, rebase, or
  force-push without the user's answer.
- Never commit a repo without a closed independent review, and never
  finalize with a failing gate or a silently dropped Success Criterion.
- Never reopen an archived work directory — successors are `-vN` items via
  `fullstack-propose`.
- Requirements: Python 3.10+; `jira`, `confluence`, `gh-operations`,
  `figma` as needed; `github-pr-create` + authenticated `gh` when
  `github_repos=true`.
