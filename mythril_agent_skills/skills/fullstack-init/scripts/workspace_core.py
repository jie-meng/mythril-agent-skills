#!/usr/bin/env python3
"""Workspace config, repo discovery, and skill mounting.

The one implementation behind both `workspace_init.py` and the workspace
command-line tool (`workspace_cli.py`), so a skill mounted from either obeys
the same rules. `fullstack-init` copies this file to
`<workspace>/.agents/workspace-cli/`; it must therefore import nothing but
the standard library and `repo_skills.py`, which is copied with it.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_skills import SKILL_ROOTS  # noqa: E402

CONFIG_FILENAME = "fullstack.json"
LEGACY_CONFIG_FILENAME = ".fullstack-init.json"
DEFAULT_DOCS_DIR = "central-docs"

INFRA_DIRS = {
    ".agents",
    "scripts",
    "node_modules",
    "__pycache__",
}

# Skills a repo opts into mounting as native workspace skills, as
# `"<repo>/<skill>"` strings. Team skills in the docs repo need no entry.
EXPOSE_REPO_SKILLS_KEY = "expose_repo_skills"
WORKSPACE_SKILLS_DIR = ".agents/skills"
# Names of the repo-skill links this script created, so a link the user made
# into a repo is never mistaken for one of ours and pruned.
SKILL_LINKS_MANIFEST = ".fullstack-init-skill-links.json"
# Ends the AGENTS.md index line of a repo skill that is also mounted.
MOUNTED_MARK = " — mounted, loads as a native skill"
# The same mark behind a name in the names-only index of a large workspace.
MOUNTED_NAME_MARK = " (mounted)"


class WorkspaceConfigError(Exception):
    """The workspace config cannot be trusted; the run must stop."""


def _read_config_file(path: Path) -> dict[str, Any]:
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


def load_config(root: Path) -> dict[str, Any]:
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


def save_config(root: Path, config: dict[str, Any]) -> None:
    """Save workspace config to fullstack.json (removes legacy file if present)."""
    config_path = root / CONFIG_FILENAME
    config_path.write_text(
        json.dumps(config, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    legacy_path = root / LEGACY_CONFIG_FILENAME
    if legacy_path.exists():
        legacy_path.unlink()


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


@dataclass(frozen=True)
class SkillMount:
    """One skill to expose in `.agents/skills/` as a link."""

    name: str
    source: Path
    origin: str


def list_skill_dirs(
    base: Path, roots: tuple[str, ...] = SKILL_ROOTS
) -> list[Path]:
    """Return the skill directories under `base`'s skill roots, by name.

    Reads `.agents/skills/` then `.claude/skills/` (the same roots as
    `repo_skills.py`); a skill name found under both — a same-named copy, or
    `.claude` symlinked to `.agents` — is listed once, from the first root,
    so `.agents/skills/` wins.
    """
    seen: set[str] = set()
    found: list[Path] = []
    for relative in roots:
        skills_root = base / relative
        if not skills_root.is_dir():
            continue
        for skill_md in sorted(skills_root.glob("*/SKILL.md")):
            skill_dir = skill_md.parent
            if skill_dir.name.startswith(".") or not skill_md.is_file():
                continue
            if skill_dir.name in seen:
                continue
            seen.add(skill_dir.name)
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


def is_junction(path: Path) -> bool:
    """Tell a Windows directory junction, dangling or not (3.12 has its own)."""
    try:
        tag = getattr(os.lstat(path), "st_reparse_tag", 0)
    except OSError:
        return False
    return tag != 0 and tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def is_link(path: Path) -> bool:
    """True for a symlink or a Windows junction, dangling ones included."""
    return path.is_symlink() or is_junction(path)


def link_directory(link: Path, target: Path) -> None:
    """Link `link` to the directory `target`; raise OSError when impossible.

    A relative symlink where the system allows it, so the workspace can be
    moved. Windows refuses symlinks without Developer Mode or admin rights;
    a junction needs neither, but stores an absolute path.
    """
    relative = os.path.relpath(target, link.parent.resolve())
    try:
        link.symlink_to(relative, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


def _link_destination(link: Path, base: Path) -> Path:
    """Return where a link points, lexically — dangling links included."""
    # Windows reports absolute targets with an extended-length prefix.
    target = os.readlink(link).removeprefix("\\\\?\\")
    return Path(os.path.normpath(base / target))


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


def is_managed_link(
    link: Path,
    root_real: Path,
    skills_real: Path,
    docs_dir: str,
    manifest: set[str],
) -> bool:
    """Tell a mount the workspace scripts made from anything of the user's.

    A mount keeps its source's name; a link renaming a skill is an alias
    the user made.
    """
    if not is_link(link):
        return False
    destination = _link_destination(link, skills_real)
    if destination.name != link.name:
        return False
    if is_junction(link) and not link.exists():
        # Absolute, so it still names the old place after the workspace moved.
        return "/".join(destination.parts[-3:-1]) in SKILL_ROOTS
    origin = _mount_origin(destination, root_real, docs_dir)
    return origin == "docs" or (origin == "repo" and link.name in manifest)


def sync_skill_mounts(
    root: Path, docs_dir: str, mounts: list[SkillMount]
) -> dict[str, list[str]]:
    """Make `.agents/skills/` hold exactly the planned mounts as links.

    A mount whose source was deleted is not planned, so its dangling link is
    removed here.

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
        return is_managed_link(link, root_real, skills_real, docs_dir, manifest)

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
        label = f"{WORKSPACE_SKILLS_DIR}/{name} -> {wanted.relative_to(root_real)}/"
        if is_link(link):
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
            link_directory(link, wanted)
        except OSError as exc:
            result["unmounted"].append(
                f"{WORKSPACE_SKILLS_DIR}/{name} ({mount.origin}: link failed "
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


def mounted_repo_skills(root: Path, exposed: list[tuple[str, str]]) -> set[str]:
    """Return the exposed `"<repo>/<skill>"` entries whose link is in place."""
    mounted: set[str] = set()
    for repo, skill in exposed:
        link = root / WORKSPACE_SKILLS_DIR / skill
        source = find_repo_skill(root / repo, skill)
        if source and is_link(link) and link.resolve() == source.resolve():
            mounted.add(f"{repo}/{skill}")
    return mounted
