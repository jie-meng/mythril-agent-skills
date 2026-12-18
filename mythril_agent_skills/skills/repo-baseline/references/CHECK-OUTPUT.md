# Check output that agents can act on

An agent runs the repo's checks many times in a session: directly, through
the hooks on every commit and push, and again after each fix. Everything
they print lands in its context. AGENTS.md is loaded in full every session
whether or not its rules matter to the task; a check's message appears only
when something is wrong, next to the line that is wrong. So the cheapest
place to teach an agent a rule is the check that enforces it, and the check
must print only what the agent needs to act.

## The output contract

Every repo entry point (`lint`, `format-check`, `typecheck`, `test`,
`check`) and every hook follows it:

| When | Print | Leave out |
|---|---|---|
| A step passes | one line: `ok   lint (2s)` | tool banners, "All checks passed!", lists of passed tests, timing tables |
| A step fails | each problem on its own line as `path:line[:col]: rule: message`, then how to fix it: the command (`ruff format .`), or the file to edit instead (generated code: the source and the regenerate command) | the passing parts of the run, duplicated stack frames |
| The output is long | the first and last lines, how many lines were cut, and the path of the full log | a silent cut: the agent must know there is more |
| Always | plain text | ANSI colour codes, progress bars, spinners, `\r` redraws |
| At the end | one line: which steps failed and the command that reruns only them | |

Exit codes: `0` passed, `1` a check found problems, `2` the check could
not run (tool missing, bad usage). The agent then knows whether to fix
the code or the environment.

Run every step by default, not fail-fast: one run shows every problem, so
the agent fixes them in one pass instead of discovering them one rerun at a
time. Hooks may opt into fail-fast (`CHECK_FAIL_FAST=1`) to stay quick.

There is no separate "agent mode". Concise output is what a human in a
terminal wants too, and one mode means one thing to keep correct. Tools keep
colour for interactive terminals on their own; when the output goes to a
pipe or a file, they drop it, and `NO_COLOR=1` covers the rest.

Do not convert tool output to JSON for agents. `path:line: message` is
shorter than its JSON form, and agents read it just as well.

## The `check.sh` wrapper

`SKILL_PATH/assets/check.sh` implements the contract around any commands.
Copy it to `scripts/check.sh` and replace `{{CHECK_STEPS}}` with one `step`
line per check:

```sh
step lint      "ruff check --output-format=concise ."  "ruff check --fix ."
step format    "ruff format --check ."                 "ruff format ."
step typecheck "mypy src"
step test      "pytest -q --tb=short"
```

Each `step` is a name, the command, and optionally the fix to print when it
fails. When the repo already has task scripts (`npm run lint`, Makefile
targets), the step calls them instead of repeating their commands. The
other entry points then delegate to it: `make check` → `scripts/check.sh`,
`make lint` → `scripts/check.sh lint`, pre-commit →
`scripts/check.sh lint format`, CI → `scripts/check.sh`.

What it does:

- runs the named steps (all of them with no arguments; `--list` names them)
  and every step even after one fails, unless `CHECK_FAIL_FAST=1`;
- prints one line per passing step and, for a failing one, its output
  without colour codes, capped at `CHECK_MAX_LINES` (default 40: first and
  last 20 lines, with the cut counted) and the fix line;
- keeps the full output of every step in the git dir
  (`.git/check-logs/<step>.log`), overwritten each run, never committed;
- ends with `check: ok (N passed)` or `check: FAILED a b — rerun: …`, exit 1.

Use it when the repo has no task runner, or when its tools are noisy and
it has no wrapper of its own. A repo whose task scripts already print
concise output does not need it: set the tool flags below and stop.

## Quiet, one-line-per-problem flags

Prefer the tool's own flags over parsing its output.

| Tool | Flags | Note |
|---|---|---|
| ruff | `ruff check --output-format=concise` | `ruff format --check` lists the files; fix with `ruff format .` |
| mypy | default output | already `file:line: error: msg [code]`; avoid `--pretty` |
| pytest | `-q --tb=short` | add `-rfE` for a one-line list of failures at the end |
| ESLint 9 | `--quiet --max-warnings 0` | `--quiet` drops warnings; the one-line formats left core in v9 (`eslint-formatter-compact` restores one) |
| Prettier 3 | `--check --log-level warn` | lists only the files that need formatting |
| Biome | `--max-diagnostics=20` | caps the code frames it prints |
| tsc | `--noEmit --pretty false` | one line per error: `file(line,col): error TSxxxx` |
| Vitest | `vitest run --reporter=dot` | |
| Jest | `--silent` | hides `console.*` from the tests themselves |
| npm / pnpm / yarn | `npm run -s <script>` | drops the `> pkg@1.0 lint` banner and the npm error block |
| make | `@` before recipe lines, or `make -s` | stops make echoing every command |
| go | `go test ./...`, `go vet ./...` | quiet by default. `gofmt -l .` exits 0 even when it lists files: use `test -z "$(gofmt -l .)"` |
| golangci-lint | `print-issued-lines: false` under the text output format | drops the source line after each issue |
| cargo | `cargo clippy --message-format=short -- -D warnings`, `cargo test -q` | `cargo fmt --check` prints full diffs: cap them and give `cargo fmt` as the fix |
| Gradle | `--quiet --console=plain` | |
| xcodebuild | `-quiet`, or pipe through `xcbeautify` | the raw output is thousands of lines |
| shellcheck | `-f gcc` | `file:line:col: warning: msg [SCxxxx]` |
| shfmt | `-d` | non-zero exit when a file would change |
| clang-format | `--dry-run --Werror` | one warning per unformatted spot |
| dotnet | `dotnet format --verify-no-changes -v q` | |

Versions move: check `--help` for the installed version before writing
flags into the repo.

## Turn rules into checks

A rule an agent must read every session ("never edit the generated
client", "handlers must not import the db package", "every module needs a
test") can often be checked by a short script. When it can:

1. Write the check, wired into the `check` entry point (and the pre-commit
   hook when it is fast).
2. Make its message the documentation: what is wrong, where, and the
   exact fix.

   ```text
   src/api/client.ts:1: generated file edited by hand.
     Fix: edit api/openapi.yaml, then run `make generate`.
   ```

3. Delete the rule from AGENTS.md, or leave a one-line pointer when the
   reason matters for design work ("the API client is generated; see
   `make generate`").

Good candidates: drift between generated files and their source
(regenerate, then `git diff --exit-code`), module or layer boundaries
(ESLint `no-restricted-imports`, import-linter, ArchUnit, Go `internal/`),
file placement and naming, required companion files (a test per module, a
migration per model change), size limits, banned APIs.

Keep in AGENTS.md what no script can check: which command to run, the
layout, where new code belongs, design intent, and actions that need a
human's yes (migrations, deploys). A check corrects a mistake after it is
made; AGENTS.md is still the place for what the agent must know before it
starts.

A check message is code: it sits next to the rule it guards, so it stays
true longer than prose, and it gets a test like any other code.
