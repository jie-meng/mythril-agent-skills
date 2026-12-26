---
name: fullstack-propose
description: >
  Plans a feature, fix, or refactor across a multi-repo fullstack workspace:
  gathers context, designs the approach, runs a spike for unknowns, and writes
  the work-tracking documents, gated by an independent plan review. Planning
  only — no code edits. Also re-reviews an existing plan; "grill me" / "拷问我"
  asks requirement questions first. Triggers: "fullstack propose", "fullstack
  plan", "全栈提案", "全栈规划", "全栈 spike", "plan this", "设计一下", "review this plan",
  "审一下方案". A lightweight change (no contract change, one review's
  worth, any number of repos) goes to fullstack-express.
license: Apache-2.0
---

# Fullstack Propose

Turn an idea into a planned work item in a workspace initialized by
`fullstack-init`. The output is a work directory of four documents that
`fullstack-apply` implements:

```text
<docs-dir>/changes/<type>/<work-name>/
├── analysis.md   requirements baseline + technical analysis (always first)
├── plan.md       Summary, Success Criteria, repos, Code Map, tasks
├── progress.md   dated change log
└── review.md     Evidence table, plan review rounds
```

## How this skill works

**Express first — not every change needs a plan.** A bug whose root
cause is already established with evidence, or a specified small feature
or refactor — in one repo or several, with no cross-repo contract /
persisted-data / schema / external API change, light enough to review in
one sitting, and touching no code an active work item owns — goes to
`fullstack-express`: one `record.md` (requirements, approach with a
diagram, criteria, verification) instead of four documents and a plan
review. The full conditions live in `fullstack-express`'s "When Express
Applies". Recommend that path in the Step 3 message (`Tier: express`); if
the user accepts, stop here — write nothing, commit nothing — and hand
off. The user can always insist on a planned work item.

**Escalated from express.** When the request is to plan an active express
item that outgrew its conditions (its directory holds `record.md`), plan it
in **that same directory**: Step 4a seeds `analysis.md` §Original
Requirements with the record's requirements verbatim (same `REQ` ids) and
its root cause / current state, the record's Change Log becomes the first
`progress.md` entries, and its Repositories table and Code Map seed
`plan.md`'s. Then
`git rm record.md` in the same docs commit — a directory holding both is
reported as a conflict by every skill that reads it. Code already written
stays on its branch for `fullstack-apply`.

**The tier has two parts, judged separately.** Size decides who writes;
risk decides how deep the reviews go.

| Size | When | Who writes |
|---|---|---|
| **Small** | At most 2 repos and about 15 production files in the Code Map (tests, docs, and assets do not count) | You, the plan here and the code in `fullstack-apply` — you already hold the context |
| **Large** | Anything bigger | The **planner** subagent writes the plan straight to disk; **developer** subagents write the code |

| Risk | When | Reviews |
|---|---|---|
| **High** | Any of: a cross-repo contract; a persisted-data, schema, or migration change; an external API (one consumed outside the repo); auth or security; an architectural refactor; deep (spike) mode | Plan: up to 3 rounds. Code: up to 3 rounds per repo; in a repo too large for one review, a high-risk phase is reviewed first |
| **Low** | None of them — a single repo, or several that share no new or changed contract | Plan: 1 round, at most 2. Code: 1 round per repo, plus at most one confirmation |

Every combination writes the same four documents and passes the same
mechanical gates (`plan_lint`, Mermaid, DAG) and the same independent plan
review: the tier changes who writes and how many rounds may run, never
whether a check runs. A condition you cannot confirm counts as high risk.
An explicit user request for either part wins. An older item's `lean`
means small and low risk; its `full` means large and high risk.

**Never lower the tier to answer a wish for speed.** The tier follows the
conditions, not how fast the user wants it: a change that meets a high-risk
condition is high risk, also when the user asks "can it go faster" or
"能不能快点". Name the condition it meets, and say the user can still ask
for the lighter tier explicitly — that choice is theirs, never your
recommendation. Likewise, never offer to shrink the requirements to fit
express unless the user asks; when they do, verify that the reduced change
really meets every express condition (the existing interface accepts the
values it will be sent) before offering it.

**Modes.** *Standard* when requirements are clear. *Deep (spike)* when
unknowns need validating first — read `references/spike-mode.md`. Deep mode
is always high risk and its output IS the final work directory.

**Reading discipline — load only what the current step needs.** Each
reference below is read at the step that names it, never up front.

| File | Read when |
|------|-----------|
| `references/template-analysis.<lang>.md` | Writing `analysis.md` (small: you; large: the planner) |
| `references/template-plan.<lang>.md` | Writing `plan.md` |
| `references/template-progress.<lang>.md` | Writing `progress.md` |
| `references/template-review.<lang>.md` | Writing `review.md` and a plan review round |
| `references/template-rules.<lang>.md` | Writing any document or user-facing question (writing rules + visualization rules) |
| `references/interrogation.md` | Step 3 has a question to ask |
| `references/spike-mode.md` | Deep mode |
| `references/plan-review-rounds.md` | Another plan review round runs (Step 4.5, Depth) |
| `references/review-only.md` | The user asks to review an existing plan |
| `references/issue-sourced.md` | The work comes from an active issue under `<docs-dir>/issues/` |
| `references/MERMAID-RULES.md` | Only when a `mermaid_lint` error is unclear — the drawing rules are in `template-rules` |

`SKILL_PATH` is this skill's installed directory (the folder holding this
`SKILL.md`). `<lang>` is `en` or `zh` (see Language).

## Planning Boundary

The request authorizes planning only — **even if it asks to build or fix
something**. No project code edits (except temporary, uncommitted spike
changes, cleaned up before finishing), no branches, no commits outside the
docs repo, no PRs, no implementation in the same response. After the
documents are complete, **stop**; `fullstack-apply` implements on a new
request.

## Workspace Validation Gate

```bash
python3 SKILL_PATH/scripts/check_workspace.py
```

It prints `WORKSPACE_VALID`, `MISSING`, `DOCS_DIR`, `GITHUB_REPOS`.

- `WORKSPACE_VALID=false` → STOP and relay each `MISSING=` item with
  the fix it names. A `layout_version` item means the workspace was found but
  does not match this skill: older → re-run `fullstack-init` to migrate it;
  newer → update the fullstack skills. Only when `fullstack.json`, `AGENTS.md`
  or `.agents` is missing: `cd` to the workspace root and restart the agent,
  or run `fullstack-init` for a new workspace.
- `WORKSPACE_VALID=true` → output EXACTLY this line (always English, a
  machine-readable marker), then continue:

  ```
  Workspace: VALID | docs_dir=<DOCS_DIR> | github_repos=<true|false>
  ```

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
  this work directory (and an issue it closes)
  — never `git add -A` or `git add .` at the docs root.

## Language

Documents and user-facing messages match the user's prompt: an explicitly
requested language wins; otherwise any Chinese character → Chinese (`zh`);
otherwise English (`en`). Work directory names are always
lowercase-hyphenated English; branch names English Title-Case-With-Hyphens.

## Step 1 — Gather Context

1. **External links** — read every linked resource before going further:
   Jira key/URL → `jira`; Confluence → `confluence`; GitHub PR/issue →
   `gh-operations`; Figma → `figma`. **Capture requirements verbatim** —
   the user's sentences, the ticket text, the symptom as reported. They go
   word-for-word into `analysis.md` §Original Requirements / §需求原文, one
   `REQ<n>` per ask; a summary by the agent being audited cannot show a
   narrowed requirement.
2. **Workspace** — `fullstack.json`, the workspace `AGENTS.md` (repo
   table, conventions), `<docs-dir>/AGENTS.md`.
3. **Knowledge graphs** — for each relevant repo run
   `python3 SKILL_PATH/scripts/graphify_check.py <repo>` (not Glob — it is
   immune to `.gitignore`). No `graphify-out/` is a normal state. When it
   exists, use `graphify callers|affected NAME` for who uses a symbol and
   what a change reaches (no result is not proof: grep the name then), and
   one precise `graphify query "<question>"` for
   an unfamiliar module. For a known name or path, grep and read — but every
   review round records
   `graphify: used | skipped: <reason> | n/a`.
4. **Prior context** — a referenced work item: read its documents under
   `changes/` or the archive and cite it under `**Source**`; new work on
   an archived item's scope is a `<name>-vN` successor. Scan active
   issues under `<docs-dir>/issues/` (not `issues/archive/`); if the
   request plans work for one, read `references/issue-sourced.md`.

## Step 2 — Determine Work Type

`feat` (new capability) → `changes/feat/`; `refactor` (restructure, tech
debt) → `changes/refactor/`; `fix` (bug) → `changes/fix/`. Ask if
ambiguous. A successor is `<work-name>-vN/` in the same type directory,
with a predecessor reference under `**Source**`.

## Step 3 — Confirm the Scope and Ask, in One Message

One stop, not two: the same message presents what you intend to do and
asks the questions whose answers change the plan. Always send it and wait,
even when you are confident and have no question:

```
Planning <work name> (fullstack-propose): confirm the scope and answer <N>
question(s) below. Nothing is written yet; next I write the plan, not code.

Based on the requirements, I plan to involve these repositories:

  1. shared-lib/ — Add theme constants to shared types
  2. api/ — Add user preference endpoint for theme setting

Work type: feat
Work name: add-dark-mode
Tier: small, high risk (two repos share a new contract)
     (a change that qualifies: "express — one record, fullstack-express runs it end to end")

Before I plan:
  Q1 — <question, example, why it matters, my recommendation, cost of being wrong>

Confirm, or correct any of this. "All recommendations" / "按推荐" takes my
answer to every question.
```

Do NOT proceed until the user has answered. A correction that leaves
nothing open is the confirmation: apply it, say so, and continue. Ask again
only when an answer opens a new plan-shaping decision. The tier given here
is provisional — Step 4e re-checks it once the Code Map exists.

**What to ask.** Only a **plan-shaping** decision: one whose answer changes
scope, user-visible behavior or acceptance criteria, a cross-repo contract
/ data shape / migration order, rollout / rollback / compatibility, or
priority between conflicting requirements. Before writing the first
question, read `references/interrogation.md` — it holds the question format
(plain words, a concrete example, a recommendation, the cost of being
wrong; at most five), grill mode, and the `### Clarifications` /
`### 澄清记录` record.

**Facts are your job, decisions are the user's.** If the code, docs, or
`AGENTS.md` answer it, look it up (dispatch the `explore` subagent for a
deep fact-find if the host has one). Ask only intent, priority, acceptable
trade-offs, rollout policy, and requirement conflicts.

**When to ask nothing:** the requirements already pin every plan-shaping
decision; the user said not to ask ("just plan", "直接出方案", "别问",
"你定"); the change is mechanical (typo, version bump, formatting). Record
the reason as the first `progress.md` entry in Step 4 — never skip
silently.

Every open decision ends answered, assumed as `A<n>` with a reversal
condition (non-blocking only), or `NEEDS_USER_DECISION`. No silent
assumptions.

## Step 4 — Write the Plan

### 4a. Baseline first (you, at any size)

1. Create the work directory and all four files. **All four are
   mandatory** — `analysis.md` is never optional; scale its depth to the
   work (trivial: 1–2 sections; simple: 3–4; complex: full template).
2. Write `analysis.md` §Original Requirements / §需求原文 (one `REQ<n>` per
   ask, verbatim) plus §Clarifications / §澄清记录 from Step 3 — or, if
   nothing was asked, the reason as the first `progress.md` entry.
   Templates: `template-analysis.<lang>.md`, `template-progress.<lang>.md`.
3. Write the `review.md` header (title and empty Evidence table) from
   `template-review.<lang>.md`. Once `plan.md` exists (4b), seed one
   Evidence row per Success Criterion — read only that section.

The baseline exists on disk before anyone writes the plan, so the review
can falsify the plan against the user's words rather than a restatement.

### 4b. The plan itself

**`fix` type, any size:** the plan is built on an established root
cause. When this session already established it with evidence (log lines,
code path, data), write it into `analysis.md` §Root Cause / §根因分析 and
do **not** re-run the analysis. Otherwise delegate root-cause analysis to
the **debugger** subagent first.

**Small — write it yourself.** Read `template-analysis`,
`template-plan`, and `template-rules` for `<lang>`, then write the rest of
`analysis.md` and `plan.md` directly. No planner subagent: you already hold
the gathered context, and handing it to a fresh agent would re-gather it.

**Large — the planner writes to disk.** Delegate to the **planner**
subagent with a brief holding:

- the absolute work-directory path, and the absolute paths of
  `SKILL_PATH/references/template-{analysis,plan,rules}.<lang>.md`;
- the requirements baseline (point at the section on disk — it exists
  now) and the confirmed repos, work type, and tier;
- the context you gathered: external-link content, relevant `AGENTS.md`
  rows, graphify findings, prior work items;
- for `fix`, the debugger's findings.

The planner writes `analysis.md` (below the baseline) and `plan.md`, and
returns a short report — files written, approach, repos/waves, open
decisions. Do not ask it to return document text and do not re-read the
documents just to restate them; read a section only when a later step
needs it. (A planner from an older workspace may still return full text —
write it to disk yourself, and suggest re-running `fullstack-init` to
refresh the workspace agents.)

### 4c. What every plan must carry

These bind whoever writes. The templates hold the exact shapes.

- **The smallest change that meets the requirements.** The recommended
  option is the smallest one that satisfies every `REQ` — for a `fix`, the
  smallest one that removes the reported symptom. Generalized hardening,
  framework-level fallbacks, and "while we are here" refactors go to
  §Follow-up as candidates unless a `REQ` asks for them; list the larger
  option in the strategy table with why it was not chosen. Every extra
  mechanism adds risks, tests, and review findings of its own.
- **Testable Success Criteria, with ids.** "Works correctly" is not one;
  "returns 200 with JSON matching schema X for inputs A, B, C" is. Each
  criterion carries an `SC<n>` id and each task a `T<n>` id (no hyphen) —
  `plan_lint` matches Evidence rows and task references by id.
- **Mechanisms verified, not just cited.** Every existing endpoint, field,
  permission path, or hook the design relies on is confirmed to behave as
  assumed (read the code that decides it). Line numbers only where a
  developer copies from them.
- **Phases a fresh developer can finish.** `fullstack-apply` gives each
  phase of a large repo slice its own developer, and reviews the repo once,
  after its last phase. Only in a repo expected to pass about 800 changed
  production lines is a **high-risk phase** — it builds a frozen contract,
  migrates persisted data, or changes auth or security — reviewed before
  the phases that build on it; there, put such work in one phase, first. A
  port of
  existing logic starts with a differential-check task (original vs port,
  same inputs).
- **Risks in one place** — `plan.md` §Risks / Open Questions; `analysis.md`
  cites `R<n>` / `A<n>` ids, never a second table.
- **Frozen cross-repo contracts (multi-repo).** `fullstack-apply` derives
  parallel waves from the `Depends On` column, and downstream repos code
  against interfaces while upstream is still being built. So every
  interface crossing a dependency edge is frozen in `analysis.md`: exact
  signatures and field names/types, error codes, shared types, env-var
  names, migration order. Never leave names to be improvised during apply.
- **`plan.md` §Summary / §摘要** — the decision-maker's six-line entry point
  (one sentence with no ids or file refs / plain words: what is different
  once this ships / status incl. tier / needed from the user / not solved /
  where to read). It is the only place the item's status is written, and
  the only section updated in place as the item evolves.
- **`plan.md` §Code Map / §代码地图** — one row per expected file:
  `repo | repo-relative path | symbols | what changed`. Planned paths are
  fine; apply replaces them with actual ones. It is the reverse index a
  later fix uses to find this item from a file.
- **Writing Rules for Decision Readers** (`template-rules.<lang>.md`) bind
  every section: conclusion first, terms explained on first use, costs as
  concrete rework. The user approves without reading the codebase.

### 4d. Mechanical gates

Run each that applies; fix and re-run until it passes.

| Gate | When | Command |
|------|------|---------|
| Mermaid | Any document has a ` ```mermaid ` block | `python3 SKILL_PATH/scripts/mermaid_lint.py <file>...` → `STATUS=PASS` |
| DAG | Multi-repo | `python3 SKILL_PATH/scripts/compute_waves.py <work-dir>` → `REPOS/WAVES/WAVE_i`; record "Parallel waves: W1(a,b) → W2(c)" under the repositories table. `ERROR_*` → fix the table; `CYCLE_REPOS` → restructure dependencies or split the item |
| Consistency | Before each plan review round: with `--stage pre-review`. Before reporting: without it | `python3 SKILL_PATH/scripts/plan_lint.py [--stage pre-review] <work-dir>` → `STATUS=PASS`. `ERROR:` lines name what to fix; turn `WARN:` `TBD` / `待确认` markers into `NEEDS_USER_DECISION`. Fix — never reason around a failure |

### 4e. Re-check the tier

Now that `plan.md` has its repositories table and Code Map, check size and
risk against the tables in "How this skill works". An item that turned out
bigger or riskier (a contract, a schema change, a third repo) moves up: tell
the user in one line and continue — a plan already written is kept. Record
both parts in the §Summary status line (`…——小规模、高风险——…` /
`… — small, high risk — …`).

## Step 4.5 — Plan Review Gate

The gates above check shape; this checks meaning. Delegate to the
**plan-reviewer** subagent to falsify the plan against the original
requirements. It must be a fresh context: whoever wrote the plan carries
its assumptions, and a self-review re-runs them.

**The reviewer receives:** the path to the work directory and the
instruction to read `analysis.md` §Original Requirements and
§Clarifications plus `analysis.md` and `plan.md` **from disk** (never your
summary); the workspace `AGENTS.md` repo table; the affected repos'
`AGENTS.md` / `README.md` paths; the round number. If §Original
Requirements is missing or has no `REQ` ids, stop and write it first.
§Clarifications may be absent only when `progress.md` records why nothing
was asked.

If the host cannot load `plan-reviewer`, use any fresh-context read-only
subagent with the agent file as its brief; if even that is impossible,
review it yourself and **label it a self-review in `review.md`**.

**Depth.** Round 1 always runs; do not skip it because the plan "looks
fine". Another round runs only when it can still find what a code review
would find too late:

- the round listed a P0, fixed or rejected; or
- its verdict was `NEEDS_USER_DECISION`, and the user has now answered; or
- a fix changed a frozen contract, a Success Criterion, what a `REQ` is
  covered by, or the repositories table.

Otherwise fix the P1s, write their outcomes, re-run the mechanical gates,
and go to Step 5. At most 2 rounds at low risk, 3 at high.

**Every P0/P1 gets an outcome**, appended to the finding's own line in
`review.md`: `**Fixed**: <what changed>`, `**Rejected**: <why>`, or
`**Risk**: R<n>` for a P1 left open, now a row of `plan.md` §Risks
(`**已修复**：` / `**已拒绝**：` / `**转为风险**：`). Never rewrite the
reviewer's text or verdict. `plan_lint` accepts a last round that ended in
`NEEDS_FIXES` only when no P0 is open and every P1 has its outcome. A P0
still open at the cap never becomes a risk: a low-risk item becomes high
risk and gets its third round; after that it is reported as blocking, like
`NEEDS_USER_DECISION`.

**Verdicts.** Append each round to `review.md` as
`## Plan Review — Round <N> — <date>` / `## 方案审查 — 第 <N> 轮 — <date>`
(format: `template-review.<lang>.md`), with the sections that format has and
no others: a re-review's check of settled findings is not copied.

| Verdict | Action |
|---------|--------|
| `PASS` | Step 5 |
| `PASS_WITH_RISKS` | Step 5; the risks appear in `plan.md` §Risks |
| `NEEDS_FIXES` | Send the P0/P1 findings verbatim to the planner (large) or fix them yourself (small) — affected sections only. Write every outcome. Then, when **Depth** asks for another round, read `references/plan-review-rounds.md` and run it as a fresh agent on the minimal brief; otherwise Step 5 |
| `NEEDS_USER_DECISION` | Stop the loop; ask the user in the Step 5 report |

Non-negotiable in every round:

- **Never weaken a plan to pass** — no deleting criteria, widening a
  contract to "TBD", or dropping a requirement. An honest choice only the
  user can make is `NEEDS_USER_DECISION`.
- **A fix that narrows a `REQ` is the user's call** — report
  `NEEDS_USER_DECISION`, quoting the requirement and naming the subset.
- **A plan that contradicts an answered clarification is a P0.**
- **In the same edit as any revision**, keep the documents in step:
  Success Criteria ↔ `review.md` Evidence rows; `REQ` ids ↔ coverage
  matrix; tasks ↔ affected-task list; touched files ↔ Code Map; a moved
  responsibility / changed flow / altered contract ↔ the `analysis.md`
  section and diagram, rewritten (never a contradicting note appended);
  a dated `progress.md` entry; `plan.md` §Summary, rewritten in place. Then
  re-run the affected mechanical gates.

**Exit criteria — all must hold before reporting the plan as ready:**
the last round's verdict is `PASS` / `PASS_WITH_RISKS`, or `NEEDS_FIXES`
with an outcome on every P1, no open P0, and no reason for another round
(Depth); §Original Requirements has one verbatim `REQ<n>` per ask; every
plan-shaping decision is answered, `A<n>` with a reversal condition, or
escalated; every requirement maps to ≥1 Success Criterion and every
criterion to ≥1 task;
frozen contracts complete (or `TBD` with the user's decision recorded);
every path / symbol / endpoint cited as existing is verified; dependency
edges verified semantically; Mermaid and DAG gates pass; §Summary matches
the body; `plan_lint.py` reports `STATUS=PASS`. Otherwise report the
blocking items instead.

## Step 5 — Commit and Report

1. Commit the work directory to the docs repo (the only repo this skill
   commits to): `git add -- changes/<type>/<work-name>/` — only this
   work directory (see Docs Repo Preflight).
2. Report — verdict first, plain words:

```
Planned: <work-name> (<feat|fix|refactor>)
Location: <docs-dir>/changes/<type>/<work-name>/
Mode: standard | deep (spike) — <small | large>, <low | high> risk

- In plain words: <what will be different once this ships, and the biggest remaining risk — no ids>
- Requirements: <summary>   Success Criteria: <N>
- Repos: <list>   Parallel waves: W1(<repos>) → W2(<repos>)
- Contracts frozen: <list | single-repo — none>
- Design: <one line>
- Plan review: <last verdict> — <N> round(s); <N> findings fixed, <N> rejected, <N> kept as risks
- Open decisions: <none | list>

Next: tell me to "implement this" to run fullstack-apply — preferably in a
fresh session; the work-directory documents are the handoff.
```

Say the fresh-session part out loud when this session is long (exploration,
discussion, review rounds): every apply orchestration step would otherwise
re-send all of it.

On `NEEDS_USER_DECISION`, replace `Next:` with a request for the decisions
("answer the open decisions above — I will re-run the plan review").

3. Issue-sourced work: close the issue as described in
   `references/issue-sourced.md`.

## Resuming and Re-reviewing

- **Resume** ("continue planning X"): read the work directory, find what is
  incomplete (missing sections, unfilled verdict, open findings or
  decisions in `review.md`), resume from that step; re-confirm repos if the
  plan changed. If the scope grows a lot (a new repo joins, the task list
  roughly doubles, a second independent goal appears), recommend splitting
  a successor work item unless the user asks to fold it in.
- **Review only** ("审一下这个方案", "is this plan ready?"): do not re-run
  Steps 1–4 — read `references/review-only.md`.

## Guardrails

- Planning only: no code edits, no branches, no code-repo commits, no PRs.
- Never report a plan as ready with an open P0, a P1 without an outcome, an
  unanswered `NEEDS_USER_DECISION`, or a failing gate — and never weaken it
  to get there.
- Requirements: Python 3.10+; `jira`, `confluence`, `gh-operations`,
  `figma` skills as needed.
