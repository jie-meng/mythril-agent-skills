# mythril-agent-skills

<p align="center">
  <img src="docs/assets/banner.webp" width="500" alt="mythril-agent-skills">
</p>

面向多智能体 AI 编程助手的统一技能管理系统。本工具包（以 Python 包形式分发）提供一套精选的可复用技能集合，以及用于在 Github Copilot、Claude Code、Cursor、Codex、Gemini CLI、Cline、OpenClaw、OpenSquilla、Hermes、CodeBuddy、WorkBuddy AI、Pi/DSH（DeepSeek Harness）等工具之间安装、配置和维护技能的集中式 CLI 命令。

[English](./README.md) | 中文

## 什么是 Skill？

Skill（技能）是一个提示词/指令包，用于教 AI 助手如何处理特定类型的任务。可以把它理解为一个专用工具：它有名称、触发描述和详细的操作指令。

根据作用范围和管理方式，技能主要分为两类：

| 特性 | 用户级技能（全局） | 项目级技能（本地） |
| :--- | :--- | :--- |
| **作用范围** | 在你所有项目中均可使用 | 仅限特定项目仓库 |
| **可移植性** | 在同一台机器的不同项目间复用 | 随该项目仓库一起移动 |
| **适用场景** | 通用工具（如 Jira 集成、代码审查、Git 操作、Figma） | 项目专属规则（如自定义 UI 规范、特定构建/部署步骤） |
| **管理方式** | 安装在用户主目录（`~/.claude/skills`、`~/.cursor/skills` 等） | 存放在项目目录内（如 `.claude/skills/`、`.github/skills/`） |
| **版本控制** | 通过本工具包集中管理 | 提交到项目 Git 仓库，供团队共享 |

### 本工具包的定位

**`mythril-agent-skills` 专门用于管理用户级技能。** 它作为集中式 CLI 工具包，负责在你机器上的多个 AI 编程助手之间安装、配置并保持通用技能同步。

对于**项目级技能**，无需使用本安装器。我们推荐使用内置的 **[Skill Creator](./mythril_agent_skills/skills/skill-creator/)** 技能，在项目工作区中直接调用它来生成项目专属技能，然后提交到版本控制系统，让整个团队受益。

## 可用技能

[English](./README.md) | 中文

<details>
<summary><b>Meta</b>（工具类）</summary>
<br>

**[Skill Creator](./mythril_agent_skills/skills/skill-creator/)**

为任意 AI 平台创建/优化技能和提示词，含起草、测试用例生成、评估、基准测试、描述优化。

- **示例：** 帮我创建一个 Cursor skill
- **依赖：** —

</details>

<details>
<summary><b>代码审查</b></summary>
<br>

**[Code Review (Staged)](./mythril_agent_skills/skills/code-review-staged/)**

针对 Git 暂存区变更的上下文感知代码审查，读取相关文件验证。

- **示例：** 审查暂存的代码
- **依赖：** `git` CLI

**[Code Review (Local Branch Diff)](./mythril_agent_skills/skills/branch-diff-review/)**

纯本地 git 操作对比分支差异，无需平台 API，支持任意 git 仓库（GitHub、GitLab、Gitee、Bitbucket 等）。

- **示例：** Review 一下 feat/123 合到 main
- **依赖：** `git` CLI

**[Code Review (GitHub PR)](./mythril_agent_skills/skills/github-code-review-pr/)**

通过 `gh` CLI 对 Pull Request 进行上下文感知代码审查，支持 github.com 和 GitHub Enterprise（任意域名），使用 partial clone + sparse checkout 获取深层仓库上下文。

- **示例：** 审查这个 PR https://github.com/xxx/yyy/pull/100
- **依赖：** `git` CLI, `gh` CLI

</details>

<details>
<summary><b>浏览器自动化</b></summary>
<br>

**[Browser Operator](./mythril_agent_skills/skills/browser-operator/)**

在命令行里一步一步操作网页浏览器。内置的 Playwright CLI 保持一个常驻会话，把页面读成精简文本（元素带稳定的 ref，每次操作后只输出变化），长时间操作也省 token；只有需要看像素时才截图。可以连接你已经打开的 Chrome（或 Edge、Brave）——先在 `chrome://inspect/#remote-debugging` 打开远程调试并点击"允许"——直接读取或操作你正在看的页面；也可以自己启动 Chrome、Edge、Chromium、Firefox 或 WebKit，并支持移动设备模拟。同时支持黑盒 GUI 测试（桌面、移动端 touch、canvas 游戏），输出有证据支撑的测试报告。

- **示例：** 总结一下我在 Chrome 里打开的这个页面 / 帮我在 http://localhost:3000 填一下这个表单 / 帮我在移动端测试一下这个页面
- **依赖：** `node` >= 18、`npm`（通过 `browser.mjs setup` 把 Playwright 装进 skill 缓存）；连接已打开的浏览器需要 Chrome 144+

</details>

<details>
<summary><b>Git & GitHub</b></summary>
<br>

**[Git Repo Reader](./mythril_agent_skills/skills/git-repo-reader/)**

克隆、缓存并阅读任意托管平台的 git 仓库（GitHub、GitLab、Gitee、Bitbucket 等），支持跨会话复用缓存。

- **示例：** 看看这个仓库 https://github.com/xxx/yyy
- **依赖：** `git` CLI

**[GH Operations](./mythril_agent_skills/skills/gh-operations/)**

使用 GitHub CLI (`gh`) 执行 GitHub issue/PR 工作流：读写 issue、查看/创建 PR、添加 PR 评论（含行内 review 评论）。

- **示例：** 看看这个 issue https://github.com/xxx/yyy/issues/18331
- **依赖：** `gh` CLI

**[GitHub PR Create](./mythril_agent_skills/skills/github-pr-create/)**

通过 `gh` CLI 创建 GitHub Pull Request。自动检测 PR 模板，根据代码变更填充内容，支持 GitHub Enterprise。确保从特性分支向正确的目标分支创建 PR。

- **示例：** 帮我提个PR
- **依赖：** `git` CLI, `gh` CLI

</details>

<details>
<summary><b>仓库基建</b></summary>
<br>

**[Repo Baseline](./mythril_agent_skills/skills/repo-baseline/)**

检查代码库的工程化基础设施并补齐缺失项。内置扫描脚本先识别语言与平台，再检查 README、`.gitignore` 是否匹配技术栈（以及误提交的垃圾文件和密钥）、AGENTS.md / CLAUDE.md、lint / 格式化 / 类型检查 / 单元测试及其是否真的被执行、每项检查是否有统一的仓库命令、git hooks 是否提交在 `.githooks/` 并软链接到 `.git/hooks`、CI、工具链版本锁定、lockfile、已停止维护的运行时和过时工具。扫描做不到的判断（README 与 AGENTS.md 是否准确、lint 规则强度、测试质量）由 agent 阅读代码完成；按 must / should / nice 输出缺口，以带推荐项的交互式选择让你挑选要修的内容，执行后重新扫描验证。

- **试试：** 帮我给这个仓库做个体检
- **依赖：** `git` CLI

**[Graphify Setup](./mythril_agent_skills/skills/graphify-setup/)**

一次执行就建好或刷新个人的 [graphify](https://github.com/Graphify-Labs/graphify) 代码图谱，可重复运行：安装或升级 CLI、更新各 AI 工具里的 graphify skill、本地建图（不需要 API key）、重装 git hooks、清理旧快照。不提交任何文件：忽略规则写进 `.git/info/exclude`。自动排除 submodule 和第三方代码，大仓库会先问你跳过哪些目录。先报告状态，并推荐哪些仓库值得建图、哪些可以取消，你同意后才改动。在 fullstack 工作区根目录运行时，处理每个已有图谱的仓库。也可以把某个仓库里的 graphify 清理干净。

- **试试：** 给这个项目搞好 graphify
- **依赖：** `git`，以及 `uv` 或 `pipx`

</details>

<details>
<summary><b>API 集成</b></summary>
<br>

**[Jira](./mythril_agent_skills/skills/jira/)**

通过 Jira REST API（内置 Python 脚本）处理 issue、sprint 和 board 工作流。

- **示例：** 看一下这个 Jira ticket https://yourorg.atlassian.net/browse/PROJ-123
- **依赖：** `ATLASSIAN_API_TOKEN`, `ATLASSIAN_USER_EMAIL`, `ATLASSIAN_BASE_URL`

**[Confluence](./mythril_agent_skills/skills/confluence/)**

通过 Confluence REST API（内置 Python 脚本）处理 page、space、comment 和 label 工作流。

- **示例：** 看一下这个 Confluence 页面 https://yourorg.atlassian.net/wiki/spaces/XX/pages/123
- **依赖：** `ATLASSIAN_API_TOKEN`, `ATLASSIAN_USER_EMAIL`, `ATLASSIAN_BASE_URL`

**[Notion](./mythril_agent_skills/skills/notion/)**

通过 Notion REST API（内置 Python 脚本）以 Markdown 读写页面、搜索、创建/编辑页面、查询 data source、管理 ticket 条目。固定使用 `Notion-Version: 2026-03-11`。

- **示例：** 看一下这个 Notion 页面 https://www.notion.so/My-Page-1234567890abcdef1234567890abcdef
- **依赖：** `NOTION_API_KEY`

**[Trello](./mythril_agent_skills/skills/trello/)**

通过 Trello REST API（内置 Python 脚本）列出看板、列表、标签和成员，查看/搜索卡片，创建、更新、移动和删除卡片，以及管理评论。API Key 与用户 Token 的获取步骤见该 skill 的 README。

- **示例：** 找出 Trello 里关于登录超时的卡片并显示详情
- **依赖：** `TRELLO_API_KEY`, `TRELLO_API_TOKEN`

**[Jenkins](./mythril_agent_skills/skills/jenkins/)**

操作任意 Jenkins 实例（内置 Python 脚本）——带参数触发构建并等待完成（感知队列）、查看状态与流水线 stage 进度、tail/跟踪 console 日志、中止构建。支持自签名 TLS。

- **示例：** 触发 robo-server-build 并等它跑完
- **依赖：** `JENKINS_URL`, `JENKINS_USER`, `JENKINS_API_TOKEN`

**[Figma](./mythril_agent_skills/skills/figma/)**

从 Figma 文件提取设计规格用于实现，涵盖布局、颜色、字体、组件规格，遇到 Figma 链接自动触发。

- **示例：** 这个 Figma 设计是什么样子 https://figma.com/file/xxx
- **依赖：** `FIGMA_ACCESS_TOKEN`

**[Glean](./mythril_agent_skills/skills/glean/)**

通过 Glean CLI (`glean`) 搜索公司知识库、与 Glean AI 对话以及执行完整 API 操作。涵盖搜索、对话、AI Agent、文档、合集、快捷方式、置顶等功能。

- **示例：** glean search "请假政策"
- **依赖：** `glean` CLI

</details>

<details>
<summary><b>数据处理</b></summary>
<br>

**[Excel](./mythril_agent_skills/skills/excel/)**

通过内置 Python 脚本（基于 openpyxl）读取、写入、搜索和操作 Excel 工作簿（.xlsx）。支持单元格/区域读写、搜索、工作表/列/行操作、样式设置、合并单元格、冻结窗格、自动筛选、CSV 转换，写操作默认保存为带时间戳的副本以保护原文件。

- **示例：** 读一下 report.xlsx 的前 20 行
- **依赖：** `openpyxl`（通过 pip 自动安装）

**[PDF](./mythril_agent_skills/skills/pdf/)**

通过内置 Python 脚本读取、提取和操作 PDF 文件。支持文本提取、表格提取（markdown/JSON/CSV）、元信息查看、PDF 转图片、合并、拆分、旋转、提取嵌入图片和解密。

- **示例：** 读一下 document.pdf 的内容
- **依赖：** `pypdf`、`pdfplumber`（通过 pip 自动安装）；`pypdfium2`（可选，用于 PDF 转图片）

**[Word](./mythril_agent_skills/skills/word/)**

通过内置 Python 脚本读取、提取和查看 Word 文档（.docx/.docm）。支持带标题识别的文本提取、表格提取（markdown/JSON/CSV）、元信息查看、嵌入图片提取，以及整篇转换为 Markdown。

- **示例：** 把 spec.docx 转成 Markdown
- **依赖：** `python-docx`（通过 `pip install mythril-agent-skills[word]` 安装）

**[Markdown to PDF](./mythril_agent_skills/skills/md-to-pdf/)**

将 Markdown 文件转换为 PDF，支持目录生成、自定义 CSS 样式、纸张大小选择和元数据设置。基于 markdown-pdf（markdown-it-py + PyMuPDF）。

- **示例：** 把 README.md 转成 PDF
- **依赖：** `markdown-pdf`（通过 `pip install mythril-agent-skills[md-to-pdf]` 安装）

**[QR Code](./mythril_agent_skills/skills/qrcode/)**

将文本/URL 编码为二维码图片（PNG/SVG，可设置颜色、纠错级别、终端预览），或从图片中解码二维码得到文本——支持单图多码、批量解码、JSON 输出，按需识别其他条形码格式。基于 segno + zxing-cpp（无需安装原生 zbar）。

- **示例：** 把 https://example.com 转成二维码 / screenshot.png 里的二维码是什么内容？
- **依赖：** `segno`、`zxing-cpp`、`pillow`（通过 `pip install mythril-agent-skills[qrcode]` 安装）

</details>

<details>
<summary><b>媒体处理</b></summary>
<br>

**[ImageMagick](./mythril_agent_skills/skills/imagemagick/)**

通过 ImageMagick CLI 处理图片，支持缩放、格式转换、裁剪、缩略图、特效、水印、批量处理和元数据提取。

- **示例：** 把 photo.jpg 缩放到 800x600
- **依赖：** `magick` CLI

**[FFmpeg](./mythril_agent_skills/skills/ffmpeg/)**

通过 FFmpeg CLI 处理视频和音频，支持转码、格式转换、裁剪、合并、缩放、压缩、提取音频/字幕、GIF 创建，以及音频格式转换（MP3、WAV、PCM、OGG、AAC、FLAC、OPUS）。

- **示例：** 把 video.mov 转成 mp4
- **依赖：** `ffmpeg` CLI

</details>

<details>
<summary><b>设备自动化</b></summary>
<br>

**[Android Screen Reader](./mythril_agent_skills/skills/android-screen-reader/)**

通过 adb 读取已连接 Android 设备的当前屏幕。优先使用 UI 层级获取精确文本，再在需要时使用临时截图，并在分析完成后立即删除。

- **示例：** 读一下我手机当前屏幕上有什么
- **依赖：** `adb` CLI

**[iOS Screen Reader](./mythril_agent_skills/skills/ios-screen-reader/)**

在 macOS 上读取已连接 iPhone/iPad（USB 或 Wi-Fi 配对）或已启动 iOS 模拟器的当前屏幕。通过 Xcode 的 `devicectl` / `simctl` 截图；模拟器上可选用 AXe 读取无障碍树获取精确文本。临时文件放在统一缓存目录，分析完成后立即删除。

- **示例：** 看一下我 iPhone 现在屏幕上是什么
- **依赖：** Xcode 15+（`xcrun`），仅 macOS；模拟器可选 `axe`

</details>

<details>
<summary><b>内容创作</b></summary>
<br>

**[Image Reference](./mythril_agent_skills/skills/image-reference/)**

在 Markdown 文档中引用指定图片——将图片复制到文档同路径下的 `<文档名>.assets/` 目录并插入引用链接，复刻 nvim 的粘贴图片工作流。当来源文件名缺失或杂乱时，会根据图片内容自动生成简洁的 slug 文件名（如 `mobile-arch.png`）。

- **示例：** 把这个图加进文档 / Put this image in the doc
- **依赖：** —

</details>

<details>
<summary><b>项目规划</b></summary>
<br>

**[Story Point Estimate](./mythril_agent_skills/skills/story-point-estimate/)**

使用斐波那契数列对软件开发工作量的估算。接受任意形式的输入（文本、文档、图片、截图、PPT），以 Tech Lead 视角分析功能与非功能需求（CFR），赋予斐波那契点数（1/2/3/5/8/13/20/40/100）并附理由，采用透明的 Buffer 策略，输出带自动求和公式的 XLSX 工作簿。不清晰的内容必追问——绝不臆断。

- **示例：** 帮我估算一下这个需求 [粘贴或上传]
- **依赖：** `openpyxl`（通过 pip 自动安装）

</details>

<details>
<summary><b>产品 / UX</b></summary>
<br>

**[User Journey](./mythril_agent_skills/skills/user-journey/)**

通过自然语言对话，为产品经理和业务分析师起草用户旅程地图和低保真线框图。生成自包含的工作区：`JOURNEY.md`（业务+mermaid 流程图）、`journey.json`（结构化数据）、`DESIGN.md`（视觉风格，Google 开源规范）与零依赖的 HTML/CSS/JS 预览（含 Map / Stage / Presenter 三视图）。不需要任何构建步骤——双击 `index.html` 即可在浏览器中打开。Session 中断后只需把工作区路径告诉 AI，它就能完整恢复上下文继续工作。

- **示例：** 画一份外卖小程序首单引导的用户旅程
- **依赖：** `git` CLI（可选，用于工作区版本历史）

</details>

<details>
<summary><b>全栈工作区</b></summary>
<br>

**[Fullstack Init](./mythril_agent_skills/skills/fullstack-init/)**

初始化或更新多仓库全栈工作区，统一 AI 上下文。创建带有自动生成仓库表的 AGENTS.md、独立 git 仓库的文档目录、五个工作区 Agent（planner/plan-reviewer/dev/code-reviewer/debugger）、changes/ 工作跟踪结构，以及 Docs-Code Lockstep 规则——代码每改一次，描述它的文档就在同一轮里跟着更新。仓库、文档或技能更新后可以放心重跑：三方合并会带入模板更新、保留你自己的修改，真正冲突的内容放到一边等你手工合并。

*工作区配置。* `fullstack-init` 把工作区设置存在根目录的 `fullstack.json` 里。重新运行时会补上新增的配置项，已保存的值保持不变，所以旧工作区重跑一次 init 就能用上新设置。新版本改名或废弃了工作区里已有的东西（文件、配置项）时，init 会先执行待处理的*布局迁移*，并在报告里列出来；在那之前，其他 fullstack 技能会停下来，提示你重跑 init。

| 配置项 | 取值（第一个为默认） | 作用 |
|---|---|---|
| `docs_dir` | `central-docs` | 共享文档仓库的目录名 |
| `github_repos` | `false` / `true` | `fullstack-apply` 和 `fullstack-express` 是否用 `gh` 创建 PR |
| `readme_lang` | `en` / `zh` | 生成的工作区 `README.md` 用哪种语言 |
| `express_commit_target` | 未设置 / `branch` / `trunk` | `fullstack-express` 提交到哪里。`branch`：开功能分支并提 PR；`trunk`：直接提交到各仓库的默认分支，不提 PR（适合 trunk-based 团队）。设置后只展示、直接采用，未设置时每次都问。`fullstack-apply` 总是开功能分支 |
| `expose_repo_skills` | `[]` / `["api/db-migrate"]` | 要挂载为工作区原生技能的仓库技能；用 `./fullstack.py skills` 选择（见下方“工作区技能”） |
| `secrets_id` | 自动生成 | 本工作区对应哪个凭证存储（见下方“工作区凭证”）；移动工作区后保持不变 |
| `layout_version` | 由 init 写入 | 本工作区已完成的最后一次布局迁移（见上文）；不要修改 |

*工作区凭证。* agent 需要使用、但不能看到的凭证（API key、密码、token）存放在工作区**之外**的用户级存储里，每个工作区一个：`<数据目录>/mythril-skills/secrets/<secrets_id>/credentials.ini`（macOS 为 `~/Library/Application Support`，Linux 为 `~/.local/share`，Windows 为 `%APPDATA%`）。格式是 INI：每个服务或环境一个 `[group]`，`KEY = value` 中的 KEY 就是环境变量名，带点的组会继承（`[db.dev]` 以 `[db]` 为基础）。你在终端里填写：`./fullstack.py secrets edit` 用 nvim 或 vim 打开，不留 swap、undo、viminfo 副本；`set <group> <KEY>` 隐藏输入一个值；`manage` 是管理所有工作区存储的 curses 界面（新增、修改、删除、复制、临时查看 5 秒）。agent 能用的命令从不输出值：`list` / `check` 只显示名字、是否已填和长度；`require` 加上空 key 等你填；`run <group> -- <命令>` 以环境变量传值并对输出脱敏；`env-file` 给读取 dotenv 文件的应用写一个被 git 忽略的文件；`cat`、`check-file`、`scan --staged <repo>` 在不显示值的前提下读文件、检查提交。init 还会在工作区的 `.claude/settings.json` 里禁止 Claude Code 读取存储和 `env-file` 写出的文件，任何权限模式下都生效；`AGENTS.md` 的 *Workspace Secrets* 一节把规则告诉每个 agent。这些措施防的是意外，防不住存心要读文件的 agent。项目结束后用 `skills-secrets` 删除它的存储（见“CLI 命令”）。

要改设置，可以直接编辑 `fullstack.json`，也可以带参数重跑 init。例如“重新运行 fullstack init，让 express 直接提交到主干”会传入 `--express-commit-target trunk`；`--github` / `--no-github` 和 `--lang` 同理。

*工作区技能。* 在工作区根目录打开的 agent 只能看到根目录自己的 `.agents/skills/`（Claude Code 是 `.claude/skills/`）。`fullstack-init` 按共享范围给技能安排位置：

| 放在哪里 | 与谁共享 | agent 怎么看到它 |
|---|---|---|
| `.agents/skills/<name>/`（真实目录） | 只在本机 | 原生技能 |
| `<docs-dir>/.agents/skills/<name>/` | 团队，随文档仓库共享 | 原生技能：init 以相对 symlink 挂载到 `.agents/skills/` |
| `<repo>/.agents/skills/<name>/` | 该仓库的团队 | 索引写进工作区 `AGENTS.md`，按需读取；只有用 `./fullstack.py skills` 选中的才挂载为原生技能 |

init 还会建立 `.claude/skills` → `.agents/skills` 链接。它只管理自己建的链接：本地目录和团队技能同名时本地优先，init 只报告不覆盖。拉取到新的团队技能后，重新运行 init 即可挂载。

*工作区命令行工具。* init 会在工作区根目录放一个可执行的 `fullstack.py`（每次 init 都会更新，不要手工修改）。`./fullstack.py skills` 先列出在 `.agents/skills/` 里有技能的仓库，选一个后用空格勾选技能、回车保存；配置、链接和 `AGENTS.md` 里的标记会一起更新，新开 agent 会话后生效。源技能被删除后，下次运行这个命令或 init 时会清掉失效的链接。Windows 上用 `python fullstack.py skills`，需要先安装 `windows-curses`；没有创建 symlink 的权限时会改用目录联接（junction）。

*git 预检。* 任何 fullstack 技能在开分支或提交之前，都会先检查要改动的每个仓库：从远端（`origin/HEAD`）读取真实的默认分支，不靠猜 `main` / `master`。不在默认分支上，或代码仓库有未提交的改动时，会告诉你并询问怎么处理，绝不擅自 stash、丢弃或切换分支。默认分支干净时只用 fast-forward 拉取；本地和远端已经分叉时会停下，不会自动合并。文档仓库做同样的检查，但有未提交的文件不会中断：先拉取，提交时只加入技能自己写的文件。

- **示例：** 初始化全栈工作区
- **依赖：** `git` CLI

**[Fullstack Explore](./mythril_agent_skills/skills/fullstack-explore/)**

在多仓库全栈工作区中做只读知识探索。回答架构问题、定位实现、解释跨仓库关系。有 graphify 知识图谱时自动使用，查询更省 token。

- **示例：** 哪个仓库负责用户认证？
- **依赖：** 工作区需先通过 `fullstack-init` 初始化

**[Fullstack Brief](./mythril_agent_skills/skills/fullstack-brief/)**

把整个工作区、单个仓库或用户指定目录的完整上下文导出为**一份**自包含、面向 AI 优化的 Markdown 简报——粘贴到网页 AI（ChatGPT、Claude.ai、Gemini）里继续讨论方案，节省本地 CLI 的 token。允许 mermaid 图，不引用本地文件/图片，强制脱敏密钥，写入前确认目标路径。你指定了目录或主题时，以你的指定为准，不走自动识别。

- **示例：** 导出一份上下文简报，我要去 ChatGPT 上讨论
- **依赖：** 一个 git 仓库，或通过 `fullstack-init` 初始化的工作区

**[Fullstack Issue Create](./mythril_agent_skills/skills/fullstack-issue-create/)**

在问题一时无法立项时先把它记录下来。把现象/bug 连同原始证据（`log/`）沉淀到 docs 仓库的 `issues/` 目录——目录位置即状态（`issues/` 下活跃、`issues/archive/` 下关闭），无需维护任何 Status 字段。一个 skill、两个操作（create / update）；关闭交给 `fullstack-issue-archive`。`fullstack-propose` 立项时引用并关闭 issue。

- **示例：** 先记个 issue：4G 突发时电压跌落，以后再排查
- **依赖：** 工作区需先通过 `fullstack-init` 初始化

**[Fullstack Issue Archive](./mythril_agent_skills/skills/fullstack-issue-archive/)**

把 issue 目录移入 `issues/archive/` 来关闭它——移动即关闭，目录名保持不变。四种关闭方式：`proposed`（已立项）、`resolved`（直接修好、无需立项——简单修复的常用路径）、`wontfix`、`merged`。能根据路径或上下文自动判断目标是 issue 还是工作项，是工作项时交给 `fullstack-archive`。拒绝糊里糊涂关闭未解决的问题：`resolved` 必须有修复指针 + 验证证据，否则保持活跃或按 `wontfix` 关闭。

- **示例：** 关闭 issue：4G 突发时电压跌落
- **依赖：** 工作区需先通过 `fullstack-init` 初始化；`issues/` 下有活跃 issue

**[Fullstack Propose](./mythril_agent_skills/skills/fullstack-propose/)**

在多仓库全栈工作区中规划新工作项。用一条消息列出涉及的仓库、工作项名称和档位，并一次问完仍未确定、会影响方案的问题（最多五个，每个都附推荐答案、具体例子和答错的代价，用大白话写）。回答记入澄清记录，作为方案审查的需求基准；说“拷问我”可以开启逐轮深入追问。随后设计方案并写出工作跟踪文档（analysis/plan/progress/review + Success Criteria）：结论先行，术语首次出现时解释，并附一段看得懂、能据此拍板的摘要。每份方案都会由独立的 `plan-reviewer` 子 Agent 对照原始需求审查——不可实施或描述不充分的方案在写代码之前就被拦下，而不是拖到集成阶段。档位分两部分判断：规模决定方案和代码由谁来写（主 agent，或 planner 和 developer 子 Agent），风险决定最多审几轮。深度模式先做有时限的 spike 验证未知项——实验和结论留在同一个工作目录里，交给 apply 时无需重写。

- **示例：** 规划 OAuth2 PKCE 支持；spike 试试能不能迁移到 GraphQL
- **依赖：** 工作区需先通过 `fullstack-init` 初始化

**[Fullstack Apply](./mythril_agent_skills/skills/fullstack-apply/)**

在多仓库全栈工作区中实现已规划的工作项。按依赖顺序逐仓库实现，委派给工作区 Agent，对照方案的 Success Criteria 审查，创建 PR，并收尾工作跟踪文档。每个仓库提交前做一次独立代码审查；只有改动大到一次审不完的仓库，才先单独审高风险的部分（共享契约、数据迁移、鉴权）。每一轮改动代码——包括实现完成后追加的修复——都会更新 Code Map 和因此过时的文档；工作项的当前状态只写在一处：`plan.md` 的摘要。每个仓库总是使用功能分支。开分支前会检查各仓库的 git 状态并列成一张表，然后直接开始；只有需要你决定时才停下来问，比如有未提交的文件，或与方案不一致。轻量改动——已理解清楚、规模小、不改契约，涉及一个或多个仓库都可以——交给 `fullstack-express`。

- **示例：** 帮我在工作区里做这个 Jira 卡
- **依赖：** 工作区需先通过 `fullstack-init` 初始化；先由 `fullstack-propose` 规划

**[Fullstack Express](./mythril_agent_skills/skills/fullstack-express/)**

一个 skill 跑完一次轻量改动——根因已查清的 fix、小功能或小重构，涉及一个或多个仓库都可以——不写四份规划文档，也不做多轮方案审查和代码审查，但仍然留下记录。确认一次后，它在 `changes/<type>/<name>/` 下写一份 `record.md`（需求原文、根因或现状、带 mermaid 图的方案、成功标准、代码地图）。默认随后停下，给出 record 的本地文件路径供你审阅，你同意后才开始写代码；也可以选择一口气做完。无论哪种方式，需求里没定下来的决定都会停下来问你，绝不自行假设。接着它实现改动、做一次独立代码审查、提交并开 PR，再把验证结果补进记录。之后工作项停在「待验收」：测试中发现的问题在同一流程里修；你验收通过后，由 `fullstack-archive` 像其他工作项一样归档。确认时会让你选择留记录（推荐）还是无痕修复——无痕修复只留提交信息，相当于原来的 quick fix。提交到哪里由 `fullstack.json` 的 `express_commit_target` 决定：开功能分支并提 PR，或者直接提交到默认分支（适合 trunk-based 团队）；没有设置时，同一次确认会问你，见 Fullstack Init 下的“工作区配置”。仓库数量不影响走哪条路：跨多个仓库的改动会在每个仓库用同一个分支名执行各自的 git 步骤，每个仓库开一个互相链接的 PR，并由一次审查覆盖所有仓库。需要升级到 `fullstack-propose` 的是复杂度——改契约或 schema，或者改动大到一次审查读不完——propose 会把 record 并入四份文档。

- **示例：** 根因已经清楚了，直接修；走快速流程：设置页默认字号改成 16
- **依赖：** 工作区需先通过 `fullstack-init` 初始化

**[Fullstack Archive](./mythril_agent_skills/skills/fullstack-archive/)**

把已完成的工作项目录——规划型（四份文档）或 express（一份 `record.md`）——移动到 `changes/archive/YYYY-MM-DD-<type>-<name>/`。归档这个动作本身就是"完成"状态——无需维护任何 Status 字段。拒绝归档未完成的工作：Success Criteria 未通过、代码审查还有未处理的发现，或 express 工作项尚未经你验收时，必须先解决，或显式确认并留痕。

- **示例：** 归档暗色模式功能
- **依赖：** 工作区需先通过 `fullstack-init` 初始化

**[Fullstack Docs Migration](./mythril_agent_skills/skills/fullstack-docs-migration/)**

把旧版 fullstack 文档仓库（顶层 feat/fix/refactor/spike 结构 + Status 字段）迁移到新的 changes/ 结构。整理工作目录、把 spike 并入对应实现目录、归档已完成工作、输出迁移报告。只需要提供文档仓库路径。

- **示例：** 迁移 path/to/docs 这个文档仓库
- **依赖：** 旧版 fullstack 初始化的文档仓库

</details>

---

## 快速开始

直接使用本仓库提供的技能：

<details>
<summary>方式 A：通过 pip 安装</summary>

如果只想安装并使用现成的技能，从这里开始。
从 PyPI 安装，无需克隆仓库：

```bash
pip install mythril-agent-skills
```

升级到最新版本：

```bash
pip install -U mythril-agent-skills
```

安装后提供五个命令：

| 命令 | 描述 |
|---|---|
| `skills-setup` | 交互式安装器 — 选择 AI 工具和要安装的技能 |
| `skills-cleanup` | 交互式卸载器 — 按技能从所有工具中一次删除，或先选工具再选技能 |
| `skills-check` | 依赖检查器 — 验证并配置所需的 CLI 工具和 API 密钥 |
| `skills-clean-cache` | 缓存清理器 — 删除技能运行时产生的临时文件 |
| `skills-secrets` | 凭证清理器 — 查看并删除 fullstack 工作区的凭证存储 |

**安装技能：**

```bash
skills-setup              # 交互式：选择工具，再选择技能
skills-setup .cursor      # 直接指定目标：跳过工具选择步骤
```

**移除技能：**

```bash
skills-cleanup
```

**检查依赖：**

```bash
skills-check                    # 交互式：选择要检查的技能
skills-check gh-operations jira figma  # 检查指定技能
```

**清理缓存临时文件：**

```bash
skills-clean-cache          # 交互式：列出缓存内容，确认后删除
skills-clean-cache --force  # 直接删除，不询问确认
skills-clean-cache --repos  # 交互式：选择要删除的仓库
```

**项目结束后删除工作区凭证：**

```bash
skills-secrets               # 交互式：勾选存储，回车删除
skills-secrets --list        # 列出所有存储：在用或无引用，只显示数量
skills-secrets --prune       # 删除所有没有工作区引用的存储（先确认）
```

工作区的 `fullstack.json` 指向某个存储时，它就是“在用”；工作区被删除、或配置指向了别的存储后，它就是“无引用”。删除存储时，`env-file` 复制到该工作区文件里的值也会一并清除，且无法恢复；工作区若还在，下次运行 `fullstack-init` 会新建一个空存储。

检查器将会：
- 无参数运行时启动交互式 UI 让你选择技能
- 检测缺失的 CLI 工具（如 `gh`）并提供自动安装选项
- 提示输入缺失的 API 密钥/Token 并保存到 shell 配置文件
- 验证认证状态（如 `gh auth status`）

</details>

<details>
<summary>方式 B：Claude Code 插件市场</summary>

如果你使用 [Claude Code](https://code.claude.com/)，可以通过[插件市场](https://code.claude.com/docs/en/plugin-marketplaces)安装技能，无需 pip。另见：[发现和安装插件](https://code.claude.com/docs/en/discover-plugins)。

添加市场：
```bash
/plugin marketplace add jie-meng/mythril-agent-skills
```

一键安装所有技能：

```bash
/plugin install all-skills@mythril-agent-skills
```

或按需安装单个技能：

```bash
/plugin install figma@mythril-agent-skills
/plugin install jira@mythril-agent-skills
/plugin install github-code-review-pr@mythril-agent-skills
```

你可以使用 `/plugin discover` 交互式地发现并安装插件：

<p align="center">
  <img src="docs/assets/cc-plugin-usage.webp" width="600" alt="添加市场并安装插件">
</p>

<details>
<summary>全部可用插件</summary>

| 插件 | 描述 |
|---|---|
| `all-skills` | 全部技能包（共 40 个） |
| `skill-creator` | 为任意 AI 平台创建/改进技能和提示词 |
| `code-review-staged` | 暂存区代码审查 |
| `branch-diff-review` | 本地分支差异代码审查 |
| `github-code-review-pr` | 通过 GitHub CLI 审查 PR |
| `browser-operator` | 操作网页浏览器 — 连接你已打开的 Chrome 或自行启动；读取、点击、输入、测试 |
| `git-repo-reader` | 克隆、缓存并阅读任意 git 仓库 |
| `gh-operations` | GitHub CLI 操作（issue 和 PR） |
| `github-pr-create` | 通过 `gh` 创建 GitHub PR——识别 PR 模板，根据代码变更填写内容 |
| `repo-baseline` | 检查代码库工程化基建并补齐——gitignore、AGENTS.md、lint、单测、git hooks、CI |
| `graphify-setup` | 建好或刷新个人的 graphify 代码图谱（不提交）——单个仓库或整个 fullstack 工作区 |
| `jira` | Jira REST API 集成 |
| `confluence` | Confluence REST API 集成 |
| `notion` | Notion REST API 集成 — 页面、data source、ticket 条目 |
| `jenkins` | Jenkins REST API 集成 — 触发/等待构建、状态、stage 进度、console 日志、中止 |
| `figma` | 提取 Figma 设计规格 |
| `glean` | Glean CLI 企业知识搜索与 AI 对话 |
| `excel` | 读取、写入、搜索和操作 Excel 工作簿（.xlsx） |
| `pdf` | 读取、提取和操作 PDF 文件 |
| `word` | 读取、提取和查看 Word 文档（.docx） |
| `md-to-pdf` | 将 Markdown 文件转换为 PDF |
| `qrcode` | 文本编码为二维码图片，或从图片解码二维码为文本 |
| `imagemagick` | 通过 ImageMagick CLI 处理图片 |
| `ffmpeg` | 通过 FFmpeg CLI 处理视频和音频 |
| `android-screen-reader` | 通过 adb 读取已连接 Android 设备的当前屏幕 |
| `ios-screen-reader` | 通过 Xcode 工具读取已连接 iOS 设备或已启动模拟器的当前屏幕 |
| `image-reference` | 在 Markdown 文档中引用指定图片——`<文档名>.assets/` + 基于内容的 slug 命名 |
| `user-journey` | 通过自然语言起草用户旅程地图与低保真线框图——HTML/CSS 工作区，Map/Stage/Presenter 三视图 |
| `story-point-estimate` | 斐波那契点数估算——任意输入、CFR 覆盖、Buffer 策略、XLSX 输出 |
| `fullstack-init` | 初始化多仓库全栈工作区 |
| `fullstack-explore` | 全栈工作区只读知识探索 |
| `fullstack-brief` | 将工作区/仓库/指定目录的上下文导出为一份面向网页 AI 的简报 |
| `fullstack-issue-create` | 把暂无法立项的问题连同 log/ 证据记录或更新到 docs 仓库的 issues/ 目录 |
| `fullstack-issue-archive` | 把 issue 移入 issues/archive/ 关闭——proposed / resolved / wontfix / merged |
| `fullstack-propose` | 规划工作项 + Success Criteria；先验证未知项（spike）；交付前经独立方案审查 |
| `fullstack-apply` | 在全栈工作区中实现已规划的工作项 |
| `fullstack-express` | 一份 record.md 跑完轻量改动（fix / feat / refactor，可跨仓库），再等用户验收 |
| `fullstack-archive` | 把已完成工作项归档到 changes/archive/ |
| `fullstack-docs-migration` | 把旧版文档仓库迁移到 changes/ 结构 |

</details>

后续更新：

```bash
/plugin marketplace update mythril-agent-skills
```

卸载单个插件：

```bash
/plugin uninstall figma@mythril-agent-skills
```

移除整个市场（同时卸载所有已安装的插件）：

```bash
/plugin marketplace remove mythril-agent-skills
```

> **提示：** 此方式仅将技能安装到 Claude Code，不包含 CLI 命令（如 `skills-setup`、`skills-cleanup`、`skills-clean-cache`）。如需完整工具包支持（多工具安装、依赖检查、缓存管理），请使用方式 A。

</details>

或自定义技能：

<details>
<summary>方式 C：自定义技能（GitHub Fork 或独立克隆）</summary>

如果想自定义技能并维护自己的仓库，有两种等效方式：

- **GitHub fork**（保持与 github.com 上游的关联）
- **独立克隆**（完全脱离上游，可托管在任意平台）

选择以下一种方式进行初始化，然后按照后面的共用步骤操作。

**方式 A — GitHub Fork（与上游保持关联）：**

```bash
# 在 GitHub 上 Fork，然后克隆你的 Fork：
git clone https://github.com/<your-username>/mythril-agent-skills.git
cd mythril-agent-skills
```

**方式 B — 独立克隆（与上游脱钩，可用于非 GitHub 平台）：**

```bash
# 1. 克隆原始仓库
git clone https://github.com/jie-meng/mythril-agent-skills.git
cd mythril-agent-skills

# 2. 与上游脱钩（删除 .git，创建全新仓库）
python3 scripts/init-fork.py

# 3. 按照屏幕提示将代码推送到新的远程仓库
```

初始化脚本将会：
- 删除 `.git` 历史记录（切断与上游的关联）
- 执行 `git init`（空仓库 — 你自己创建第一个 commit）
- 可选：重命名根目录

> **警告**：此操作不可逆，仅执行一次。请在全新克隆的副本上运行。

**两种方式的共用步骤：**

直接运行脚本，无需安装：

```bash
python3 scripts/skills-setup.py       # 交互式安装器
python3 scripts/skills-cleanup.py     # 交互式卸载器
python3 scripts/skills-check.py       # 依赖检查器
```

**与上游保持同步（可选）：**

- **方式 A（GitHub fork）**：使用 GitHub 内置的 **"Sync fork"** 按钮
- **方式 B（独立克隆）**：使用内置同步脚本（见下方）

```bash
python3 scripts/sync-upstream.py              # 交互式同步
python3 scripts/sync-upstream.py --dry-run     # 仅预览变更
python3 scripts/sync-upstream.py --force        # 直接应用，不询问确认
```

同步脚本只处理上游已存在的技能。**你自定义的、名称唯一的技能永远不会被覆盖** — 无需任何配置。

只有当你需要防止某个**上游技能**被覆盖时，才在 `.sync-upstream.json` 中使用 `exclude_skills`（例如：你在本地修改过 `jira`，或者想保护一个自定义技能名，以防上游未来新增同名技能）：

```json
{
  "exclude_skills": ["jira"]
}
```

完整指南请参阅 **[docs/FORK-SYNC.md](./docs/FORK-SYNC.md)**。

- 如果你**只新增名称唯一的自定义技能**，效果最佳 — 不会产生冲突
- 如果你**修改过上游技能**（如自定义了 `jira`），同步时可能出现需要手动解决的合并冲突

</details>

---

## 安装器工作原理

`skills-setup` 命令会引导你完成两个交互式界面：

1. **选择 AI 工具** — 选择要将技能安装到哪些工具
2. **选择技能** — 选择要安装哪些技能

技能选择界面分为两个部分：**Builtin Skills**（包内置技能）和 **Local Skills**（当前目录发现的技能）。详情见[安装本地技能](#安装本地技能)。

```
Select skills to install:
Up/Down move | Space toggle | a all/none | Enter confirm | q quit

  [x]  Select All / Deselect All
  ------------------------------------
  Builtin Skills (16)
  [x]  branch-diff-review
  [x]  code-review-staged
  [x]  figma
  [x]  image-reference
  ...
  Local Skills (2)  [my-skills/]
  [x]  my-custom-skill
  [x]  jira  (overrides builtin)

  18/18 selected
```

未在你机器上安装的工具将以灰色显示并标注 `[-]`，无法被选中。

安装完成后，对于需要外部依赖（CLI 工具或 API Token）的内置技能，`skills-check` 会自动运行。本地技能不参与此检查——其依赖管理由用户自行负责。

### 安装本地技能

当你在某个包含技能子目录（任意非隐藏的、含有 `SKILL.md` 文件的子目录）的目录下运行 `skills-setup` 时，安装器会自动发现这些**本地技能**。这让你可以轻松安装下载的第三方或自定义技能集合：

```bash
# 克隆第三方技能仓库或你自己的自定义技能集合
git clone https://github.com/someone/my-custom-skills.git
cd my-custom-skills

# 在该目录内运行 skills-setup
skills-setup
```

安装器会扫描当前目录的直接子目录，并将发现的技能以单独的 **Local Skills** 部分展示在内置技能下方。

**冲突处理：** 如果某个本地技能与内置技能同名，它会以醒目颜色高亮显示，并附有 `(overrides builtin)` 说明。同时安装时，内置技能先安装、本地技能后安装——因此本地版本将覆盖内置版本。

**依赖检查：** 安装完成后，`skills-check` 仅对内置技能运行。本地技能的依赖管理（安装所需 CLI 工具、API 密钥等）由用户自行负责。

### 支持的工具及技能路径

所有配置目录均相对于用户主目录（macOS/Linux 为 `~`，Windows 为 `%USERPROFILE%`）。

| # | 工具 | 技能路径 |
|---|---|---|
| 1 | Copilot CLI / VS Code | `~/.copilot/skills/` |
| 2 | Claude Code | `~/.claude/skills/` |
| 3 | Cursor | `~/.cursor/skills/` |
| 4 | Codex | `~/.codex/skills/` |
| 5 | Gemini CLI | `~/.gemini/skills/` |
| 6 | Qwen CLI | `~/.qwen/skills/` |
| 7 | Opencode | `~/.config/opencode/skills/` |
| 8 | Grok CLI | `~/.grok/skills/` |
| 9 | OpenClaw | `~/.openclaw/skills/` |
| 10 | OpenSquilla | `~/.opensquilla/skills/` |
| 11 | Hermes | `~/.hermes/skills/` |
| 12 | CodeBuddy | `~/.codebuddy/skills/` |
| 13 | WorkBuddy AI | `~/.workbuddy-ai/skills/` |
| 14 | Cline | `~/.cline/skills/` |
| 15 | Pi/DSH | `~/.agents/skills/` |

### 卸载已安装的技能

```bash
skills-cleanup              # 先询问选择方式（默认按技能）
skills-cleanup --by-skill   # 跨所有工具选择技能
skills-cleanup --by-tool    # 先选工具，再选其中的技能
```

第一个界面询问选择方式：

- **按技能**（默认）— 汇总所有支持的工具用户目录下已安装的技能，去重后按字母顺序列出（内置技能在前，其他在后），并标出每个技能装在哪些工具里。选中的技能会从这些工具中一次性全部删除，适合清理改名或废弃的旧技能。
- **按工具** — 先选择工具目录，再选择每个工具下的技能。

```
Select skills to remove from every tool that has them:
Up/Down move | Space toggle | a all/none | gg/G top/bottom | Enter confirm | q quit

  [ ]  Select All / Deselect All
  ------------------------------------
  Builtin Skills (2)
    [ ]  figma        Claude Code, Cursor
    [ ]  jira         Claude Code
  Other Skills (1)
    [x]  web-tester   Claude Code, Cursor, Codex

  1/3 skills selected — 3 directories will be removed
```

以符号链接方式安装的技能只删除链接本身，不会删除它指向的目录。

### 项目级安装

如需在项目级别安装技能，手动复制即可：

```bash
cp -r mythril_agent_skills/skills/skill-name ./your-project/.github/skills/
# 或
cp -r mythril_agent_skills/skills/skill-name ./your-project/.claude/skills/
```

---

## 项目结构

```
mythril-agent-skills/
├── .claude-plugin/              # Claude Code 插件市场
│   └── marketplace.json         # 插件目录，供 /plugin install 使用
├── .workbuddy-plugin/           # WorkBuddy AI / CodeBuddy Code 插件市场
│   └── marketplace.json         # 由 .claude-plugin/ 生成（同步脚本）
├── mythril_agent_skills/        # Python 包（同时也是全量插件）
│   ├── cli/                     # CLI 入口点
│   │   ├── skills_setup.py      # 交互式安装器
│   │   ├── skills_cleanup.py    # 交互式卸载器
│   │   └── skills_check.py      # 依赖检查器与配置器
│   └── skills/                  # 内置技能定义
│       ├── skill-creator/       # 创建和改进技能
│       ├── code-review-staged/  # 暂存区代码审查
│       ├── branch-diff-review/  # 本地分支差异代码审查
│       ├── github-code-review-pr/ # 通过 gh CLI 审查 PR
│       ├── browser-operator/    # 在真实浏览器中操作和测试网页
│       ├── git-repo-reader/     # 克隆并阅读任意 git 仓库
│       ├── gh-operations/       # GitHub CLI issue/PR/commit 工作流
│       ├── github-pr-create/    # 通过 gh CLI 创建 GitHub PR
│       ├── repo-baseline/       # 检查并补齐代码库工程化基建
│       ├── graphify-setup/      # 建好并刷新个人的 graphify 图谱
│       ├── jira/                # Jira REST API issue/sprint/board 工作流
│       ├── confluence/          # Confluence REST API 页面工作流
│       ├── notion/              # Notion REST API 页面与 data source
│       ├── jenkins/             # Jenkins REST API 构建/stage/console 操作
│       ├── figma/               # 从 Figma 提取设计规格
│       ├── glean/               # Glean CLI 企业知识搜索与 AI 对话
│       ├── excel/               # 通过 openpyxl 操作 Excel 工作簿
│       ├── pdf/                 # PDF 读取、提取和操作
│       ├── word/                # Word（.docx）读取与提取
│       ├── md-to-pdf/           # Markdown 转 PDF
│       ├── qrcode/              # 二维码编码（文本 → 图片）/ 解码（图片 → 文本）
│       ├── imagemagick/         # 通过 ImageMagick CLI 处理图片
│       ├── ffmpeg/              # 通过 FFmpeg CLI 处理视频和音频
│       ├── android-screen-reader/ # 通过 adb 读取 Android 设备屏幕
│       ├── ios-screen-reader/   # 通过 Xcode 工具读取 iOS 设备/模拟器屏幕
│       ├── image-reference/     # 在文档中引用图片（<文档名>.assets/）
│       ├── story-point-estimate/ # 斐波那契点数估算 — 含 CFR + Buffer + XLSX
│       ├── user-journey/        # 自然语言起草用户旅程地图与线框图
│       ├── fullstack-init/      # 初始化多仓库工作区
│       ├── fullstack-explore/   # 只读知识探索
│       ├── fullstack-brief/     # 导出供网页 AI 使用的上下文简报
│       ├── fullstack-issue-create/ # 记录暂无法立项的工作区 issue
│       ├── fullstack-issue-archive/ # 关闭 issue（issues/archive/）
│       ├── fullstack-propose/   # 规划工作项 + 验证未知项
│       ├── fullstack-apply/     # 实现已规划的工作项
│       ├── fullstack-express/   # 轻量改动，一份记录跑完
│       ├── fullstack-archive/   # 归档已完成工作项
│       └── fullstack-docs-migration/ # 迁移旧版文档仓库
├── plugins/                     # 单技能插件包装器（symlink 指向 skills/）
├── scripts/                     # 开发脚本及向后兼容包装器
│   ├── sync-upstream.py         # Fork 上游同步工具
│   ├── sync-marketplaces.py     # 重新生成 WorkBuddy/CodeBuddy 插件目录
│   └── init-fork.py             # 一次性 Fork 初始化（脱钩 + git 重初始化）
├── tests/                       # 技能脚本单元测试
│   └── skills/                  # 每个技能一个测试文件
├── docs/
│   ├── DEVELOPMENT.md           # 开发环境、测试、贡献指南
│   ├── INSTALLATION.md          # 完整依赖参考
│   ├── PUBLISHING.md            # PyPI 发布与测试指南
│   ├── FORK-SYNC.md             # Fork 同步指南
│   └── fullstack/               # 全栈技能设计文档
├── .sync-upstream.json          # 上游同步配置（供 Fork 使用）
├── pyproject.toml               # 包配置
├── AGENTS.md                    # 面向 Agent 的开发规范
├── LICENSE                      # Apache 2.0 许可证
└── README.md                    # 英文版说明
```

### 技能目录结构

每个技能遵循以下模式：

```
mythril_agent_skills/skills/skill-name/
├── SKILL.md                  # 必需：元数据 + 指令
├── README.md                 # 可选：人类可读概览
├── scripts/                  # 可选：辅助脚本（Python/Bash）
├── references/               # 可选：文档、指南、Schema
├── agents/                   # 可选：评估用提示词
└── assets/                   # 可选：模板、图标、HTML 资源
```

---

## 开发与贡献

开发环境搭建、运行测试、新增技能及贡献指南，请参阅 **[docs/DEVELOPMENT.md](./docs/DEVELOPMENT.md)**。

完整的编码规范与架构决策，请参阅 **[AGENTS.md](./AGENTS.md)**。

---
