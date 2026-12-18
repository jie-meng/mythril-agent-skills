# Check catalog

Every finding id the scanner emits, what it means, and what to do about it.
`@dir` suffixes and the `scope` field name a package dir in monorepos.
Severity is the scanner's default: adjust it to the context when you report.

## Docs

| Id | Checks | Good looks like | Your judgment |
|---|---|---|---|
| `docs.readme` | README exists, length, and topic keywords (setup, usage, testing, development) | what the project is, prerequisites, setup, run, test, contribute/dev workflow, with commands that work | Are the commands right for this stack? Are they stale? |
| `docs.stale-refs.<doc>` | paths, links, `npm run x` and `make x` mentioned in README / AGENTS.md / CLAUDE.md / CONTRIBUTING that do not exist | none | **Candidates only.** Home-dir paths (`.claude/skills/`), generated dirs and example names are fine. Report only the real stale ones. |
| `docs.community` | LICENSE, CONTRIBUTING, CHANGELOG, CODEOWNERS, PR template, SECURITY | what fits the audience | Public or open-source: LICENSE and SECURITY matter. Team repo: CODEOWNERS and PR template matter. Solo private repo: skip. |

## Agent instructions

| Id | Checks | Good |
|---|---|---|
| `agents.instructions` | AGENTS.md / CLAUDE.md presence and how they relate (`claude-links-agents`, `claude-imports-agents`, `identical`, `divergent`, …) | AGENTS.md canonical; CLAUDE.md a symlink or `@AGENTS.md` |
| `agents.size.<file>` | under 15 lines (too thin) or over 500 (too long) | commands, layout, conventions, boundaries, in a size that fits |
| `agents.cursorrules` | legacy `.cursorrules` | content folded into AGENTS.md |
| `agents.local-tracked` | `CLAUDE.local.md` committed | ignored |

Content accuracy is checked by reading: see AGENTS-MD.md → "Judging an
existing file".

## .gitignore and tracked files

| Id | Checks | Fix |
|---|---|---|
| `gitignore.exists` | root `.gitignore` | create it from TOOLCHAINS.md |
| `gitignore.patterns.<sev>` | sample paths per stack (`node_modules/x`, `__pycache__/x.pyc`, `.env`, …) run through `git check-ignore`. The global excludes file and `.git/info/exclude` are ignored because teammates do not share them | add the listed patterns |
| `gitignore.lockfiles` | lockfiles that are ignored | apps: commit them. Libraries: a deliberate choice, so ask |
| `gitignore.tracked-ignored` | tracked files that the ignore rules match (`git ls-files -ci --exclude-standard`) | `git rm -r --cached <paths>` after the user agrees |
| `gitignore.tracked-junk.<pattern>` | tracked `node_modules`, `__pycache__`, `.DS_Store`, logs, caches, … | untrack, then ignore |
| `gitignore.untracked-junk` | junk in the working tree that is not ignored (`git add .` would commit it) | add patterns |
| `gitignore.tracked-secrets` | tracked `.env`, keys, keystores, `*.tfstate`, credentials JSON | untrack + ignore + **rotate**. History still holds them: mention `git filter-repo`, never run it unasked |
| `gitignore.large-files` | tracked files over 5 MB without Git LFS | ask: LFS, an artifact store, or keep |

## Code quality

`quality.<eco>.<kind>[@dir]` for kind in `lint`, `format`, `types` (Python,
TS, Terraform), and `test`. Shell gets `lint` (must) and `format` (shfmt,
nice).

A tool counts as configured when it has a config file or a dependency
entry, or when a pre-commit config, hook, CI job or task script runs it (for
tools that need no config, such as shfmt, shellcheck, `npx prettier`).
Monorepo sub-packages are credited only with what their own scripts run.
Tools that both lint and format count for both slots: ruff, Biome, RuboCop,
Standard, ktlint (whose config is `ktlint_*` keys in `.editorconfig`).

| Status | Meaning | Action |
|---|---|---|
| `missing` | no tool configured | offer a tool from TOOLCHAINS.md |
| `outdated` | only a legacy tool (TSLint, flake8, …) | offer the migration |
| `review` | configured or built-in, but no hook, CI job or task script runs it | add it to the repo entry point that hooks and CI call |
| `ok` | configured and run somewhere | read the config: rules enabled? broad excludes? |

Also: `quality.node.ts-strict` (tsconfig without `"strict": true`; check the
`extends` chain before reporting).

`quality.markup.format` (nice) only appears in repos with 10 or more
Markdown/YAML files: it looks for markdownlint, yamllint, Prettier, dprint
or mdformat. Recommend it for doc-heavy repos only.

Tests (`quality.<eco>.test`) report the test-file / source-file counts. Zero
tests is `missing`. Tests that nothing runs is `review`. Judge whether the tests
are real and whether the ratio is believable for the codebase.

## Entry points

| Id | Checks | Good |
|---|---|---|
| `tasks.entrypoints` | named lint / test entry points in package.json scripts, Makefile, justfile, Taskfile, `scripts/` | `lint`, `format`, `typecheck`, `test`, `check` (all of them), each calling the real tools. The name match is a heuristic (`skills-check` counts as "check"), so verify |

## Hooks

| Id | Checks | Fix |
|---|---|---|
| `hooks.in-repo` | a committed hooks dir (`.githooks/`, `hooks/`, …) or a framework (husky, lefthook, pre-commit, simple-git-hooks) | `.githooks/` + installer |
| `hooks.pre-commit`, `hooks.pre-push` | those hooks exist in the repo or framework config | add from templates |
| `hooks.not-installed.<name>` | a committed hook with no link to it in the active hooks dir | run the installer |
| `hooks.not-executable.<name>` | git index mode is not 100755 | `git update-index --chmod=+x` |
| `hooks.thick.<name>` | over 40 lines of logic | move the logic into a repo script |
| `hooks.broken-ref.<name>` | the hook calls `scripts/x.sh`, which does not exist | fix the path or add the script |
| `hooks.installer` | no script that installs the committed hooks | add `scripts/install-git-hooks.sh` |
| `hooks.dangling.<name>` | an installed symlink pointing nowhere | rerun the installer |
| `hooks.local.<name>` | a hook only in `.git/hooks`, not from the repo | ask what it is: team check → move into the repo; personal → keep as `.local` |
| `hooks.mechanism` (info) | `core.hooksPath` is set | HOOKS.md → existing setups |

## CI

| Id | Checks | Note |
|---|---|---|
| `ci.config` | GitHub Actions, GitLab CI, Jenkinsfile, Azure, Bitbucket, CircleCI, Travis…, and whether lint and test steps appear | Severity `nice`: some teams deliberately rely on hooks only. When CI exists, it should call the same entry points |

## Toolchain and dependencies

| Id | Checks |
|---|---|
| `toolchain.node` / `toolchain.node-pm` | `.nvmrc` / `.node-version` / `engines.node`; `packageManager` |
| `toolchain.node-eol`, `toolchain.python-eol`, `toolchain.ruby-eol` | the minimum allowed version is past its published end-of-life date (compared with today) |
| `toolchain.python` | `requires-python` or `.python-version` |
| `toolchain.rust` | `rust-toolchain.toml` / `rust-version` |
| `toolchain.jvm` | Gradle / Maven wrapper |
| `deps.lockfile.<eco>` | lockfile present (JS workspace sub-packages share the root lockfile) |
| `deps.updates` | Dependabot / Renovate config |

## Legacy

`legacy.*`: `.eslintrc`, old ESLint major, husky v4/v8, `setup.py` without
pyproject, black+flake8+isort without ruff, `jcenter()`, golint, Travis. See
TOOLCHAINS.md → Legacy → modern.

## Editor and security

| Id | Checks |
|---|---|
| `editor.editorconfig` | `.editorconfig` |
| `editor.gitattributes` | `.gitattributes` (line endings; LF for shell scripts and hooks) |
| `editor.dockerignore` | a Dockerfile / compose file without `.dockerignore` |
| `security.secret-scan` | gitleaks / detect-secrets / trufflehog in config, hooks or CI |
| `security.env-example` | `.env` is used but no `.env.example` template is committed |

## Checks only you can make

The scanner does not attempt these. Cover them in Step 2 when they apply:

- **README / AGENTS.md accuracy**: commands, layout, stack, conventions.
- **Lint strength**: rule sets mostly disabled, `# noqa` / `eslint-disable`
  everywhere, huge exclude lists.
- **Test quality**: assertion-free tests, only snapshot tests, tests that
  are always skipped.
- **Hook speed**: a pre-commit that runs the full test suite (move it to
  pre-push).
- **CI ↔ hook parity**: CI runs different commands from the hooks.
- **Generated code**: committed and hand-edited, or missing a drift check.
- **Setup reproducibility**: can a fresh clone go from zero to green tests
  with the documented steps? Suggest a one-command setup (`make setup`,
  `scripts/bootstrap.sh`, devcontainer) when it takes more than a few steps.
- **Containers**: Dockerfile best practices (pinned base image, non-root
  user, multi-stage builds) when Docker is detected.
