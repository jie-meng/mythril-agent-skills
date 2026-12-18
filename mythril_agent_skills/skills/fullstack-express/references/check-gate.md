# The check gate — machine checks before review

A code review costs a fresh agent reading the whole diff, and every fix
round costs another. Anything a machine can catch (formatting, lint, types,
the build, the repo's commit hooks) is caught here, before the review:

- the reviewer spends its attention on behavior, not on style a tool flags;
- `git commit` after a closed review passes the hooks the first time,
  instead of failing, being fixed, and going back for review.

Whoever writes the code runs the gate: you on a small item, the developer
on a large one. A repo without git skips the hook parts.

## 1. Find the checks — once per repo, before the first edit

- **Repo commands**, from `AGENTS.md` and `README.md`: lint, format, type
  check, test, build, or one combined `check` (`make check`,
  `npm run -s check`, `scripts/check.sh`), which is the whole gate in one
  command. Note each tool's **write** command too: the formatter
  (`ruff format`, `prettier --write`, `gofmt -w`, `cargo fmt`) and the
  linter's safe autofix (`ruff check --fix`, `eslint --fix`).
- **Commit hooks**: they decide whether `git commit` passes, and they may
  run checks the docs never mention (a format check, a secret scan, a
  generated-file drift check, the commit message format). You do not need
  to read them: step 3 runs them exactly as `git commit` will. Read the
  `pre-push` hook (`.githooks/pre-push`, `.husky/pre-push`, or the hooks
  dir) only to see which commands it runs.

Never guess a command. A check with no documented command and no hook does
not exist for this repo: it is `none`, not something to improvise.

## 2. Baseline — before the first edit

Run the lint and type check once on the untouched code, and the tests of
the modules you will change. What already fails, or already warns, is the
**baseline**: you leave it alone, and a later failure is yours only when the
baseline did not have it. This run also proves the environment works before
anything changed. A full run that takes minutes → baseline only the files
and modules you will touch.

## 3. The gate — after the change, before any review

1. **Autofix only what you touched.** Run the formatter's write command and
   the linter's safe autofix on the files you changed or added
   (`git diff --name-only`, plus new files), never on the whole repo:
   a repo-wide reformat buries the change under unrelated diff that the
   reviewer then has to read.
2. **Stage** the change (`git add`).
3. **Run the checks**: lint → type check → tests → build, as the repo
   supports, plus any command the `pre-push` hook runs that this list does
   not. Keep only failures and the summary in the output (quiet flags, a
   `tail`); a repo's own `check` command already does this.
4. **Run the commit hooks on the staged change**, as `git commit` would:

   ```bash
   git hook run --ignore-missing pre-commit
   msg="$(git rev-parse --git-path COMMIT_EDITMSG)"   # holds the drafted message
   git hook run --ignore-missing commit-msg -- "$msg"
   ```

   Write the drafted commit message to that file first (git rewrites it on
   every commit, so nothing is lost). A hook that rewrote files (autofixers
   do) → stage again and rerun. Git older than 2.36 has no `git hook`: run
   the hook file itself, from `git config core.hooksPath` or else
   `.git/hooks/`. Never run `pre-push`: it expects refs on stdin.
5. **Anything new failed or warned → fix it and go back to step 1.** Fix
   every warning on a line you changed; leave the baseline alone.

The gate passes when every check is green apart from the baseline. Never
get there by weakening a check: no `--no-verify`, no disabled rule, and no
new suppression (`# noqa`, `eslint-disable`, `@ts-ignore`, a skipped test)
unless the repo's conventions allow one for exactly this case, with the
reason in a comment.

A failure that is not the change's to fix (a tool missing on this machine,
a flaky test, a broken environment) → stop this repo before review and say
what failed; the orchestrator takes it to the user.

## 4. Report

Two lines join the `tests:` line of your result:

```text
checks: passed (<steps run, e.g. format, lint, typecheck, build, pre-commit, commit-msg>) | failed (<step>: <first error>) | none (no checks or hooks found)
baseline: clean | <each pre-existing failure, one line>
```

Only `checks: passed` or `checks: none` goes to review; the reviewer's
brief carries both lines. `failed` goes back to fixing, or to the user.

## 5. After the review

- **Fixes from a review** pass the gate again (section 3) before the
  re-review or the commit. A P1 fix the gate and the tests prove needs no
  new review round, as the review rules say.
- **`git commit` still fails on a hook** (something changed since the gate
  ran): a mechanical fix (formatting, import order, a lint autofix, a
  reworded commit message) → stage and commit again, no new review. A fix
  that changes behavior is a P1 fix under the review rules. Never
  `--no-verify`.
