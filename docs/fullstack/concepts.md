# Fullstack Skills — Concepts

This guide explains the core ideas behind the fullstack skill family and
how they fit together. For practical usage, see [Overview](overview.md) and
[Workflows](workflows.md).

---

## Philosophy

```text
directory-location-as-state — the path tells you the lifecycle stage
one work directory, one lifecycle — spike results survive into implementation
four documents, one causal chain — analysis → plan → progress → review
archive is a move, not a field — done means moved into archive/
decision records, not specs — documents capture why, not SHALL-contracts
```

Why these matter: text fields drift (we measured: a `Status` field was
filled in 7% of real work items and contradicted `progress.md` 38% of the
time). Directory moves cannot drift. One `mv` is the entire lifecycle
transition.

---

## The work directory

Every work item lives in its own directory under the docs repo's
`changes/` container, grouped by type:

```text
<docs-dir>/changes/feat/<work-name>/
├── analysis.md    # technical thinking — why and how (spike findings too)
├── plan.md        # Summary (current status), repos, tasks, Success Criteria
├── progress.md    # what happened, when (dated log)
└── review.md      # Evidence table, review findings and how each ended
```

**The four-file invariant**: all four documents are created by propose and
maintained through apply. `analysis.md` is the foundation — it captures
*why* decisions were made. The chain is causal:

```text
analysis.md ──► plan.md ──► progress.md ──► review.md
   (why)          (what)        (history)      (quality)
```

A change to an upstream document propagates to the downstream ones. A
review finding that changes architecture updates `analysis.md`, which
updates `plan.md`, which updates `progress.md`.

### The spike lives inside analysis.md

The old workflow had a separate `spike/` directory that was **rewritten**
into the implementation directory later — measured as 0 lines shared
between spike and implementation analysis across five real pairs. The new
model keeps spike results in the same file they will be implemented from:

1. `analysis.md` starts with `Objective / Hypothesis / Unknowns / Success Criteria`
2. experiments run, findings are appended
3. `Design Options / Target Architecture` are appended to the **same file**
4. the verdict lands in `plan.md`

One directory, one document, no rewrite.

### Success Criteria — the agreement before code

`plan.md` carries a `## Success Criteria` checklist. This is the contract
between what was planned and what "done" means. It is the single most
effective mechanism in the family — spikes that used it had a filled
Evidence table in 79% of cases.

`review.md` carries the matching **Evidence table**: each criterion is
checked against concrete evidence (test results, PR links, screenshots).

### The plan review gate — falsify the plan while it is still cheap

Success Criteria only pay off if they are actually testable, and a plan
only pays off if it is actually buildable. Both are checked **before** any
code exists, by an independent `plan-reviewer` subagent in propose
(Step 4.5).

| Gate | Checks | Cannot see |
|------|--------|-----------|
| Mermaid lint | Diagrams parse | Anything else |
| Dependency DAG | The repositories table's *shape* (no cycles, no unknown deps) | Whether an edge is *real* |
| **Plan review** | Requirements coverage, contract completeness, referenced-code existence, testability, dependency semantics | Whether the code, once written, is correct — that is apply's `code-reviewer` |

Shape gates passing does not mean the plan is right. The review is
independent rather than a self-check because whoever wrote the plan
carries its assumptions; a self-review re-runs them. Findings land in `review.md` as `## Plan Review — Round <N>`,
so the file holds the whole falsification history of the item.

The gate is a **step inside propose, not a separate skill**: a review whose
outcome is "now revise the plan" cannot close its own loop, and it would
compete with propose for the same trigger phrases. It is re-entrant,
though — pointing at an existing plan and asking for a review re-runs the
gate alone (round N+1, scoped to what changed since the last round).

A plan may be handed to apply only when every criterion in propose's
exit-criteria checklist holds — no open P0, an outcome on every P1 (fixed,
rejected with a reason, or kept as a risk), every requirement mapped to a
criterion and a task, every frozen contract complete, every "existing" path
verified to exist, and no unanswered `NEEDS_USER_DECISION`.

### Size and risk — judged separately

A planned item's tier has two parts, because they answer different
questions:

| Part | Values | Decides |
|------|--------|---------|
| **Size** | small (at most 2 repos and about 15 production files) / large | Who writes: the main agent, which already holds the context, or the planner and developer subagents |
| **Risk** | low / high (a cross-repo contract, persisted data or a migration, an external API, auth or security, an architectural refactor, a spike) | How many review rounds may run and, in a repo too large for one review, which phase is reviewed first |

They used to be one switch: any contract or second repo meant the full
multi-agent process, even for a handful of files. Nothing is skipped in
either direction — every item keeps its independent plan review, one
independent code review per repo, and every gate. The conditions live in
`fullstack-propose`'s and `fullstack-apply`'s `SKILL.md`.

### One place for the status

The item's current status is one line: `**Status**` in `plan.md` §Summary.
`progress.md` says what happened and when, `review.md` what was checked and
how each finding ended; neither repeats the status. Copies of it drifted —
the same reason there is no lifecycle field.

### Two layers of checking, and why both exist

Reviews and scripts fail differently. A reviewer reads meaning and can be
wrong; a script reads structure and is deterministic but blind. The family
uses both:

| Layer | Cost | Catches | Misses |
|-------|------|---------|--------|
| Independent review (`plan-reviewer`, `code-reviewer`) | model tokens, per round | Inventions, missing contracts, untestable criteria, dropped requirements | Anything it does not think to open |
| `plan_lint.py` | free, instant, deterministic | Errors (block): Success Criteria ↔ Evidence drift, an unclosed review round, broken round numbering, dead task references, a missing Code Map. Warnings (fix, do not block): a Summary status left behind, unresolved `TBD` markers, more than five P2s in a round | Everything semantic |

`plan_lint.py` exists because the review layer alone demonstrably leaked:
a real work item ended a round in `NEEDS_FIXES`, applied the revisions,
self-attested the result, and left a stale Evidence table — while every
prose gate in the skill read as satisfied. Rules that are only prose are
satisfied by narration; rules with a `STATUS=` line are not.

### One record, two stages

`review.md` is the item's single falsification record and it runs the
whole lifecycle — plan stage and code stage — under one shape:

```text
## 证据核验                       # Success Criteria → proof
## 方案审查 — 第 N 轮              # propose (plan stage)
## 代码审查 — <repo> — 第 N 轮     # apply (code stage)
## 跨仓库一致性审查                 # apply (multi-repo)
```

Headings carry the artifact prefix so the two round series never collide;
both stages share one file because it is the same work item's history, and
because archiving moves one directory.

---

## The changes/ container

`changes/` is the only convention-managed directory in the docs repo.
Everything under it is lifecycle-controlled; everything outside it
(`docs/`, `changelog/`, your own knowledge dirs) is untouched by the
skills.

```text
changes/
├── feat/<work-name>/            # active
├── refactor/<work-name>/
├── fix/<work-name>/
└── archive/YYYY-MM-DD-<type>-<work-name>/   # completed
```

### Why a container

Before the container existed, `feat/`, `fix/`, `refactor/` sat at the top
level next to knowledge directories, and convention vs user content was
indistinguishable at a glance. A single `changes/` container makes the
line explicit: **inside `changes/` is lifecycle-controlled, outside is
yours.**

### Why the type stays in the path

`feat/`, `refactor/`, `fix/` remain separate because they carry real
semantic weight: the `analysis.md` template differs between a fix
(Debugger returns root-cause analysis) and a feat (Planner returns design
options). They are not cosmetic categories.

---

## Archive

### What archive means

Archiving a work item is **one directory move**:

```text
changes/feat/<work-name>/  →  changes/archive/YYYY-MM-DD-<type>-<work-name>/
```

That move is the entire state transition. There is no Status field to
update, no eight spelling variants to reconcile. A directory under
`changes/` is active. A directory under `changes/archive/` is done.

### Naming rules

```text
YYYY-MM-DD-<type>-<work-name>/
│           │
│           └── feat | fix | refactor | spike (legacy only)
└────────────── date of archiving (or last-active day for migrations)
```

- The date is the **archive day** when archived by `fullstack-archive`;
  migrations use the **last active day** (progress.md update or last git
  commit) to preserve the historical timestamp.
- The type prefix is **mandatory**: `feat/<name>` and `fix/<name>` may
  share a name, so date + name alone can collide.
- Idempotence: if the source name already starts with `YYYY-MM-DD-`
  (a migration leftover), the date is not stacked — only the type prefix
  is added.
- On collision (target already exists), archiving **fails hard** rather
  than overwriting.

### Why archive matters

An unbounded append-only `feat/` makes "abandoned" and "finished-and-
left-alone" indistinguishable. Archive restores the distinction: stale
directories inside `changes/` are abandoned; anything in `changes/archive/`
is intentionally closed. It also gives the docs repo a natural release
timeline — read `changes/archive/` in date order and you see what shipped.

---

## Work types

| Type | Meaning | analysis.md author | Branch prefix |
|---|---|---|---|
| `feat` | New capability | Planner | `feat/` |
| `refactor` | Restructure without behavior change | Planner | `refactor/` |
| `fix` | Bug resolution | Debugger | `fix/` |

The work type is determined at propose time and recorded in the directory
path, branch names, and `plan.md`. It never changes mid-lifecycle.

---

## Successors (`-vN`)

When a closed work item needs further work, a **new** work directory is
created rather than reopening the closed one:

```text
changes/feat/dark-mode-v2/          # successor
changes/archive/…-dark-mode/        # predecessor (already archived)
```

The successor links back to the predecessor via:

- `**Source**` / predecessor reference in `analysis.md` — always written
- optionally, a `## Successors` table appended to the predecessor's
  `progress.md` **before** it was archived — only possible when the
  successor is already known while the predecessor is still active;
  since successors are normally planned after archiving, this back-link
  is best-effort and often absent (discovery relies on directory
  location and the `-vN` naming convention instead)

Archived items are never reopened. `-vN` chains can grow; that is
expected — each directory is a complete, self-contained record.

---

## What documents are not

The four documents are **decision records**, not behavior specifications.
They answer *why* a decision was made, *what* was planned, *what happened*,
and *how it was reviewed. They do **not** use SHALL/MUST requirement
grammar, delta specs, or a main spec to merge into. If you need a
behavior contract that lives beyond a work item, write it in your own
`docs/` knowledge directories — the skills won't touch them.

---

## Glossary

| Term | Meaning |
|---|---|
| Work item | One logical change: a feat, fix, or refactor |
| Work directory | `changes/<type>/<work-name>/` — the item's four documents |
| `changes/` | The lifecycle container in the docs repo |
| Archive | Moving a work directory into `changes/archive/` with a date+type prefix |
| Success Criteria | The pre-agreed, testable checklist in `plan.md` |
| Plan Review | `review.md` sections written by propose before code exists — `## Plan Review — Round <N>` |
| Exit criteria | The checklist a plan must satisfy before apply may start |
| Evidence table | The review.md table mapping each criterion to concrete proof |
| Spike (deep mode) | propose's optional validation path; lives in `analysis.md` |
| Successor | A new work directory (`-vN`) that continues an archived predecessor |

---

## Where to go next

- Not sure which skill to use? [Workflows](workflows.md).
- Want the one-screen version? [Overview](overview.md).
- How do subagents do the work? [Agent Orchestration](AGENT-ORCHESTRATION.md).
