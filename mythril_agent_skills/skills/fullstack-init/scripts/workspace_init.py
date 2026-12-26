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
repo) and opted-in repo skills. `fullstack.py`, the workspace's
command-line tool, is copied from this skill and replaced on every run.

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
import re
import subprocess
import sys
from pathlib import Path

# Bundled copy beside this script — skills never import across skill dirs.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_skills import parse_frontmatter  # noqa: E402
from secret_store import (  # noqa: E402
    SECRETS_ID_KEY,
    bind,
    create_store,
    default_store_root,
    new_workspace_id,
    orphaned_store_for,
    protect_store,
)
from secret_store import workspace_id as saved_secrets_id  # noqa: E402
from skill_paths import resolve_skill_script, skill_command  # noqa: E402,F401
from workspace_core import (  # noqa: E402
    CONFIG_FILENAME,
    DEFAULT_DOCS_DIR,
    EXPOSE_REPO_SKILLS_KEY,
    MOUNTED_MARK,
    MOUNTED_NAME_MARK,
    WORKSPACE_SKILLS_DIR,
    WorkspaceConfigError,
    discover_repos,
    is_link,
    link_directory,
    list_skill_dirs,
    load_config,
    mounted_repo_skills,
    plan_skill_mounts,
    resolve_exposed_repo_skills,
    save_config,
    sync_skill_mounts,
)
from workspace_migrations import (  # noqa: E402
    LAYOUT_VERSION,
    LAYOUT_VERSION_KEY,
    MIGRATED,
    check_not_newer,
    pending as pending_migrations,
    stored_version,
    run_migrations,
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

COMMIT_TARGET_KEY = "express_commit_target"
COMMIT_TARGETS = ("branch", "trunk")

# Agent manifest lives beside the generated agents; subagent discovery
# globs `*.md`, so the dot-file stays invisible to it.
AGENT_MANIFEST_NAME = ".generated-agents.json"
BASELINE_FILENAME = ".fullstack-init-baseline.json"
PENDING_DIRNAME = "init-pending"

# The index line in AGENTS.md carries only the lead of a description: the
# full text is one `SKILL.md` read away, and every session loads AGENTS.md.
INDEX_DESCRIPTION_CHARS = 160
# Above this many repo skills the index lists names only, one line per repo:
# a name is enough to find the repo, and `repo_skills.py` prints the rest.
INDEX_MAX_DESCRIBED_SKILLS = 40


# ---------------------------------------------------------------------------
# Config persistence (fullstack.json is the ONLY persistent state)
# ---------------------------------------------------------------------------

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
    """Determine if repos use GitHub: CLI arg > saved config > False.

    A saved value must be a JSON boolean. Anything else (a hand-edited
    `"false"` string is truthy) is refused rather than coerced, so a typo
    never silently turns on PRs through `gh`.
    """
    if cli_github is not None:
        return cli_github
    saved = load_config(root).get("github_repos")
    if saved is None:
        return False
    if not isinstance(saved, bool):
        raise WorkspaceConfigError(
            f"github_repos {saved!r} in {CONFIG_FILENAME} is invalid: use "
            "true or false without quotes (or pass --github / --no-github)."
        )
    return saved


def resolve_express_commit_target(
    root: Path, cli_target: str | None
) -> str | None:
    """Determine where express commits: CLI > saved > None (nobody chose).

    `branch` — a feature branch and a PR; `trunk` — straight to each repo's
    default branch. Express uses a saved value without asking, so an
    unchosen one stays None and is never written to the config: express
    then asks. fullstack-apply always branches. A saved value outside the
    two is refused rather than replaced, so a typo never silently changes
    where code is committed.
    """
    if cli_target is not None:
        if cli_target not in COMMIT_TARGETS:
            raise WorkspaceConfigError(
                f"Invalid express commit target {cli_target!r}: "
                "use 'branch' or 'trunk'."
            )
        return cli_target
    saved = load_config(root).get(COMMIT_TARGET_KEY)
    if saved is None:
        return None
    if saved not in COMMIT_TARGETS:
        raise WorkspaceConfigError(
            f"{COMMIT_TARGET_KEY} {saved!r} in {CONFIG_FILENAME} is invalid: use "
            "'branch' or 'trunk' (or pass --express-commit-target)."
        )
    return str(saved)


# ---------------------------------------------------------------------------
# Repo discovery and analysis
# ---------------------------------------------------------------------------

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


DOCS_LOCKSTEP_BULLET = (
    "- **Docs-Code Lockstep**: these documents record why the code looks the\n"
    "  way it does, and they move with it. The rule — owner lookup\n"
    "  (`plan_lint.py --find <path-or-symbol>`), which documents a change must\n"
    "  update, and when a small change runs as an express item (one record.md) —\n"
    "  lives in one place: the workspace root `AGENTS.md` →\n"
    "  *Docs-Code Lockstep (MANDATORY)*."
)

# Skill-owned: written into the workspace AGENTS.md verbatim on every run.
WORKSPACE_SECRETS_SECTION = """\
## Workspace Secrets (MANDATORY)

Credentials for this workspace live in a per-user store outside it, filled
in by the user. Use them only through `python3 fullstack.py secrets` (run
from the workspace root), whose commands never print a value. No value may
enter the conversation: not your output, a command you write, a file you
read, or a message.

- **Never read the store or a value**: no cat / Read / grep / copy of the
  store (`mythril-skills/secrets/` in the user data directory), no
  `echo $KEY`, `env`, `printenv`, or encoding a value. Never ask the user to
  paste a value into the chat. If they do, do not repeat it: say it is now
  in the transcript and suggest storing it with `secrets set` and rotating
  it.
- **Need a credential**: `secrets list` shows what exists (names, set or
  empty, lengths). For a missing one, add placeholders and hand over:
  `secrets require <group> KEY... --note "<where to find it>"`, then ask the
  user to run `python3 fullstack.py secrets edit` (or `manage`) in their
  terminal and tell you when done. Confirm with
  `secrets check <group> [KEY...]` (`STATUS=PASS`). One group per service or
  environment (`wechat-pay`, `db.dev`); `db.dev` inherits `db`.
- **Use a value** — the command carries `$KEY` or a placeholder, never the
  value:

  | Need | Command |
  |---|---|
  | A process reads env vars | `secrets run <group>[,<group>] -- <command>`; in a shell line, `sh -c '... "$KEY" ...'` |
  | A tool reads a file | `secrets run <group> --file KEY -- <tool> --key-file {file:KEY}` (private temp file, deleted after) |
  | A tool reads stdin | `secrets run <group> --stdin KEY -- gh secret set KEY` |
  | An app reads a dotenv file at startup | `secrets env-file <group> <repo>/<path>`; the path must be git-ignored |

  `run` redacts stored values from the command's output. That is a safety
  net, not a way to look at a value.
- **Files that may hold values** — every `FILE=` line of `secrets list`,
  `.env*` files, app logs, Playwright `storageState` files — are read only
  with `secrets cat <path>` (values redacted) or `secrets check-file <path>`.
  Never open a trace or archive that recorded a typed password.
- **Browser logins**: a test reads `process.env.<KEY>` and runs under
  `secrets run`. Never type a password through a browser-driving tool call:
  log in once with a script under `secrets run` that saves a git-ignored
  `storageState`, then load that state.
- **Before committing** in a repo: `secrets scan --staged <repo>` must print
  `STATUS=PASS`.
- `manage`, `set` and `edit` are the user's: they need a terminal and refuse
  to run for you. Never fake one.
"""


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
            "since).\n  A skill's file is "
            "`<repo>/.agents/skills/<skill>/SKILL.md` unless its line\n  says "
            f"otherwise:\n\n{repo_skill_index}\n"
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

- **Shared documentation**: Cross-cutting docs live in `{docs_dir}/`
  (its own git repo — NOT managed by the workspace git).
- **Scripts**: Workspace-level automation lives in `scripts/`.
- **Agent delegation**: Workspace-level agents live in `.agents/agents/`.
  When working inside a specific repo that has its own `.agents/agents/`,
  prefer using the repo-level agents for that repo's code.
- **Repo Skills**: a repo's private skills live in `<repo>/.agents/skills/`
  or `<repo>/.claude/skills/` (on a name clash the `.agents/` one wins)
  and are invisible to the agent's skill tool from the workspace root.
  Before starting work in a repo (editing code or answering a domain
  question), run the index command below and read the `SKILL.md` of each
  skill whose description matches the task:

  ```bash
  {repo_skills_cmd}
  ```

  Treat a matching skill as binding instructions and run its commands
  from the repo root. Do not bulk-load non-matching skills. Do not
  repeat what is still in your context: neither the command for the same
  repo nor a `SKILL.md` you have read. Name the repo
  the way the user said it: the script resolves a bare directory name
  against this workspace first and a sibling workspace next, so ask for a
  path only when it answers `AMBIGUOUS_REPO`.
{repo_skills_note}{repo_skill_listing}
- **Team Skills**: team-wide skills live in
  `{docs_dir}/.agents/skills/<name>/`, versioned with the docs repo, and
  `fullstack-init` mounts each into `.agents/skills/` so it loads as a
  native skill. Add a new one there and re-run `fullstack-init` — a real
  directory in `.agents/skills/` is local to this machine and shadows a
  team skill of the same name. A repo skill safe to run from the
  workspace root is mounted with `python3 fullstack.py skills`, an
  interactive picker the user runs in a terminal (it maintains
  `expose_repo_skills` in `fullstack.json`).
- **Knowledge Graph (graphify)**: check whether a repo has a
  `graphify-out/` graph with `{graphify_cmd}` — not Glob or other file
  search, which can skip the gitignored directory. When it exists, run from
  the repo root: `graphify callers NAME`, `graphify affected NAME` or
  `graphify tests NAME` for who uses a symbol and what a change reaches, and
  `graphify query "<question>"` for an unfamiliar module. For a known name,
  path or error text, grep is cheaper. The graph locates code; confirm in
  source, and when it finds nothing grep the name before concluding that
  nothing uses it. Run `graphify update` there after changing files.

## Work Tracking

Cross-repo work lives in a work directory under `{docs_dir}/changes/`:

| Category | Directory | Branch prefix | Use for |
|----------|-----------|--------------|---------|
| Feature | `{docs_dir}/changes/feat/<name>/` | `feat/` | New features, capabilities |
| Refactor | `{docs_dir}/changes/refactor/<name>/` | `refactor/` | Code restructuring, tech debt |
| Fix | `{docs_dir}/changes/fix/<name>/` | `fix/` | Bug fixes, issue resolution |

- **Planned item** (`fullstack-propose` → `fullstack-apply`): four
  documents — `analysis.md` (design, root cause), `plan.md` (Summary with
  the item's current status, tasks, Success Criteria, Code Map),
  `progress.md` (dated log), `review.md` (findings, Evidence table).
- **Express item** (`fullstack-express`): a light change with no contract
  change — in one repo or several — keeps a single `record.md` instead.
- **Archive**: a finished item moves to
  `{docs_dir}/changes/archive/YYYY-MM-DD-<type>-<name>/`
  (`fullstack-archive`). Work directories are never deleted.
- **Issues**: a problem not yet ready to become a work item is recorded
  under `{docs_dir}/issues/YYYY-MM-DD-<name>/` (`fullstack-issue-create`)
  and closed into `issues/archive/` (`fullstack-issue-archive`) only once
  the fix is verified or the user accepts an unresolved close.
- The `{docs_dir}/` repo has no feature branches: tracking docs are
  committed straight to its main branch.

## Docs-Code Lockstep (MANDATORY)

A work item's documents record *why* its code looks the way it does; code
that moves without them leaves the next reader implementing against a spec
that is no longer true. Before editing code in this workspace — whether or
not a fullstack skill is running — decide which path the change takes.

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
   | An active work item owns the code — a planned one (its directory holds `plan.md`) | Follow-up on that item (`fullstack-apply`): update the documents the change invalidates (table below) and record a code-review round |
   | An active express item owns the code (its directory holds only `record.md`) | Follow-up on that item (`fullstack-express`): one independent code review, then update `record.md` in the same pass |
   | No active owner (none, or only an archived one), and the change is light: a bug whose root cause is established with evidence, or a specified small feature or refactor; in one repo or several; no cross-repo contract, persisted data / schema, or external API change | Express (`fullstack-express`). The user may choose a traceless fix instead (record recommended): no work item; the commit message carries what changed, why, and how it was verified |
   | Anything else | Ask whether to open a work item (`fullstack-propose`); never edit silently because "no doc applies". An archived item is never reopened — new work on its scope is a new item |

3. **Keep an active item's documents in step**, in the same pass as the
   code:

   | What the change did | Must change |
   |---|---|
   | any code edit | `progress.md` — new dated entry |
   | moved a responsibility, changed a call order, added or removed a component, altered a frozen contract | `analysis.md` — rewrite the affected section and its diagram; never append a note that contradicts the body |
   | touched behavior a Success Criterion covers | `plan.md` criterion + its `review.md` Evidence row |
   | touched a file the Code Map does not list | `plan.md` Code Map row |
   | changed where the item stands | `plan.md` §Summary — the only place its status is written |
   | was reviewed or verified | `review.md` — a compact round: findings and verdict |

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
   Errors (a criterion with no Evidence row, a missing Code Map, a
   dangling task id) block; warnings should be fixed but do not.

{WORKSPACE_SECRETS_SECTION}
## Branch Naming Convention

When implementing work items, create branches in each affected repo:

| Category | Without Jira | With Jira |
|----------|-------------|-----------|
| Feature | `feat/Import-Export` | `feat/XYZ-706/Import-Export` |
| Refactor | `refactor/Refine-Models` | `refactor/XYZ-707/Refine-Models` |
| Fix | `fix/iPad-Ble-Not-Working` | `fix/XYZ-708/iPad-Ble-Not-Working` |

Branch names use Title-Case-With-Hyphens for the descriptive part.

## Documentation Diagrams (Mermaid Compatibility)

Mermaid in any Markdown file here must render on **Mermaid 10.2.3** — the
version older GitHub Enterprise, Confluence, and many wikis ship. Newer
syntax renders as `Syntax error in text`.

- Use `flowchart`, `sequenceDiagram`, `classDiagram`, `stateDiagram-v2`,
  `erDiagram`, or `gantt` with basic shapes. Avoid beta diagrams
  (`block-beta`, `quadrantChart`, `xychart-beta`, `sankey-beta`,
  `architecture-beta`, ...), `@{{ shape: ... }}` nodes, the ELK renderer,
  sequence `box` groups, and `classDiagram` namespaces.
- Wrap any edge label, node label, or subgraph title containing `(`, `)`,
  `[`, `]`, `{{`, or `}}` in double quotes: `A -->|"step (x)"| B`. An
  unquoted edge label with parentheses is the most common failure. Break
  lines with `<br/>`, never `\\n`.
- Lint every Markdown file with Mermaid blocks before declaring it done,
  and fix each `ERROR:` line:

  ```bash
  {mermaid_cmd}
  ```

  The full rules are `MERMAID-RULES.md`, bundled with `fullstack-propose`,
  `fullstack-apply`, and `user-journey`.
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
    - Bullets only the workspace has are user territory and stay as written
      — unless the template dropped a bullet it used to ship and the
      workspace copy still matches the baseline, which removes it.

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
    generated_titles = {title for title, _ in generated_blocks if title}
    removals = {
        title
        for title, text in existing_text.items()
        if title not in generated_titles
        and title in baseline_blocks
        and text.strip() == baseline_blocks[title].strip()
    }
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

    if not replacements and not appends and not removals:
        return existing_section, conflicts, review

    out: list[str] = []
    cursor = 0
    for title, start, end in blocks:
        out.extend(lines[cursor:start])
        original = lines[start:end]
        if title in removals:
            pass
        elif title in replacements:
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
) -> tuple[str, list[str], list[str]]:
    """Merge the Repositories section row by row.

    Returns `(section, kept repos, removed rows)`; a removed row the user had
    edited is quoted, so a renamed or parked repo does not lose its
    description unnoticed.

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
        return generated_section, [], []
    generated_names = _repo_rows(generated_section)
    removed: list[str] = []
    for name, old in existing_rows.items():
        if name in generated_names:
            continue
        line = f"removed {name} (no longer in the workspace)"
        base = baseline_rows.get(name)
        if base is None or _row_cells(old) != _row_cells(base):
            line += f"; the row you had edited: {old}"
        removed.append(line)
    table_end = table_start
    while table_end < len(existing_lines) and existing_lines[
        table_end
    ].strip().startswith("|"):
        table_end += 1
    merged = existing_lines[:table_start] + header + rows + existing_lines[table_end:]
    return "\n".join(merged), kept, removed


# Sections whose text belongs to the skill, not the workspace: replaced
# wholesale on every run, because a merged copy keeps dead commands alive.
SKILL_OWNED_SECTIONS = frozenset(
    {
        "Docs-Code Lockstep (MANDATORY)",
        "Documentation Diagrams (Mermaid Compatibility)",
        "Workspace Secrets (MANDATORY)",
    }
)

# Skill-owned sections the template no longer ships. Their text always
# came from the template — a user edit was overwritten on every run — so
# a re-run removes them even when no baseline can prove them untouched.
RETIRED_SKILL_OWNED_SECTIONS = frozenset({"Directory Structure"})


def merge_agents_md_report(
    existing: str,
    generated: str,
    baseline: str | None = None,
    add_missing_without_baseline: bool = True,
) -> tuple[str, dict[str, list[str]]]:
    """Three-way merge of a Markdown file by H2 section.

    Used for the workspace `AGENTS.md` and the docs-directory `AGENTS.md`.
    Returns the merged text and a report with `updated`, `kept`, `removed`
    (repo rows), `conflicts`, and `review` lists naming the units involved. `review`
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
      section the template dropped and the user never edited, or a retired
      skill-owned section (`RETIRED_SKILL_OWNED_SECTIONS`).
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
        "removed": [],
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
            body, kept_rows, removed_rows = _merge_repositories(
                existing_map[key], gen_body, baseline_map.get(key)
            )
            report["kept"].extend(f"Repositories → {name}" for name in kept_rows)
            report["removed"].extend(f"Repositories → {row}" for row in removed_rows)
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
        if key not in generated_keys and (
            key in RETIRED_SKILL_OWNED_SECTIONS
            or (
                key in baseline_map
                and body.strip() == baseline_map[key].strip()
            )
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
2. Check the affected repos, branches, and git state
3. Start — or ask first, when something needs your decision (uncommitted
   files, another branch checked out, a difference from the plan)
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
and the commit message is the record. Where it commits — a feature branch
with a PR, or straight to the repo's default branch (trunk-based) — comes
from `express_commit_target` in `fullstack.json` (see Workspace Config);
until you set it, express asks each time.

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
├── fullstack.py       # Workspace command-line tool (replaced on every init)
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
keeps your values and adds new keys with their defaults
(`express_commit_target` has none). Edit the file, or re-run init with the
flag:

| Key | Values (default first; `docs_dir` shows this workspace's) | Meaning | Flag |
|---|---|---|---|
| `docs_dir` | `{docs_dir}` | The shared docs repo directory (renaming is manual) | `--docs-dir` |
| `github_repos` | `false` / `true` | Open PRs with `gh` | `--github` / `--no-github` |
| `readme_lang` | `en` / `zh` | Language of this README | `--lang` |
| `express_commit_target` | not set / `branch` / `trunk` | Where `fullstack-express` commits: a feature branch + PR, or straight to the default branch (no PR). Set, it is used without asking; not set, express asks each time. `fullstack-apply` always branches | `--express-commit-target` |
| `expose_repo_skills` | `[]` / `["api/db-migrate"]` | Repo skills to mount into `.agents/skills/` as native workspace skills (see *Skills*) | — (`python3 fullstack.py skills`) |
| `secrets_id` | generated | Which secrets store belongs to this workspace (see *Secrets*). Do not change it; a copied workspace is offered a split in `secrets manage` | — |
| `layout_version` | set by init | The last layout migration this workspace has had. Do not change it: re-running `fullstack-init` migrates an older workspace, and the other skills ask for that when it is behind | — |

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
| `<repo>/.agents/skills/<name>/` or `<repo>/.claude/skills/<name>/` (`.agents/` wins on a name clash) | The repo's team | Listed in `AGENTS.md` (*Repo Skills*) and read on demand; mounted natively only when you choose it with `python3 fullstack.py skills` |

`.claude/skills` is linked to `.agents/skills`, so Claude Code sees the
same set. Write a skill that spans repos into `{docs_dir}/.agents/skills/`
and re-run `fullstack-init` (teammates re-run it after pulling a new one).
A local directory with the same name as a team skill wins; init reports it
and never overwrites it.

`./fullstack.py skills` (or `python3 fullstack.py skills`) lists the repos
that have skills, then the skills of the one you pick: tick with Space, save with Enter. The config,
the links, and the marks in `AGENTS.md` are updated at once. Mount a skill
only when it works from the workspace root; start a new agent session
afterwards. When a source skill is deleted, the next run of this command or
of init removes its link. On Windows use `python` instead of `python3`;
without symlink rights junctions are used, so re-run init after moving the
workspace.

## Secrets

Credentials the AI agent must use but never see (API keys, passwords,
tokens) live in a per-user store **outside** the workspace, created by
`fullstack-init`: `<data dir>/mythril-skills/secrets/<secrets_id>/credentials.ini`
(macOS `~/Library/Application Support`, Linux `~/.local/share`, Windows
`%APPDATA%`). `secrets_id` in `fullstack.json` ties it to this workspace, so
moving the workspace keeps it.

| You (in a terminal) | The agent |
|---|---|
| `python3 fullstack.py secrets edit` — open the store in nvim / vim, with no swap, undo, or viminfo copies | `secrets list`, `secrets check <group>` — names, set or empty, lengths |
| `python3 fullstack.py secrets set <group> <KEY>` — type one value, hidden | `secrets require <group> KEY...` — adds empty keys for you to fill |
| `python3 fullstack.py secrets manage` — every workspace's store: add, change, delete, copy a value, show one for 5 s | `secrets run <group> -- <command>` — values as environment variables, output redacted |
| | `secrets env-file <group> <repo>/<file>` — for apps that read a dotenv file; the file must be git-ignored |
| | `secrets cat`, `check-file`, `scan --staged <repo>` — read files and check commits without showing values |

One `[group]` per service or environment; `KEY` is the environment
variable name; a dotted group inherits (`[db.dev]` starts from `[db]`):

```ini
[wechat-pay]
# comments go on their own line
WECHAT_VIRTUAL_APP_ID = wxXXXXXXXXXXXXXXXX
WECHAT_VIRTUAL_OFFER_ID =

[db]
DB_USER = app

[db.dev]
DB_PASSWORD = dev-only-password
```

The usual flow: the agent needs a credential, adds empty keys with
`require`, and tells you the group; you fill them with `edit` and say so;
the agent checks and uses them. Never paste a value into the chat. For
browser tests, the test reads `process.env.<KEY>` and runs under
`secrets run`.

Protection: agent commands never print a value; `.claude/settings.json`
denies Claude Code reading the store and every file `env-file` writes (in
every permission mode, and for shell commands when its sandbox is on);
`AGENTS.md` gives every agent the rules. This guards against accidents, not
against an agent set on reading the file. When the project ends, delete
its store with `skills-secrets` (from `pip install mythril-agent-skills`).

## Work Tracking

Every cross-repo work item gets its own directory under
`{docs_dir}/changes/<type>/`:

```
{docs_dir}/changes/<type>/<work-name>/
├── analysis.md        # Technical analysis (why and how)
├── plan.md            # Summary (current status), repos, Success Criteria, tasks
├── progress.md        # Dated change log
└── review.md          # Evidence table, review findings and how each ended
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
2. 检查受影响的仓库、分支和 git 状态
3. 直接开始；只有需要你决定时才先问（有未提交的文件、停在别的分支、和方案不一致）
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
提交信息就是记录。提交到哪里（开功能分支并提 PR，或直接提交到仓库的默认分支，即主干
开发）由 `fullstack.json` 的 `express_commit_target` 决定（见「工作区配置」）；没设置时
每次都会问。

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
├── fullstack.py       # 工作区命令行工具（每次 init 都会更新）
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

`fullstack.json` 保存工作区设置。重新运行 `fullstack-init` 时已有的值保持不变，新增的
配置项会补上默认值（`express_commit_target` 没有默认值）。可以直接编辑这个文件，也可以
带参数重新运行 init：

| 配置项 | 取值（第一个为默认；`docs_dir` 为本工作区的值） | 含义 | 参数 |
|---|---|---|---|
| `docs_dir` | `{docs_dir}` | 共享文档仓库目录（改名需手动操作） | `--docs-dir` |
| `github_repos` | `false` / `true` | 是否用 `gh` 创建 PR | `--github` / `--no-github` |
| `readme_lang` | `en` / `zh` | 本 README 的语言 | `--lang` |
| `express_commit_target` | 未设置 / `branch` / `trunk` | `fullstack-express` 提交到哪里：开功能分支并提 PR，或直接提交到默认分支（不提 PR）。设置后直接采用、不再询问；未设置时每次都问。`fullstack-apply` 总是开分支 | `--express-commit-target` |
| `expose_repo_skills` | `[]` / `["api/db-migrate"]` | 要挂载到 `.agents/skills/`、作为工作区原生技能使用的仓库技能（见“技能”一节） | —（`python3 fullstack.py skills`） |
| `secrets_id` | 自动生成 | 本工作区对应哪个凭证存储（见“凭证”一节）。不要修改；复制出来的工作区会在 `secrets manage` 里提示拆分 | — |
| `layout_version` | 由 init 写入 | 本工作区已完成的最后一次布局迁移。不要修改：重新运行 `fullstack-init` 会迁移旧工作区，版本落后时其他技能也会提示你这样做 | — |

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
| `<repo>/.agents/skills/<name>/` 或 `<repo>/.claude/skills/<name>/`（同名时以 `.agents/` 为准） | 该仓库的团队 | 列在 `AGENTS.md`（*Repo Skills*）里按需读取；只有用 `python3 fullstack.py skills` 选中的才挂载为原生技能 |

`.claude/skills` 链接到 `.agents/skills`，Claude Code 看到的是同一套技能。
跨多个仓库的技能写到 `{docs_dir}/.agents/skills/`，然后重新运行 `fullstack-init`
（队友拉取到新技能后也重新运行一次）。本地目录和团队技能同名时，本地的优先；
init 只报告，不会覆盖。

`./fullstack.py skills`（或 `python3 fullstack.py skills`）先列出有技能的仓库，选一个再勾选要挂载的技能：空格勾选，
回车保存。配置、链接和 `AGENTS.md` 里的标记会一起更新。只挂载能在工作区根目录下正常
运行的技能；改完后新开一个 agent 会话才会加载。源技能被删除后，下次运行这个命令或 init
时会清掉失效的链接。Windows 上用 `python` 代替 `python3`；没有创建 symlink 的权限时会改用
目录联接（junction），移动工作区后要重新运行 init。

## 凭证

AI agent 需要使用、但不能看到的凭证（API key、密码、token）存放在工作区**之外**的
用户级存储里，由 `fullstack-init` 创建：`<数据目录>/mythril-skills/secrets/<secrets_id>/credentials.ini`
（macOS 为 `~/Library/Application Support`，Linux 为 `~/.local/share`，Windows 为
`%APPDATA%`）。`fullstack.json` 里的 `secrets_id` 把它和本工作区绑定，移动工作区后照样可用。

| 你（在终端里） | agent |
|---|---|
| `python3 fullstack.py secrets edit`——用 nvim / vim 打开存储，不留 swap、undo、viminfo 副本 | `secrets list`、`secrets check <group>`——只看名字、是否已填、长度 |
| `python3 fullstack.py secrets set <group> <KEY>`——隐藏输入一个值 | `secrets require <group> KEY...`——加上空的 key 等你来填 |
| `python3 fullstack.py secrets manage`——管理所有工作区的存储：新增、修改、删除、复制值、临时查看 5 秒 | `secrets run <group> -- <命令>`——以环境变量传值，输出脱敏 |
| | `secrets env-file <group> <repo>/<文件>`——给读取 dotenv 文件的应用；文件必须被 git 忽略 |
| | `secrets cat`、`check-file`、`scan --staged <repo>`——读文件、检查提交，都不显示值 |

每个服务或环境一个 `[group]`；`KEY` 就是环境变量名；带点的组会继承（`[db.dev]` 以 `[db]` 为基础）：

```ini
[wechat-pay]
# 注释单独占一行
WECHAT_VIRTUAL_APP_ID = wxXXXXXXXXXXXXXXXX
WECHAT_VIRTUAL_OFFER_ID =

[db]
DB_USER = app

[db.dev]
DB_PASSWORD = dev-only-password
```

通常的流程：agent 需要凭证时，用 `require` 加上空 key 并告诉你是哪个组；你用 `edit`
填好后告诉它；agent 检查后直接使用。不要把值贴进对话。浏览器测试里，测试代码读取
`process.env.<KEY>`，并在 `secrets run` 下运行。

保护措施：agent 能用的命令从不输出值；`.claude/settings.json` 禁止 Claude Code 读取
存储以及 `env-file` 写出的每个文件（任何权限模式下都生效；开启 sandbox 后对 shell 命令也生效）；
`AGENTS.md` 把规则告诉每个 agent。这些措施防的是意外，防不住一个存心要读文件的 agent。
项目结束后，用 `skills-secrets`（`pip install mythril-agent-skills` 提供）删除它的存储。

## 工作跟踪

每个跨仓库工作项在 `{docs_dir}/changes/<type>/` 下都有自己的目录：

```
{docs_dir}/changes/<type>/<work-name>/
├── analysis.md        # 技术分析（为什么和怎么做）
├── plan.md            # 摘要（当前状态）、涉及哪些仓库、Success Criteria、任务
├── progress.md        # 按日期的变更记录
└── review.md          # 证据核验表、审查发现和每条的处理结果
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
- **Mermaid diagrams**: must render on Mermaid 10.2.3 — newer syntax
  shows as `Syntax error in text`. Quote any edge label containing
  parentheses (`A -->|"step (x)"| B`) and run `mermaid_lint.py` before
  committing. Full rules: the workspace root `AGENTS.md` →
  *Documentation Diagrams (Mermaid Compatibility)*.

## Work Tracking

Work items and issues created by the fullstack skills:

| Directory | Branch prefix | Use for |
|-----------|--------------|---------|
| `changes/feat/` | `feat/` | New features and capabilities |
| `changes/refactor/` | `refactor/` | Code restructuring, tech debt |
| `changes/fix/` | `fix/` | Bug fixes, issue resolution |
| `changes/archive/` | _(none)_ | Completed work, `YYYY-MM-DD-<type>-<name>/` |
| `issues/` | _(none)_ | Pre-work-item issue records, `YYYY-MM-DD-<name>/` (closed → `issues/archive/`, name unchanged) |

A planned item holds `analysis.md`, `plan.md`, `progress.md`, and
`review.md`; an express item (`fullstack-express`, a light change with no
contract change — in one repo or several) holds a single `record.md`.
Work directories and issues are **never deleted** — they are the
project's history. Do not modify docs created by other work items.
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

    Only names recorded in the manifest are candidates. Agent files written
    by the user under other names are never touched.
    """
    known = read_agent_manifest(target_dir)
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
    move — except on Windows without symlink rights (see `link_directory`). Returns "" when nothing changed — including a tool directory that
    is itself a symlink to `.agents`, which already reaches the target. A
    real directory at the link path is user content and is never replaced.
    """
    full_link = root / link_rel
    target_dir = root / target_rel
    expected = target_dir.resolve()
    if full_link.exists() and full_link.resolve() == expected:
        return ""

    if is_link(full_link):
        full_link.unlink()
    elif full_link.is_dir():
        hint = f"; {occupied_hint}" if occupied_hint else ""
        return f"{link_rel}/ (skipped: directory already exists, not a symlink{hint})"
    elif full_link.exists():
        full_link.unlink()

    ensure_directory(full_link.parent)
    try:
        link_directory(full_link, expected)
    except OSError as exc:
        return f"{link_rel}/ (skipped: link failed — {exc})"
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

    One described line per skill; above INDEX_MAX_DESCRIBED_SKILLS in the
    whole workspace, one line of names per repo. `mark_mounted` in
    `fullstack_cli.py` edits both shapes, so change them together.

    `mounted` holds `"<repo>/<skill>"` entries that are also linked into
    `.agents/skills/`; they are marked so an agent loads them natively
    instead of reading the file by hand.
    """
    lines: list[str] = []
    names: dict[str, list[str]] = {}
    for repo in sorted(repo_names, key=str.lower):
        for skill_dir in list_skill_dirs(root / repo):
            try:
                text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            _, description = parse_frontmatter(text)
            relative = skill_dir.relative_to(root).as_posix()
            usual = f"{repo}/{WORKSPACE_SKILLS_DIR}/{skill_dir.name}"
            path = "" if relative == usual else f" (`{relative}/SKILL.md`)"
            entry = f"{repo}/{skill_dir.name}"
            mark = MOUNTED_MARK if entry in mounted else ""
            lead = summarize_description(description) or "(no description)"
            lines.append(f"  - `{entry}` — {lead}{path}{mark}")
            names.setdefault(repo, []).append(
                skill_dir.name + (MOUNTED_NAME_MARK if mark else "")
            )
    if len(lines) > INDEX_MAX_DESCRIBED_SKILLS:
        return "\n".join(
            ["  Names only — the command prints what each one does."]
            + [""]
            + [f"  - `{repo}`: {', '.join(items)}" for repo, items in names.items()]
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


# Root file -> source beside this script. The modules go to a hidden directory
# so the workspace root shows one file.
FULLSTACK_CLI_FILES = {
    "fullstack.py": "fullstack_cli.py",
    ".agents/fullstack-cli/workspace_core.py": "workspace_core.py",
    ".agents/fullstack-cli/repo_skills.py": "repo_skills.py",
    ".agents/fullstack-cli/workspace_tui.py": "workspace_tui.py",
    ".agents/fullstack-cli/secret_store.py": "secret_store.py",
    ".agents/fullstack-cli/secrets_tui.py": "secrets_tui.py",
    ".agents/fullstack-cli/secret_guard.py": "secret_guard.py",
}
FULLSTACK_CLI_MARK = "Generated by fullstack-init"


def install_fullstack_cli(root: Path) -> dict[str, list[str]]:
    """Copy the workspace tool into `root`, executable, replacing an old copy.

    A `fullstack.py` without the generated mark is the user's own: nothing
    is installed and the report says so.
    """
    result: dict[str, list[str]] = {"created": [], "updated": [], "review": []}
    entry = root / "fullstack.py"
    if entry.exists() and FULLSTACK_CLI_MARK not in entry.read_text(
        encoding="utf-8", errors="replace"
    ):
        result["review"].append(
            "fullstack.py (your own file — the workspace tool was not "
            "installed; rename yours and re-run to get it)"
        )
        return result
    existed = entry.exists()
    changed = False
    for relative, source in FULLSTACK_CLI_FILES.items():
        content = (Path(__file__).resolve().parent / source).read_bytes()
        target = root / relative
        if target.is_file() and target.read_bytes() == content:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        changed = True
    # `chmod a+x`, also on a copy whose content is current. Windows has no
    # such bit and ignores it.
    mode = entry.stat().st_mode
    if sys.platform != "win32" and mode & 0o111 != 0o111:
        entry.chmod(mode | 0o111)
        changed = True
    if changed:
        key = "updated" if existed else "created"
        result[key].append("fullstack.py (workspace command-line tool)")
    return result


def _setup_secrets_store(
    root: Path, secrets_id: str, lang: str, report: dict[str, list[str]]
) -> None:
    """Create this workspace's secrets store outside it, and guard it.

    The store file is created once and never overwritten. Claude Code gets a
    deny rule for the store directory in the workspace's own
    `.claude/settings.json`; a copied workspace that shares its store id with
    another live workspace is reported so the user can split them.
    """
    store_root = default_store_root()
    try:
        created = create_store(root, store_root, secrets_id, lang)
        binding = bind(root, store_root, touch=False)
    except OSError as exc:
        report["review"].append(
            f"secrets store not created in {store_root} ({exc.strerror})"
        )
        return
    if created:
        report["created"].append(
            f"secrets store {binding.file} (outside the workspace; fill it "
            "with `python3 fullstack.py secrets edit`)"
        )
    report["updated"].extend(
        line.replace("PROTECTED: ", "") for line in protect_store(root, store_root)
    )
    for warning in binding.warnings:
        report["review"].append(f"secrets store: {warning}")


def _record_merge(
    report: dict[str, list[str]],
    root: Path,
    unit: str,
    generated: str,
    merge_report: dict[str, list[str]],
) -> None:
    """Fold a section merge report into the run report; park conflicts."""
    report["kept"].extend(f"{unit} → {item}" for item in merge_report["kept"])
    report["updated"].extend(f"{unit} → {item}" for item in merge_report["removed"])
    if merge_report["conflicts"] or merge_report["review"]:
        write_pending(root, unit, generated)
    for key in ("conflicts", "review"):
        for item in merge_report[key]:
            report[key].append(
                f"{unit} → {item} (template: .agents/{PENDING_DIRNAME}/{unit})"
            )


CONFIG_SUMMARY_KEYS = ("docs_dir", "github_repos", "readme_lang", COMMIT_TARGET_KEY)


def _config_value(key: str, value: object) -> str:
    """Render one fullstack.json value for the report.

    `secrets_id` only says whether it is set: the id names the secrets store.
    """
    if value is None:
        return "not set"
    if key == SECRETS_ID_KEY:
        return "set"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, list):
        return "[" + ", ".join(str(item) for item in value) + "]"
    return str(value)


def describe_config_change(
    before: dict[str, object] | None,
    after: dict[str, object],
    layout_before: int,
) -> tuple[str, str]:
    """Return the report key and line for fullstack.json.

    `before` is the config as the layout migrations left it (None when there
    was no fullstack.json); `layout_before` is its `layout_version` before
    the migrations ran, so a migrated workspace shows the whole step
    (`layout_version: 1 -> 3`). A config nothing changed in is reported
    under `skipped` with its current settings, so every run states the
    layout version.
    """
    layout_now = after.get(LAYOUT_VERSION_KEY)
    if before is None:
        settings = ", ".join(
            f"{key}: {_config_value(key, after.get(key))}"
            for key in (*CONFIG_SUMMARY_KEYS, LAYOUT_VERSION_KEY)
        )
        return "created", f"{CONFIG_FILENAME} ({settings})"
    changes = []
    if layout_before != layout_now:
        changes.append(
            f"{LAYOUT_VERSION_KEY}: {layout_before} -> {layout_now}, migrated"
        )
    for key in sorted(set(before) | set(after)):
        if key == LAYOUT_VERSION_KEY or before.get(key) == after.get(key):
            continue
        if key not in before:
            changes.append(f"{key}: added ({_config_value(key, after[key])})")
        elif key not in after:
            changes.append(f"{key}: removed")
        else:
            changes.append(
                f"{key}: {_config_value(key, before[key])} -> "
                f"{_config_value(key, after[key])}"
            )
    if changes:
        return "updated", f"{CONFIG_FILENAME} ({'; '.join(changes)})"
    settings = ", ".join(
        f"{key}: {_config_value(key, after.get(key))}" for key in CONFIG_SUMMARY_KEYS
    )
    return "skipped", (
        f"{CONFIG_FILENAME} (no setting changed; {settings}; "
        f"{LAYOUT_VERSION_KEY}: {layout_now}, current)"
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
        MIGRATED: [],
        "created": [],
        "updated": [],
        "skipped": [],
        "kept": [],
        "conflicts": [],
        "review": [],
        "unmounted": [],
    }

    # --- Bring an older workspace to the current layout first ---
    layout_before = stored_version(load_config(root))
    if dry_run:
        config = load_config(root)
        check_not_newer(config)
        for migration in pending_migrations(config):
            print(f"[dry-run] Would migrate ({migration.version}): "
                  f"{migration.summary}")
    else:
        run_migrations(root, report)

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
        print(f"[dry-run] Express commit target: {resolved_target or 'not set'}")
        print(f"[dry-run] Secrets store: {default_store_root()}/<secrets_id>/")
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
    # As the migrations left it: a renamed legacy config counts as existing.
    settings_before = (
        dict(config) if (root / CONFIG_FILENAME).is_file() else None
    )
    config["docs_dir"] = resolved_docs_dir
    config["github_repos"] = resolved_github
    config["readme_lang"] = readme_lang
    if resolved_target is not None:
        config[COMMIT_TARGET_KEY] = resolved_target
    config[LAYOUT_VERSION_KEY] = LAYOUT_VERSION
    config.setdefault(EXPOSE_REPO_SKILLS_KEY, [])
    secrets_id = saved_secrets_id(root)
    # A lost `secrets_id` (fullstack.json deleted or rewritten) reconnects to
    # the store last used at this path instead of starting an empty one.
    reconnected = (
        None if secrets_id else orphaned_store_for(root, default_store_root())
    )
    secrets_id = secrets_id or reconnected or new_workspace_id()
    config[SECRETS_ID_KEY] = secrets_id
    save_config(root, config)
    if reconnected:
        report["updated"].append(
            f"secrets store reconnected ({CONFIG_FILENAME} had no secrets_id; "
            "the store last used here was found)"
        )
    key, line = describe_config_change(settings_before, config, layout_before)
    report[key].append(line)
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
    for key, items in install_fullstack_cli(root).items():
        report[key].extend(items)
    _setup_secrets_store(root, secrets_id, readme_lang, report)
    repo_skill_index = build_repo_skill_index(
        root, repo_names, mounted_repo_skills(root, exposed)
    )

    # --- AGENTS.md (three-way by section / bullet / repo row) ---
    agents_md_path = root / "AGENTS.md"
    new_agents_md = generate_agents_md(
        project_name,
        repos_table,
        resolved_docs_dir,
        repo_skill_index=repo_skill_index,
    )
    baseline["AGENTS.md"] = new_agents_md
    if not force and agents_md_path.exists():
        existing = agents_md_path.read_text(encoding="utf-8")
        merged, merge_report = merge_agents_md_report(
            existing,
            new_agents_md,
            previous.get("AGENTS.md") if previous is not None else None,
        )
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
        (MIGRATED, "Migrated from an older workspace layout:", ">"),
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
            "Where fullstack-express commits: 'branch' (feature branch + PR) "
            "or 'trunk' (straight to the default branch). Once saved to "
            "fullstack.json express uses it without asking; not set, it asks. "
            "fullstack-apply always branches."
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
