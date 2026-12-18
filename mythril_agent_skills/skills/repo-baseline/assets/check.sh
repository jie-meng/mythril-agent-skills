#!/bin/sh
# check.sh — the repo's single check entry point. Hooks, CI, the task runner
# (make check / npm run check) and humans all call it.
#
#   scripts/check.sh               run every step
#   scripts/check.sh lint test     run only the named steps
#   scripts/check.sh --list        print the step names
#
# Output is kept short for humans and AI agents alike: one line per passing
# step; for a failing step its output (colour codes stripped, capped at
# CHECK_MAX_LINES with the cut counted) plus how to fix it; then one summary
# line. The full output of each step is kept in .git/check-logs/<step>.log.
# Exit 0 = all passed, 1 = a step failed, 2 = usage error.
# CHECK_FAIL_FAST=1 stops after the first failing step.
set -u

ROOT=$(git rev-parse --show-toplevel 2>/dev/null) ||
  ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 2

MAX_LINES=${CHECK_MAX_LINES:-40}
FAIL_FAST=${CHECK_FAIL_FAST:-0}
export NO_COLOR=1 FORCE_COLOR=0 CLICOLOR=0
ESC=$(printf '\033')
CR=$(printf '\r')

LOG_DIR=$(git rev-parse --path-format=absolute --git-path check-logs \
  2>/dev/null) || LOG_DIR=$(mktemp -d)

# One line per check: step NAME "COMMAND" ["HOW TO FIX"].
# Call the repo's existing task scripts where they exist (npm run -s lint,
# make -s lint) rather than repeating their commands here.
# Examples:
#   step lint      "ruff check --output-format=concise ."  "ruff check --fix ."
#   step format    "ruff format --check ."                 "ruff format ."
#   step typecheck "npx tsc --noEmit --pretty false"
#   step test      "pytest -q --tb=short"
steps() {
  {{CHECK_STEPS}}
}

MODE=names
NAMES=""
WANTED=""
FAILED=""
SKIPPED=""
RAN=0

# Colour codes go; a progress line redrawn with \r keeps its last state.
clean() {
  sed -e "s/${ESC}\[[0-9;?]*[A-Za-z]//g" -e "s/.*${CR}\(.\)/\1/"
}

show_log() {
  total=$(wc -l <"$1" | tr -d ' ')
  if [ "$total" -le "$MAX_LINES" ]; then
    sed 's/^/  /' "$1"
    return
  fi
  half=$((MAX_LINES / 2))
  head -n "$half" "$1" | sed 's/^/  /'
  printf '  … %s more lines, full log: %s\n' "$((total - 2 * half))" "$1"
  tail -n "$half" "$1" | sed 's/^/  /'
}

step() {
  name=$1
  if [ "$MODE" = names ]; then
    NAMES="$NAMES $name"
    return 0
  fi
  case " $WANTED " in
    "  " | *" $name "*) ;;
    *) return 0 ;;
  esac
  if [ -n "$FAILED" ] && [ "$FAIL_FAST" = 1 ]; then
    printf 'skip %s\n' "$name"
    SKIPPED="$SKIPPED $name"
    return 0
  fi
  RAN=$((RAN + 1))
  log="$LOG_DIR/$name.log"
  start=$(date +%s)
  sh -c "$2" >"$log.raw" 2>&1 </dev/null
  code=$?
  clean <"$log.raw" >"$log"
  rm -f "$log.raw"
  secs=$(($(date +%s) - start))
  if [ "$code" -eq 0 ]; then
    printf 'ok   %s (%ss)\n' "$name" "$secs"
    return 0
  fi
  FAILED="$FAILED $name"
  printf 'FAIL %s (exit %s, %ss): %s\n' "$name" "$code" "$secs" "$2"
  show_log "$log"
  if [ -n "${3:-}" ]; then
    printf '  fix: %s\n' "$3"
  fi
}

steps
if [ "${1:-}" = "--list" ]; then
  # shellcheck disable=SC2086  # one name per line
  printf '%s\n' $NAMES
  exit 0
fi
for arg in "$@"; do
  case " $NAMES " in
    *" $arg "*) ;;
    *)
      printf 'check: unknown step "%s"; steps:%s\n' "$arg" "$NAMES" >&2
      exit 2
      ;;
  esac
done

mkdir -p "$LOG_DIR" || exit 2
MODE=run
WANTED="$*"
steps

if [ -n "$FAILED" ]; then
  printf 'check: FAILED%s — rerun: %s%s%s\n' "$FAILED" "$0" "$FAILED" \
    "$SKIPPED"
  exit 1
fi
printf 'check: ok (%s passed)\n' "$RAN"
