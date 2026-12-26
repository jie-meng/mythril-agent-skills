# mythril-agent-skills

<p align="center">
  <img src="docs/assets/banner.webp" width="500" alt="mythril-agent-skills">
</p>

English | [中文](./README.zh-CN.md)

A unified skill management system for multi-agent AI coding assistants. This toolkit (distributed as a Python package) provides a curated collection of reusable skills plus centralized CLI commands to install, configure, and maintain them across Github Copilot, Claude Code, Cursor, Codex, Gemini CLI, Cline, OpenClaw, OpenSquilla, Hermes, CodeBuddy, WorkBuddy AI, and Pi/DSH (DeepSeek Harness).

## What is a Skill?

A skill is a prompt/instruction bundle that teaches an AI assistant how to handle a specific type of task. Think of it like a specialized tool: it has a name, a triggering description, and detailed instructions.

There are two primary types of skills based on their scope and how they are managed:

| Feature | User-Level Skills (Global) | Project-Level Skills (Local) |
| :--- | :--- | :--- |
| **Scope** | Available across all your projects | Confined to a specific project repository |
| **Portability** | Reusable across different projects on your machine | Moves with that specific project repository |
| **Use Cases** | General-purpose tools (e.g., Jira integration, code review, Git operations, Figma) | Project-specific rules (e.g., custom UI guidelines, specific build/deploy steps) |
| **Management** | Installed in your user home directory (`~/.claude/skills`, `~/.cursor/skills`, etc.) | Stored inside the project directory (e.g., `.claude/skills/`, `.github/skills/`) |
| **Version Control**| Managed centrally via this toolkit | Committed to the project's Git repository and shared with the team |

### How this toolkit fits in

**`mythril-agent-skills` is designed to manage User-Level Skills.** It acts as a centralized CLI toolkit to install, configure, and keep your general-purpose skills synchronized across multiple AI coding assistants on your machine.

For **Project-Level Skills**, you don't need this installer. Instead, we recommend using the included **[Skill Creator](./mythril_agent_skills/skills/skill-creator/)** skill. Simply invoke the Skill Creator within your project workspace to scaffold a new project-specific skill, and then commit it directly to your version control system so your entire team can benefit from it.

## Available Skills

English | [中文](./README.zh-CN.md)

<details>
<summary><b>Meta</b></summary>
<br>

**[Skill Creator](./mythril_agent_skills/skills/skill-creator/)**

Create skills/prompts for any AI platform — drafting, test case generation, evaluation, benchmarking, description optimization.

- **Try:** Create a new skill for Cursor
- **Deps:** —

</details>

<details>
<summary><b>Code Review</b></summary>
<br>

**[Code Review (Staged)](./mythril_agent_skills/skills/code-review-staged/)**

Context-aware code review for Git staged changes. Reads related files for validation.

- **Try:** Review staged changes
- **Deps:** `git` CLI

**[Code Review (Local Branch Diff)](./mythril_agent_skills/skills/branch-diff-review/)**

Context-aware code review for branch differences using pure local git operations. No platform API needed — works with any git repo (GitHub, GitLab, Gitee, Bitbucket, self-hosted, etc.).

- **Try:** Review feat/123 to main
- **Deps:** `git` CLI

**[Code Review (GitHub PR)](./mythril_agent_skills/skills/github-code-review-pr/)**

Context-aware code review for Pull Requests via `gh` CLI. Supports github.com and GitHub Enterprise (any domain). Uses partial clone and sparse checkout for deep repo context.

- **Try:** Review this PR: https://github.com/xxx/yyy/pull/100
- **Deps:** `git` CLI, `gh` CLI

</details>

<details>
<summary><b>Browser Automation</b></summary>
<br>

**[Browser Operator](./mythril_agent_skills/skills/browser-operator/)**

Operate a web browser from the shell, one command at a time. A bundled Playwright CLI keeps one live session and reads each page as compact text (elements with stable refs, a diff after every action), so long sessions stay cheap; screenshots only when pixels matter. Attach to the Chrome (or Edge, Brave) you already have open — after you enable `chrome://inspect/#remote-debugging` and click Allow — to read or act on the page you are looking at, or launch Chrome, Edge, Chromium, Firefox or WebKit with an optional mobile device emulation. Also runs black-box GUI tests (desktop, mobile touch, canvas games) with an evidence-backed report.

- **Try:** Summarize the page I have open in Chrome / Fill in this form on http://localhost:3000 / Test this page on mobile
- **Deps:** `node` >= 18, `npm` (Playwright installs into the skill cache via `browser.mjs setup`); Chrome 144+ to attach

</details>

<details>
<summary><b>Git & GitHub</b></summary>
<br>

**[Git Repo Reader](./mythril_agent_skills/skills/git-repo-reader/)**

Clone, cache, and read any git repository from any hosting platform (GitHub, GitLab, Gitee, Bitbucket, self-hosted, etc.) for code exploration and analysis. Caches repos across sessions for reuse.

- **Try:** Look at this repo: https://github.com/xxx/yyy
- **Deps:** `git` CLI

**[GH Operations](./mythril_agent_skills/skills/gh-operations/)**

Use GitHub CLI (`gh`) for GitHub issue/PR workflows: read/write issues, inspect/create pull requests, and add PR comments (including inline line-level review comments).

- **Try:** Look at this issue: https://github.com/xxx/yyy/issues/18331
- **Deps:** `gh` CLI

**[GitHub PR Create](./mythril_agent_skills/skills/github-pr-create/)**

Create GitHub Pull Requests via `gh` CLI. Auto-detects PR templates, fills content from code changes, and supports GitHub Enterprise. Ensures PRs are created from feature branches to the correct base branch.

- **Try:** Create a PR
- **Deps:** `git` CLI, `gh` CLI

</details>

<details>
<summary><b>Repo Setup</b></summary>
<br>

**[Repo Baseline](./mythril_agent_skills/skills/repo-baseline/)**

Audit a repository's engineering baseline and set up what is missing. A bundled scanner detects the languages and platforms, then checks README, `.gitignore` fit (plus tracked junk and secrets), AGENTS.md / CLAUDE.md, lint / format / type check / unit tests and whether anything runs them, one repo command per check, git hooks committed in `.githooks/` and symlinked into `.git/hooks`, CI, toolchain pins, lockfiles, EOL runtimes and legacy tooling. The agent judges what the scanner cannot (README and AGENTS.md accuracy, lint strength, test quality, how noisy the checks are), reports must / should / nice gaps, lets you pick fixes from a list with recommended defaults, applies them, and re-scans to verify. The checks it sets up are written for agents to read: one line per passing step, `path:line` plus the fix for a failure (a bundled `check.sh` wrapper does this around any tools). Rules a script can verify become checks whose messages explain the fix, so AGENTS.md stays short.

- **Try:** Audit this repo's setup / 帮我给这个仓库做个体检
- **Deps:** `git` CLI

**[Graphify Setup](./mythril_agent_skills/skills/graphify-setup/)**

Set up or refresh a personal [graphify](https://github.com/Graphify-Labs/graphify) code graph in one idempotent run: install or upgrade the CLI, refresh the graphify skill in your AI tools, build the graph locally (no API key), reinstall the git hooks, and prune old snapshots. Nothing is committed: ignore rules go to `.git/info/exclude`. Submodules and vendored code are left out, and a large repo asks which directories to skip. It reports first, says which repos are worth a graph and which are not, and changes things only after you agree. On a fullstack workspace root it does every repo that already has a graph. It can also remove graphify from a repo cleanly.

- **Try:** Set up graphify for this repo / 给这个项目搞好 graphify
- **Deps:** `git`, and `uv` or `pipx`

</details>

<details>
<summary><b>API Integrations</b></summary>
<br>

**[Jira](./mythril_agent_skills/skills/jira/)**

Use Jira REST API (via bundled Python script) for issue, sprint, and board workflows.

- **Try:** Look at this Jira ticket: https://yourorg.atlassian.net/browse/PROJ-123
- **Deps:** `ATLASSIAN_API_TOKEN`, `ATLASSIAN_USER_EMAIL`, `ATLASSIAN_BASE_URL`

**[Confluence](./mythril_agent_skills/skills/confluence/)**

Use Confluence REST API (via bundled Python script) for page, space, comment, and label workflows.

- **Try:** Look at this Confluence page: https://yourorg.atlassian.net/wiki/spaces/XX/pages/123
- **Deps:** `ATLASSIAN_API_TOKEN`, `ATLASSIAN_USER_EMAIL`, `ATLASSIAN_BASE_URL`

**[Notion](./mythril_agent_skills/skills/notion/)**

Use the Notion REST API (via bundled Python script) to read/write pages as markdown, search, create and edit pages, query data sources, and manage ticket items. Pinned to `Notion-Version: 2026-03-11`.

- **Try:** Look at this Notion page: https://www.notion.so/My-Page-1234567890abcdef1234567890abcdef
- **Deps:** `NOTION_API_KEY`

**[Trello](./mythril_agent_skills/skills/trello/)**

Use the Trello REST API (via bundled Python script) to list boards, lists, labels and members, view and search cards, create, update, move and delete cards, set dates, labels and members, manage checklists, upload and download attachments (so images, videos and PDFs on a card can be viewed), and manage comments. Setup (API key + user token) is documented in the skill README.

- **Try:** Find the Trello card about the login timeout and show me its details
- **Deps:** `TRELLO_API_KEY`, `TRELLO_API_TOKEN`

**[Jenkins](./mythril_agent_skills/skills/jenkins/)**

Operate any Jenkins instance (via bundled Python script) — trigger builds with parameters and queue-aware waiting, check status and pipeline stage progress, tail/follow console logs, and abort builds. Works with self-signed TLS.

- **Try:** Trigger the robo-server-build job and wait for it to finish
- **Deps:** `JENKINS_URL`, `JENKINS_USER`, `JENKINS_API_TOKEN`

**[Figma](./mythril_agent_skills/skills/figma/)**

Extract design specs from Figma files for implementation. Covers layout, colors, typography, component specs, auto-triggering on Figma links.

- **Try:** What does this Figma design look like: https://figma.com/file/xxx
- **Deps:** `FIGMA_ACCESS_TOKEN`

**[Glean](./mythril_agent_skills/skills/glean/)**

Use Glean CLI (`glean`) for enterprise knowledge search, AI chat, and full API operations. Covers search, chat, AI agents, documents, collections, shortcuts, pins, and more.

- **Try:** glean search "vacation policy"
- **Deps:** `glean` CLI

</details>

<details>
<summary><b>Data Processing</b></summary>
<br>

**[Excel](./mythril_agent_skills/skills/excel/)**

Read, write, search, and manipulate Excel workbooks (.xlsx) via bundled Python script powered by openpyxl. Supports cell/range read/write, search, sheet/column/row operations, styling, merge, freeze, auto-filter, CSV conversion, and safe-save (timestamped copy by default).

- **Try:** Read the first 20 rows of report.xlsx
- **Deps:** `openpyxl` (auto-installed with pip)

**[PDF](./mythril_agent_skills/skills/pdf/)**

Read, extract, and manipulate PDF files via bundled Python script. Supports text extraction, table extraction (markdown/JSON/CSV), metadata inspection, PDF-to-image conversion, merge, split, rotate, extract embedded images, and decrypt.

- **Try:** Read the text from document.pdf
- **Deps:** `pypdf`, `pdfplumber` (auto-installed with pip); `pypdfium2` (optional, for PDF-to-image)

**[Word](./mythril_agent_skills/skills/word/)**

Read, extract, and inspect Word documents (.docx/.docm) via bundled Python script. Supports text extraction with heading detection, table extraction (markdown/JSON/CSV), metadata inspection, embedded image extraction, and full Markdown conversion.

- **Try:** Convert spec.docx to Markdown
- **Deps:** `python-docx` (install with `pip install mythril-agent-skills[word]`)

**[Markdown to PDF](./mythril_agent_skills/skills/md-to-pdf/)**

Convert Markdown files to PDF with optional table of contents, custom CSS styling, paper size selection, and metadata. Powered by markdown-pdf (markdown-it-py + PyMuPDF).

- **Try:** Convert README.md to PDF
- **Deps:** `markdown-pdf` (install with `pip install mythril-agent-skills[md-to-pdf]`)

**[QR Code](./mythril_agent_skills/skills/qrcode/)**

Encode text/URLs into QR code images (PNG/SVG, custom colors, error-correction level, terminal preview) and decode QR codes from images back to text — multiple codes per image, batch decoding, JSON output, and other barcode formats on demand. Powered by segno + zxing-cpp (no native zbar needed).

- **Try:** 把 https://example.com 转成二维码 / What does the QR code in screenshot.png say?
- **Deps:** `segno`, `zxing-cpp`, `pillow` (install with `pip install mythril-agent-skills[qrcode]`)

</details>

<details>
<summary><b>Media Processing</b></summary>
<br>

**[ImageMagick](./mythril_agent_skills/skills/imagemagick/)**

Process and manipulate images via ImageMagick CLI. Supports resizing, format conversion, cropping, thumbnails, effects, watermarks, batch processing, and metadata extraction.

- **Try:** Resize photo.jpg to 800x600
- **Deps:** `magick` CLI

**[FFmpeg](./mythril_agent_skills/skills/ffmpeg/)**

Process and manipulate video and audio files via FFmpeg CLI. Supports transcoding, format conversion, trimming, merging, resizing, compression, extracting audio, subtitles, GIF creation, and audio format conversion (MP3, WAV, PCM, OGG, AAC, FLAC, OPUS).

- **Try:** Convert video.mov to mp4
- **Deps:** `ffmpeg` CLI

</details>

<details>
<summary><b>Device Automation</b></summary>
<br>

**[Android Screen Reader](./mythril_agent_skills/skills/android-screen-reader/)**

Read the current screen of a connected Android device via adb. A bundled script turns the UI hierarchy into a short numbered element list; screenshots are only the fallback, downscaled to a small JPEG so they don't flood the context.

- **Try:** Read what's on my Android phone right now
- **Deps:** `adb` CLI

**[iOS Screen Reader](./mythril_agent_skills/skills/ios-screen-reader/)**

Read the current screen of a connected iPhone/iPad (USB or Wi-Fi paired) or a booted iOS Simulator on macOS. Screenshots via Xcode's `devicectl` / `simctl`, downscaled before reading; exact text comes from the optional AXe accessibility tree on simulators, or from WebDriverAgent on a device that already runs it.

- **Try:** What's on my iPhone screen right now?
- **Deps:** Xcode 15+ (`xcrun`), macOS only; optional `axe` for simulators

**[Mobile Operator](./mythril_agent_skills/skills/mobile-operator/)**

Operate a connected Android or iOS phone, tablet, emulator, or simulator: tap, type, scroll, launch apps, and walk through multi-step flows. It lists devices and asks which to use (unless you named one), then drives the device through adb (Android), AXe (iOS simulator), or WebDriverAgent (iOS device). Every action finds its target in a fresh text UI tree, verifies the result, and prints only what changed — so long sessions stay reliable without piling screenshots into the context. Missing iOS tools are offered as a one-time setup; decline and it falls back to screenshots.

- **Try:** 在手机上打开设置，把 Wi-Fi 关掉 / Fill in the sign-up form on the iOS simulator
- **Deps:** `adb` for Android; Xcode 15+ for iOS, plus `axe` (simulator) or WebDriverAgent (device) to operate

</details>

<details>
<summary><b>Content</b></summary>
<br>

**[Image Reference](./mythril_agent_skills/skills/image-reference/)**

Reference a specific image in a Markdown document — copy it into a `<doc-stem>.assets/` directory next to the doc and insert the link, mirroring the nvim paste-image workflow. Derives clean content-based slug filenames (e.g. `mobile-arch.png`) when the source name is messy or missing.

- **Try:** 把这个图加进文档 / Put this image in the doc
- **Deps:** —

</details>

<details>
<summary><b>Project Planning</b></summary>
<br>

**[Story Point Estimate](./mythril_agent_skills/skills/story-point-estimate/)**

Estimate software development effort using Fibonacci story points. Accepts any input format (text, documents, images, screenshots, PPT) and analyzes from a Tech Lead perspective, covering functional and non-functional requirements (CFR). Assigns Fibonacci points (1/2/3/5/8/13/20/40/100) with rationale, applies transparent buffer strategy, and outputs a formatted XLSX workbook with auto-sum formulas. ALWAYS asks clarifying questions — never assumes.

- **Try:** Estimate this PRD: [paste or upload]
- **Deps:** `openpyxl` (auto-installed with pip)

</details>

<details>
<summary><b>Product / UX</b></summary>
<br>

**[User Journey](./mythril_agent_skills/skills/user-journey/)**

Draft user journey maps and lo-fi wireframes for PMs/BAs via natural language. Generates a self-contained workspace with synchronized `JOURNEY.md` (business + mermaid), `journey.json` (structured data), and a vanilla HTML/CSS/JS preview offering Map / Stage / Presenter views. Ships with 4 Google DESIGN.md visual style presets. No build step — double-click `index.html` to open.

- **Try:** Draft a user journey for our food-delivery first-order flow
- **Deps:** `git` CLI (optional, for workspace history)

</details>

<details>
<summary><b>Fullstack Workspace</b></summary>
<br>

**[Fullstack Init](./mythril_agent_skills/skills/fullstack-init/)**

Initialize or update a multi-repo fullstack workspace with unified AI context. Creates AGENTS.md with auto-generated repo table, docs dir (as independent git repo), five workspace agents (planner/plan-reviewer/dev/code-reviewer/debugger), the changes/ work tracking structure, and the Docs-Code Lockstep rule that keeps a work item's documents in sync with every change to the code they describe. Safe to re-run after repo, doc, or skill updates: a three-way refresh brings template updates in, keeps your own edits, and parks real conflicts for a by-hand merge.

- **Try:** Initialize this fullstack workspace
- **Deps:** `git` CLI

*Workspace config.* `fullstack-init` keeps the workspace settings in `fullstack.json` at the workspace root. Re-running it adds any new key with its default and keeps your saved values, so an older workspace picks up new settings just by re-running init. When a release renames or retires something a workspace already holds (a file, a config key), init first runs the pending *layout migrations* and lists them in its report; until then the other fullstack skills stop and ask you to re-run init.

| Key | Values (default first) | What it controls |
|---|---|---|
| `docs_dir` | `central-docs` | Name of the shared docs repo directory |
| `github_repos` | `false` / `true` | Whether `fullstack-apply` and `fullstack-express` open PRs with `gh` |
| `readme_lang` | `en` / `zh` | Language of the generated workspace `README.md` |
| `express_commit_target` | not set / `branch` / `trunk` | Where `fullstack-express` commits. `branch`: a feature branch and a PR. `trunk`: straight to each repo's default branch, with no PR (for trunk-based teams). Once set, express shows it and uses it without asking; until then it asks each time. `fullstack-apply` always uses a feature branch |
| `expose_repo_skills` | `[]` / `["api/db-migrate"]` | Repo skills to mount as native workspace skills; choose them with `./fullstack.py skills` (see *Workspace skills* below) |
| `secrets_id` | generated | Which secrets store belongs to this workspace (see *Workspace secrets* below); kept when the workspace moves |
| `layout_version` | set by init | The last layout migration the workspace has had (see above); do not edit |

*Workspace skills.* An agent opened at the workspace root only sees skills under the root's own `.agents/skills/` (and `.claude/skills/` for Claude Code). `fullstack-init` gives each kind of skill a home by who shares it:

| Where you put it | Shared with | How the agent sees it |
|---|---|---|
| `.agents/skills/<name>/` (a real directory) | Only your machine | Native skill |
| `<docs-dir>/.agents/skills/<name>/` | The team, through the docs repo | Native skill: init mounts it into `.agents/skills/` as a relative symlink |
| `<repo>/.agents/skills/<name>/` | The repo's team | Indexed in the workspace `AGENTS.md` and read on demand; mounted natively only when chosen with `./fullstack.py skills` |

Init also links `.claude/skills` → `.agents/skills`. It only manages the links it made: a local directory with the same name as a team skill wins, and init reports it instead of overwriting it. After pulling a new team skill, re-run init to mount it.

*Workspace command-line tool.* Init puts an executable `fullstack.py` at the workspace root (replaced on every run, so do not edit it). `./fullstack.py skills` lists the repos that have skills in `.agents/skills/`; pick one, tick skills with Space, and save with Enter. The config, the links, and the marks in `AGENTS.md` are updated together, and a new agent session loads the result. When a source skill is deleted, the next run of this command or of init removes its dangling link. On Windows, use `python fullstack.py skills` and install `windows-curses` first; without symlink rights, directory junctions are used instead.

*Workspace secrets.* Credentials the agent must use but never see (API keys, passwords, tokens) go into a per-user store **outside** the workspace, one per workspace: `<data dir>/mythril-skills/secrets/<secrets_id>/credentials.ini` (macOS `~/Library/Application Support`, Linux `~/.local/share`, Windows `%APPDATA%`). It is an INI file with one `[group]` per service or environment, `KEY = value` lines named after the environment variables, and dotted groups that inherit (`[db.dev]` starts from `[db]`). You fill it in a terminal: `./fullstack.py secrets edit` opens it in nvim or vim with no swap, undo, or viminfo copies left behind; `set <group> <KEY>` takes one value with hidden input; `manage` is a curses screen over every workspace's store (add, change, delete, copy, show a value for five seconds). The agent's commands never print a value. `list` and `check` show names, set or empty, and lengths. `require` adds empty keys for you to fill. `run <group> -- <command>` passes the values as environment variables and redacts them from the output. `env-file` writes a git-ignored dotenv file for apps that read one. `cat`, `check-file`, and `scan --staged <repo>` read files and gate commits without showing values. A typical exchange: the agent needs WeChat Pay keys, runs `require`, and tells you the group; you fill it with `edit` and say so; the agent checks and uses it. Init also adds deny rules for the store, and for every file `env-file` writes, to the workspace's `.claude/settings.json`; Claude Code enforces them in every permission mode. The *Workspace Secrets* section of `AGENTS.md` gives every agent the rules. This guards against accidents, not against an agent set on reading the file. When a project ends, `skills-secrets` deletes its store (see *CLI commands*).

To change a setting, edit `fullstack.json` or re-run init with a flag. For example, *"re-run fullstack init so express commits to trunk"* passes `--express-commit-target trunk`; `--github` / `--no-github` and `--lang` work the same way.

Before any fullstack skill branches or commits, it runs a git preflight on each repo it is about to touch. The preflight reads the real default branch from the remote (`origin/HEAD`) instead of guessing `main` / `master`. If you are not on the default branch, or a code repo has uncommitted changes, the skill tells you and asks what to do. It never stashes, discards, or switches branches over your work. On a clean default branch it pulls with fast-forward only, and it stops instead of merging when your local branch has diverged from the remote. The docs repo gets the same check, but uncommitted files there do not stop the skill: it pulls first and stages only the files it wrote.

**[Fullstack Explore](./mythril_agent_skills/skills/fullstack-explore/)**

Read-only knowledge exploration across a multi-repo fullstack workspace. Answer architecture questions, locate implementations, and explain cross-repo relationships. Uses graphify knowledge graphs when available for token-efficient querying.

- **Try:** Which repo handles user authentication?
- **Deps:** Workspace initialized by `fullstack-init`

**[Fullstack Brief](./mythril_agent_skills/skills/fullstack-brief/)**

Export the complete context of a workspace, single repo, or user-specified directory into ONE self-contained, AI-optimized Markdown brief — paste it into a web AI session (ChatGPT, Claude.ai, Gemini) and continue solution discussions there without paying local CLI tokens. Mermaid diagrams allowed; no local file/image references; mandatory secret redaction; destination confirmed before writing. If you name a directory or subject, that wins over auto-detection.

- **Try:** Export a context brief so I can discuss this on ChatGPT
- **Deps:** A git repo or a workspace initialized by `fullstack-init`

**[Fullstack Issue Create](./mythril_agent_skills/skills/fullstack-issue-create/)**

Record a workspace issue before it can become a work item. Captures a problem/bug/phenomenon with raw evidence (`log/`) in the docs repo's `issues/` directory — directory location is the state (`issues/` active, `issues/archive/` closed), no Status fields. One skill, two operations (create / update); closing is delegated to `fullstack-issue-archive`. `fullstack-propose` cites and closes the issue when the work item is created.

- **Try:** Log this problem for later triage: brownout during 4G bursts
- **Deps:** Workspace initialized by `fullstack-init`

**[Fullstack Issue Archive](./mythril_agent_skills/skills/fullstack-issue-archive/)**

Close a workspace issue by moving its directory into `issues/archive/` — the archive move IS the closed state, name unchanged. Four close modes: `proposed` (became a work item), `resolved` (fixed directly, no work item needed — the common small-fix path), `wontfix`, `merged`. Detects whether the target is an issue or a work item from the path or context and hands off to `fullstack-archive` when it is a work item. Refuses to close an unresolved issue silently: `resolved` needs a fix pointer plus verification; otherwise the issue stays active or is closed as `wontfix`.

- **Try:** Close the issue: brownout during 4G bursts
- **Deps:** Workspace initialized by `fullstack-init`; an active issue under `issues/`

**[Fullstack Propose](./mythril_agent_skills/skills/fullstack-propose/)**

Propose a new work item across a multi-repo fullstack workspace. One message presents the repos, work name, and tier, and asks the plan-shaping decisions still open (up to five, each with a recommended answer, a concrete example, and the cost of a wrong answer — written in plain language, not planner jargon). The answers go into the clarification log that the plan review uses as its requirements baseline; `grill me` turns on a deeper round-by-round mode. It then plans the approach and writes the work-tracking documents (analysis/plan/progress/review with Success Criteria), following the Writing Rules for Decision Readers — conclusion first, terms explained on first use, and a plain-words summary the user can actually evaluate before approving. Every plan is then audited by an independent `plan-reviewer` subagent against the original requirements — unbuildable or under-specified plans are caught before code exists, not at integration. The tier is judged in two parts: size decides who writes the plan and the code (the main agent, or the planner and developer subagents), and risk decides how many review rounds may run. Deep mode runs a time-boxed spike to validate unknowns first — experiments and verdict live in the same work directory, so nothing is rewritten on handoff to apply.

- **Try:** Plan OAuth2 PKCE support; spike whether we can migrate to GraphQL
- **Deps:** Workspace initialized by `fullstack-init`

**[Fullstack Apply](./mythril_agent_skills/skills/fullstack-apply/)**

Implement a planned work item across a multi-repo fullstack workspace. Implements per repo in dependency order, delegates to workspace agents, reviews against the plan's Success Criteria, creates PRs, and finalizes the work-tracking documents. Before any review, the code passes a check gate: the formatter and lint autofix run on the touched files, then lint, type check, tests, build and the repo's own commit hooks (`git hook run pre-commit`), measured against a baseline taken before the first edit, so the reviewer reads behavior rather than style and the commit after the review passes its hooks. Each repo gets one independent code review before it is committed; only in a repo too large for one review is a high-risk part (a shared contract, a data migration, auth) reviewed first. Every code-touching round — including a follow-up fix asked for after implementation — updates the Code Map and the documents the change made stale; the item's current status is written in one place, the Summary of `plan.md`. It always works on a feature branch per repo. Before branching it checks each repo's git state and shows one table, then starts; it stops to ask only when something needs your decision, such as uncommitted files or a difference from the plan. Lightweight changes — understood, small, no contract change, in one repo or several — go to `fullstack-express` instead.

- **Try:** Implement this Jira ticket across the workspace
- **Deps:** Workspace initialized by `fullstack-init`; a plan from `fullstack-propose`

**[Fullstack Express](./mythril_agent_skills/skills/fullstack-express/)**

Run a lightweight change end to end — a root-caused fix, a small feature, or a small refactor, in one repo or several — without the four planning documents and the repeated plan and code review rounds, but still with a record. After one confirmation it writes a single `record.md` under `changes/<type>/<name>/` (requirements verbatim, root cause or current state, approach with a mermaid diagram, Success Criteria, Code Map). By default it then stops and gives you the record's local file path to review, and starts coding only after you approve. You can choose to go straight through instead. Either way, any decision the request leaves open stops the run and is asked, never assumed. It then implements the change, passes the same check gate as `fullstack-apply` (lint, type check, tests, build and the commit hooks before review), runs one independent code review, commits and opens the PR, and finishes the record with the verification. The item then waits for your acceptance: feedback during testing runs the same loop, and once you accept, `fullstack-archive` archives it like any other work item. At the confirmation it asks whether to keep the record (recommended) or fix without one — a traceless fix leaves only the commit message, like the old quick fix. It commits where `express_commit_target` in `fullstack.json` says: a feature branch with a PR, or straight to the default branch for trunk-based teams. Until that is set, the same confirmation asks; see *Workspace config* under Fullstack Init. The number of repos does not matter: a change across several repos runs each git step per repo on the same branch name, opens one cross-linked PR per repo, and gets one review covering all of them. What escalates to `fullstack-propose` is complexity — a contract or schema change, or a change too large to review in one sitting — and propose folds the record into the four documents.

- **Try:** The root cause is clear, just fix it; 走快速流程：设置页默认字号改成 16
- **Deps:** Workspace initialized by `fullstack-init`

**[Fullstack Archive](./mythril_agent_skills/skills/fullstack-archive/)**

Archive a completed work item — planned (four documents) or express (one `record.md`) — by moving its directory into `changes/archive/YYYY-MM-DD-<type>-<name>/`. The archive move IS the done state — no Status fields to maintain. Refuses to archive unfinished work: failing Success Criteria, a code review with an open finding, or an express item you have not accepted must be resolved, or explicitly overridden and recorded.

- **Try:** Archive the dark mode feature
- **Deps:** Workspace initialized by `fullstack-init`

**[Fullstack Docs Migration](./mythril_agent_skills/skills/fullstack-docs-migration/)**

Migrate a legacy fullstack docs repo (old feat/fix/refactor/spike structure with Status fields) to the new changes/ structure. Reorganizes work directories, merges spikes into implementation counterparts, archives completed work, and writes a migration report. Provide the docs repo path to start.

- **Try:** Migrate the docs repo at path/to/docs
- **Deps:** A docs repo initialized by an older fullstack version

</details>

---

## Quick Start

Use as-is skills:

<details>
<summary>Option A: Install via pip</summary>

If you just want to install and use existing skills, start here.
Install it from PyPI — no need to clone the repository:

```bash
pip install mythril-agent-skills
```

To upgrade to the latest version:

```bash
pip install -U mythril-agent-skills
```

This gives you five commands:

| Command | Description |
|---|---|
| `skills-setup` | Interactive installer — select AI tools and skills to install |
| `skills-cleanup` | Interactive remover — pick skills to remove from every tool, or tools then skills |
| `skills-check` | Dependency checker — verify and configure required CLI tools and API keys |
| `skills-clean-cache` | Cache cleaner — remove temp files created by skills at runtime |
| `skills-secrets` | Secrets cleaner — review and delete the credentials stores of fullstack workspaces |

**Install skills:**

```bash
skills-setup              # Interactive: select tools, then skills
skills-setup .cursor      # Direct target: skip tool selection
```

**Remove skills:**

```bash
skills-cleanup
```

**Check dependencies:**

```bash
skills-check                    # Interactive: select skills to check
skills-check gh-operations jira figma  # Check specific skills
```

**Clean up cached temp files:**

```bash
skills-clean-cache          # Interactive: list cache, confirm before deleting
skills-clean-cache --force  # Delete without confirmation
skills-clean-cache --repos  # Interactive: select repos to delete
```

**Delete workspace secrets when a project ends:**

```bash
skills-secrets               # Interactive: tick stores, Enter to delete
skills-secrets --list        # Every store: in use or not referenced, counts only
skills-secrets --prune       # Delete every store no workspace references (asks first)
```

A store is *in use* while a workspace's `fullstack.json` names it, and *not referenced* once the workspace is gone or its config names another store. Deleting a store also removes the values `env-file` copied into that workspace's files, and cannot be undone; the next `fullstack-init` in a workspace that still exists creates a new, empty store.

The checker will:
- Launch an interactive UI to select skills (when run without arguments)
- Detect missing CLI tools (e.g. `gh`) and offer to install them automatically
- Prompt for missing API keys/tokens and save them to your shell config file (on Windows, to your user environment variables)
- Verify authentication status (e.g. `gh auth status`)

Agents often run commands in a non-interactive shell that never reads `~/.zshrc` / `~/.bashrc`, or were started before a token was added. The credential skills (Jira, Confluence, Notion, Trello, Jenkins, Figma) handle that themselves: when a variable is missing, the script loads it from your login shell's config (on Windows, from your user environment variables and PowerShell profile) without printing it, so you never have to tell an agent to `source` anything. Set `MYTHRIL_SKILLS_NO_SHELL_ENV=1` to turn this off.

</details>

<details>
<summary>Option B: Claude Code plugin marketplace</summary>

If you use [Claude Code](https://code.claude.com/), you can install skills as a [plugin marketplace](https://code.claude.com/docs/en/plugin-marketplaces) — no pip required. See also: [discover and install plugins](https://code.claude.com/docs/en/discover-plugins).

Add the marketplace:
```bash
/plugin marketplace add jie-meng/mythril-agent-skills
```

Install all skills at once:

```bash
/plugin install all-skills@mythril-agent-skills
```

Or install individual skills as needed:

```bash
/plugin install figma@mythril-agent-skills
/plugin install jira@mythril-agent-skills
/plugin install github-code-review-pr@mythril-agent-skills
```

You can use `/plugin discover` to interactively find and install plugins:

<p align="center">
  <img src="docs/assets/cc-plugin-usage.webp" width="600" alt="Add marketplace and install plugin">
</p>

<details>
<summary>All available plugins</summary>

| Plugin | Description |
|---|---|
| `all-skills` | All-in-one bundle (all 40 skills) |
| `skill-creator` | Create and improve skills/prompts for any AI platform |
| `code-review-staged` | Code review for git staged changes |
| `branch-diff-review` | Code review for local branch differences |
| `github-code-review-pr` | PR code review via GitHub CLI |
| `browser-operator` | Operate a web browser — attach to your open Chrome or launch one; read, click, type, test |
| `git-repo-reader` | Clone, cache, and read any git repository |
| `gh-operations` | GitHub CLI operations for issues and PRs |
| `github-pr-create` | Create GitHub PRs via `gh` — template-aware, content filled from code changes |
| `repo-baseline` | Audit a repo's engineering baseline and set up what is missing — gitignore, AGENTS.md, lint, tests, git hooks, CI |
| `graphify-setup` | Set up or refresh a personal, uncommitted graphify code graph — one repo or a whole fullstack workspace |
| `jira` | Jira REST API integration |
| `confluence` | Confluence REST API integration |
| `notion` | Notion REST API integration — pages, data sources, ticket items |
| `jenkins` | Jenkins REST API integration — build trigger/wait, status, stages, console, stop |
| `figma` | Extract Figma design specs |
| `glean` | Glean CLI for enterprise knowledge search and AI chat |
| `excel` | Read, write, search, and manipulate Excel workbooks (.xlsx) |
| `pdf` | Read, extract, and manipulate PDF files |
| `word` | Read, extract, and inspect Word documents (.docx) |
| `md-to-pdf` | Convert Markdown files to PDF |
| `qrcode` | Encode text to QR images and decode QR images to text |
| `imagemagick` | Image processing via ImageMagick CLI |
| `ffmpeg` | Video and audio processing via FFmpeg CLI |
| `android-screen-reader` | Read the current screen of a connected Android device via adb |
| `ios-screen-reader` | Read the current screen of a connected iOS device or booted simulator via Xcode tools |
| `mobile-operator` | Operate an Android/iOS phone, tablet, emulator or simulator from a compact text UI tree |
| `image-reference` | Reference a specific image in a Markdown document — `<doc-stem>.assets/` + content-based slug names |
| `user-journey` | Draft user journey maps and lo-fi wireframes via natural language — HTML/CSS workspace with map/stage/presenter views |
| `story-point-estimate` | Estimate effort using Fibonacci story points — any input, CFR coverage, buffer strategy, XLSX output |
| `fullstack-init` | Initialize multi-repo fullstack workspace with AI context |
| `fullstack-explore` | Read-only knowledge exploration across a fullstack workspace |
| `fullstack-brief` | Export workspace/repo/user-specified directory context into one AI-optimized brief for web AI sessions |
| `fullstack-issue-create` | Record or update pre-work-item issues with log/ evidence in the docs repo's issues/ directory |
| `fullstack-issue-archive` | Close an issue by moving it into issues/archive/ — proposed / resolved / wontfix / merged |
| `fullstack-propose` | Plan a work item with Success Criteria; validate unknowns (spike); independent plan review before handoff |
| `fullstack-apply` | Implement a planned work item across a fullstack workspace |
| `fullstack-express` | Lightweight fix / feature / refactor end to end with one record.md, then user acceptance |
| `fullstack-archive` | Archive completed work items into changes/archive/ |
| `fullstack-docs-migration` | Migrate a legacy docs repo to the changes/ structure |

</details>

To update later:

```bash
/plugin marketplace update mythril-agent-skills
```

To uninstall a plugin:

```bash
/plugin uninstall figma@mythril-agent-skills
```

To remove the marketplace entirely (also uninstalls all its plugins):

```bash
/plugin marketplace remove mythril-agent-skills
```

> **Note:** This option only installs skills into Claude Code — the CLI commands (`skills-setup`, `skills-cleanup`, `skills-clean-cache`) are not included. For full toolkit support (multi-tool installation, dependency checking, cache management), use Option A.

</details>

<details>
<summary>Option B2: WorkBuddy AI / CodeBuddy Code plugin marketplace</summary>

[WorkBuddy AI](https://www.workbuddy.cn/) and CodeBuddy Code use the same plugin-marketplace format as Claude Code, but scan a `.workbuddy-plugin/` (or `.codebuddy-plugin/`) directory instead of `.claude-plugin/`. This repository ships both catalogs:

| Catalog | Used by |
|---|---|
| `.claude-plugin/marketplace.json` | Claude Code (canonical, hand-edited) |
| `.workbuddy-plugin/marketplace.json` | WorkBuddy AI, CodeBuddy Code (generated) |

The WorkBuddy catalog is generated from the canonical one by `scripts/sync-marketplaces.py` — a test (`tests/test_marketplace_sync.py`) fails if the two ever drift, so you never have to maintain both by hand.

Add the marketplace (use the path to your local clone, or `owner/repo` if you pushed it to GitHub):

```bash
/plugin marketplace add /path/to/mythril-agent-skills
```

Install all skills, or a single skill:

```bash
/plugin install all-skills@mythril-agent-skills
/plugin install figma@mythril-agent-skills
```

Run `/reload-plugins` after installing to load the new skills without restarting.

You can also add the marketplace from the WorkBuddy AI plugin manager UI, which offers the same add / update / remove operations.

> **Note:** Like Option B, this installs skills as a plugin — the CLI commands (`skills-setup`, `skills-cleanup`, `skills-check`, `skills-clean-cache`) are not included. To install skills directly into `~/.workbuddy-ai/skills/` instead, use Option A (`skills-setup` supports WorkBuddy AI as a target tool).

</details>

Or customize your own skills:

<details>
<summary>Option C: GitHub fork or independent clone</summary>

If you want to customize skills and keep your own repository, you have two equivalent paths:

- **GitHub fork** (stay linked to upstream on github.com)
- **Independent clone** (fully detach from upstream, any platform)

Pick one setup below, then follow the shared usage steps after it.

**Setup A — GitHub fork (linked to upstream):**

```bash
# Fork on GitHub, then clone your fork:
git clone https://github.com/<your-username>/mythril-agent-skills.git
cd mythril-agent-skills
```

**Setup B — Independent clone (detached from upstream, non-GitHub hosting):**

```bash
# 1. Clone the original repo
git clone https://github.com/jie-meng/mythril-agent-skills.git
cd mythril-agent-skills

# 2. Detach from upstream (removes .git, creates fresh repo)
python3 scripts/init-fork.py

# 3. Follow the on-screen instructions to push to your new remote
```

The init script will:
- Delete `.git` history (severs the link to upstream)
- Run `git init` (empty repo — you make the first commit)
- Optionally rename the root directory

> **Warning**: This is a destructive, one-time operation. Run it on a fresh clone only.

**Shared usage for both setups:**

Run the scripts directly — no installation needed:

```bash
python3 scripts/skills-setup.py       # Interactive installer
python3 scripts/skills-cleanup.py     # Interactive remover
python3 scripts/skills-check.py       # Dependency checker
```

**Stay up to date with upstream (optional):**

- **Setup A (GitHub fork)**: use GitHub's built-in **"Sync fork"** button
- **Setup B (Independent clone)**: use the bundled sync script (below)

```bash
python3 scripts/sync-upstream.py              # Interactive sync
python3 scripts/sync-upstream.py --dry-run     # Preview changes only
python3 scripts/sync-upstream.py --force        # Apply without confirmation
```

The sync script only processes skills that exist in upstream. **Your custom skills with unique names are never touched** — no configuration needed.

Use `exclude_skills` in `.sync-upstream.json` only when you need to prevent an **upstream skill** from being overwritten (e.g., you've modified `jira` locally, or you want to protect a custom skill name in case upstream adds one with the same name in the future):

```json
{
  "exclude_skills": ["jira"]
}
```

For the full guide, see **[docs/FORK-SYNC.md](./docs/FORK-SYNC.md)**.

- Works well when you **only add custom skills with unique names** — no conflicts
- If you've **modified an upstream skill** (e.g., customized `jira`), you may get merge conflicts that need manual resolution

</details>

---

## How the Installer Works

The `skills-setup` command guides you through two interactive screens:

1. **Select AI tools** — choose which tools to install skills to
2. **Select skills** — choose which skills to install

The skill selection screen shows two sections: **Builtin Skills** (bundled with the package) and **Local Skills** (discovered in the current directory). See [Installing Local Skills](#installing-local-skills) for details.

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

Tools that are not installed on your machine are shown dimmed with `[-]` markers and cannot be selected.

After installation, `skills-check` runs automatically for builtin skills that need external dependencies (CLI tools or API tokens). Local skills are excluded from this check — managing their dependencies is the user's responsibility.

### Installing Local Skills

`skills-setup` discovers **local skills** automatically when you run it from a directory that contains skill subdirectories (any non-hidden subdirectory with a `SKILL.md` file). This makes it easy to install third-party or custom skill collections you've downloaded:

```bash
# Clone a third-party skills repo or your own custom collection
git clone https://github.com/someone/my-custom-skills.git
cd my-custom-skills

# Run skills-setup from inside that directory
skills-setup
```

The installer scans the current directory's immediate subdirectories and shows any discovered skills in a separate **Local Skills** section below the builtin ones.

**Conflict handling:** If a local skill has the same name as a builtin skill, it is highlighted in a distinct color with an `(overrides builtin)` note. When both are installed, builtin skills are installed first and local skills are installed last — so the local version takes precedence.

**Dependency checks:** `skills-check` only runs for builtin skills after installation. For local skills, dependency management (installing required CLI tools, API keys, etc.) is left to the user.

### Supported tools and skills paths

All config directories are relative to the user home directory (`~` on macOS/Linux, `%USERPROFILE%` on Windows).

| # | Tool | Skills path |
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

### Cleanup installed skills

```bash
skills-cleanup              # asks how to choose (default: by skill)
skills-cleanup --by-skill   # select skills across all tools
skills-cleanup --by-tool    # select tools first, then their skills
```

The first screen asks how you want to choose:

- **By skill** (default) — every skill installed in any supported tool's user directory, listed once in alphabetical order (bundled skills first, then others) with the tools that have it. A selected skill is removed from all of those tools at once — handy for clearing out a renamed or retired skill everywhere.
- **By tool** — pick the tool directories first, then the skills inside each tool.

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

A skill installed as a symlink loses only the link; the directory it points to is kept.

### Project-specific setup

To install skills at the project level instead, manually copy them:

```bash
cp -r mythril_agent_skills/skills/skill-name ./your-project/.github/skills/
# or
cp -r mythril_agent_skills/skills/skill-name ./your-project/.claude/skills/
```

---

## Project Structure

```
mythril-agent-skills/
├── .claude-plugin/              # Claude Code plugin marketplace
│   └── marketplace.json         # Plugin catalog for /plugin install
├── .workbuddy-plugin/           # WorkBuddy AI / CodeBuddy Code marketplace
│   └── marketplace.json         # Generated from .claude-plugin/ (sync script)
├── mythril_agent_skills/        # Python package (also the all-in-one plugin)
│   ├── cli/                     # CLI entry points
│   │   ├── skills_setup.py      # Interactive installer
│   │   ├── skills_cleanup.py    # Interactive remover
│   │   └── skills_check.py      # Dependency checker & configurator
│   └── skills/                  # Bundled skill definitions
│       ├── skill-creator/       # Create and improve skills
│       ├── code-review-staged/  # Code review for staged changes
│       ├── branch-diff-review/  # Code review for local branch diffs
│       ├── github-code-review-pr/ # PR code review via gh CLI
│       ├── browser-operator/    # Operate and test web pages in a real browser
│       ├── git-repo-reader/     # Clone and read any git repo
│       ├── gh-operations/       # GitHub CLI issue/PR/commit workflows
│       ├── github-pr-create/    # Create GitHub PRs via gh CLI
│       ├── repo-baseline/       # Audit and set up a repo's engineering baseline
│       ├── graphify-setup/      # Set up and refresh a personal graphify graph
│       ├── jira/                # Jira REST API issue/sprint/board workflows
│       ├── confluence/          # Confluence REST API page workflows
│       ├── notion/              # Notion REST API pages & data sources
│       ├── jenkins/             # Jenkins REST API build/stage/console ops
│       ├── figma/               # Design extraction from Figma
│       ├── glean/               # Glean CLI enterprise knowledge search & AI chat
│       ├── excel/               # Excel workbook operations via openpyxl
│       ├── pdf/                 # PDF reading, extraction, and manipulation
│       ├── word/                # Word (.docx) reading and extraction
│       ├── md-to-pdf/           # Markdown to PDF conversion
│       ├── qrcode/              # QR code encode (text → image) / decode (image → text)
│       ├── imagemagick/         # Image processing via ImageMagick CLI
│       ├── ffmpeg/              # Video & audio processing via FFmpeg CLI
│       ├── android-screen-reader/ # Read Android device screen via adb
│       ├── ios-screen-reader/   # Read iOS device / simulator screen via Xcode tools
│       ├── mobile-operator/     # Operate Android / iOS devices via adb, AXe, WebDriverAgent
│       ├── image-reference/     # Reference images in docs via <stem>.assets/
│       ├── story-point-estimate/ # Fibonacci story point estimation
│       ├── user-journey/        # User journey maps & lo-fi wireframes via natural language
│       ├── fullstack-init/      # Initialize multi-repo workspace
│       ├── fullstack-explore/   # Read-only knowledge exploration
│       ├── fullstack-brief/     # Export context brief for web AI sessions
│       ├── fullstack-issue-create/ # Record issues before they become work items
│       ├── fullstack-issue-archive/ # Close issues (issues/archive/)
│       ├── fullstack-propose/   # Plan a work item + validate unknowns
│       ├── fullstack-apply/     # Implement a planned work item
│       ├── fullstack-express/   # Lightweight change with one record
│       ├── fullstack-archive/   # Archive completed work items
│       └── fullstack-docs-migration/ # Migrate legacy docs repos
├── plugins/                     # Per-skill plugin wrappers (symlinks into skills/)
├── scripts/                     # Dev scripts & backward-compatible wrappers
│   ├── sync-upstream.py         # Fork upstream sync tool
│   ├── sync-marketplaces.py     # Regenerate the WorkBuddy/CodeBuddy catalogs
│   └── init-fork.py             # One-time fork initializer (detach + git re-init)
├── tests/                       # Unit tests for skill scripts
│   └── skills/                  # One test file per skill
├── docs/
│   ├── DEVELOPMENT.md           # Dev setup, tests, contributing
│   ├── INSTALLATION.md          # Full dependency reference
│   ├── PUBLISHING.md            # PyPI publishing & testing guide
│   ├── FORK-SYNC.md             # Fork sync guide
│   └── fullstack/               # Fullstack skills design docs
├── .sync-upstream.json          # Upstream sync configuration (for forks)
├── pyproject.toml               # Package configuration
├── AGENTS.md                    # Developer guidelines for agents
├── LICENSE                      # Apache 2.0 License
└── README.md                    # This file
```

### Skill Directory Structure

Each skill follows this pattern:

```
mythril_agent_skills/skills/skill-name/
├── SKILL.md                  # Required: Metadata + instructions
├── README.md                 # Optional: Overview for humans
├── scripts/                  # Optional: Helper scripts (Python/Bash)
├── references/               # Optional: Documentation, guides, schemas
├── agents/                   # Optional: Prompts for evaluations
└── assets/                   # Optional: Templates, icons, HTML resources
```

---

## Development & Contributing

For dev environment setup, running tests, adding new skills, and contribution guidelines, see **[docs/DEVELOPMENT.md](./docs/DEVELOPMENT.md)**.

For full coding conventions and architectural decisions, see **[AGENTS.md](./AGENTS.md)**.

For the fullstack skill family (init/explore/propose/apply/archive), see the **[Fullstack Documentation](./docs/fullstack/README.md)**.

---
