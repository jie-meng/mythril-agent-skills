# Fullstack Skills — Workflows

This guide covers when to use each fullstack skill and how they hand off
to each other. For the mental model, see [Overview](overview.md). For the
deep design, see [Concepts](concepts.md).

---

## Workflow at a glance

```mermaid
flowchart TD
    A[User request] --> B{Understand code /<br/>investigate?}
    B -- Yes --> E[fullstack-explore]
    E --> C
    B -- No --> C
    C{Plan a work item?}
    C -- Yes --> P[fullstack-propose]
    P --> P2{Has unknowns<br/>need validation?}
    P2 -- Yes --> P3[deep mode / spike<br/>lives in analysis.md]
    P2 -- No --> P4[standard mode]
    P3 --> P5[four docs ready]
    P4 --> P5
    P5 --> P6[plan review<br/>by an independent subagent]
    P6 --> P7{verdict?}
    P7 -- "NEEDS_FIXES" --> P8[fix the P0/P1s,<br/>write how each ended]
    P8 -- "P0, or a contract / criterion changed" --> P6
    P8 -- "otherwise" --> I
    P7 -- "NEEDS_USER_DECISION" --> P9[user decides]
    P9 --> P6
    P7 -- "PASS / PASS_WITH_RISKS" --> I{User approves<br/>implementation?}
    I -- Yes --> A2[fullstack-apply]
    A2 --> A3{Done / shipped?}
    A3 -- Yes --> AR[fullstack-archive]
    AR --> Z[work item in changes/archive/]
    C -- No --> D{Existing docs repo<br/>needs migration?}
    D -- Yes --> M[fullstack-docs-migration]
```

## Skill handoffs

```mermaid
sequenceDiagram
    participant User
    participant Explore as fullstack-explore
    participant Propose as fullstack-propose
    participant PR as Plan Reviewer
    participant Apply as fullstack-apply
    participant Archive as fullstack-archive

    User->>Explore: Understand this codebase
    Explore-->>User: Answers + optional draft analysis
    User->>Propose: Plan this feature
    Propose-->>User: Repos, name, tier + open questions<br/>(one message)
    User->>Propose: Confirmed, with answers
    Propose->>Propose: Write four docs in changes/feat/<name>/
    Propose->>PR: Delegate: audit the documents<br/>against the original requirements
    PR-->>Propose: Coverage matrix + findings + verdict
    Propose-->>User: Plan ready
    User->>Apply: Implement the plan
    Apply->>Apply: Implement per repo, review, PRs
    Apply-->>User: Done, shipped
    User->>Archive: Archive it
    Archive->>Archive: mv to changes/archive/YYYY-MM-DD-feat-<name>/
```

---

## Explore — understand before planning

**Use when** the user wants to understand code, investigate a problem, or
think through an idea — architecture questions, locating implementations,
cross-repo flow understanding, tech stack comparisons.

- Read-only. Never writes code, never creates branches, never commits.
- Uses graphify knowledge graphs first, source code as ground truth.
- Optionally produces a draft `analysis.md` **if the user asks** — that's
  capturing thinking, not implementing.

## Propose — plan a work item

**Use when** the user wants to plan a feature, fix, or refactor before
implementing — including validating unknowns first.

- Stops once before planning: one message with the repos, work name, and
  tier, plus the open questions whose answers change the plan.
- Creates `changes/<type>/<work-name>/` with the four documents —
  `plan.md` opens with a 30-second `## 摘要` / `## Summary`, the only place
  the item's status is written; `review.md` holds the Evidence table and
  its append-only rounds.
- **Size decides who writes, risk decides how deep the reviews go** — see
  [Concepts](concepts.md#size-and-risk--judged-separately).
- **Standard mode**: requirements are clear; write the plan directly.
- **Deep mode (spike)**: unknowns exist; run experiments first, recording
  them in `analysis.md`, then complete the plan from the findings.
- **Plan review gate**: every plan is audited by an independent
  `plan-reviewer` subagent before it is reported ready — against the
  original requirements, not against itself. Round 1 always runs. Another
  round runs only after a P0, after the user answered an open decision, or
  when a fix changed a contract, a criterion, or the repo list (at most 2
  rounds at low risk, 3 at high). Every P0/P1 records how it ended in
  `review.md`.
- **Re-review on demand**: point at an existing plan and ask for it to be
  reviewed ("审一下方案") and propose re-runs the gate alone — round N+1,
  scoped to what changed since the last round, no replanning.
- **Planning boundary**: propose plans only. Even if the request says
  "and implement it", propose stops after the documents are ready and
  waits for a new request. No project code is edited.

## Apply — implement a planned work item

**Use when** the user wants to implement, continue, or finish a proposed
feature, fix, or refactor.

- Input is the propose-produced work directory. No planning happens here.
- Checks repos, branches, and git state first, and starts without asking
  when nothing needs a decision.
- Implements repo by repo in dependency order. The main agent writes a
  small item's code itself; a large item goes to developer subagents,
  independent repos in parallel.
- One independent code review per repo, after all its work is staged; only
  in a repo too large for one review does a high-risk phase get its own
  first. Multi-repo items end with one cross-repo
  review.
- Opens PRs when the workspace has GitHub repos.
- Iterations (user feedback, bug reports on the same item) are recorded
  in the same work directory's `progress.md` and `review.md` — there is
  no separate "mode". A follow-up never re-runs the plan review; a
  requirement added mid-implementation is appended as the next `REQ` and
  covered by the code review.
- Lightweight changes (in one repo or several) do not come here — see Express below.

## Express — a lightweight change with one record

**Use when** a bug's root cause is established, or a small feature or
refactor is specified — light enough for one review, no contract / schema
change, no active owner. The number of repos does not matter: each repo
gets its own git steps and PR on the same branch name.

- One confirmation, then: `record.md` (requirements, root cause or current
  state, approach with a mermaid diagram, Success Criteria, Code Map) →
  **plan review stop** (default: the record's local file path is shown and
  code waits for approval; the user may choose to go straight through) →
  branch and implement → one independent code review → commit / PR →
  Verification and Change Log finished in the record.
- The item stays active as **pending acceptance**. Feedback during the
  user's testing runs the same loop on the same record.
- Never archives itself: the user accepts, then Archive moves it.
- The confirmation also asks: keep a record (recommended) or fix without
  one. A traceless fix creates no work item — the commit message is the
  record, and it is done once committed.
- Open decisions always stop the run and are asked — at the confirmation,
  while writing the record, or while implementing — in every mode.
- Where to commit comes from `express_commit_target` in `fullstack.json`:
  a feature branch + PR, or straight to the repo's default branch
  (trunk-based). It is asked only while that key is not set.
- Before any git change, `git_preflight.py` reads the real default branch,
  uncommitted files, and whether the user is off the default branch; each
  of those is asked, never decided. The docs repo is pulled before
  writing and only the item's own paths are committed.
- Escalates to Propose when a condition breaks; propose folds `record.md`
  into the four documents in the same directory.

## Archive — close a completed work item

**Use when** the user says a feature, fix, or refactor is done, shipped,
merged, or finished.

- Moves `changes/<type>/<work-name>/` to
  `changes/archive/YYYY-MM-DD-<type>-<work-name>/`.
- Recognizes the kind by its files (`record_lint.py --kind`): a planned
  item is gated on its four documents, an express item on its
  `record.md` **and the user's acceptance**.
- Does not reopen archived items. Further work on the same scope is a new
  `-vN` directory via propose.

## Docs migration — reorganize a legacy docs repo

**Use when** the user points at an existing docs repo with the old
structure (top-level `feat/fix/refactor/spike`, Status fields, no archive)
and wants it reorganized. The user only needs to provide the docs repo
path.

---

## When to use what

| Situation | Skill |
|---|---|
| "How does X work?" / "Where is X implemented?" | Explore |
| "Plan a feature" / "We should add X" | Propose |
| "Plan is ready" / "the plan looks vague" | Propose (plan review gate) |
| "Review this plan" / "re-review the plan" / "审一下方案" | Propose (review-only re-entry) |
| "This needs validation first" / "I'm not sure X is feasible" | Propose (deep mode) |
| "Implement it" / "Continue the work" | Apply |
| A root-caused bug, a small feature or refactor, in one repo or several — "直接修" / "走快速流程" / "just fix it" | Express |
| Feedback on an express item under acceptance / "验收通过" | Express |
| "It's done" / "Ship it" / "Merged" / "验收通过，归档" | Archive |
| "Reorganize this old docs repo" | Docs migration |
| "Set up a new workspace" | Init (see repo README) |

## Next Steps

- Want the deep design? [Concepts](concepts.md).
- Want the one-screen version? [Overview](overview.md).
