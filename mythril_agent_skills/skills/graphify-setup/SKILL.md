---
name: graphify-setup
description: >
  Sets up, updates or repairs a personal graphify code graph for a repository,
  never committed to git: installs or upgrades the graphify CLI, refreshes the
  graphify skill in the user's AI tools, builds or updates the graph from the
  repo root (local, no API key), installs the git hooks that keep it current,
  narrows the scope of large repos, and prunes old graph snapshots. Takes a
  path, or uses the current project; on a fullstack workspace root it does
  every repo that already has a graph. Safe to re-run. Use for "graphify
  setup", "set up graphify", "update graphify", "refresh the graph here",
  "fix graphify", "graphify hooks", "graphify-out is huge", "搞好 graphify", "初始化 graphify",
  "更新 graphify", "修复 graphify", "给这个项目建图谱", "清理 graphify 快照". NOT for asking
  questions of a graph, or a semantic graph of documents (use graphify).
license: Apache-2.0
---

# Graphify Setup

One idempotent script brings a repo's graphify graph to a known good state.
The graph is one person's local index: nothing it creates is committed, and
`.gitignore`, `.gitattributes`, `AGENTS.md` and `CLAUDE.md` stay untouched.

`SKILL_PATH` is this skill's installed directory. Reply in the user's language.

## Run it

```bash
python3 SKILL_PATH/scripts/graphify_setup.py [PATH]
```

`PATH` is a repo, any directory inside one, or a fullstack workspace root;
default: the current directory. A first build of a large repo can take
minutes: give the command a long timeout or run it in the background.

What the user should know before the first run on a machine: it upgrades the
graphify CLI, and it deletes old dated snapshots in `graphify-out/`, keeping
the newest and the one with the most semantic (LLM-extracted) nodes. When they only want to look, or ask what would change, use
`--check`, which changes nothing.

| Option | Effect |
|---|---|
| `--check` | Report the state only |
| `--exclude PATH` / `--include PATH` | Keep a path out of the graph / undo that (relative to the repo root, repeatable, remembered) |
| `--accept-size` | Index a large repo in full (remembered) |
| `--untrack` | Remove a committed `graphify-out/` from the index |
| `--tools NAME` | Also register an AI tool the report lists as not registered |
| `--reminder` | Add a graphify note to a git-ignored `CLAUDE.local.md` (Claude Code) |
| `--no-upgrade` | Keep the installed CLI version |

## What a re-run repairs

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
| Piled-up snapshots | Keeps the newest, plus the one with the most semantic nodes |

It does not repair a graph whose content is wrong because of a graphify bug,
and it does not regenerate the semantic part of a graph (`/graphify` does).

## Act on the result

**Exit 3 — a `DECISION` line needs the user.** Ask, then re-run on that repo's
path with the matching option. Never choose for them:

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

**Exit 0.** Summarize in a few lines: CLI version, nodes, hooks, space freed,
exclusions. Pass on every `note`, especially:

- `small repo`: a graph rarely pays off here; grep is enough.
- `hooks skipped`: the hooks directory is committed or shared, so the graph
  has to be refreshed with `graphify update .`.
- `extra graphs`: leftovers in subdirectories. Delete them only when asked.

Submodules and vendored directories are excluded automatically; `--include`
brings one back.

## Fullstack workspace

On a directory with `fullstack.json` the script handles each direct child
repo that has a `graphify-out/`, and lists the others without creating a
graph for them. To add one, run it on that repo's path. Scope options and
`--untrack` apply to one repo at a time.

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
