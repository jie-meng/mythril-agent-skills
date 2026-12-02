#!/usr/bin/env python3
"""Initialize or update a multi-repo fullstack workspace.

Scans a root directory for git repositories, analyzes their README.md and
AGENTS.md files, and generates workspace-level infrastructure: AGENTS.md,
agent templates, and shared docs directory.

Design: every re-run is a three-way refresh. Each managed unit (an
AGENTS.md section, a Workspace Conventions bullet, a repos-table row, an
agent file, README.md, the docs AGENTS.md) is compared across three
versions — what is on disk, what this script generated last time (the
baseline in `.agents/.fullstack-init-baseline.json`), and what it
generates now. A unit the user never touched takes the new template; a
unit the user edited is kept; a unit both sides changed is kept and the new
template is written to `.agents/init-pending/` for a by-hand merge. The
docs directory content and user directories (scripts/, .agents/skills/)
are created if missing but never overwritten; inside .agents/skills/ the
script only manages the symlinks it mounts for team skills (from the docs
repo) and opted-in repo skills.

The workspace root is NOT a git repo — no .gitignore, no .git. This is
intentional: all major AI agents (Cursor, Claude Code, Copilot, Codex,
Gemini CLI, etc.) respect .gitignore and hide ignored files from their
search/indexing tools. Since the workspace contains independent repos as
subdirectories, a .gitignore that hides them would make their files
invisible to AI agents. The docs directory is the only workspace-managed
git repo.

Uses only Python 3.10+ standard library (zero dependencies).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Bundled copy beside this script — skills never import across skill dirs.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_skills import SKILL_ROOTS, parse_frontmatter  # noqa: E402


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CONFIG_FILENAME = "fullstack.json"
LEGACY_CONFIG_FILENAME = ".fullstack-init.json"

DEFAULT_DOCS_DIR = "central-docs"
COMMIT_TARGET_KEY = "express_commit_target"
# Earlier name of the same setting: read when the new key is absent, and
# replaced by COMMIT_TARGET_KEY on the next run.
LEGACY_COMMIT_TARGET_KEY = "branch_strategy"
COMMIT_TARGETS = ("branch", "trunk")
DEFAULT_COMMIT_TARGET = "branch"

INFRA_DIRS = {
    ".agents",
    "scripts",
    "node_modules",
    "__pycache__",
}

# Agent manifest lives beside the generated agents; subagent discovery
# globs `*.md`, so the dot-file stays invisible to it.
AGENT_MANIFEST_NAME = ".generated-agents.json"
BASELINE_FILENAME = ".fullstack-init-baseline.json"
PENDING_DIRNAME = "init-pending"

# Skills a repo opts into mounting as native workspace skills, as
# `"<repo>/<skill>"` strings. Team skills in the docs repo need no entry.
EXPOSE_REPO_SKILLS_KEY = "expose_repo_skills"
WORKSPACE_SKILLS_DIR = ".agents/skills"
# Names of the repo-skill links this script created, so a link the user made
# into a repo is never mistaken for one of ours and pruned.
SKILL_LINKS_MANIFEST = ".fullstack-init-skill-links.json"
# The index line in AGENTS.md carries only the lead of a description: the
# full text is one `SKILL.md` read away, and every session loads AGENTS.md.
INDEX_DESCRIPTION_CHARS = 160

# Agent names this skill generated in releases that predate the manifest.
# Workspaces created then have the files on disk with no manifest to
# consult, so a rename (reviewer → code-reviewer) needs this list to know
# what it is allowed to prune.
LEGACY_GENERATED_AGENTS = ("planner", "developer", "reviewer", "debugger")


# ---------------------------------------------------------------------------
# Config persistence (fullstack.json is the ONLY persistent state)
# ---------------------------------------------------------------------------

class WorkspaceConfigError(Exception):
    """The workspace config cannot be trusted; the run must stop."""


def _read_config_file(path: Path) -> dict:
    """Parse one config file; raise WorkspaceConfigError when it is unusable.

    A broken `fullstack.json` must stop the run: falling back to defaults
    would silently switch the docs directory, re-classify the real docs
    repo as a code repo, and overwrite the user's config.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        raise WorkspaceConfigError(
            f"{path.name} is not valid JSON ({exc}). Fix or remove it, then "
            "re-run — refusing to fall back to defaults."
        ) from exc
    if not isinstance(data, dict):
        raise WorkspaceConfigError(
            f"{path.name} must hold a JSON object, got {type(data).__name__}."
        )
    return data


def load_config(root: Path) -> dict[str, str]:
    """Load workspace config from fullstack.json (with legacy fallback).

    Raises WorkspaceConfigError when the file exists but cannot be parsed.
    """
    config_path = root / CONFIG_FILENAME
    if config_path.exists():
        return _read_config_file(config_path)
    legacy_path = root / LEGACY_CONFIG_FILENAME
    if legacy_path.exists():
        return _read_config_file(legacy_path)
    return {}


def save_config(root: Path, config: dict[str, str]) -> None:
    """Save workspace config to fullstack.json (removes legacy file if present)."""
    config_path = root / CONFIG_FILENAME
    config_path.write_text(
        json.dumps(config, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    legacy_path = root / LEGACY_CONFIG_FILENAME
    if legacy_path.exists():
        legacy_path.unlink()


def validate_docs_dir_name(name: str) -> str:
    """Return `name` if it is a plain directory name under the root.

    The docs dir is joined onto the workspace root and excluded from repo
    discovery by name, so a path (`a/b`, `../x`, `/abs`) or a dot-name
    would create directories outside the workspace or slip past discovery.
    """
    if (
        not name
        or name in (".", "..")
        or name.startswith(".")
        or "/" in name
        or "\\" in name
        or Path(name).is_absolute()
    ):
        raise WorkspaceConfigError(
            f"Invalid docs directory name {name!r}: use a single plain "
            "directory name such as 'central-docs' (no path separators, "
            "no leading dot)."
        )
    return name


def resolve_docs_dir(root: Path, cli_docs_dir: str | None) -> str:
    """Determine docs dir: CLI arg > saved config > default.

    A CLI name that differs from the saved one is refused while the saved
    directory still exists: re-pointing the config would leave the real
    docs repo behind as a "code repo" and start an empty one.
    """
    config = load_config(root)
    saved = config.get("docs_dir")
    if cli_docs_dir:
        name = validate_docs_dir_name(cli_docs_dir)
        if saved and saved != name and (root / str(saved)).exists():
            raise WorkspaceConfigError(
                f"--docs-dir {name!r} differs from the configured docs "
                f"directory {saved!r}, which still exists. To rename it, move "
                f"the directory and update 'docs_dir' in {CONFIG_FILENAME} by "
                "hand, then re-run without --docs-dir."
            )
        return name
    if saved:
        return validate_docs_dir_name(str(saved))
    return DEFAULT_DOCS_DIR


def resolve_github_repos(root: Path, cli_github: bool | None) -> bool:
    """Determine if repos use GitHub: CLI arg > saved config > False."""
    if cli_github is not None:
        return cli_github
    config = load_config(root)
    return bool(config.get("github_repos", False))


def resolve_express_commit_target(root: Path, cli_target: str | None) -> str:
    """Determine express's recommended commit target: CLI > saved > 'branch'.

    `branch` — express recommends a feature branch and a PR (the default);
    `trunk` — express recommends committing straight to each repo's default
    branch. Express still asks every time, and fullstack-apply always
    branches. The saved value is read from `express_commit_target`, or from
    the legacy `branch_strategy` key when only that exists. A saved value
    outside the two is refused rather than replaced, so a typo never
    silently changes where code is committed.
    """
    if cli_target is not None:
        if cli_target not in COMMIT_TARGETS:
            raise WorkspaceConfigError(
                f"Invalid express commit target {cli_target!r}: "
                "use 'branch' or 'trunk'."
            )
        return cli_target
    config = load_config(root)
    key = COMMIT_TARGET_KEY
    if key not in config and LEGACY_COMMIT_TARGET_KEY in config:
        key = LEGACY_COMMIT_TARGET_KEY
    saved = config.get(key)
    if saved is None:
        return DEFAULT_COMMIT_TARGET
    if saved not in COMMIT_TARGETS:
        raise WorkspaceConfigError(
            f"{key} {saved!r} in {CONFIG_FILENAME} is invalid: use "
            "'branch' or 'trunk' (or pass --express-commit-target)."
        )
    return str(saved)


# ---------------------------------------------------------------------------
# Repo discovery and analysis
# ---------------------------------------------------------------------------

def is_git_repo(path: Path) -> bool:
    """Check if a directory is a git repository."""
    return (path / ".git").exists()


def discover_repos(root: Path, docs_dir: str) -> list[Path]:
    """Find all immediate subdirectory git repos under root."""
    exclude = INFRA_DIRS | {docs_dir}
    repos = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name.startswith("."):
            continue
        if entry.name in exclude:
            continue
        if is_git_repo(entry):
            repos.append(entry)
    return repos


def detect_tech_stack(repo_path: Path) -> str:
    """Detect primary tech stack from common config files."""
    indicators: list[tuple[str, str]] = [
        ("package.json", "JavaScript/TypeScript"),
        ("tsconfig.json", "TypeScript"),
        ("Podfile", "iOS (Swift/ObjC)"),
        ("build.gradle", "Android (Kotlin/Java)"),
        ("build.gradle.kts", "Android (Kotlin)"),
        ("requirements.txt", "Python"),
        ("pyproject.toml", "Python"),
        ("Cargo.toml", "Rust"),
        ("go.mod", "Go"),
        ("pom.xml", "Java"),
        ("Gemfile", "Ruby"),
        ("composer.json", "PHP"),
        ("pubspec.yaml", "Flutter/Dart"),
        ("*.csproj", "C# / .NET"),
        ("CMakeLists.txt", "C/C++"),
    ]
    found = []
    for filename, tech in indicators:
        if "*" in filename:
            if list(repo_path.glob(filename)):
                found.append(tech)
        elif (repo_path / filename).exists():
            found.append(tech)
    return ", ".join(found[:3]) if found else "—"


def extract_repo_description(repo_path: Path) -> str:
    """Extract a one-line description from README.md or AGENTS.md."""
    for filename in ("README.md", "AGENTS.md"):
        filepath = repo_path / filename
        if not filepath.exists():
            continue
        text = filepath.read_text(encoding="utf-8", errors="replace")
        desc = _extract_first_description(text)
        if desc:
            return desc
    return "—"


def _extract_first_description(text: str) -> str:
    """Extract the first meaningful paragraph after the H1 heading."""
    lines = text.split("\n")
    past_h1 = False
    for line in lines:
        stripped = line.strip()
        if not past_h1:
            if stripped.startswith("# "):
                past_h1 = True
            continue
        if not stripped:
            continue
        if stripped.startswith("#"):
            break
        if stripped.startswith(("![", "<", "```", "|", "---", "- ", "* ")):
            continue
        desc = stripped.rstrip(".")
        if len(desc) > 120:
            desc = desc[:117] + "..."
        return desc
    return ""


def detect_repo_role(repo_path: Path) -> str:
    """Infer the repo's role/platform from its name and contents."""
    name = repo_path.name.lower()
    role_keywords: list[tuple[list[str], str]] = [
        (["web", "frontend", "fe", "webapp", "dashboard", "portal"], "Web Frontend"),
        (["api", "backend", "server", "service", "gateway"], "Backend / API"),
        (["ios", "apple"], "iOS"),
        (["android"], "Android"),
        (["mobile", "app"], "Mobile"),
        (["infra", "devops", "deploy", "k8s", "terraform", "helm"], "Infrastructure"),
        (["shared", "common", "lib", "sdk", "core", "pkg", "packages"], "Shared Library"),
        (["docs", "doc", "documentation", "wiki"], "Documentation"),
        (["design", "figma", "sketch"], "Design"),
        (["data", "ml", "ai", "model", "pipeline"], "Data / ML"),
        (["test", "e2e", "qa", "integration-test"], "Testing"),
        (["config", "env", "setup"], "Configuration"),
    ]
    for keywords, role in role_keywords:
        for kw in keywords:
            if kw in name:
                return role
    return "—"


def analyze_repo(repo_path: Path) -> dict[str, str]:
    """Analyze a single repo and return its metadata."""
    return {
        "name": repo_path.name,
        "description": extract_repo_description(repo_path),
        "tech_stack": detect_tech_stack(repo_path),
        "role": detect_repo_role(repo_path),
    }


# ---------------------------------------------------------------------------
# Content generation (all pure functions — no side effects)
# ---------------------------------------------------------------------------

def build_repos_table(repos: list[dict[str, str]]) -> str:
    """Build a Markdown table from repo metadata."""
    lines = [
        "| # | Repository | Role | Tech Stack | Description |",
        "|---|-----------|------|-----------|-------------|",
    ]
    for i, repo in enumerate(repos, 1):
        lines.append(
            f"| {i} | [{repo['name']}](./{repo['name']}/) "
            f"| {repo['role']} "
            f"| {repo['tech_stack']} "
            f"| {repo['description']} |"
        )
    return "\n".join(lines)


def resolve_skill_script(
    skill: str, script: str, home: Path | None = None
) -> str:
    """Return a `~`-relative path to an installed skill script, or "".

    The generated AGENTS.md orders agents to run the gate themselves,
    without being asked — so a script path that does not exist on this
    machine makes the mandate decorative. Skills install per tool
    (`~/.claude/skills/…`), in the cross-tool shared directory
    (`~/.agents/skills/…`), and in nested config dirs
    (`~/.config/opencode/skills/…`), so the location is not knowable from
    the template and has to be probed where it is written.
    """
    root = home or Path.home()
    for pattern in (".agents/skills", ".claude/skills", "*/skills", "*/*/skills"):
        for candidate in sorted(root.glob(f"{pattern}/{skill}/scripts/{script}")):
            if candidate.is_file():
                return f"~/{candidate.relative_to(root)}"
    return ""


def skill_command(
    skill: str, script: str, args: str, home: Path | None = None
) -> tuple[str, str]:
    """Return (command, caveat) for a script the reader must be able to run."""
    resolved = resolve_skill_script(skill, script, home)
    if resolved:
        return f"python3 {resolved} {args}".strip(), ""
    placeholder = f"~/.<agent>/skills/{skill}/scripts/{script}"
    return (
        f"python3 {placeholder} {args}".strip(),
        "`<agent>` is unresolved — no skill install was found on this "
        "machine. Install the skills, then re-run fullstack-init to write "
        "the real path.",
    )


# The whole command is the placeholder, argument included: `graphify_check.py`
# takes exactly one path, so replacing only the script part would leave the
# old argument standing and produce a call the script rejects with exit 2.
LEGACY_GRAPHIFY_PLACEHOLDER = "python3 SKILL_PATH/scripts/graphify_check.py <repo-path>"
# Workspaces migrated by that first version carry the doubled argument; the
# repair is a pure typo fix, so it runs even where no install resolves.
DOUBLED_GRAPHIFY_ARGS = "graphify_check.py <repo-path> <repo-path>"
CLEAN_GRAPHIFY_ARGS = "graphify_check.py <repo-path>"


def upgrade_legacy_skill_commands(text: str, home: Path | None = None) -> str:
    """Replace the legacy `SKILL_PATH` placeholder with the installed path.

    Workspaces initialized before the command was resolved carry
    `python3 SKILL_PATH/scripts/graphify_check.py <repo-path>`, which cannot
    run from the workspace root: there is no skill directory there to
    substitute for `SKILL_PATH`. Re-init rewrites that literal to the path
    probed on this machine, and repairs the doubled argument an earlier
    version of this migration left behind. When no install is found the
    placeholder is left untouched rather than replaced with a second
    placeholder.
    """
    text = text.replace(DOUBLED_GRAPHIFY_ARGS, CLEAN_GRAPHIFY_ARGS)
    command, caveat = skill_command(
        "fullstack-init", "graphify_check.py", "<repo-path>", home
    )
    if caveat:
        return text
    return text.replace(LEGACY_GRAPHIFY_PLACEHOLDER, command)


DOCS_LOCKSTEP_BULLET = (
    "- **Docs-Code Lockstep**: these documents record why the code looks the\n"
    "  way it does, and they move with it. The rule — owner lookup\n"
    "  (`plan_lint.py --find <path-or-symbol>`), which documents a change must\n"
    "  update, and when a small change runs as an express item (one record.md) —\n"
    "  lives in one place: the workspace root `AGENTS.md` →\n"
    "  *Docs-Code Lockstep (MANDATORY)*."
)


def inject_docs_lockstep(text: str) -> str:
    """Add the Docs-Code Lockstep bullet to a docs AGENTS.md that lacks it.

    The docs directory's AGENTS.md is create-only because users customize
    it — which also means a workspace initialized before this rule has no
    pointer to it, and that pointer is the entrance for a reader who came
    from the documents rather than from the code. Only the missing bullet
    is inserted, so hand-written content survives the re-run.
    """
    if "Docs-Code Lockstep" in text:
        return text
    lines = text.splitlines()
    try:
        start = next(
            index
            for index, line in enumerate(lines)
            if line.strip() in ("## Conventions", "## 约定")
        )
    except StopIteration:
        return text.rstrip("\n") + "\n\n## Conventions\n\n" + DOCS_LOCKSTEP_BULLET + "\n"

    last_bullet = None
    for index in range(start + 1, len(lines)):
        if lines[index].startswith("## "):
            break
        if lines[index].startswith("- "):
            last_bullet = index
    if last_bullet is None:
        return text.rstrip("\n") + "\n\n" + DOCS_LOCKSTEP_BULLET + "\n"

    end = last_bullet
    for index in range(last_bullet + 1, len(lines)):
        if lines[index].startswith(("  ", "\t")) and lines[index].strip():
            end = index
        elif lines[index].strip() and not lines[index].startswith("## "):
            break
        else:
            break
    return "\n".join(lines[: end + 1] + [DOCS_LOCKSTEP_BULLET] + lines[end + 1 :]) + (
        "\n" if text.endswith("\n") else ""
    )


def generate_agents_md(
    project_name: str,
    repos_table: str,
    docs_dir: str,
    home: Path | None = None,
    repo_skill_index: str = "",
) -> str:
    """Generate the workspace-level AGENTS.md (always from scratch).

    `repo_skill_index` is the output of `build_repo_skill_index`: the repo
    skills found on this run, listed under the Repo Skills bullet so an
    agent sees them without running the index command first.
    """
    plan_lint_cmd, plan_lint_caveat = skill_command(
        "fullstack-propose", "plan_lint.py", "--find <path-or-symbol>", home
    )
    gate_cmd, _ = skill_command(
        "fullstack-propose", "plan_lint.py", "<work-dir>", home
    )
    record_gate_cmd, record_gate_caveat = skill_command(
        "fullstack-express", "record_lint.py", "<work-dir>", home
    )
    mermaid_cmd, _ = skill_command(
        "fullstack-propose", "mermaid_lint.py", "path/to/file.md", home
    )
    repo_skills_cmd, repo_skills_caveat = skill_command(
        "fullstack-init", "repo_skills.py", "<repo>", home
    )
    graphify_cmd, _ = skill_command(
        "fullstack-init", "graphify_check.py", "<repo-path>", home
    )
    # Built outside the template: Python < 3.12 rejects a backslash anywhere
    # inside an f-string's expression part, nested literals included.
    repo_skills_note = f"  {repo_skills_caveat}\n" if repo_skills_caveat else ""
    if repo_skill_index:
        repo_skill_listing = (
            "\n  Repo skills found at the last `fullstack-init` run (the "
            "command\n  above is always current — a repo may have added one "
            f"since):\n\n{repo_skill_index}\n"
        )
    else:
        repo_skill_listing = (
            "\n  No repo shipped a skill at the last `fullstack-init` run; the\n"
            "  command above is always current.\n"
        )
    plan_lint_note = f"\n   {plan_lint_caveat}\n" if plan_lint_caveat else ""
    record_gate_note = f"\n   {record_gate_caveat}\n" if record_gate_caveat else ""
    return f"""\
# {project_name}

## Project Overview

This is a multi-repo fullstack workspace. Every subdirectory — including
`{docs_dir}/` — is an independent git repository with its own version control.

## Repositories

{repos_table}

## Workspace Conventions

- **Cross-repo changes**: When making changes that span multiple repos,
  commit and test each repo independently.
- **Shared documentation**: Cross-cutting docs live in `{docs_dir}/`
  (its own git repo — NOT managed by the workspace git).
- **Scripts**: Workspace-level automation lives in `scripts/`.
- **Agent delegation**: Workspace-level agents live in `.agents/agents/`.
  When working inside a specific repo that has its own `.agents/agents/`,
  prefer using the repo-level agents for that repo's code.
- **Repo Skills**: a repo's private skills live in `<repo>/.agents/skills/`
  and are invisible to the agent's skill tool from the workspace root.
  Before starting work in a repo (editing code or answering a domain
  question), run the index command below and read the `SKILL.md` of each
  skill whose description matches the task:

  ```bash
  {repo_skills_cmd}
  ```

  Treat a matching skill as binding instructions and run its commands
  from the repo root. Do not bulk-load non-matching skills. Name the repo
  the way the user said it: the script resolves a bare directory name
  against this workspace first and a sibling workspace next, so ask for a
  path only when it answers `AMBIGUOUS_REPO`.
{repo_skills_note}{repo_skill_listing}
- **Team Skills**: cross-repo skills shared with the team live in
  `{docs_dir}/.agents/skills/<name>/`, versioned with the docs repo.
  `fullstack-init` mounts each one into `.agents/skills/` as a relative
  symlink (and links `.claude/skills` there), so they load as native
  skills from the workspace root and run from it. Put a new team-wide
  skill there, not in `.agents/skills/` — a real directory there is local
  to this machine and shadows a team skill of the same name. A skill
  added to the docs repo after the last run needs a re-run of
  `fullstack-init` to be mounted. A repo skill that is safe to run from
  the workspace root can be mounted the same way: list
  `"<repo>/<skill>"` under `expose_repo_skills` in `fullstack.json`.
- **Knowledge Graph (graphify)**: Some repos may have a `graphify-out/`
  directory generated by the `graphify` skill — a knowledge graph of the
  codebase for fast, accurate information retrieval and cross-file
  relationship analysis.
  - **Check for graphify-out/**: Run
    `{graphify_cmd}` to check
    whether a repo has a knowledge graph. This script uses a direct
    filesystem check that is immune to `.gitignore` filtering — do NOT
    use Glob or other file-search tools that may silently skip ignored
    paths.
  - **Query first** — When `graphify-out/` exists, `cd` into the repo's
    root directory and use `graphify query "<question>"` to retrieve
    information from the knowledge graph BEFORE reading source files
    directly.
  - **Update after changes** — After modifying files in a repo that has
    `graphify-out/`, `cd` into that repo and run `graphify update` to
    keep the graph in sync.

## Work Tracking

When starting any cross-repo work, create a work directory under
`{docs_dir}/changes/` in the appropriate category:

| Category | Directory | Branch prefix | Use for |
|----------|-----------|--------------|---------|
| Feature | `{docs_dir}/changes/feat/<name>/` | `feat/` | New features, capabilities |
| Refactor | `{docs_dir}/changes/refactor/<name>/` | `refactor/` | Code restructuring, tech debt |
| Fix | `{docs_dir}/changes/fix/<name>/` | `fix/` | Bug fixes, issue resolution |

Completed work items are archived by moving them under
`{docs_dir}/changes/archive/YYYY-MM-DD-<type>-<name>/`.

Each work directory contains:

```
<category>/<work-name>/
├── analysis.md        # Technical analysis (architecture, root cause, design options)
├── plan.md            # Plan: repos, tasks, Success Criteria, Code Map
├── progress.md        # Dated change log (status, completed steps, blockers)
└── review.md          # Review findings, Evidence table, verdict
```

A light change with no contract change — in one repo or several — runs as
an **express** item (`fullstack-express`)
instead: the same directory holds a single `record.md` — requirements,
approach with a diagram, Success Criteria, Code Map, verification, and the
user's acceptance.

Work directories are **never deleted** — they serve as project history.
Archived work lives under `{docs_dir}/changes/archive/`. The
`{docs_dir}/` repo does NOT use feature branches — all work tracking
docs are committed directly to its main branch.

Problems observed but not yet ready to become work items are recorded
first under `{docs_dir}/issues/` (sibling of `changes/`) via the
`fullstack-issue-create` skill: each issue is a `YYYY-MM-DD-<name>/`
directory (date = the record day) holding a `README.md` plus raw
evidence in `log/`. Closing is a move into `{docs_dir}/issues/archive/`
with the name unchanged — directory location is the state, and nothing
under `issues/` is ever deleted. Issues are closed by the
`fullstack-issue-archive` skill — including a problem that was fixed
directly without a work item — and only after the fix is verified or
the user explicitly accepts an unresolved close.

## Docs-Code Lockstep (MANDATORY)

A work item's four documents under `{docs_dir}/changes/` record *why* its
code looks the way it does; an edit that leaves them behind makes the next
reader implement against a spec that is no longer true. Before editing code
in this workspace — whether or not the fullstack skills are invoked — decide
which path the change takes.

1. **Find the owner.** A file or symbol belongs to the work item whose
   `## Code Map` lists it:

   ```bash
   {plan_lint_cmd}
   ```
{plan_lint_note}
   Only `CODEMAP:` lines are ownership, and only under an active
   `changes/<type>/` directory; `SUBSTRING:` and `MENTION:` lines are
   candidates to confirm. `STATUS=OWNER` exits 0, `CANDIDATE` / `NONE`
   exit 1, and 2 means no docs directory (run it from the workspace root).
2. **Pick the path.**

   | Situation | Path |
   |---|---|
   | An active work item owns the code — a planned one (its directory holds `plan.md`) | Follow-up on that item (`fullstack-apply`): update the documents the change invalidates (table below) and record a code-review round with a one-line `**文档同步**` / `**Document Sync**` attestation |
   | An active express item owns the code (its directory holds only `record.md`) | Follow-up on that item (`fullstack-express`): one independent code review, then update `record.md` in the same pass (below) |
   | No active owner (none, or only an archived one) and the change qualifies for **express** — a bug whose root cause is established with evidence, or a specified small feature or refactor; in one repo or several; no cross-repo contract, persisted data / schema, or external API change; light enough for one review of the whole diff | Express (`fullstack-express`): one `record.md` under `changes/<type>/<name>/` — requirements, approach with a diagram, criteria, Code Map, verification; by default the plan half of `record.md` is shown for review (its file path) before any code — the user may choose to go straight through; open decisions always stop and ask; a regression test where the repo has tests, one independent code review; archived by `fullstack-archive` once the user accepts. The user may choose a traceless fix instead (record recommended): no work item, the commit message carries what changed, why, and how it was verified |
   | Anything else | Ask whether to open a work item (`fullstack-propose`); never edit silently because "no doc applies". An archived item is never reopened — new work on its scope is a new item |

3. **Keep an active item's documents in step**, in the same pass as the
   code:

   | What the change did | Must change |
   |---|---|
   | any code edit | `progress.md` — new dated entry |
   | moved a responsibility, changed a call order, added or removed a component, altered a frozen contract | `analysis.md` — rewrite the affected section and its diagram; never append a note that contradicts the body |
   | touched behavior a Success Criterion covers | `plan.md` criterion + its `review.md` Evidence row |
   | touched a file the Code Map does not list | `plan.md` Code Map row |
   | was reviewed or verified | `review.md` — a compact round: findings, verdict, Document Sync line |

   An express item keeps all of this in its one `record.md`: a dated Change
   Log entry, the new review round and Verification rows, Code Map rows for
   new files, and the Approach and diagram rewritten when they stop being
   true.

4. **Gate an active item before committing** — it must report
   `STATUS=PASS`:

   ```bash
   {gate_cmd}
   ```

   An express item gates on its record instead:

   ```bash
   {record_gate_cmd}
   ```
{record_gate_note}
   Errors are broken chains (a criterion with no Evidence row, a missing
   Code Map, a dangling task id); warnings (a missing attestation, a stale
   summary) should be fixed but do not block.

## Branch Naming Convention

When implementing work items, create branches in each affected repo:

| Category | Without Jira | With Jira |
|----------|-------------|-----------|
| Feature | `feat/Import-Export` | `feat/XYZ-706/Import-Export` |
| Refactor | `refactor/Refine-Models` | `refactor/XYZ-707/Refine-Models` |
| Fix | `fix/iPad-Ble-Not-Working` | `fix/XYZ-708/iPad-Ble-Not-Working` |

Branch names use Title-Case-With-Hyphens for the descriptive part.

## Documentation Diagrams (Mermaid Compatibility)

When writing Mermaid diagrams in any Markdown file inside this workspace
(`AGENTS.md`, `README.md`, `plan.md`, `progress.md`, `analysis.md`,
`findings.md`, `verdict.md`, `review.md`, etc.), target **Mermaid 10.2.3**
compatibility. Many platforms used to render these docs (older GitHub
Enterprise, Confluence, Notion exports, internal wikis, IDE preview
plugins) ship Mermaid 10.2.3 or earlier. Newer syntax causes
`Syntax error in text` rendering failures that block readers.

### Allowed (safe in Mermaid 10.2.3)

- `flowchart` / `graph` (`TD`, `LR`, `BT`, `RL`) with the basic node
  shapes only: `[rect]`, `(round)`, `((circle))`, `{{diamond}}`,
  `[/parallel/]`, `[\\parallel\\]`, `[(database)]`, `[[subroutine]]`,
  `>flag]`, `{{{{hexagon}}}}`
- Standard arrows: `-->`, `---`, `-.->`, `==>`, `--text-->`,
  `-. text .->`, `== text ==>`
- `subgraph Name ... end` (no `direction` override inside)
- `sequenceDiagram` with `participant`, `->>`, `-->>`, `Note over`,
  `loop`, `alt`/`else`, `opt`, `par`/`and`, `rect`, `activate`/`deactivate`
- `classDiagram` with classes, members, `<|--`, `*--`, `o--`, `-->`, `..>`
- `stateDiagram-v2` with states, transitions, `[*]`, `note right of`
- `erDiagram` with basic entity-relationship syntax
- `gantt` with sections, tasks, `dateFormat`, `axisFormat`
- `pie`, `journey`, `gitGraph`
- `%%{{init: {{...}}}}%%` directive with stable themes
  (`default`, `dark`, `forest`, `neutral`)

### Avoid (introduced after 10.2.3 — will fail to render)

- Beta diagram types: `block-beta`, `quadrantChart`, `xychart-beta`,
  `sankey-beta`, `packet-beta`, `architecture-beta`, `treemap`,
  `radar`, `kanban`
- New node-shape syntax: `A@{{ shape: ... }}` (introduced in 11.x)
- Extended flowchart shapes: `tag`, `stadium`, `lean-r`, `trap-b`,
  `cyl`, `f-circ`, `framed`, `fork`, `notch-rect`
- Mermaid icon shapes: `fa:`, `mdi:`, `logos:`
- ELK renderer config (`flowchart-elk`)
- Sequence diagram `box ... end` grouping, `actor X as Y @{{...}}`
- `classDiagram` namespaces, `note for <class>`, generic `~T~` on members
- `gantt` `tickInterval`, `weekday`
- `mindmap` advanced features (it exists in 10.2 but with limited shape
  support — keep nodes plain text only)

### Safety rules

- If you are unsure whether a feature is supported, prefer a simpler
  diagram, a Markdown table, or ASCII art over an experimental Mermaid
  feature.
- **Quote labels with special characters — applies to ALL label
  positions, not just node labels.** The most common failure observed
  in the wild is an UNQUOTED edge label that contains `(`, `[`, or
  `{{`. Always wrap such labels in double quotes:

  | Position | Bad (FAILS to parse) | Good |
  |----------|---------------------|------|
  | Node label | `A[Step 1: parse (AST)]` | `A["Step 1: parse (AST)"]` |
  | Edge label | `A -->\\|hello (world)\\| B` | `A -->\\|"hello (world)"\\| B` |
  | Edge label | `A -->\\|key[0]\\| B` | `A -->\\|"key[0]"\\| B` |
  | Subgraph title | `subgraph My (Group)` | `subgraph "My (Group)"` |

- The characters that REQUIRE quoting in **edge labels** in 10.2.3 are:
  `(`, `)`, `[`, `]`, `{{`, `}}`. Other characters (`/`, `+`, `:`, `#`,
  `&`, `<br/>`, Chinese, commas) work unquoted.
- The characters that REQUIRE quoting in **node labels** are: `()`,
  `[]`, `{{}}`, `:`, `|`, `#`, `&`, `"`, `<` (other than `<br/>`).
- **Subgraph titles** that contain `(` or `)` MUST be quoted. Brackets
  in subgraph titles are interpreted as the shape syntax — avoid that
  combination unless intended.
- **Sequence diagram participant aliases, message text, and `Note`
  text** are LENIENT — parens, brackets, slashes, `<br/>`, Chinese
  all work unquoted. No quoting needed there.
- Multi-line labels — use `<br/>` (line breaks via `\\n` are NOT
  supported in 10.2.3). When a label has BOTH `<br/>` and `()`,
  wrapping in quotes covers both.
- Do NOT use HTML entities like `&amp;`, `&lt;` inside labels — escape
  by quoting the label instead.
- One diagram, one purpose. Splitting into multiple smaller diagrams is
  more compatible than a single complex one.

### Validate before declaring a doc done

Run the bundled `mermaid_lint.py` script (shipped with the
`fullstack-propose`, `fullstack-apply`, and `user-journey` skills — same
file in each) on any Markdown file containing Mermaid blocks BEFORE
declaring the document done. It is a static linter that catches the
common 10.2.3 incompatibilities (unquoted edge labels, unquoted
subgraph titles, `@{{ shape: ... }}` syntax, beta diagram types,
literal `\\n` in labels, bare `<br>`) without requiring a JS
toolchain. The `fullstack-propose` / `fullstack-apply` skills run it
automatically after writing `analysis.md` / `plan.md`; for any other
Markdown file you author by hand, invoke it manually:

```bash
{mermaid_cmd}
```

`STATUS=PASS` means safe to ship. `STATUS=FAIL` means the file will
render as `Syntax error in text` (or as visible garbage like
`xxx-api\\n(Domain API)`) on Mermaid 10.2.3 — fix every `ERROR:`
line and re-run before committing. Full rules live in
`MERMAID-RULES.md` bundled with each of the three skills above.

## Directory Structure

```
{project_name}/
├── AGENTS.md          # This file (regenerated by fullstack-init)
├── README.md          # Human-readable project overview (regenerated)
├── fullstack.json     # Workspace config — the only persistent state
├── .agents/
│   ├── agents/        # Workspace-level sub-agents (regenerated)
│   │   ├── planner.md
│   │   ├── plan-reviewer.md
│   │   ├── developer.md
│   │   ├── code-reviewer.md
│   │   └── debugger.md
│   └── skills/        # Local skills (preserved) + team skill symlinks
├── .claude/skills -> ../.agents/skills
├── scripts/           # Workspace-level automation scripts (preserved)
├── {docs_dir + "/":<23s}# Shared docs (independent git repo, preserved)
│   ├── AGENTS.md
│   ├── .agents/skills/ # Team skills, mounted into .agents/skills/
│   ├── changes/
│   │   ├── feat/
│   │   ├── refactor/
│   │   ├── fix/
│   │   └── archive/
│   ├── issues/
│   │   └── archive/
├── web/               # ← Independent git repo (example)
├── api/               # ← Independent git repo (example)
└── ios/               # ← Independent git repo (example)
```
"""


def parse_agents_md_sections(content: str) -> tuple[str, list[tuple[str, str]]]:
    """Parse AGENTS.md into (h1_line, [(section_title, section_body), ...]).

    section_title is the full "## Title" line.
    section_body includes the title line and all content until the next H2.
    """
    lines = content.split("\n")
    h1_line = ""
    sections: list[tuple[str, str]] = []
    current_title = ""
    current_body: list[str] = []

    in_fence = False
    for line in lines:
        stripped = line.strip()
        # A heading inside a fenced block is example text (a document
        # template quoted in AGENTS.md), not a section of this file.
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
        if in_fence or stripped.startswith(("```", "~~~")):
            if current_title:
                current_body.append(line)
            continue
        if stripped.startswith("# ") and not current_title:
            h1_line = line
            continue
        if stripped.startswith("## "):
            if current_title:
                sections.append((current_title, "\n".join(current_body)))
            current_title = line
            current_body = [line]
        elif current_title:
            current_body.append(line)

    if current_title:
        sections.append((current_title, "\n".join(current_body)))

    return h1_line, sections


# Convention bullets whose text belongs to the skill, not the workspace.
# They carry machine-resolved commands and get revised as the skill
# evolves, so a merged copy would keep a stale rule alive across re-runs —
# the same failure `merge_agents_md` replaces whole shipped sections for.
# Every other bullet stays user territory: kept as written, refreshed only
# by hand, because a workspace owner may legitimately reword them.
SHIPPED_CONVENTION_BULLETS = frozenset(
    {"Repo Skills", "Team Skills", "Knowledge Graph (graphify)"}
)


def _bullet_title(line: str) -> str:
    """Return a top-level bullet's bold title without asterisks, or "".

    The title text runs from index 4 — past the opening `- **` — to the
    closing `**`. A one-character title (`- **A**:`) has its closing pair at
    index 5, so the open scan starts at 4 and never finds the opener.
    """
    stripped = line.strip()
    if not stripped.startswith("- **"):
        return ""
    end = stripped.find("**", 4)
    return stripped[4:end].strip() if end > 4 else ""


def _convention_blocks(section: str) -> list[tuple[str, int, int]]:
    """Return `(title, start_line, end_line)` per top-level bullet.

    A block runs from a `- ` line at column zero up to the next one, so
    indented sub-bullets and indented code fences belong to their parent —
    which is what makes a whole-bullet replacement possible. The old
    splitter tested the *stripped* line and therefore cut sub-bullets into
    separate blocks. A fenced block at column zero cannot start a bullet:
    lines inside it are ignored while tracking the fence.
    """
    lines = section.split("\n")
    starts: list[int] = []
    in_fence = False
    for index, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and line.startswith("- "):
            starts.append(index)

    blocks: list[tuple[str, int, int]] = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        blocks.append((_bullet_title(lines[start]), start, end))
    return blocks


def three_way(
    existing: str | None, baseline: str | None, generated: str
) -> tuple[str, str]:
    """Decide one managed unit's text from its three versions.

    `existing` is what is on disk (None when absent), `baseline` what this
    script generated last time (None when unknown), `generated` what it
    generates now. Returns `(text, outcome)`:

    - `created`   — nothing on disk; take the template
    - `unchanged` — disk already matches the template
    - `updated`   — the user never touched it; take the new template
    - `kept`      — the user edited it and the template did not move; keep it
    - `conflict`  — both moved, or there is no baseline to tell; keep the
      user's text and let the caller surface the new template

    Comparison ignores surrounding whitespace, because sections are
    re-joined with normalized blank lines.
    """
    if existing is None:
        return generated, "created"
    if existing.strip() == generated.strip():
        return existing, "unchanged"
    if baseline is not None and existing.strip() == baseline.strip():
        return generated, "updated"
    if baseline is not None and generated.strip() == baseline.strip():
        return existing, "kept"
    return existing, "conflict"


def _merge_conventions_report(
    existing_section: str, generated_section: str, baseline_section: str | None
) -> tuple[str, list[str], list[str]]:
    """Merge Workspace Conventions bullet by bullet.

    Returns `(section, conflicts, review)`: `conflicts` are bullets both the
    user and the template changed; `review` are bullets that differ from the
    template when there is no baseline to tell who changed them.

    - Shipped bullets (`SHIPPED_CONVENTION_BULLETS`) are replaced in place —
      their commands and rules move with the skill.
    - Other bullets present on both sides go through `three_way` against the
      baseline bullet of the same title: untouched ones take the new
      template, edited ones are kept, and both-changed ones are kept and
      reported as conflicts.
    - Generated bullets the workspace lacks are appended — unless the
      baseline shows the template already offered them, which means the
      user deleted them on purpose.
    - Bullets only the workspace has are user territory and stay as written.

    When nothing changes the section is returned byte-for-byte unchanged, so
    a no-op re-init leaves the file alone.
    """
    lines = existing_section.split("\n")
    blocks = _convention_blocks(existing_section)
    generated_lines = generated_section.split("\n")
    generated_blocks = [
        (title, generated_lines[start:end])
        for title, start, end in _convention_blocks(generated_section)
    ]
    baseline_blocks: dict[str, str] = {}
    if baseline_section is not None:
        baseline_lines = baseline_section.split("\n")
        baseline_blocks = {
            title: "\n".join(baseline_lines[start:end])
            for title, start, end in _convention_blocks(baseline_section)
            if title
        }

    existing_text = {
        title: "\n".join(lines[start:end]) for title, start, end in blocks if title
    }
    replacements: dict[str, list[str]] = {}
    appends: list[list[str]] = []
    conflicts: list[str] = []
    review: list[str] = []
    for title, body in generated_blocks:
        if not title:
            continue
        if title not in existing_text:
            if baseline_section is not None and title in baseline_blocks:
                continue
            appends.append(body)
            continue
        if title in SHIPPED_CONVENTION_BULLETS:
            replacements[title] = body
            continue
        _, outcome = three_way(
            existing_text[title], baseline_blocks.get(title), "\n".join(body)
        )
        if outcome == "updated":
            replacements[title] = body
        elif outcome == "conflict":
            target = conflicts if baseline_section is not None else review
            target.append(f"Workspace Conventions → {title}")

    if not replacements and not appends:
        return existing_section, conflicts, review

    out: list[str] = []
    cursor = 0
    for title, start, end in blocks:
        out.extend(lines[cursor:start])
        original = lines[start:end]
        if title in replacements:
            stripped_original = list(original)
            trailing_blanks = 0
            while stripped_original and not stripped_original[-1].strip():
                stripped_original.pop()
                trailing_blanks += 1
            replacement = list(replacements[title])
            while replacement and not replacement[-1].strip():
                replacement.pop()
            out.extend(replacement)
            out.extend([""] * trailing_blanks)
        else:
            out.extend(original)
        cursor = end
    out.extend(lines[cursor:])

    for body in appends:
        while out and not out[-1].strip():
            out.pop()
        stripped_body = list(body)
        while stripped_body and not stripped_body[-1].strip():
            stripped_body.pop()
        out.append("")
        out.extend(stripped_body)

    return "\n".join(out), conflicts, review


def _merge_conventions(
    existing_section: str,
    generated_section: str,
    baseline_section: str | None = None,
) -> str:
    """Merge Workspace Conventions; see `_merge_conventions_report`."""
    merged, _, _ = _merge_conventions_report(
        existing_section, generated_section, baseline_section
    )
    return merged


REPO_ROW_RE = re.compile(r"^\|\s*\d+\s*\|\s*\[([^\]]+)\]\(")
REPO_ROW_NUMBER_RE = re.compile(r"^\|\s*\d+\s*\|")


def _repo_rows(section: str | None) -> dict[str, str]:
    """Return `{repo name: row}` for the repos table in a section."""
    rows: dict[str, str] = {}
    for line in (section or "").split("\n"):
        match = REPO_ROW_RE.match(line.strip())
        if match:
            rows[match.group(1)] = line.strip()
    return rows


def _row_cells(row: str) -> str:
    """A row without its `#` cell, so renumbering is not an edit."""
    return REPO_ROW_NUMBER_RE.sub("", row, count=1).strip()


def _merge_repositories(
    existing_section: str, generated_section: str, baseline_section: str | None
) -> tuple[str, list[str]]:
    """Merge the Repositories section row by row; return (section, kept repos).

    Rows follow the generated set — a new repo gets a row, a removed repo
    loses it — and are renumbered in generated order. A row the user edited
    (it differs from the baseline row, or there is no baseline row to compare
    with) keeps the user's cells; an untouched row takes the freshly detected
    role, tech stack, and description. Text around the table — notes above or
    below it — is kept as written.
    """
    existing_rows = _repo_rows(existing_section)
    baseline_rows = _repo_rows(baseline_section)
    generated_lines = generated_section.split("\n")

    header: list[str] = []
    rows: list[str] = []
    kept: list[str] = []
    for line in generated_lines:
        stripped = line.strip()
        match = REPO_ROW_RE.match(stripped)
        if not match:
            if stripped.startswith("|"):
                header.append(stripped)
            continue
        name = match.group(1)
        row = stripped
        old = existing_rows.get(name)
        if old is not None and _row_cells(old) != _row_cells(row):
            base = baseline_rows.get(name)
            if base is None or _row_cells(old) != _row_cells(base):
                row = REPO_ROW_NUMBER_RE.sub(f"| {len(rows) + 1} |", old, count=1)
                kept.append(name)
        rows.append(row)

    existing_lines = existing_section.split("\n")
    table_start = next(
        (i for i, line in enumerate(existing_lines) if line.strip().startswith("|")),
        None,
    )
    if table_start is None:
        return generated_section, []
    table_end = table_start
    while table_end < len(existing_lines) and existing_lines[
        table_end
    ].strip().startswith("|"):
        table_end += 1
    merged = existing_lines[:table_start] + header + rows + existing_lines[table_end:]
    return "\n".join(merged), kept


# Sections whose text belongs to the skill, not the workspace: replaced
# wholesale on every run, because a merged copy keeps dead commands alive.
SKILL_OWNED_SECTIONS = frozenset(
    {
        "Directory Structure",
        "Docs-Code Lockstep (MANDATORY)",
        "Documentation Diagrams (Mermaid Compatibility)",
    }
)


def merge_agents_md_report(
    existing: str,
    generated: str,
    baseline: str | None = None,
    add_missing_without_baseline: bool = True,
) -> tuple[str, dict[str, list[str]]]:
    """Three-way merge of a Markdown file by H2 section.

    Used for the workspace `AGENTS.md` and the docs-directory `AGENTS.md`.
    Returns the merged text and a report with `updated`, `kept`,
    `conflicts`, and `review` lists naming the units involved. `review`
    holds units that differ from the template when no baseline exists yet —
    either the user's edit or a template update a pre-baseline workspace
    never received; only a person can tell, once.

    - Skill-owned sections (`SKILL_OWNED_SECTIONS`): always the template.
    - Repositories: row-by-row (`_merge_repositories`).
    - Workspace Conventions: bullet-by-bullet (`_merge_conventions_report`).
    - Any other section on both sides: `three_way` against the baseline
      section. With no baseline the user's text is kept and a difference is
      listed under `review` for a one-time look; the baseline recorded by
      that run settles it for every later run.
    - A template section the workspace lacks is added, unless the baseline
      shows it was offered before (the user deleted it on purpose). With no
      baseline, `add_missing_without_baseline=False` adds nothing — for a
      file that was create-only before and may be entirely hand-written.
    - A section only the workspace has stays — unless it is a template
      section the template dropped and the user never edited.
    """
    existing_h1, existing_sections = parse_agents_md_sections(existing)
    generated_h1, generated_sections = parse_agents_md_sections(generated)
    baseline_map: dict[str, str] = {}
    if baseline is not None:
        baseline_map = {
            title[3:]: body for title, body in parse_agents_md_sections(baseline)[1]
        }
    existing_map = {title[3:]: body for title, body in existing_sections}

    report: dict[str, list[str]] = {
        "updated": [],
        "kept": [],
        "conflicts": [],
        "review": [],
    }
    bodies: dict[str, str] = {}
    additions: list[tuple[str, str, str | None]] = []
    previous_key: str | None = None

    for gen_title, gen_body in generated_sections:
        key = gen_title[3:]
        if key in SKILL_OWNED_SECTIONS and key in existing_map:
            bodies[key] = gen_body
        elif key == "Repositories" and key in existing_map:
            body, kept_rows = _merge_repositories(
                existing_map[key], gen_body, baseline_map.get(key)
            )
            report["kept"].extend(f"Repositories → {name}" for name in kept_rows)
            bodies[key] = body
        elif key == "Workspace Conventions" and key in existing_map:
            body, conflicts, review = _merge_conventions_report(
                existing_map[key], gen_body, baseline_map.get(key)
            )
            report["conflicts"].extend(conflicts)
            report["review"].extend(review)
            bodies[key] = body
        elif key in existing_map:
            text, outcome = three_way(
                existing_map[key], baseline_map.get(key), gen_body
            )
            if outcome == "updated":
                report["updated"].append(key)
            elif outcome == "kept":
                report["kept"].append(key)
            elif outcome == "conflict":
                report["conflicts" if baseline is not None else "review"].append(key)
            bodies[key] = text
        elif key in SKILL_OWNED_SECTIONS:
            additions.append((key, gen_body, previous_key))
        elif baseline is not None and key in baseline_map:
            pass
        elif baseline is None and not add_missing_without_baseline:
            pass
        else:
            additions.append((key, gen_body, previous_key))
        previous_key = key

    generated_keys = {title[3:] for title, _ in generated_sections}
    order: list[tuple[str, str]] = []
    for title, body in existing_sections:
        key = title[3:]
        if (
            key not in generated_keys
            and key in baseline_map
            and body.strip() == baseline_map[key].strip()
        ):
            report["updated"].append(f"removed {key}")
            continue
        order.append((key, bodies.get(key, body)))

    for key, body, after in additions:
        keys = [k for k, _ in order]
        index = keys.index(after) + 1 if after in keys else 0
        order.insert(index, (key, body))

    result_lines = [existing_h1 or generated_h1, ""]
    preamble = _preamble(existing).strip()
    if preamble:
        result_lines.extend([preamble, ""])
    for _, body in order:
        result_lines.append(body.strip())
        result_lines.append("")
    return "\n".join(result_lines), report


def _preamble(content: str) -> str:
    """Return the text between the H1 line and the first H2 heading."""
    lines = content.split("\n")
    out: list[str] = []
    seen_h1 = False
    in_fence = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
        if stripped.startswith("## ") and not in_fence:
            break
        if stripped.startswith("# ") and not seen_h1:
            seen_h1 = True
            continue
        if seen_h1:
            out.append(line)
    return "\n".join(out)


def merge_agents_md(
    existing: str, generated: str, baseline: str | None = None
) -> str:
    """Merge an existing AGENTS.md with a fresh template; see the report form."""
    merged, _ = merge_agents_md_report(existing, generated, baseline)
    return merged


def detect_language(text: str) -> str:
    """Detect language from text. Returns 'zh' if Chinese characters found, else 'en'."""
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            return "zh"
    return "en"


def generate_readme(project_name: str, docs_dir: str, lang: str = "en") -> str:
    """Generate the workspace README.md with usage guide."""
    if lang == "zh":
        return _generate_readme_zh(project_name, docs_dir)
    return _generate_readme_en(project_name, docs_dir)


def _generate_readme_en(project_name: str, docs_dir: str) -> str:
    """Generate English README."""
    return f"""\
# {project_name}

Multi-repo fullstack workspace managed by
[mythril-agent-skills](https://github.com/jie-meng/mythril-agent-skills)
fullstack skills.

## Quick Start

> **Important**: Always launch your AI agent from the workspace root
> directory (where `fullstack.json` lives). The fullstack skills will not
> work if started from a subdirectory or outside the workspace.

### Initialize the workspace

Run `fullstack-init` when setting up for the first time or after adding /
removing repositories:

```
> Initialize this fullstack workspace
```

This discovers all git repos, generates `AGENTS.md`, agent templates, and
sets up the shared documentation directory (`{docs_dir}/`).

Re-running is safe — it refreshes generated files while preserving your
docs, scripts, and custom skills.

### Explore before implementing

Use `fullstack-explore` to understand the codebase read-only:

```
> How does authentication work across repos?
> Which repo handles payments?
```

Use `fullstack-propose` to plan work — and validate unknowns first if
needed:

```
> Plan OAuth2 PKCE support (Jira: PROJ-123)
> Investigate whether WebSocket can replace polling, then plan it
> Can we migrate from REST to GraphQL?
```

The propose skill creates a work plan under `{docs_dir}/changes/`. If
there are unknowns, its deep mode makes temporary code changes (no
branches, no commits) and records the verdict in the same work directory.

### Implement a feature / refactor / fix

Use `fullstack-apply` to implement a planned work item across repos:

```
> Implement the dark mode feature (Jira: PROJ-123)
> Refactor the authentication module across all services
> Fix the login crash on empty password
> Implement oauth2-pkce based on the plan
```

You can include links to Jira tickets, Confluence pages, GitHub issues, or
Figma designs — the skill will gather context from all of them before
implementing.

The skill will:

1. Read the plan from `{docs_dir}/changes/<type>/<name>/`
2. Identify affected repos and propose branches
3. Ask for your confirmation
4. Implement changes repo by repo (in dependency order)
5. Run tests and linting in each repo
6. Review changes against the plan's Success Criteria
7. Create Pull Requests for each repo (if repos are on GitHub)

### Small changes — express

A bug whose root cause is already known, or a small feature or refactor —
in one repo or several, small, no contract or schema change — does not
need a plan. Use `fullstack-express`:

```
> The root cause is clear, just fix it
> 走快速流程：设置页的默认字号改成 16
```

After one confirmation it writes a single `record.md` (requirements,
approach with a diagram, success criteria, Code Map) and, by default,
stops with the record's file path so you can review the plan; it codes
only after you approve (you can choose to go straight through instead,
and any open decision still stops to ask). Then it implements, runs one
independent code review, commits, opens the PR, and finishes the record
with the verification. The item then waits for your acceptance: report
problems and it fixes them in the same loop; say "accepted, archive it"
and `fullstack-archive` closes it. At the confirmation you can choose a
traceless fix instead (keeping the record is recommended): no work item,
and the commit message is the record. It also asks where to commit — a
feature branch with a PR, or straight to the repo's default branch
(trunk-based). The recommended choice comes from `express_commit_target` in
`fullstack.json` (see Workspace Config).

### Archive completed work

When a work item is done, use `fullstack-archive`:

```
> Archive the dark mode feature
> 归档登录崩溃修复
```

The skill moves the work directory into
`{docs_dir}/changes/archive/YYYY-MM-DD-<type>-<name>/`.

### Close a recorded issue

An issue that was fixed directly — no work item needed — is closed with
`fullstack-issue-archive`:

```
> Close the issue: brownout during 4G bursts
> 归档 issue：4G 突发时电压跌落
```

The skill moves the issue directory into `{docs_dir}/issues/archive/`
with the name unchanged, and records the close mode (`resolved` here),
a pointer to the commit that fixed it, and how the fix was verified.

### Resume previous work

If a session was interrupted, start a new session and tell the agent to
continue:

```
> Continue the dark mode feature
> Resume work on PROJ-123
> Check the docs and keep going
```

The skill reads `{docs_dir}/changes/` for existing plans and progress,
detects which branches are already checked out, and picks up where it
left off.

## Workspace Structure

```
{project_name}/
├── fullstack.json     # Workspace config (do not delete)
├── AGENTS.md          # AI agent context (regenerated by fullstack-init)
├── README.md          # This file (regenerated by fullstack-init)
├── .agents/
│   ├── agents/        # Workspace-level AI agents (regenerated)
│   └── skills/        # Local skills (preserved) + mounted team skills
├── {docs_dir + "/":<23s}# Shared docs — independent git repo
│   ├── .agents/skills/ #  Team skills (shared through git)
│   ├── changes/
│   │   ├── feat/      #   Feature work tracking
│   │   ├── refactor/  #   Refactor work tracking
│   │   ├── fix/       #   Fix work tracking
│   │   └── archive/   #   Completed work
│   ├── issues/        #   Issue records (pre-work-item)
│   │   └── archive/   #   Closed issues
├── scripts/           # Workspace-level scripts (preserved)
└── <repos...>/        # Your git repositories
```

## Workspace Config

`fullstack.json` holds the workspace settings. Re-running `fullstack-init`
adds new keys with their defaults and keeps your values. Edit the file, or
re-run init with the flag:

| Key | Values (default first; `docs_dir` shows this workspace's) | Meaning | Flag |
|---|---|---|---|
| `docs_dir` | `{docs_dir}` | The shared docs repo directory (renaming is manual) | `--docs-dir` |
| `github_repos` | `false` / `true` | Open PRs with `gh` | `--github` / `--no-github` |
| `readme_lang` | `en` / `zh` | Language of this README | `--lang` |
| `express_commit_target` | `branch` / `trunk` | Which commit target `fullstack-express` recommends: a feature branch + PR, or straight to the default branch (no PR). Express still asks; `fullstack-apply` always branches | `--express-commit-target` |
| `expose_repo_skills` | `[]` / `["api/db-migrate"]` | Repo skills to mount into `.agents/skills/` as native workspace skills (see *Skills*) | — (edit the file) |

Before a skill branches or commits, it checks each repo's git state:
it reads the real default branch from the remote, warns when you are not
on it or have uncommitted changes, and asks before stashing or switching.
A clean default branch is pulled with fast-forward only. The docs repo
is pulled before writing, and only the files the skill wrote are
committed.

## Skills

Skills live in three places, by who shares them:

| Where | Shared with | How the agent sees it from the workspace root |
|---|---|---|
| `.agents/skills/<name>/` (a real directory) | Only this machine | Native skill |
| `{docs_dir}/.agents/skills/<name>/` | The team, through the docs repo | Native skill — `fullstack-init` mounts it into `.agents/skills/` as a symlink |
| `<repo>/.agents/skills/<name>/` | The repo's team | Listed in `AGENTS.md` (*Repo Skills*) and read on demand; mounted natively only when named in `expose_repo_skills` |

`.claude/skills` is linked to `.agents/skills`, so Claude Code sees the
same set. Write a skill that spans repos into `{docs_dir}/.agents/skills/`
and re-run `fullstack-init` (teammates re-run it after pulling a new one).
A local directory with the same name as a team skill wins; init reports it
and never overwrites it.

## Work Tracking

Every cross-repo work item gets its own directory under
`{docs_dir}/changes/<type>/`:

```
{docs_dir}/changes/<type>/<work-name>/
├── analysis.md        # Technical analysis (why and how)
├── plan.md            # What to do, which repos, Success Criteria
├── progress.md        # Dated change log (done, in progress, blockers)
└── review.md          # Review findings, Evidence table, verdict
```

A light change with no contract change — in one repo or several — runs as
an **express** item (`fullstack-express`)
instead: the same directory holds a single `record.md` — requirements,
approach with a diagram, Success Criteria, Code Map, verification, and the
user's acceptance.

Completed work is archived under
`{docs_dir}/changes/archive/YYYY-MM-DD-<type>-<name>/`.

These are never deleted — they serve as project history.

Problems that are not ready to become work items are recorded first
under `{docs_dir}/issues/YYYY-MM-DD-<name>/` (date = the record day)
with raw evidence in `log/`. Closing an issue moves it into
`{docs_dir}/issues/archive/` with the name unchanged. See the
`fullstack-issue-create` skill (record / update) and
`fullstack-issue-archive` (close).

## Documentation

- **Workspace AGENTS.md** — Cross-repo context and conventions for AI agents
- **`{docs_dir}/AGENTS.md`** — Documentation conventions
- **Repo-level AGENTS.md** — Each repo's own coding standards and build instructions
"""


def _generate_readme_zh(project_name: str, docs_dir: str) -> str:
    """Generate Chinese README."""
    return f"""\
# {project_name}

由 [mythril-agent-skills](https://github.com/jie-meng/mythril-agent-skills)
fullstack 技能管理的多仓库全栈工作区。

## 快速上手

> **重要**：请始终在工作区根目录（`fullstack.json` 所在目录）启动你的 AI
> 编程助手。如果在子目录或工作区外启动，fullstack 技能将无法正常工作。

### 初始化工作区

首次使用或增删了子仓库后，运行 `fullstack-init`：

```
> 初始化这个全栈工作区
```

脚本会自动发现所有 git 子仓库、生成 `AGENTS.md`、AI agent 模板，以及共享
文档目录（`{docs_dir}/`）。

重复运行是安全的——会刷新生成的文件，但保留你的文档、脚本和自定义技能。

### 先探索再规划

使用 `fullstack-explore` 只读探索代码库：

```
> 认证是怎么跨仓库工作的？
> 哪个仓库负责支付逻辑？
```

使用 `fullstack-propose` 规划工作——如有未知项可先验证：

```
> 规划 OAuth2 PKCE 支持（Jira: PROJ-123）
> 调研 WebSocket 能否替换轮询，然后做规划
> 先研究 REST 迁移 GraphQL 的可行性
```

propose 会在 `{docs_dir}/changes/` 下创建工作计划。如果有未知项，
其深度模式会做临时代码改动（不开分支、不提交），并把结论记录在
同一个工作目录中。

### 开发新功能 / 重构 / 修复 Bug

使用 `fullstack-apply` 实现已规划的工作项：

```
> 实现暗色模式功能（Jira: PROJ-123）
> 重构所有服务的鉴权模块
> 修复空密码登录崩溃问题
> 基于方案实现 oauth2-pkce
```

你可以在消息中附带 Jira 卡片、Confluence 页面、GitHub Issue 或 Figma 设计
链接——技能会在实现之前自动采集所有相关上下文。

技能会按以下步骤执行：

1. 读取 `{docs_dir}/changes/<type>/<name>/` 中的方案
2. 识别受影响的仓库并提议分支名
3. 等你确认
4. 按依赖顺序逐仓库实现变更
5. 在每个仓库中运行测试和代码检查
6. 对照方案的 Success Criteria 审查
7. 为每个仓库创建 Pull Request（仓库在 GitHub 上时）

### 小改动——express 快速流程

根因已经查清的 bug，或者小功能、小重构——单仓多仓都行、改动小、不改契约和
schema——不需要先出方案，用 `fullstack-express`：

```
> 根因已经清楚了，直接修
> 走快速流程：设置页的默认字号改成 16
```

确认一次之后，它会写一份 `record.md`（需求原文、带图的方案、成功标准、代码地图），
默认先停下来给出这份文件的路径，请你审阅方案，你确认后才开始写代码（也可以选择
一口气做完；遇到需要你拍板的地方仍会停下来问）。然后
实现、做一次独立代码审查、提交、开 PR，再把验证结果补进记录。之后工作项停在
「待验收」：有问题直接告诉它，它在同一流程里修；说「验收通过，归档」，由
`fullstack-archive` 归档。确认时也可以选择「无痕修复」（推荐留记录）：不建工作项，
提交信息就是记录。确认时还会问提交到哪里：开功能分支并提 PR，或直接提交到仓库的
默认分支（主干开发）。推荐哪一项由 `fullstack.json` 的 `express_commit_target` 决定
（见「工作区配置」）。

### 归档已完成的工作

工作项完成后，使用 `fullstack-archive`：

```
> 归档暗色模式功能
> Archive the login crash fix
```

技能会把工作目录移动到
`{docs_dir}/changes/archive/YYYY-MM-DD-<type>-<name>/`。

### 关闭已记录的 issue

如果问题已直接修好、不需要立项，用 `fullstack-issue-archive` 关闭：

```
> 关闭 issue：4G 突发时电压跌落
> Close the issue: brownout during 4G bursts
```

技能会把 issue 目录移入 `{docs_dir}/issues/archive/`，目录名保持不变，
并记录关闭方式（这里是 `resolved`）、修复它的提交指针，以及验证方式。

### 继续上一次的工作

如果上次会话中断了，新建会话后告诉 AI 继续：

```
> 继续暗色模式功能的开发
> 继续 PROJ-123
> 看看文档，接着之前的进度继续
```

技能会读取 `{docs_dir}/changes/` 中已有的计划和进度，检测各仓库当前分支，
从中断处继续。

## 工作区结构

```
{project_name}/
├── fullstack.json     # 工作区配置（请勿删除）
├── AGENTS.md          # AI agent 上下文（fullstack-init 自动生成）
├── README.md          # 本文件（fullstack-init 自动生成）
├── .agents/
│   ├── agents/        # 工作区级 AI agent（自动生成）
│   └── skills/        # 本地技能（跨运行保留）+ 挂载的团队技能
├── {docs_dir + "/":<23s}# 共享文档 — 独立 git 仓库
│   ├── .agents/skills/ #  团队技能（随 git 共享）
│   ├── changes/
│   │   ├── feat/      #   功能开发跟踪
│   │   ├── refactor/  #   重构跟踪
│   │   ├── fix/       #   Bug 修复跟踪
│   │   └── archive/   #   已完成归档
│   ├── issues/        #   问题记录（立项前）
│   │   └── archive/   #   已关闭 issue
├── scripts/           # 工作区级脚本（跨运行保留）
└── <repos...>/        # 你的各个 git 子仓库
```

## 工作区配置

`fullstack.json` 保存工作区设置。重新运行 `fullstack-init` 会补上新增配置项的默认值，
已有的值保持不变。可以直接编辑这个文件，也可以带参数重新运行 init：

| 配置项 | 取值（第一个为默认；`docs_dir` 为本工作区的值） | 含义 | 参数 |
|---|---|---|---|
| `docs_dir` | `{docs_dir}` | 共享文档仓库目录（改名需手动操作） | `--docs-dir` |
| `github_repos` | `false` / `true` | 是否用 `gh` 创建 PR | `--github` / `--no-github` |
| `readme_lang` | `en` / `zh` | 本 README 的语言 | `--lang` |
| `express_commit_target` | `branch` / `trunk` | `fullstack-express` 推荐提交到哪里：开功能分支并提 PR，或直接提交到默认分支（不提 PR）。express 仍会每次询问；`fullstack-apply` 总是开分支 | `--express-commit-target` |
| `expose_repo_skills` | `[]` / `["api/db-migrate"]` | 要挂载到 `.agents/skills/`、作为工作区原生技能使用的仓库技能（见“技能”一节） | —（直接编辑文件） |

技能在开分支或提交之前会检查每个仓库的 git 状态：从远端读取真实的默认分支；
不在默认分支上或有未提交的改动时会提醒你，stash 或切换分支之前一定先问你。
默认分支干净时，只用 fast-forward 方式拉取最新代码。文档仓库在写入前也会先拉取，
提交时只提交技能自己写的文件。

## 技能

技能按共享范围放在三个位置：

| 位置 | 与谁共享 | 在工作区根目录下 agent 怎么看到它 |
|---|---|---|
| `.agents/skills/<name>/`（真实目录） | 只在本机 | 原生技能 |
| `{docs_dir}/.agents/skills/<name>/` | 团队，随文档仓库共享 | 原生技能——`fullstack-init` 以 symlink 挂载到 `.agents/skills/` |
| `<repo>/.agents/skills/<name>/` | 该仓库的团队 | 列在 `AGENTS.md`（*Repo Skills*）里按需读取；只有写进 `expose_repo_skills` 的才挂载为原生技能 |

`.claude/skills` 链接到 `.agents/skills`，Claude Code 看到的是同一套技能。
跨多个仓库的技能写到 `{docs_dir}/.agents/skills/`，然后重新运行 `fullstack-init`
（队友拉取到新技能后也重新运行一次）。本地目录和团队技能同名时，本地的优先；
init 只报告，不会覆盖。

## 工作跟踪

每个跨仓库工作项在 `{docs_dir}/changes/<type>/` 下都有自己的目录：

```
{docs_dir}/changes/<type>/<work-name>/
├── analysis.md        # 技术分析（为什么和怎么做）
├── plan.md            # 做什么、涉及哪些仓库、Success Criteria
├── progress.md        # 日期变更记录（已完成、进行中、阻塞项）
└── review.md          # 审查发现、证据核验表、结论
```

不改契约的小改动（单仓多仓都行）走 **express** 快速流程（`fullstack-express`）：同样的目录里只有
一份 `record.md`——需求原文、带图的方案、成功标准、代码地图、验证结果和用户验收。

已完成的工作归档到 `{docs_dir}/changes/archive/YYYY-MM-DD-<type>-<name>/`。

这些目录不会被删除——它们是项目的实施历史记录。

尚不能立项的问题先用 `fullstack-issue-create` 技能记录到
`{docs_dir}/issues/YYYY-MM-DD-<name>/`（日期为记录日）下，
原始证据存放在 `log/`。关闭 issue 时用 `fullstack-issue-archive`
技能将其移入 `{docs_dir}/issues/archive/`，目录名保持不变——
包括问题已直接修好、没有走工作项的情况；只有修复经过验证，或用户
明确接受未解决的关闭时，才会真正关闭。

## 文档说明

- **工作区 AGENTS.md** — 跨仓库上下文和 AI agent 约定
- **`{docs_dir}/AGENTS.md`** — 文档编写约定
- **各仓库 AGENTS.md** — 每个仓库自己的编码规范和构建说明
"""


def generate_docs_agents_md(docs_dir: str) -> str:
    """Generate an AGENTS.md for the shared docs directory."""
    title = docs_dir.replace("-", " ").replace("_", " ").title()
    return f"""\
# {title}

This directory is an **independent git repository** that holds shared
documentation spanning all repositories in this workspace. It has its own
version control, separate from the workspace-level git repo.

## Conventions

- Use Markdown for all documents.
- Organize by topic or domain, not by repo.
- Link to repo-specific docs using relative paths: `../repo-name/docs/...`
- Keep documents concise; deep-dive details belong in the relevant repo.
- This repo does NOT use feature branches — commit work tracking docs
  directly to the main branch.
{DOCS_LOCKSTEP_BULLET}
- **Mermaid diagrams**: target Mermaid 10.2.3 compatibility. Many
  rendering platforms (older GitHub Enterprise, Confluence, Notion
  exports, internal wikis) still ship Mermaid 10.2.3 or earlier. Newer
  syntax (`block-beta`, `quadrantChart`, `xychart-beta`, `sankey-beta`,
  `architecture-beta`, `treemap`, `kanban`, `@{{ shape: ... }}` node
  syntax, ELK renderer, extended flowchart shapes, sequence `box`,
  `classDiagram` namespaces, etc.) causes `Syntax error in text` and
  must be avoided. The most frequent slip-up is an unquoted edge label
  containing parentheses (e.g. `A -->|step (x)| B`) — always quote it
  as `A -->|"step (x)"| B`. See the workspace root `AGENTS.md` →
  *Documentation Diagrams (Mermaid Compatibility)* section for the
  full allowed/avoid list and safety rules, and run the bundled
  `mermaid_lint.py` (shipped with `fullstack-propose`,
  `fullstack-apply`, and `user-journey`) against any Markdown file with
  Mermaid blocks before committing.

## Work Tracking

The `changes/feat/`, `changes/refactor/`, and `changes/fix/`
directories contain per-work-item documentation created by the fullstack
skills. Completed work is archived under `changes/archive/`:

| Directory | Branch prefix | Use for |
|-----------|--------------|---------|
| `changes/feat/` | `feat/` | New features and capabilities |
| `changes/refactor/` | `refactor/` | Code restructuring, tech debt |
| `changes/fix/` | `fix/` | Bug fixes, issue resolution |
| `changes/archive/` | _(none)_ | Completed work, `YYYY-MM-DD-<type>-<name>/` |
| `issues/` | _(none)_ | Pre-work-item issue records, `YYYY-MM-DD-<name>/` (closed → `issues/archive/`, name unchanged) |

The `issues/` directory holds problem records created by the
`fullstack-issue-create` skill before they become work items — each
issue is a `YYYY-MM-DD-<name>/` directory with a `README.md` and raw
evidence in `log/`; closing moves it into `issues/archive/` with the
name unchanged and is performed by `fullstack-issue-archive`.

Each work item gets its own subdirectory:

```
<category>/<work-name>/
├── analysis.md   # Technical analysis (why and how)
├── plan.md       # Requirements, Success Criteria, Code Map, plan
├── progress.md   # Dated change log
└── review.md     # Review findings, Evidence table, verdict (append-only)
```

A light change with no contract change — in one repo or several — runs as
an **express** item (`fullstack-express`)
instead: the same directory holds a single `record.md` — requirements,
approach with a diagram, Success Criteria, Code Map, verification, and the
user's acceptance.

These directories are **never deleted** — they form the project's
implementation history. Archived work stays in `changes/archive/`,
closed issues in `issues/archive/`. Do not modify docs created by
other work items.

## Structure

```
{docs_dir}/
├── AGENTS.md          # This file
├── changes/           # Work tracking
│   ├── feat/          #   Feature work tracking
│   ├── refactor/      #   Refactor work tracking
│   ├── fix/           #   Fix work tracking
│   └── archive/       #   Completed work (YYYY-MM-DD-<type>-<name>/)
├── issues/            # Issue records (pre-work-item)
│   └── archive/       #   Closed issues (name unchanged)
├── architecture.md    # System-wide architecture overview (example)
├── api-contracts/     # Shared API schemas, contracts (example)
└── onboarding/        # New-member onboarding guides (example)
```
"""


# ---------------------------------------------------------------------------
# Agent installation
# ---------------------------------------------------------------------------


def _resolve_skill_agents_dir() -> Path:
    """Return the path to this skill's agents/ directory.

    Resolves relative to this script's location:
      fullstack-init/scripts/workspace_init.py  →  fullstack-init/agents/
    """
    script_dir = Path(__file__).resolve().parent
    return script_dir.parent / "agents"


def install_agents(
    target_root: Path,
    project_name: str,
    baseline: dict[str, str] | None = None,
    outcomes: dict[str, str] | None = None,
    force: bool = False,
) -> tuple[list[str], list[str]]:
    """Sync the workspace's `.agents/agents/` with the bundled agents.

    Each bundled `.md` gets `{project_name}` substituted and is refreshed
    three-way against `baseline` (the text written last time, keyed
    `agents/<name>.md`): an untouched file takes the new template, a file the
    user edited is kept, and a file both sides changed is kept while the new
    template goes to `.agents/init-pending/agents/`. With no baseline entry
    the file on disk is treated as the previous template — agent files were
    always regenerated before the baseline existed, so nobody could have kept
    edits in them. `force` overwrites unconditionally.

    Agents this skill generated in an earlier release but no longer
    generates are removed — a renamed role must not linger as a second,
    stale agent that delegation can still resolve to. The generated set is
    recorded in a manifest so the next release can do the same to it.

    `outcomes`, when given, receives `{name: three_way outcome}`; `baseline`,
    when given, is updated in place with the newly generated text.

    Returns (installed, pruned) agent-name lists.
    """
    source_dir = _resolve_skill_agents_dir()
    target_dir = target_root / ".agents" / "agents"
    ensure_directory(target_dir)

    agent_names: list[str] = []

    for src_file in sorted(source_dir.glob("*.md")):
        name = src_file.stem
        generated = src_file.read_text(encoding="utf-8").replace(
            "{project_name}", project_name
        )
        target = target_dir / f"{name}.md"
        existing = target.read_text(encoding="utf-8") if target.is_file() else None
        key = f"agents/{name}.md"
        previous = (baseline or {}).get(key, existing)
        if force:
            text, outcome = generated, "updated"
        else:
            text, outcome = three_way(existing, previous, generated)
        if text != existing:
            target.write_text(text, encoding="utf-8")
        if outcome == "conflict":
            write_pending(target_root, key, generated)
        if outcomes is not None:
            outcomes[name] = outcome
        if baseline is not None:
            baseline[key] = generated
        agent_names.append(name)

    pruned = prune_stale_agents(target_dir, set(agent_names))
    write_agent_manifest(target_dir, agent_names)

    return agent_names, pruned


def load_baseline(root: Path) -> dict[str, str] | None:
    """Return the per-unit text this script generated last time, or None."""
    path = root / ".agents" / BASELINE_FILENAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    units = data.get("units") if isinstance(data, dict) else None
    if not isinstance(units, dict):
        return None
    return {str(k): str(v) for k, v in units.items()}


def save_baseline(root: Path, units: dict[str, str]) -> None:
    """Record what this run generated, for the next run's three-way refresh."""
    path = root / ".agents" / BASELINE_FILENAME
    ensure_directory(path.parent)
    path.write_text(
        json.dumps({"version": 1, "units": units}, indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )


def write_pending(root: Path, unit: str, text: str) -> Path:
    """Write a template that could not be applied, for a by-hand merge."""
    path = root / ".agents" / PENDING_DIRNAME / unit
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def list_pending(root: Path) -> list[str]:
    """Return pending templates still waiting for a by-hand merge."""
    pending = root / ".agents" / PENDING_DIRNAME
    if not pending.is_dir():
        return []
    return sorted(
        str(path.relative_to(root)) for path in pending.rglob("*") if path.is_file()
    )


def resolve_readme_lang(root: Path, cli_lang: str | None) -> str:
    """Pick the README language: CLI flag, then saved config, then the file.

    The language is persisted so a re-run in another conversation language
    does not flip the README. A workspace that predates the setting keeps
    the language its current README is written in.
    """
    if cli_lang:
        return cli_lang
    saved = load_config(root).get("readme_lang")
    if saved in ("en", "zh"):
        return str(saved)
    readme = root / "README.md"
    if readme.is_file():
        text = readme.read_text(encoding="utf-8")
        # The English README quotes Chinese trigger phrases, so a character
        # scan misreads it; the template's own headings do not.
        if "## 快速上手" in text:
            return "zh"
        if "## Quick Start" in text:
            return "en"
        return detect_language(text)
    return "en"


def prune_stale_agents(target_dir: Path, current_names: set[str]) -> list[str]:
    """Delete agent files this skill generated before but no longer generates.

    Only names recorded in the manifest — plus LEGACY_GENERATED_AGENTS, for
    workspaces created before the manifest existed — are candidates. Agent
    files written by the user under other names are never touched.
    """
    known = read_agent_manifest(target_dir) | set(LEGACY_GENERATED_AGENTS)
    pruned: list[str] = []

    for name in sorted(known - current_names):
        stale = target_dir / f"{name}.md"
        if stale.is_file():
            stale.unlink()
            pruned.append(name)

    return pruned


def read_agent_manifest(target_dir: Path) -> set[str]:
    """Return the agent names a previous run recorded as generated."""
    manifest = target_dir / AGENT_MANIFEST_NAME
    if not manifest.is_file():
        return set()
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    names = data.get("agents") if isinstance(data, dict) else None
    return set(names) if isinstance(names, list) else set()


def write_agent_manifest(target_dir: Path, agent_names: list[str]) -> None:
    """Record the generated agent set for the next run's pruning step."""
    manifest = target_dir / AGENT_MANIFEST_NAME
    manifest.write_text(
        json.dumps({"agents": sorted(agent_names)}, indent=2) + "\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Infrastructure bootstrapping
# ---------------------------------------------------------------------------

def ensure_directory(path: Path) -> bool:
    """Create a directory if it doesn't exist. Return True if created."""
    if path.exists():
        return False
    path.mkdir(parents=True, exist_ok=True)
    return True


# ---------------------------------------------------------------------------
# Tool-specific agent symlinks
# ---------------------------------------------------------------------------

# Tools that support subagent discovery via <tool_dir>/agents/*.md
AGENT_SYMLINK_TOOLS: dict[str, str] = {
    "opencode": ".opencode/agents",
    "claude": ".claude/agents",
    "cursor": ".cursor/agents",
    "copilot": ".copilot/agents",
}


def _link_tool_dir(
    root: Path, link_rel: str, target_rel: str, occupied_hint: str = ""
) -> str:
    """Point `<root>/<link_rel>` at `<root>/<target_rel>`; return a report line.

    The link is relative (`../.agents/<x>`), so the workspace survives a
    move. Returns "" when nothing changed — including a tool directory that
    is itself a symlink to `.agents`, which already reaches the target. A
    real directory at the link path is user content and is never replaced.
    """
    full_link = root / link_rel
    target_dir = root / target_rel
    expected = target_dir.resolve()
    if full_link.exists() and full_link.resolve() == expected:
        return ""

    if full_link.is_symlink():
        full_link.unlink()
    elif full_link.is_dir():
        hint = f"; {occupied_hint}" if occupied_hint else ""
        return f"{link_rel}/ (skipped: directory already exists, not a symlink{hint})"
    elif full_link.exists():
        full_link.unlink()

    ensure_directory(full_link.parent)
    target = Path(os.path.relpath(target_dir, full_link.parent))
    try:
        full_link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        return f"{link_rel}/ (skipped: symlink failed — {exc})"
    return f"{link_rel} -> {target_rel}/"


def create_agent_symlinks(root: Path) -> list[str]:
    """Create symlinks from tool-specific dirs to .agents/agents/.

    For each supported tool, ensures <tool_dir>/agents -> ../.agents/agents.
    Returns a list of status messages for the report.
    """
    if not (root / ".agents" / "agents").is_dir():
        return []
    messages = [
        _link_tool_dir(root, link_path, ".agents/agents")
        for link_path in AGENT_SYMLINK_TOOLS.values()
    ]
    return [message for message in messages if message]


# Tools that read project skills only from their own directory. Tools that
# follow the shared `.agents/skills/` convention read it directly.
SKILL_SYMLINK_TOOLS: dict[str, str] = {
    "claude": ".claude/skills",
}


def create_skill_symlinks(root: Path) -> list[str]:
    """Create `<tool_dir>/skills -> ../.agents/skills` for each listed tool.

    Without it Claude Code never sees workspace skills — the local ones or
    the team skills mounted from the docs repo.
    """
    if not (root / WORKSPACE_SKILLS_DIR).is_dir():
        return []
    messages = [
        _link_tool_dir(
            root,
            link_path,
            WORKSPACE_SKILLS_DIR,
            occupied_hint=(
                f"move its skills into {WORKSPACE_SKILLS_DIR}/ and re-run so "
                "every tool sees the same set"
            ),
        )
        for link_path in SKILL_SYMLINK_TOOLS.values()
    ]
    return [message for message in messages if message]


# ---------------------------------------------------------------------------
# Skill mounting (team skills in the docs repo, opted-in repo skills)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SkillMount:
    """One skill to expose in `.agents/skills/` as a relative symlink."""

    name: str
    source: Path
    origin: str


def list_skill_dirs(base: Path) -> list[Path]:
    """Return the skill directories under `base`'s skill roots, by name.

    Reads `.agents/skills/` then `.claude/skills/` (the same roots as
    `repo_skills.py`); a skill reachable from both — `.claude` symlinked to
    `.agents` — is listed once, from the first root.
    """
    seen: set[Path] = set()
    found: list[Path] = []
    for relative in SKILL_ROOTS:
        skills_root = base / relative
        if not skills_root.is_dir():
            continue
        for skill_md in sorted(skills_root.glob("*/SKILL.md")):
            skill_dir = skill_md.parent
            if skill_dir.name.startswith(".") or not skill_md.is_file():
                continue
            real = skill_dir.resolve()
            if real in seen:
                continue
            seen.add(real)
            found.append(skill_dir)
    return found


def find_repo_skill(repo: Path, skill: str) -> Path | None:
    """Return the directory of one named skill in a repo, or None."""
    for relative in SKILL_ROOTS:
        candidate = repo / relative / skill
        if (candidate / "SKILL.md").is_file():
            return candidate
    return None


def resolve_exposed_repo_skills(config: dict) -> list[tuple[str, str]]:
    """Return `(repo, skill)` pairs from `expose_repo_skills` in config.

    The shape is checked strictly — a malformed value stops the run, like
    every other config key — while an entry naming a repo or skill that no
    longer exists is the caller's to report: repos drop skills routinely.
    """
    raw = config.get(EXPOSE_REPO_SKILLS_KEY, [])
    if not isinstance(raw, list):
        raise WorkspaceConfigError(
            f"{EXPOSE_REPO_SKILLS_KEY} in {CONFIG_FILENAME} must be a list of "
            '"<repo>/<skill>" strings.'
        )
    pairs: list[tuple[str, str]] = []
    for entry in raw:
        parts = entry.split("/") if isinstance(entry, str) else []
        if (
            len(parts) != 2
            or not all(parts)
            or any(part in (".", "..") or part.startswith(".") for part in parts)
        ):
            raise WorkspaceConfigError(
                f"Invalid {EXPOSE_REPO_SKILLS_KEY} entry {entry!r} in "
                f'{CONFIG_FILENAME}: use "<repo>/<skill>", e.g. "api/db-migrate".'
            )
        pairs.append((parts[0], parts[1]))
    return pairs


def plan_skill_mounts(
    root: Path,
    docs_dir: str,
    repo_names: list[str],
    exposed: list[tuple[str, str]],
) -> tuple[list[SkillMount], list[str]]:
    """Decide which skills to mount; return `(mounts, problems)`.

    Team skills (`<docs>/.agents/skills/`) come first, then the opted-in repo
    skills in config order. A name already taken is reported, not mounted —
    the first claimant keeps it.
    """
    mounts: list[SkillMount] = []
    problems: list[str] = []
    taken: dict[str, str] = {}

    def add(name: str, source: Path, origin: str) -> None:
        if name in taken:
            problems.append(
                f"{WORKSPACE_SKILLS_DIR}/{name} ({origin}: name already "
                f"mounted from {taken[name]})"
            )
            return
        taken[name] = origin
        mounts.append(SkillMount(name, source, origin))

    for skill_dir in list_skill_dirs(root / docs_dir):
        add(skill_dir.name, skill_dir, f"team skill in {docs_dir}")

    for repo, skill in exposed:
        entry = f"{repo}/{skill}"
        if repo not in repo_names:
            problems.append(
                f"{EXPOSE_REPO_SKILLS_KEY}: {entry} (no repo named {repo!r} "
                "in this workspace)"
            )
            continue
        skill_dir = find_repo_skill(root / repo, skill)
        if skill_dir is None:
            problems.append(
                f"{EXPOSE_REPO_SKILLS_KEY}: {entry} (no such skill in "
                f"{repo}/.agents/skills/ or {repo}/.claude/skills/)"
            )
            continue
        add(skill, skill_dir, f"repo skill {entry}")
    return mounts, problems


def _link_destination(link: Path, base: Path) -> Path:
    """Return where a symlink points, lexically — dangling links included."""
    return Path(os.path.normpath(base / os.readlink(link)))


def _mount_origin(destination: Path, root: Path, docs_dir: str) -> str:
    """Classify a link destination: "docs", "repo", or "" (not a mount).

    A mount points at `<root>/<child>/<skill-root>/<name>`: one of the
    workspace's own repos or its docs repo, inside a skill root.
    """
    try:
        parts = destination.relative_to(root).parts
    except ValueError:
        return ""
    if len(parts) != 4 or parts[0].startswith("."):
        return ""
    if "/".join(parts[1:3]) not in SKILL_ROOTS:
        return ""
    return "docs" if parts[0] == docs_dir else "repo"


def load_skill_link_manifest(root: Path) -> set[str]:
    """Return the repo-skill link names a previous run created."""
    path = root / ".agents" / SKILL_LINKS_MANIFEST
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(data, list):
        return set()
    return {name for name in data if isinstance(name, str)}


def save_skill_link_manifest(root: Path, names: set[str]) -> None:
    """Record the repo-skill link names this run owns."""
    path = root / ".agents" / SKILL_LINKS_MANIFEST
    if not names:
        if path.exists():
            path.unlink()
        return
    path.write_text(
        json.dumps(sorted(names), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def sync_skill_mounts(
    root: Path, docs_dir: str, mounts: list[SkillMount]
) -> dict[str, list[str]]:
    """Make `.agents/skills/` hold exactly the planned mounts as symlinks.

    Ownership is read from where a link points, never from its name: a link
    into the docs repo's skills is a team-skill mount; a link into a repo's
    skills is one only when the manifest says this script made it. Anything
    else — a real directory, a file, a link elsewhere, a repo link the user
    made — is the user's and is never touched; a planned mount whose name it
    holds is reported as shadowed.

    Returns `{"created", "updated", "unmounted"}` report lines.
    """
    result: dict[str, list[str]] = {"created": [], "updated": [], "unmounted": []}
    skills_dir = root / WORKSPACE_SKILLS_DIR
    if not skills_dir.is_dir():
        return result
    root_real = root.resolve()
    skills_real = skills_dir.resolve()
    try:
        skills_real.relative_to(root_real)
    except ValueError:
        if mounts:
            result["unmounted"].append(
                f"{WORKSPACE_SKILLS_DIR}/ (resolves outside the workspace, to "
                f"{skills_real} — nothing mounted, so no link lands in a "
                "directory other projects share)"
            )
        return result

    manifest = load_skill_link_manifest(root)
    planned = {mount.name: mount for mount in mounts}
    owned: set[str] = set()

    def ours(link: Path) -> bool:
        # A mount keeps its source's name; a link renaming a skill is an
        # alias the user made.
        if not link.is_symlink():
            return False
        destination = _link_destination(link, skills_real)
        if destination.name != link.name:
            return False
        origin = _mount_origin(destination, root_real, docs_dir)
        return origin == "docs" or (origin == "repo" and link.name in manifest)

    for entry in sorted(skills_dir.iterdir()):
        if entry.name not in planned and ours(entry):
            entry.unlink()
            result["updated"].append(
                f"{WORKSPACE_SKILLS_DIR}/{entry.name} (removed: its source "
                "is gone or no longer exposed)"
            )

    for name, mount in planned.items():
        link = skills_dir / name
        wanted = Path(os.path.normpath(root_real / mount.source.relative_to(root)))
        target = Path(os.path.relpath(wanted, skills_real))
        label = f"{WORKSPACE_SKILLS_DIR}/{name} -> {wanted.relative_to(root_real)}/"
        if link.is_symlink():
            current = _link_destination(link, skills_real)
            if current == wanted:
                owned.add(name)
                continue
            if not ours(link):
                result["unmounted"].append(
                    f"{WORKSPACE_SKILLS_DIR}/{name} ({mount.origin}: shadowed "
                    f"by your symlink to {os.readlink(link)})"
                )
                continue
            link.unlink()
            verb = "updated"
        elif link.exists():
            kind = "directory" if link.is_dir() else "file"
            result["unmounted"].append(
                f"{WORKSPACE_SKILLS_DIR}/{name} ({mount.origin}: shadowed by "
                f"your local {kind} — remove it and re-run to use the shared one)"
            )
            continue
        else:
            verb = "created"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            result["unmounted"].append(
                f"{WORKSPACE_SKILLS_DIR}/{name} ({mount.origin}: symlink failed "
                f"— {exc})"
            )
            continue
        owned.add(name)
        result[verb].append(f"{label} ({mount.origin})")

    save_skill_link_manifest(
        root,
        {name for name in owned if not planned[name].origin.startswith("team")},
    )
    return result


def summarize_description(text: str, limit: int = INDEX_DESCRIPTION_CHARS) -> str:
    """Return the lead sentence of a skill description, at most `limit` chars."""
    text = re.sub(r"\s+", " ", text).strip()
    match = re.match(r"(.+?(?:[.!?](?=\s|$)|[。！？]))", text)
    lead = match.group(1) if match else text
    if len(lead) > limit:
        lead = lead[: limit - 1].rstrip() + "…"
    return lead


def build_repo_skill_index(
    root: Path, repo_names: list[str], mounted: set[str]
) -> str:
    """Return the Repo Skills index lines for AGENTS.md (indented, or "").

    `mounted` holds `"<repo>/<skill>"` entries that are also linked into
    `.agents/skills/`; they are marked so an agent loads them natively
    instead of reading the file by hand.
    """
    lines: list[str] = []
    for repo in sorted(repo_names, key=str.lower):
        for skill_dir in list_skill_dirs(root / repo):
            try:
                text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            _, description = parse_frontmatter(text)
            relative = skill_dir.relative_to(root).as_posix()
            entry = f"{repo}/{skill_dir.name}"
            mark = " — mounted, loads as a native skill" if entry in mounted else ""
            lead = summarize_description(description) or "(no description)"
            lines.append(
                f"  - `{entry}` — {lead} (`{relative}/SKILL.md`){mark}"
            )
    return "\n".join(lines)


def _agent_baseline(
    previous: dict[str, str] | None, baseline: dict[str, str]
) -> dict[str, str]:
    """Seed the agent baseline: last run's agent texts, updated in place.

    `install_agents` reads the old text per file and overwrites the entry
    with the new one, so the dict it returns into is the next baseline.
    Without a previous baseline the entries are absent and each agent file on
    disk counts as the previous template.
    """
    if previous is not None:
        baseline.update(
            {key: text for key, text in previous.items() if key.startswith("agents/")}
        )
    return baseline


def _record_merge(
    report: dict[str, list[str]],
    root: Path,
    unit: str,
    generated: str,
    merge_report: dict[str, list[str]],
) -> None:
    """Fold a section merge report into the run report; park conflicts."""
    report["kept"].extend(f"{unit} → {item}" for item in merge_report["kept"])
    if merge_report["conflicts"] or merge_report["review"]:
        write_pending(root, unit, generated)
    for key in ("conflicts", "review"):
        for item in merge_report[key]:
            report[key].append(
                f"{unit} → {item} (template: .agents/{PENDING_DIRNAME}/{unit})"
            )


def bootstrap_workspace(
    root: Path,
    docs_dir: str | None = None,
    dry_run: bool = False,
    lang: str | None = None,
    github_repos: bool | None = None,
    force: bool = False,
    express_commit_target: str | None = None,
) -> dict[str, list[str]]:
    """Bootstrap or update workspace infrastructure. Return a report.

    Design: every re-run is a three-way refresh (see the module docstring).
    Untouched generated units take the new template, user edits are kept,
    and units both sides changed are kept with the new template written to
    `.agents/init-pending/`. `--force` overwrites every generated unit.
    fullstack.json, docs dir content, scripts/, and .agents/skills/ are
    never overwritten.
    """
    report: dict[str, list[str]] = {
        "created": [],
        "updated": [],
        "skipped": [],
        "kept": [],
        "conflicts": [],
        "review": [],
        "unmounted": [],
    }

    project_name = root.name
    resolved_docs_dir = resolve_docs_dir(root, docs_dir)
    resolved_github = resolve_github_repos(root, github_repos)
    resolved_target = resolve_express_commit_target(root, express_commit_target)
    exposed = resolve_exposed_repo_skills(load_config(root))

    # --- Discover repos ---
    repos = discover_repos(root, resolved_docs_dir)
    if not repos:
        report["skipped"].append("No git repositories found in subdirectories")
        return report

    repo_infos = [analyze_repo(r) for r in repos]
    repos_table = build_repos_table(repo_infos)
    repo_names = [repo.name for repo in repos]
    mounts, mount_problems = plan_skill_mounts(
        root, resolved_docs_dir, repo_names, exposed
    )

    if dry_run:
        print(f"\n[dry-run] Found {len(repos)} repos:")
        for info in repo_infos:
            print(f"  - {info['name']} ({info['role']}, {info['tech_stack']})")
        print(f"\n[dry-run] Docs directory: {resolved_docs_dir}")
        print(f"[dry-run] GitHub repos: {resolved_github}")
        print(f"[dry-run] Express commit target: {resolved_target}")
        print("[dry-run] Skill mounts in .agents/skills/:")
        for mount in mounts:
            print(f"  - {mount.name} ({mount.origin})")
        for problem in mount_problems:
            print(f"  ! {problem}")
        print(f"\n[dry-run] Would generate repos table:\n{repos_table}")
        return report

    # --- Save config ---
    readme_lang = resolve_readme_lang(root, lang)
    config = load_config(root)
    config["docs_dir"] = resolved_docs_dir
    config["github_repos"] = resolved_github
    config["readme_lang"] = readme_lang
    config[COMMIT_TARGET_KEY] = resolved_target
    config.pop(LEGACY_COMMIT_TARGET_KEY, None)
    config.setdefault(EXPOSE_REPO_SKILLS_KEY, [])
    save_config(root, config)
    report["updated"].append(
        f"{CONFIG_FILENAME} (docs_dir: {resolved_docs_dir}, "
        f"github_repos: {resolved_github}, readme_lang: {readme_lang}, "
        f"{COMMIT_TARGET_KEY}: {resolved_target})"
    )
    previous = None if force else load_baseline(root)
    baseline: dict[str, str] = {}

    # --- Create-only directories (never overwrite contents) ---
    for dirname, desc in [
        (".agents/skills", "workspace-level skills"),
        (resolved_docs_dir, "shared documentation (independent repo)"),
        (f"{resolved_docs_dir}/changes", "work tracking container"),
        (f"{resolved_docs_dir}/changes/feat", "feature work tracking"),
        (f"{resolved_docs_dir}/changes/refactor", "refactor work tracking"),
        (f"{resolved_docs_dir}/changes/fix", "fix work tracking"),
        (f"{resolved_docs_dir}/changes/archive", "archived work"),
        (f"{resolved_docs_dir}/issues", "issue tracking"),
        (f"{resolved_docs_dir}/issues/archive", "archived issues"),
        ("scripts", "workspace-level scripts"),
    ]:
        if ensure_directory(root / dirname):
            report["created"].append(f"{dirname}/ ({desc})")

    # --- Init docs dir as git repo ---
    docs_path = root / resolved_docs_dir
    if not (docs_path / ".git").exists():
        subprocess.run(
            ["git", "init"], cwd=docs_path,
            capture_output=True, text=True, check=True,
        )
        report["created"].append(
            f"{resolved_docs_dir}/.git (initialized docs as independent repo)"
        )

    # --- Docs dir AGENTS.md (three-way by section; the lockstep pointer
    # is added when missing, so a workspace predating the rule still gets it)
    docs_agents = docs_path / "AGENTS.md"
    docs_unit = f"{resolved_docs_dir}/AGENTS.md"
    docs_generated = generate_docs_agents_md(resolved_docs_dir)
    baseline[docs_unit] = docs_generated
    if not docs_agents.exists():
        docs_agents.write_text(docs_generated, encoding="utf-8")
        report["created"].append(docs_unit)
    else:
        existing = docs_agents.read_text(encoding="utf-8")
        if force:
            patched = docs_generated
        else:
            merged, merge_report = merge_agents_md_report(
                existing,
                docs_generated,
                previous.get(docs_unit) if previous is not None else None,
                add_missing_without_baseline=False,
            )
            patched = inject_docs_lockstep(
                merged if merged.strip() != existing.strip() else existing
            )
            _record_merge(report, root, docs_unit, docs_generated, merge_report)
        if patched != existing:
            docs_agents.write_text(patched, encoding="utf-8")
            report["updated"].append(f"{docs_unit} (refreshed)")

    # --- .agents/agents/ (three-way per agent file) ---
    outcomes: dict[str, str] = {}
    agent_names, pruned_agents = install_agents(
        root,
        project_name,
        baseline=_agent_baseline(previous, baseline),
        outcomes=outcomes,
        force=force,
    )
    for name, outcome in outcomes.items():
        unit = f".agents/agents/{name}.md"
        if outcome in ("created", "updated"):
            report["updated"].append(unit)
        elif outcome == "kept":
            report["kept"].append(unit)
        elif outcome == "conflict":
            report["conflicts"].append(
                f"{unit} → .agents/{PENDING_DIRNAME}/agents/{name}.md"
            )
    if pruned_agents:
        report["updated"].append(
            ".agents/agents/ (removed stale agents: "
            f"{', '.join(n + '.md' for n in pruned_agents)})"
        )

    # --- Tool-specific agent and skill symlinks ---
    report["updated"].extend(create_agent_symlinks(root))
    report["updated"].extend(create_skill_symlinks(root))

    # --- Team skills and opted-in repo skills, mounted as symlinks ---
    mount_report = sync_skill_mounts(root, resolved_docs_dir, mounts)
    report["created"].extend(mount_report["created"])
    report["updated"].extend(mount_report["updated"])
    report["unmounted"].extend(mount_problems + mount_report["unmounted"])
    skills_dir = root / WORKSPACE_SKILLS_DIR
    mounted_repo_skills = {
        f"{repo}/{skill}"
        for repo, skill in exposed
        if (skills_dir / skill).is_symlink()
        and (skills_dir / skill).resolve()
        == (find_repo_skill(root / repo, skill) or root).resolve()
    }
    repo_skill_index = build_repo_skill_index(root, repo_names, mounted_repo_skills)

    # --- AGENTS.md (three-way by section / bullet / repo row) ---
    agents_md_path = root / "AGENTS.md"
    new_agents_md = upgrade_legacy_skill_commands(
        generate_agents_md(
            project_name,
            repos_table,
            resolved_docs_dir,
            repo_skill_index=repo_skill_index,
        )
    )
    baseline["AGENTS.md"] = new_agents_md
    if not force and agents_md_path.exists():
        existing = agents_md_path.read_text(encoding="utf-8")
        merged, merge_report = merge_agents_md_report(
            existing,
            new_agents_md,
            previous.get("AGENTS.md") if previous is not None else None,
        )
        merged = upgrade_legacy_skill_commands(merged)
        if merged.strip() != existing.strip():
            agents_md_path.write_text(merged, encoding="utf-8")
            report["updated"].append("AGENTS.md (merged three-way)")
        _record_merge(report, root, "AGENTS.md", new_agents_md, merge_report)
    else:
        agents_md_path.write_text(new_agents_md, encoding="utf-8")
        report["updated"].append("AGENTS.md")

    # --- README.md (three-way as a whole file) ---
    readme_path = root / "README.md"
    readme_generated = generate_readme(project_name, resolved_docs_dir, readme_lang)
    baseline["README.md"] = readme_generated
    existing_readme = (
        readme_path.read_text(encoding="utf-8") if readme_path.is_file() else None
    )
    if force:
        readme_text, readme_outcome = readme_generated, "updated"
    else:
        # No baseline means no record of what this script wrote: a README
        # on disk may be the user's own, so it is never treated as an old
        # template (that would overwrite it). It is kept and the template
        # parked, like every other unit without a baseline.
        readme_previous = (
            previous.get("README.md") if previous is not None else None
        )
        readme_text, readme_outcome = three_way(
            existing_readme, readme_previous, readme_generated
        )
    if readme_text != existing_readme:
        readme_path.write_text(readme_text, encoding="utf-8")
        report["updated"].append("README.md")
    elif readme_outcome == "kept":
        report["kept"].append("README.md")
    elif readme_outcome == "conflict":
        write_pending(root, "README.md", readme_generated)
        report["conflicts" if previous is not None else "review"].append(
            f"README.md (template: .agents/{PENDING_DIRNAME}/README.md)"
        )

    save_baseline(root, baseline)
    reported = " ".join(report["conflicts"] + report["review"])
    for pending in list_pending(root):
        if pending not in reported:
            report["conflicts"].append(
                f"{pending} (still waiting from an earlier run — merge it by "
                "hand, then delete the file)"
            )

    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def format_report(report: dict[str, list[str]]) -> str:
    """Format the bootstrap report for display."""
    sections = [
        ("created", "Created:", "+"),
        ("updated", "Refreshed:", "~"),
        ("kept", "Kept your edits:", "="),
        ("conflicts", "Needs a by-hand merge (template changed AND you edited):", "!"),
        (
            "review",
            "Differs from the current template — first run with a baseline, "
            "review once (your edit, or an update this workspace missed?):",
            "?",
        ),
        (
            "unmounted",
            "Skills not mounted (shadowed, misconfigured, or link failed):",
            "*",
        ),
        ("skipped", "Unchanged:", "-"),
    ]
    lines = []
    for key, title, mark in sections:
        items = report.get(key) or []
        if items:
            lines.append(title)
            lines.extend(f"  {mark} {item}" for item in items)
    return "\n".join(lines)


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Initialize or update a multi-repo fullstack workspace.",
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=".",
        help="Workspace root directory (default: current directory)",
    )
    parser.add_argument(
        "--docs-dir",
        default=None,
        help=(
            "Name of the shared documentation directory "
            "(default: value from fullstack.json, or 'central-docs')"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without making changes",
    )
    parser.add_argument(
        "--lang",
        default=None,
        choices=["en", "zh"],
        help=(
            "Language for generated README.md ('en' or 'zh'). Saved to "
            "fullstack.json; omit it on re-runs to keep the saved language."
        ),
    )
    parser.add_argument(
        "--github",
        action="store_true",
        default=None,
        help="Mark repos as GitHub / GitHub Enterprise hosted (enables PR creation in fullstack-apply)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help=(
            "Overwrite every generated file with the template, discarding "
            "edits (default: three-way refresh)"
        ),
    )
    parser.add_argument(
        "--no-github",
        action="store_true",
        default=False,
        help="Mark repos as NOT GitHub hosted (disables PR creation in fullstack-apply)",
    )
    parser.add_argument(
        "--express-commit-target",
        default=None,
        choices=list(COMMIT_TARGETS),
        help=(
            "Where fullstack-express recommends committing: 'branch' (feature "
            "branch + PR, default) or 'trunk' (straight to the default branch). "
            "Express still asks; fullstack-apply always branches. Saved to "
            "fullstack.json."
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Output report as JSON",
    )

    args = parser.parse_args()
    root = Path(args.root).resolve()

    if not root.is_dir():
        print(f"Error: {root} is not a directory", file=sys.stderr)
        sys.exit(1)

    github_repos: bool | None = None
    if args.github:
        github_repos = True
    elif args.no_github:
        github_repos = False

    try:
        report = bootstrap_workspace(
            root,
            docs_dir=args.docs_dir,
            dry_run=args.dry_run,
            lang=args.lang,
            github_repos=github_repos,
            force=args.force,
            express_commit_target=args.express_commit_target,
        )
    except WorkspaceConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.json_output:
        print(json.dumps(report, indent=2))
    else:
        print(f"\nWorkspace: {root}")
        print(f"{'=' * 60}")
        print(format_report(report))
        print()


if __name__ == "__main__":
    main()
