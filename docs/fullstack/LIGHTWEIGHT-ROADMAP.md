# Fullstack Skills — Lightweight Roadmap

A running record of the effort to keep the fullstack family proportionate:
the process a change goes through should scale with what can go wrong, not
with the fact that a change happened. Each round lists what was cut, what
was deliberately kept, and the evidence that triggered it. Add a new round
at the bottom of [History](#history) whenever the family is slimmed again,
and keep [Open items](#open-items) current.

**Hand-off use.** This document is the entry point for continuing the
work in a new session. Feed it to the agent together with a description
of the problem you observed (a run log, a work directory that felt too
heavy, a step that was skipped when it should not have been). The agent
reads [Current state](#current-state) to know where things stand, then
follows [Continuing the work](#continuing-the-work).

---

## Current state

*Updated 2026-12-16, after Round 8. Update this section in place at the
end of every round. Everything below [History](#history) is append-only.*

**Round status**

| Round | Status |
|---|---|
| Round 1 — slim the steps | Committed (`83fd454`) |
| Round 2 — quick-fix path | Committed (`381152f`) |
| Round 3 — family-wide review fixes | Implemented in the working tree and validated (pytest 1322 passed, descriptions ≤ 1024, shared assets and marketplaces in sync, `fullstack-init` rehearsed on a copy of a real workspace); committed 2026-11-24 as five `[fullstack-*]` / `[plan_lint]` / `[docs]` commits. Quick fix not yet exercised on a real change |
| Round 4 — context budget for full-tier items | Committed 2026-11-28 |
| Round 5 — express work items replace the record-less quick fix | Committed 2026-11-29, extended until 2026-12-02 (commit target, several repos); in regular use |
| Round 6 — fewer rounds, size and risk apart, one status | Committed 2026-12-15; one real large, high-risk item run on it (see Round 7) |
| Round 7 — one review per repo at high risk too | Committed 2026-12-16; not yet run on a real item |
| Round 8 — fixes from a day of real use | Committed 2026-12-16; not yet run on a real item |

**How a change is routed today**

| Path | When | What runs | Documents |
|---|---|---|---|
| **Express** (`fullstack-express`) | A bug root-caused with evidence, or a specified small feature / refactor; any number of repos; no contract / schema / external-API change; light (about 10 production files and 300 changed production lines in all; one review reads it all); no active owner (an archived owner does not block) | Confirm once (record — recommended — or traceless; the commit target only while `express_commit_target` is not set) → plan half of the record → branch → implement (+ regression test) → 1 independent code review → commit / PR → finish the record → **pending acceptance** → user accepts → `fullstack-archive` | One `record.md`: requirements, root cause / current state, approach + diagram, criteria, Code Map, verification, change log, acceptance. Traceless (user's choice): none — the commit message is the record |
| **Planned** (propose → apply) | Everything else, and deep (spike) mode | One message with scope and open questions → plan → plan review (round 1 always) → code → one code review per repo → cross-repo review when there are several repos. *Who writes* and *how many rounds* follow the tier below | Four documents |
| **Follow-up** on an active item | Feedback, log, manual-test finding, new REQ mid-implementation | The same loop at the fix's own size and risk. **Never a new plan review** | Only the invalidated docs, plus a compact review round |

**The tier of a planned item (Round 6)** has two parts, judged separately:

| Part | Values | Decides |
|---|---|---|
| Size | small: at most 2 repos and about 15 production files; large: anything bigger | Small: the orchestrator writes the plan and the code. Large: planner, then one developer per repo or phase |
| Risk | high: a cross-repo contract, persisted data / schema / migration, an external API, auth or security, an architectural refactor, a spike; low: none of them | Plan review at most 2 rounds (low) or 3 (high); code review per repo at most 2 or 3 rounds; in a repo over ~800 changed production lines, a high-risk phase that others build on is reviewed first |

**Agents are short-lived (Round 4):** one developer per phase
of a large repo slice; every fix round goes to a fresh developer on a
findings-only brief, never a resumed one; developers read their brief, not
the whole plan; risks live only in `plan.md`.

**A review round is closed by outcomes (Round 6):** every P0/P1 says on its
own line how it ended — `Fixed`, `Rejected`, or, for a P1 only, `Risk`. A
P0 always gets another round.

**The status has one home (Round 6):** `plan.md` §Summary. `progress.md` is
a log and `review.md` a record of checks; neither repeats it.

**Rules in force across all paths:** an independent code review before
every commit; the smallest change that meets the requirements (hardening
becomes a follow-up candidate); reviewers do not audit bookkeeping
wording; the debugger is skipped when the session already holds the
root-cause evidence. `plan_lint` blocks only on broken chains (criteria ↔
evidence, Code Map, task ids, round closure); a summary status left behind
is a warning. `plan_lint --code-map` compares the Code Map with git, so no
reviewer looks for missing rows.

**Workspace files:** `fullstack-init` refreshes three-way against a
baseline of what it generated last time. Template updates reach untouched
sections, bullets, repo rows, agent files, and README; user edits are
kept; real conflicts and first-run differences are parked in
`.agents/init-pending/` for a by-hand merge. The README language is saved
in `fullstack.json`.

**Where each rule lives**

| Rule | File |
|---|---|
| Express conditions and steps (**canonical** — "When Express Applies"; other places summarize and point here) | `mythril_agent_skills/skills/fullstack-express/SKILL.md` |
| Express record gate and work-kind detector (express / full / conflict) | `mythril_agent_skills/shared/express/record_lint.py` (canonical; bundled into express and archive) |
| Express done gate with user acceptance | `mythril_agent_skills/skills/fullstack-archive/SKILL.md` (Two Kinds, 2a-express) |
| Rule consistency guard (express terms in every place that states them; identical tier conditions in propose and apply; express lifecycle; context-budget rules; retired records stay retired) | `tests/test_fullstack_rule_consistency.py` |
| Context budget: developer per phase, fresh developer per fix round, start-clean advice | `mythril_agent_skills/skills/fullstack-apply/SKILL.md` (Step 1), `references/developer-loop.md` ("Context budget", 4a–4d) |
| Developer reading scope, evidence tests on the real path, differential checks for ports | `mythril_agent_skills/skills/fullstack-init/agents/developer.md` |
| Mechanism verification in planning and plan review | `fullstack-init/agents/planner.md`, `plan-reviewer.md`; `fullstack-propose/SKILL.md` 4c |
| Workspace `AGENTS.md` rules, incl. Docs-Code Lockstep routing (active planned owner / active express owner / express / work item) | `mythril_agent_skills/skills/fullstack-init/scripts/workspace_init.py` (`generate_agents_md`) |
| Three-way workspace refresh | `mythril_agent_skills/skills/fullstack-init/scripts/workspace_init.py` (`three_way`, `merge_agents_md_report`, `install_agents`, `bootstrap_workspace`) |
| Express routing, escalation fold of `record.md`, tier tables, the one scope-and-questions message, when a second plan-review round runs, debugger skip, smallest-change rule | `mythril_agent_skills/skills/fullstack-propose/SKILL.md` (How this skill works, Step 3, 4b, 4c, 4.5 "Depth") |
| Apply entry points, tier tables, small-item loop, when a review is closed, high-risk phases and very large diffs | `mythril_agent_skills/skills/fullstack-apply/SKILL.md` (Step 1, Step 4) |
| Large items: developer briefs, parallel repos, fix rounds | `mythril_agent_skills/skills/fullstack-apply/references/developer-loop.md` |
| Follow-up loop, no plan re-review, compact rounds | `mythril_agent_skills/skills/fullstack-apply/references/follow-up.md` |
| Plan-review round caps and briefs | `mythril_agent_skills/skills/fullstack-propose/references/plan-review-rounds.md` |
| Reviewer and planner behavior (copied into workspaces by `fullstack-init`) | `mythril_agent_skills/skills/fullstack-init/agents/{plan-reviewer,planner,code-reviewer,debugger,developer}.md` |
| Mechanical cross-document checks and their severity | `mythril_agent_skills/shared/plan/plan_lint.py` (canonical; bundled copies via `scripts/sync-shared-assets.py`) |
| Document templates | `mythril_agent_skills/shared/plan/document-templates.md`, `review-formats.md` (canonical; split per part and language) |
| Next-step recommendations, capturing findings as issues | `mythril_agent_skills/skills/fullstack-explore/SKILL.md` (Step 7) |

**Known caveat:** a workspace picks up a round's agent rules and Lockstep
table only after `fullstack-init` is re-run there. The first re-run lists sections that differ from the
template under `Review once`; merge them from `.agents/init-pending/`.

## Continuing the work

When a new problem report arrives:

1. **Classify the weight.** Decide whether it is per-step cost (one step is
   slow or reads too much) or fixed per-item overhead (a whole stage ran
   that the change did not need). Use the table in
   [Where the weight comes from](#where-the-weight-comes-from).
2. **Measure the run.** Record the measures from Round 2's table: first-diff
   size, document size, review rounds by kind, confirmation stops, time to
   the first code. Also record which findings were real defects and which
   were bookkeeping. **Record tokens per agent** — calls, total input,
   cache-read share, peak context — from the host's per-call logs (see
   Round 4 for where ZCode keeps them). Total tokens ≈ calls × average
   context, so document size alone does not show where the cost is.
3. **Find the rule that caused it.** Use [Where each rule lives](#current-state).
   Often the cause is a sentence that makes a step mandatory "in every
   tier" or "every round".
4. **Check it against the principles.** Never remove a check that caught a
   real defect in the measured run. Prefer routing (a lighter path for a
   clearly defined case) over weakening a check everywhere.
5. **Change and validate.** Edit canonical files only: shared assets
   under `mythril_agent_skills/shared/`, then run
   `python3 scripts/sync-shared-assets.py`. Then run
   `python3 scripts/validate-skill-descriptions.py`,
   `python3 scripts/sync-shared-assets.py --check`, and `pytest`. Update
   `workflows.md` / `overview.md` / `README.md` when user-facing behavior
   changes.
6. **Record it here.** Append a new round under [History](#history) with
   its trigger, measures, changes, and what was kept on purpose. Rewrite
   [Current state](#current-state) and prune or add [Open items](#open-items).

---

## Principles

1. **Ceremony scales with the stakes.** A plan exists to be falsified while
   it is still cheap to change. When nothing in a plan can be wrong in an
   expensive way (one repo, a known root cause, no contract change), the
   plan is overhead and the code review is the real check.
2. **Cut the fixed overhead, not the independent checks.** The checks that
   catch real defects are an independent code review before every commit
   and testable acceptance. Those stay at every size. What shrinks is
   documents, plan-review rounds, and hand-offs.
3. **The smallest change that meets the requirements.** Every extra
   mechanism a plan adds brings its own risks, tests, and review findings,
   and reviews then dig into all of them. Hardening that no requirement
   asks for is a candidate follow-up, not part of the fix.
4. **Reviews check meaning, scripts check bookkeeping.** Cross-document
   consistency (criteria ↔ evidence rows, task ids, round numbering) is
   `plan_lint.py`'s job. A reviewer round spent on wording drift between
   logs is a wasted round.
5. **Follow-ups do not re-open planning.** Once code exists, the code
   review of each fix is the check. New requirements mid-implementation are
   appended, not re-planned.

## Where the weight comes from

Two different costs, and they need different fixes:

| Cost | What it looks like | Fixed by |
|---|---|---|
| **Per-step cost** | Large `SKILL.md` files read in full, the planner returning a full document that is then written again, diffs pasted into reviewer briefs, every template loaded up front | Round 1 |
| **Fixed per-item overhead** | Four documents, `plan_lint`, an independent plan review, and per-round document attestation for *every* change — even a small, already-diagnosed bug | Round 2 |
| **Long-lived agent context** | One subagent runs hundreds of steps and re-sends a context that only grows; a finished agent is resumed for fixes; a session carries unrelated history into orchestration | Round 4 |

Round 1 made each step cheaper but explicitly kept the fixed overhead
("the tier changes who writes and how many review rounds run — never
whether checks run"). Small fixes still felt heavy, which led to Round 2.

---

## History

### Round 1 — slim the steps (2026-11-23, commit `83fd454`)

**Changes**

- The planner subagent writes `analysis.md` / `plan.md` to disk and returns
  a short summary instead of the full text, so nothing is generated twice.
- Lean tier widened: the 5-file cap was removed. At lean tier the
  orchestrator writes the plan and the code itself, still gated by an
  independent plan review and code review.
- Follow-up fixes pick the lean loop or the wave loop by the size of the
  fix, not the size of the item.
- `fullstack-propose` and `fullstack-apply` `SKILL.md` went from ~50 KB to
  ~20 KB each. Conditional paths moved into `references/` and are read on
  demand.
- `document-templates.md` is split by `sync-shared-assets.py` into one file
  per part (`rules` / `plan` / `progress` / `analysis` / `review`), so each
  step reads only the template it writes.
- Reviewers fetch diffs themselves rather than receiving pasted diffs.

**Kept on purpose:** four documents and the same mechanical gates at every
tier, plus an independent plan review even at lean.

### Round 2 — a quick-fix path below lean (2026-11-24)

**Trigger — a real run on a small bug.** A voice-message playback bug in
one backend repo. The root cause had already been established in the
session with device and server logs and database evidence: the playback
window held no messages, and an empty tool response left the device's TTS
session open. The user asked for a work item, and the run went through the
full propose → apply flow:

| Measure | Value |
|---|---|
| First code change | 10 files, +208 / −12, about half of it tests |
| Work-item documents | 4 files, ~717 lines, ~90 KB; `review.md` alone ~58 KB |
| Review rounds | 3 plan reviews + 2 code reviews |
| User confirmation stops before code | 2 (open the item, start apply) |
| Time from "open a work item" to the first code | ~70 minutes |

What the run showed:

- **The design was inflated, not only the process.** The analysis already
  listed a minimal option: return a localized "no messages" prompt, which
  the normal chat pipeline speaks and closes. That was 3 files and low
  risk, and it removed both user-visible symptoms. The plan chose a broader
  option that added a generic "close an empty TTS turn" fallback (a
  side-speech counter, a turn-id snapshot, changes in three more files).
  Most of the registered risks and most review findings came from that
  fallback.
- **Plan-review rounds were spent on bookkeeping.** The round-2 plan
  review's two findings were both wording mismatches between
  `progress.md` / `review.md` and `plan.md`.
- **The root cause was analyzed twice.** For `fix` items, the debugger
  subagent was mandatory even though the session had already root-caused
  the bug with evidence.
- **A follow-up triggered a third plan review.** A product-rule change
  decided after device testing (widen the playback window to the retention
  period) caused another full plan-review round, then a code review. The
  code review alone would have caught the real defects. It did catch two
  real P1s: a 9-day-old message announced as a weekday, and an unread
  count that did not follow the configured window.

**Changes**

- `fullstack-apply/references/quick-fix.md` (new): a root-caused, one-repo,
  small bug fix, with no contract / schema / external-API change and no
  active owner (`plan_lint.py --find`), is fixed with **no work item**:
  confirm once (skipped if the user already approved the exact fix) →
  branch → regression test → one independent code review → commit. The
  commit message is the record. Mid-fix escalation goes to
  `fullstack-propose` when a condition stops holding. A product-rule
  change decided mid-fix becomes its own quick fix and its own commit.
- `fullstack-propose`: a qualifying fix is routed to the quick fix at
  Step 3 and nothing is written. The debugger is skipped when the session
  already holds the root-cause evidence. New 4c rule: recommend the
  smallest change that meets every `REQ`, and list broader hardening as a
  follow-up candidate together with why it was not chosen.
- `planner.md` (workspace agent): the same smallest-change rule.
- `plan-reviewer.md` (workspace agent): bookkeeping is not audited.
  Wording drift in `progress.md` / `review.md` is not a finding; only a
  `plan.md` §Summary that misstates scope / status / decisions is (P1).
- `fullstack-apply/references/follow-up.md`: a follow-up never re-runs the
  plan review. A requirement added mid-implementation is appended as the
  next `REQ` with its criterion and tasks, and covered by the code review.
  Only the documents the round invalidated are updated. Follow-up review
  rounds are compact (scope, findings, verdict, the Evidence rows changed,
  Repo Skills, and a one-line Document Sync).
- `fullstack-explore`: recommends a quick fix for a root-caused small bug.
- `workflows.md`, `overview.md`, and `README.md` were updated to match.

**Kept on purpose:** the independent code review before every commit,
including quick fixes. The Document Sync attestation for work items is
also kept, because `plan_lint` check 10 enforces it and it costs one line.
Work items keep the four documents and the plan review.

**Rollout note:** `planner.md` and `plan-reviewer.md` are templates that
`fullstack-init` copies into each workspace. Existing workspaces must
re-run `fullstack-init` to pick up the new rules.

### Round 3 — family-wide review fixes (2026-11-24)

**Trigger.** A design review of the whole `fullstack-*` family after
Round 2, and a check of whether re-running `fullstack-init` is safe. The
review found the skeleton sound: directory-as-state lifecycle,
deterministic gates in scripts, single-source shared assets with a drift
test, independent reviews, and broad tests. The weaknesses were
duplicated prose rules, a workspace rule that made every code edit heavy,
lint coupled to writing format, and an init re-run that could neither
deliver template updates nor protect edits. Round 2 had already caused one
real drift: the generated workspace `AGENTS.md` still said every change
needs a work item, which contradicted the new quick fix.

**Findings and changes**

| # | Finding | Change |
|---|---|---|
| 1 | Rules duplicated across skills, agent templates, and the generated `AGENTS.md`, with no guard | Canonical source named for the quick-fix conditions (`quick-fix.md`); the docs-dir `AGENTS.md` bullet became a pointer; `tests/test_fullstack_rule_consistency.py` pins the quick-fix and lean-tier terms in every place that states them |
| 2 | The workspace Lockstep rule applied full document ceremony to **every** code edit, and any edit to archived code needed a new work item | Lockstep rewritten as a three-way routing: active owner → follow-up; no active owner + quick-fix conditions → quick fix; otherwise ask about a work item. The quick fix widened from bugs to fully specified small tweaks |
| 3 | `plan_lint` treated writing format as blocking errors | Checks 10 (Document Sync line), 12 (summary freshness), and 14 (repo-skills line) became warnings; structural checks stay errors |
| 4 | `fullstack-init` re-runs: untouched sections never received template updates (a real workspace still had a years-old *Work Tracking* section); repo-table edits and notes were overwritten; agent files were always overwritten; README language flipped with the prompt language; template-dropped sections lingered; and the merge dropped the text between H1 and the first section and reordered hand-written files | Three-way refresh against `.agents/.fullstack-init-baseline.json` for AGENTS.md sections / convention bullets / repo rows, agent files, README, and the docs `AGENTS.md`; conflicts and first-run differences parked in `.agents/init-pending/`; README language saved in `fullstack.json`; preamble and section order preserved; a hand-written docs `AGENTS.md` gets no sections added |
| 5 | `fullstack-explore` was the largest `SKILL.md` (22 KB) despite being read-only and the most used | Cut to ~8 KB; graphify query detail and answer formats moved to `references/` |
| 6 | Explore inconsistencies: a hand-written workspace gate, a legacy `<docs-dir>/feat/` path, no Code Map lookup, and "capture findings" writing a one-document work item | Explore uses `check_workspace.py`, looks up file/symbol owners via `plan_lint --find`, and records findings through `fullstack-issue-create`; `check_workspace.py` now also fails when the configured docs directory is missing |

**Rehearsal.** `fullstack-init` was run on a copy of a real workspace with
no baseline. The hand-written docs `AGENTS.md` was untouched. In the
workspace `AGENTS.md`, only the skill-owned Lockstep section changed. The
agent files received the Round 2 rules, and README gained the quick-fix
section. The stale *Work Tracking* section was listed once for review, with
the new template parked. A second run was quiet apart from the pending
reminder.

**Kept on purpose:** `--force` still exists as the explicit "discard my
edits" switch. Skill-owned `AGENTS.md` sections (*Directory Structure*,
*Docs-Code Lockstep*, *Documentation Diagrams*) and shipped convention
bullets still always take the template, because their commands are
machine-resolved. `fullstack-docs-migration` is unchanged; see Open
items.

### Round 4 — context budget for full-tier items (2026-11-28)

**Trigger — a real full-tier item that spent ~100M tokens before its
first commit.** A three-repo feature: port a 9-dimension dialog scorer
from an 8,000-line browser page to the backend, a question-bank
collection, an async evaluation runner with device lease and cleanup,
three endpoints, plus a frontend report page and API cases. Run on ZCode
with GLM-5.3-Flash. The numbers come from ZCode's per-call logs
(`~/.zcode/cli/rollout/model-io-<session>.jsonl`, `usage` on each
response; subagent totals in `~/.zcode/cli/agents/<session>/*/metadata.json`).
At measurement time only wave 1 (the backend) had been implemented and
reviewed once; wave 2 and the cross-repo review had not started.

| Agent | Calls | Input tokens | Cache read | Avg / peak context |
|---|---|---|---|---|
| Developer, backend (one agent, incl. resumed fix round) | 309 | 76.8M (73%) | 98% | 248K / 382K |
| Orchestrator (one session from roadmap discussion to wave 1 review) | 95 | 13.7M | 92% | 144K / 234K |
| Code reviewer, backend round 1 | 80 | 8.9M | 98% | 111K / 182K |
| Planner (revision run only; first run not logged) | — | 4.0M | 99% | — |
| Plan reviewer round 1 / round 2 | — | 1.6M / 0.8M | 94% / 89% | — |

Output was about 0.35M tokens in total. Inside the developer:

| Developer segment | Calls | Input | Context start → end | Same work, fresh agent (start ≈ 40K) |
|---|---|---|---|---|
| Phase 1 (scorer port, question bank) | 106 | 15.8M | 19K → 219K | ≈ 18M |
| Phase 2 (runner, service, endpoints) | 164 | 46.7M | 219K → 344K | ≈ 17M |
| Fix round for review findings (agent resumed) | 39 | 14.3M | 348K → 381K | ≈ 2M |

What the run showed:

- **The cost was steps × context, not documents or reviews.** The
  developer never dropped context: phase 2 started on top of all of
  phase 1, and the fix round was a `SendMessage` resume of the finished
  agent. Splitting by the plan's own phases and sending fixes to a fresh
  agent would have cut the developer from ~77M to ~37M with no check
  removed.
- **The reviews paid for themselves.** Plan review round 1 caught a P0
  (the red-line pre-check contradicted the default safety policy, so every
  run would have ended `redline_failed`). Code review round 1 caught a P0
  (the stale-run sweeper cleaned up with a `None` auth context, so every
  delete returned 403 and devices leaked) and three real P1s, and proved
  the port with a 165-case differential run against the original JS.
  Reviews were ~15% of tokens.
- **Two defects were planning-feasibility misses.** The design's main
  persona-rebind mechanism (`PUT /characters/{id}`) has no `personaId`
  field, and the sweeper's caller could not pass the ACL. Line-level
  citation checks by the planner and two plan-review rounds caught
  neither; both are "does this mechanism exist / admit this caller"
  questions.
- **The P0 was hidden by a mock.** The developer's sweeper test mocked
  the cleanup call the criterion was about.
- **The differential harness was built by the reviewer and thrown away.**
  It is the strongest evidence for a port; the developer should have
  built it as the phase-1 oracle.
- **Duplicated risk tables drifted.** `analysis.md` and `plan.md` both
  carried R1–R11 / A1–A4. A plan-review P1 ("cleanup end state stated
  three different ways") came from the duplication, and after the
  code-review document sync R8 was corrected in one copy only.
- **~2.8 of the developer's 4.5 hours were provider stalls**
  (`ModelStreamIdleTimeoutError`, 10-minute idle timeouts, up to 7
  attempts). The orchestrator told the user the silence was a full test
  run. This costs wall time, not tokens, and is not a skill defect.

**Changes**

- `fullstack-apply/SKILL.md`: a "Context budget" rule in the full tier —
  one developer per phase for a large repo slice (phases of one repo run
  sequentially; the next brief carries the previous summary, not the
  transcript); fix rounds and test-failure rounds go to a fresh developer
  on a findings-only brief, never a resumed one; check an agent's latest
  activity before explaining a silence. Step 1 recommends a fresh session
  when the current one already holds propose or discussion. The
  implementer checklist runs touched-module tests while iterating and the
  full pipeline once before staging, requires evidence tests on the real
  path, and a differential check for ports.
- `developer.md`: read the brief's slice, not `plan.md` / `analysis.md`
  whole (this contradicted apply 4a); fix briefs fix only the listed
  findings; targeted tests while iterating, the full pipeline once,
  summary-only output; evidence tests never mock the boundary they prove;
  ports start with a re-runnable differential check.
- `code-reviewer.md`: a test that mocks the boundary its criterion is
  about does not prove the criterion; re-run the developer's differential
  check instead of rebuilding one.
- `planner.md`, `plan-reviewer.md`, `fullstack-propose/SKILL.md` 4c:
  verify the mechanisms a design relies on (fields, permission paths,
  hooks) rather than citing line numbers for every fact; size phases for
  one fresh developer; ports get a differential-check task; risks live in
  `plan.md` only.
- Templates (`shared/plan/document-templates.md`, `spike-mode.md`): the
  `analysis.md` risk table is gone. `review-formats.md` and the
  plan-review round template keep a reviewer's Verified list as one line
  in `review.md`; Scope, Findings, Evidence, Unverified, and Verdict stay
  verbatim. This closes the former Open item 1.
- `tests/test_fullstack_rule_consistency.py`: pins the new rules.

**Kept on purpose:** every review, both plan-review rounds, the
per-repo-then-cross-repo review structure, and the four documents. No
check that caught a defect in this run was weakened.

**Rollout note:** the agent files are copied into each workspace by
`fullstack-init`; re-run it there (and `skills-setup` for the installed
skills) before the next item.

### Round 5 — express work items (2026-11-29)

**Trigger.** The quick fix made small changes cheap but left no trace in
the docs repo: no requirement, no approach, no verification record, and
`--find` could not see the code it changed. The alternative — propose →
apply → archive — was too heavy for a one-repo change. The user wanted one
skill that proposes, implements, reviews quickly, and leaves a readable
record (with a diagram), then archives only after the user's acceptance.

**Changes.**

- New skill `fullstack-express`: one `record.md` under
  `changes/<type>/<name>/` for fix / feat / refactor; written in two
  passes (plan half before the single confirmation, the rest after the
  commit); the diagram is mandatory unless the change is pure copy /
  constant / config, with the reason written down. One independent code
  review with the lean-loop rule. Ends at **pending acceptance**; feedback
  loops on the same record; never archives itself.
- New shared asset `shared/express/record_lint.py`: plan / done stage
  gates and `--kind` (a directory with only `record.md` is express; both
  `record.md` and `plan.md` is a conflict, never guessed).
- `plan_lint.py --find` reads Code Maps from `record.md` as well as
  `plan.md` — the record uses the same table, so ownership works for
  express items, active and archived.
- `fullstack-archive` routes by kind; the express done gate adds the
  user's acceptance, which is the user's statement, never inferred, and
  "archive it" alone is not one.
- The record-less quick fix is folded into express as its **traceless**
  mode: the confirmation asks one question — keep a record (recommended)
  or fix without one — and the agent never picks traceless on its own.
  Apply's quick-fix branch is gone (`fullstack-apply/references/
  quick-fix.md` deleted); apply, propose, explore, brief, issue-archive,
  the workspace `AGENTS.md` and README, and the code-reviewer agent route
  to or understand express items. Propose folds an escalated record into
  the four documents in the same directory and removes `record.md`.

**Kept on purpose.** The independent code review before every commit,
testable criteria with evidence, the Code Map, the smallest-change rule,
and every planned-item gate. Express adds a document; it removes no check
the quick fix had.

**Rollout note.** Re-run `fullstack-init` in each workspace (new Lockstep
routing and code-reviewer rule) and `skills-setup` to install
`fullstack-express`.

### Round 6 — fewer rounds, size and risk apart, one status (2026-12-15)

**Trigger.** Not one heavy run but the accumulated history: session logs
and the archived items of three workspaces. The question was which steps
still earn their cost now that models are stronger.

**Measures**

| Measure | Value |
|---|---|
| Average tokens per run | propose 31M (full) / 9.5M (lean); apply 67M / 24M; express 14M |
| `plan_lint` runs | 750, of which 136 failed; 38 of those failed by design — before the first plan review, or right after a rejection |
| Plan-review round 2, after a round 1 with only P1s | 36 items: no P0, a new P1 in 8 |
| Plan-review round 2, after a round 1 with a P0 | found more in 52% |
| Code-review P0/P1 that were a missing Code Map row or a stale document | about 36% |
| Code Maps that list every file the item committed | 84 of 214 |
| Requests one code reviewer makes | level off near 21 above ~350 changed lines, however large the diff |
| Full-tier items within 15 production files and 2 repos | 20 of 42 |
| Mermaid lint failures | 10% without reading `MERMAID-RULES.md` first, 22% after reading it |
| Express: "where to commit?" | 7 answers, all the default branch |
| Express: reviews ending in `NEEDS_FIXES`, per item | 0.7 (up to 5 files), 1.0 (6–10), 2.4 (11 or more) |

**Changes**

- **Gate timing.** `plan_lint --stage pre-review` leaves out what only the
  coming round can supply, so a first review no longer starts with a
  guaranteed failure.
- **One code review per repo**, after its last phase, instead of one per
  phase. A high-risk phase keeps its own review, because later phases build
  on it. A diff over ~800 production lines is split among 2–4 parallel
  reviewers and recorded as one round.
- **A second plan-review round is conditional:** after a P0, after a user
  decision, or when a fix changed a contract, a criterion, or the repo list.
- **Rounds close by outcomes** written on each finding's own line, for
  planned items and express alike. The separate closure record is gone
  (older ones are still accepted).
- **The Code Map is checked by a script** — `plan_lint --code-map <repo>`
  compares it with git before each review and at the end.
- **Size and risk are judged apart.** Size decides who writes, risk how deep
  the reviews go. `full-tier.md` became `developer-loop.md`.
- **One status.** `plan.md` §Summary. Gone: the `review.md` status overview,
  final verdict, commit tables, and the reviewer's P2 and verified lists;
  the Document Sync and Repo Skills lines with `plan_lint` checks 10, 13,
  and 14; the open-task and blocker lists in `progress.md`.
- **Fewer stops.** Propose confirms the scope and asks its questions in one
  message. Apply shows its table and starts when every repo is `READY` and
  matches the plan.
- **Express:** a saved `express_commit_target` is used, not asked about; init
  no longer saves a target nobody chose; the light guide went from ~5 files
  to ~10 files / ~300 lines for all repos together; `SKILL.md` went from
  31 KB to 22 KB, with the acceptance loop in `references/`.
- **Diagrams:** three drawing rules plus the lint replace reading
  `MERMAID-RULES.md` up front.

**Kept on purpose:** the three independent reviews (plan, per-repo code,
cross-repo); requirements verbatim under `REQ` ids; `SC` ids with one
Evidence row each; frozen contracts; the Code Map; `compute_waves.py` and
`git_preflight.py`; a planner and a fresh developer per phase for large
items; apply in a fresh session.

**Older items keep working.** `lean` reads as small and low risk, `full` as
large and high risk, and the retired sections are ignored. Over 401 real
planned items the result of `plan_lint` changed for one, correctly: it had
been archived with a P0 closed as a known risk.

**Not measured.** The expected savings are derived from the history above;
no item has run on the new rules yet. Replay three or four archived plans
and compare the findings with the P0/P1 recorded at the time before relying
on the lighter rounds.

**Rollout note.** Run `skills-setup`, then re-run `fullstack-init` in each
workspace (all five agent files, the Lockstep table, the README).

### Round 7 — one review per repo at high risk too (2026-12-16)

**Trigger.** The first real item on the Round 6 rules: WeChat login, 2 repos,
large and high risk, about 790 changed production lines in the server repo.
It ran in WorkBuddy AI on DeepSeek-V4.1-Flash.

**Measures**

| Measure | Value |
|---|---|
| Propose | ~16M input tokens, 2 plan-review rounds, ~14 minutes |
| Apply | ~35M input tokens: main agent 15.9M in 40 requests, 14 subagents 18.9M |
| Main-agent context in apply | ~320K at the start, ~445K at the end — apply ran in the session that had planned the item, although propose had recommended a fresh one |
| Code reviews | server 4 (3 phases, each marked high risk, + 1 confirmation), client 2, cross-repo 1 |
| Defects caught before commit | plan review: a P0 (an HTTP client logs the app secret); code review: a P0 (a provider wired with the wrong config level, all tests green) and 3 P1 |
| Reviews of the first two phases | no P0/P1 |
| Found afterwards, by reading the code | one unhandled duplicate-key race on the bind path that the plan's risk table names |

The totals are about half the historical averages for such items (31M and
67M), but on one item and with another model, so the share that belongs to
the rules is unknown.

**Changes**

- **High risk no longer splits the review.** The migration, the external
  call, and the login each met the definition of a high-risk phase, so a
  diff one reviewer could read was reviewed three times. A repo now gets one
  review unless its whole change passes ~800 production lines.
- **Apply stops once to recommend a fresh session** when the current one
  holds the planning. A recommendation at the end of propose was not enough.
- **`progress.md`: one entry per commit.** `developer-loop.md` itself had
  asked for an entry before the review (4 of 13 entries, a third of the file).
- **`review.md`: only the sections of the format.** Re-reviews had added
  ~6.5 KB that re-checked settled findings.

**Kept on purpose:** the plan review and the confirmation after a P0 — both
P0s would have reached production.

### Round 8 — fixes from a day of real use (2026-12-16)

**Trigger.** Four runs on the Round 6 rules, all on DeepSeek-V4.1-Flash:
apply (a payment channel, about 3,000 added production lines) and propose (a
message feature) in opencode; two express fixes (firmware, a home router) in
pi. The flow held in all four, also across a model switch and dropped
connections.

| Run | Input tokens | Largest main context |
|---|---|---|
| Apply, 5 phases, 2 repos | ~83M | 364K |
| Express, firmware, ~190 lines | ~80M | 475K |
| Express, router script, ~50 lines | ~60M | 466K |

**What went wrong, and the change**

- **A double grant was rated P2 twice** because the existing payment channel
  has the same race. `code-reviewer.md` now rates the effect, not the origin.
- **Express implemented inside the investigation's session**, so a 50-line fix
  cost as much as a feature. It now recommends a fresh session once the
  record is written; `implement <record path>` there counts as the approval.
- **A server config line added while investigating was in no document.** It is
  now undone or written under **Outside the repos**.
- **An Evidence row still read "partial" on a finished item** and `plan_lint`
  passed. New check 17; over 429 existing items it reports 4, all real.
- **A correct propose stop confused the user**: five questions and no word on
  where the run was. The message now opens with it.

**Left alone:** one fix round went back to the developer that wrote the
code, against the rule; it was a one-line edit.

---

## Open items

Candidates for the next round, roughly in order of expected payoff:

1. **Measure Rounds 6 and 7.** One large, high-risk item is measured (see
   Round 7). Still open: a replay of 3–4 archived plans, a small item with
   high risk, and a large item applied in a fresh session. Watch for a P0/P1 that surfaces
   in the cross-repo review or in the user's testing and that a per-phase
   review or a second plan-review round would have caught — that is the
   signal to tighten a condition again. If a phase-sized developer still
   passes ~250K of context, phases are too coarse.
2. **Let the script write the Code Map.** `plan_lint --code-map` names the
   missing rows, and the orchestrator still writes them. A mode that adds
   the path rows itself would leave only the symbols and the description to
   the model; the planner would then list only the files the design depends
   on.
3. **Plan review of small, low-risk items.** When the requirements are
   unambiguous, the independent plan review mostly re-checks what the code
   review will check. Measure how often it raises a P0/P1 that the code
   review would not have caught. If that is rare, make it opt-in for these
   items.
4. **Stale workspaces.** Re-running `fullstack-init` is now safe, but
   nothing tells the user it is due. Record a template digest in the
   baseline, and have `check_workspace.py` (or the init skill itself)
   compare it with the installed templates and warn when a re-run would
   change something.
5. **`plan_lint` prose-matching.** Round 5 gave the lighter work-item
   shape its own small linter and taught archive and `--find` about it.
   `plan_lint` itself still carries ~1800 lines, most of them
   prose-matching for the four-document layout. Round 6 removed three
   format checks and added the Code Map comparison.
6. **Express calibration.** The light guide (~10 production files, ~300
   lines) rests on 28 reviewed items, with few between 200 and 800 lines.
   Revisit it after more of them: escalations mid-way or third review rounds
   mean the guide is too loose, planned items that could have been express
   mean it is too tight.
7. **Retire `fullstack-docs-migration`.** It is a one-time migrator from
   the pre-`changes/` layout. Once no workspace on the old layout remains,
   mark it deprecated and later remove it, so it stops costing upkeep.
8. **Remaining prose duplication.** The consistency test pins key terms
   only. The document-update table still appears in the workspace
   `AGENTS.md` and in `follow-up.md`; if it drifts again, generate one from
   the other.

## How to evaluate a slimming change

Before calling a round done, run it on a real item. Record the result in
that round's entry using the same measures as Round 2's table: first-diff
size, document size, review rounds by kind, confirmation stops, time to
the first code, and which review findings were real defects versus
bookkeeping — plus, for large items, the per-agent token table
from Round 4 (calls, input, cache-read share, average and peak context). A slimming change is a regression if it
removes a check that caught a real defect in the previous measurement.
