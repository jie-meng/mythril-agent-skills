#!/bin/sh
# install-git-hooks.sh — link the repo's hooks (.githooks/) into git's hooks
# directory, so every clone runs the same committed hooks.
#
#   scripts/install-git-hooks.sh              install / refresh the links
#   scripts/install-git-hooks.sh --uninstall  remove the links, restore *.local
#
# Idempotent: safe to run from `make setup`, npm `prepare`, or by hand.
# A hook that is already there and is not ours is never deleted: it is kept
# as <name>.local, and the repo hook runs it first.
# Worktrees share one hooks directory (git-common-dir), so one run covers
# every worktree of the clone.
set -eu

HOOKS_SRC_NAME=".githooks"

ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"
SRC_DIR="$ROOT/$HOOKS_SRC_NAME"

if [ ! -d "$SRC_DIR" ]; then
  echo "install-git-hooks: $HOOKS_SRC_NAME/ not found in $ROOT" >&2
  exit 1
fi

HOOKS_PATH=$(git config --get core.hooksPath || true)
if [ -n "$HOOKS_PATH" ]; then
  echo "install-git-hooks: core.hooksPath is set ($HOOKS_PATH); git ignores" >&2
  echo "  .git/hooks while it is. Unset it first:" >&2
  echo "  git config --unset core.hooksPath" >&2
  exit 1
fi

COMMON_DIR=$(cd "$(git rev-parse --git-common-dir)" && pwd)
HOOKS_DIR="$COMMON_DIR/hooks"
mkdir -p "$HOOKS_DIR"

# Relative link target when the hooks dir is the usual <root>/.git/hooks, so
# the clone can be moved; absolute otherwise (worktrees, unusual layouts).
link_target() {
  if [ "$HOOKS_DIR" = "$ROOT/.git/hooks" ]; then
    printf '../../%s/%s' "$HOOKS_SRC_NAME" "$1"
  else
    printf '%s/%s' "$SRC_DIR" "$1"
  fi
}

is_ours() {
  # $1: installed hook path. True when it links into our hooks dir.
  [ -L "$1" ] || return 1
  case "$(readlink "$1")" in
    *"$HOOKS_SRC_NAME/"*) return 0 ;;
    *) return 1 ;;
  esac
}

hook_names() {
  for src in "$SRC_DIR"/*; do
    [ -f "$src" ] || continue
    name=$(basename "$src")
    case "$name" in
      *.local | *.md | *.sample | *.txt | .*) continue ;;
    esac
    printf '%s\n' "$name"
  done
}

if [ "${1:-}" = "--uninstall" ]; then
  for dest in "$HOOKS_DIR"/*; do
    [ -e "$dest" ] || [ -L "$dest" ] || continue
    if is_ours "$dest"; then
      rm "$dest"
      if [ -e "$dest.local" ]; then
        mv "$dest.local" "$dest"
        echo "restored $(basename "$dest") from .local"
      else
        echo "removed $(basename "$dest")"
      fi
    fi
  done
  exit 0
fi

hook_names | while IFS= read -r name; do
  src="$SRC_DIR/$name"
  dest="$HOOKS_DIR/$name"
  chmod +x "$src"
  if is_ours "$dest"; then
    rm "$dest"
  elif [ -e "$dest" ] || [ -L "$dest" ]; then
    if [ -e "$dest.local" ] || [ -L "$dest.local" ]; then
      backup="$dest.backup.$(date +%Y%m%d%H%M%S)"
      mv "$dest" "$backup"
      echo "kept existing $name as $(basename "$backup") ($name.local exists)"
    else
      mv "$dest" "$dest.local"
      echo "kept existing $name as $name.local (the repo hook runs it first)"
    fi
  fi
  ln -s "$(link_target "$name")" "$dest"
  if [ ! -L "$dest" ]; then
    # Git Bash on Windows copies instead of linking without developer mode.
    echo "install-git-hooks: $name was copied, not linked; on Windows enable" >&2
    echo "  Developer Mode and set MSYS=winsymlinks:nativestrict, or use" >&2
    echo "  git config core.hooksPath $HOOKS_SRC_NAME" >&2
  fi
  echo "linked $name -> $HOOKS_SRC_NAME/$name"
done

# Links whose hook was removed from the repo would fail on every commit.
for dest in "$HOOKS_DIR"/*; do
  [ -L "$dest" ] || continue
  if is_ours "$dest" && [ ! -e "$dest" ]; then
    rm "$dest"
    echo "removed stale link $(basename "$dest")"
  fi
done
