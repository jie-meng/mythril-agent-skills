# Review Formats

Sections appended to `review.md` during implementation. Use the language
matching the user's prompt.

<!-- Canonical source. The lang:en and lang:zh marker blocks are split out by
scripts/sync-shared-assets.py into the bundled `review-formats.en.md` and
`review-formats.zh.md`; each skill reads only the one matching the
document language. -->

## What `review.md` holds

What was checked, what was found, and how each finding ended — nothing
else. The item's status is in `plan.md` §Summary, commits are in
`progress.md`, and the reviewer's P2 notes and lists of verified claims stay
in its return: every later reviewer re-reads this file.

Every section carries an artifact prefix, so a reader (and `plan_lint.py`)
can tell a plan-stage verdict from a code-stage one:

```text
# 审查：<工作名称>
## 证据核验                             # Success Criteria → proof (propose seeds it, apply fills it)
## 方案审查 — 第 N 轮 — <date>          # fullstack-propose, Step 4.5
## 设计复核（可选，作者自审，非门禁）    # the author's own pre-check, never a gate
## 代码审查 — <repo> — 第 N 轮 — <date> # fullstack-apply, Step 4
## 跨仓库一致性审查 — <date>            # fullstack-apply, Step 5
```

- Append in this order. Round numbers run 1..N per prefix: plan rounds on
  their own, code rounds per repo.
- A recorded round is history: never renumber, rewrite, or back-fill it. The
  only additions are the outcome on a finding's line and a dated erratum.
- A round has the sections shown below and no others. From a re-review, do
  not copy a check of the settled findings: their outcome is on their line.
- An older item may also hold a status overview, a final verdict, commit
  tables, or Document Sync / Repo Skills lines, and rounds titled
  `## <repo> — Review Round <N>`. Leave them; write new rounds as below.

## Code review round

One section per repo per round, whatever the number of reviewers that
shared it. The reviewer's Evidence rows go into the one Evidence table at
the top of the file, not here.

```markdown
## Code Review — <repo> — Round <N> — <date>

**Scope**: <the repo's whole staged diff | what the fixes changed>

### Findings

- [P0] <path>:<line> — <issue> — impact: <what breaks, for whom>
- [P1] <path>:<line> — <issue> — impact: <rework cost> — **Fixed**: <what changed; the test that proves it>

### Verdict

<PASS | PASS_WITH_RISKS | NEEDS_FIXES | FAIL> — <one line, naming what stays unverified>

### Requirements Coverage

(only when this round implements a requirement a follow-up added)

| Requirement | Covered by criterion | Delivered by task | Status |
|-------------|---------------------|-------------------|--------|
| REQ4 | SC5 | T7 | OK — <the Evidence row's result> |
```



**Requirements Coverage** exists because a requirement added during
implementation never goes back through a plan review: the code round that
implements it carries its coverage row, and `plan_lint.py` counts it like a
plan-review row.

### What each verdict leads to

| Verdict | Action |
|---------|--------|
| `PASS` / `PASS_WITH_RISKS` | Copy the Evidence rows, commit the repo; a risk that stays becomes a row of `plan.md` §Risks |
| `NEEDS_FIXES` | Fix the P0/P1 and write each outcome on the finding's own line. A P0, or a fix nothing mechanical proves → re-review on the minimal brief; otherwise the review is closed |
| `FAIL` | Stop the repo's loop — the approach or the plan is wrong; tell the user |

Outcomes, appended to the finding's line; the reviewer's text and verdict
stay as written:

- `**Fixed**: <what changed; the test that proves it>`
- `**Rejected**: <why the finding does not hold>`
- `**Risk**: R<n>` — only for a P1 the user accepted after the last round; a
  row of `plan.md` §Risks. A P0 never ships that way.

Each round should have **fewer** findings than the one before. A round that
raises more new issues than it closes means the fixes are over-editing —
stop the cycle and take it to the user.

### Repos without version control

There is no diff and no commit to inspect later, so the round also carries
the list of changed files, right after its verdict. It is the only durable
record the team has when they commit the repo by hand.

```markdown
### Changed files (no version control)

| File (relative to repo root) | What changed |
|------------------------------|--------------|
| `src/ui/SettingRobot.cs` | Added unbind confirmation state machine (4 outcome paths); OnDestroy now unregisters the disconnect listener; added `UnbindTimeoutSeconds` constant |
| `assets/strings/en.json` | Added `UNBIND_SEND_FAILED`, `UNBIND_NOT_COMPLETED` keys |
```



- **One row per file** — code, tests, docs, assets, localization tables
  alike; never several files in one row or a list in prose.
- **Paths are relative to the repo root**, never absolute and never a bare
  file name.
- **A reader who cannot run `git diff` understands the change** from the
  description: what was added, modified, or removed, and the key functions,
  states, or constants.
- **Check the list before recording it**, against the developer's report and
  the filesystem. A later error gets a dated erratum in the same section.
- Say whether the review was a self-review, and that the team must commit
  the changes by hand.

## Cross-repo consistency review

Once per multi-repo item, also when nothing was found. Skip it for a
single repo.

```markdown
## Cross-Repo Consistency Review — <date>

**Checked**: API contracts — <result>; shared types — <result>; environment variables — <result>; migrations — <result>; error contracts — <result>; dependency versions — <result>

### Findings

- [P0] <repo-A> ↔ <repo-B>: <contract mismatch> — impact: <what breaks>

### Verdict

<PASS | PASS_WITH_RISKS | NEEDS_FIXES> — <summary>
```

A check that does not apply says `n/a — <reason>`. A successor work item
(`<name>-vN`) adds `backward compatibility — <result>`: what its predecessor
shipped still works, or breaking it is a stated goal in `analysis.md`.


