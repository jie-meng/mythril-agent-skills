#!/usr/bin/env python3
"""Report a repo's git state before a fullstack skill starts writing to it.

One deterministic answer to "is it safe to branch / commit here?", so the
agent never guesses the default branch from names or switches branches
over someone's uncommitted work.

Read-only by default: the only side effects are `git fetch` (skip with
`--no-fetch`) and, with `--pull`, a fast-forward-only pull of the default
branch. It never checks out, stashes, merges, rebases, or discards.

Usage:
    python3 git_preflight.py <repo> [--target <branch>] [--pull] [--docs]
                             [--no-fetch]

    --target   the branch this work item uses; already being on it (a
               resumed item, acceptance feedback) is not an issue
    --pull     fast-forward the default branch when it is checked out,
               behind its remote, and not diverged. A code repo must also
               be clean; a docs repo (--docs) may have unrelated edits —
               git itself refuses a pull that would touch them
    --docs     docs-repo mode: uncommitted files are reported but are not
               an issue, because the skill stages only its own paths

Output (key=value lines):
    GIT=true|false
    DEFAULT_BRANCH=<name>            DEFAULT_SOURCE=origin_head|remote_show|guess|none
    CURRENT_BRANCH=<name or empty>   DETACHED=true|false
    ON_DEFAULT=true|false            ON_TARGET=true|false
    IN_PROGRESS=none|merge|rebase|cherry-pick|revert|bisect
    STAGED=<n> UNSTAGED=<n> UNTRACKED=<n> CONFLICTED=<n>
    DIRTY_FILES=<up to 10 paths, comma-separated>
    REMOTE=<name or none>            FETCH=ok|failed|skipped
    UPSTREAM=<ref or none>           AHEAD=<n> BEHIND=<n>
    PULL=done|up_to_date|skipped|diverged|failed|not_requested
    ISSUES=<comma-separated: blocked:*, dirty, not_on_default,
            default_guessed, diverged, pull_failed>
    VERDICT=READY|ASK|BLOCKED|NO_GIT

Exit codes: 0 READY, 1 ASK, 2 BLOCKED, 3 NO_GIT, 4 invalid arguments.

Uses only the Python 3.10+ standard library.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

GUESS_ORDER = ("main", "master", "trunk", "develop", "dev")
IN_PROGRESS_MARKERS = (
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("MERGE_HEAD", "merge"),
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
    ("BISECT_LOG", "bisect"),
)
CONFLICT_CODES = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}
DIRTY_SAMPLE = 10
FETCH_TIMEOUT = 60


@dataclass
class RepoState:
    """Everything the verdict depends on."""

    default_branch: str = ""
    default_source: str = "none"
    current_branch: str = ""
    target: str = ""
    in_progress: str = "none"
    staged: int = 0
    unstaged: int = 0
    untracked: int = 0
    conflicted: int = 0
    dirty_files: list[str] = field(default_factory=list)
    remote: str = "none"
    fetch: str = "skipped"
    upstream: str = "none"
    ahead: int = 0
    behind: int = 0
    pull: str = "not_requested"
    docs: bool = False

    @property
    def detached(self) -> bool:
        return not self.current_branch

    @property
    def on_default(self) -> bool:
        return bool(self.default_branch) and self.current_branch == self.default_branch

    @property
    def on_target(self) -> bool:
        return bool(self.target) and self.current_branch == self.target

    @property
    def dirty(self) -> bool:
        return bool(self.staged or self.unstaged or self.untracked or self.conflicted)


# --- Pure parsing ---------------------------------------------------------


def parse_porcelain(text: str) -> tuple[int, int, int, int, list[str]]:
    """Count `git status --porcelain=v1` lines.

    Returns (staged, unstaged, untracked, conflicted, paths). A line can be
    both staged and unstaged (`MM`); conflicts count only as conflicted.
    """
    staged = unstaged = untracked = conflicted = 0
    paths: list[str] = []
    for line in text.splitlines():
        if len(line) < 4:
            continue
        code, path = line[:2], line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        paths.append(path.strip('"'))
        if code == "??":
            untracked += 1
        elif code in CONFLICT_CODES:
            conflicted += 1
        else:
            if code[0] not in (" ", "?", "!"):
                staged += 1
            if code[1] not in (" ", "?", "!"):
                unstaged += 1
    return staged, unstaged, untracked, conflicted, paths


def parse_remote_head(symbolic_ref: str, remote: str) -> str:
    """`origin/main` (from `symbolic-ref --short`) → `main`; else ''."""
    ref = symbolic_ref.strip()
    prefix = f"{remote}/"
    if ref.startswith("refs/remotes/"):
        ref = ref[len("refs/remotes/"):]
    return ref[len(prefix):] if ref.startswith(prefix) and len(ref) > len(prefix) else ""


def parse_remote_show(text: str) -> str:
    """Extract the branch from `git remote show <remote>`'s `HEAD branch:`."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("HEAD branch:"):
            name = stripped.split(":", 1)[1].strip()
            if name and name != "(unknown)":
                return name
    return ""


def guess_default(branches: list[str]) -> str:
    """Pick a default branch by convention when the remote says nothing."""
    present = set(branches)
    for name in GUESS_ORDER:
        if name in present:
            return name
    return ""


def detect_in_progress(git_dir: Path) -> str:
    """Name the operation a repo is in the middle of, or 'none'."""
    for marker, name in IN_PROGRESS_MARKERS:
        if (git_dir / marker).exists():
            return name
    return "none"


def parse_ahead_behind(text: str) -> tuple[int, int]:
    """Parse `git rev-list --left-right --count HEAD...@{u}` → (ahead, behind)."""
    parts = text.split()
    if len(parts) != 2:
        return 0, 0
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return 0, 0


def compute_issues(state: RepoState) -> list[str]:
    """List what the user must decide on (or what blocks the run)."""
    issues: list[str] = []
    if state.in_progress != "none":
        issues.append(f"blocked:{state.in_progress}")
    if state.conflicted:
        issues.append("blocked:conflicts")
    if state.detached:
        issues.append("blocked:detached")
    if issues:
        return issues
    if state.dirty and not state.docs and not state.on_target:
        issues.append("dirty")
    if not state.on_default and not state.on_target:
        issues.append("not_on_default")
    if state.default_source == "guess":
        issues.append("default_guessed")
    if state.pull == "diverged":
        issues.append("diverged")
    if state.pull == "failed":
        issues.append("pull_failed")
    return issues


def compute_verdict(issues: list[str]) -> str:
    """READY with no issues, BLOCKED on any blocker, ASK otherwise."""
    if any(i.startswith("blocked:") for i in issues):
        return "BLOCKED"
    return "ASK" if issues else "READY"


def should_pull(state: RepoState) -> str:
    """Decide the `--pull` outcome before running it: 'pull' or a PULL value."""
    if not state.on_default or state.upstream == "none" or state.fetch == "failed":
        return "skipped"
    if state.in_progress != "none" or state.conflicted:
        return "skipped"
    if state.dirty and not state.docs:
        return "skipped"
    if state.behind == 0:
        return "up_to_date"
    if state.ahead > 0:
        return "diverged"
    return "pull"


# --- Git calls ------------------------------------------------------------


def git(repo: Path, *args: str, timeout: int | None = None) -> subprocess.CompletedProcess:
    """Run git in `repo`, capturing text output; never raises on failure."""
    try:
        return subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(["git", *args], 124, "", "timeout")


def pick_remote(repo: Path) -> str:
    """'origin' when present, else the first remote, else 'none'."""
    names = git(repo, "remote").stdout.split()
    if "origin" in names:
        return "origin"
    return names[0] if names else "none"


def detect_default(repo: Path, remote: str, allow_network: bool) -> tuple[str, str]:
    """Return (branch, source) — the remote's HEAD first, a name guess last."""
    if remote != "none":
        res = git(repo, "symbolic-ref", "--short", f"refs/remotes/{remote}/HEAD")
        name = parse_remote_head(res.stdout, remote) if res.returncode == 0 else ""
        if name:
            return name, "origin_head"
        if allow_network:
            res = git(repo, "remote", "show", remote, timeout=FETCH_TIMEOUT)
            name = parse_remote_show(res.stdout) if res.returncode == 0 else ""
            if name:
                return name, "remote_show"
    local = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").stdout
    branches = local.split()
    if remote != "none":
        remote_refs = git(
            repo, "for-each-ref", "--format=%(refname:short)", f"refs/remotes/{remote}"
        ).stdout.split()
        branches += [parse_remote_head(r, remote) for r in remote_refs]
    name = guess_default([b for b in branches if b])
    return (name, "guess") if name else ("", "none")


def collect(repo: Path, target: str, fetch: bool, pull: bool, docs: bool) -> RepoState:
    """Gather the repo's state, fetching and fast-forwarding as asked."""
    state = RepoState(target=target, docs=docs)
    state.remote = pick_remote(repo)
    if fetch and state.remote != "none":
        res = git(repo, "fetch", "--quiet", "--prune", state.remote, timeout=FETCH_TIMEOUT)
        state.fetch = "ok" if res.returncode == 0 else "failed"
    allow_network = fetch and state.fetch != "failed"
    state.default_branch, state.default_source = detect_default(
        repo, state.remote, allow_network
    )

    head = git(repo, "symbolic-ref", "--short", "-q", "HEAD")
    state.current_branch = head.stdout.strip() if head.returncode == 0 else ""

    git_dir_out = git(repo, "rev-parse", "--absolute-git-dir").stdout.strip()
    if git_dir_out:
        state.in_progress = detect_in_progress(Path(git_dir_out))

    _refresh_status(repo, state)
    _refresh_tracking(repo, state)

    if pull:
        decision = should_pull(state)
        if decision == "pull":
            res = git(repo, "pull", "--ff-only", "--quiet", timeout=FETCH_TIMEOUT * 2)
            state.pull = "done" if res.returncode == 0 else "failed"
            _refresh_status(repo, state)
            _refresh_tracking(repo, state)
        else:
            state.pull = decision
    return state


def _refresh_status(repo: Path, state: RepoState) -> None:
    status = git(repo, "status", "--porcelain=v1", "--untracked-files=normal").stdout
    (
        state.staged,
        state.unstaged,
        state.untracked,
        state.conflicted,
        paths,
    ) = parse_porcelain(status)
    state.dirty_files = paths[:DIRTY_SAMPLE]


def _refresh_tracking(repo: Path, state: RepoState) -> None:
    up = git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    state.upstream = up.stdout.strip() if up.returncode == 0 and up.stdout.strip() else "none"
    if state.upstream != "none":
        counts = git(repo, "rev-list", "--left-right", "--count", "HEAD...@{u}")
        state.ahead, state.behind = parse_ahead_behind(counts.stdout)
    else:
        state.ahead = state.behind = 0


def render(state: RepoState, issues: list[str], verdict: str) -> list[str]:
    """Format the state as key=value lines."""
    flag = lambda b: "true" if b else "false"  # noqa: E731
    return [
        "GIT=true",
        f"DEFAULT_BRANCH={state.default_branch}",
        f"DEFAULT_SOURCE={state.default_source}",
        f"CURRENT_BRANCH={state.current_branch}",
        f"DETACHED={flag(state.detached)}",
        f"ON_DEFAULT={flag(state.on_default)}",
        f"ON_TARGET={flag(state.on_target)}",
        f"IN_PROGRESS={state.in_progress}",
        f"STAGED={state.staged}",
        f"UNSTAGED={state.unstaged}",
        f"UNTRACKED={state.untracked}",
        f"CONFLICTED={state.conflicted}",
        f"DIRTY_FILES={','.join(state.dirty_files)}",
        f"REMOTE={state.remote}",
        f"FETCH={state.fetch}",
        f"UPSTREAM={state.upstream}",
        f"AHEAD={state.ahead}",
        f"BEHIND={state.behind}",
        f"PULL={state.pull}",
        f"ISSUES={','.join(issues)}",
        f"VERDICT={verdict}",
    ]


EXIT_CODES = {"READY": 0, "ASK": 1, "BLOCKED": 2, "NO_GIT": 3}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("repo", help="Path to the repository")
    parser.add_argument("--target", default="", help="This work item's branch")
    parser.add_argument("--pull", action="store_true", help="Fast-forward the default branch")
    parser.add_argument("--docs", action="store_true", help="Docs-repo mode")
    parser.add_argument("--no-fetch", action="store_true", help="Skip git fetch")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        print(f"ERROR: not a directory: {repo}", file=sys.stderr)
        return 4
    if git(repo, "rev-parse", "--is-inside-work-tree").returncode != 0:
        print("GIT=false")
        print("VERDICT=NO_GIT")
        return EXIT_CODES["NO_GIT"]

    state = collect(repo, args.target, not args.no_fetch, args.pull, args.docs)
    issues = compute_issues(state)
    verdict = compute_verdict(issues)
    print("\n".join(render(state, issues, verdict)))
    return EXIT_CODES[verdict]


if __name__ == "__main__":
    sys.exit(main())
