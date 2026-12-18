# Large Items — the developer loop

Read this when the item is large (`SKILL.md` Step 1 decides). It replaces
the small-item loop of `SKILL.md` Step 4; the implementer checklist,
"Reviews and commits", and the wave gate stay in `SKILL.md` and apply
unchanged.

Repos in the same wave share no dependency edge; each runs develop →
review → commit **in parallel** with its siblings. Parallelism changes
*when* checks run, never *whether*: every repo gets its staged review before
commit; dependents never see unverified upstream code; the cross-repo
review sees all final diffs once.

| Agent | Owns | Must NOT touch |
|-------|------|----------------|
| **developer** | Production code, tests, env setup | `review.md`, `progress.md`, commits |
| **code-reviewer** | Findings + Evidence rows (per-repo and cross-repo modes) | Any file |
| **debugger** | Root cause + fix spec; temporary instrumentation | `plan.md`, commits |
| **you** | `progress.md`, `review.md`, commits, PRs, the user | Code (delegate it) |

Only you write the work-tracking documents, so parallel agents share no
mutable state. Never put two agents in one repo at the same time — repos
are the unit of isolation.

**Context budget — keep every agent short-lived.** An agent re-sends its
whole context on every step, so a run's cost grows with steps × context,
not with the code it writes. One measured item: a single
developer ran 309 steps on one repo and its context grew from 19K to 382K
tokens — 73% of the item's tokens; resuming that same agent for a
five-finding fix round cost 14M tokens where a fresh one would have cost
about 2M. Therefore:

- **One developer per phase**, not per repo, when `plan.md` schedules
  phases for a repo or its slice is large (several modules, a port plus
  a service layer). Phases of one repo run one after another — still one
  agent in the repo at a time. Each is a fresh subagent; the next phase's
  brief carries the previous phase's returned summary and file list,
  never its transcript. Each phase validates and stages; nothing is
  reviewed or committed until the last one is done, unless `SKILL.md`
  "Reviews and commits" calls for a review at a phase boundary (4d).
- **Fix rounds go to a fresh developer**, never to the agent that wrote
  the code (no resume / SendMessage of a finished implementation run).
  The fix brief is: the findings verbatim, the repo path and branch, the
  slice paths, the implementer checklist with the check gate path, and
  "fix exactly these, then pass the check gate again". The staged diff and the work-dir documents
  are on disk.
- A silent agent is not evidence of a long test run; check its latest
  activity before telling the user why it is quiet.

For each wave, in order:

**4a. Briefs — a slice of the plan per repo, never the four documents
whole.** The repo's row and tasks; the Success Criteria it proves; the
relevant `analysis.md` sections; for consumers, the **frozen contracts**
of every upstream interface (code targets exactly these names); the
`repo_skills.py` output verbatim; branch and "wave N of k"; the implementer
checklist and the Code Comment Policy verbatim (the developer cannot see
this file), with the absolute path of `SKILL_PATH/references/check-gate.md`
for the developer to read; the work-dir path; "return results — the
orchestrator writes the documents".

**4b. Delegate** every repo of the wave to its developer **in one turn**
(the first phase's developer, for a repo split into phases).

**4c. Handle each result as it returns** — never block a healthy sibling on
a broken one. Tests failed, or `checks: failed` on something the change
caused → a fresh developer for THAT repo on a fix brief (the failure output
plus the brief above). `checks: failed` on something outside the change (a
missing tool, a broken environment) → take it to the user before review. `tests:
unknown` / `tests: none` → flag it in the review brief and in the repo's
`progress.md` entry; untested code never passes silently. A returned result
gets no `progress.md` entry of its own: the one written when its review
closes (`SKILL.md` 4e) covers it.

**4d. Review the repo, not each phase.** After each phase of a large repo
slice, run `review_size.py` on the repo: the next phase starts unless
`SKILL.md` "Reviews and commits" calls for a review at this boundary (a
high-risk phase others build on, or `OVER_CAP`). When the last phase is
staged — or such a boundary is reached — bring the documents up to the
diff (`SKILL.md`, "Before each review"), then dispatch `REVIEWERS` fresh
code-reviewers (repos of a wave in parallel), mode per-repo, with the
slices the developers got, their summaries with the `tests:`, `checks:`
and `baseline:` lines, and the
work-dir path; each runs `git diff --cached` itself. Split among several
reviewers, each brief owns production modules only, as `SKILL.md`
describes.

Re-reviews use the round 2+ brief in `SKILL.md`: one reviewer, on what the
fixes changed.

- `NEEDS_FIXES` → P0/P1 to a fresh developer for that repo on a fix
  brief (see "Context budget") → check gate → re-stage → re-review. P1-only
  fixes proven by tests / lint / build skip the re-review, as in the
  small-item loop. Review rounds per repo: at most 2 at low risk, 3 at high.
  A P0/P1 that survives one fix round, or whose cause is not evident from
  the diff, goes to the **debugger** first.
- The review is closed (`SKILL.md` Step 4) → record and commit (`SKILL.md`
  4e).
- `FAIL` → stop that repo, hold its dependents, take it to the user (a
  re-plan goes through `fullstack-propose`). Siblings continue.

**Wave gate** — as in `SKILL.md`; the downstream briefs carry any contract
amendment.

After the final wave → `SKILL.md` Step 5.
