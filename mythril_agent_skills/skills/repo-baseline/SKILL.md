---
name: repo-baseline
description: >
  Audits a code repository's engineering baseline and helps set up what is
  missing: README, .gitignore that fits the stack (and tracked junk or
  secrets), AGENTS.md / CLAUDE.md that match the code, lint, formatter, type
  check, unit tests, one repo command per check, git hooks committed in the
  repo and symlinked into .git/hooks, CI, toolchain pins, lockfiles, EOL
  runtimes and outdated tooling. Checks adapt to the languages and platforms
  found. Reports what is missing, weak or stale, then lets the user pick fixes
  from a recommended list and applies them. Triggers: "repo baseline", "audit
  this repo", "check repo setup", "repo health check", "set up git hooks",
  "check my gitignore", "仓库体检", "检查仓库基础设施", "检查工程化", "代码库基建",
  "补齐 lint / 单测 / hooks", "这个仓库 setup 好了吗".
license: Apache-2.0
---

# Repo Baseline

Audit a repository's engineering infrastructure, report the gaps, and build the
missing pieces with the user's choices. The bar is **"a new teammate (human or
AI agent) can clone, set up, check and ship without asking anyone"**.

## Principles

1. **Facts from the scanner, judgment from you.** `repo_scan.py` finds what is
   there and what is missing. Whether a README is accurate, a lint config is
   strict enough or AGENTS.md matches the code is yours to judge by reading
   the files. Treat every scanner finding as a candidate: confirm it before you
   report it, and drop it if it does not hold up.
2. **Fit the project, not a template.** Which checks apply depends on the
   languages, platforms, repo size and audience. A private one-person
   prototype does not need CODEOWNERS. A library and an app treat lockfiles
   differently. Say "not applicable" and move on.
3. **Respect existing choices.** Improve what the repo already uses. Replace a
   tool only when it is deprecated or broken, or when the user picks the
   replacement.
4. **One command per check.** Lint, format check, type check and tests each get
   one repo entry point (`make lint`, `npm run lint`, `scripts/lint.sh`, …),
   and `check` runs them all. Hooks, CI, README and AGENTS.md all call that
   entry point and never embed their own copy of the commands. `format`
   rewrites files; hooks and `check` run `format-check`, which only reports.
5. **Hooks live in the repo.** Hook scripts are committed in `.githooks/` and
   stay thin: they only call the repo entry points. Each clone links them into
   `.git/hooks` with a committed installer, `scripts/install-git-hooks.sh`.
   Read [references/HOOKS.md](references/HOOKS.md) before touching hooks.
6. **Checks talk to agents.** Agents run the checks over and over, and every
   line they print costs context. Entry points and hooks print one line per
   passing step, and for a failure `path:line: message` plus the fix, capped
   and without colour codes. A rule a script can verify becomes a check whose
   message explains the fix, not a paragraph in AGENTS.md that every session
   loads. Read [references/CHECK-OUTPUT.md](references/CHECK-OUTPUT.md)
   before writing an entry point.
7. **Never destroy.** Show a diff before changing an existing file. Untrack
   files with `git rm --cached`, and only after the user agrees. Never rewrite
   history, never delete a local hook (it becomes `<name>.local`), and never
   commit or push unless asked.
8. **Ask once, recommended first.** Collect every decision into one choice
   prompt, with the recommended option first.

## Workflow

### Step 0 — Locate the repo

Find the root with `git rev-parse --show-toplevel`, starting from the path the
user gave or the cwd. If it is not a git repository, ask whether to run
`git init`; without git, skip the ignore and hook checks. Reply in the user's
language.

### Step 1 — Scan

```bash
python3 SKILL_PATH/scripts/repo_scan.py <repo-root>          # text report
python3 SKILL_PATH/scripts/repo_scan.py <repo-root> --json   # full detail
```

The text report lists the detected ecosystems (with package dirs for
monorepos), platforms, hook state, and every open finding as
`severity [STATUS] id: title`, followed by why (when it is not obvious), up
to 8 evidence lines (the rest are counted; `--json` lists up to 100), and a
`fix:` line with the action that closes it:

- **severity**: `must` (blocks a sane baseline), `should` (expected in a
  maintained repo), `nice` (situational).
- **status**: `missing`, `issue` (present but wrong), `outdated` (legacy tool,
  EOL runtime), `review` (needs your judgment), `ok`, `info`.

The `fix:` line is usually enough to plan the fix item. Look an id up in
[references/CHECKS.md](references/CHECKS.md) only when you need what it
checks or how to judge it.

### Step 2 — Read and judge

The scanner cannot read meaning. Read these files and judge them, keeping the
work proportional to the repo:

| Read | Judge |
|---|---|
| README | Do its setup, run and test commands work for this stack and match the manifests and task scripts? Is anything stale (renamed scripts, removed features)? Does a newcomer learn what the project is? Check each `docs.stale-refs` candidate. |
| AGENTS.md / CLAUDE.md | Does the structure map match the tree? Do the listed commands exist? Are the conventions the ones the code follows? Is anything missing that an agent would get wrong, such as generated files, the commit format or the test layout? See [references/AGENTS-MD.md](references/AGENTS-MD.md). |
| Lint, format and type configs | Are rules enabled or mostly off? Is everything excluded? Is TS `strict` on? Is mypy or pyright checking anything? Is the config format legacy? |
| Entry point output | How many lines does each entry point print when it passes, and does a failure name `path:line` and the fix? Watch for colour codes, progress bars, npm banners, make echoing every command, passed-test lists. See CHECK-OUTPUT.md for the quiet flags. |
| Tests | Do the test files test real behaviour? Is the ratio believable? Can the runner be found from the README? |
| Hooks | Are they thin? Do pre-commit hooks stay fast (staged files, no full test suite)? Are tests in pre-push? Do they call the repo entry points? |
| CI | Does it run the same entry points as the hooks? Is a lint or test step missing? |
| Manifests | Runtime versions, deprecated dependencies, a missing lockfile. Use [references/TOOLCHAINS.md](references/TOOLCHAINS.md) for current defaults and the legacy → modern table. |

If the lint and test entry points are local and quick, run each once (no
deploys, no network services, nothing that writes outside the repo) and note
whether it passes and how many lines it prints. Send each run's output to a
file and read its exit code, its line count (`wc -l`) and its last 40 lines,
so a noisy entry point does not flood your own context. An entry point that
prints hundreds of lines when it passes is a `should` finding of its own. A
linter that fails on the current code changes the plan: see "Adopting a
linter on existing code" below.

### Step 3 — Report

Write the report in this shape:

```markdown
## Repo baseline — <repo> (<ecosystems / platforms>)

**Verdict:** <one line: overall state and the biggest gap>

### Must fix
| # | Area | Finding | Evidence | Proposed fix |
|---|---|---|---|---|

### Should fix
(same table)

### Nice to have
(same table, or one line each)

### Already good
- <short list, so the user sees what was checked>

### Not applicable
- <checks skipped and why, e.g. "CODEOWNERS — solo private repo">
```

Number the findings: the choice prompt refers to them.

### Step 4 — Let the user choose

Turn the open findings into **fix items**. A fix item is one coherent change,
such as "Python lint + format with ruff" or "hooks: .githooks + installer +
pre-commit/pre-push". Then ask in **one** prompt. Use the host's choice tool
when it has one (for example `AskUserQuestion`: at most 4 questions per call,
2–4 options each, `multiSelect` for the fix list). Otherwise use numbered lists
in one message, and accept replies like `1,3,5` or "all recommended".

- **Question 1+ — what to fix** (multi-select, grouped by area when there are
  more than 4 items). Pre-mark options with **(Recommended)**:
  - `must` → recommended.
  - `should` → recommended when it is cheap and low-risk (ignore patterns,
    CLAUDE.md link, installer, entry points). Not recommended when it changes
    code or adds dependencies (a new linter on a large codebase, a type
    checker): offer it without the mark and say why.
  - `nice` → recommended only when the context calls for it (LICENSE and
    SECURITY for a public repo, CODEOWNERS for a team).
- **Tool choices** — only where nothing exists yet and the choice matters,
  for example "Python lint/format: ruff (Recommended) · black + flake8" or
  "JS lint: ESLint + Prettier (Recommended) · Biome". Recommend from
  TOOLCHAINS.md, adjusted to what the repo already uses.
- **Risky operations** — ask about each one explicitly, never bundle it:
  untracking committed files (`git rm --cached`), migrating
  `core.hooksPath` to symlinks, replacing a hook framework, mass-autofixing
  code.

If the user says "just do it", apply the recommended set. The risky operations
still need their own yes.

### Step 5 — Apply

Apply the chosen items in dependency order, each finished before the next
starts:

1. **`.gitignore`**: merge in the missing patterns for the detected stacks
   (see TOOLCHAINS.md), grouped and commented. Then untrack whatever the user
   agreed to: `git rm -r --cached <paths>`. For committed secrets: untrack,
   ignore, and tell the user to rotate them. History still holds them, so
   point at `git filter-repo` but do not run it.
2. **`.editorconfig` / `.gitattributes`**: match the existing style.
   `* text=auto`, plus `*.sh text eol=lf` when shell scripts exist.
3. **Toolchain pins and lockfile**: `.nvmrc` / `.python-version` /
   `rust-toolchain.toml`, `engines`, `requires-python`, and generate a
   lockfile with the project's own package manager.
4. **Lint, format and type check configs**: add the dev dependencies with the
   project's package manager (show the manifest diff) and write the config
   with a sensible baseline rule set. Scope every tool to the repo's own
   hand-written code. Exclude vendored trees, submodules, and **generated
   files**: the scanner's `quality.generated` lists files that carry an
   AUTO-GENERATED / DO NOT EDIT marker. Reformatting a generated file means
   every regeneration produces a huge diff and fails the format check. Use
   the tool's own excludes, plus the ignore file editors honour on save
   (`.clang-format-ignore`, `.prettierignore`, ruff `extend-exclude`, …).
5. **Tests**: when there are none, add the runner, its config, and one real
   test of an existing pure function as the pattern to follow. Do not write
   placeholder tests.
6. **Repo entry points**: add `lint`, `format` (rewrites), `format-check`,
   `typecheck`, `test` and a combined `check` to the repo's existing task
   runner (Makefile targets, `package.json` scripts, `justfile`). Hooks and
   CI call these. Give every tool its quiet, one-line-per-problem flags from
   CHECK-OUTPUT.md. When the repo has no task runner, or its tools stay
   noisy, copy `SKILL_PATH/assets/check.sh` to `scripts/check.sh` and fill
   `{{CHECK_STEPS}}` with one `step` per check, each with its fix command.
   The task runner targets then call `scripts/check.sh <step>`. It keeps
   logs in `.git/check-logs/`, so nothing needs ignoring. For every rule
   the repo states in prose that a script can verify, offer a check with a
   fix message (CHECK-OUTPUT.md → "Turn rules into checks").
7. **Hooks**: copy the templates from `SKILL_PATH/assets/githooks/` into
   `.githooks/`, fill each `{{…_COMMANDS}}` placeholder with the entry
   points, and copy `install-git-hooks.sh` into `scripts/`. Mark both
   executable in git. Wire the installer into setup (`make setup`, npm
   `prepare`, …), run it, and confirm the links. Follow HOOKS.md: it covers
   existing frameworks, `core.hooksPath`, Windows, and keeping personal hooks.
8. **AGENTS.md / CLAUDE.md**: write or fix them from what you now know about
   the repo (AGENTS-MD.md has the template). Make AGENTS.md canonical and
   CLAUDE.md a symlink or an `@AGENTS.md` import. Leave out every rule a
   check now enforces: its failure message teaches it when it matters.
9. **README**: update it last, so it documents the final setup, entry points
   and hook install step.
10. **CI and the rest**: CI calls the same entry points as the hooks. Then
    Dependabot or Renovate, secret scanning, PR template, CODEOWNERS, LICENSE,
    as chosen.

After each item, re-read what you wrote. When a step fails, for example a
dependency install with no network, stop that item, report it, and continue
with the next item that does not depend on it.

### Step 6 — Verify and hand over

1. Re-run `repo_scan.py` and compare the results with Step 1. Every chosen
   item should now be `ok`, or explained.
2. Run every new entry point once (`lint`, `test`, …) and the hook installer.
   Show which pass and which fail, and that a passing run prints one line
   per step.
3. Prove the hooks work: `ls -l "$(git rev-parse --git-common-dir)/hooks"`
   shows the links, and running `.githooks/pre-commit` directly runs the
   checks. A real test commit is the user's call: offer one, do not make it.
4. Give a final summary with three parts: what changed (files), what the user
   must do (rotate secrets, run the installer on other clones, fix existing
   lint errors), and what was skipped and why.
5. Propose commits split one logical change each (ignore rules / tooling /
   hooks / docs), with messages in the repo's commit style. Each message gets
   a body saying **why** the change was made and anything a reviewer must
   know: for a mass reformat, which tool and version, what was excluded, and
   that it changes formatting only. Commit only when asked.

## Adopting a linter on existing code

A new linter often reports hundreds of issues on existing code. Do not
autofix everything silently. Count the issues, show the top rules, and offer:

- **Autofix the safe rules in a separate commit (Recommended for small
  counts)**: formatting, import order, and other fixes the tool marks safe.
- **Baseline / suppress existing issues**: `ruff --add-noqa`, ESLint bulk
  suppressions, a detekt or SwiftLint baseline, a PHPStan baseline. New code
  is checked strictly and the old debt is listed.
- **Start lenient**: enable a core rule set now and tighten it later. Write
  down the plan in AGENTS.md.

Whichever the user picks, the pre-commit hook must pass on a clean checkout
right after setup.

A whole-repo reformat (a first run of clang-format, ruff format, Prettier…)
follows three rules:

1. **Exclude generated and vendored files first** (see Step 5 item 4), then
   run the formatter.
2. **Commit the reformat on its own**, with nothing else in it, so it can be
   reviewed as "formatting only".
3. **List that commit in `.git-blame-ignore-revs`** so `git blame` skips it.
   Have the setup step (the same one that installs the hooks) run
   `git config blame.ignoreRevsFile .git-blame-ignore-revs`: the setting is
   per clone. GitHub and GitLab read the file automatically.

## Monorepos

The scanner reports ecosystems per package dir (for example `node (., web,
packages/api)`). Prefer root-level shared config (one ESLint config, one ruff
config, one hooks dir) plus per-package entry points that the root entry point
fans out to. Hooks are always at the repo root: git has one hooks dir per
clone.

## When the repo is already in good shape

Say so plainly. Report the few real improvements, such as outdated tooling,
EOL runtimes or stale docs, and do not invent work to fill the table.
