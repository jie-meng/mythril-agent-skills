#!/usr/bin/env python3
"""Sync shared assets from the canonical source to each consumer skill.

The repo holds canonical copies of cross-skill assets under
`mythril_agent_skills/shared/`. To keep each skill self-contained
(skills install individually into per-tool dirs), every consumer
bundles a byte-identical copy under its own `scripts/` or
`references/` directory.

This script is the single tool to keep those copies in sync.

Usage:
    python3 scripts/sync-shared-assets.py           # copy canonical → bundled
    python3 scripts/sync-shared-assets.py --check   # CI mode: nonzero exit on drift
    python3 scripts/sync-shared-assets.py --dry-run # show what would change

Exit codes:
    0 — all bundled copies already match the canonical source (--check)
        or successfully updated (normal mode)
    1 — drift detected (--check mode) or write failed
    2 — invocation error
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_ROOT = REPO_ROOT / "mythril_agent_skills"
SHARED_ROOT = PACKAGE_ROOT / "shared"
SKILLS_ROOT = PACKAGE_ROOT / "skills"


@dataclass(frozen=True)
class SyncSpec:
    """One (canonical-file → bundled-target) mapping.

    `transform`, when set, derives the bundled bytes from the canonical text
    (e.g. one language of a bilingual template); otherwise targets are
    byte-identical copies.
    """

    source: Path
    targets: tuple[Path, ...]
    description: str
    transform: Callable[[str], str] | None = None


_LANG_OPEN = re.compile(r"^<!-- lang:(en|zh) -->$")
_LANG_CLOSE = "<!-- /lang -->"


def select_language(text: str, lang: str) -> str:
    """Keep `<!-- lang:<lang> -->` blocks, drop other languages' blocks.

    Marker lines themselves are removed; text outside any block is kept.
    """
    out: list[str] = []
    current: str | None = None
    for line in text.split("\n"):
        opened = _LANG_OPEN.match(line)
        if opened:
            if current is not None:
                raise ValueError(f"nested lang block: {line!r}")
            current = opened.group(1)
            continue
        if line == _LANG_CLOSE:
            if current is None:
                raise ValueError("unmatched <!-- /lang -->")
            current = None
            continue
        if current is None or current == lang:
            out.append(line)
    if current is not None:
        raise ValueError(f"unclosed lang:{current} block")
    return "\n".join(out)


def _language(lang: str) -> Callable[[str], str]:
    return lambda text: select_language(text, lang)


_PART_OPEN = re.compile(r"^<!-- part:([a-z][a-z0-9-]*) -->$")

TEMPLATE_PARTS = ("rules", "plan", "progress", "analysis", "review")


def select_part(text: str, part: str) -> str:
    """Keep the text of every `<!-- part:<part> -->` section, in order.

    A part runs from its marker to the next part marker (or end of file).
    Text before the first marker is dropped; marker lines are removed and
    a part that appears more than once is concatenated. Raises ValueError
    when the part does not occur at all.
    """
    chunks: list[list[str]] = []
    current: str | None = None
    for line in text.split("\n"):
        opened = _PART_OPEN.match(line)
        if opened:
            current = opened.group(1)
            if current == part:
                chunks.append([])
            continue
        if current == part:
            chunks[-1].append(line)
    if not chunks:
        raise ValueError(f"part not found: {part!r}")
    body = "\n\n".join("\n".join(c).strip("\n") for c in chunks)
    return body + "\n"


def _language_part(lang: str, part: str) -> Callable[[str], str]:
    return lambda text: select_part(select_language(text, lang), part)


def expected_bytes(spec: SyncSpec) -> bytes:
    """Return the bytes every target of `spec` must contain."""
    if spec.transform is None:
        return spec.source.read_bytes()
    return spec.transform(spec.source.read_text(encoding="utf-8")).encode("utf-8")


def specs() -> list[SyncSpec]:
    """Return every (source, targets) sync mapping in this repo.

    Add a new SyncSpec here when introducing a new shared asset.
    """
    out: list[SyncSpec] = []

    # --- shared/mermaid/mermaid_lint.py → <skill>/scripts/mermaid_lint.py
    mermaid_consumers = (
        "fullstack-apply",
        "fullstack-express",
        "fullstack-propose",
        "fullstack-brief",
        "user-journey",
    )
    lint_source = SHARED_ROOT / "mermaid" / "mermaid_lint.py"
    out.append(
        SyncSpec(
            source=lint_source,
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "mermaid_lint.py"
                for skill in mermaid_consumers
            ),
            description="mermaid lint script",
        )
    )

    # --- shared/mermaid/MERMAID-RULES.md → <skill>/references/MERMAID-RULES.md
    rules_source = SHARED_ROOT / "mermaid" / "MERMAID-RULES.md"
    out.append(
        SyncSpec(
            source=rules_source,
            targets=tuple(
                SKILLS_ROOT / skill / "references" / "MERMAID-RULES.md"
                for skill in mermaid_consumers
            ),
            description="mermaid rules doc",
        )
    )

    # --- shared/graphify/graphify_check.py → <skill>/scripts/graphify_check.py
    graphify_consumers = (
        "fullstack-init",
        "fullstack-apply",
        "fullstack-express",
        "fullstack-explore",
        "fullstack-propose",
        "fullstack-brief",
    )
    graphify_source = SHARED_ROOT / "graphify" / "graphify_check.py"
    out.append(
        SyncSpec(
            source=graphify_source,
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "graphify_check.py"
                for skill in graphify_consumers
            ),
            description="graphify-out check script",
        )
    )

    # --- shared/commit/commit-format.md → <skill>/references/commit-format.md
    # Commit messages (code-review-staged) and PR titles (github-pr-create)
    # follow the same format.
    commit_format_consumers = ("code-review-staged", "github-pr-create")
    out.append(
        SyncSpec(
            source=SHARED_ROOT / "commit" / "commit-format.md",
            targets=tuple(
                SKILLS_ROOT / skill / "references" / "commit-format.md"
                for skill in commit_format_consumers
            ),
            description="commit message format",
        )
    )

    # --- shared/checks/check-gate.md → <skill>/references/check-gate.md
    # The machine checks (format, lint, types, build, commit hooks) that
    # run before a code review, so the review reads behavior and the commit
    # after it passes the hooks.
    check_gate_consumers = ("fullstack-apply", "fullstack-express")
    out.append(
        SyncSpec(
            source=SHARED_ROOT / "checks" / "check-gate.md",
            targets=tuple(
                SKILLS_ROOT / skill / "references" / "check-gate.md"
                for skill in check_gate_consumers
            ),
            description="pre-review check gate",
        )
    )

    # --- shared/secrets/secret_guard.py → <skill>/scripts/secret_guard.py
    # Every skill whose script reads an API token from the environment
    # redacts it from all output and refuses misordered request arguments.
    # fullstack-init bundles it for the workspace secrets store
    # (`secret_store.py`), which redacts stored values from command output.
    secret_guard_consumers = (
        "confluence",
        "figma",
        "fullstack-init",
        "jenkins",
        "jira",
        "notion",
        "trello",
    )
    out.append(
        SyncSpec(
            source=SHARED_ROOT / "secrets" / "secret_guard.py",
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "secret_guard.py"
                for skill in secret_guard_consumers
            ),
            description="credential redaction guard",
        )
    )

    # --- shared/secrets/env_loader.py → <skill>/scripts/env_loader.py
    # Credential skills load a token the agent's shell did not inherit
    # from the user's shell config (or Windows user env) themselves, so
    # the agent never has to source or read an rc file.
    env_loader_consumers = (
        "confluence",
        "figma",
        "jenkins",
        "jira",
        "notion",
        "trello",
    )
    out.append(
        SyncSpec(
            source=SHARED_ROOT / "secrets" / "env_loader.py",
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "env_loader.py"
                for skill in env_loader_consumers
            ),
            description="shell-config credential loader",
        )
    )

    # --- shared/secrets/secret_scan.py → <skill>/scripts/secret_scan.py
    # Blocking gate for files that leave the machine: the brief pasted into
    # a web AI, and issue evidence committed to the shared docs repo.
    secret_scan_consumers = ("fullstack-brief", "fullstack-issue-create")
    out.append(
        SyncSpec(
            source=SHARED_ROOT / "secrets" / "secret_scan.py",
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "secret_scan.py"
                for skill in secret_scan_consumers
            ),
            description="secret scanner gate",
        )
    )

    # --- shared/waves/compute_waves.py → <skill>/scripts/compute_waves.py
    # Canonical dependency-wave calculator for the fullstack family:
    # apply layers repos into parallel waves; propose validates the
    # plan's DAG at authoring time.
    waves_consumers = (
        "fullstack-apply",
        "fullstack-propose",
    )
    waves_source = SHARED_ROOT / "waves" / "compute_waves.py"
    out.append(
        SyncSpec(
            source=waves_source,
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "compute_waves.py"
                for skill in waves_consumers
            ),
            description="dependency-wave calculator script",
        )
    )

    # --- shared/plan/plan_lint.py → <skill>/scripts/plan_lint.py
    # Cross-document consistency gate: propose runs it before handing a
    # plan to apply; apply runs it before finalizing the work item. Express
    # uses only its `--find` owner lookup.
    plan_consumers = (
        "fullstack-apply",
        "fullstack-express",
        "fullstack-propose",
    )
    plan_source = SHARED_ROOT / "plan" / "plan_lint.py"
    out.append(
        SyncSpec(
            source=plan_source,
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "plan_lint.py"
                for skill in plan_consumers
            ),
            description="work-tracking document linter",
        )
    )

    # --- shared/workspace/check_workspace.py → <skill>/scripts/check_workspace.py
    # Workspace-validation gate: every skill that refuses to run outside an
    # initialized fullstack workspace bundles its own copy, because skills
    # install individually and must stay self-contained. fullstack-brief also
    # runs on plain repos, so its detect_scope.py only warns about the layout.
    workspace_consumers = (
        "fullstack-apply",
        "fullstack-archive",
        "fullstack-brief",
        "fullstack-express",
        "fullstack-explore",
        "fullstack-issue-archive",
        "fullstack-issue-create",
        "fullstack-propose",
    )
    workspace_source = SHARED_ROOT / "workspace" / "check_workspace.py"
    out.append(
        SyncSpec(
            source=workspace_source,
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "check_workspace.py"
                for skill in workspace_consumers
            ),
            description="workspace validation gate script",
        )
    )

    # --- shared/git/git_preflight.py → <skill>/scripts/git_preflight.py
    # Git-state gate before a fullstack skill branches or commits: the real
    # default branch, uncommitted work, being off the default branch, and a
    # fast-forward-only pull. Code repos (express, apply) and the docs repo
    # (every skill that commits work-tracking documents).
    preflight_consumers = (
        "fullstack-apply",
        "fullstack-archive",
        "fullstack-express",
        "fullstack-issue-archive",
        "fullstack-issue-create",
        "fullstack-propose",
    )
    out.append(
        SyncSpec(
            source=SHARED_ROOT / "git" / "git_preflight.py",
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "git_preflight.py"
                for skill in preflight_consumers
            ),
            description="git preflight gate script",
        )
    )

    # --- shared/workspace/repo_skills.py → <skill>/scripts/repo_skills.py
    # Repo-private skills live in `<repo>/.agents/skills/` and are invisible
    # to the agent's skill registry from the workspace root. init writes the
    # index command into AGENTS.md; apply and explore call it when a repo
    # enters scope.
    repo_skills_consumers = (
        "fullstack-init",
        "fullstack-apply",
        "fullstack-express",
        "fullstack-explore",
    )
    repo_skills_source = SHARED_ROOT / "workspace" / "repo_skills.py"
    out.append(
        SyncSpec(
            source=repo_skills_source,
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "repo_skills.py"
                for skill in repo_skills_consumers
            ),
            description="repo-private skill index script",
        )
    )

    # --- shared/express/record_lint.py → <skill>/scripts/record_lint.py
    # The express work item's one-document gate and the kind detector
    # (express vs planned): express gates its record with it; archive
    # routes by kind and runs the express done gate.
    record_consumers = (
        "fullstack-archive",
        "fullstack-express",
    )
    out.append(
        SyncSpec(
            source=SHARED_ROOT / "express" / "record_lint.py",
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "record_lint.py"
                for skill in record_consumers
            ),
            description="express record linter and work-kind detector",
        )
    )

    # --- shared/git/repo_manager.py → <skill>/scripts/repo_manager.py
    git_consumers = (
        "git-repo-reader",
        "github-code-review-pr",
    )
    git_source = SHARED_ROOT / "git" / "repo_manager.py"
    out.append(
        SyncSpec(
            source=git_source,
            targets=tuple(
                SKILLS_ROOT / skill / "scripts" / "repo_manager.py"
                for skill in git_consumers
            ),
            description="git clone/cache manager",
        )
    )

    # --- shared/mobile/*.py → <skill>/scripts/*.py
    # Device discovery, compact UI trees and downscaled screenshots, shared
    # by the two read-only screen readers and mobile-operator so every
    # path reads a screen the same way. The modules import each other, so
    # a consumer bundles every module its entry script reaches.
    mobile_consumers = {
        "ui_tree.py": (
            "android-screen-reader", "ios-screen-reader", "mobile-operator",
        ),
        "screen_image.py": (
            "android-screen-reader", "ios-screen-reader", "mobile-operator",
        ),
        "android_adb.py": ("android-screen-reader", "mobile-operator"),
        "ios_devices.py": ("ios-screen-reader", "mobile-operator"),
        "wda_client.py": ("ios-screen-reader", "mobile-operator"),
    }
    for asset, consumers in mobile_consumers.items():
        out.append(
            SyncSpec(
                source=SHARED_ROOT / "mobile" / asset,
                targets=tuple(
                    SKILLS_ROOT / skill / "scripts" / asset for skill in consumers
                ),
                description=f"mobile device helper ({asset})",
            )
        )

    # --- shared/plan/review-formats.md → <skill>/references/review-formats.{en,zh}.md
    # Bilingual canonical source; each bundled file keeps one language so a
    # skill reads only the format it will write.
    plan_doc_consumers = (
        "fullstack-apply",
        "fullstack-propose",
    )
    for lang in ("en", "zh"):
        out.append(
            SyncSpec(
                source=SHARED_ROOT / "plan" / "review-formats.md",
                targets=tuple(
                    SKILLS_ROOT / skill / "references" / f"review-formats.{lang}.md"
                    for skill in plan_doc_consumers
                ),
                description=f"review record format ({lang})",
                transform=_language(lang),
            )
        )

    # --- shared/plan/document-templates.md
    #     → <skill>/references/template-<part>.{en,zh}.md
    # Split by language AND by part, so each step reads only the template
    # it is about to write (see the header comment in the canonical file).
    for part in TEMPLATE_PARTS:
        for lang in ("en", "zh"):
            out.append(
                SyncSpec(
                    source=SHARED_ROOT / "plan" / "document-templates.md",
                    targets=tuple(
                        SKILLS_ROOT / skill / "references" / f"template-{part}.{lang}.md"
                        for skill in plan_doc_consumers
                    ),
                    description=f"document template: {part} ({lang})",
                    transform=_language_part(lang, part),
                )
            )

    return out


def check_one(spec: SyncSpec) -> tuple[list[Path], list[Path]]:
    """Return (in_sync, out_of_sync) target lists for one spec.

    A target is "out of sync" if it does not exist or differs byte-wise
    from the source.
    """
    if not spec.source.is_file():
        raise FileNotFoundError(f"canonical source missing: {spec.source}")
    expected = expected_bytes(spec)
    in_sync: list[Path] = []
    out_of_sync: list[Path] = []
    for target in spec.targets:
        if target.is_file() and target.read_bytes() == expected:
            in_sync.append(target)
        else:
            out_of_sync.append(target)
    return in_sync, out_of_sync


def copy_one(spec: SyncSpec, dry_run: bool) -> list[Path]:
    """Copy spec.source → each missing/drifted target. Returns updated list."""
    updated: list[Path] = []
    _, out_of_sync = check_one(spec)
    expected = expected_bytes(spec)
    for target in out_of_sync:
        if dry_run:
            updated.append(target)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(expected)
        updated.append(target)
    return updated


def _rel(path: Path) -> str:
    """Display path relative to REPO_ROOT when possible."""
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync shared assets to each consumer skill.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="CI mode: nonzero exit if any bundled copy has drifted",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show what would change without writing",
    )
    args = parser.parse_args(argv)

    if args.check and args.dry_run:
        print("error: --check and --dry-run are mutually exclusive", file=sys.stderr)
        return 2

    total_drift = 0
    total_targets = 0
    for spec in specs():
        try:
            in_sync, out_of_sync = check_one(spec)
        except FileNotFoundError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        total_targets += len(in_sync) + len(out_of_sync)

        if args.check:
            for target in out_of_sync:
                total_drift += 1
                print(
                    f"DRIFT: {spec.description}: {_rel(target)} differs from "
                    f"{_rel(spec.source)}"
                )
            for target in in_sync:
                print(f"OK:    {spec.description}: {_rel(target)}")
            continue

        # write mode (real or dry-run)
        updated = copy_one(spec, dry_run=args.dry_run)
        for target in updated:
            label = "WOULD UPDATE" if args.dry_run else "UPDATED"
            print(f"{label}: {spec.description}: {_rel(target)}")
        for target in in_sync:
            print(f"OK:    {spec.description}: {_rel(target)}")

    if args.check:
        if total_drift:
            print(
                f"\nFAIL: {total_drift} bundled copy/copies drifted from "
                f"canonical source. Run `python3 scripts/sync-shared-assets.py` "
                f"to fix.",
                file=sys.stderr,
            )
            return 1
        print(f"\nPASS: all {total_targets} bundled copies in sync.")
        return 0

    print(f"\nDone. {total_targets} target(s) processed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
