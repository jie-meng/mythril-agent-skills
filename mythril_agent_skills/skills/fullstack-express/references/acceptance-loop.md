# Acceptance Loop — an express item after its first commit

Read this when the user gives feedback on an active express item, pastes a
log or a PR comment about it, or accepts it. Steps, gates, and guardrails
are the ones in `SKILL.md`; this file says only what differs.

Locate the item: the one the user names, the one from this session, or the
only active express item (several candidates → ask). Read its `record.md`
and nothing else of the docs repo.

## Feedback → one more round

1. **Scope.** The smallest fix for what was reported. The conditions of
   "When Express Applies" must still hold for the item as a whole;
   otherwise escalate (Step 5). A new ask inside the same scope (a rule, a
   copy change) becomes the next `REQ<n>`, verbatim, with its `SC<n>`; a
   repo the record does not list gets its Repositories row and Code Map
   rows. Anything else is its own item.
2. **Branch.** The one in the repo's Repositories row. Preflight with
   `--target <that branch>`, or `--target <default> --pull` in trunk mode,
   so the round starts from the latest default branch. `BLOCKED` → stop;
   another issue → the matching question of Step 3.
3. **Work.** Implement (Step 5, items 2–5), review (Step 6, quoting the new
   or affected criteria), commit and push. An open PR picks the commits up;
   a newly added repo gets its own PR, linked to the others.
4. **Record**, in the same pass: the new commits appended to the row's
   Commit cell, the new review round, the Verification rows it changed, a
   dated Change Log entry, **Outside the repos** when this round changed
   something there, and the Approach and diagram **rewritten** where
   they stopped being true. Run the Step 7 gates, commit the docs repo,
   report the round, and wait for acceptance again.

## The user accepts ("验收通过", "accepted")

Set User Acceptance to `Accepted (<date>) — "<the user's words, short>"`
(`已通过（<date>）——「…」` in Chinese), add a Change Log entry, run
`record_lint.py`, commit the docs repo, and offer `fullstack-archive`. The
same message also says to archive → hand straight to `fullstack-archive`; it
records the acceptance itself.
