---
name: fullstack-init
description: >
  Initializes or updates a multi-repo fullstack workspace: discovers repos,
  generates AGENTS.md, creates the docs directory and workspace agents, and
  mounts team skills from the docs repo so they load from the workspace root,
  and creates the workspace's secrets store outside it (credentials agents use
  through `fullstack.py secrets` without reading). Run it first in a new workspace, or again after repos are added or removed.
  Triggers: "fullstack init", "fullstack setup", "全栈初始化", "初始化全栈工作区", "全栈
  init".
license: Apache-2.0
---

# Fullstack Workspace Initializer

Initialize or update a multi-repo fullstack workspace so AI coding assistants
have full cross-repo context. Designed for projects where web, api, ios,
android, and other repos live as sibling directories under one root.

## Design Philosophy

**Re-run it whenever repos, the skills, or the docs change — it never
loses your edits and still brings template updates in.** Every generated
unit is refreshed three-way: what is on disk, what this script generated
last time (the baseline, `.agents/.fullstack-init-baseline.json`), and what
it generates now.

| Unit | How it is refreshed |
|------|---------------------|
| `AGENTS.md` H2 sections | Three-way per section. Skill-owned sections (*Docs-Code Lockstep*, *Workspace Secrets*, *Documentation Diagrams*) always take the template; the retired *Directory Structure* section is removed |
| *Workspace Conventions* bullets | Three-way per bullet; shipped bullets (*Repo Skills* with its skill index, *Team Skills*, *Knowledge Graph*) always take the template; a bullet the template dropped is removed only if you never edited it; your own bullets are never touched |
| *Repositories* table | Row by row: rows follow the current repo set, an untouched row refreshes its detected role / stack / description, an edited row keeps your cells, notes around the table stay. The row of a repo that is gone is removed; the report names it and quotes a row you had edited |
| `.agents/agents/*.md` | Three-way per file |
| `README.md` | Three-way as a whole file; language saved in `fullstack.json`. With no baseline an existing README is kept and the template parked (`Review once`) |
| `<docs-dir>/AGENTS.md` | Three-way per section; with no baseline it is treated as hand-written (nothing is added) |
| Skill symlinks in `.agents/skills/` | Synced to the docs repo's team skills plus `expose_repo_skills` — see *Workspace Skills*. Only links this script made are touched |
| `fullstack.py`, `.agents/fullstack-cli/` | The workspace command-line tool: replaced on every run, not for editing. A `fullstack.py` of the user's own is left alone and reported |
| `fullstack.json`, `<docs-dir>/` content, `scripts/`, real directories in `.agents/skills/` | Never overwritten; directories created if missing |
| Secrets store (outside the workspace) and `secrets_id` in `fullstack.json` | Created once, never overwritten — see *Workspace Secrets* |
| `.claude/settings.json` | Deny rules for the secrets store added when missing; every other key kept |
| Anything an older release left in another shape (a renamed file or config key, a retired file) | Moved to the current layout first by the pending layout migrations — see *Layout Migrations* |

Three-way outcomes, as the report prints them:

| Disk vs baseline | Template vs baseline | Result | Report |
|---|---|---|---|
| untouched | changed | takes the new template | `Refreshed` |
| edited | unchanged | your text stays | `Kept your edits` |
| edited | changed | your text stays; new template written to `.agents/init-pending/<unit>` | `Needs a by-hand merge` |
| no baseline yet, differs | — | your text stays; template parked in `init-pending/` | `Review once` |
| untouched | section dropped by the template | removed | `Refreshed` |
| you deleted it | still in template | stays deleted | — |

User-only sections and bullets always stay, in your order; new template
sections are inserted next to their template neighbour. `--force`
overwrites every generated unit with the template (your edits are lost).

## Handling Already-Initialized Workspaces

When `fullstack.json` **and** `AGENTS.md` both exist, just run the script
— no flags needed (do not pass `--force` unless the user asks to discard
their edits). Then read the report:

0. **`Migrated from an older workspace layout`** — relay each line in
   plain words. A line starting with `left` names something the migration
   would not delete because the user put files there: tell them what to
   move, never delete it for them.
1. **`Needs a by-hand merge` / `Review once`** — for each listed unit, diff
   the file on disk against its template in `.agents/init-pending/`.
   Explain the template change in plain words, propose a merged text that
   keeps the user's intent, and apply it **only after the user confirms**.
   Then delete that pending file. Never resolve one silently.

   **Keeping old content is not the same as keeping old rules.** These
   files instruct every agent in the workspace, so a merged section must
   not tell an agent to do what the current skills forbid. When you keep
   something the template dropped because the workspace still has data in
   that shape, rewrite it as **history**, not as an instruction. Example:
   legacy `changes/archive/*-spike-*/` directories are kept as a
   "read-only legacy records" note, never as a *Spike* row in the category
   table, because today a spike runs as `fullstack-propose` deep mode inside
   the work item's `analysis.md`, and a category row would make an agent
   create new spike directories.
2. **`Review once`** appears on the first run after the baseline was
   introduced: the script cannot tell whether a difference is the user's
   edit or a template update the workspace never received. Ask; old
   template text (e.g. a *Work Tracking* section describing a layout that
   no longer exists) is usually the second case.
3. Pending files left from an earlier run are listed on every run until
   they are merged and deleted.
4. **`removed <repo>` with a quoted row** — the repo is no longer in the
   workspace, and the user had edited its row. Pass the quoted text on; if
   the repo was only renamed or moved away, offer to put the description
   back.
5. **`Skills not mounted`** — relay each line in plain words. A *shadowed*
   line means the user's own `.agents/skills/<name>` (a directory or a
   link of theirs) hides a team skill of the same name: that is their
   choice to keep or remove — never delete it for them. A
   misconfigured `expose_repo_skills` entry names a repo or skill that no
   longer exists: offer to fix the entry.
6. **Close with what changed on disk.** Build the summary from the
   report's sections, not from what a re-run usually does:
   - **Changed** — every `Migrated`, `Created` and `Refreshed` line, in
     plain words: which file and what moved in it. The `fullstack.json`
     line under `Refreshed` names each changed setting as `old -> new`;
     pass those on.
   - **Layout version** — always one line: `layout_version: 1 -> 3,
     migrated` means the workspace was moved to a new layout by the
     migrations listed under `Migrated`; under `Unchanged` it is current
     and no migration ran.
   - **Kept / unchanged** — what kept the user's edits, and anything under
     `Unchanged` (for `fullstack.json`: no setting changed, with the
     current values).
   Never call a unit updated unless the report lists it under `Created`,
   `Refreshed` or `Migrated`. `fullstack.json` holds settings, not template
   text: say a setting changed, not that it was "updated from the
   template".

## Workspace Skills

An agent opened at the workspace root sees only the root's own
`.agents/skills/` (Claude Code: `.claude/skills/`) — never a skill inside a
repo or the docs repo. The script gives each kind of skill a home by who
shares it:

| Layer | Real location | Seen from the workspace root as |
|---|---|---|
| Local | `.agents/skills/<name>/` (a real directory) | Native skill; never touched |
| Team (cross-repo) | `<docs-dir>/.agents/skills/<name>/` (or `.claude/skills/`) | Native skill: mounted as `.agents/skills/<name> -> ../../<docs-dir>/.agents/skills/<name>` |
| Repo | `<repo>/.agents/skills/<name>/` (or `.claude/skills/`; on a name clash `.agents/` wins) | Listed in the *Repo Skills* bullet of `AGENTS.md`, read on demand; mounted like a team skill only when `fullstack.json` lists `"<repo>/<name>"` under `expose_repo_skills` (chosen with `python3 fullstack.py skills`) |

The script also links `.claude/skills -> ../.agents/skills` (skipped with a
note when `.claude/skills` is a real directory). Repo skills are not
mounted by default: names collide across repos, most of them assume the
repo root as their working directory, and every mounted description loads
into every session. Expose one only when it is safe to run from the
workspace root. The index gives each repo skill one line; above 40 repo
skills in the workspace it lists names only, because every session loads it.

To choose them, the user runs `python3 fullstack.py skills` in a terminal
(an interactive picker — do not run it yourself): first a repo with skills
in `.agents/skills/` or `.claude/skills/`, then its skills; the docs repo's
team skills are listed first, read-only, as always mounted. It updates `expose_repo_skills`, the
links, and the marks in `AGENTS.md` without an init run. Asked to mount one
yourself, edit `expose_repo_skills` and re-run init. After a first run, tell
the user in one line that the tool exists.

Mount rules — a link is the script's only when it points at a skill of the
same name inside the docs repo, or inside a repo and recorded in
`.agents/.fullstack-init-skill-links.json`:

- **Same name already in `.agents/skills/`** (your directory, file, or a
  link of yours) → yours wins; reported under `Skills not mounted`.
- **Team skill removed or `expose_repo_skills` entry dropped** → its link is
  removed. A link of the script's that points at an old location is
  re-pointed.
- **Source skill or repo deleted** → the next init run, or opening
  `fullstack.py skills`, removes the dangling link. The `expose_repo_skills`
  entry stays (the skill may only be missing on the current branch, and it
  is linked again when it returns) and is reported until it is unticked.
- **Windows without symlink rights** → a directory junction is made
  instead. It stores an absolute path: re-run init after moving the
  workspace.
- **Two sources claim one name** → team skills first, then
  `expose_repo_skills` in order; later claimants are reported.
- **`.agents/skills` resolves outside the workspace** (it is a link to a
  personal skill library) → nothing is mounted, so no link lands in a
  directory other projects share.
- A malformed `expose_repo_skills` (not a list of `"<repo>/<skill>"`)
  stops the run like any broken config value.

A team skill added to the docs repo after the last run is mounted by the
next run — tell the user to re-run init after pulling one.

## Workspace Secrets

Credentials an agent must use but never see go into a per-user store
**outside** the workspace, one per workspace:
`<data dir>/mythril-skills/secrets/<secrets_id>/credentials.ini` (macOS
`~/Library/Application Support`, Linux `${XDG_DATA_HOME:-~/.local/share}`,
Windows `%APPDATA%`; `MYTHRIL_SECRETS_HOME` replaces the `.../secrets`
path). It is not the skill cache: `skills-clean-cache` must never delete it,
and agents may not read it.

What init does:

- Saves a `secrets_id` in `fullstack.json` (kept on re-runs, so a moved
  workspace keeps its store) and creates the store with a commented example
  (format: INI, one `[group]` per service or environment, `KEY = value`,
  dotted groups inherit) — never overwritten.
- Adds `Read(//<store>/**)` to `permissions.deny` and the store to
  `sandbox.filesystem.denyRead` in the workspace's `.claude/settings.json`.
  Deny rules hold in every permission mode; the sandbox rule matters only
  when the user turns the sandbox on.
- Writes the *Workspace Secrets (MANDATORY)* section of `AGENTS.md`, the
  rules for every agent, and installs `secret_store.py`, `secrets_tui.py`,
  and `secret_guard.py` into `.agents/fullstack-cli/` for
  `python3 fullstack.py secrets`.
- A workspace whose `secrets_id` was lost (`fullstack.json` deleted or
  rewritten) is reconnected to the store last used at its path that no live
  workspace claims, reported as `secrets store reconnected`; only when there
  is none does it get a new, empty store. A workspace that was also moved
  cannot be matched by path: in `secrets manage`, the user selects the old
  store (marked "no workspace uses it") and presses `a` to attach it.
- A store deleted with `skills-secrets` (the global cleaner for finished
  projects: it lists stores as in use or not referenced and deletes the
  chosen ones, with the values `env-file` copied into workspace files) is
  recreated empty by the next init under the same `secrets_id`; the deleted
  values are gone for good.
- A copied workspace whose `secrets_id` is live at another path is reported
  under `Review once`: the two share one store until the user runs
  `python3 fullstack.py secrets manage`, which offers share / copy / empty.

`fullstack.py secrets` commands — agent-safe ones never print a value;
`manage`, `set`, and `edit` refuse to run without a terminal:

| Who | Command | Does |
|---|---|---|
| Agent | `list`, `check GROUP[,GROUP] [KEY...]` | Names, set / empty, lengths; `check` exits 1 when a key is empty |
| Agent | `require GROUP KEY... [--note TEXT]` | Adds empty keys for the user to fill; prints what to ask for |
| Agent | `run GROUP[,GROUP] [--file KEY] [--stdin KEY] -- CMD` | Values as env vars (`{file:KEY}` → private temp file, deleted after); child output redacted |
| Agent | `env-file GROUP[,GROUP] PATH` | Writes a managed block into a git-ignored dotenv / `.properties` file, records it, and adds its deny rule |
| Agent | `cat PATH`, `check-file PATH`, `scan PATH... \| --staged REPO` | Read with values redacted; compare keys; find stored values (exit 1) |
| User | `edit` | nvim, else vim (no swap, viminfo / shada, backup, or undo file); validated after saving |
| User | `set GROUP KEY` | Hidden prompt for one value |
| User | `manage` | curses: stores by workspace path → groups → keys; add, rename, delete, copy to clipboard, show a value for 5 seconds |

After a first run, tell the user in one line where the store is and that
`python3 fullstack.py secrets edit` opens it. Never open, read, or print the
store yourself — not to "check the template", not after the user edits it.

## Docs Directory — Independent Git Repo

The shared docs directory is an **independent git repository**, NOT managed
by the workspace git. It does NOT use feature branches — work tracking docs
are committed directly to its main branch.

The name is configurable (defaults to `central-docs`) and stored in
`fullstack.json`.

### Choosing the docs dir name

1. **Check if `fullstack.json` exists** — if YES, docs dir is already
   configured. No need to ask. Run the script.
2. **Check if user specified a name** in their prompt — if YES, pass
   `--docs-dir <name>`.
3. **Otherwise, ask the user** — the name is hard to change later, so do not silently use the default:
   > What should I name the shared docs directory? (default: `central-docs`)

The name must be a single plain directory name (no `/`, `\`, `..`, or
leading dot). The script refuses — exit 1, nothing written — when:

- `--docs-dir` differs from the `docs_dir` saved in `fullstack.json` while
  that directory still exists. Renaming is manual: move the directory,
  edit `docs_dir`, re-run without `--docs-dir`.
- `fullstack.json` is not valid JSON. Show the error to the user and fix
  the file with them; never delete it to make the run pass.

## Usage

`SKILL_PATH` is this skill's installed directory (the folder holding this SKILL.md); run scripts from the user's working directory, not from inside it.

```bash
python3 SKILL_PATH/scripts/workspace_init.py                         # first run
python3 SKILL_PATH/scripts/workspace_init.py --docs-dir my-docs      # custom docs dir
python3 SKILL_PATH/scripts/workspace_init.py --lang zh               # Chinese README
python3 SKILL_PATH/scripts/workspace_init.py --github                # repos are on GitHub
python3 SKILL_PATH/scripts/workspace_init.py --no-github             # repos are NOT on GitHub
python3 SKILL_PATH/scripts/workspace_init.py --express-commit-target trunk # express commits to the default branch
python3 SKILL_PATH/scripts/workspace_init.py                         # re-run: three-way refresh
python3 SKILL_PATH/scripts/workspace_init.py --force                 # re-run: overwrite, discard edits
python3 SKILL_PATH/scripts/workspace_init.py --dry-run               # preview only
python3 SKILL_PATH/scripts/workspace_init.py --json                  # JSON output
```

### Choosing the GitHub repos setting

1. **Check if `fullstack.json` exists and has `github_repos` set** — if YES,
   the setting is already configured. No need to ask. Run the script.
2. **Check if user specified it** in their prompt (e.g., "repos are on GitHub",
   "仓库在GitHub上") — if YES, pass `--github`.
3. **Otherwise, ask the user** — it decides whether later skills create PRs, so do not silently use the default:
   > Are these repositories hosted on GitHub or GitHub Enterprise? (yes/no)
   >
   > If yes, `fullstack-apply` will be able to create Pull Requests
   > automatically after implementation and review are done.

   This includes GitHub Enterprise with custom domains (e.g., `git.company.com`).
   If the user answers yes, pass `--github`. If no, pass `--no-github`.

The setting is saved to `fullstack.json` as `"github_repos": true|false` and
persists across re-runs. Changing it requires passing `--github` or
`--no-github` explicitly on a future run.
A saved value that is not a JSON boolean (a quoted `"false"` is the usual
slip) stops the run with an error: show it to the user and fix the value,
or ask which they meant and pass `--github` / `--no-github`.

### Choosing express's commit target

`express_commit_target` sets where `fullstack-express` commits:

- `branch` — a feature branch and a PR.
- `trunk` — straight to each repo's default branch, no PR, for
  trunk-based teams.

Once saved, express uses it without asking; while it is not set, express
asks each time. So init never saves a value nobody chose: do not ask about
it on a first run, and pass `--express-commit-target branch|trunk` only when
the user says so ("we do trunk-based development", "主干开发", "express
默认直接提交到 main"). After a first run, tell the user in one line that the
setting exists and stops the question. A re-run keeps a saved value.
`fullstack-apply` always uses a feature branch. A saved value other than
`branch` or `trunk` stops the run with an error: show it to the user and fix
the value with them.

A workspace initialized by an earlier release may hold a `branch` that init
wrote by default. When the user is surprised that express no longer asks,
that is why: save the value they want.

### README language selection

The generated `README.md` includes a usage guide for the fullstack skills.
Its language is controlled by the `--lang` flag:

- `--lang zh` — Chinese
- `--lang en` — English (default)

**Choosing the language**: the language is saved to
`fullstack.json` (`readme_lang`), so a re-run in another conversation
language does not flip the README.

1. **First run** (no `fullstack.json`): any Chinese character in the
   user's prompt → `--lang zh`; otherwise `--lang en`.
2. **Re-run**: omit `--lang` — the saved language is used (a workspace
   that predates the setting keeps its current README's language). Pass
   it only when the user asks to switch.

## Workspace Agents

Five subagents are generated in `.agents/agents/` on every run. Each file
contains YAML frontmatter (`name`, `description`, `mode: subagent`,
`permission` with the `edit` policy only) compatible with OpenCode and
Claude Code, followed by role-specific instructions. Tools that support
native subagent discovery (OpenCode, Claude Code, Cursor, Copilot, pi) receive symlinks so their
subagent systems automatically discover these agents:

| Agent | File | Role | Permissions |
|-------|------|------|-------------|
| Planner | `planner.md` | Analyzes requirements and architecture, writes `analysis.md`/`plan.md` directly into the work directory (large items), returns a short summary | writes the work directory only; read-only on code |
| Plan Reviewer | `plan-reviewer.md` | Audits the written plan against the original requirements before implementation (coverage, contracts, referenced-code existence, testability), returns findings for `review.md` | read-only on code |
| Developer | `developer.md` | Implements code — the only agent that writes production code; stages changes, orchestrator commits | full access |
| Code Reviewer | `code-reviewer.md` | Reviews with falsification mindset, returns findings for `review.md` | read-only on code |
| Debugger | `debugger.md` | Root-cause analysis for fix work type; temporary debug edits allowed, never commits | scoped debug edits |

These are refreshed three-way on every run: an untouched file takes the
new template, a file you edited is kept, and when both changed the new
template waits in `.agents/init-pending/agents/` for a by-hand merge.
Agent files written before the baseline existed count as untouched,
because earlier releases always regenerated them.

### How AI tools discover these agents

On every run, the script creates relative symlinks from tool-specific
agent directories to `.agents/agents/`:

```
.opencode/agents -> ../.agents/agents   (OpenCode subagents)
.claude/agents   -> ../.agents/agents   (Claude Code subagents)
.cursor/agents   -> ../.agents/agents   (Cursor subagents)
.copilot/agents  -> ../.agents/agents   (Copilot subagents)
```

pi (pi-subagents) reads `.agents/agents/` directly — no symlink needed, and
its call shape is `subagent({ agent: "code-reviewer", task: "..." })`.

When you launch OpenCode (or Claude Code, Cursor, Copilot, pi) from the
workspace root, these tools automatically discover and register the
five agents as available subagents. The main AI agent can then use
the `task` tool (or equivalent) to delegate work:

```
task("review the staged changes", subagent_type="code-reviewer")
```

**One portability rule for these files**: declare only the `edit`
permission. A `bash` key is OpenCode-only and pi-subagents *rejects* the
whole agent file when it appears (`permissions.bash is unsupported; ...
leaves bash policy to pi-guard`) — the agent then silently does not exist,
while the skills keep instructing delegation to it. Shell policy is
owned by the host tool.

If a tool's agents directory already exists as a regular directory
(user-created), the symlink is skipped to avoid overwriting user content.

### Agent delegation rules

- **Workspace-level agents** handle cross-repo coordination
- If a repo has its own `.agents/agents/`, workspace agents **defer to
  repo-level agents** for that repo's internal concerns
- Code Reviewer is **read-only on source code** — fixes are done by Developer
- Plan Reviewer is **read-only too**, and audits plans instead of diffs:
  it runs during propose (before code exists), never during apply, and
  never rewrites the plan — the plan's author (Planner, or the orchestrator
  on a small item) revises
- Debugger debugs hands-on with **temporary, uncommitted**
  instrumentation and returns root-cause analysis + a fix spec; it
  never commits — Developer implements and ships the fix
- Debugger is invoked for `fix/` type work items (propose) and as
  escalation for non-obvious failures during apply

## Layout Migrations

`fullstack.json` records `layout_version`, the last layout migration the
workspace has had. Every run applies the pending ones first, oldest first,
before it reads the config or generates anything — renaming a config file
or key, deleting a file this skill generated under an old name, rewriting
a line it wrote into a file it never regenerates. The report lists them
under *Migrated from an older workspace layout*; `--dry-run` lists what
would run and changes nothing. A new workspace is stamped with the current
version and runs none.

The other fullstack skills read only the current layout:
`check_workspace.py` marks a workspace with an older `layout_version`
invalid and sends the user here, so re-running init is all an upgrade
needs. A `layout_version` newer than this skill knows stops the run before
anything is written: an older init would bring back what a newer one
migrated away. The user updates the skills instead.

## Typical Workspace Layout

```
project-workspace/
├── AGENTS.md                     # Refreshed three-way on re-runs
├── README.md                     # Refreshed three-way (language saved)
├── fullstack.py                  # Workspace command-line tool (`skills`)
├── fullstack.json                # docs_dir, github_repos, readme_lang, express_commit_target, expose_repo_skills, secrets_id, layout_version
├── .opencode/
│   └── agents -> ../.agents/agents/   # OpenCode subagent symlink
├── .claude/
│   ├── settings.json             # Deny rules for the secrets store (merged, never replaced)
│   ├── agents -> ../.agents/agents/   # Claude Code subagent symlink
│   └── skills -> ../.agents/skills/   # Claude Code skill symlink
├── .cursor/
│   └── agents -> ../.agents/agents/   # Cursor subagent symlink
├── .copilot/
│   └── agents -> ../.agents/agents/   # Copilot subagent symlink
├── .agents/
│   ├── .fullstack-init-baseline.json  # What the last run generated (three-way base)
│   ├── .fullstack-init-skill-links.json  # Repo-skill links the script made
│   ├── fullstack-cli/            # Modules of fullstack.py (skills, secrets)
│   ├── init-pending/             # Templates awaiting a by-hand merge (if any)
│   ├── agents/                   # Refreshed three-way
│   │   ├── planner.md            # + YAML frontmatter for subagent tools
│   │   ├── plan-reviewer.md
│   │   ├── developer.md
│   │   ├── code-reviewer.md
│   │   └── debugger.md
│   └── skills/                   # Your skills (preserved) + mounted links
│       ├── my-local-skill/       # Real directory: local only, never touched
│       └── release-train -> ../../central-docs/.agents/skills/release-train
├── central-docs/                 # Independent git repo (preserved)
│   ├── .git/
│   ├── .agents/skills/           # Team skills, shared through git
│   ├── AGENTS.md
│   ├── changes/
│   │   ├── feat/                 # Active feature work
│   │   ├── refactor/             # Active refactor work
│   │   ├── fix/                  # Active fix work
│   │   └── archive/              # Completed work (YYYY-MM-DD-<type>-<name>/)
│   ├── issues/                   # Issue records (pre-work-item)
│   │   └── archive/              # Closed issues (name unchanged)
├── scripts/                      # Preserved (user content)
├── web/                          # Independent repo
├── api/                          # Independent repo
└── ios/                          # Independent repo
```

## Requirements

- Python 3.10+
- `git` CLI
