# Plan Review — running another round

Read this when Step 4.5's **Depth** rule asks for another round. A plan
whose first round passes, or whose P1s are closed by their outcomes, never
needs this file. "The planner" below means whoever writes the plan: the
planner subagent on a large item, you on a small one. The non-negotiables in
`SKILL.md` Step 4.5 bind every round and are not repeated here.

## The brief — minimal, fresh, changes only

Dispatch a **fresh agent**; never continue the previous reviewer's session
— a context that grows every round is what makes repeats slow. Its brief
holds only:

1. the latest round's complete output, with the outcome of each finding;
2. the Evidence table;
3. this round's change list — what was revised and where;
4. the diff or the revised sections awaiting verification;
5. **where the changed names are still used** — `grep -n` across
   `analysis.md` and `plan.md` for every id, field, endpoint, task, or
   criterion the revision renamed, removed, or redefined, with each hit's
   line. This is how a reviewer that does not re-read untouched sections
   still catches a revision that contradicts one.

No full re-read of the documents or of earlier rounds: history lives in
`review.md` and git, fetched on demand. When no agent can be spawned, the
fallback in Step 4.5 applies.

## Keeping the loop convergent

- **The round verifies the previous findings and what changed to resolve
  them** — never a fresh full audit, or every round harvests new P2s.
- **Every P0/P1 already has its outcome** before the round starts. One that
  was silently dropped comes back as a P0.
- **Oscillation stops the loop.** A round with more new findings than the
  previous one resolved → stop, write the outcomes (an open P1 becomes
  `**Risk**: R<n>`), and report the residual risks in Step 5.
- Re-run the mechanical gates a revision affects: `plan_lint --stage
  pre-review` after any edit, Mermaid when a diagram changed, the DAG gate
  when the repositories table changed. That is never a review round.

## Counting the rounds

The cap — 2 rounds at low risk, 3 at high — counts the rounds of the current
plan. When the user answers a `NEEDS_USER_DECISION` with a **different
design** and the planner rewrites the documents, the count starts over:
the rewritten plan is a new proposal, and the round that reviews it gets
the full brief of round 1. An answer that only amends the plan continues
the count. Say in the round's Scope which of the two it is.
