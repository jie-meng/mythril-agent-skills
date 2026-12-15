## `review.md` header

### English

```markdown
# Review: <Work Name>

What was checked, what was found, and how each finding ended. Rounds are
appended in order and never rewritten. The item's current status is in
`plan.md` §Summary.

## Evidence

One row per Success Criterion of plan.md, keyed by its `SC<n>` id: seeded
as `Pending` with the plan, filled by each repo's code review, closed at
the end. A criterion without a row here is a criterion nobody verified —
`plan_lint.py` fails the item on it.

| Success Criterion | Result | Evidence |
|-------------------|--------|----------|
| SC1 | ✅ Pass | <test result / PR link / screenshot> |
| SC2 | ❌ Fail | <what disproved it> |
| SC3 | ⚠️ Skipped | <tests not run — no harness or no documented run command> |
```



The formats of the code-review rounds and the cross-repo review are in
`review-formats.<lang>.md`.

---

## Plan review round

Written by **fullstack-propose** (Step 4.5), one section per round, before
any implementation starts. The orchestrator records the coverage matrix,
the P0/P1 findings, and the verdict. The reviewer's P2 notes and its lists
of verified claims stay in its return: every later agent re-reads this
file. Section labels follow the work item's language.

### English

```markdown
## Plan Review — Round <N> — <date>

**Scope**: <the whole plan | what changed since round N-1> — graphify: used | skipped: <reason> | n/a

### Requirements Coverage

| Requirement | Covered by criterion | Delivered by task | Status |
|-------------|---------------------|-------------------|--------|
| REQ1 | SC1 | T2 | OK |
| REQ2 | — | — | **DROPPED** |
| REQ3 | SC2 | T3 | **NARROWED** — <what was dropped, and who is asked about it> |

### Findings

- [P0] <doc/section> — <issue> — impact: <what breaks> — fix: <what would resolve it>
- [P1] <doc/section> — <issue> — impact: <rework cost> — fix: <...>

### Verdict

<PASS | PASS_WITH_RISKS | NEEDS_FIXES | NEEDS_USER_DECISION> — <summary, including what could not be verified>

### Open Decisions (NEEDS_USER_DECISION only)

| Decision | Options | Why an AI cannot choose | Blocking |
|----------|---------|------------------------|----------|
| <question> | A / B | <product or policy call> | yes/no |
```

The coverage matrix has one row per `REQ` id of `analysis.md` §Original
Requirements: `plan_lint.py` fails a declared `REQ` that no round rows, and
a cited one that was never declared. Use the ids, not a paraphrase: `R<n>`
belongs to plan.md's risk table, `REQ<n>` to the requirements. A round that
changed no requirement, criterion, or task leaves the matrix out.

Verdict meanings: `PASS` (implementable as written), `PASS_WITH_RISKS`
(no open P0/P1, risks listed), `NEEDS_FIXES` (P0/P1 the planner can
resolve alone), `NEEDS_USER_DECISION` (blocking item only a human can
choose). `FAIL` is a code-review verdict and does not apply to a plan.

**Every P0/P1 states its outcome.** After the round, the orchestrator
appends to the finding's own line how it ended; the reviewer's text and
verdict stay as written:

```markdown
- [P1] <issue> — **Fixed**: <what changed, and where>
- [P1] <issue> — **Rejected**: <why the finding does not hold>
- [P1] <issue> — **Risk**: R1
```

`Risk` is for a P1 left open: it becomes a row of `plan.md` §Risks. A P0 is
fixed and re-reviewed, or rejected — never turned into a risk. With no P0
open and an outcome on every P1, a `NEEDS_FIXES` round is closed;
otherwise `plan_lint.py` fails the item. A finding without an outcome was
dropped silently: the next round treats it as a P0.



### Author self-check (optional section)

An author's own pre-check of the plan is allowed and often worth
recording — it catches cheap things before the independent audit runs.
It is a **working artifact, not a gate**: its conclusion never
substitutes for a `## Plan Review` round, and the exit criteria ignore
it. Record it above the first plan-review round, clearly labelled:

```markdown
## 设计复核（可选，作者自审，非门禁）— <date>

**结论**：<作者的判断，仅供参考>
```

```markdown
## Design Self-Check (optional, author, NOT a gate) — <date>

**Conclusion**: <the author's own assessment — informational only>
```

### Reconciliation after a revision (MANDATORY)

Revisions touch one document at a time and the chain drifts. Sync in the
same edit:

| Revision | Must also update |
|----------|------------------|
| Success Criteria added / renamed / removed | the `## Evidence` rows in `review.md` |
| A requirement added or reworded | its criterion and task |
| Scope, status, or an open decision | `plan.md` §Summary |
| Every revision | the outcome on each finding it answers; a dated `progress.md` entry |
| A diagram | re-run the Mermaid gate |
| The repositories table | re-run the DAG gate |

Then run the consistency gate:

```bash
python3 SKILL_PATH/scripts/plan_lint.py <docs-dir>/changes/<type>/<work-name>
```

`STATUS=PASS` is required before the plan may be reported ready. Before
another review round, add `--stage pre-review`: it leaves out what only
that round can supply (an open review, coverage rows for new `REQ`s).

---
