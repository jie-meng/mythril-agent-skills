---
name: graphify-setup
description: >
  Sets up, updates or repairs a personal graphify code graph for a repository,
  never committed to git: installs or upgrades the graphify CLI, refreshes the
  graphify skill in the user's AI tools, builds or updates the graph from the
  repo root (local, no API key), installs the git hooks that keep it current,
  narrows the scope of large repos, prunes old snapshots, recommends which repos
  should have a graph, and removes graphify from a repo cleanly. Reports first,
  then asks. Takes paths, or the current project; on a fullstack workspace root
  it does every repo that already has a graph. Use for "graphify
  setup", "set up graphify", "update graphify", "refresh the graph here",
  "fix graphify", "graphify hooks", "graphify-out is huge", "搞好 graphify", "初始化 graphify",
  "更新 graphify", "修复 graphify", "给这个项目建图谱", "清理 graphify 快照", "取消图谱", "remove graphify from this repo". NOT for asking
  questions of a graph, or a semantic graph of documents (use graphify).
license: Apache-2.0
---

# Graphify Setup

One idempotent script brings a repo's graphify graph to a known good state.
The graph is one person's local index: nothing it creates is committed, and
`.gitignore`, `.gitattributes`, `AGENTS.md` and `CLAUDE.md` stay untouched.

`SKILL_PATH` is this skill's installed directory. Reply in the user's language.

## 1. Report first

```bash
python3 SKILL_PATH/scripts/graphify_setup.py [PATH ...]
```

`PATH` is one or more repos (or directories inside them), or one fullstack
workspace root; default: the current directory. Repos the user names are the
only ones touched. Without `--apply` nothing is changed. A
workspace with many snapshots takes a minute or two to scan.

Always start here, also when the user asked for an update. Tell them the state
in a few lines and what it means, one line per repo, from the `VERDICT` lines:

| Verdict | Meaning |
|---|---|
| `nothing to do` | Graph, hooks and scope are in order |
| `update: …` | It works, but is behind the code or its scope, an old CLI, or has over 100 MB of old snapshots |
| `repair: …` | Something is broken: an unreadable graph, missing or outdated hooks, submodule code in the graph, files not ignored |
| `build: …` | No graph yet, and the repo is large enough for one to help; `(optional)` is medium size |
| `not worth a graph` | Small, or no commit in 90 days; recommend not building one |

**Recommendations.** Also pass these on, as three short lists: worth adding,
optional, worth removing. A workspace report ends with every repo without a
graph, marked `add`, `optional` or `skip`; an `advice` line marks a graph that
is hardly worth keeping (`remove`) or depends on use (`optional`). They rest on
file counts and recent commits only, so say why, and let the user's knowledge of
the repo win. Never add or remove a graph on a recommendation alone.

The `[environment]` verdict covers the CLI and the AI tools; they are shared
by every repo. Pi uses the shared `~/.agents/skills/graphify`; if the report
names a leftover copy under `~/.pi`, offer to delete it after the apply.

## 2. Ask, then apply

- **Nothing to do anywhere** → say so and stop. Do not ask, do not run,
  unless the user asked for an option by name.
- **Something to do** → say what would change and what would be deleted
  (snapshots cannot be brought back; the CLI upgrade is global), give your
  recommendation, and ask once.
- **The user already said to go ahead without asking** ("直接更新", "不用问",
  "just do it") → report, then apply without a stop. A plain "update graphify"
  is not that.

```bash
python3 SKILL_PATH/scripts/graphify_setup.py [PATH ...] --apply
```

Pass the same options in both steps. A first build of a large repo can take
minutes: use a long timeout or run it in the background. In a workspace where
only some repos need work, apply to those paths instead of the root.

| Option | Effect |
|---|---|
| `--apply` | Make the changes; every option below needs it to take effect |
| `--remove` | Take graphify out of the named repos, see below |
| `--exclude PATH` / `--include PATH` | Keep a path out of the graph / undo that (relative to the repo root, repeatable, remembered) |
| `--accept-size` | Index a large repo in full (remembered) |
| `--untrack` | Remove a committed `graphify-out/` from the index |
| `--remove-nested PATH` | Delete a `graphify-out/` in a subdirectory, by the path the report gives |
| `--tools NAME` | Also register an AI tool the report lists as not registered |
| `--reminder` | Add a graphify note to a git-ignored `CLAUDE.local.md` (Claude Code) |
| `--no-upgrade` | Keep the installed CLI version |

## What `--apply` repairs

The same command is the repair: it checks each part and brings it back to the
wanted state.

| Problem | What the run does |
|---|---|
| Outdated CLI, or a tool's graphify skill behind it | Upgrades both |
| Missing or outdated git hooks | Reinstalls them, keeping other hook content |
| Missing or stale graph | Builds or updates it |
| Unreadable `graph.json` | Moves it to `graph.json.broken`, restores the newest snapshot (one with semantic nodes first), then updates it |
| Graph built from a subdirectory | Asks for the scope, then rebuilds from the root |
| Submodules or vendored code in the graph | Excludes them; their nodes go |
| `graphify-out/` not ignored | Adds it to `.git/info/exclude` |
| Cache-only `graphify-out/` in a subdirectory | Deletes it |
| Piled-up snapshots | Keeps the newest, plus the one with the most semantic nodes |

It does not repair a graph whose content is wrong because of a graphify bug,
and it does not regenerate the semantic part of a graph (`/graphify` does).

## Act on the result

**Exit 3 — a `DECISION` line needs the user**, in either step. Ask, then run
`--apply` on that repo's path with the matching option. Never choose for them:

- **Large repo, or an old graph built from one subdirectory.** Show the
  largest directories from the line, and recommend what to exclude: tests,
  generated code, samples, or parts they never work on. `--exclude` takes
  the paths; `--accept-size` indexes everything. The graph is always built
  from the repo root, because the hooks cannot maintain a subdirectory graph.
- **`graphify-out/` is committed.** `--untrack` stages its deletion for the
  whole team once committed, so get a clear yes. Do not commit it yourself.

- **`.graphifyignore` is committed.** The script does not edit a shared file.
  Offer to add the listed lines, or let the user do it, then re-run.

**Exit 1 — a `FAILED` line.** Report it with its message. Other repos of a
workspace were still processed. Do not work around it by hand-editing hooks.

**Exit 0 after `--apply`.** Summarize in a few lines: CLI version, nodes, hooks, space freed,
exclusions. Pass on every `note`, especially:

- `hooks skipped`: the hooks directory is committed or shared, so the graph
  has to be refreshed with `graphify update .`.

**`nested` lines** are old `graphify-out/` directories in subdirectories.
Graphify reads the one in the current directory, so an agent working there
gets outdated answers without an error. A leftover with only a parse cache is
deleted by the run. For any other, pass on its size, date and what the line says
about LLM output. Recommend deleting it only when the line says `nothing an LLM
produced`; otherwise say what would be lost. Ask either way.
Delete only what they agree to, with `--apply --remove-nested`.

Submodules and vendored directories are excluded automatically; `--include`
brings one back.

## Remove graphify from a repo

For "remove the graph", "清理干净", "取消图谱". Same two steps:

```bash
python3 SKILL_PATH/scripts/graphify_setup.py PATH ... --remove          # list
python3 SKILL_PATH/scripts/graphify_setup.py PATH ... --remove --apply  # delete
```

It deletes `graphify-out/` (also in subdirectories) with all snapshots, the git
hook blocks, the merge driver, and what this skill put into `.graphifyignore`,
`CLAUDE.local.md` and `.git/info/exclude`. Other hook content and the user's
own lines stay. The CLI and the AI tools' graphify skill are shared by all
repos and stay too.

Show the list and ask before `--apply`; it cannot be undone. Code graphs can be
rebuilt for free, but name any `semantic nodes` or `possibly LLM output`: those
cost tokens. Committed files are never edited: `note` lines name
the ones that still mention graphify, and committed or shared hooks that would
build the graph again. Pass them on and offer to clean them up. Setups older
than the managed block leave their plain lines in `.git/info/exclude`; they are
harmless. A whole workspace is
refused; pass the repos the user chose.

## Fullstack workspace

On a directory with `fullstack.json` the script handles each direct child
repo that has a `graphify-out/`, and lists the others without creating a
graph for them. To add some, pass those repos' paths. Scope options and
`--untrack` and `--remove-nested` apply to one repo at a time.

`--reminder` is for a standalone repo; a workspace `AGENTS.md` already
covers graphify.

## What a graph is good for

Say this when the user asks whether it is worth it. It helps with "who calls
this", "what does this change affect", and finding the way in a large
unfamiliar repo. For a known name, path or error text, grep is cheaper.
Graphs only locate code; the source still has to be read. Token savings are
not guaranteed.

## Requirements

Python 3.10+, `git`, and `uv` (or `pipx`) to install graphify.
