#!/usr/bin/env python3
"""Set up or refresh a personal, uncommitted graphify graph for a repository.

Without `--apply` it only reports the state and whether a run is worth it.

One idempotent `--apply` run installs or upgrades the graphify CLI, refreshes the
graphify skill in the AI tools that have it, keeps every graphify file out of
git, builds or updates the code graph, reinstalls the git hooks, and prunes
old graph snapshots. On a fullstack workspace root (`fullstack.json`) it does
the repository part for every repo that already has a `graphify-out/`.

Usage:
    python3 graphify_setup.py [PATH ...]            # report, change nothing
    python3 graphify_setup.py [PATH ...] --apply    # set up / refresh
    python3 graphify_setup.py PATH ... --remove     # list what would be removed
    python3 graphify_setup.py PATH ... --remove --apply

Exit codes:
    0 - done
    1 - a step failed
    2 - usage error
    3 - a decision is needed from the user (nothing else failed)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

PACKAGE = "graphifyy"
OUT_DIR = "graphify-out"
IGNORE_FILE = ".graphifyignore"
REMINDER_FILE = "CLAUDE.local.md"
WORKSPACE_FILE = "fullstack.json"
STATE_FILE = ".graphify_setup.json"  # in graphify-out/, see save_state()

BLOCK_START = "# >>> graphify-setup >>>"
BLOCK_END = "# <<< graphify-setup <<<"
REMINDER_START = "<!-- graphify-setup:start -->"
REMINDER_END = "<!-- graphify-setup:end -->"

LARGE_REPO_FILES = 3000  # first build above this asks for a scope decision
SMALL_REPO_FILES = 50  # below this grep is usually enough
WORTH_FILES = 300  # from here on a graph is worth recommending
ACTIVE_DAYS = 90  # no commit for this long: nobody works on it
TEST_SHARE_NOTE = 0.4  # mention tests when they exceed this share
PRUNE_WORTH_BYTES = 100 * 1024 * 1024  # fewer old snapshots can wait
BUILD_TIMEOUT = 3600
PYPI_URL = f"https://pypi.org/pypi/{PACKAGE}/json"

HOOK_NAMES = ("post-commit", "post-checkout", "post-merge", "post-rewrite")
SNAPSHOT_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# What graphify writes without an LLM. Lists of the known-harmless on purpose:
# anything else may be paid for, and new versions add new names.
REBUILDABLE_CACHE = {"ast", "stat-index.json", "last_query_stamp",
                     "hook_sessions"}
REBUILDABLE_FILES = {
    "graph.json", "graph.html", "GRAPH_REPORT.md", "manifest.json", "cache",
    ".graphify_root", ".graphify_python", ".graphify_ast.json",
    ".graphify_detect.json", ".graphify_build_state.json",
    ".graphify_partition_cache.json", ".graphify_labels.json.sig",
    ".graphify_labels.pending.json", STATE_FILE,
}

# Unambiguous vendored-code directory names. A plain `vendor` can be a
# business domain, so it needs a package manifest beside it.
VENDOR_DIRS = {
    "third_party", "third-party", "thirdparty", "3rdparty", "Pods",
    "Carthage", "managed_components", "bower_components",
}
VENDOR_MANIFESTS = ("go.mod", "composer.json", "Gemfile")
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "testing"}
CODE_SUFFIXES = {
    ".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".svelte",
    ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".groovy", ".c", ".h",
    ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".m", ".mm", ".swift", ".cs",
    ".rb", ".php", ".lua", ".dart", ".ex", ".exs", ".sh", ".sql", ".zig",
    ".jl", ".r", ".ps1",
}


@dataclass(frozen=True)
class Tool:
    """An AI tool's user-level skill directory and its graphify platform."""

    name: str
    config_dir: str
    platform: str
    skills_dir: str = "skills"


TOOLS = (
    Tool("claude", ".claude", "claude"),
    Tool("agents", ".agents", "agents"),
    Tool("codebuddy", ".codebuddy", "codebuddy"),
    # WorkBuddy AI runs the CodeBuddy engine on its own config directory.
    Tool("workbuddy", ".workbuddy-ai", "codebuddy"),
    Tool("opencode", ".config/opencode", "opencode"),
    Tool("copilot", ".copilot", "copilot"),
    Tool("codex", ".codex", "codex"),
    Tool("gemini", ".gemini", "gemini"),
    Tool("cursor", ".cursor", "agents"),
    Tool("cline", ".cline", "agents"),
    Tool("openclaw", ".openclaw", "claw"),
    Tool("hermes", ".hermes", "hermes"),
)

# Pi reads ~/.agents/skills too and warns about a skill found in both places,
# so it uses the shared copy and never gets one of its own.
PI_CONFIG_DIR = ".pi"
PI_SKILL = ".pi/agent/skills/graphify"


@dataclass
class Report:
    """Lines collected for one target, printed together."""

    title: str
    lines: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    failed: bool = False
    repairs: list[str] = field(default_factory=list)
    updates: list[str] = field(default_factory=list)
    verdict: str = ""

    def judge(self, idle: str = "nothing to do") -> None:
        """Turn the collected reasons into one verdict line."""
        if self.repairs:
            self.verdict = f"repair: {'; '.join(self.repairs + self.updates)}"
        elif self.updates:
            self.verdict = f"update: {'; '.join(self.updates)}"
        else:
            self.verdict = idle

    def add(self, label: str, text: str) -> None:
        self.lines.append(f"  {label:<10} {text}")

    def fail(self, label: str, text: str) -> None:
        self.failed = True
        self.add(label, f"FAILED: {text}")

    def show(self) -> None:
        print(f"\n[{self.title}]")
        for line in self.lines:
            print(line)
        for decision in self.decisions:
            print(f"  DECISION   {decision}")
        if self.verdict:
            print(f"  VERDICT    {self.verdict}")


@dataclass
class Scope:
    """The user's scope choices stored in the managed ignore block."""

    excludes: set[str] = field(default_factory=set)
    includes: set[str] = field(default_factory=set)
    reviewed: bool = False


# -- processes -------------------------------------------------------------


def run(
    cmd: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 600,
) -> subprocess.CompletedProcess[str]:
    """Run a command, turning a missing binary or timeout into a failure."""
    try:
        return subprocess.run(
            cmd, cwd=cwd, env=env, timeout=timeout, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # Without the option even `git status` rewrites the index.
    return run(["git", "--no-optional-locks", "-C", str(repo), *args])


def tail(result: subprocess.CompletedProcess[str], lines: int = 3) -> str:
    """The last non-empty output lines, for a failure message."""
    text = (result.stderr.strip() or result.stdout.strip()).splitlines()
    return " | ".join(line.strip() for line in text[-lines:]) or (
        f"exit {result.returncode}"
    )


def graphify_env(home: Path | None = None) -> dict[str, str]:
    """Environment for graphify: default output dir, optional staged home."""
    env = {k: v for k, v in os.environ.items() if k != "GRAPHIFY_OUT"}
    if home is not None:
        for name in ("CLAUDE_CONFIG_DIR", "CODEBUDDY_CONFIG_DIR", "CODEX_HOME",
                     "XDG_CONFIG_HOME"):
            env.pop(name, None)
        env["HOME"] = env["USERPROFILE"] = str(home)
    return env


def cache_dir() -> Path:
    """This skill's directory in the shared skills cache."""
    if platform.system() == "Darwin":
        root = Path.home() / "Library" / "Caches"
    elif os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA")
                    or Path.home() / "AppData" / "Local")
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    path = root / "mythril-skills-cache" / "graphify-setup"
    path.mkdir(parents=True, exist_ok=True)
    return path


# -- CLI -------------------------------------------------------------------


def parse_version(output: str) -> str | None:
    """Version from `graphify --version`, which may print warnings first."""
    found = re.findall(r"^graphify (\d\S*)\s*$", output, re.MULTILINE)
    return found[-1] if found else None


def find_cli() -> str | None:
    """Path of the graphify launcher, on PATH or in uv's bin directory."""
    found = shutil.which("graphify")
    if found:
        return found
    if shutil.which("uv"):
        bin_dir = run(["uv", "tool", "dir", "--bin"]).stdout.strip()
        if bin_dir:
            return shutil.which("graphify", path=bin_dir)
    return None


def cli_version(cli: str) -> str | None:
    result = run([cli, "--version"])
    return parse_version(result.stdout + "\n" + result.stderr)


def cli_manager() -> str | None:
    """Which tool manager owns the installed CLI."""
    if shutil.which("uv") and re.search(
        rf"^{PACKAGE} v", run(["uv", "tool", "list"]).stdout, re.MULTILINE
    ):
        return "uv"
    if shutil.which("pipx") and re.search(
        rf"^{PACKAGE} ", run(["pipx", "list", "--short"]).stdout, re.MULTILINE
    ):
        return "pipx"
    return None


def latest_version() -> str | None:
    """Newest released CLI version, or None when PyPI cannot be asked."""
    try:
        with urllib.request.urlopen(PYPI_URL, timeout=8) as response:
            return str(json.load(response)["info"]["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def is_older(version: str | None, latest: str | None) -> bool:
    if not version or not latest:
        return False
    old, new = ([int(n) for n in re.findall(r"\d+", v)[:3]]
                for v in (version, latest))
    return old < new


def assess_environment(
    report: Report, home: Path, args: argparse.Namespace
) -> str | None:
    """Describe the CLI and the registered tools; returns the CLI path."""
    cli = find_cli()
    if cli is None:
        report.add("cli", "graphify is not installed")
        report.updates.append("graphify gets installed")
        report.judge()
        return None
    version = cli_version(cli)
    latest = None if args.no_upgrade else latest_version()
    if args.no_upgrade:
        report.add("cli", f"graphify {version}")
    elif latest is None:
        report.add("cli", f"graphify {version} (could not check for a newer "
                   "version)")
    elif not is_older(version, latest):
        report.add("cli", f"graphify {version}, the latest")
    elif cli_manager() is None:
        report.add("cli", f"graphify {version}; {latest} is out, but this "
                   "install is not managed by uv or pipx")
    else:
        report.add("cli", f"graphify {version}; {latest} is out")
        report.updates.append(f"CLI {version} -> {latest}")
    chosen, others = select_tools(home, args.tools)
    chosen, _ = split_shared(chosen, home)
    stale = [t.name for t in chosen
             if read_skill_version(skill_dir(t, home)) != version]
    if stale:
        report.add("tools", f"skill missing or not {version}: "
                   f"{', '.join(stale)}")
        report.updates.append(f"graphify skill of {len(stale)} AI tools")
    current = [t.name for t in chosen if t.name not in stale]
    if current:
        report.add("tools", f"match the CLI: {', '.join(current)}")
    if others:
        report.add("tools", "detected but not registered: "
                   f"{', '.join(t.name for t in others)} (add with --tools)")
    report_pi_copy(report, home)
    report.judge()
    return cli


def ensure_cli(report: Report, upgrade: bool) -> str | None:
    """Install or upgrade the CLI; None when it is unavailable."""
    cli = find_cli()
    before = cli_version(cli) if cli else None
    if cli is None:
        # `uv tool install` never upgrades an existing install, so it is
        # only used for the first one.
        if shutil.which("uv"):
            command = ["uv", "tool", "install", PACKAGE]
        elif shutil.which("pipx"):
            command = ["pipx", "install", PACKAGE]
        else:
            report.fail("cli", "graphify is not installed and neither uv nor "
                        "pipx is available. Install uv: "
                        "https://docs.astral.sh/uv/")
            return None
    elif not upgrade:
        report.add("cli", f"graphify {before} (upgrade skipped)")
        return cli
    else:
        manager = cli_manager()
        if manager is None:
            report.add("cli", f"graphify {before} at {cli} is not managed by "
                       "uv or pipx; not upgraded")
            return cli
        verb = ["tool", "upgrade"] if manager == "uv" else ["upgrade"]
        command = [manager, *verb, PACKAGE]

    result = run(command, timeout=900)
    cli = find_cli()
    if cli is None:
        report.fail("cli", f"`{' '.join(command)}`: {tail(result)}")
        return None
    after = cli_version(cli)
    if result.returncode != 0:
        report.add("cli", f"graphify {after}; upgrade failed, continuing "
                   f"with it: {tail(result)}")
    elif before is None:
        report.add("cli", f"installed graphify {after}")
    elif before == after:
        report.add("cli", f"graphify {after} ({command[0]} offered no upgrade)")
    else:
        report.add("cli", f"upgraded graphify {before} -> {after}")
    return cli


# -- AI tool registration --------------------------------------------------


def skill_dir(tool: Tool, home: Path) -> Path:
    return home / tool.config_dir / tool.skills_dir / "graphify"


def select_tools(home: Path, wanted: list[str]) -> tuple[list[Tool], list[Tool]]:
    """(tools to register, detected tools left alone).

    Refreshes what the user already registered. Only when nothing is
    registered does it pick every detected tool. Pi counts as `agents`.
    """
    detected = [t for t in TOOLS if (home / t.config_dir).is_dir()
                or t.name == "agents" and (home / PI_CONFIG_DIR).is_dir()]
    registered = [t for t in detected if skill_dir(t, home).is_dir()
                  or t.name == "agents" and (home / PI_SKILL).is_dir()]
    chosen = registered or detected
    chosen += [t for t in detected if t.name in wanted and t not in chosen]
    return chosen, [t for t in detected if t not in chosen]


def report_pi_copy(report: Report, home: Path) -> None:
    """Name a graphify skill in Pi's own directory, which hides the shared one."""
    own = home / PI_SKILL
    shared = home / ".agents/skills/graphify"
    if own.is_dir() and own.resolve() != shared.resolve():
        report.add("tools", f"~/{PI_SKILL} is no longer updated and hides "
                   "~/.agents/skills/graphify from Pi; delete it once the "
                   "shared one is there")


def read_skill_version(path: Path) -> str | None:
    try:
        return (path / ".graphify_version").read_text(encoding="utf-8").strip()
    except OSError:
        return None


def split_shared(
    tools: list[Tool], home: Path
) -> tuple[list[Tool], dict[str, str]]:
    """(tools to write, {tool: owner}) when skill directories are links.

    Tools linked to one directory would overwrite each other with their own
    platform's variant, so only one owner writes it: the tool whose path is
    the real directory, else the first.
    """
    root = home.resolve()
    owners: dict[Path, Tool] = {}
    for tool in tools:
        target = skill_dir(tool, home).resolve()
        if target not in owners or target == skill_dir(tool, root):
            owners[target] = tool
    shared = {t.name: owners[skill_dir(t, home).resolve()].name for t in tools}
    return (list(owners.values()),
            {name: owner for name, owner in shared.items() if name != owner})


def copy_skill(source: Path, target: Path) -> None:
    """Replace the graphify-owned files in `target` with `source`'s."""
    target.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(target / "references", ignore_errors=True)
    shutil.copytree(source, target, dirs_exist_ok=True)


def register_tools(
    report: Report, cli: str, home: Path, wanted: list[str]
) -> None:
    """Refresh the graphify skill of each selected tool.

    `graphify install` also edits CLAUDE.md, GEMINI.md and settings files, so
    it runs in a staged home and only the skill directory is copied out.
    """
    chosen, others = select_tools(home, wanted)
    chosen, shared = split_shared(chosen, home)
    version = cli_version(cli)
    stale = [t for t in chosen
             if read_skill_version(skill_dir(t, home)) != version]
    current = [t.name for t in chosen if t not in stale]
    done: list[str] = []
    if stale:
        with tempfile.TemporaryDirectory(dir=cache_dir()) as tmp:
            stage = Path(tmp)
            for name in sorted({t.platform for t in stale}):
                run([cli, "install", "--platform", name], cwd=stage,
                    env=graphify_env(stage))
            sources = {t.platform: skill_dir(t, stage) for t in TOOLS
                       if (skill_dir(t, stage) / "SKILL.md").is_file()}
            for tool in stale:
                source = sources.get(tool.platform)
                if source is None:
                    report.fail("tools", f"graphify produced no skill for "
                                f"{tool.name}")
                    continue
                try:
                    copy_skill(source, skill_dir(tool, home))
                    done.append(tool.name)
                except OSError as exc:
                    report.fail("tools", f"{tool.name}: {exc}")
    if done:
        report.add("tools", f"skill updated to {version}: {', '.join(done)}")
    if current:
        report.add("tools", f"up to date: {', '.join(current)}")
    for name, owner in shared.items():
        report.add("tools", f"{name} shares {owner}'s skill directory")
    if not chosen:
        report.add("tools", "no supported AI tool found")
    if others:
        report.add("tools", "detected but not registered: "
                   f"{', '.join(t.name for t in others)} (add with --tools)")
    report_pi_copy(report, home)


# -- git ignore ------------------------------------------------------------


def git_path(repo: Path, name: str) -> Path:
    """Resolve a path inside the git directory (worktrees, submodules)."""
    raw = Path(git(repo, "rev-parse", "--git-path", name).stdout.strip())
    return raw if raw.is_absolute() else repo / raw


def is_ignored(repo: Path, rel: str) -> bool:
    """Whether the ignore rules match, even for a tracked path."""
    return git(repo, "check-ignore", "-q", "--no-index", rel).returncode == 0


def is_tracked(repo: Path, rel: str) -> bool:
    return bool(git(repo, "ls-files", "--", rel).stdout.strip())


def missing_lines(text: str, wanted: list[str]) -> list[str]:
    have = {line.strip() for line in text.splitlines()}
    return [line for line in wanted if line not in have]


def ensure_excluded(repo: Path, entries: dict[str, str]) -> list[str]:
    """Add each pattern whose probe path is not ignored to info/exclude.

    They go into a managed block, so removal can tell them from the user's.
    """
    needed = [pattern for pattern, probe in entries.items()
              if not is_ignored(repo, probe)]
    path = git_path(repo, "info/exclude")
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    added = missing_lines(text, needed)
    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        _, body, _ = split_block(text, BLOCK_START, BLOCK_END)
        body += "".join(f"{line}\n" for line in added)
        path.write_text(replace_block(text, BLOCK_START, BLOCK_END, body),
                        encoding="utf-8")
    return added


# -- scope -----------------------------------------------------------------


def normalize_rel(value: str) -> str:
    """Repo-relative POSIX path without leading or trailing slashes."""
    parts = [p for p in value.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        raise ValueError(f"not a path inside the repository: {value!r}")
    return "/".join(parts)


def exists_exactly(repo: Path, rel: str) -> bool:
    """Whether `rel` exists with this exact case.

    macOS and Windows disks accept any case; graphify's patterns do not.
    """
    current = repo
    for part in rel.split("/"):
        try:
            if part not in os.listdir(current):
                return False
        except OSError:
            return False
        current = current / part
    return True


def resolve_scope_path(repo: Path, value: str, tracked: list[str]) -> str:
    """Validate a scope option and return it relative to the repo root.

    A typo must not count as a scope decision: it would exclude nothing and
    still stop the script from asking again.
    """
    path = Path(value).expanduser()
    if path.is_absolute():
        try:
            value = path.resolve().relative_to(repo).as_posix()
        except ValueError:
            raise ValueError(f"{value} is outside {repo}") from None
    rel = normalize_rel(value)
    if not any(is_under(f, [rel]) for f in tracked) and not exists_exactly(
        repo, rel
    ):
        raise ValueError(f"no such path in {repo.name}: {rel} "
                         "(relative to the repo root, exact case)")
    return rel


def unlisted_patterns(text: str, paths: list[str]) -> list[str]:
    """Patterns for `paths` that a hand-maintained ignore file lacks."""
    have = {line.strip().strip("/") for line in text.splitlines()}
    return [escape_pattern(p) for p in paths
            if escape_pattern(p).strip("/") not in have]


def escape_pattern(rel: str) -> str:
    """Anchored gitignore pattern matching exactly one directory or file."""
    return "/" + re.sub(r"([\\*?\[\]])", r"\\\1", rel)


def split_block(text: str, start: str, end: str) -> tuple[str, str, str]:
    """(before, block body, after) of a managed block."""
    # \r\n: Windows writes it, and removal reads files untranslated.
    match = re.search(
        rf"{re.escape(start)}\r?\n(.*?){re.escape(end)}(?:\r?\n)?", text,
        re.DOTALL)
    if match is None:
        return text, "", ""
    return text[: match.start()], match.group(1), text[match.end():]


def replace_block(text: str, start: str, end: str, body: str) -> str:
    """`text` with the managed block set to `body` (removed when empty)."""
    before, _, after = split_block(text, start, end)
    if body and before and not before.endswith("\n"):
        before += "\n"
    block = f"{start}\n{body}{end}\n" if body else ""
    return before + block + after


def parse_scope(text: str) -> Scope:
    """Read the recorded choices back out of an ignore file."""
    scope = Scope()
    for line in split_block(text, BLOCK_START, BLOCK_END)[1].splitlines():
        if line.startswith("# exclude: "):
            scope.excludes.add(line.removeprefix("# exclude: "))
        elif line.startswith("# include: "):
            scope.includes.add(line.removeprefix("# include: "))
        elif line == "# size-reviewed":
            scope.reviewed = True
    return scope


def render_scope(scope: Scope, auto: list[str]) -> str:
    """Managed block body: automatic exclusions, then the user's choices."""
    lines = [escape_pattern(p) for p in auto]
    for path in sorted(scope.excludes):
        lines += [f"# exclude: {path}", escape_pattern(path)]
    lines += [f"# include: {path}" for path in sorted(scope.includes)]
    if scope.reviewed:
        lines.append("# size-reviewed")
    return "".join(f"{line}\n" for line in lines)


def is_under(path: str, roots: set[str] | list[str]) -> bool:
    return any(path == r or path.startswith(r + "/") for r in roots)


def find_vendor_dirs(files: list[str]) -> list[str]:
    """Topmost vendored-code directories among tracked files."""
    known = set(files)
    found: set[str] = set()
    for file in files:
        parts = file.split("/")[:-1]
        for i, part in enumerate(parts):
            parent = "/".join(parts[:i])
            manifest = part == "vendor" and any(
                f"{parent}/{name}".lstrip("/") in known
                for name in VENDOR_MANIFESTS
            )
            if part in VENDOR_DIRS or manifest:
                found.add("/".join(parts[: i + 1]))
                break
    return sorted(found)


def parse_index(output: str) -> tuple[list[str], list[str]]:
    """(tracked files, submodule paths) from `git ls-files -s -z`."""
    files: list[str] = []
    submodules: list[str] = []
    for entry in output.split("\0"):
        meta, _, path = entry.partition("\t")
        if path:
            (submodules if meta.startswith("160000") else files).append(path)
    return files, sorted(submodules)


def code_files(files: list[str], excluded: list[str]) -> list[str]:
    return [f for f in files
            if Path(f).suffix.lower() in CODE_SUFFIXES
            and not is_under(f, excluded)]


def top_dirs(files: list[str], limit: int = 8) -> list[tuple[str, int]]:
    """Largest directories, two levels deep, by file count."""
    counts = Counter("/".join(f.split("/")[:-1][:2]) or "(root)" for f in files)
    return counts.most_common(limit)


def test_share(files: list[str]) -> float:
    if not files:
        return 0.0
    tests = sum(1 for f in files if TEST_DIRS & set(f.split("/")[:-1]))
    return tests / len(files)


# -- graph -----------------------------------------------------------------


def load_graph(out: Path) -> dict | None:
    """The graph in an output or snapshot dir, or None when unusable."""
    try:
        data = json.loads((out / "graph.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("nodes") else None


def scoped_root(repo: Path) -> str | None:
    """Subdirectory an existing graph was built from, if not the repo root.

    The hooks rebuild such a graph into `<subdir>/graphify-out`, leaving the
    root graph stale, so it has to be rebuilt from the root.
    """
    try:
        raw = (repo / OUT_DIR / ".graphify_root").read_text(
            encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    root = (repo / raw).resolve()
    if root == repo or repo not in root.parents or not root.is_dir():
        return None
    return root.relative_to(repo).as_posix()


def list_snapshots(out: Path) -> list[Path]:
    """Dated snapshot directories, oldest first."""
    if not out.is_dir():
        return []
    return sorted(p for p in out.iterdir()
                  if SNAPSHOT_RE.fullmatch(p.name) and p.is_dir()
                  and not p.is_symlink())


def count_semantic(graph: dict) -> int:
    """How many nodes an LLM pass paid for.

    Imported packages and unresolved names are neither parsed nor paid for,
    but older graphify versions stamped some of them `semantic`, so they are
    skipped before the stamp is read. Graphs without stamps fall back to
    shape: parsed code has an `L<line>` location.
    """
    count = 0
    for node in graph["nodes"]:
        if (node.get("external") or node.get("type") == "external"
                or not node.get("source_file")):
            continue
        origin = node.get("_origin")
        if origin == "semantic" or (origin is None and not re.match(
                r"L\d", str(node.get("source_location") or ""))):
            count += 1
    return count


def snapshot_semantic(snapshot: Path) -> int:
    """Semantic node count of a snapshot, 0 when it is unusable.

    Always parses the file: a text search for the stamp misses graphs whose
    parsed nodes are stamped and whose LLM nodes are not.
    """
    graph = load_graph(snapshot)
    return count_semantic(graph) if graph else 0


def restore_snapshot(out: Path) -> str | None:
    """Copy the best snapshot back; returns its name.

    That is the newest one with semantic nodes, else the newest readable one:
    rebuilding from code alone would drop what an LLM pass paid for.
    """
    best: Path | None = None
    for snapshot in reversed(list_snapshots(out)):
        graph = load_graph(snapshot)
        if graph is None:
            continue
        if count_semantic(graph):
            best = snapshot
            break
        best = best or snapshot
    if best is None:
        return None
    for file in best.iterdir():
        if file.is_file() and not file.is_symlink():
            shutil.copy2(file, out / file.name)
    return best.name


def split_snapshots(snapshots: list[Path]) -> tuple[list[Path], Path | None]:
    """(snapshots to delete, one kept for its semantic nodes).

    The newest always stays, and so does the one with the most semantic nodes.
    That does not depend on the current graph: misjudging it must never cost
    the only copy of nodes that were paid for.
    """
    if len(snapshots) < 2:
        return [], None
    counts = {path: snapshot_semantic(path) for path in snapshots}
    richest = max(snapshots, key=lambda path: (counts[path], path.name))
    keep = richest if counts[richest] and richest != snapshots[-1] else None
    return [p for p in snapshots[:-1] if p != keep], keep


def prune(snapshots: list[Path]) -> tuple[int, int, list[str]]:
    """Delete snapshots; (deleted, bytes freed, names that remain)."""
    freed, left = 0, []
    for path in snapshots:
        size = dir_size(path)
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            left.append(path.name)
        else:
            freed += size
    return len(snapshots) - len(left), freed, left


def dir_size(path: Path) -> int:
    return sum(f.lstat().st_size for f in path.rglob("*") if f.is_file())


def human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit != "GB" else f"{size:.1f} GB"
        size /= 1024
    return ""


def nested_outputs(repo: Path, skip: list[str], depth: int = 5) -> list[str]:
    """`graphify-out/` directories below the root one.

    Links and nested clones are skipped: what is in them belongs elsewhere.
    """
    found: list[str] = []
    for current, dirs, files in os.walk(repo):
        rel = Path(current).relative_to(repo)
        if rel != Path(".") and (".git" in dirs or ".git" in files):
            dirs.clear()
            continue
        if (OUT_DIR in dirs and rel != Path(".")
                and not (Path(current) / OUT_DIR).is_symlink()):
            found.append((rel / OUT_DIR).as_posix())
        dirs[:] = [
            d for d in dirs
            if len(rel.parts) < depth and not d.startswith(".")
            and d not in (OUT_DIR, "node_modules")
            and (rel / d).as_posix() not in skip
        ]
    return sorted(found)


def is_cache_only(out: Path) -> bool:
    """Whether an output dir holds nothing but a rebuildable parse cache."""
    cache = out / "cache"
    if cache.is_symlink() or any(p.name != "cache" for p in out.iterdir()):
        return False
    return not unknown_content(out)


def unknown_content(out: Path) -> list[str]:
    """Entries that graphify does not write without an LLM.

    LLM results live in `cache/semantic*`, but also in chunk files of an
    interrupted run and in `memory/`.
    """
    found: set[str] = set()
    for base in (out, *list_snapshots(out)):
        for item in base.iterdir():
            if base == out and SNAPSHOT_RE.fullmatch(item.name):
                continue
            if item.name == ".graphify_labels.json" and (
                    item.read_bytes().strip() == b"{}"):
                continue  # no community was named by an LLM
            if item.name not in REBUILDABLE_FILES:
                found.add(item.name)
        cache = base / "cache"
        if cache.is_dir():
            for item in cache.iterdir():
                empty = item.is_dir() and not any(
                    p.is_file() for p in item.rglob("*"))
                if item.name not in REBUILDABLE_CACHE and not empty:
                    found.add(f"cache/{item.name}")
    return sorted(found)


def describe_output(out: Path) -> str:
    """What deleting an output directory would cost, in one line."""
    graphs = [d / "graph.json" for d in (out, *list_snapshots(out))
              if (d / "graph.json").is_file()]
    dated = graphs or [p for p in out.rglob("*") if p.is_file()] or [out]
    newest = date.fromtimestamp(max(p.stat().st_mtime for p in dated))
    loaded = [load_graph(p.parent) for p in graphs]
    semantic = max((count_semantic(g) for g in loaded if g), default=0)
    unknown = unknown_content(out)
    parts = [human_size(dir_size(out)),
             f"{'graph' if graphs else 'no graph, files'} from "
             f"{newest.isoformat()}"]
    if semantic:
        parts.append(f"{semantic} semantic nodes")
    if any(g is None for g in loaded):
        parts.append("an unreadable or empty graph, so its content is unknown")
    if unknown:
        listed = ", ".join(unknown[:5]) + (
            f" and {len(unknown) - 5} more" if len(unknown) > 5 else "")
        parts.append(f"possibly LLM output: {listed}")
    if len(parts) == 2:
        parts.append("nothing an LLM produced")
    return ", ".join(parts)


def clean_nested(
    repo: Path, nested: list[str], wanted: list[str], report: Report
) -> None:
    """Delete cache-only leftovers and the outputs the user named."""
    doomed = [rel for rel in nested if not is_tracked(repo, rel)
              and (rel in wanted or is_cache_only(repo / rel))]
    if not doomed:
        return
    count, freed, left = prune([repo / rel for rel in doomed])
    if count:
        gone = [rel for rel in doomed if not (repo / rel).exists()]
        report.add("leftovers", f"deleted {', '.join(gone)}, freed "
                   f"{human_size(freed)}")
    if left:
        stuck = [rel for rel in doomed if (repo / rel).exists()]
        report.fail("leftovers", f"could not delete {', '.join(stuck)}")


# -- assessment ------------------------------------------------------------


def file_digest(path: Path) -> str:
    """MD5 as graphify's manifest stores it, "" for a missing file."""
    if not path.is_file():
        return ""
    return hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()


def load_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def manifest_hashes(out: Path) -> dict[str, str]:
    """File -> content hash at the time graphify read it."""
    return {name: entry["ast_hash"]
            for name, entry in load_json(out / "manifest.json").items()
            if isinstance(entry, dict) and entry.get("ast_hash")}


def differing_files(
    repo: Path, code: list[str], excluded: list[str]
) -> dict[str, str]:
    """Files whose content is not what the manifest has, with their digest.

    The commit stored in `graph.json` is no use for this: an update that
    changes no node keeps the old one.
    """
    hashes = manifest_hashes(repo / OUT_DIR)
    names = {n for n in hashes if not is_under(n, excluded)} | {*code}
    digests = {name: file_digest(repo / name) for name in names}
    return {name: digest for name, digest in digests.items()
            if digest != hashes.get(name)}


def save_state(
    repo: Path, code: list[str], excluded: list[str], ignore_text: str
) -> None:
    """Remember what a finished update looks like.

    Graphify skips some files (no parser, its own exclusions), so they always
    differ from its manifest. Without this record every report would ask for
    another update.
    """
    state = {"ignore": hashlib.sha256(ignore_text.encode()).hexdigest(),
             "settled": differing_files(repo, code, excluded)}
    (repo / OUT_DIR / STATE_FILE).write_text(
        json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def changed_files(
    repo: Path, graph: dict, code: list[str], excluded: list[str]
) -> list[str] | None:
    """Files an update would read again; None when that is unknown."""
    out = repo / OUT_DIR
    hashes = manifest_hashes(out)
    if not hashes:
        return None
    differing = differing_files(repo, code, excluded)
    state = load_json(out / STATE_FILE)
    if state:
        settled = state.get("settled", {})
        # A suffix graphify skipped before and never indexed has no parser.
        skipped = ({Path(n).suffix for n in settled}
                   - {Path(n).suffix for n in hashes})
        return [n for n, digest in differing.items()
                if settled.get(n) != digest
                and (n in hashes or Path(n).suffix not in skipped)]
    # Never updated by this script: a file missing from the manifest may be
    # one graphify skips, so only count those added after the graph.
    commit = str(graph.get("built_at_commit") or "")
    added: set[str] = set()
    if re.fullmatch(r"[0-9a-f]{7,64}", commit):
        added = {*git(repo, "diff", "--name-only", "-z", "--no-renames",
                      "--diff-filter=A", commit, "HEAD").stdout.split("\0")}
    return [n for n in differing if n in hashes or n in added]


def excluded_share(graph: dict, excluded: list[str]) -> float:
    """Share of nodes that come from directories outside the scope."""
    nodes = graph["nodes"]
    return sum(is_under(str(n.get("source_file") or ""), excluded)
               for n in nodes) / len(nodes)


def hook_problem(repo: Path, cli: str) -> str | None:
    """What `graphify hook status` finds wrong, or None."""
    hooks = git_path(repo, "hooks")
    if not hooks.is_dir():  # `hook status` would create it
        return "missing"
    result = run([cli, "hook", "status"], cwd=repo, env=graphify_env())
    if result.returncode != 0:
        return "state unknown"
    lines = [line for line in result.stdout.splitlines()
             if line.strip().startswith(HOOK_NAMES)]
    if not lines or any("not installed" in line for line in lines):
        return "missing"
    return "outdated" if any("out of date" in line for line in lines) else None


def is_active(repo: Path) -> bool:
    result = git(repo, "rev-list", "--count", f"--since={ACTIVE_DAYS}.days",
                 "HEAD")
    return result.stdout.strip() not in ("", "0")


def advise_new(code_count: int, active: bool) -> tuple[str, str]:
    """(add | optional | skip, reason) for a repo without a graph.

    Rules of thumb: a graph pays off through size and use, and neither a small
    nor an idle repo has both.
    """
    size = f"{code_count} code files"
    if code_count < SMALL_REPO_FILES:
        return "skip", f"{size}, grep is enough"
    if not active:
        return "skip", f"{size}, but no commit in {ACTIVE_DAYS} days"
    if code_count < WORTH_FILES:
        return "optional", f"{size}, medium size"
    return "add", f"{size}, in active use"


def indexed_count(out: Path, graph: dict) -> int:
    """Files in the graph; the manifest also lists those without a node."""
    return len(manifest_hashes(out)) or len(
        {n.get("source_file") for n in graph["nodes"] if n.get("source_file")})


def advise_existing(code_count: int, indexed: int) -> tuple[str, str] | None:
    """(remove | optional, reason) for a graph that may not be worth keeping."""
    if code_count >= SMALL_REPO_FILES:
        return None
    if indexed < WORTH_FILES:
        return "remove", (f"{code_count} code files, {indexed} files in all: "
                          "grep is enough")
    return "optional", (f"mostly documents ({indexed} files, {code_count} of "
                        "them code): keep it only if you query them")


def repo_code(repo: Path) -> list[str]:
    """Code files of a repo without its submodules and vendored code."""
    files, submodules = parse_index(git(repo, "ls-files", "-s", "-z").stdout)
    return code_files(files, [*submodules, *find_vendor_dirs(files)])


def assess_repo(
    repo: Path, cli: str | None, report: Report, graph: dict | None,
    code: list[str], excluded: list[str], subdir: str | None,
    unsafe: str | None, nested: list[str], requested: list[str],
) -> None:
    """Describe a repo and judge whether an `--apply` run is worth it."""
    out = repo / OUT_DIR
    if graph is None and not (out / "graph.json").is_file():
        report.add("graph", "none")
        if report.decisions:
            report.verdict = "decide first, see DECISION"
        else:
            advice, reason = advise_new(len(code), is_active(repo))
            report.verdict = {
                "add": "build", "optional": "build (optional)",
                "skip": "not worth a graph"}[advice] + f": {reason}"
        return

    if not is_ignored(repo, f"{OUT_DIR}/graph.json"):
        report.add("ignore", f"{OUT_DIR}/ is NOT ignored")
        report.repairs.append(f"{OUT_DIR}/ is not ignored")
    if graph is None:
        report.add("graph", "graph.json is unreadable or empty")
        report.repairs.append("unreadable graph")
    else:
        report.add("graph", f"{len(graph['nodes'])} nodes, "
                   f"{human_size((out / 'graph.json').stat().st_size)}")
        if subdir:
            report.repairs.append(f"graph covers {subdir}/ only")
        changed = changed_files(repo, graph, code, excluded)
        if changed is None:
            report.add("graph", "cannot tell whether it is current")
            report.updates.append("graph may be outdated")
        elif changed:
            report.add("graph", f"{len(changed)} files changed since it was "
                       f"built: {', '.join(sorted(changed)[:3])}"
                       + (", ..." if len(changed) > 3 else ""))
            report.updates.append(f"{len(changed)} changed files")
        share = excluded_share(graph, excluded)
        if share:
            report.add("graph", f"{share:.0%} of the nodes come from excluded "
                       "directories")
            report.repairs.append("submodule, vendored or excluded code in "
                                  "the graph")

    report.updates += requested
    if unsafe:
        report.add("hooks", f"not installable: {unsafe}")
    elif cli:
        problem = hook_problem(repo, cli)
        report.add("hooks", problem or "installed")
        if problem:
            report.repairs.append(f"hooks {problem}")

    old, kept = split_snapshots(list_snapshots(out))
    if kept:
        report.add("snapshots", f"{kept.name} would stay: it has the most "
                   "semantic nodes")
    if old:
        size = sum(map(dir_size, old))
        report.add("snapshots", f"would delete {len(old)} old ones, "
                   f"{human_size(size)}: {old[0].name} to {old[-1].name}")
        if size >= PRUNE_WORTH_BYTES:
            report.updates.append(f"{human_size(size)} of old snapshots")
    for rel in nested:
        if not is_tracked(repo, rel) and is_cache_only(repo / rel):
            report.add("nested", f"{rel}: only a cache, would be deleted")
    report.judge()
    if report.decisions:
        report.verdict += " (decide first, see DECISION)"


# -- hooks -----------------------------------------------------------------


def hook_file_problem(repo: Path, hook: Path) -> str | None:
    """Why a hook file is not this user's to change, or None."""
    common = Path(git(repo, "rev-parse", "--git-common-dir").stdout.strip())
    git_dir = (common if common.is_absolute() else repo / common).resolve()
    target = hook.resolve()
    if git_dir in target.parents:
        return None
    if repo not in target.parents:
        return f"{target} is outside this repository"
    rel = target.relative_to(repo).as_posix()
    if is_tracked(repo, rel) or not is_ignored(repo, rel):
        return f"{rel} would be a committed file"
    return None


def active_hooks_dir(repo: Path) -> Path:
    hooks = git_path(repo, "hooks")
    # Husky: graphify writes to the parent directory.
    return hooks.parent if hooks.name == "_" else hooks


def unsafe_hook_target(repo: Path) -> str | None:
    """Why graphify hooks must not be installed here, or None.

    Hooks are personal: they may only be written inside this repository's git
    directory or to an ignored path, never to a committed hooks directory or
    one shared by several repositories.
    """
    hooks = active_hooks_dir(repo)
    for name in HOOK_NAMES:
        problem = hook_file_problem(repo, hooks / name)
        if problem:
            return problem
    return None


def install_hooks(repo: Path, cli: str) -> str | None:
    """Reinstall the hooks; returns an error message or None.

    An existing block is never updated by `hook install`, hence the uninstall
    first. Both commands edit `.gitattributes` for a merge driver that an
    uncommitted graph does not need, so the file is restored.
    """
    attributes = repo / ".gitattributes"
    original = attributes.read_bytes() if attributes.is_file() else None
    try:
        run([cli, "hook", "uninstall"], cwd=repo, env=graphify_env())
        result = run([cli, "hook", "install"], cwd=repo, env=graphify_env())
    finally:
        if original is None:
            attributes.unlink(missing_ok=True)
        elif not attributes.is_file() or attributes.read_bytes() != original:
            attributes.write_bytes(original)
    if result.returncode != 0:
        return tail(result)
    hook = git_path(repo, "hooks")
    hook = (hook.parent if hook.name == "_" else hook) / "post-commit"
    if not hook.is_file() or "graphify" not in hook.read_text(
        encoding="utf-8", errors="replace"
    ):
        return f"{hook} has no graphify block after install"
    return None


# -- per repository --------------------------------------------------------


REMINDER = """\
## graphify

This repo has a local knowledge graph in `graphify-out/`. For questions about
architecture, callers, or the impact of a change, run
`graphify query "<question>"` or `graphify affected "<symbol>"` first. For an
exact name or error text, grep is cheaper. The graph says where to look; read
the source before relying on it.
"""


def reminder_text(repo: Path) -> str | None:
    """New content for the reminder file, None when there is nothing to do."""
    if is_tracked(repo, REMINDER_FILE):
        return None
    path = repo / REMINDER_FILE
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    updated = replace_block(text, REMINDER_START, REMINDER_END, REMINDER)
    return updated if updated != text else None


def write_reminder(repo: Path, report: Report) -> None:
    if is_tracked(repo, REMINDER_FILE):
        report.add("reminder", f"{REMINDER_FILE} is committed; left alone")
        return
    ensure_excluded(repo, {f"/{REMINDER_FILE}": REMINDER_FILE})
    updated = reminder_text(repo)
    if updated is not None:
        (repo / REMINDER_FILE).write_text(updated, encoding="utf-8")
    report.add("reminder", f"{REMINDER_FILE} (Claude Code only, ignored)")


def git_status(repo: Path) -> set[str]:
    return set(git(repo, "status", "--porcelain",
                   "--ignore-submodules=all").stdout.splitlines())


def is_linked_worktree(repo: Path, report: Report) -> bool:
    git_dir = git(repo, "rev-parse", "--absolute-git-dir").stdout.strip()
    common = git(repo, "rev-parse", "--git-common-dir").stdout.strip()
    if Path(git_dir).resolve() == (repo / common).resolve():
        return False
    report.fail("repo", "linked git worktree; graphify keeps its graph in "
                "the primary checkout, so run this there: "
                f"{(repo / common).resolve().parent}")
    return True


def setup_repo(
    repo: Path, cli: str | None, args: argparse.Namespace, report: Report
) -> None:
    """Bring one repository to the wanted state, or describe it (no --apply)."""
    check = not args.apply
    if is_linked_worktree(repo, report):
        return

    before = git_status(repo)
    out = repo / OUT_DIR
    files, submodules = parse_index(git(repo, "ls-files", "-s", "-z").stdout)

    # Collect every decision before changing anything.
    tracked_output = is_tracked(repo, OUT_DIR)
    if tracked_output and (check or not args.untrack):
        report.decisions.append(
            f"{OUT_DIR}/ is committed in this repo. --untrack removes it from "
            "the index (files stay on disk, deletions are staged).")

    ignore_path = repo / IGNORE_FILE
    text = ignore_path.read_text(encoding="utf-8") if ignore_path.is_file() else ""
    scope = parse_scope(text)
    includes = {resolve_scope_path(repo, p, files) for p in args.include}
    excludes = {resolve_scope_path(repo, p, files) for p in args.exclude}
    scope.includes = (scope.includes | includes) - excludes
    scope.excludes = (scope.excludes | excludes) - includes
    scope.reviewed = scope.reviewed or args.accept_size or bool(excludes)
    auto = [p for p in sorted({*submodules, *find_vendor_dirs(files)})
            if p not in scope.includes and p not in scope.excludes]
    excluded = [*auto, *sorted(scope.excludes)]
    code = code_files(files, excluded)
    graph = load_graph(out)
    subdir = scoped_root(repo) if graph else None

    report.add("scope", f"{len(code)} code files"
               + (f"; excluded: {', '.join(excluded)}" if excluded else ""))
    share = test_share(code)
    if share >= TEST_SHARE_NOTE:
        report.add("note", f"tests are {share:.0%} of the code files; "
                   "excluding them gives cleaner queries but loses "
                   "which-tests-cover-this lookups")
    listing = ", ".join(f"{d} {n}" for d, n in top_dirs(code))
    needs_scope = not scope.reviewed and (
        subdir is not None or (graph is None and len(code) > LARGE_REPO_FILES))
    if needs_scope:
        reason = (
            f"the graph was built from {subdir}/ only, which the hooks cannot "
            "keep current; it has to be rebuilt from the repo root"
            if subdir else f"{len(code)} code files make a large graph")
        report.decisions.append(
            f"{reason}. Exclude directories with --exclude PATH, or index "
            f"everything with --accept-size. Largest: {listing}")
    elif len(code) > LARGE_REPO_FILES:
        report.add("note", f"large graph; --exclude can narrow it: {listing}")

    ignore_tracked = is_tracked(repo, IGNORE_FILE)
    unlisted = unlisted_patterns(text, excluded) if ignore_tracked else []
    if unlisted:
        report.decisions.append(
            f"{IGNORE_FILE} is committed, so it is not edited here. Add these "
            f"lines to it yourself, then re-run: {' '.join(unlisted)}")

    unsafe = unsafe_hook_target(repo)
    nested = nested_outputs(repo, submodules)
    for rel in nested:
        if rel in args.remove_nested and not check:
            continue
        if is_tracked(repo, rel):
            report.add("nested", f"{rel}: committed, left alone")
        elif not is_cache_only(repo / rel):
            report.add("nested", f"{rel}: {describe_output(repo / rel)}. "
                       f"Queries run inside {Path(rel).parent.as_posix()}/ "
                       "read it instead of the root graph. Delete with "
                       f"--apply --remove-nested {rel}")

    updated = replace_block(text, BLOCK_START, BLOCK_END,
                            render_scope(scope, auto))
    if check:
        advice = (advise_existing(len(code), indexed_count(out, graph))
                  if graph else None)
        if graph and advice:
            semantic = count_semantic(graph)
            lost = (f"; removing it loses {semantic} semantic nodes"
                    if semantic else "")
            report.add("advice", f"{advice[0]}: {advice[1]}{lost}")
        requested = [f"delete {rel}" for rel in args.remove_nested]
        built_with = load_json(out / STATE_FILE).get("ignore")
        if (updated != text and not ignore_tracked) or (
                built_with and built_with
                != hashlib.sha256(text.encode()).hexdigest()):
            requested.append(f"scope or {IGNORE_FILE} changed")
        if args.reminder and reminder_text(repo) is not None:
            requested.append(f"add the note to {REMINDER_FILE}")
        assess_repo(repo, cli, report, graph, code, excluded, subdir, unsafe,
                    nested, requested)
        return
    if report.decisions or cli is None:
        return
    if out.is_symlink():
        report.fail("graph", f"{OUT_DIR} is a symbolic link; replace it with a "
                    "real directory first")
        return

    # 1. Keep everything out of git without touching .gitignore.
    if tracked_output:
        result = git(repo, "rm", "-r", "-q", "--cached", "--", OUT_DIR)
        if result.returncode != 0:
            report.fail("ignore", tail(result))
            return
        report.add("ignore", f"untracked {OUT_DIR}/ (deletions staged, "
                   "not committed)")
        before = git_status(repo)
    entries = {f"{OUT_DIR}/": f"{OUT_DIR}/graph.json"}
    if not ignore_tracked:
        entries[f"/{IGNORE_FILE}"] = IGNORE_FILE
    added = ensure_excluded(repo, entries)
    if not is_ignored(repo, f"{OUT_DIR}/graph.json"):
        report.fail("ignore", f"a .gitignore rule re-includes {OUT_DIR}/")
        return
    report.add("ignore", f"added to .git/info/exclude: {', '.join(added)}"
               if added else "already ignored")

    # 2. Scope.
    if updated != text and not ignore_tracked:
        ignore_path.write_text(updated, encoding="utf-8")

    # 3. Build. `update` parses code locally and keeps semantic nodes.
    graph_file = out / "graph.json"
    if graph is None and graph_file.is_file():
        # `update` refuses to merge into an unreadable graph.
        graph_file.replace(out / "graph.json.broken")
        report.add("graph", "unreadable graph.json moved to graph.json.broken")
    if graph is None:
        restored = restore_snapshot(out)
        if restored:
            report.add("graph", f"restored snapshot {restored}, then updated it")
    command = [cli, "update", "."]
    result = run(command, cwd=repo, env=graphify_env(), timeout=BUILD_TIMEOUT)
    graph = load_graph(out)
    if result.returncode == 0 and graph is None:
        # The manifest can say "nothing changed" without a graph.json.
        result = run([*command, "--force"], cwd=repo, env=graphify_env(),
                     timeout=BUILD_TIMEOUT)
        graph = load_graph(out)
    if result.returncode != 0 or graph is None:
        report.fail("graph", tail(result))
        return
    report.add("graph", f"{len(graph['nodes'])} nodes, "
               f"{human_size(graph_file.stat().st_size)}")
    save_state(repo, code, excluded, text if ignore_tracked else updated)

    # 4. Hooks.
    if unsafe:
        report.add("hooks", f"skipped: {unsafe}. Run `graphify update .` "
                   "yourself after changes")
    else:
        error = install_hooks(repo, cli)
        if error:
            report.fail("hooks", error)
        else:
            report.add("hooks", "installed; the graph follows commits and "
                       "branch switches")

    if args.reminder:
        write_reminder(repo, report)

    # 5. Verify before deleting anything.
    # By node id: a label can be ambiguous, which newer versions reject.
    probe = str(graph["nodes"][0].get("id"))
    result = run([cli, "explain", probe], cwd=repo, env=graphify_env())
    if result.returncode != 0:
        report.fail("verify", f"graphify explain: {tail(result)}")
        return
    old, kept = split_snapshots(list_snapshots(out))
    if kept:
        report.add("snapshots", f"kept {kept.name}: it has the most semantic "
                   "nodes")
    if old:
        count, freed, left = prune(old)
        report.add("snapshots", f"pruned {count}, freed {human_size(freed)}; "
                   "newest kept")
        if left:
            report.fail("snapshots", f"could not delete {', '.join(left)}")
    clean_nested(repo, nested, args.remove_nested, report)
    # Entries may disappear (graphify-out/ is ignored now), never appear.
    new = sorted(git_status(repo) - before)
    if new:
        report.fail("verify", f"setup left new git changes: {', '.join(new)}")
    else:
        report.add("verify", "graph answers, no new git changes")


# -- removal ---------------------------------------------------------------

# Files that `graphify install` or a person may have pointed at the graph.
MENTION_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".gitattributes",
                 ".graphifyrc", ".claude/settings.json")


HOOK_BLOCK_RE = re.compile(
    r"(# graphify-(?:checkout-|merge-|rewrite-)?hook-)start.*?\1end\n?",
    re.DOTALL)
HOOK_START_RE = re.compile(
    r"# graphify-(?:checkout-|merge-|rewrite-)?hook-start")
MERGE_KEYS = ("merge.graphify.name", "merge.graphify.driver")


def strip_hook(text: str) -> str:
    """A hook without graphify's blocks, "" when nothing else is in it."""
    rest = HOOK_BLOCK_RE.sub("", text).strip()
    return "" if rest in ("", "#!/bin/sh", "#!/bin/bash") else rest + "\n"


def hooked_files(repo: Path) -> list[Path]:
    """Hook files with a graphify block, in every place this repo may use.

    Git's own directory counts even when core.hooksPath points elsewhere:
    the hooks come back to life when that setting goes.
    """
    common = Path(git(repo, "rev-parse", "--git-common-dir").stdout.strip())
    found: list[Path] = []
    for hooks in (active_hooks_dir(repo), repo / common / "hooks"):
        for name in HOOK_NAMES:
            path = hooks / name
            if path.is_file() and HOOK_START_RE.search(path.read_text(
                    encoding="utf-8", errors="replace")):
                if path.resolve() not in [p.resolve() for p in found]:
                    found.append(path)
    return found


def trim_exclude(text: str, keep: set[str]) -> str:
    """info/exclude without this skill's entries, except those in `keep`."""
    _, body, _ = split_block(text, BLOCK_START, BLOCK_END)
    kept = "".join(f"{line}\n" for line in body.splitlines() if line in keep)
    return replace_block(text, BLOCK_START, BLOCK_END, kept)


def rewrite(path: Path, text: str) -> None:
    """Write `text`, or delete the file when nothing is left."""
    if text.strip():
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(text)
    else:
        path.unlink()


def read_exact(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as handle:
        return handle.read()


def config_edits(repo: Path) -> list[tuple[Path, str]]:
    """(uncommitted config file, its text without graphify's part)."""
    edits: list[tuple[Path, str]] = []
    for name, start, end in ((IGNORE_FILE, BLOCK_START, BLOCK_END),
                             (REMINDER_FILE, REMINDER_START, REMINDER_END)):
        path = repo / name
        if path.is_file() and not is_tracked(repo, name):
            text = read_exact(path)
            rest = replace_block(text, start, end, "")
            if rest != text:
                edits.append((path, rest))
    attributes = repo / ".gitattributes"
    if attributes.is_file() and not is_tracked(repo, ".gitattributes"):
        text = read_exact(attributes)
        rest = "".join(line for line in text.splitlines(keepends=True)
                       if line.split() != [f"{OUT_DIR}/graph.json",
                                           "merge=graphify"])
        if rest != text:
            edits.append((attributes, rest))
    return edits


def remove_repo(
    repo: Path, cli: str | None, args: argparse.Namespace, report: Report
) -> None:
    """Take graphify out of one repository, or list what that would delete."""
    if is_linked_worktree(repo, report):
        return
    before = git_status(repo)
    submodules = parse_index(git(repo, "ls-files", "-s", "-z").stdout)[1]
    links = [OUT_DIR] if (repo / OUT_DIR).is_symlink() else []
    rels = [rel for rel in [OUT_DIR, *nested_outputs(repo, submodules)]
            if rel not in links and (repo / rel).is_dir()]
    tracked = [rel for rel in rels if is_tracked(repo, rel)]
    hooks = hooked_files(repo)
    foreign = {h: problem for h in hooks
               if (problem := hook_file_problem(repo, h))}
    own_hooks = [h for h in hooks if h not in foreign]
    merge_keys = [key for key in MERGE_KEYS if git(
        repo, "config", "--local", "--get", key).returncode == 0]
    edits = config_edits(repo)
    exclude = git_path(repo, "info/exclude")
    exclude_text = read_exact(exclude) if exclude.is_file() else ""
    entries = [line for line in split_block(
        exclude_text, BLOCK_START, BLOCK_END)[1].splitlines() if line]

    for rel in links:
        report.add("data", f"{rel}: a symbolic link, left alone")
    for rel in rels:
        report.add("data", f"{rel}: {describe_output(repo / rel)}")
        if rel in tracked and not args.untrack:
            report.decisions.append(
                f"{rel}/ is committed. --untrack also removes it from the "
                "index (deletions are staged, not committed)")
    if own_hooks:
        report.add("hooks", "graphify block in "
                   f"{', '.join(h.name for h in own_hooks)}")
    if merge_keys:
        report.add("config", "merge driver in .git/config")
    for path, rest in edits:
        report.add("config", f"{path.name}: " + (
            "graphify's part; your own lines stay" if rest.strip()
            else "whole file"))
    if entries:
        report.add("config", f".git/info/exclude: {', '.join(entries)}")
    if foreign:
        report.add("note", "graphify hooks that are not yours alone stay: "
                   f"{'; '.join(sorted(set(foreign.values())))}. They build "
                   f"the graph again on the next commit, so {OUT_DIR}/ stays "
                   "ignored")
    mentions = [name for name in MENTION_FILES
                if (repo / name).is_file() and is_tracked(repo, name)
                and "graphify" in (repo / name).read_text(
                    encoding="utf-8", errors="replace").lower()]
    if mentions:
        report.add("note", "committed, still mention graphify, not edited: "
                   f"{', '.join(mentions)}")

    found = bool(rels or own_hooks or merge_keys or edits or entries)
    if not args.apply:
        report.verdict = ("remove: everything listed above, except notes"
                          if found else "nothing to remove")
        return
    if report.decisions:
        return
    # Hooks first: a commit in between would build the graph again.
    stripped = [(hook, strip_hook(read_exact(hook))) for hook in own_hooks]
    broken = [str(hook) for hook, rest in stripped if HOOK_START_RE.search(rest)]
    if broken:
        report.fail("hooks", f"{', '.join(broken)}: block without an end "
                    "marker, remove it by hand; nothing was changed")
        return
    for hook, rest in stripped:
        rewrite(hook.resolve(), rest)
    for key in merge_keys:
        git(repo, "config", "--local", "--unset-all", key)
    if tracked:
        result = git(repo, "rm", "-r", "-q", "--cached", "--", *tracked)
        if result.returncode != 0:
            report.fail("data", tail(result))
            return
        before = git_status(repo)
    doomed = [repo / rel for rel in rels]
    count, freed, _ = prune(doomed)
    stuck = [str(p.relative_to(repo)) for p in doomed if p.exists()]
    if stuck:
        report.fail("data", f"could not delete {', '.join(stuck)}")
        return
    for path, rest in edits:
        rewrite(path, rest)
    # An entry has to stay while something can still show up under it.
    keep = {pattern for pattern, name in (
        (f"{OUT_DIR}/", OUT_DIR), (f"/{IGNORE_FILE}", IGNORE_FILE),
        (f"/{REMINDER_FILE}", REMINDER_FILE))
        if os.path.lexists(repo / name)}
    if foreign:
        keep.add(f"{OUT_DIR}/")
        if not is_ignored(repo, f"{OUT_DIR}/graph.json"):
            ensure_excluded(repo, {f"{OUT_DIR}/": f"{OUT_DIR}/graph.json"})
            exclude_text = read_exact(exclude)
    trimmed = trim_exclude(exclude_text, keep)
    if trimmed != exclude_text:
        with exclude.open("w", encoding="utf-8", newline="") as handle:
            handle.write(trimmed)
    report.add("removed", f"{count} {OUT_DIR} directories, freed "
               f"{human_size(freed)}" + ("" if foreign else
                                        "; hooks and local config cleaned"))
    new = sorted(git_status(repo) - before)
    if new:
        report.fail("verify", f"removal left new git changes: {', '.join(new)}")


# -- targets ---------------------------------------------------------------


def workspace_repos(root: Path) -> tuple[list[Path], list[Path]]:
    """(repos with a graphify-out/, repos without) directly under `root`."""
    repos = [p for p in sorted(root.iterdir())
             if p.is_dir() and not p.name.startswith(".")
             and (p / ".git").exists()]
    configured = [p for p in repos if (p / OUT_DIR).is_dir()]
    return configured, [p for p in repos if p not in configured]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Set up or refresh a personal graphify graph.")
    parser.add_argument("paths", nargs="*", metavar="PATH",
                        help="repos, or one fullstack workspace (default: cwd)")
    parser.add_argument("--apply", action="store_true",
                        help="make the changes; without it, only report")
    parser.add_argument("--remove", action="store_true",
                        help="take graphify out of the given repos")
    parser.add_argument("--exclude", action="append", default=[],
                        metavar="PATH",
                        help="keep PATH (relative to the repo root) out")
    parser.add_argument("--include", action="append", default=[],
                        metavar="PATH", help="undo an exclusion")
    parser.add_argument("--accept-size", action="store_true",
                        help="index a large repo in full")
    parser.add_argument("--untrack", action="store_true",
                        help="untrack a committed graphify-out/")
    parser.add_argument("--remove-nested", action="append", default=[],
                        metavar="PATH",
                        help="delete a graphify-out/ found in a subdirectory")
    parser.add_argument("--reminder", action="store_true",
                        help=f"add a graphify note to an ignored {REMINDER_FILE}")
    parser.add_argument("--tools", action="append", default=[],
                        choices=[t.name for t in TOOLS],
                        help="also register this AI tool")
    parser.add_argument("--no-upgrade", action="store_true",
                        help="use the installed CLI version")
    return parser


def resolve_targets(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> tuple[list[Path], list[Path], bool]:
    """(repos to handle, workspace repos without a graph, is a workspace)."""
    paths = [Path(p).expanduser().resolve() for p in args.paths or ["."]]
    for path in paths:
        if not path.is_dir():
            parser.error(f"not a directory: {path}")
    if args.remove and (args.exclude or args.include or args.accept_size
                        or args.remove_nested or args.reminder or args.tools):
        parser.error("--remove goes only with --untrack and --apply")
    if args.remove and not args.paths:
        parser.error("--remove needs the path of each repo")
    one_repo = (args.exclude or args.include or args.accept_size
                or args.untrack or args.remove_nested)
    if any((p / WORKSPACE_FILE).is_file() for p in paths):
        if len(paths) > 1:
            parser.error("pass either one workspace or repos, not both")
        if one_repo or args.remove:
            parser.error("--exclude, --include, --accept-size, --untrack, "
                         "--remove-nested and --remove do not apply to a "
                         "whole workspace; pass repo paths")
        return *workspace_repos(paths[0]), True

    repos: list[Path] = []
    for path in paths:
        root = git(path, "rev-parse", "--show-toplevel").stdout.strip()
        if not root:
            parser.error(f"not a git repository or fullstack workspace: {path}")
        if Path(root).resolve() not in repos:
            repos.append(Path(root).resolve())
    if one_repo and len(repos) > 1:
        parser.error("--exclude, --include, --accept-size, --untrack and "
                     "--remove-nested apply to one repo; pass one path")
    try:
        files, submodules = parse_index(
            git(repos[0], "ls-files", "-s", "-z").stdout)
        for value in (*args.exclude, *args.include):
            resolve_scope_path(repos[0], value, files)
        args.remove_nested = [normalize_rel(v) for v in args.remove_nested]
        if args.remove_nested:
            nested = nested_outputs(repos[0], submodules)
            for value in args.remove_nested:
                if value not in nested or is_tracked(repos[0], value):
                    raise ValueError(
                        f"{value} is not an uncommitted nested {OUT_DIR}/ "
                        "of this repo; use a path from the report")
    except ValueError as exc:
        parser.error(str(exc))
    return repos, [], False


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repos, others, workspace = resolve_targets(parser, args)

    environment = Report("environment")
    if args.remove:  # the CLI and the AI tools are shared, so they stay
        cli = find_cli()
    elif args.apply:
        cli = ensure_cli(environment, upgrade=not args.no_upgrade)
        if cli:
            register_tools(environment, cli, Path.home(), args.tools)
    else:
        cli = assess_environment(environment, Path.home(), args)
    if not args.remove:
        environment.show()
        if cli is None and args.apply:
            return 1

    reports = [environment]
    for repo in repos:
        report = Report(repo.name)
        try:
            (remove_repo if args.remove else setup_repo)(
                repo, cli, args, report)
        except (OSError, UnicodeDecodeError) as exc:
            report.fail("error", str(exc))
        report.show()
        sys.stdout.flush()
        reports.append(report)

    if workspace:
        failed = [r.title for r in reports[1:] if r.failed]
        pending = [r.title for r in reports[1:] if r.decisions]
        print(f"\nWorkspace: {len(repos)} repos with a graph, "
              f"{len(failed)} failed, {len(pending)} need a decision")
        if others:
            print("Without a graph (pass a repo's path to add one):")
            advice = [(*advise_new(len(repo_code(p)), is_active(p)), p.name)
                      for p in others]
            for kind, reason, name in sorted(
                    advice, key=lambda a: ["add", "optional", "skip"].index(a[0])):
                print(f"  {kind:<10} {name}: {reason}")
    if not args.apply:
        print("\nReport only, nothing was changed. --apply makes the changes.")
    if any(r.failed for r in reports):
        return 1
    return 3 if any(r.decisions for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
