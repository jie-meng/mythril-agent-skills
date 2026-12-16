## `progress.md`

`progress.md` is a **dated log**, newest entry last: planning, each repo's
completion, user feedback, follow-up edits. One entry per thing finished —
a repo's entry is written once, when its review has closed, and covers the
implementation, the fixes, and the commit. It repeats
neither the current status (`plan.md` §Summary) nor the open tasks
(`plan.md`'s checkboxes). Each entry **opens with a bold result line**
(`**Result**:` / `**结果**：`) — the decision-maker's first line — and
**closes with a process-notes tail** (`（Process notes: …）` /
`（过程记录：…）`) holding AI-workflow detail. Git is the authoritative record
of code changes; this file ties them to decisions.


### Chinese

```markdown
# 进度：<工作名称>

## 变更记录

### <date> — <完成规划 | 发生了什么>

**结果**：<一两句人话：发生了什么、现在状态如何——给决策者的第一行>
- <做了什么、为什么、结果如何>
- <repo>：`<短 sha>` <提交标题>（本条记录产生的每个提交一行）
（过程记录：<子代理运行情况、门禁输出、措辞同步等 AI 工作流细节>）
```


### Successor back-link — `## Successors` table (optional)

The forward link is what always carries the chain forward: the
successor's `**Source**` / `**Predecessor**` points at the archived
predecessor and is written for every successor.

A reverse `## Successors` (English) / `## 后续工作` (Chinese) table can
**additionally** be appended to the predecessor's `progress.md` — but
only if the successor is already known while the predecessor is still
active, i.e. **before** it is archived. Because a successor is normally
planned only *after* archiving, this back-link is best-effort and often
absent. That is fine: archive is final and archived directories are
never edited; discovery relies on the `-vN` naming convention plus the
forward link instead.

---
