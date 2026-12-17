# Agent Orchestration — Design Document

How the fullstack skills coordinate workspace subagents for multi-repo
implementation. Covers the agent model, orchestration strategy, delegation
protocol, and rationale.

**Last updated**: 2026-09-21

---

## Problem Statement

Multi-repo fullstack work was originally designed around **role-play**:
the main AI agent reads a subagent's instruction file (`planner.md`,
`plan-reviewer.md`, `developer.md`, `code-reviewer.md`, `debugger.md`) and then "becomes" that
agent. This causes three problems:

1. **Context pollution** — The main agent's context window fills with
   implementation details, code diffs, and review findings, crowding out
   the high-level orchestration context.
2. **No true isolation** — A code-reviewer that shares context with the
   developer cannot be truly independent. The same session sees both
   "what was intended" and "what was built," undermining the
   falsification mindset.
3. **Linear execution** — Without proper subagent delegation, work is
   strictly serial even when repos are independent.

The fix: use **native subagent delegation** where the tool supports it
(OpenCode's `task`, Claude Code's Agent tool), with the main AI agent
acting as **orchestrator** — managing flow, confirming decisions,
delegating detail work, and aggregating results.

---

## Agent Model

### Five specialized subagents

```
┌─────────────────────────────────────────────────────────────────────┐
│                        ORCHESTRATOR (main agent)                    │
│  Manages flow, confirms with user, delegates, writes docs from      │
│  subagent output. NEVER writes code or performs reviews directly    │
│  (sole exception: temporary, uncommitted spike changes during       │
│  fullstack-propose deep mode).                                      │
└──────┬──────────────┬──────────────┬──────────────┬──────────────┬──┘
       ▼              ▼              ▼              ▼              ▼
┌─────────────┐┌─────────────┐┌─────────────┐┌─────────────┐┌─────────────┐
│  PLANNER    ││PLAN-REVIEWER││  DEVELOPER  ││CODE-REVIEWER││  DEBUGGER   │
│  read-only  ││  read-only  ││ full access ││  read-only  ││scoped edits │
│             ││             ││             ││             ││             │
│ analysis.md ││plan review  ││ source code ││ review.md   ││ root cause, │
│ plan.md     ││findings     ││ test files  ││  findings   ││  fix spec   │
│             ││             ││             ││             ││             │
│ MUST NOT:   ││ MUST NOT:   ││ MUST NOT:   ││ MUST NOT:   ││ MUST NOT:   │
│ source code ││fix the plan ││  review.md  ││ source code ││ plan.md /   │
│             ││             ││             ││             ││ commits     │
└─────────────┘└─────────────┘└─────────────┘└─────────────┘└─────────────┘
```

| Agent | Permission | Primary output | Boundary |
|-------|-----------|---------------|----------|
| **Planner** | `edit: allow`, `bash: allow` | `analysis.md` and `plan.md`, written directly into the work directory; returns a short summary | Edits only those two files in the work directory; never code, never commits. Reads source code only to verify the contracts it freezes. Used for large items — on small ones the orchestrator, which already holds the context, writes the plan itself. |
| **Plan Reviewer** | `edit: deny`, `bash: allow` | Plan review findings (P0/P1/P2 + verdict) for `review.md` | Never edits files, never rewrites the plan. Audits the written documents against the **original requirements** before implementation starts. |
| **Developer** | `edit: allow`, `bash: allow` | Production code, tests, config (staged — orchestrator commits) | Never touches `review.md` or `progress.md`. Implements and validates per repo or per phase. Used for large items — on small ones the orchestrator writes the code. |
| **Code Reviewer** | `edit: deny`, `bash: allow` | Review findings (P0/P1/P2 + verdict) | Never touches source code. Two modes: per-repo staged, cross-repo. |
| **Debugger** | `edit: allow`, `bash: allow` | Root-cause analysis, fix spec, temporary debug instrumentation | Never commits; never touches `plan.md` or the tracking docs. At most one uncommitted candidate fix left in the tree; Developer implements and ships. |

> **Enforcement note**: the `permission` block in each agent's
> frontmatter is OpenCode-native and is enforced there. Claude Code,
> Cursor, and Copilot ignore these keys — for those tools the read-only
> boundaries (planner, plan-reviewer, code-reviewer) and the debugger's
> no-commit rule are enforced by the agent instructions only.
>
> **Only the `edit` key is declared.** Shell policy is host-owned:
> pi-subagents *rejects* an agent file that carries a `bash` key
> (`permissions.bash is unsupported; pi-subagents leaves bash policy to
> pi-guard`), which would make every generated agent unusable under pi.
> OpenCode's default shell policy applies instead of an explicit
> `bash: allow`, which is the same effective behavior. Sites that need
> shell gating place it in the host (pi-guard), not in the template.
>
> Do NOT add a `tools:` frontmatter key to these files to tighten this:
> the two tool families expect different types for that key (Claude
> Code: comma-separated string; OpenCode: object), and OpenCode
> hard-fails agent loading on a string value.

### The orchestrator's role

The main AI agent writes `progress.md`, `review.md`, and every file
built from reviewer output. The one exception is the Planner, which
writes `analysis.md` and `plan.md` itself and returns only a short
summary: routing a whole plan through the orchestrator meant generating
it twice. Reviewers stay read-only — their independence is the point —
and fetch diffs and documents from disk themselves rather than having
them pasted into briefs.

The orchestrator also handles:
- Gathering external context (Jira, Confluence, Figma, GitHub)
- Presenting the scope and the open questions to the user in one message
  (propose), and the repo / branch / git table before implementing (apply —
  it waits for an answer only when something needs a decision)
- Running the **Plan Review Gate** in `fullstack-propose`: delegating to
  Plan Reviewer, appending findings to `review.md` as
  `## Plan Review — Round <N>`, and routing P0/P1 findings back to Planner
- Branch management across repos
- PR creation (when `github_repos=true`)
- Updating `progress.md`, `review.md`, and `plan.md` §Summary — the only
  place the item's status is written

> **Note**: The legacy Fresh / Reference / Iteration / Follow-up / Resume
> mode router was removed in the explore/propose/apply/archive refactor.
> Routing now lives in the skill boundary itself: `fullstack-propose`
> plans, `fullstack-apply` implements, `fullstack-archive` closes. The
> orchestrator's job within a skill is flow control and delegation — not
> mode selection.

---

## Orchestration Flow

### Full lifecycle (Fresh Mode)

```mermaid
sequenceDiagram
    participant User
    participant Orch as Orchestrator (main agent)
    participant Planner
    participant PR as Plan Reviewer
    participant Dev as Developer
    participant Rev as Code Reviewer
    participant Debugger

    User->>Orch: Implement feature X (+ Jira, Figma links)
    Orch->>Orch: Run check_workspace.py<br/>Announce Workspace contract
    Orch->>Orch: Gather context from linked resources<br/>Read AGENTS.md, fullstack.json
    Orch->>Orch: Read work directory from propose<br/>(analysis.md, plan.md, progress.md, review.md)

    Note over Orch: Step 5 — Create work plan

    alt feat / refactor
        Orch->>Planner: Delegate: analyze requirements
        Planner-->>Orch: Writes analysis.md + plan.md, returns summary
    else fix
        Orch->>Debugger: Delegate: find root cause
        Debugger-->>Orch: Root cause analysis
        Orch->>Planner: Delegate: create fix plan (from debugger's analysis)
        Planner-->>Orch: Writes fix plan, returns summary
    end

    Orch->>Orch: Write analysis.md, plan.md<br/>Write progress.md, review.md header<br/>Run Mermaid Compatibility Gate

    Note over Orch,PR: Plan Review Gate (propose) — round 1 always runs
    loop Again only after a P0, a user decision,<br/>or a changed contract / criterion
        Orch->>PR: Delegate: audit the written documents<br/>against the original requirements
        PR-->>Orch: Coverage matrix + findings + verdict
        Orch->>Orch: Append to review.md<br/>as ## Plan Review — Round N
        alt NEEDS_FIXES
            Orch->>Planner: Delegate: resolve P0/P1<br/>or reject with a written reason
            Planner-->>Orch: Revises sections in place, returns notes
            Orch->>Orch: Write how each finding ended<br/>Re-run affected gates
        else NEEDS_USER_DECISION
            Orch->>User: Ask the open decisions
            User->>Orch: Decisions
        end
    end

    Orch->>User: Show repos, branches, git state, waves
    opt Something needs a decision
        Orch->>User: Ask everything in one prompt
        User->>Orch: Answers
    end

    Note over Orch: Step 4 — Branch management
    Orch->>Orch: Create branches in each affected repo

    Note over Orch: Step 6 — Per-repo implementation
    loop For each repo (in dependency order)
        Orch->>Dev: Delegate: implement changes in repo
        Dev->>Dev: Read repo conventions<br/>Set up environment<br/>Implement changes<br/>Lint → Type-check → Test → Build<br/>Stage changes
        Dev-->>Orch: Summary, test results, commit message
        Orch->>Orch: Write to progress.md

        Orch->>Rev: Delegate: per-repo staged review<br/>(once, after the repo's last phase)
        Rev-->>Orch: Findings (P0/P1/P2) + verdict
        Orch->>Orch: Append to review.md

        alt NEEDS_FIXES (max 2 rounds at low risk, 3 at high)
            Orch->>Dev: Delegate: fix P0/P1 items
            Dev-->>Orch: Fixes applied
            Orch->>Rev: Delegate: re-review
            Rev-->>Orch: Updated findings
        end

        Orch->>Orch: Commit, update progress.md<br/>graphify update if applicable
    end

    Note over Orch: Step 7 — Cross-repo consistency
    Orch->>Rev: Delegate: cross-repo review<br/>(all repo diffs)
    Rev-->>Orch: Cross-repo findings + verdict
    Orch->>Orch: Append to review.md

    alt Cross-repo issues (max 2 rounds)
        Orch->>Dev: Delegate: fix upstream repos
        Dev-->>Orch: Fixes applied
        Orch->>Rev: Delegate: re-check cross-repo
        Rev-->>Orch: Updated findings
    end

    Note over Orch: Step 8 — Create PRs
    Orch->>Orch: Push branches, create PRs via github-pr-create

    Note over Orch: Step 9 — Finalize
    Orch->>Orch: Review completion gate<br/>Four-file consistency gate<br/>Mermaid gate<br/>Rewrite plan.md Summary, push, commit docs
    Orch->>User: Summary of completed work
```

### Per-repo implementation loop (detail)

```mermaid
flowchart TD
    P[propose output: four documents<br/>+ plan review verdict PASS] --> A[Orchestrator: read repo AGENTS.md, README.md<br/>check graphify, check repo agents]
    A --> B[Delegate to developer subagent]
    B --> C{Dev returns}
    C -- "tests pass, staged" --> D[Delegate to code-reviewer subagent<br/>per-repo mode]
    C -- "tests fail" --> B
    D --> E{Code Reviewer verdict}
    E -- PASS --> F[Orchestrator: commit<br/>update progress.md<br/>graphify update]
    E -- NEEDS_FIXES --> G{Only P1s, each fix<br/>proven by tests?}
    G -- yes --> F
    G -- no --> H{Round cap reached?}
    H -- no --> L[Delegate to a fresh developer:<br/>fix P0/P1 only]
    L --> B
    H -- yes --> I[Take it to the user —<br/>a P0 never ships as a risk]
    F --> J{More repos?}
    J -- yes --> A
    J -- no --> K[Cross-repo review]
```

---

## Delegation Protocol

### How to delegate

The orchestrator uses the **tool's native subagent mechanism**. The
SKILL.md instructions are tool-agnostic — the AI agent knows which API
to call:

```
"Delegate to the planner subagent to analyze the requirements."
```

The AI translates this into the appropriate call:
- OpenCode: `task("analyze requirements", subagent_type="planner")`
- Claude Code: Agent tool with `planner` subagent type
- pi (pi-subagents): `subagent({ agent: "planner", task: "..." })` — the
  project agents under `.agents/agents/` are discovered automatically
- Cursor / Copilot: read agent file and role-play (fallback)

**If delegation is impossible** (the tool has no subagent system, or it
rejects the agent files — pi-subagents rejects a frontmatter `bash` key),
do NOT silently self-review: load the agent's file into a fresh-context
child if one is available, and otherwise say plainly that the review is
being done in the author's own context, and record that in `review.md`.
An unlabelled self-review is worse than a labelled one.

### What context to provide

For each delegation, provide the subagent with exactly what it needs —
no more, no less. This keeps subagent context windows small and focused.

| Subagent | Required context | Optional context |
|----------|-----------------|------------------|
| **Planner** | User requirements, workspace AGENTS.md repo table, gathered external context (Jira/Confluence/Figma) | Spike docs, prior work analysis |
| **Plan Reviewer** | The **original requirements** as an artifact of record — `analysis.md` §Original Requirements / §需求原文, one `REQ<n>` id per ask in the user's own words (never the orchestrator's summary), `analysis.md` + `plan.md` as written to disk, workspace AGENTS.md repo table, round number and what changed since the last round | Repo `AGENTS.md`/`README.md`, predecessor work-item contracts, graphify results (graphify is optional; a round records `used / skipped: <reason> / n/a`) |
| **Developer** | Its slice of the plan: the repo's (or phase's) tasks, the Success Criteria they prove, the relevant `analysis.md` sections, the frozen contracts, branch name | Graphify query results, the previous phase's summary |
| **Code Reviewer** | The same slice, the developer's summary and test result, the work-directory path; it runs the diff itself. Round 2+: only the previous round's output with each outcome, the Evidence table, and what changed | Repo conventions, predecessor contracts (successor items) |
| **Debugger** | Error logs, stack traces, reproduction steps, affected repo context | Related bug reports, prior fix attempts |

### What to expect back

Subagents return structured text, not modified files. The orchestrator
writes all output to files. This ensures:

1. **Auditability** — Every file write comes from the orchestrator.
2. **No race conditions** — Subagents don't write concurrently.
3. **Clean rollback** — If a subagent returns bad output, you just
   don't write the file.

| Subagent | Returns |
|----------|---------|
| **Planner** | Problem framing, affected repos, recommended approach, phased plan, acceptance criteria, risks |
| **Plan Reviewer** | Requirements coverage matrix, P0/P1/P2 findings with document/section evidence, verified vs unverified claims, verdict, open decisions that require a human |
| **Developer** | Summary of changes per file, test results, recommended commit message, issues encountered |
| **Code Reviewer** | P0/P1/P2 findings with file/line evidence, verdict, recommendations |
| **Debugger** | What's broken, reproduction steps, root cause with evidence, recommended minimal fix, validation results, tree state (clean, or the single uncommitted candidate fix) |

---

## Context Window Strategy

The orchestration model is designed to keep the main agent's context
window lean. Here's how:

```
┌─────────────────────────────────────────────────────────┐
│  MAIN AGENT CONTEXT WINDOW                               │
│                                                          │
│  ┌───────────────────────────────────────────────────┐  │
│  │ ORCHESTRATION STATE (~20% of window)               │  │
│  │ • Workspace contract (docs_dir, github_repos)     │  │
│  │ • Current step and mode                           │  │
│  │ • Repo dependency order                           │  │
│  │ • Work directory paths                            │  │
│  │ • User preferences and decisions                  │  │
│  │ • Branch names per repo                           │  │
│  └───────────────────────────────────────────────────┘  │
│  ┌───────────────────────────────────────────────────┐  │
│  │ SUBAGENT OUTPUT (~60% of window, transient)        │  │
│  │ • Planner's analysis summary                      │  │
│  │ • Current developer's implementation summary      │  │
│  │ • Current code-reviewer's findings                     │  │
│  │ (replaced per delegation — previous output purged)│  │
│  └───────────────────────────────────────────────────┘  │
│  ┌───────────────────────────────────────────────────┐  │
│  │ COMMUNICATION BUFFER (~20% of window)              │  │
│  │ • User-facing messages and confirmations          │  │
│  │ • progress.md and review.md (current state)       │  │
│  └───────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
          │                    │                    │
          ▼                    ▼                    ▼
   ┌──────────┐        ┌──────────┐        ┌──────────────┐
   │ PLANNER  │        │DEVELOPER │        │CODE-REVIEWER │
   │ context  │        │ context  │        │ context      │
   │ (clean,  │        │ (clean,  │        │ (clean,      │
   │ focused) │        │ focused) │        │ focused)     │
   └──────────┘        └──────────┘        └──────────────┘
```

**Key principle**: Subagent output enters the main context only as a
summary. The orchestrator does NOT read every line of code the developer
wrote or every finding the code-reviewer made — it reads the summary and
writes it to the work tracking files. Deep detail stays in the subagent's
own context window.

---

## Repo-Level Agent Hierarchy

When a repo has its own `.agents/agents/`, those agents take priority
for that repo's internal concerns. The workspace-level agents handle
cross-repo coordination.

### Discovery

Before delegating to a workspace agent for a specific repo, check:

```bash
ls <repo>/.agents/agents/ 2>/dev/null
```

If the repo has specialized agents (e.g., `<repo>/.agents/agents/developer.md`),
delegate to them instead of the workspace agent. Provide the same context —
the repo agent already knows its own conventions.

### Priority

```
workspace/.agents/agents/planner.md   ← cross-repo planning
    │
    │  if <repo>/.agents/agents/planner.md exists:
    │  → use repo's planner for that repo's internal analysis
    │
    ▼
workspace/.agents/agents/plan-reviewer.md ← plan audit (read-only)
    │
    │  if <repo>/.agents/agents/plan-reviewer.md exists:
    │  → use repo's plan-reviewer for that repo's plan sections
    │
    ▼
workspace/.agents/agents/developer.md ← cross-repo implementation
    │
    │  if <repo>/.agents/agents/developer.md exists:
    │  → use repo's developer for that repo's code
    │
    ▼
workspace/.agents/agents/code-reviewer.md  ← cross-repo review
    │
    │  if <repo>/.agents/agents/code-reviewer.md exists:
    │  → use repo's code-reviewer for that repo's changes
    │
    ▼
workspace/.agents/agents/debugger.md  ← cross-repo debugging
    │
    │  if <repo>/.agents/agents/debugger.md exists:
    │  → use repo's debugger for that repo's bugs
    │
    ▼
```

**Repo agents are NOT generated by fullstack-init.** They are maintained
by each repo's team. fullstack-init only generates workspace-level agents.

---

## Parallel Execution

Serial is the default because cross-repo dependencies are the norm. But
the orchestrator can run subagents in parallel when the planner confirms:

- ZERO shared interfaces between the repos
- ZERO data model overlap
- ZERO dependency edges

The planner must document this independence in `plan.md`. When in doubt,
default to serial.

For parallel execution, delegate to multiple developer subagents
simultaneously, then aggregate results. Cross-repo review still runs
after all repos are done.

---

## Migration from Role-Play

### What changed (v10)

| Aspect | Before (role-play) | After (subagent delegation) |
|--------|-------------------|---------------------------|
| **Agent invocation** | "Read the agent file and use it" | "Delegate to the X subagent" |
| **File ownership** | Subagents "write" files (but main agent actually writes) | Subagents return text; orchestrator writes files |
| **Review** | `code-review-staged` skill for per-repo; main agent for cross-repo | Code Reviewer subagent handles BOTH modes |
| **Context isolation** | None — everything in main agent context | Subagents get clean focused context windows |
| **review.md ownership** | Developer appends (contradicted agent definition) | Orchestrator appends code-reviewer's output |
| **Agent file format** | Plain markdown instructions | YAML frontmatter + markdown (tool-discoverable) |
| **Tool integration** | None | Symlinks: `.opencode/agents/`, `.claude/agents/`, etc. |

### Backward compatibility

All existing work tracking documents, branch names, and file structures
are unchanged. The migration affects only HOW agents are invoked — the
output format (analysis.md, plan.md, progress.md, review.md) is identical.
Existing work items continue to work with the new orchestration model.

---

## Requirements Traceability

| Requirement | How it's met |
|-------------|-------------|
| Main agent stays focused on flow | Orchestrator only handles flow control, confirmation, and delegation |
| Subagents do detail work | Planner/Plan Reviewer/Developer/Code Reviewer/Debugger each own one domain |
| Context isolation | Subagents run in separate context windows (when tool supports it) |
| Plan quality before implementation | Plan Reviewer audits the written documents against the original requirements (coverage, contracts, referenced-code existence, testability) |
| Audit trail | All file writes from orchestrator; each delegation produces discrete output |
| Repo-level agent support | Hierarchy with discovery and priority rules |
| Multi-tool compatibility | YAML frontmatter format + symlinks; fallback to role-play when no subagent system |
| Parallel execution when safe | Planner confirms independence; orchestrator can delegate in parallel |

---

## Changelog

### 2026-12-17 — v1.9: reviews sized on production code, no docs-only reviewer

Measured on one large firmware refactor (34 code reviewers over 11 review
rounds): a fixed docs/manifest/compliance slice took 28% of the review
tokens and found almost only repo docs that had not caught up with the
code, and the orchestrator reviewed after every task, even at 1.2k lines.

- `review_size.py` sizes a staged diff on production lines (moves detected;
  tests, docs, lock files left out) and prints the reviewer count (1 up to
  about 800 lines, 2 up to about 6000, 3 beyond) and the lines per module
- A split review slices production modules only; each module's tests and
  the repo docs describing it go to its reviewer, and no reviewer owns
  docs alone
- Phases are reviewed together; a boundary gets its own review only for a
  high-risk phase others build on, or when `OVER_CAP` (about 9000 lines)
  would be crossed
- Repo docs describe the design as it stands; phase and task status stays
  in `progress.md`. The orchestrator brings repo docs up to the diff before
  each review, and a reviewer treats a stale one as P1

### 2026-12-16 — v1.8: fixes from a day of real use

- A reviewer may not lower a severity because the existing code has the same
  defect; an effect that can happen twice is P0 when the trigger is realistic
- Express recommends a fresh session once the record is written, when the
  session already holds a long investigation
- Changes outside the repos are undone or recorded
- `plan_lint` fails a finished item whose Evidence table has an open row
- Propose opens its question message by saying where it is

### 2026-12-16 — v1.7: high risk no longer means one review per phase

- A repo gets one code review at any risk. Only when its whole change passes
  about 800 changed production lines is a high-risk phase that others build
  on reviewed before them
- Apply stops once to recommend a fresh session when the current one
  already holds the planning
- `progress.md` has one entry per commit, and a re-review's check of settled
  findings stays out of `review.md`

### 2026-12-15 — v1.6: size and risk are judged separately

- **Who writes follows size, how deep reviews go follows risk.** One
  switch (lean / full) decided both, so a handful of files with one new
  contract paid for a planner, developers, and three-round loops. Small
  items (at most 2 repos, about 15 production files) are written by the
  orchestrator at any risk
- **One code review per repo**, after its last phase, instead of one per
  phase; a high-risk phase (a frozen contract, a data migration, auth)
  keeps its own, and a very large diff is split among parallel reviewers
- **A review round is closed by outcomes**: every P0/P1 ends in `Fixed`,
  `Rejected`, or (P1 only) `Risk` on its own line. A second plan-review
  round runs only after a P0, a user decision, or a changed contract or
  criterion
- **The status has one home**, `plan.md` §Summary. The `review.md` status
  overview and final verdict, the Document Sync and Repo Skills lines, and
  the open-task lists in `progress.md` are gone, with the `plan_lint`
  checks that policed them. `--code-map` compares the Code Map with git
  instead
- Reviewers return what is recorded above a `---` and everything else
  (P2 notes, verified and unverified claims) below it, so the file every
  later agent reads stays short
- The background and the measurements are in
  [LIGHTWEIGHT-ROADMAP](LIGHTWEIGHT-ROADMAP.md), Round 6

### 2026-10-12 — v1.5: the sync guard covers what it declares, and says so

- **Four undeclared duplicates brought under the guard.**
  `check_workspace.py` (4 copies), `repo_manager.py` (2),
  `review-formats.md` (2) and `document-templates.md` (2) were
  byte-identical across skills with no `SyncSpec` declaring them, so
  editing one left the others stale with nothing to notice. They now have
  canonical copies under `shared/workspace/`, `shared/git/` and
  `shared/plan/`; `--check` covers 28 bundled copies, up from 18
- **A new guard treats duplication itself as the signal.** The drift check
  only ever guarded what `specs()` declared, so an undeclared copy passed
  it forever — which is exactly how the fourth `check_workspace.py`
  arrived: a new skill was created by copying an existing one.
  `test_no_undeclared_duplicates` now fails on any cross-skill
  byte-identical pair whose file name no `SyncSpec` declares
- **`plan_lint.py` carries 11 checks**, not the 7 listed in the v1.3 entry
  below — that entry is the v1.3 snapshot and is left as written. The four
  added since: the `REQ` coverage matrix (`analysis.md` §需求原文 against
  every round's matrix, in both directions), finding discipline (a round
  listing more than five P2s, or carrying more P0/P1 than its
  predecessor, is a warning), the `plan.md` §摘要 / §Summary section, and
  dangling task references in `plan.md`'s prose. The `plan_lint.py` module
  docstring is the authority

### 2026-09-21 — v1.4: Agent templates load under pi too

- Removed `bash: allow` from all five agent templates: pi-subagents
  rejects an agent file carrying a `bash` permission key (`permissions.bash
  is unsupported`), which silently made every generated agent unusable in
  pi — the *worst* failure mode, because the skill still instructs
  delegation. Shell policy belongs to the host (pi-guard); OpenCode's
  default applies where the key used to. Only `edit` is declared
- Documented the pi call shape and a **labelled fallback** for delegation:
  when no subagent system can load the agent, say so and record it in
  `review.md` rather than self-reviewing while appearing independent
- Regression guard: a test asserts no agent template declares a `bash`
  permission key

### 2026-09-21 — v1.3: `code-reviewer`, a consistency gate, and one record shape

- **`reviewer` → `code-reviewer`**: with both a plan reviewer and a code
  reviewer in the family, `reviewer` claimed a generality it never had
  (it audits diffs). Roles are now named by the artifact they consume:
  `planner` → `plan-reviewer` → `developer` → `code-reviewer`, plus
  `debugger`. `install_agents` now **prunes** agents a later release no
  longer generates (manifest + legacy name list), so a renamed role
  cannot linger as a second, stale agent that delegation still resolves
- **One record shape in `review.md`**: a canonical section order and
  artifact-prefixed headings — `## 方案审查 — 第 N 轮` (plan) vs
  `## 代码审查 — <repo> — 第 N 轮` (code), with round numbers per prefix.
  Both stages share one file: it is the item's single falsification
  record, and the four-file invariant survives archiving
- **`plan_lint.py`** (shared asset, bundled into propose + apply): a
  deterministic consistency gate. Checks Success Criteria ↔ Evidence
  rows in both directions, plan-review closure (an unverified
  `NEEDS_FIXES` revision is a failure), `1..N` round numbering, task ids
  cited in `review.md`, unresolved `待确认`/`TBD` markers, the `plan.md`
  Code Map (present, non-empty, and every row names exactly one
  repo-relative file — a glob, a directory, a placeholder or a merged
  cell is a row no lookup can hit), and the newest code-review round's
  `**文档同步**` attestation: a paragraph naming all four documents, each
  followed by a clause. It also serves `--find <path-or-symbol>`: the
  reverse lookup that resolves a file or function to the work item that
  owns it, exiting 0 only on `STATUS=OWNER` so that "something matched"
  can never be read as "the owner is known". Shape gates (Mermaid, DAG)
  could not catch any of these; three real defects slipped
  through a live work item without it
- **Reconciliation rules**: a revision that adds/renames/removes a
  Success Criterion must sync the Evidence table in the same edit; any
  round must add a dated `progress.md` entry, merge the paths it actually
  touched into the Code Map (the table is the item's whole ownership, not
  one round's diff), and state the outcome for all four
  documents — including whether `analysis.md`'s structure and flow still
  describe the code. Written into propose
  Step 4.5, apply Step 7, and both document templates
- The author's own pre-check is now a registered section
  (`## 设计复核（可选，作者自审，非门禁）`) instead of an improvised one —
  recorded, explicitly non-authoritative, and ignored by the exit criteria

### 2026-09-21 — v1.2: Independent plan review before implementation

- New agent template `plan-reviewer.md` (`edit: deny`): audits the written
  `analysis.md` / `plan.md` against the **original requirements** before any
  code exists — requirements coverage matrix, frozen-contract completeness,
  existence of referenced code, testability of Success Criteria, and
  dependency *semantics* (the DAG gate only checks shape)
- `fullstack-propose` gains the mandatory **Plan Review Gate** (Step 4.5):
  every work item is reviewed; the revision loop scales with complexity
  (1 pass for single-repo work, up to 2 revision rounds for multi-repo /
  contract-freezing / deep-mode work)
- Plan-review verdict vocabulary: `PASS` | `PASS_WITH_RISKS` |
  `NEEDS_FIXES` | `NEEDS_USER_DECISION` — `FAIL` / `BLOCKED` are
  code-review verdicts and do not apply to a plan
- Convergence rules: round 2+ verifies only the previous findings and the
  content changed to resolve them; a planner rejection must be written down
  (`Rejected: <reason>`); oscillation stops the loop; a plan may never be
  weakened (criterion deleted, contract widened to `TBD`, requirement
  dropped) to reach `PASS`
- Explicit **exit criteria** for "implementable" — the checklist a plan must
  satisfy before `fullstack-apply` may start
- Why a separate agent rather than a `plan-reviewer` mode: routing lives in the
  skill boundary (`propose` → Plan Reviewer, `apply` → Code Reviewer), not in
  mode switches — the same principle that removed the legacy mode router
- Why NOT a separate skill: a review whose outcome is "revise the plan"
  cannot close its own loop, and it would compete with propose for the same
  trigger phrases. The gate is re-entrant instead — pointing at an existing
  plan and asking for a review re-runs the gate alone (round N+1, scoped to
  what changed since the last round)

### 2026-08-28 — v1.1: Align agent templates with the single-writer model

- `developer.md`: no longer commits or edits `progress.md` — stages
  changes and returns a summary + recommended commit message; the
  orchestrator commits and writes the tracking documents
- `debugger.md`: scoped-edit role — may add temporary debug
  instrumentation and leave at most one uncommitted candidate fix;
  never commits, never touches the tracking docs; the fix itself is
  routed to Developer for formalization and review
- developer / debugger identity: "only agent that writes production
  code" reworded to the real invariant — the only agent whose changes
  are committed and shipped
- debugger trigger upgraded from a work-type label to a condition:
  propose fix items always, plus apply escalation for non-obvious
  failures (misleading symptoms, suspected cross-repo boundary, or a
  failed developer fix round)
- planner / code-reviewer / debugger descriptions: "writes X.md" replaced
  with "returns content for the orchestrator to write"
- `planner.md`: source-code boundary relaxed to "read only to verify
  frozen contracts"
- Synced agent model table and diagram; documented permission-
  enforcement scope per tool (and why a `tools:` frontmatter key must
  not be added)

### 2026-07-28 — v1: Initial orchestration design

- Defined four-subagent model with clear boundaries and ownership
- Designed serial-per-repo orchestration flow with sequence and flowchart diagrams
- Established delegation protocol: what to provide, what to expect back
- Documented context window strategy for the orchestrator
- Added repo-level agent hierarchy and discovery mechanism
- Specified parallel execution exception rules
- Migration guide from role-play to subagent delegation
