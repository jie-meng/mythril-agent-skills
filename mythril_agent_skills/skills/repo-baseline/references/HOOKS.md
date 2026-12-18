# Git hooks: committed, thin, symlinked

## The model

```
repo/
├── .githooks/                 # committed: the hooks themselves
│   ├── pre-commit             # thin: calls the repo's lint / format check
│   ├── pre-push               # thin: calls the repo's tests (and type check)
│   └── commit-msg             # optional: calls scripts/check-commit-msg.sh
├── scripts/
│   ├── install-git-hooks.sh   # committed: links .githooks/* into .git/hooks
│   └── lint.sh / test.sh      # or Makefile targets / package.json scripts
└── .git/hooks/                # local, never committed
    ├── pre-commit -> ../../.githooks/pre-commit
    └── pre-push   -> ../../.githooks/pre-push
```

Why:

- Git never commits `.git/hooks`, so hooks kept only there are invisible to
  teammates and lost on every fresh clone.
- With symlinks, each local hook is the committed file itself. Pulling a hook
  change updates every clone at once, with no reinstall. The installer only
  has to run again when a hook is added or removed.
- Thin hooks mean one source of truth. The real commands live in the repo
  entry points, which CI and humans call too. A hook must never carry its own
  copy of a lint command that drifts from CI.

## Templates

`SKILL_PATH/assets/githooks/` contains:

| File | Copy to | Fill in |
|---|---|---|
| `pre-commit` | `.githooks/pre-commit` | `{{PRE_COMMIT_COMMANDS}}` → fast checks: `make lint`, `npm run -s lint`, `./scripts/check.sh lint format` |
| `pre-push` | `.githooks/pre-push` | `{{PRE_PUSH_COMMANDS}}` → `make test`, `npm test`, `./scripts/check.sh typecheck test` |
| `commit-msg` | `.githooks/commit-msg` (optional) | `{{COMMIT_MSG_COMMANDS}}` → `./scripts/check-commit-msg.sh "$1"` |
| `install-git-hooks.sh` | `scripts/install-git-hooks.sh` | nothing (change `HOOKS_SRC_NAME` only if the dir is not `.githooks`) |

After copying:

```bash
chmod +x .githooks/* scripts/install-git-hooks.sh
git add .githooks scripts/install-git-hooks.sh
git update-index --chmod=+x .githooks/* scripts/install-git-hooks.sh  # Windows clones
scripts/install-git-hooks.sh
```

Delete a template's placeholder line when that hook has nothing to do: never
leave a `{{…}}` placeholder behind. Drop the hook entirely if it is empty.

## What goes in which hook

| Hook | Budget | Put here | Keep out |
|---|---|---|---|
| pre-commit | a few seconds | lint and format check (staged files when the tool supports it), secret scan (`gitleaks protect --staged`), checks for generated files or shared-asset drift | full test suites, builds, network calls |
| pre-push | under a minute or two | unit tests, type check, quick build | e2e suites, deploys |
| commit-msg | instant | message format (Conventional Commits, ticket id) | anything that reads the diff |

A hook's output is what an agent reads after every `git commit` it makes,
so it follows the same contract as the entry points (CHECK-OUTPUT.md): one
line per passing check, `path:line: message` plus the fix for a failure.
A hook that calls `scripts/check.sh` gets this for free; set
`CHECK_FAIL_FAST=1` in a hook that should stop at the first failure.

Checking only staged files: let the entry point accept `--staged`, or use
`git diff --cached --name-only --diff-filter=ACMR` inside the repo script, not
inside the hook. Tools that do this out of the box include `lint-staged`
(JS), `ruff check $(git diff …)`, and `pre-commit` (Python framework).

## The installer

`install-git-hooks.sh`:

- links every file in `.githooks/` (except `*.local`, `*.md`, dotfiles) into
  `$(git rev-parse --git-common-dir)/hooks`. Linked worktrees share that dir,
  so one run covers all of them.
- uses a relative link target (`../../.githooks/x`) in the normal layout, so
  the clone can be moved.
- keeps a foreign hook already in place as `<name>.local`, and the repo hook
  runs it first. Personal hooks (graphify, a sensitive-word check, IDE hooks)
  keep working, and nothing is deleted.
- removes links whose hook was deleted from the repo.
- refuses to run while `core.hooksPath` is set, because git would ignore the
  links.
- `--uninstall` removes the links and restores the `.local` hooks.

Wire it in so nobody has to remember it:

| Stack | Wiring |
|---|---|
| Node | `"prepare": "sh scripts/install-git-hooks.sh || true"` in `package.json` (`prepare` runs on `npm install`; `|| true` keeps CI and tarball installs from failing) |
| Make | a `setup:` target that runs it, listed first in the README |
| Python | a `make setup` / `just setup` / `scripts/bootstrap.sh` step, since pip has no install hook |
| Gradle | a task that runs it, with `preBuild.dependsOn` only if the team agrees |
| Anything | one line in README → Development setup, and in AGENTS.md → Commands |

## Existing setups: what to recommend

| Found | Recommendation |
|---|---|
| Nothing | `.githooks/` + installer (Recommended) |
| Hooks only in `.git/hooks` (not committed) | Ask what each one is for. Team checks move into `.githooks/` + repo scripts. Personal ones stay local, and the installer keeps them as `.local`. |
| `core.hooksPath=.githooks` | It works, and it is the usual Windows fallback. Offer migration to symlinks, matching the team's convention (`git config --unset core.hooksPath`, then run the installer); do not force it. |
| husky / lefthook / simple-git-hooks / pre-commit framework | A legitimate committed-hooks setup: **keep it** (Recommended). Check that its hooks call the repo entry points, that it is up to date (husky 9 plain scripts, no `husky.sh` sourcing, no v4 `package.json#husky`), and that installation is automatic. Offer to replace it with `.githooks/` only if the user wants zero hook dependencies. |
| Hooks in a different dir (`hooks/`, `scripts/git-hooks/`) | Keep the dir. Set `HOOKS_SRC_NAME` in the installer to match. |
| Thick hooks (dozens of lines of logic) | Move the logic into `scripts/<check>.sh` or `.py` and leave a one-line call in the hook. |

## Windows

Symlinks need Developer Mode (or admin rights), plus
`git config core.symlinks true` and, under Git Bash,
`MSYS=winsymlinks:nativestrict`. Without them, `ln -s` copies the file, and
the installer warns about it. For teams with Windows contributors who cannot
enable symlinks, `git config core.hooksPath .githooks` is the accepted
fallback: say so in the README and do not fight it. Hooks need
`#!/bin/sh` and LF endings (`*.sh text eol=lf` and `.githooks/* text eol=lf`
in `.gitattributes`). Git for Windows runs them with its bundled sh.

## Bypass and CI

`--no-verify` skips the client hooks, and that is acceptable for WIP commits.
Hooks are a convenience, not enforcement. If the team has CI, CI runs the
same entry points, so a skipped hook is caught on the PR. If the team has no
CI, say in the report that the hooks are the only gate.
