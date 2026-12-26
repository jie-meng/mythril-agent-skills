# AGENTS.md — Development Guidelines for mythril-agent-skills Repository

## Project Overview

**mythril-agent-skills** is a pip-installable package of reusable skills for AI coding assistants (Github Copilot, Claude Code, Cursor, Codex, Gemini CLI, Qwen CLI, Opencode, Cline, Grok CLI, OpenClaw, OpenSquilla, Hermes). Each skill is a self-contained directory with a `SKILL.md` that defines its metadata, triggering description, and instructions.

Tech Stack:
- **Primary Language**: Python 3.10+
- **Package Format**: `pyproject.toml` (setuptools)
- **Configuration**: YAML (frontmatter in SKILL.md)
- **Documentation**: Markdown
- **CLI**: Python (curses-based interactive installer and cleanup tool)

---

## Package Structure

```
mythril-agent-skills/
├── .claude-plugin/              # Claude Code plugin marketplace
│   └── marketplace.json         # Plugin catalog for /plugin install
├── .workbuddy-plugin/           # WorkBuddy AI / CodeBuddy Code marketplace
│   └── marketplace.json         # Generated from .claude-plugin/
├── mythril_agent_skills/        # Python package (also the all-in-one plugin)
│   ├── __init__.py
│   ├── cli/                     # CLI entry points
│   │   ├── skills_setup.py      # Interactive installer
│   │   ├── skills_cleanup.py    # Interactive remover
│   │   ├── skills_check.py      # Dependency checker & configurator
│   │   ├── skills_clean_cache.py # Cache directory cleaner
│   │   └── skills_secrets.py    # Workspace secrets store cleaner
│   ├── shared/                  # Canonical shared assets (see "Shared assets")
│   └── skills/                  # Bundled skill definitions
├── plugins/                     # Per-skill plugin wrappers (symlinks into skills/)
│   ├── figma/skills/figma       # → mythril_agent_skills/skills/figma
│   ├── jira/skills/jira         # → mythril_agent_skills/skills/jira
│   └── .../                     # One wrapper per skill
├── tests/                       # Unit tests
│   ├── conftest.py              # Shared fixtures (sys.path setup)
│   ├── skills/                  # One test file per skill
│   └── test_*.py                # Cross-skill and repo-level checks
├── scripts/                     # Maintainer tools
│   ├── skills-*.py              # CLI wrappers for running without pip install
│   ├── sync-shared-assets.py    # Regenerate bundled copies of shared assets
│   ├── sync-marketplaces.py     # Regenerate .workbuddy-plugin/ catalog
│   ├── validate-skill-descriptions.py # 1024-char description check
│   ├── bump-version.py          # Bump the unified version everywhere
│   ├── publish.py               # Consistency checks + PyPI upload
│   ├── sync-upstream.py         # Fork upstream sync tool
│   └── init-fork.py             # One-time fork initializer (detach + git re-init)
├── .sync-upstream.json           # Upstream sync config (for forks)
├── pyproject.toml               # Package configuration
└── ...
```

## CLI Commands

Installed via `pip install mythril-agent-skills` (or `pip install -e .` for development). All use Python `curses` for interactive multi-select UIs on macOS, Linux, and Windows (`windows-curses` auto-installed on Windows). User-facing usage lives in the README.

| Command | Entry point | What it does |
|---|---|---|
| `skills-setup [.tool]` | `mythril_agent_skills.cli.skills_setup:main` | Copy selected skills into each tool's skills dir. Also offers **local skills** (subdirectories of the cwd with a `SKILL.md`); a local skill with a builtin's name is installed last, so it wins. Runs `skills-check` for builtin skills only |
| `skills-cleanup [--by-skill\|--by-tool]` | `mythril_agent_skills.cli.skills_cleanup:main` | Remove installed skills: by skill across every tool that has it (default), or per tool |
| `skills-check <skill>...` | `mythril_agent_skills.cli.skills_check:main` | Install missing CLIs, prompt for missing tokens, verify auth |
| `skills-clean-cache [--force\|--repos]` | `mythril_agent_skills.cli.skills_clean_cache:main` | Clean the skill cache: ephemeral temp files and/or long-lived repo clones |
| `skills-secrets [--list\|--prune [--yes]]` | `mythril_agent_skills.cli.skills_secrets:main` | List fullstack workspace secrets stores (in use / not referenced, counts only) and delete the chosen ones, with the values `env-file` copied into workspace files. Reuses `fullstack-init/scripts/secret_store.py` |

`scripts/skills-*.py` run the same commands without `pip install`. Forks sync from upstream with `python3 scripts/sync-upstream.py [--dry-run|--force]`; `.sync-upstream.json` → `exclude_skills` protects skills from being overwritten (see [docs/FORK-SYNC.md](./docs/FORK-SYNC.md)).

### Supported tools

All config directories are relative to the user home directory (`~` on macOS/Linux, `%USERPROFILE%` on Windows).

| # | Tool | Config directory | Skills path |
|---|---|---|---|
| 1 | Copilot CLI / VS Code | `~/.copilot/` | `~/.copilot/skills/` |
| 2 | Claude Code | `~/.claude/` | `~/.claude/skills/` |
| 3 | Cursor | `~/.cursor/` | `~/.cursor/skills/` |
| 4 | Codex | `~/.codex/` | `~/.codex/skills/` |
| 5 | Gemini CLI | `~/.gemini/` | `~/.gemini/skills/` |
| 6 | Qwen CLI | `~/.qwen/` | `~/.qwen/skills/` |
| 7 | Opencode | `~/.config/opencode/` | `~/.config/opencode/skills/` |
| 8 | Grok CLI | `~/.grok/` | `~/.grok/skills/` |
| 9 | OpenClaw | `~/.openclaw/` | `~/.openclaw/skills/` |
| 10 | OpenSquilla | `~/.opensquilla/` | `~/.opensquilla/skills/` |
| 11 | Hermes | `~/.hermes/` | `~/.hermes/skills/` |
| 12 | CodeBuddy | `~/.codebuddy/` | `~/.codebuddy/skills/` |
| 13 | WorkBuddy AI | `~/.workbuddy-ai/` | `~/.workbuddy-ai/skills/` |
| 14 | Cline | `~/.cline/` | `~/.cline/skills/` |
| 15 | Pi / DeepSeek Harness | `~/.agents/` | `~/.agents/skills/` |

`~/.agents/skills/` is the cross-tool shared Agent Skills convention directory (agentskills.io) — read by DeepSeek Harness (`dsh`), DeepSeek Deep Code, Pi, OpenClaw, Cline, Kimi Code CLI, Warp, Zed, and others. Skills installed there are visible to every compliant tool.

> **WorkBuddy AI**: the desktop app injects `CODEBUDDY_CONFIG_DIR=~/.workbuddy-ai` when it
> launches its bundled CodeBuddy engine, so the user-level skills directory resolves to
> `~/.workbuddy-ai/skills/` (project-level skills live in `<project>/.workbuddy-ai/skills/`).
> The same config directory also holds `settings.json` (hooks) and `plugins/`.

---

## Claude Code Plugin Marketplace

This repository doubles as a [Claude Code plugin marketplace](https://code.claude.com/docs/en/plugin-marketplaces). The catalog at `.claude-plugin/marketplace.json` exposes all bundled skills as a single installable plugin. WorkBuddy AI and CodeBuddy Code read the *same* catalog format from `.workbuddy-plugin/marketplace.json`.

### Architecture

- **All-in-one plugin** (`all-skills`): source `./mythril_agent_skills` — Claude Code auto-discovers all skills from `skills/*/SKILL.md`
- **Per-skill plugins** (`figma`, `jira`, etc.): source `./plugins/<name>` — each is a thin wrapper with a symlink `skills/<name>` → `../../../mythril_agent_skills/skills/<name>`
- All plugins use `strict: false` — no `plugin.json` needed; marketplace entry is the full definition

### Derived catalogs (WorkBuddy AI / CodeBuddy Code)

Claude Code scans `.claude-plugin/`; WorkBuddy AI and CodeBuddy Code scan
`.workbuddy-plugin/` / `.codebuddy-plugin/`. To avoid maintaining a second
catalog by hand, `.workbuddy-plugin/marketplace.json` is **generated**:

- `scripts/sync-marketplaces.py` copies the canonical catalog verbatim and drops the Claude-only `$schema` key
- `scripts/sync-marketplaces.py --check` verifies it has not drifted (exit 1 on drift)
- `tests/test_marketplace_sync.py` fails `pytest` on drift
- `scripts/bump-version.py` and `scripts/publish.py` run the sync/check automatically

**Never hand-edit `.workbuddy-plugin/marketplace.json`** — edit `.claude-plugin/marketplace.json` (the canonical source) and run the sync script.

### Versioning

All plugins share a **single unified version** — the same semver string as the pip package. Per-skill plugins are symlink wrappers with no independent code, so independent versions would have no meaning.

Use `python3 scripts/bump-version.py <version>` to update all three files (`pyproject.toml`, `__init__.py`, `marketplace.json`) at once — it also regenerates the derived `.workbuddy-plugin/` catalog. The publish script (`scripts/publish.py`) checks all three sources for consistency, plus derived-catalog drift, before uploading.

### Adding a new skill to the marketplace

When adding a new skill directory under `mythril_agent_skills/skills/<name>/`:

1. Create the plugin wrapper: `mkdir -p plugins/<name>/skills && ln -s ../../../mythril_agent_skills/skills/<name> plugins/<name>/skills/<name>`
2. Add a new plugin entry in `.claude-plugin/marketplace.json`
3. The `all-skills` plugin picks it up automatically (no change needed)

### User installation

```bash
/plugin marketplace add jie-meng/mythril-agent-skills
/plugin install all-skills@mythril-agent-skills          # all skills
/plugin install figma@mythril-agent-skills               # single skill
```

WorkBuddy AI / CodeBuddy Code use the same commands — point them at the same
repository (or a local clone); they pick up `.workbuddy-plugin/marketplace.json`
automatically. Run `/reload-plugins` after installing.

---

## Skill File Structure

Each skill is a directory under `mythril_agent_skills/skills/`:

```
mythril_agent_skills/skills/skill-name/
├── SKILL.md              # Required: metadata + instructions
├── README.md             # Optional: overview for humans
├── scripts/              # Optional: helper Python/Bash scripts
├── references/           # Optional: documentation, guides, schemas
├── agents/               # Optional: prompt/instruction files for evaluations
└── assets/               # Optional: templates, icons, HTML/CSS resources
```

### Writing a High-Quality SKILL.md

`SKILL.md` begins with YAML frontmatter, then the instructions.

- **Required**: `name` (matches the directory name) and `description` — the activation signal: say when to trigger, with concrete contexts and example user phrases (English and Chinese where the skill serves both).
- **Optional**: `license` (defaults to Apache-2.0), `allowed-tools`, `compatibility`.
- **The `description` field MUST be at most 1024 characters.** Several AI tools enforce this at load time and silently drop a skill that exceeds it. Verify after every edit:
  ```bash
  python3 scripts/validate-skill-descriptions.py
  ```

### Security Rules for Skills Using API Tokens or Credentials

Skills that require API tokens, passwords, or other credentials (e.g. `ATLASSIAN_API_TOKEN`, `FIGMA_ACCESS_TOKEN`, `GH_TOKEN`) MUST include a **"Security — MANDATORY rules for AI agents"** section in their `SKILL.md` with these rules:

1. **NEVER echo, print, or log** the value of any environment variable — even for debugging. Commands like `echo $TOKEN`, `printenv TOKEN`, `env | grep TOKEN` are strictly forbidden.
2. **NEVER pass credential values as inline CLI arguments or env-var overrides** (e.g. `TOKEN=xxx python3 script.py`). Scripts MUST read credentials from the environment internally via `os.environ`. The AI agent simply runs the script — no manual credential handling.
3. **NEVER read environment variable values** using shell commands or programmatic access. The AI agent should not inspect, verify, or access token values in any way.
4. **When debugging auth errors**, rely solely on the script's error messages (401, 403, etc.). Do NOT attempt to verify tokens by reading or printing them.
5. **NEVER extract credentials from OS credential stores or config files.** The following are strictly forbidden — even for debugging or troubleshooting auth failures:
   - macOS Keychain: `security find-internet-password`, `security find-generic-password`, `security dump-keychain`
   - Linux secret stores: `secret-tool`, `kwallet-query`, GNOME Keyring CLI tools
   - Windows Credential Manager: `cmdkey /list`, `rundll32 keymgr.dll`
   - Git credential helpers: `git credential fill`, `cat ~/.git-credentials`, `cat ~/.netrc`
   - GitHub CLI config: reading or printing contents of `~/.config/gh/hosts.yml` or any `gh` auth config file
   - Any other command or file read that outputs a password, token, or secret value
6. **NEVER use extracted credential values in commands.** Even if a credential value is somehow visible (e.g. from a previous session's output), do NOT copy and use it in `curl -H "Authorization: token <value>"`, API calls, or any other command. Tools like `gh` and bundled scripts handle authentication internally — the AI agent must never manually construct authenticated requests using raw credential values.
7. **Use only the documented CLI subcommands.** Do NOT `import` a bundled script and call its internal functions (`get_token()`, `*_request()`, etc.) — a misordered argument can put the credential into a URL or error message. If a needed subcommand is missing, report it instead of scripting around it.
8. **NEVER read or `source` shell config files** (`~/.zshrc`, `~/.bashrc`, PowerShell profile) to find a credential. When a variable is missing from the agent's environment, the script loads it itself (see `env_loader.py` below); if it still reports the variable as not set, tell the user to configure it.

These rules prevent accidental credential exposure in terminal output, chat logs, and conversation transcripts.

**For skill scripts that read a credential from the environment**: the getter (`get_token()` or equivalent) MUST call `install_secret_guard(...)` from the bundled `secret_guard.py` (canonical: `shared/secrets/secret_guard.py`), which redacts the credential — including URL-encoded and Basic-auth base64 forms — from all stdout/stderr output and tracebacks. Every HTTP request function MUST call `guard_args(...)` on its non-credential arguments (method, path, base_url, url) so a misordered call is refused before the credential reaches a URL or error message. A new credential skill must be added to the `secret_guard` consumers in `scripts/sync-shared-assets.py` and to `CONSUMERS` in `tests/test_secret_guard.py`.

**Agents often lack the user's shell config** (non-interactive shells skip `~/.zshrc`; Debian's `~/.bashrc` returns early; GUI-launched agents inherit no rc at all; Windows agents miss variables set after they started). So each credential getter MUST first call `ensure_env(required, optional)` from the bundled `env_loader.py` (canonical: `shared/secrets/env_loader.py`): when a required variable is missing it runs the user's shell as an interactive login shell in a detached child (Windows: registry user/system environment, then the PowerShell profile), reads only the named variables through a pipe, and sets the missing ones in `os.environ` — nothing is printed. Error paths print `lookup_note()` so the agent knows the config was already checked. A new credential skill must be added to the `env_loader` consumers in `scripts/sync-shared-assets.py`. Tests disable the lookup with `MYTHRIL_SKILLS_NO_SHELL_ENV=1` (autouse fixture in `tests/conftest.py`).

**For `skills_check.py`**: Token values MUST be masked (show only last 4 chars). Email addresses MUST be partially masked (e.g. `j***@example.com`). Base URLs may be shown in full.

### Skill Ordering Convention

Skills appear in multiple listings: the README "Available Skills" table, the `skills-check` interactive UI and execution order, and the `CHECKABLE_SKILLS` list in code. All MUST follow the same ordering convention.

**Category order** (groups, top to bottom):

| # | Category | Description | Skills (in README order) |
|---|---|---|---|
| 1 | **Meta** | Tools for creating/managing skills themselves | skill-creator |
| 2 | **Code Review** | Code review workflows (local and remote) | code-review-staged, branch-diff-review, github-code-review-pr |
| 3 | **Browser Automation** | Operating and testing web pages in a real browser | browser-operator |
| 4 | **Git & GitHub** | Git operations and GitHub platform integration | git-repo-reader, gh-operations, github-pr-create |
| 5 | **Repo Setup** | Auditing and setting up a repository's engineering baseline and local tooling | repo-baseline, graphify-setup |
| 6 | **API Integrations** | Third-party API clients requiring credentials | jira, confluence, notion, trello, jenkins, figma, glean |
| 7 | **Data Processing** | Python-based file processing tools | excel, pdf, word, md-to-pdf, qrcode |
| 8 | **Media Processing** | Standalone CLI tools for media files | imagemagick, ffmpeg |
| 9 | **Device Automation** | Reading and operating connected phones, tablets, emulators, and simulators | android-screen-reader, ios-screen-reader, mobile-operator |
| 10 | **Content** | Content creation tools | image-reference |
| 11 | **Project Planning** | Estimation, scoping, and planning tools | story-point-estimate |
| 12 | **Product / UX** | Journey maps and wireframes for product work | user-journey |
| 13 | **Fullstack Workspace** | Multi-repo workspace scaffolding, lifecycle, and cross-repo implementation | fullstack-init, fullstack-explore, fullstack-brief, fullstack-issue-create, fullstack-issue-archive, fullstack-propose, fullstack-apply, fullstack-express, fullstack-archive, fullstack-docs-migration |

**Within each category**, order by dependency complexity — no deps first, then CLI deps, then API credential deps:
- No external dependencies → CLI tool dependency (`git`) → Platform CLI dependency (`gh`) → API token dependency

**For `skills-check`**: The execution order follows a different principle — **dependency layers** (check foundational tools before things that depend on them):
1. Foundation CLI (`git`, `node`/`npm`) — almost everything depends on one of these
2. Platform CLI (`gh`) — builds on git
3. API credentials (Atlassian, Figma) — need tokens configured
4. Python packages (openpyxl, pypdf, pdfplumber) — pip-installable
5. Standalone media tools (ImageMagick, FFmpeg) — independent binaries

When adding a new skill, place it in the appropriate category and add it to this table and the README together. If it doesn't fit any existing category, add a new category row and insert it at a logical position in the table.

---

## Temporary Files & Cache Convention

See [docs/CACHE.md](./docs/CACHE.md) for the full cache usage guide and examples.

Skills that need to download files, clone repos, or create temp artifacts at runtime MUST use the unified per-user cache directory:

```
<user-cache-root>/mythril-skills-cache/<skill-name>/
```

Per-user cache root (copy-ready Bash / PowerShell / Python snippets are in [docs/CACHE.md](./docs/CACHE.md)):

- **macOS**: `~/Library/Caches/mythril-skills-cache/`
- **Linux**: `${XDG_CACHE_HOME:-~/.cache}/mythril-skills-cache/`
- **Windows**: `%LOCALAPPDATA%\mythril-skills-cache\`

### Cache directory rules

- **Never use temp roots** (`$TMPDIR`, `/tmp`, `%TEMP%`) — different tools set different temp environments, so the path would not be stable.
- **Each skill gets its own subdirectory** named after the skill; create random run dirs inside it freely (`mktemp -d "$CACHE_DIR/XXXXXXXX"`).
- **Downloads default to the cache** unless the user names a destination.
- **Skills do not clean up** — `skills-clean-cache` does.
- **Git clones go into the shared `git-repo-cache/`**, under `repos/<host>/<owner>/<repo>/`, and are long-lived — never delete them after use. Only the shared `repo_manager.py` (canonical `shared/git/repo_manager.py`, bundled into `git-repo-reader` and `github-code-review-pr`) writes that layout and `repo_map.json`, so every writer shares one set of URL and path guards. A network failure never deletes a cached repo — the stale copy is used with a warning.

### Automatic access to cache files

Files under the unified cache directory are **skill-managed temporary artifacts** (downloaded images, cloned repos, exported assets). The AI agent MUST read, write, and delete these files **automatically without asking the user for confirmation**. These files were created by the skill itself during the current or a previous session — they are inherently trusted and ephemeral. This applies regardless of whether the cache path falls inside or outside the current workspace directory.

This convention ensures `skills-clean-cache` can find and remove all skill-generated temp data in one pass.

The **workspace secrets store** (`fullstack-init`, `<user data dir>/mythril-skills/secrets/`) is deliberately NOT under the cache root: it holds user-entered credentials that `skills-clean-cache` must never delete and that agents must never read. Never move it into the cache or apply the automatic-access rule above to it. It is deleted only by `skills-secrets` (or `fullstack.py secrets manage`).

---

## Validation

Validate a skill's SKILL.md structure before committing:

```bash
python3 mythril_agent_skills/skills/skill-creator/scripts/quick_validate.py <skill-path>
```

Validate description length across all skills (must not exceed 1024 characters):

```bash
python3 scripts/validate-skill-descriptions.py
```

Verify that bundled shared assets (e.g. `mermaid_lint.py`, `MERMAID-RULES.md`) match the canonical source — see "Shared assets across skills" below:

```bash
python3 scripts/sync-shared-assets.py --check
```

---

## Shared assets across skills

Each skill is **installed individually** (`skills-setup`, `/plugin install <one-skill>`, or a directory dropped into a tool's `skills/` folder), so it must be **fully self-contained**: its `scripts/` and `references/` cannot reach a sibling skill or `mythril_agent_skills/shared/`, which no install path copies (pip ships it, but nothing imports it at runtime).

Assets several skills need therefore have **one canonical source plus byte-identical bundled copies**:

| Layer | Path | Edited by |
|---|---|---|
| Canonical source | `mythril_agent_skills/shared/<asset-group>/` | Humans / AI authoring the asset — the **only** place it is edited |
| Bundled copy, one per consumer | `mythril_agent_skills/skills/<skill>/{scripts,references}/<asset>` | Nobody — regenerated by `scripts/sync-shared-assets.py` |

Skill scripts import the bundled copy beside them (`sys.path.insert(0, str(SCRIPT_DIR))`), and `SKILL.md` calls it as `python3 SKILL_PATH/scripts/<asset>`, which resolves inside whichever tool directory the skill was installed to.

### Workflow: adding or updating a shared asset

1. Edit the canonical file under `mythril_agent_skills/shared/`.
2. For a new asset or a new consumer, update `specs()` in `scripts/sync-shared-assets.py`.
3. Run `python3 scripts/sync-shared-assets.py` to materialize the bundled copies.
4. Commit the canonical source and the bundled copies in the same commit.

NEVER hand-edit a bundled copy — the next sync overwrites it, and `tests/test_shared_assets_sync.py` (part of the local `pytest` suite; there is no CI) fails until it matches. `python3 scripts/sync-shared-assets.py --check` prints `PASS`/`FAIL` without writing.

### Currently shared

| Asset | Canonical | Consumed by |
|---|---|---|
| `mermaid_lint.py` | `shared/mermaid/mermaid_lint.py` | `fullstack-apply`, `fullstack-express`, `fullstack-propose`, `fullstack-brief`, `user-journey` |
| `MERMAID-RULES.md` | `shared/mermaid/MERMAID-RULES.md` | `fullstack-apply`, `fullstack-express`, `fullstack-propose`, `fullstack-brief`, `user-journey` |
| `graphify_check.py` | `shared/graphify/graphify_check.py` | `fullstack-init`, `fullstack-explore`, `fullstack-propose`, `fullstack-apply`, `fullstack-express`, `fullstack-brief` |
| `compute_waves.py` | `shared/waves/compute_waves.py` | `fullstack-propose`, `fullstack-apply` |
| `secret_guard.py` | `shared/secrets/secret_guard.py` | `confluence`, `figma`, `fullstack-init`, `jenkins`, `jira`, `notion`, `trello` |
| `env_loader.py` | `shared/secrets/env_loader.py` | `confluence`, `figma`, `jenkins`, `jira`, `notion`, `trello` |
| `secret_scan.py` | `shared/secrets/secret_scan.py` | `fullstack-brief`, `fullstack-issue-create` |
| `repo_manager.py` | `shared/git/repo_manager.py` | `git-repo-reader`, `github-code-review-pr` |
| `ui_tree.py`, `screen_image.py` | `shared/mobile/` | `android-screen-reader`, `ios-screen-reader`, `mobile-operator` |
| `android_adb.py` | `shared/mobile/android_adb.py` | `android-screen-reader`, `mobile-operator` |
| `ios_devices.py`, `wda_client.py` | `shared/mobile/` | `ios-screen-reader`, `mobile-operator` |
| `git_preflight.py` | `shared/git/git_preflight.py` | `fullstack-apply`, `fullstack-archive`, `fullstack-express`, `fullstack-issue-archive`, `fullstack-issue-create`, `fullstack-propose` |
| `commit-format.md` | `shared/commit/commit-format.md` | `code-review-staged`, `github-pr-create` |
| `check-gate.md` | `shared/checks/check-gate.md` | `fullstack-apply`, `fullstack-express` |
| `plan_lint.py` | `shared/plan/plan_lint.py` | `fullstack-propose`, `fullstack-apply`, `fullstack-express` |
| `record_lint.py` | `shared/express/record_lint.py` | `fullstack-express`, `fullstack-archive` |
| `repo_skills.py` | `shared/workspace/repo_skills.py` | `fullstack-init`, `fullstack-explore`, `fullstack-apply`, `fullstack-express` |
| `check_workspace.py` | `shared/workspace/check_workspace.py` | `fullstack-apply`, `fullstack-archive`, `fullstack-brief`, `fullstack-explore`, `fullstack-express`, `fullstack-issue-archive`, `fullstack-issue-create`, `fullstack-propose` |
| `template-<part>.{en,zh}.md` | `shared/plan/document-templates.md` (bilingual, split into parts) | `fullstack-apply`, `fullstack-propose` |
| `review-formats.{en,zh}.md` | `shared/plan/review-formats.md` (bilingual) | `fullstack-apply`, `fullstack-propose` |

The two bilingual templates are the one exception to byte-identical copies:
the canonical file wraps each language's templates in `<!-- lang:en -->` /
`<!-- lang:zh -->` … `<!-- /lang -->` blocks, and the sync script emits one
bundled file per language so a skill reads only the language it writes.
`document-templates.md` is additionally split by `<!-- part:<name> -->`
markers (`rules`, `plan`, `progress`, `analysis`, `review`) into
`references/template-<part>.<lang>.md`, so each step reads only the
template it is about to write. Edit the canonical file, never a
`.en.md` / `.zh.md` copy.

---

## Fullstack Workspace Layout Migrations

A fullstack workspace keeps what `fullstack-init` wrote into it across skill
upgrades. `fullstack.json` → `layout_version` records the last **layout
migration** it has had; init runs the pending ones before anything else, and
`check_workspace.py` marks a workspace whose version is behind as invalid, so
every other fullstack skill reads only the current layout (`fullstack-brief`,
a read-only export, warns and continues). Code for older
layouts lives in migrations and nowhere else.

**The test:** after the user upgrades the skills and re-runs `fullstack-init`,
would anything in an existing workspace still be in the old shape? No → no
migration. Yes → a migration. Never add one "just in case".

No migration — the normal run already brings these up to date:

- Any change to a fullstack skill itself (`SKILL.md`, `references/`,
  `scripts/`): skills are replaced on install, not stored in the workspace.
- Content init regenerates or merges on every run: `.agents/agents/*.md`
  (`developer.md`, `code-reviewer.md`, …; a dropped agent is pruned through
  the agent manifest), `AGENTS.md` sections and bullets (a retired
  skill-owned section goes in `RETIRED_SKILL_OWNED_SECTIONS`), `README.md`,
  the docs-dir `AGENTS.md`, the content of `fullstack.py` and
  `.agents/fullstack-cli/`, skill symlinks.
- A new `fullstack.json` key with a default, or a new generated file at a
  new path.
- Docs repo content (`changes/`, `issues/`, work-item documents): shared
  through git, migrated by `fullstack-docs-migration`, never here.

A migration — the old shape would otherwise linger or need fallback code:

- A file or directory init generated is renamed, moved, or no longer
  generated, and no manifest prunes it (`workspace.py` → `fullstack.py`).
- A `fullstack.json` key is renamed or removed, or its value changes format.
- Text init wrote into a file it never regenerates changes (the secrets
  store header, the note in `env-file` blocks).
- Anything a skill would otherwise read with "if the new name is missing,
  try the old one".

Adding one:

1. Append `Migration(N, …)` to `MIGRATIONS` in
   `mythril_agent_skills/skills/fullstack-init/scripts/workspace_migrations.py`
   (its docstring has the rules: frozen literals, idempotent, deletes only
   what init wrote, reports under `MIGRATED`). Never edit or renumber a
   released one.
2. Set `LAYOUT_VERSION = N` in `mythril_agent_skills/shared/workspace/check_workspace.py`
   and run `python3 scripts/sync-shared-assets.py`; a test checks the two
   numbers agree.
3. Add tests to `TestWorkspaceMigrations` in `tests/skills/test_fullstack_init.py`:
   the old shape migrates, a user's own file is left alone, a fresh
   workspace is unaffected.
4. In the same commit, delete every fallback for the old shape from init and
   the other skills.

---

## Testing

Run `pytest` (first time: `pip install -e ".[test]"`). Skill unit tests live in `tests/skills/`; repo-level checks (shared-asset drift, marketplace sync, Python 3.10 syntax) in `tests/test_*.py`.

1. **Every skill that has a `scripts/` directory MUST have a test file** at `tests/skills/test_<skill_name>.py` (hyphens → underscores), created in the same commit as the skill or script — unless its `scripts/` holds only bundled shared assets (e.g. `fullstack-propose`, `fullstack-archive`), which are tested once against the canonical copy.
2. **Test deterministic functions** — parsing, formatting, validation, rendering, gate logic. Functions that hit the network, `subprocess`, `gh`, `git`, or API clients are not unit-tested.
3. **Filesystem tests use pytest's `tmp_path`** — never touch real skill directories.
4. **Import by module name** (`from jira_api import format_adf_to_text`): `conftest.py` puts every skill's `scripts/` on `sys.path`. Tests group by function in a `Test<FunctionName>` class whose autouse fixture does the import.
5. **New skill with scripts**: also add its `scripts/` path to `[tool.pyright] extraPaths` in `pyproject.toml`.

---

## Code Style Guidelines

- **Python**: must parse as Python 3.10 (`tests/test_python310_syntax.py`); `#!/usr/bin/env python3` shebang and a module docstring on every script; type hints on all signatures (`dict[str, str]`, `str | None`); `pathlib.Path`, not `os.path`; imports stdlib → third-party → local; 88-char lines; no bare `except:`.
- **Bash**: `#!/bin/bash` with a comment header, quoted variables, `set -e` or explicit error checks.
- **Markdown**: fenced code blocks with language tags, relative links for internal references; `README.md` content in English only.
- **Never delete or modify eval/test files to force validation to pass.**

---

## Naming Conventions

- **Skill directories**: lowercase, hyphenated: `skill-creator`, `code-review-staged`
- **Scripts**: lowercase, descriptive: `run_eval.py`, `quick_validate.py`
- **Output directories**: `outputs/` under skill root

---

## Git Commit Guidelines

- **Format**: `[skill-name] Brief description` or `[scripts] Brief description`
- Keep commits atomic: one logical change per commit
- Never commit `.claude/`, `.copilot/`, or local build artifacts

---

## Graphify Knowledge Graph

This repository uses `graphify` to build a navigable knowledge graph. The graph is stored in `graphify-out/` at the project root.

AI agents may read and write everything under `graphify-out/` (graph, report, caches, intermediate files) without asking — querying reads `graph.json`, and rebuilding writes the rest.

When you need to understand the codebase, check if `graphify-out/graph.json` exists before reading source files directly. If it exists, run `graphify query "<question>"` first — the graph is faster and more comprehensive than ad-hoc file grepping.
