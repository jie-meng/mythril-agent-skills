# Follow-up Edits and Resuming

Round 0 is not necessarily the end. Manual testing, pasted error logs,
code review feedback, QA pushback, edge cases, or new tiny requirements
all produce follow-up edits to the same work item.

When the user gives any feedback / fix / log on the same work item
(before it is archived), run the same loop on the existing work
directory:

1. Read what the fix needs, not everything: `plan.md` (Summary, Success
   Criteria, Code Map), the `review.md` Evidence table, the latest
   `progress.md` entry, and the `analysis.md` sections the fix touches. When
   the user points at code instead of at this work directory, confirm the
   item owns that code before touching it: `plan_lint.py --find <path-or-symbol>`
   answers from the Code Map. If some other item owns it — or an archived
   one does — say so and route the change there; never fix code against the
   wrong spec, and never reopen an archived directory. An owner whose
   directory holds a single `record.md` is an express item: its follow-ups
   run in `fullstack-express`.
2. Determine which repos/files are affected. If the reported problem is
   a failure whose cause is not obvious (misleading symptoms, suspected
   cross-repo boundary, no identifiable introducing change), delegate
   to the **debugger** subagent for root-cause analysis first and fold
   its findings into the briefs. Obvious, change-caused failures go
   straight into the loop.
3. Judge the **fix** by the size and risk tables of `SKILL.md`, not the
   item:
   - **One repo, no frozen contract touched** (the common case — a pasted
     log, a manual-test finding, a small tweak) → small and low risk: you
     edit the code yourself, pass the check gate
     (`references/check-gate.md` section 3), then one independent
     code-reviewer pass, at most one confirmation.
   - **Several repos, or a frozen contract changes** → re-run
     `compute_waves.py` on the work dir (it layers every repo in the
     table; run only the affected repos, in that wave order), run
     `SKILL.md` Step 4 at the fix's own size and risk, then the cross-repo
     review.

   **A follow-up never re-runs the plan review.** The code review of the
   fix is the check. When the user adds a requirement mid-implementation
   (a product rule, a window, a copy change) that stays inside the item's
   repos and contracts, append it as the next `REQ<n>` verbatim in
   `analysis.md` §Original Requirements (`— Source: follow-up <date>`),
   add its `SC<n>` criterion, its `T<n>` tasks, and its Evidence row, and
   run the loop above. Quote the new requirement and criterion in the
   code-reviewer's brief; the round's review section then carries a
   `### Requirements Coverage` row for it (`review-formats.<lang>.md`) —
   that row is the requirement's coverage record, since no plan review
   will see it. Only a new goal, a new repo,
   or a changed frozen contract that the user wants planned first goes
   back to `fullstack-propose` — as a `-vN` successor or a separate item,
   never as plan-review round N+1 on this one.
4. Update the documents this round invalidated, in the same pass as the
   code — and only those:

   | What the round changed | What must change |
   |---|---|
   | any code edit | `progress.md` — new dated entry |
   | structure or flow: a responsibility moved between modules or layers, a call order changed, a component appeared or vanished, a frozen contract altered | `analysis.md` — rewrite the affected *Current State / Target Architecture / User Flow / Cross-Repo Impact* section and its diagram. These sections describe structure, so a structural fix makes them false; do not append a correction under a body that still says the opposite |
   | behavior a Success Criterion covers | `plan.md` criterion + its `review.md` Evidence row |
   | scope genuinely changed | `plan.md` Success Criteria, with user awareness |
   | files the Code Map does not list | `plan.md` Code Map — the `UNMAPPED:` lines of `plan_lint.py --code-map <repo> <work-dir>`, before the review |
   | the item's position (reopened, done again, something left for the user) | `plan.md` §Summary |
   | every round | `review.md` — a compact code-review round: scope, findings, verdict — and the Evidence rows it changed |

   Do not rewrite sections that are still true.

5. Re-run the Mermaid gate if a diagram changed, then `plan_lint.py` — it
   fails on a broken chain (a criterion with no Evidence row) and warns
   when the Summary's status fell behind; fix both.

A small fix gets a small loop, never a skipped one: every code-touching
round gets a progress entry and an independent code review — nothing more.

**After the user archives the item** (via `fullstack-archive`), any new
request on the same scope creates a NEW work item — never reopen an
archived directory. If the new work continues the archived one, plan a
`<name>-vN` successor via `fullstack-propose`.

## Resuming Previous Work

When the user references an existing work directory:

1. Read `plan.md` and `analysis.md`: the Summary's status line says where
   the item stands, the unticked tasks what is left. The latest
   `progress.md` entry and `review.md` round say what was in flight.
2. Verify the branches still exist, and check the open tasks against what
   they already have committed or staged.
3. Run the Step 2 git preflight per repo with `--target <branch>`: a repo
   already on its branch (`ON_TARGET=true`) needs no checkout and no
   question; any other issue → the Step 2 git questions, then Step 3. Run
   the docs repo preflight too.
4. Re-enter at the first unfinished task. Waves still apply on resume:
   recompute waves with `compute_waves.py` and resume per wave — a
   partially completed wave reruns only its unfinished repos.
5. If the `Workspace:` line is not in the transcript, re-run
   `check_workspace.py` once and re-announce it.
