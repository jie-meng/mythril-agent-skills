## `review.md` header


### Chinese

```markdown
# 审查：<工作名称>

这里记录查了什么、发现了什么、每条发现怎么了结的。各轮按顺序追加，写完不再改写。
工作项的当前状态看 `plan.md` §摘要。

## 证据核验

plan.md 的每条成功标准一行，首列写它的 `SC<n>` 编号：定方案时先填 `待核验`，各仓库
代码审查时填写证据，收尾时补齐。这里没有行的成功标准就是没人核验的标准——
`plan_lint.py` 会报错。

| 成功标准 | 结果 | 证据 |
|---------|------|------|
| SC1 | ✅ 通过 | <测试结果 / PR 链接 / 截图> |
| SC2 | ❌ 未通过 | <反证依据> |
| SC3 | ⚠️ 跳过 | <测试未运行 — 无框架或无已记录的运行命令> |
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


### Chinese

```markdown
## 方案审查 — 第 <N> 轮 — <date>

**范围**：<整份方案 | 与第 N-1 轮的差异> —— graphify：已用 | 跳过：<理由> | 无

### 需求覆盖

| 需求 | 对应成功标准 | 对应任务 | 状态 |
|------|------------|---------|------|
| REQ1 | SC1 | T2 | 覆盖 |
| REQ2 | — | — | **遗漏** |
| REQ3 | SC2 | T3 | **收窄** — <砍掉了什么，以及由谁裁定> |

### 问题清单

- [P0] <文档/章节> — <问题> — 影响：<会出什么错> — 建议：<如何解决>
- [P1] <文档/章节> — <问题> — 影响：<返工成本> — 建议：<...>

### 结论

<PASS | PASS_WITH_RISKS | NEEDS_FIXES | NEEDS_USER_DECISION> — <总结，写明哪些没能核验>

### 待决策事项（仅 NEEDS_USER_DECISION）

| 决策点 | 选项 | 为何 AI 无法决定 | 是否阻塞 |
|-------|------|----------------|---------|
| <问题> | A / B | <产品或策略选择> | 是/否 |
```

需求覆盖表对 `analysis.md` §需求原文 里的每个 `REQ` 编号各有一行：声明了却没有任何
一轮列出，或引用了未声明的编号，`plan_lint.py` 都会报错。用编号，不要用转述：`R<n>`
是 plan.md 风险表的编号，`REQ<n>` 才是需求的编号。没有改动需求、标准或任务的轮次
可以省略这张表。

结论含义：`PASS`（可直接实施）、`PASS_WITH_RISKS`（无未决 P0/P1，风险
已列明）、`NEEDS_FIXES`（planner 可自行修复的 P0/P1）、
`NEEDS_USER_DECISION`（阻塞项只能由人决定）。`FAIL` 属于代码审查结论，
不适用于方案。

**每条 P0/P1 都要写明处理结果。** 这一轮结束后，orchestrator 在该问题自己的那一行
末尾补上它是怎么了结的；审查代理的原文和结论保持不变：

```markdown
- [P1] <问题> — **已修复**：<改了什么、在哪里>
- [P1] <问题> — **已拒绝**：<为什么这条不成立>
- [P1] <问题> — **转为风险**：R1
```

`转为风险` 用于暂不解决的 P1：它成为 `plan.md` §风险 里的一行。P0 只能修复后再审，
或被拒绝，永远不能转为风险。没有未决的 P0、每条 P1 都写明了处理结果，
`NEEDS_FIXES` 的这一轮就算收口；否则 `plan_lint.py` 会报错。没写处理结果的问题等于
被悄悄丢掉，下一轮按 P0 处理。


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
