# AGENTS.md / CLAUDE.md

## Which file is canonical

| Tool | Reads |
|---|---|
| Codex, Cursor, GitHub Copilot (VS Code / CLI / coding agent), Gemini CLI (when configured), Zed, Warp, Kimi, many others | `AGENTS.md` |
| Claude Code | `CLAUDE.md` (or `.claude/CLAUDE.md`), which can import other files with `@path` |
| Personal, uncommitted notes | `CLAUDE.local.md`, which should be in `.gitignore` |

Recommended layout: **`AGENTS.md` is canonical**, and `CLAUDE.md` points at it
in one of two ways:

- `CLAUDE.md -> AGENTS.md` symlink (`ln -s AGENTS.md CLAUDE.md`). Zero drift,
  but Windows clones without symlink support get a text file holding
  `AGENTS.md`.
- A real `CLAUDE.md` whose first line is `@AGENTS.md`, followed only by
  Claude-specific notes. Works everywhere.

Two separate files with copied text (`identical`) or different text
(`divergent`) will drift. Merge them: put everything true for every agent in
AGENTS.md and keep only Claude-only notes in CLAUDE.md under the import.

`.cursorrules` is legacy. Fold it into AGENTS.md, or into `.cursor/rules/`
for rules that only Cursor needs.

In monorepos, a nested `AGENTS.md` per package is fine. Agents read the
closest one. Keep the root file about the whole repo.

## What a good AGENTS.md contains

Short, true, and verifiable. Everything in it is loaded into every session,
so leave out what the linter already enforces and what a quick `ls` already
shows.

A rule a script can verify belongs in a check, not here: the check's
failure message teaches the rule at the moment it is broken, and costs
nothing in the sessions where it is not. Keep here what no check can say
in advance: which command to run, the layout, where new code goes, design
intent, and what needs a human's yes. See CHECK-OUTPUT.md → "Turn rules
into checks".

```markdown
# AGENTS.md

## Project
<one paragraph: what it is, who uses it, the main runtime/deploy target>

## Tech stack
<language + version, framework, package manager, test runner, linters>

## Layout
<only the top-level dirs and the non-obvious ones; one line each>

## Commands
| Task | Command |
|---|---|
| Setup (first time) | `make setup`  (installs deps + git hooks) |
| Lint | `make lint` |
| Format | `make format` |
| Type check | `make typecheck` |
| Test | `make test` (single test: `pytest tests/test_x.py::TestY`) |
| Run locally | `make run` |

## Conventions
<what the linter cannot enforce: naming, error handling, module boundaries,
where new code goes, patterns to copy, patterns to avoid>

## Testing
<where tests live, naming, fixtures, what must have tests, how to run one>

## Git
<branch naming, commit message format, hooks in .githooks/ (installed by
scripts/install-git-hooks.sh), PR expectations>

## Boundaries
<generated files never hand-edited, secrets never read, dirs not to touch,
commands that need confirmation (migrations, deploys)>
```

## Judging an existing file

Check each claim against the repo:

- **Commands**: does every listed command exist (Makefile target, npm script,
  script file) and still work? The scanner's `docs.stale-refs` finding lists
  candidates.
- **Layout**: do the listed dirs exist? Are important new dirs missing?
- **Stack and versions**: do they match the manifests?
- **Conventions**: does the code follow them? Spot-check two or three files.
  Rules the code ignores are worse than no rules.
- **Size**: under ~15 lines usually means it is missing the commands or the
  conventions. Over ~500 lines costs context in every session, so move the
  detail into `docs/` and link to it.
- **Duplication**: lint rules copied into prose, or a README repeated. Cut
  them and link instead.
- **Checkable rules**: "never edit X", "always add Y", "A must not import
  B". When a script could tell, offer it as a fix item: write the check
  with a fix message, then cut the paragraph.

When updating it, preserve the team's own wording and sections, and fix only
what is stale or missing.
