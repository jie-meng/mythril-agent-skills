"""Tests for fullstack-init skill scripts."""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------

def _make_repo(tmp_path: Path, name: str, readme: str = "") -> Path:
    """Create a fake git repo directory with .git/ and optional README."""
    repo = tmp_path / name
    repo.mkdir()
    (repo / ".git").mkdir()
    if readme:
        (repo / "README.md").write_text(readme, encoding="utf-8")
    return repo


# ---------------------------------------------------------------------------
# load_config / save_config
# ---------------------------------------------------------------------------


class TestLoadConfig:
    """Tests for workspace_init.load_config."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import load_config
        self.func = load_config

    def test_no_config_file(self, tmp_path: Path):
        assert self.func(tmp_path) == {}

    def test_valid_config(self, tmp_path: Path):
        cfg = tmp_path / "fullstack.json"
        cfg.write_text('{"docs_dir": "my-docs"}')
        assert self.func(tmp_path) == {"docs_dir": "my-docs"}

    def test_corrupt_json_raises(self, tmp_path: Path):
        from workspace_init import WorkspaceConfigError

        cfg = tmp_path / "fullstack.json"
        cfg.write_text("not json at all")
        with pytest.raises(WorkspaceConfigError):
            self.func(tmp_path)

    def test_trailing_comma_raises(self, tmp_path: Path):
        from workspace_init import WorkspaceConfigError

        (tmp_path / "fullstack.json").write_text('{"docs_dir": "my-docs",}')
        with pytest.raises(WorkspaceConfigError):
            self.func(tmp_path)

    def test_non_object_raises(self, tmp_path: Path):
        from workspace_init import WorkspaceConfigError

        (tmp_path / "fullstack.json").write_text('["my-docs"]')
        with pytest.raises(WorkspaceConfigError):
            self.func(tmp_path)

class TestSaveConfig:
    """Tests for workspace_init.save_config."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import save_config, load_config
        self.save = save_config
        self.load = load_config

    def test_roundtrip(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "shared-docs", "extra": "val"})
        loaded = self.load(tmp_path)
        assert loaded == {"docs_dir": "shared-docs", "extra": "val"}

    def test_overwrites_existing(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "old"})
        self.save(tmp_path, {"docs_dir": "new"})
        assert self.load(tmp_path)["docs_dir"] == "new"

# ---------------------------------------------------------------------------
# resolve_github_repos
# ---------------------------------------------------------------------------


class TestResolveGithubRepos:
    """Tests for workspace_init.resolve_github_repos."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import resolve_github_repos, save_config
        self.func = resolve_github_repos
        self.save = save_config

    def test_cli_true_wins(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs", "github_repos": False})
        assert self.func(tmp_path, True) is True

    def test_cli_false_wins(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs", "github_repos": True})
        assert self.func(tmp_path, False) is False

    def test_saved_config_used(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs", "github_repos": True})
        assert self.func(tmp_path, None) is True

    def test_default_false_when_nothing(self, tmp_path: Path):
        assert self.func(tmp_path, None) is False

    def test_none_cli_reads_saved_false(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs", "github_repos": False})
        assert self.func(tmp_path, None) is False

    @pytest.mark.parametrize("value", ["false", "yes", 0, 1])
    def test_non_boolean_saved_value_is_refused(self, tmp_path: Path, value):
        """`bool("false")` is True: coercing would turn PRs on silently."""
        from workspace_init import WorkspaceConfigError

        self.save(tmp_path, {"docs_dir": "docs", "github_repos": value})
        with pytest.raises(WorkspaceConfigError, match="github_repos"):
            self.func(tmp_path, None)

    def test_cli_flag_overrides_an_invalid_saved_value(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs", "github_repos": "false"})
        assert self.func(tmp_path, False) is False


# ---------------------------------------------------------------------------
# resolve_express_commit_target
# ---------------------------------------------------------------------------


class TestResolveExpressCommitTarget:
    """Tests for workspace_init.resolve_express_commit_target."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import (
            WorkspaceConfigError,
            resolve_express_commit_target,
            save_config,
        )
        self.func = resolve_express_commit_target
        self.save = save_config
        self.error = WorkspaceConfigError

    def test_none_when_nobody_chose(self, tmp_path: Path):
        assert self.func(tmp_path, None) is None

    def test_missing_key_in_existing_config_stays_unset(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs"})
        assert self.func(tmp_path, None) is None

    def test_saved_trunk_kept(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs", "express_commit_target": "trunk"})
        assert self.func(tmp_path, None) == "trunk"

    def test_cli_wins(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs", "express_commit_target": "trunk"})
        assert self.func(tmp_path, "branch") == "branch"

    def test_saved_typo_refused(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "docs", "express_commit_target": "trunck"})
        with pytest.raises(self.error):
            self.func(tmp_path, None)

    def test_unchosen_target_is_never_written(self, tmp_path: Path):
        """A saved value stops express from asking, so init must not guess."""
        from workspace_init import bootstrap_workspace, load_config

        repo = tmp_path / "api"
        (repo / ".git").mkdir(parents=True)
        self.save(tmp_path, {"docs_dir": "docs", "github_repos": False})
        bootstrap_workspace(tmp_path)
        assert "express_commit_target" not in load_config(tmp_path)
        bootstrap_workspace(tmp_path, express_commit_target="branch")
        assert load_config(tmp_path)["express_commit_target"] == "branch"
        bootstrap_workspace(tmp_path)
        assert load_config(tmp_path)["express_commit_target"] == "branch"

    def test_rerun_migrates_legacy_key(self, tmp_path: Path):
        from workspace_init import bootstrap_workspace, load_config

        repo = tmp_path / "api"
        (repo / ".git").mkdir(parents=True)
        self.save(tmp_path, {"docs_dir": "docs", "branch_strategy": "trunk"})
        bootstrap_workspace(tmp_path)
        config = load_config(tmp_path)
        assert config["express_commit_target"] == "trunk"
        assert "branch_strategy" not in config


# ---------------------------------------------------------------------------
# resolve_docs_dir
# ---------------------------------------------------------------------------


class TestResolveDocsDir:
    """Tests for workspace_init.resolve_docs_dir."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import resolve_docs_dir, save_config
        self.func = resolve_docs_dir
        self.save = save_config

    def test_cli_arg_wins(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "saved-name"})
        assert self.func(tmp_path, "from-cli") == "from-cli"

    def test_saved_config_used(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "project_documents"})
        assert self.func(tmp_path, None) == "project_documents"

    def test_default_when_nothing(self, tmp_path: Path):
        assert self.func(tmp_path, None) == "central-docs"

    def test_empty_string_cli_uses_saved(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "saved"})
        assert self.func(tmp_path, "") == "saved"

    def test_mismatch_with_existing_docs_dir_is_refused(self, tmp_path: Path):
        from workspace_init import WorkspaceConfigError

        self.save(tmp_path, {"docs_dir": "saved"})
        (tmp_path / "saved").mkdir()
        with pytest.raises(WorkspaceConfigError, match="differs"):
            self.func(tmp_path, "other")

    def test_same_name_as_saved_is_accepted(self, tmp_path: Path):
        self.save(tmp_path, {"docs_dir": "saved"})
        (tmp_path / "saved").mkdir()
        assert self.func(tmp_path, "saved") == "saved"

    @pytest.mark.parametrize(
        "name", ["../outside", "/abs/docs", "a/b", "a\\b", ".hidden", ".", ".."]
    )
    def test_unsafe_names_are_refused(self, tmp_path: Path, name: str):
        from workspace_init import WorkspaceConfigError

        with pytest.raises(WorkspaceConfigError, match="Invalid docs"):
            self.func(tmp_path, name)

    def test_unsafe_saved_name_is_refused(self, tmp_path: Path):
        from workspace_init import WorkspaceConfigError

        self.save(tmp_path, {"docs_dir": "../escape"})
        with pytest.raises(WorkspaceConfigError):
            self.func(tmp_path, None)


# ---------------------------------------------------------------------------
# discover_repos
# ---------------------------------------------------------------------------


class TestDiscoverRepos:
    """Tests for workspace_init.discover_repos."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import discover_repos
        self.func = discover_repos

    def test_finds_git_repos(self, tmp_path: Path):
        _make_repo(tmp_path, "web")
        _make_repo(tmp_path, "api")
        (tmp_path / "not-a-repo").mkdir()
        result = self.func(tmp_path, "central-docs")
        names = [r.name for r in result]
        assert names == ["api", "web"]

    def test_ignores_dotdirs(self, tmp_path: Path):
        _make_repo(tmp_path, ".hidden")
        _make_repo(tmp_path, "visible")
        result = self.func(tmp_path, "central-docs")
        assert [r.name for r in result] == ["visible"]

    def test_ignores_infrastructure_and_docs_dirs(self, tmp_path: Path):
        _make_repo(tmp_path, "central-docs")
        _make_repo(tmp_path, "scripts")
        _make_repo(tmp_path, "real-repo")
        result = self.func(tmp_path, "central-docs")
        assert [r.name for r in result] == ["real-repo"]

    def test_empty_directory(self, tmp_path: Path):
        assert self.func(tmp_path, "central-docs") == []


# ---------------------------------------------------------------------------
# _extract_first_description
# ---------------------------------------------------------------------------


class TestExtractFirstDescription:
    """Tests for workspace_init._extract_first_description."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import _extract_first_description
        self.func = _extract_first_description

    def test_basic_readme(self):
        text = "# My Project\n\nA simple web application for managing tasks.\n"
        assert self.func(text) == "A simple web application for managing tasks"

    def test_skips_badges_and_images(self):
        text = (
            "# Project\n\n"
            "![badge](https://img.shields.io/badge)\n"
            "<p align='center'>logo</p>\n"
            "The actual description line.\n"
        )
        assert self.func(text) == "The actual description line"

    def test_truncates_long_descriptions(self):
        long_line = "A" * 200
        text = f"# Title\n\n{long_line}\n"
        result = self.func(text)
        assert len(result) == 120
        assert result.endswith("...")

    def test_empty_text(self):
        assert self.func("") == ""

    def test_no_h1(self):
        assert self.func("Just some text without headings.") == ""


# ---------------------------------------------------------------------------
# detect_tech_stack
# ---------------------------------------------------------------------------


class TestDetectTechStack:
    """Tests for workspace_init.detect_tech_stack."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import detect_tech_stack
        self.func = detect_tech_stack

    def test_javascript_project(self, tmp_path: Path):
        (tmp_path / "package.json").write_text("{}")
        assert "JavaScript" in self.func(tmp_path)

    def test_python_project(self, tmp_path: Path):
        (tmp_path / "requirements.txt").write_text("flask")
        assert "Python" in self.func(tmp_path)

    def test_ios_project(self, tmp_path: Path):
        (tmp_path / "Podfile").write_text("platform :ios")
        assert "iOS" in self.func(tmp_path)

    def test_unknown_project(self, tmp_path: Path):
        assert self.func(tmp_path) == "—"


# ---------------------------------------------------------------------------
# detect_repo_role
# ---------------------------------------------------------------------------


class TestDetectRepoRole:
    """Tests for workspace_init.detect_repo_role."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import detect_repo_role
        self.func = detect_repo_role

    def test_web_frontend(self, tmp_path: Path):
        assert self.func(tmp_path / "web") == "Web Frontend"

    def test_api_backend(self, tmp_path: Path):
        assert self.func(tmp_path / "api") == "Backend / API"

    def test_ios(self, tmp_path: Path):
        assert self.func(tmp_path / "ios-app") == "iOS"

    def test_unknown_role(self, tmp_path: Path):
        assert self.func(tmp_path / "foobar") == "—"


# ---------------------------------------------------------------------------
# build_repos_table
# ---------------------------------------------------------------------------


class TestBuildReposTable:
    """Tests for workspace_init.build_repos_table."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import build_repos_table
        self.func = build_repos_table

    def test_basic_table(self):
        repos = [
            {"name": "web", "role": "Web Frontend", "tech_stack": "TS", "description": "Dashboard"},
            {"name": "api", "role": "Backend", "tech_stack": "Python", "description": "REST API"},
        ]
        result = self.func(repos)
        assert "| 1 |" in result
        assert "| 2 |" in result
        assert "[web](./web/)" in result

    def test_empty_repos(self):
        result = self.func([])
        assert "Repository" in result
        assert "| 1 |" not in result


# ---------------------------------------------------------------------------
# generate_agents_md
# ---------------------------------------------------------------------------


class TestGenerateAgentsMd:
    """Tests for workspace_init.generate_agents_md."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import generate_agents_md
        self.func = generate_agents_md

    def test_contains_project_name(self):
        result = self.func("my-project", "| table |", "central-docs")
        assert "# my-project" in result

    def test_contains_repos_table(self):
        result = self.func("proj", "| repos |", "central-docs")
        assert "| repos |" in result

    def test_uses_custom_docs_dir(self):
        result = self.func("proj", "| t |", "project_documents")
        assert "project_documents/" in result
        assert "central-docs" not in result

    def test_work_tracking_sections(self):
        result = self.func("proj", "| t |", "central-docs")
        assert "feat/" in result
        assert "refactor/" in result
        assert "fix/" in result

    def test_branch_convention(self):
        result = self.func("proj", "| t |", "central-docs")
        assert "feat/XYZ-706" in result

    def test_no_directory_structure_section(self):
        # Retired: it repeated the repo table and Work Tracking, and an
        # agent can list the workspace itself.
        result = self.func("proj", "| t |", "central-docs")
        assert "## Directory Structure" not in result

    def test_docs_is_independent_repo(self):
        result = self.func("proj", "| t |", "central-docs")
        assert "independent git repo" in result.lower()

    def test_mermaid_compatibility_section_present(self):
        result = self.func("proj", "| t |", "central-docs")
        assert "Mermaid Compatibility" in result
        assert "10.2.3" in result

    def test_mermaid_section_lists_unsupported_features(self):
        result = self.func("proj", "| t |", "central-docs")
        for keyword in (
            "block-beta",
            "quadrantChart",
            "xychart-beta",
            "sankey-beta",
            "architecture-beta",
            "@{ shape:",
        ):
            assert keyword in result, f"missing avoid-list keyword: {keyword}"

    def test_mermaid_section_lists_safe_features(self):
        result = self.func("proj", "| t |", "central-docs")
        for keyword in (
            "flowchart",
            "sequenceDiagram",
            "classDiagram",
            "stateDiagram-v2",
            "erDiagram",
            "gantt",
        ):
            assert keyword in result, f"missing allowed-list keyword: {keyword}"

    def test_mermaid_section_explains_failure_mode(self):
        result = self.func("proj", "| t |", "central-docs")
        assert "Syntax error in text" in result

    def test_mermaid_section_covers_edge_label_quoting(self):
        """Edge labels with parens are the most common 10.2.3 failure."""
        result = self.func("proj", "| t |", "central-docs")
        assert "edge label" in result.lower()
        assert "double quotes" in result.lower()
        assert 'A -->|"step (x)"| B' in result

    def test_mermaid_section_covers_subgraph_quoting(self):
        result = self.func("proj", "| t |", "central-docs")
        assert "subgraph title" in result.lower()

    def test_mermaid_section_recommends_validator(self):
        result = self.func("proj", "| t |", "central-docs")
        assert "mermaid_lint.py" in result

    def test_mermaid_section_distinguishes_label_positions(self):
        """The refined rules must clarify edge labels vs node labels vs aliases."""
        result = self.func("proj", "| t |", "central-docs")
        for token in ("edge label", "node label", "subgraph title"):
            assert token.lower() in result.lower(), (
                f"missing label-position discriminator: {token}"
            )


# ---------------------------------------------------------------------------
# parse_agents_md_sections
# ---------------------------------------------------------------------------


class TestParseAgentsMdSections:
    """Tests for workspace_init.parse_agents_md_sections."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import parse_agents_md_sections
        self.func = parse_agents_md_sections

    def test_basic_structure(self):
        content = "# Title\n\n## Section A\n\nContent A.\n\n## Section B\n\nContent B.\n"
        h1, sections = self.func(content)
        assert h1 == "# Title"
        assert len(sections) == 2
        assert sections[0][0] == "## Section A"
        assert "Content A." in sections[0][1]
        assert sections[1][0] == "## Section B"
        assert "Content B." in sections[1][1]

    def test_no_h2_sections(self):
        content = "# Title\n\nJust some text.\n"
        h1, sections = self.func(content)
        assert h1 == "# Title"
        assert sections == []

    def test_no_h1(self):
        content = "## Section\n\nBody.\n"
        h1, sections = self.func(content)
        assert h1 == ""
        assert len(sections) == 1
        assert sections[0][0] == "## Section"

    def test_content_before_first_h2_is_discarded(self):
        content = "# Title\n\nPreamble text.\n\n## Real Section\n\nBody.\n"
        h1, sections = self.func(content)
        assert h1 == "# Title"
        assert len(sections) == 1
        assert sections[0][0] == "## Real Section"

    def test_multiline_section_bodies(self):
        content = "# Proj\n\n## Conventions\n\n- Bullet 1\n- Bullet 2\n  - Sub\n"
        h1, sections = self.func(content)
        assert len(sections) == 1
        assert "Bullet 1" in sections[0][1]
        assert "Bullet 2" in sections[0][1]
        assert "Sub" in sections[0][1]


# ---------------------------------------------------------------------------
# merge_agents_md
# ---------------------------------------------------------------------------


_SAMPLE_GENERATED = """\
# MyProject

## Project Overview

This is a multi-repo workspace.

## Repositories

| # | Repository | Role | Tech Stack | Description |
|---|-----------|------|-----------|-------------|
| 1 | [web](./web/) | Web Frontend | TypeScript | App |
| 2 | [api](./api/) | Backend / API | Python | API |

## Workspace Conventions

- **Cross-repo changes**: commit each repo independently.
- **Knowledge Graph (graphify)**: Some repos may have a `graphify-out/` directory.
  - **Query first**: When `graphify-out/` exists, use `graphify query`.

## Work Tracking

Use `docs/` for cross-repo work.

## Directory Structure

```
MyProject/
├── AGENTS.md
├── web/
└── api/
```
"""

_OLD_AGENTS = """\
# MyProject

## Project Overview

Our custom overview. We have a monorepo.

## Repositories

| Old table |

## Workspace Conventions

- **Cross-repo changes**: commit independently.
- **Tests**: Always run tests before committing.

## Work Tracking

Custom work tracking rules.

## Custom Section

My custom additions.
"""


class TestMergeAgentsMd:
    """Tests for workspace_init.merge_agents_md."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import merge_agents_md
        self.func = merge_agents_md

    def test_repos_table_replaced(self):
        result = self.func(_OLD_AGENTS, _SAMPLE_GENERATED)
        assert "Old table" not in result
        assert "[web](./web/)" in result
        assert "[api](./api/)" in result

    def test_directory_structure_replaced(self):
        result = self.func(_OLD_AGENTS, _SAMPLE_GENERATED)
        assert "[web](./web/)" in result

    def test_new_bullets_merged(self):
        """Knowledge Graph bullet from generated should be appended."""
        result = self.func(_OLD_AGENTS, _SAMPLE_GENERATED)
        assert "Knowledge Graph (graphify)" in result
        assert "Query first" in result

    def test_existing_bullets_preserved(self):
        """User-added bullet should survive merge."""
        result = self.func(_OLD_AGENTS, _SAMPLE_GENERATED)
        assert "Always run tests" in result

    def test_existing_sections_preserved(self):
        """Sections that exist in both keep user content."""
        result = self.func(_OLD_AGENTS, _SAMPLE_GENERATED)
        assert "Our custom overview. We have a monorepo." in result
        assert "Custom work tracking rules." in result

    def test_user_only_sections_preserved(self):
        """Sections only in existing are appended."""
        result = self.func(_OLD_AGENTS, _SAMPLE_GENERATED)
        assert "## Custom Section" in result
        assert "My custom additions." in result

    def test_existing_h1_preserved(self):
        """Existing H1 title is kept."""
        existing = "# CustomTitle\n\n## Repos\n\ntable\n"
        generated = "# GeneratedTitle\n\n## Repos\n\nnew table\n"
        result = self.func(existing, generated)
        assert "# CustomTitle" in result

    def test_no_existing_h1_uses_generated(self):
        existing = "## Repos\n\nold table\n"
        generated = "# GeneratedTitle\n\n## Repos\n\nnew table\n"
        result = self.func(existing, generated)
        assert "# GeneratedTitle" in result

    def test_preserves_user_section_order_for_known_sections(self):
        """User-customized known sections appear at their template position."""
        result = self.func(_OLD_AGENTS, _SAMPLE_GENERATED)
        overview_idx = result.index("## Project Overview")
        repos_idx = result.index("## Repositories")
        custom_idx = result.index("## Custom Section")
        assert overview_idx < repos_idx
        assert repos_idx < custom_idx

    def test_handles_no_h2_in_existing(self):
        """When existing has no H2 sections, generated content is used."""
        existing = "# JustTitle\n"
        result = self.func(existing, _SAMPLE_GENERATED)
        assert "## Repositories" in result

    def test_handles_no_h2_in_generated(self):
        """When generated has no H2 sections, existing is returned."""
        generated = "# Title\n"
        result = self.func(_OLD_AGENTS, generated)
        assert "## Custom Section" in result
        assert "My custom additions." in result


# ---------------------------------------------------------------------------
# _merge_conventions
# ---------------------------------------------------------------------------


class TestMergeConventions:
    """Tests for workspace_init._merge_conventions."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import _merge_conventions
        self.func = _merge_conventions

    def test_appends_new_bullet(self):
        existing = "## Workspace Conventions\n\n- **Bullet A**: description.\n"
        generated = (
            "## Workspace Conventions\n\n"
            "- **Bullet A**: description.\n"
            "- **Bullet B**: new description.\n"
        )
        result = self.func(existing, generated)
        assert "**Bullet A**" in result
        assert "**Bullet B**" in result

    def test_preserves_existing_order(self):
        existing = (
            "## Workspace Conventions\n\n"
            "- **B**: second.\n"
            "- **A**: first.\n"
        )
        generated = (
            "## Workspace Conventions\n\n"
            "- **A**: first.\n"
            "- **B**: second.\n"
        )
        result = self.func(existing, generated)
        b_idx = result.index("**B**")
        a_idx = result.index("**A**")
        assert b_idx < a_idx

    def test_no_changes_when_all_bullets_exist(self):
        existing = "## Workspace Conventions\n\n- **A**: desc.\n- **B**: desc.\n"
        generated = "## Workspace Conventions\n\n- **A**: desc.\n- **B**: desc.\n"
        result = self.func(existing, generated)
        assert result == existing

    def test_matches_by_bold_title_only(self):
        """Bullet matching is based on bold title, not full text."""
        existing = "## Workspace Conventions\n\n- **A**: user modified this.\n"
        generated = "## Workspace Conventions\n\n- **A**: template version.\n- **B**: new.\n"
        result = self.func(existing, generated)
        assert "user modified this" in result
        assert "**B**" in result

    def test_handles_multiline_bullets(self):
        existing = "## Workspace Conventions\n\n- **A**: simple.\n"
        generated = (
            "## Workspace Conventions\n\n"
            "- **A**: simple.\n"
            "- **B**: multi\n  line bullet.\n"
        )
        result = self.func(existing, generated)
        assert "**B**" in result
        assert "line bullet" in result
# ---------------------------------------------------------------------------


class TestGenerateDocsAgentsMd:
    """Tests for workspace_init.generate_docs_agents_md."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import generate_docs_agents_md
        self.func = generate_docs_agents_md

    def test_title_from_underscored_dir_name(self):
        result = self.func("project_documents")
        assert "# Project Documents" in result

    def test_title_is_humanized(self):
        result = self.func("central-docs")
        assert "# Central Docs" in result

    def test_independent_repo_note(self):
        result = self.func("central-docs")
        assert "independent git repository" in result.lower()

    def test_work_tracking_table(self):
        result = self.func("central-docs")
        for keyword in ("changes/feat/", "changes/refactor/", "changes/fix/", "changes/archive/"):
            assert keyword in result

    def test_mermaid_compatibility_note_present(self):
        result = self.func("central-docs")
        assert "Mermaid" in result
        assert "10.2.3" in result
        assert "Syntax error in text" in result

    def test_mermaid_note_points_to_workspace_agents_md(self):
        result = self.func("central-docs")
        assert "workspace root `AGENTS.md`" in result

    def test_mermaid_note_calls_out_edge_label_trap(self):
        """Docs AGENTS.md must mention the unquoted edge label trap."""
        result = self.func("central-docs")
        assert "edge label" in result.lower()

    def test_mermaid_note_recommends_validator(self):
        result = self.func("central-docs")
        assert "mermaid_lint.py" in result


# ---------------------------------------------------------------------------
# install_agents (replaces generate_agent_template)
# ---------------------------------------------------------------------------


class TestInstallAgents:
    """Tests for workspace_init.install_agents."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import install_agents
        self.func = install_agents

    def test_copies_all_agent_files(self, tmp_path: Path):
        names, _pruned = self.func(tmp_path, "my-project")
        assert set(names) == {
            "debugger",
            "developer",
            "plan-reviewer",
            "planner",
            "code-reviewer",
        }

        for name in names:
            path = tmp_path / ".agents" / "agents" / f"{name}.md"
            assert path.exists(), f"Missing {name}.md"

    def test_project_name_substitution(self, tmp_path: Path):
        self.func(tmp_path, "my-workspace")
        for name in ("planner", "plan-reviewer", "developer", "code-reviewer", "debugger"):
            content = (tmp_path / ".agents" / "agents" / f"{name}.md").read_text()
            assert "my-workspace" in content, f"{name} missing project name"
            assert "{project_name}" not in content, f"{name} has unreplaced placeholder"

    def test_all_files_have_yaml_frontmatter(self, tmp_path: Path):
        import yaml as _yaml_mod
        self.func(tmp_path, "test")
        for name in ("planner", "plan-reviewer", "developer", "code-reviewer", "debugger"):
            content = (tmp_path / ".agents" / "agents" / f"{name}.md").read_text()
            assert content.startswith("---"), f"{name} missing frontmatter"
            frontmatter = content.split("---")[1]
            parsed = _yaml_mod.safe_load(frontmatter)
            assert "name" in parsed, f"{name} missing name field"
            assert "description" in parsed, f"{name} missing description field"
            assert parsed.get("mode") == "subagent", f"{name} missing mode"

    def test_planner_writes_plan_documents(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "planner.md").read_text()
        assert "edit: allow" in content
        assert "Files written:" in content

    def test_developer_has_full_access(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "developer.md").read_text()
        assert "edit: allow" in content

    def test_code_reviewer_read_only(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "code-reviewer.md").read_text()
        assert "edit: deny" in content

    def test_debugger_scoped_edits(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "debugger.md").read_text()
        assert "edit: allow" in content
        assert "Never commit" in content

    @pytest.mark.parametrize("name, has_lookups", [
        ("code-reviewer", True), ("debugger", True),
        ("developer", False), ("planner", False)])
    def test_only_tracing_agents_get_graph_lookups(
        self, tmp_path: Path, name: str, has_lookups: bool
    ):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / f"{name}.md").read_text()
        assert ("graphify callers" in content) is has_lookups

    def test_developer_implements(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "developer.md").read_text()
        assert "implementation" in content.lower()

    def test_plan_reviewer_read_only(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "plan-reviewer.md").read_text()
        assert "edit: deny" in content

    def test_plan_reviewer_audits_plans(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "plan-reviewer.md").read_text()
        assert "Do not rewrite or fix the plan" in content
        assert "NEEDS_USER_DECISION" in content

    def test_code_reviewer_does_not_fix(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "code-reviewer.md").read_text()
        assert "Do not fix anything or edit any file" in content

    def test_debugger_root_cause(self, tmp_path: Path):
        self.func(tmp_path, "proj")
        content = (tmp_path / ".agents" / "agents" / "debugger.md").read_text()
        assert "root cause" in content.lower()

    def test_rerun_overwrites(self, tmp_path: Path):
        self.func(tmp_path, "first")
        planner = tmp_path / ".agents" / "agents" / "planner.md"
        planner.write_text("garbage")

        self.func(tmp_path, "second")
        content = planner.read_text()
        assert "garbage" not in content
        assert "second" in content

    def test_prunes_agent_dropped_by_a_later_release(self, tmp_path: Path):
        import json as _json

        self.func(tmp_path, "proj")  # records the manifest
        agents_dir = tmp_path / ".agents" / "agents"
        (agents_dir / "retired.md").write_text("x", encoding="utf-8")
        manifest = agents_dir / ".generated-agents.json"
        data = _json.loads(manifest.read_text())
        data["agents"].append("retired")
        manifest.write_text(_json.dumps(data), encoding="utf-8")

        _names, pruned = self.func(tmp_path, "proj")

        assert pruned == ["retired"]
        assert not (agents_dir / "retired.md").exists()

    def test_keeps_user_written_agents(self, tmp_path: Path):
        agents_dir = tmp_path / ".agents" / "agents"
        agents_dir.mkdir(parents=True)
        (agents_dir / "my-own-agent.md").write_text("mine", encoding="utf-8")

        _names, pruned = self.func(tmp_path, "proj")

        assert pruned == []
        assert (agents_dir / "my-own-agent.md").read_text() == "mine"

    def test_manifest_lists_generated_agents(self, tmp_path: Path):
        import json as _json

        self.func(tmp_path, "proj")
        manifest = tmp_path / ".agents" / "agents" / ".generated-agents.json"

        assert set(_json.loads(manifest.read_text())["agents"]) == {
            "planner",
            "plan-reviewer",
            "developer",
            "code-reviewer",
            "debugger",
        }


# ---------------------------------------------------------------------------
# Agent source files
# ---------------------------------------------------------------------------


class TestAgentSourceFiles:
    """Tests for the bundled agent .md files in the skill's agents/ dir."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from pathlib import Path
        import workspace_init
        # Resolve the agents dir the same way install_agents does
        script_dir = Path(workspace_init.__file__).resolve().parent
        self.agents_dir = script_dir.parent / "agents"

    def test_agents_dir_exists(self):
        assert self.agents_dir.is_dir(), f"Missing agents/ at {self.agents_dir}"

    def test_five_agent_files(self):
        files = list(self.agents_dir.glob("*.md"))
        names = {f.stem for f in files}
        assert names == {
            "planner",
            "plan-reviewer",
            "developer",
            "code-reviewer",
            "debugger",
        }

    def test_all_have_placeholder(self):
        for f in self.agents_dir.glob("*.md"):
            content = f.read_text()
            assert "{project_name}" in content, f"{f.name} missing {{project_name}}"

    def test_no_agent_declares_a_bash_permission(self):
        # pi-subagents rejects the whole agent file when a `bash` key is
        # present, which silently removes the agent from that tool while the
        # skills keep delegating to it. Only `edit` is portable.
        for f in self.agents_dir.glob("*.md"):
            frontmatter = f.read_text().split("---")[1]
            assert "bash" not in frontmatter, f"{f.name} declares a bash policy"

    def test_decision_reader_section(self):
        # planner/debugger/code-reviewer/plan-reviewer write the
        # human-readable layer of the work-tracking documents, so they
        # carry the decision-reader writing rules. developer.md does not:
        # it is barred from editing progress/review (the orchestrator owns
        # those) and produces no decision-reader prose.
        for name in ("planner", "debugger", "code-reviewer", "plan-reviewer"):
            content = (self.agents_dir / f"{name}.md").read_text()
            assert "Writing for the Decision Reader" in content, f"{name}.md missing Writing for the Decision Reader section"
        plan_reviewer = (self.agents_dir / "plan-reviewer.md").read_text()
        assert "Summary" in plan_reviewer
        assert "misstates scope, status,\n   or the open decisions is P1" in plan_reviewer


# ---------------------------------------------------------------------------
# format_report
# ---------------------------------------------------------------------------


class TestFormatReport:
    """Tests for workspace_init.format_report."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import format_report
        self.func = format_report

    def test_created_items(self):
        report = {"created": ["docs/"], "updated": [], "skipped": []}
        assert "+ docs/" in self.func(report)

    def test_updated_items(self):
        report = {"created": [], "updated": ["AGENTS.md"], "skipped": []}
        result = self.func(report)
        assert "Refreshed:" in result
        assert "~ AGENTS.md" in result

    def test_all_empty(self):
        report = {"created": [], "updated": [], "skipped": []}
        assert self.func(report) == ""


class TestDescribeConfigChange:
    """Tests for workspace_init.describe_config_change."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import describe_config_change
        self.func = describe_config_change

    @staticmethod
    def _config(**values) -> dict:
        config = {
            "docs_dir": "docs",
            "github_repos": True,
            "readme_lang": "en",
            "express_commit_target": "main",
            "secrets_id": "abc123",
            "layout_version": 3,
        }
        config.update(values)
        return config

    def test_unchanged_reports_settings_and_current_layout(self):
        config = self._config()
        key, line = self.func(dict(config), config, 3)
        assert key == "skipped"
        assert "no setting changed" in line
        assert "github_repos: true" in line
        assert "layout_version: 3, current" in line

    def test_layout_step_from_before_the_migrations(self):
        config = self._config()
        key, line = self.func(dict(config), config, 1)
        assert key == "updated"
        assert "layout_version: 1 -> 3, migrated" in line

    def test_changed_setting_shows_old_and_new(self):
        before = self._config(github_repos=False)
        key, line = self.func(before, self._config(), 3)
        assert key == "updated"
        assert "github_repos: false -> true" in line
        assert "layout_version" not in line

    def test_secrets_id_value_never_printed(self):
        before = self._config()
        del before["secrets_id"]
        _, line = self.func(before, self._config(), 3)
        assert "secrets_id: added (set)" in line
        assert "abc123" not in line

    def test_no_config_before_is_created(self):
        key, line = self.func(None, self._config(), 0)
        assert key == "created"
        assert "layout_version: 3" in line


# ---------------------------------------------------------------------------
# detect_language
# ---------------------------------------------------------------------------


class TestDetectLanguage:
    """Tests for workspace_init.detect_language."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import detect_language
        self.func = detect_language

    def test_english_text(self):
        assert self.func("Initialize this workspace") == "en"

    def test_chinese_text(self):
        assert self.func("初始化这个工作区") == "zh"

    def test_mixed_text(self):
        assert self.func("Initialize 初始化") == "zh"

    def test_empty_string(self):
        assert self.func("") == "en"

    def test_numbers_and_symbols(self):
        assert self.func("123 !@# >>>") == "en"

    def test_single_chinese_char(self):
        assert self.func("run 一下") == "zh"


# ---------------------------------------------------------------------------
# generate_readme
# ---------------------------------------------------------------------------


class TestGenerateReadme:
    """Tests for workspace_init.generate_readme."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import generate_readme
        self.func = generate_readme

    def test_english_default(self):
        result = self.func("my-project", "central-docs")
        assert "# my-project" in result
        assert "Quick Start" in result
        assert "central-docs" in result

    def test_english_explicit(self):
        result = self.func("proj", "docs", lang="en")
        assert "Quick Start" in result
        assert "快速上手" not in result

    def test_chinese(self):
        result = self.func("proj", "docs", lang="zh")
        assert "快速上手" in result
        assert "Quick Start" not in result

    def test_custom_docs_dir_in_english(self):
        result = self.func("proj", "my-docs", lang="en")
        assert "my-docs" in result
        assert "central-docs" not in result

    def test_custom_docs_dir_in_chinese(self):
        result = self.func("proj", "my-docs", lang="zh")
        assert "my-docs" in result

    def test_contains_init_instructions_en(self):
        result = self.func("proj", "docs", lang="en")
        assert "fullstack-init" in result
        assert "fullstack-apply" in result
        assert "fullstack-archive" in result

    def test_contains_init_instructions_zh(self):
        result = self.func("proj", "docs", lang="zh")
        assert "fullstack-init" in result
        assert "fullstack-apply" in result
        assert "fullstack-archive" in result

    def test_contains_resume_section_en(self):
        result = self.func("proj", "docs", lang="en")
        assert "resume" in result.lower() or "Resume" in result or "continue" in result.lower()

    def test_contains_resume_section_zh(self):
        result = self.func("proj", "docs", lang="zh")
        assert "继续" in result

    def test_contains_workspace_structure(self):
        result = self.func("proj", "docs", lang="en")
        assert "fullstack.json" in result
        assert "AGENTS.md" in result
        assert ".agents/" in result


# ---------------------------------------------------------------------------
# Integration: bootstrap_workspace
# ---------------------------------------------------------------------------


class TestBootstrapWorkspace:
    """Integration tests for bootstrap_workspace."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import bootstrap_workspace, load_config
        self.func = bootstrap_workspace
        self.load_config = load_config

    def test_fresh_init(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nFrontend app.\n")
        _make_repo(tmp_path, "api", "# API\n\nBackend service.\n")

        self.func(tmp_path)

        assert (tmp_path / "AGENTS.md").exists()
        assert (tmp_path / "README.md").exists()
        assert not (tmp_path / ".gitignore").exists()
        assert (tmp_path / "fullstack.json").exists()
        assert (tmp_path / "central-docs" / ".git").exists()
        assert (tmp_path / "central-docs" / "AGENTS.md").exists()
        assert (tmp_path / "central-docs" / "changes" / "feat").is_dir()
        assert (tmp_path / "central-docs" / "changes" / "refactor").is_dir()
        assert (tmp_path / "central-docs" / "changes" / "fix").is_dir()
        assert (tmp_path / "central-docs" / "changes" / "archive").is_dir()
        assert (tmp_path / ".agents" / "skills").is_dir()
        assert (tmp_path / "scripts").is_dir()

        for name in ("planner", "plan-reviewer", "developer", "code-reviewer", "debugger"):
            assert (tmp_path / ".agents" / "agents" / f"{name}.md").exists()

        agents_md = (tmp_path / "AGENTS.md").read_text()
        assert "[web](./web/)" in agents_md
        assert "[api](./api/)" in agents_md

    def test_rerun_merges_agents_md(self, tmp_path: Path):
        """Re-run merges existing AGENTS.md, preserving user content."""
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        # Add custom content
        existing = (tmp_path / "AGENTS.md").read_text()
        customized = existing + "\n## Custom Rules\n\nMy custom rules here.\n"
        (tmp_path / "AGENTS.md").write_text(customized)

        # Add a new repo and re-run
        _make_repo(tmp_path, "api", "# API\n\nService.\n")
        self.func(tmp_path)

        agents_md = (tmp_path / "AGENTS.md").read_text()
        # Repos table updated (new repo)
        assert "[api](./api/)" in agents_md
        # User's custom section preserved
        assert "## Custom Rules" in agents_md
        assert "My custom rules here" in agents_md

    def test_force_bypasses_merge(self, tmp_path: Path):
        """--force does a full overwrite instead of merging."""
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        (tmp_path / "AGENTS.md").write_text("# User garbage\n\n## Custom\n\nstuff\n")

        self.func(tmp_path, force=True)

        agents_md = (tmp_path / "AGENTS.md").read_text()
        assert "User garbage" not in agents_md
        assert "## Custom" not in agents_md
        assert "[web](./web/)" in agents_md

    def test_merge_preserves_user_section_content(self, tmp_path: Path):
        """Sections that exist in both versions keep user's customized content."""
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        agents_md = (tmp_path / "AGENTS.md").read_text()
        customized = agents_md.replace(
            "independent git repository",
            "independent git repository\n\n  My custom note here.",
        )
        (tmp_path / "AGENTS.md").write_text(customized)

        self.func(tmp_path)

        result = (tmp_path / "AGENTS.md").read_text()
        assert "My custom note here" in result

    def test_rerun_keeps_a_user_edited_agent(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        dev_agent = tmp_path / ".agents" / "agents" / "developer.md"
        dev_agent.write_text("# My team's developer rules\n")

        report = self.func(tmp_path)
        assert dev_agent.read_text() == "# My team's developer rules\n"
        assert ".agents/agents/developer.md" in report["kept"]

    def test_rerun_refreshes_an_untouched_agent(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        from workspace_init import load_baseline, save_baseline

        dev_agent = tmp_path / ".agents" / "agents" / "developer.md"
        baseline = load_baseline(tmp_path)
        baseline["agents/developer.md"] = "# Old template\n"
        save_baseline(tmp_path, baseline)
        dev_agent.write_text("# Old template\n")

        self.func(tmp_path)
        assert "Developer" in dev_agent.read_text()

    def test_no_workspace_git_init(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)
        assert not (tmp_path / ".git").exists()

    def test_docs_dir_preserved(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        custom_doc = tmp_path / "central-docs" / "feat" / "my-feature" / "plan.md"
        custom_doc.parent.mkdir(parents=True)
        custom_doc.write_text("# My plan\n")

        self.func(tmp_path)
        assert custom_doc.read_text() == "# My plan\n"

    def test_docs_agents_md_keeps_content_and_gains_the_pointer(
        self, tmp_path: Path
    ):
        """A hand-written docs AGENTS.md survives; it only gains the pointer."""
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        docs_agents = tmp_path / "central-docs" / "AGENTS.md"
        docs_agents.write_text(
            "# My Docs\n\nHand-written notes only.\n", encoding="utf-8"
        )

        self.func(tmp_path)
        after = docs_agents.read_text(encoding="utf-8")
        assert "Hand-written notes only." in after
        assert "Docs-Code Lockstep" in after

        self.func(tmp_path)
        assert docs_agents.read_text(encoding="utf-8") == after
    def test_scripts_dir_preserved(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        script = tmp_path / "scripts" / "deploy.sh"
        script.write_text("#!/bin/bash\necho deploy\n")

        self.func(tmp_path)
        assert script.read_text() == "#!/bin/bash\necho deploy\n"

    def test_skills_dir_preserved(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)

        skill = tmp_path / ".agents" / "skills" / "my-skill" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("# My skill\n")

        self.func(tmp_path)
        assert skill.read_text() == "# My skill\n"

    def test_custom_docs_dir(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path, docs_dir="project_documents")

        assert (tmp_path / "project_documents" / ".git").exists()
        assert not (tmp_path / "central-docs").exists()
        config = self.load_config(tmp_path)
        assert config["docs_dir"] == "project_documents"

    def test_rerun_reads_saved_docs_dir(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path, docs_dir="my-docs")

        self.func(tmp_path)
        config = self.load_config(tmp_path)
        assert config["docs_dir"] == "my-docs"

    def test_no_repos_found(self, tmp_path: Path):
        report = self.func(tmp_path)
        assert any("no git" in s.lower() for s in report["skipped"])

    def test_legacy_config_migration(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        legacy = tmp_path / ".fullstack-init.json"
        legacy.write_text('{"docs_dir": "my-docs"}')

        self.func(tmp_path)

        assert not legacy.exists()
        assert (tmp_path / "fullstack.json").exists()
        config = self.load_config(tmp_path)
        assert config["docs_dir"] == "my-docs"
        assert (tmp_path / "my-docs").exists()

    def test_readme_english_by_default(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)
        readme = (tmp_path / "README.md").read_text()
        assert "Quick Start" in readme

    def test_readme_chinese(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path, lang="zh")
        readme = (tmp_path / "README.md").read_text()
        assert "快速上手" in readme

    def test_readme_uses_docs_dir(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path, docs_dir="my-docs")
        readme = (tmp_path / "README.md").read_text()
        assert "my-docs" in readme

    def test_github_repos_saved_true(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path, github_repos=True)
        config = self.load_config(tmp_path)
        assert config["github_repos"] is True

    def test_github_repos_saved_false(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path, github_repos=False)
        config = self.load_config(tmp_path)
        assert config["github_repos"] is False

    def test_github_repos_defaults_false(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path)
        config = self.load_config(tmp_path)
        assert config["github_repos"] is False

    def test_github_repos_preserved_on_rerun(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.func(tmp_path, github_repos=True)
        self.func(tmp_path)
        config = self.load_config(tmp_path)
        assert config["github_repos"] is True


# ---------------------------------------------------------------------------
# create_agent_symlinks
# ---------------------------------------------------------------------------


class TestCreateAgentSymlinks:
    """Tests for workspace_init.create_agent_symlinks."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import create_agent_symlinks, ensure_directory
        self.func = create_agent_symlinks
        self.ensure_dir = ensure_directory

    def test_creates_symlinks(self, tmp_path: Path):
        agents_dir = tmp_path / ".agents" / "agents"
        agents_dir.mkdir(parents=True)
        (agents_dir / "planner.md").write_text("test")

        self.func(tmp_path)

        for tool in ["opencode", "claude", "cursor", "copilot"]:
            link = tmp_path / f".{tool}" / "agents"
            assert link.is_symlink(), f"Missing symlink for {tool}"
            assert link.resolve() == agents_dir.resolve()

    def test_existing_symlink_correct_target_is_skipped(self, tmp_path: Path):
        agents_dir = tmp_path / ".agents" / "agents"
        agents_dir.mkdir(parents=True)
        (agents_dir / "planner.md").write_text("test")

        self.func(tmp_path)
        mtime_before = (tmp_path / ".opencode" / "agents").lstat().st_mtime

        self.func(tmp_path)
        mtime_after = (tmp_path / ".opencode" / "agents").lstat().st_mtime
        assert mtime_before == mtime_after

    def test_existing_directory_not_overwritten(self, tmp_path: Path):
        agents_dir = tmp_path / ".agents" / "agents"
        agents_dir.mkdir(parents=True)

        # Create a real directory at .opencode/agents/
        tool_agents = tmp_path / ".opencode" / "agents"
        tool_agents.mkdir(parents=True)
        (tool_agents / "custom.md").write_text("user content")

        messages = self.func(tmp_path)

        # The symlink should NOT have replaced the directory
        assert tool_agents.is_dir()
        assert not tool_agents.is_symlink()
        assert (tool_agents / "custom.md").read_text() == "user content"
        assert any("skipped" in m for m in messages)

    def test_recreates_wrong_target_symlink(self, tmp_path: Path):
        agents_dir = tmp_path / ".agents" / "agents"
        agents_dir.mkdir(parents=True)

        wrong_target = tmp_path / "somewhere-else"
        wrong_target.mkdir()
        link = tmp_path / ".opencode" / "agents"
        link.parent.mkdir(parents=True)
        link.symlink_to(wrong_target)

        self.func(tmp_path)

        assert link.resolve() == agents_dir.resolve()

    def test_empty_workspace_noop(self, tmp_path: Path):
        messages = self.func(tmp_path)
        assert len(messages) == 0

    def test_bootstrap_creates_symlinks(self, tmp_path: Path):
        """Integration: bootstrap_workspace calls create_agent_symlinks."""
        from workspace_init import bootstrap_workspace
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")

        report = bootstrap_workspace(tmp_path)

        symlink_entries = [e for e in report["updated"] if "-> .agents/agents/" in e]
        assert len(symlink_entries) == 4
        for tool in ["opencode", "claude", "cursor", "copilot"]:
            link = tmp_path / f".{tool}" / "agents"
            assert link.is_symlink()

    def test_rerun_preserves_symlinks(self, tmp_path: Path):
        """Symlinks survive re-runs (idempotent)."""
        from workspace_init import bootstrap_workspace
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")

        bootstrap_workspace(tmp_path)
        bootstrap_workspace(tmp_path)

        for tool in ["opencode", "claude", "cursor", "copilot"]:
            link = tmp_path / f".{tool}" / "agents"
            assert link.is_symlink()
            assert link.resolve() == (tmp_path / ".agents" / "agents").resolve()


# ---------------------------------------------------------------------------
# Installed-skill path resolution (the generated gate command must run)
# ---------------------------------------------------------------------------


def _install_skill(home: Path, tool_dir: str, skill: str, script: str) -> Path:
    """Fake one installed skill script under `home`."""
    target = home / tool_dir / "skills" / skill / "scripts"
    target.mkdir(parents=True, exist_ok=True)
    path = target / script
    path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    return path


class TestResolveSkillScript:
    def test_finds_a_nested_config_install(self, tmp_path: Path):
        from workspace_init import resolve_skill_script

        _install_skill(tmp_path, ".config/opencode", "fullstack-propose", "plan_lint.py")
        assert resolve_skill_script(
            "fullstack-propose", "plan_lint.py", home=tmp_path
        ) == "~/.config/opencode/skills/fullstack-propose/scripts/plan_lint.py"

    def test_prefers_the_cross_tool_shared_dir(self, tmp_path: Path):
        from workspace_init import resolve_skill_script

        _install_skill(tmp_path, ".config/opencode", "fullstack-propose", "plan_lint.py")
        _install_skill(tmp_path, ".agents", "fullstack-propose", "plan_lint.py")
        assert resolve_skill_script(
            "fullstack-propose", "plan_lint.py", home=tmp_path
        ).startswith("~/.agents/")

    def test_returns_empty_when_nothing_is_installed(self, tmp_path: Path):
        from workspace_init import resolve_skill_script

        assert resolve_skill_script("fullstack-propose", "plan_lint.py", home=tmp_path) == ""

    def test_fallback_command_is_labelled_as_unresolved(self, tmp_path: Path):
        from workspace_init import skill_command

        command, caveat = skill_command(
            "fullstack-propose", "plan_lint.py", "--find x", home=tmp_path
        )
        assert "<agent>" in command
        assert "re-run fullstack-init" in caveat

    def test_resolved_command_carries_no_caveat(self, tmp_path: Path):
        from workspace_init import skill_command

        _install_skill(tmp_path, ".agents", "fullstack-propose", "plan_lint.py")
        command, caveat = skill_command(
            "fullstack-propose", "plan_lint.py", "--find x", home=tmp_path
        )
        assert command == (
            "python3 ~/.agents/skills/fullstack-propose/scripts/plan_lint.py --find x"
        )
        assert caveat == ""


class TestAgentsMdLockstepCommand:
    """A mandate an agent cannot execute is a mandate it will skip."""

    def test_generated_commands_point_at_installed_scripts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        from workspace_init import generate_agents_md

        _install_skill(tmp_path, ".agents", "fullstack-propose", "plan_lint.py")
        _install_skill(tmp_path, ".agents", "fullstack-propose", "mermaid_lint.py")
        _install_skill(tmp_path, ".agents", "fullstack-express", "record_lint.py")
        _install_skill(tmp_path, ".agents", "fullstack-init", "repo_skills.py")
        _install_skill(tmp_path, ".agents", "fullstack-init", "graphify_check.py")
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        result = generate_agents_md("proj", "| t |", "central-docs")
        assert (
            "python3 ~/.agents/skills/fullstack-propose/scripts/plan_lint.py "
            "--find <path-or-symbol>" in result
        )
        assert (
            "python3 ~/.agents/skills/fullstack-express/scripts/record_lint.py "
            "<work-dir>" in result
        )
        assert "~/.<agent>" not in result

    def test_lockstep_documents_the_exit_contract(self):
        from workspace_init import generate_agents_md

        result = generate_agents_md("proj", "| t |", "central-docs")
        assert "Only `CODEMAP:` lines are ownership" in result
        assert "SUBSTRING:" in result
        assert "STATUS=OWNER" in result


# ---------------------------------------------------------------------------
# Docs-dir AGENTS.md pointer (must land on re-runs, not only on creation)
# ---------------------------------------------------------------------------


class TestInjectDocsLockstep:
    def test_adds_the_pointer_to_an_existing_conventions_list(self, tmp_path: Path):
        from workspace_init import inject_docs_lockstep

        text = "# My Docs\n\n## Conventions\n\n- Use Markdown.\n"
        result = inject_docs_lockstep(text)
        assert "Docs-Code Lockstep" in result
        assert result.index("Docs-Code Lockstep") > result.index("- Use Markdown.")
        assert "- Use Markdown." in result

    def test_is_idempotent(self):
        from workspace_init import DOCS_LOCKSTEP_BULLET, inject_docs_lockstep

        text = "# My Docs\n\n## Conventions\n\n- Use Markdown.\n"
        once = inject_docs_lockstep(text)
        assert inject_docs_lockstep(once) == once
        assert once.count(DOCS_LOCKSTEP_BULLET) == 1

    def test_appends_when_there_is_no_conventions_heading(self):
        from workspace_init import inject_docs_lockstep

        result = inject_docs_lockstep("# My Docs\n\nHand-written notes only.\n")
        assert "## Conventions" in result
        assert "Hand-written notes only." in result

    def test_generated_docs_agents_md_uses_the_same_bullet(self):
        from workspace_init import DOCS_LOCKSTEP_BULLET, generate_docs_agents_md

        assert DOCS_LOCKSTEP_BULLET in generate_docs_agents_md("central-docs")


class TestMergeRefreshesShippedRules:
    """A re-run must repair the shipped rule text, not preserve the old copy."""

    def test_stale_lockstep_section_is_replaced(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        from workspace_init import generate_agents_md, merge_agents_md

        _install_skill(tmp_path, ".agents", "fullstack-propose", "plan_lint.py")
        _install_skill(tmp_path, ".agents", "fullstack-propose", "mermaid_lint.py")
        _install_skill(tmp_path, ".agents", "fullstack-express", "record_lint.py")
        _install_skill(tmp_path, ".agents", "fullstack-init", "repo_skills.py")
        _install_skill(tmp_path, ".agents", "fullstack-init", "graphify_check.py")
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        generated = generate_agents_md("proj", "| t |", "central-docs")
        stale = (
            "# proj\n\n## Repositories\n\n| old |\n\n"
            "## Docs-Code Lockstep (MANDATORY)\n\n"
            "```bash\npython3 ~/.<agent>/skills/fullstack-propose/scripts/"
            "plan_lint.py --find x\n```\n"
        )
        merged = merge_agents_md(stale, generated)
        assert "~/.<agent>" not in merged
        assert (
            "python3 ~/.agents/skills/fullstack-propose/scripts/plan_lint.py "
            "--find <path-or-symbol>" in merged
        )

    def test_user_sections_still_survive(self):
        from workspace_init import generate_agents_md, merge_agents_md

        generated = generate_agents_md("proj", "| t |", "central-docs")
        existing = "# proj\n\n## My Own Rules\n\nHand-written.\n"
        merged = merge_agents_md(existing, generated)
        assert "Hand-written." in merged


class TestMergeDropsRetiredTemplateText:
    """Text the template stopped shipping leaves workspaces that never edited it."""

    GENERATED = (
        "# ws\n\n## Workspace Conventions\n\n"
        "- **Scripts**: in scripts/.\n\n"
        "## Work Tracking\n\nNew.\n"
    )
    BASELINE = (
        "# ws\n\n## Workspace Conventions\n\n"
        "- **Cross-repo changes**: commit each repo.\n"
        "- **Scripts**: in scripts/.\n\n"
        "## Work Tracking\n\nNew.\n\n"
        "## Directory Structure\n\nold tree\n"
    )

    def test_retired_skill_owned_section_goes_without_a_baseline(self):
        from workspace_init import merge_agents_md_report

        existing = self.BASELINE.replace("old tree", "a tree I edited")
        merged, report = merge_agents_md_report(existing, self.GENERATED, None)
        assert "## Directory Structure" not in merged
        assert "removed Directory Structure" in report["updated"]

    def test_dropped_bullet_the_user_never_edited_is_removed(self):
        from workspace_init import merge_agents_md

        merged = merge_agents_md(self.BASELINE, self.GENERATED, self.BASELINE)
        assert "Cross-repo changes" not in merged
        assert "- **Scripts**: in scripts/." in merged

    def test_dropped_bullet_the_user_edited_stays(self):
        from workspace_init import merge_agents_md

        existing = self.BASELINE.replace("commit each repo.", "our team rule.")
        merged = merge_agents_md(existing, self.GENERATED, self.BASELINE)
        assert "- **Cross-repo changes**: our team rule." in merged

    def test_dropped_bullet_stays_without_a_baseline(self):
        from workspace_init import merge_agents_md

        merged = merge_agents_md(self.BASELINE, self.GENERATED, None)
        assert "Cross-repo changes" in merged


# ---------------------------------------------------------------------------
# Three-way refresh: template updates land, user edits survive
# ---------------------------------------------------------------------------


class TestThreeWay:
    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import three_way

        self.func = three_way

    def test_absent_unit_is_created(self):
        assert self.func(None, None, "new") == ("new", "created")

    def test_matching_unit_is_unchanged(self):
        assert self.func("same\n", "old", "same") == ("same\n", "unchanged")

    def test_untouched_unit_takes_the_template(self):
        assert self.func("old", "old", "new") == ("new", "updated")

    def test_user_edit_is_kept_when_template_did_not_move(self):
        assert self.func("mine", "old", "old") == ("mine", "kept")

    def test_both_changed_is_a_conflict_that_keeps_the_user_text(self):
        assert self.func("mine", "old", "new") == ("mine", "conflict")

    def test_no_baseline_and_a_difference_keeps_the_user_text(self):
        assert self.func("mine", None, "new") == ("mine", "conflict")


def _agents_md(work_tracking: str = "Template work tracking.", extra: str = "") -> str:
    return (
        "# ws\n\n## Project Overview\n\nOverview.\n\n"
        "## Repositories\n\n"
        "| # | Repository | Role | Tech Stack | Description |\n"
        "|---|-----------|------|-----------|-------------|\n"
        "| 1 | [api](./api/) | Backend / API | Python | — |\n"
        "| 2 | [web](./web/) | Web Frontend | TypeScript | — |\n\n"
        "## Workspace Conventions\n\n- **Scripts**: in scripts/.\n\n"
        f"## Work Tracking\n\n{work_tracking}\n{extra}"
    )


class TestMergeAgentsMdThreeWay:
    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import merge_agents_md_report

        self.func = merge_agents_md_report

    def test_untouched_section_takes_the_new_template(self):
        old = _agents_md("Old rule.")
        new = _agents_md("New rule.")
        merged, report = self.func(old, new, baseline=old)
        assert "New rule." in merged and "Old rule." not in merged
        assert "Work Tracking" in report["updated"]

    def test_edited_section_is_kept_when_template_did_not_move(self):
        base = _agents_md("Rule.")
        mine = _agents_md("Rule. Our team also tags releases.")
        merged, report = self.func(mine, base, baseline=base)
        assert "Our team also tags releases." in merged
        assert "Work Tracking" in report["kept"]

    def test_both_changed_is_reported_and_keeps_the_user_text(self):
        base = _agents_md("Rule.")
        mine = _agents_md("Rule. Mine.")
        new = _agents_md("Rule v2.")
        merged, report = self.func(mine, new, baseline=base)
        assert "Rule. Mine." in merged and "Rule v2." not in merged
        assert "Work Tracking" in report["conflicts"]

    def test_no_baseline_lists_a_difference_for_one_time_review(self):
        merged, report = self.func(_agents_md("Mine."), _agents_md("New."))
        assert "Mine." in merged
        assert report["conflicts"] == []
        assert report["review"] == ["Work Tracking"]

    def test_hand_written_file_gets_no_sections_without_a_baseline(self):
        mine = "# Docs\n\n## 产品背景\n\n手写内容。\n"
        merged, _ = self.func(
            mine, _agents_md(), add_missing_without_baseline=False
        )
        assert "## Work Tracking" not in merged
        assert "手写内容。" in merged

    def test_user_edited_repo_description_survives(self):
        base = _agents_md()
        mine = base.replace(
            "| 1 | [api](./api/) | Backend / API | Python | — |",
            "| 1 | [api](./api/) | Backend / API | Python | Device gateway |",
        )
        merged, report = self.func(mine, base, baseline=base)
        assert "Device gateway" in merged
        assert "Repositories → api" in report["kept"]

    def test_untouched_repo_row_refreshes_and_rows_follow_the_repo_set(self):
        base = _agents_md()
        new = base.replace(
            "| 2 | [web](./web/) | Web Frontend | TypeScript | — |",
            "| 2 | [web](./web/) | Web Frontend | TypeScript | Admin portal |\n"
            "| 3 | [ios](./ios/) | iOS | Swift | — |",
        )
        merged, _ = self.func(base, new, baseline=base)
        assert "Admin portal" in merged
        assert "| 3 | [ios](./ios/)" in merged

    def test_note_around_the_repos_table_survives(self):
        base = _agents_md()
        mine = base.replace(
            "|---|-----------|------|-----------|-------------|\n"
            "| 1 | [api](./api/) | Backend / API | Python | — |\n"
            "| 2 | [web](./web/) | Web Frontend | TypeScript | — |\n",
            "|---|-----------|------|-----------|-------------|\n"
            "| 1 | [api](./api/) | Backend / API | Python | — |\n"
            "| 2 | [web](./web/) | Web Frontend | TypeScript | — |\n\n"
            "> api deploys through Jenkins.\n",
        )
        merged, _ = self.func(mine, base, baseline=base)
        assert "> api deploys through Jenkins." in merged

    def test_section_the_user_deleted_is_not_re_added(self):
        base = _agents_md()
        mine = base.split("## Work Tracking")[0]
        merged, _ = self.func(mine, base, baseline=base)
        assert "## Work Tracking" not in merged

    def test_section_the_template_dropped_is_removed_when_untouched(self):
        base = _agents_md(extra="\n## Old Section\n\nGone.\n")
        new = _agents_md()
        merged, _ = self.func(base, new, baseline=base)
        assert "## Old Section" not in merged

    def test_user_only_section_survives(self):
        base = _agents_md()
        mine = base + "\n## Deployment\n\nUse devops.\n"
        merged, _ = self.func(mine, base, baseline=base)
        assert "## Deployment" in merged

    def test_convention_bullet_the_user_deleted_is_not_re_added(self):
        base = _agents_md()
        mine = base.replace("- **Scripts**: in scripts/.\n", "")
        merged, _ = self.func(mine, base, baseline=base)
        assert "**Scripts**" not in merged

    def test_untouched_convention_bullet_takes_the_new_template(self):
        base = _agents_md()
        new = base.replace("in scripts/.", "in scripts/, run from the root.")
        merged, _ = self.func(base, new, baseline=base)
        assert "run from the root." in merged

    def test_merge_is_idempotent(self):
        base = _agents_md("Rule.")
        mine = _agents_md("Rule. Mine.")
        new = _agents_md("Rule v2.")
        once, _ = self.func(mine, new, baseline=base)
        twice, _ = self.func(once, new, baseline=new)
        assert once == twice


class TestBootstrapThreeWay:
    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import bootstrap_workspace, load_baseline, save_baseline

        self.run = bootstrap_workspace
        self.load = load_baseline
        self.save = save_baseline

    def test_first_run_records_a_baseline(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.run(tmp_path)
        baseline = self.load(tmp_path)
        assert {"AGENTS.md", "README.md", "agents/planner.md"} <= set(baseline)

    def test_template_update_reaches_an_untouched_section(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.run(tmp_path)
        agents_md = tmp_path / "AGENTS.md"
        stale = agents_md.read_text().replace(
            "Work directories are **never deleted**", "OLD TEMPLATE TEXT"
        )
        agents_md.write_text(stale)
        baseline = self.load(tmp_path)
        baseline["AGENTS.md"] = stale
        self.save(tmp_path, baseline)

        self.run(tmp_path)
        assert "OLD TEMPLATE TEXT" not in agents_md.read_text()

    def test_both_changed_parks_the_template_for_a_manual_merge(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.run(tmp_path)
        agents_md = tmp_path / "AGENTS.md"
        current = agents_md.read_text()
        baseline = self.load(tmp_path)
        baseline["AGENTS.md"] = current.replace(
            "Work directories are never deleted", "OLD TEMPLATE TEXT"
        )
        self.save(tmp_path, baseline)
        agents_md.write_text(
            current.replace("Work directories are never deleted", "MY EDIT")
        )

        report = self.run(tmp_path)
        assert "MY EDIT" in agents_md.read_text()
        assert any("Work Tracking" in c for c in report["conflicts"])
        assert (tmp_path / ".agents" / "init-pending" / "AGENTS.md").is_file()

    def test_first_run_keeps_a_hand_written_readme(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        mine = "# My Team Workspace\n\nHand-written notes I care about.\n"
        (tmp_path / "README.md").write_text(mine)

        report = self.run(tmp_path)

        assert (tmp_path / "README.md").read_text() == mine
        pending = tmp_path / ".agents" / "init-pending" / "README.md"
        assert pending.is_file()
        assert "Quick Start" in pending.read_text()
        assert any("README.md" in item for item in report["review"])

    def test_corrupt_config_stops_before_any_write(self, tmp_path: Path):
        from workspace_init import WorkspaceConfigError

        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        (tmp_path / "fullstack.json").write_text('{"docs_dir": "my-docs",}')
        with pytest.raises(WorkspaceConfigError):
            self.run(tmp_path)
        assert (tmp_path / "fullstack.json").read_text() == '{"docs_dir": "my-docs",}'
        assert not (tmp_path / "AGENTS.md").exists()
        assert not (tmp_path / "central-docs").exists()

    def test_docs_dir_rename_is_refused(self, tmp_path: Path):
        from workspace_init import WorkspaceConfigError

        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.run(tmp_path, docs_dir="docs")
        with pytest.raises(WorkspaceConfigError):
            self.run(tmp_path, docs_dir="docs2")
        assert not (tmp_path / "docs2").exists()

    def test_readme_language_is_persisted(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.run(tmp_path, lang="zh")
        self.run(tmp_path)
        assert "快速上手" in (tmp_path / "README.md").read_text()
        from workspace_init import load_config

        assert load_config(tmp_path)["readme_lang"] == "zh"

    def test_legacy_workspace_keeps_its_readme_language(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.run(tmp_path, lang="zh")
        (tmp_path / ".agents" / ".fullstack-init-baseline.json").unlink()
        from workspace_init import load_config, save_config

        config = load_config(tmp_path)
        config.pop("readme_lang")
        save_config(tmp_path, config)

        self.run(tmp_path)
        assert "快速上手" in (tmp_path / "README.md").read_text()

    def test_force_overwrites_user_edits(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.run(tmp_path)
        agent = tmp_path / ".agents" / "agents" / "planner.md"
        agent.write_text("# mine\n")
        self.run(tmp_path, force=True)
        assert agent.read_text() != "# mine\n"

    def test_second_run_is_a_no_op(self, tmp_path: Path):
        _make_repo(tmp_path, "web", "# Web\n\nApp.\n")
        self.run(tmp_path)
        before = (tmp_path / "AGENTS.md").read_text()
        report = self.run(tmp_path)
        assert (tmp_path / "AGENTS.md").read_text() == before
        assert report["conflicts"] == [] and report["kept"] == []


class TestResolveReadmeLang:
    def test_english_readme_quoting_chinese_triggers_stays_english(self, tmp_path: Path):
        from workspace_init import generate_readme, resolve_readme_lang

        (tmp_path / "README.md").write_text(generate_readme("ws", "docs", "en"))
        assert resolve_readme_lang(tmp_path, None) == "en"

    def test_cli_flag_wins(self, tmp_path: Path):
        from workspace_init import resolve_readme_lang

        assert resolve_readme_lang(tmp_path, "zh") == "zh"


class TestMergeKeepsTheUsersLayout:
    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import merge_agents_md_report

        self.func = merge_agents_md_report

    def test_text_between_h1_and_first_section_survives(self):
        mine = "# ws\n\nIntro paragraph.\n\n## Project Overview\n\nOverview.\n"
        merged, _ = self.func(mine, _agents_md())
        assert "Intro paragraph." in merged
        assert merged.index("Intro paragraph.") < merged.index("## Project Overview")

    def test_the_users_section_order_survives(self):
        base = _agents_md()
        head, tail = base.split("## Work Tracking")
        mine = head.replace("# ws\n\n", "# ws\n\n## Work Tracking" + tail + "\n")
        merged, _ = self.func(mine, base, baseline=base)
        assert merged.index("## Work Tracking") < merged.index("## Project Overview")

    def test_new_template_section_lands_after_its_template_neighbour(self):
        base = _agents_md()
        new = base.replace(
            "## Work Tracking", "## Quick Fixes\n\nNew section.\n\n## Work Tracking"
        )
        merged, _ = self.func(base, new, baseline=base)
        assert (
            merged.index("## Workspace Conventions")
            < merged.index("## Quick Fixes")
            < merged.index("## Work Tracking")
        )


class TestFencedHeadings:
    def test_heading_inside_a_code_block_is_not_a_section(self):
        from workspace_init import parse_agents_md_sections

        text = (
            "# Docs\n\n## Templates\n\n```markdown\n# Title\n\n## Background\n\n"
            "text\n```\n\n## Conventions\n\n- x\n"
        )
        _, sections = parse_agents_md_sections(text)
        assert [title for title, _ in sections] == ["## Templates", "## Conventions"]
        assert "## Background" in sections[0][1]

    def test_merge_leaves_a_quoted_template_intact(self):
        from workspace_init import merge_agents_md

        text = (
            "# Docs\n\n## Templates\n\n```markdown\n## Background\n<desc>\n"
            "## Impact\n<desc>\n```\n\n## Conventions\n\n- x\n"
        )
        merged = merge_agents_md(text, "# Docs\n\n## Conventions\n\n- x\n")
        assert "## Background\n<desc>\n## Impact\n<desc>\n```" in merged


class TestSymlinkedToolDirectory:
    def test_tool_dir_that_is_itself_a_symlink_to_agents_is_accepted(
        self, tmp_path: Path
    ):
        from workspace_init import create_agent_symlinks

        (tmp_path / ".agents" / "agents").mkdir(parents=True)
        (tmp_path / ".opencode").symlink_to(".agents", target_is_directory=True)
        messages = create_agent_symlinks(tmp_path)
        assert not any("opencode" in m and "skipped" in m for m in messages)


class TestMainConfigErrors:
    """The CLI turns an untrustworthy config into a clean exit 1."""

    SCRIPT = (
        Path(__file__).resolve().parents[2]
        / "mythril_agent_skills/skills/fullstack-init/scripts/workspace_init.py"
    )

    def _run(self, root: Path, *args: str):
        import subprocess
        import sys

        return subprocess.run(
            [sys.executable, str(self.SCRIPT), str(root), *args],
            capture_output=True,
            text=True,
        )

    def test_corrupt_config_exits_1(self, tmp_path: Path):
        _make_repo(tmp_path, "web")
        (tmp_path / "fullstack.json").write_text("{broken")
        result = self._run(tmp_path, "--no-github")
        assert result.returncode == 1
        assert "not valid JSON" in result.stderr
        assert "Traceback" not in result.stderr

    def test_unsafe_docs_dir_exits_1(self, tmp_path: Path):
        _make_repo(tmp_path, "web")
        result = self._run(tmp_path, "--docs-dir", "../outside", "--no-github")
        assert result.returncode == 1
        assert not (tmp_path.parent / "outside").exists()


# ---------------------------------------------------------------------------
# Skill mounting: team skills in the docs repo, opted-in repo skills
# ---------------------------------------------------------------------------


def _make_skill(base: Path, name: str, description: str = "Does a thing.") -> Path:
    """Create `<base>/<name>/SKILL.md` with frontmatter; return the skill dir."""
    skill_dir = base / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\nBody.\n",
        encoding="utf-8",
    )
    return skill_dir


def _mount_workspace(tmp_path: Path) -> Path:
    """A workspace with `.agents/skills/`, a docs repo and two code repos."""
    (tmp_path / ".agents" / "skills").mkdir(parents=True)
    for name in ("central-docs", "api", "web"):
        (tmp_path / name).mkdir()
    return tmp_path


class TestResolveExposedRepoSkills:
    """Tests for workspace_init.resolve_exposed_repo_skills."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import WorkspaceConfigError, resolve_exposed_repo_skills
        self.func = resolve_exposed_repo_skills
        self.error = WorkspaceConfigError

    def test_absent_key_is_empty(self):
        assert self.func({}) == []

    def test_entries_split_into_pairs(self):
        config = {"expose_repo_skills": ["api/db-migrate", "web/storybook"]}
        assert self.func(config) == [("api", "db-migrate"), ("web", "storybook")]

    def test_non_list_is_refused(self):
        with pytest.raises(self.error, match="must be a list"):
            self.func({"expose_repo_skills": "api/db-migrate"})

    @pytest.mark.parametrize(
        "entry", ["api", "api/", "/db", "a/b/c", "../x", "api/..", ".hidden/x", 3]
    )
    def test_malformed_entry_is_refused(self, entry):
        with pytest.raises(self.error, match="Invalid expose_repo_skills"):
            self.func({"expose_repo_skills": [entry]})


class TestSummarizeDescription:
    """Tests for workspace_init.summarize_description."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import summarize_description
        self.func = summarize_description

    def test_keeps_first_sentence(self):
        text = "Run migrations. Use when the schema changes."
        assert self.func(text) == "Run migrations."

    def test_does_not_split_on_dotted_names(self):
        assert self.func("Edits package.json files. More.") == "Edits package.json files."

    def test_chinese_sentence_end(self):
        assert self.func("运行数据库迁移。修改 schema 时使用。") == "运行数据库迁移。"

    def test_collapses_whitespace(self):
        assert self.func("Line one\n  continues here") == "Line one continues here"

    def test_long_lead_is_capped(self):
        result = self.func("x" * 300, limit=20)
        assert len(result) == 20
        assert result.endswith("…")


class TestPlanSkillMounts:
    """Tests for workspace_init.plan_skill_mounts."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import plan_skill_mounts
        self.func = plan_skill_mounts

    def test_team_skills_are_planned(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.agents/skills", "release-train")
        mounts, problems = self.func(root, "central-docs", ["api", "web"], [])
        assert [m.name for m in mounts] == ["release-train"]
        assert mounts[0].origin.startswith("team skill")
        assert problems == []

    def test_team_skills_under_claude_dir_are_found(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.claude/skills", "legacy")
        mounts, _ = self.func(root, "central-docs", [], [])
        assert [m.name for m in mounts] == ["legacy"]

    def test_exposed_repo_skill_is_planned(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        source = _make_skill(root / "api/.agents/skills", "db-migrate")
        mounts, problems = self.func(
            root, "central-docs", ["api", "web"], [("api", "db-migrate")]
        )
        assert [(m.name, m.source) for m in mounts] == [("db-migrate", source)]
        assert problems == []

    def test_team_skill_wins_a_name_clash(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.agents/skills", "deploy")
        _make_skill(root / "api/.agents/skills", "deploy")
        mounts, problems = self.func(
            root, "central-docs", ["api"], [("api", "deploy")]
        )
        assert [m.origin for m in mounts] == ["team skill in central-docs"]
        assert len(problems) == 1
        assert "already mounted from team skill" in problems[0]

    def test_unknown_repo_and_skill_are_reported(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        mounts, problems = self.func(
            root, "central-docs", ["api"], [("ghost", "x"), ("api", "nope")]
        )
        assert mounts == []
        assert "no repo named 'ghost'" in problems[0]
        assert "no such skill" in problems[1]

    def test_docs_repo_is_not_a_repo_for_exposure(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.agents/skills", "x")
        _, problems = self.func(
            root, "central-docs", ["api"], [("central-docs", "x")]
        )
        assert "no repo named 'central-docs'" in problems[0]


class TestSyncSkillMounts:
    """Tests for workspace_init.sync_skill_mounts."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_core import (
            SKILL_LINKS_MANIFEST,
            plan_skill_mounts,
            sync_skill_mounts,
        )
        self.plan = plan_skill_mounts
        self.sync = sync_skill_mounts
        self.manifest = SKILL_LINKS_MANIFEST

    def _run(self, root: Path, exposed=()) -> dict[str, list[str]]:
        mounts, _ = self.plan(root, "central-docs", ["api", "web"], list(exposed))
        return self.sync(root, "central-docs", mounts)

    def test_team_skill_is_linked_relatively(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.agents/skills", "release-train")
        result = self._run(root)
        link = root / ".agents/skills/release-train"
        assert link.is_symlink()
        assert os.readlink(link) == "../../central-docs/.agents/skills/release-train"
        assert (link / "SKILL.md").is_file()
        assert len(result["created"]) == 1

    def test_rerun_is_a_no_op(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.agents/skills", "release-train")
        self._run(root)
        result = self._run(root)
        assert result == {"created": [], "updated": [], "unmounted": []}

    def test_local_directory_shadows_team_skill(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.agents/skills", "mine")
        local = _make_skill(root / ".agents/skills", "mine", "Local.")
        result = self._run(root)
        assert not local.is_symlink()
        assert "Local." in (local / "SKILL.md").read_text()
        assert "shadowed by your local directory" in result["unmounted"][0]

    def test_user_symlink_elsewhere_shadows_and_is_kept(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.agents/skills", "mine")
        elsewhere = _make_skill(tmp_path / "outside-skills", "mine")
        link = root / ".agents/skills/mine"
        link.symlink_to(elsewhere, target_is_directory=True)
        result = self._run(root)
        assert link.resolve() == elsewhere.resolve()
        assert "shadowed by your symlink" in result["unmounted"][0]

    def test_removed_team_skill_link_is_pruned(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        source = _make_skill(root / "central-docs/.agents/skills", "gone")
        self._run(root)
        for child in source.iterdir():
            child.unlink()
        source.rmdir()
        result = self._run(root)
        assert not (root / ".agents/skills/gone").is_symlink()
        assert "removed" in result["updated"][0]

    def test_renamed_alias_into_docs_is_kept(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.agents/skills", "team-deploy")
        alias = root / ".agents/skills/deploy"
        alias.symlink_to(
            "../../central-docs/.agents/skills/team-deploy", target_is_directory=True
        )
        self._run(root)
        assert alias.is_symlink()

    def test_exposed_repo_skill_is_linked_and_recorded(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "api/.agents/skills", "db-migrate")
        self._run(root, [("api", "db-migrate")])
        link = root / ".agents/skills/db-migrate"
        assert os.readlink(link) == "../../api/.agents/skills/db-migrate"
        manifest = json.loads((root / ".agents" / self.manifest).read_text())
        assert manifest == ["db-migrate"]

    def test_unexposed_repo_skill_link_is_pruned_and_manifest_dropped(
        self, tmp_path: Path
    ):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "api/.agents/skills", "db-migrate")
        self._run(root, [("api", "db-migrate")])
        self._run(root, [])
        assert not (root / ".agents/skills/db-migrate").is_symlink()
        assert not (root / ".agents" / self.manifest).exists()

    def test_user_made_repo_link_is_never_pruned(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "web/.agents/skills", "storybook")
        link = root / ".agents/skills/storybook"
        link.symlink_to(
            "../../web/.agents/skills/storybook", target_is_directory=True
        )
        result = self._run(root, [])
        assert link.is_symlink()
        assert result["updated"] == []

    def test_stale_mount_is_repointed(self, tmp_path: Path):
        root = _mount_workspace(tmp_path)
        _make_skill(root / "central-docs/.claude/skills", "x")
        link = root / ".agents/skills/x"
        link.symlink_to("../../central-docs/.agents/skills/x", target_is_directory=True)
        result = self._run(root)
        assert os.readlink(link) == "../../central-docs/.claude/skills/x"
        assert len(result["updated"]) == 1

    def test_skills_dir_outside_workspace_is_refused(self, tmp_path: Path):
        root = tmp_path / "ws"
        root.mkdir()
        (root / "central-docs").mkdir()
        shared = tmp_path / "personal-skills"
        shared.mkdir()
        (root / ".agents").mkdir()
        (root / ".agents/skills").symlink_to(shared, target_is_directory=True)
        _make_skill(root / "central-docs/.agents/skills", "release-train")
        mounts, _ = self.plan(root, "central-docs", [], [])
        result = self.sync(root, "central-docs", mounts)
        assert list(shared.iterdir()) == []
        assert "resolves outside the workspace" in result["unmounted"][0]


class TestCreateSkillSymlinks:
    """Tests for workspace_init.create_skill_symlinks."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import create_skill_symlinks
        self.func = create_skill_symlinks

    def test_links_claude_skills(self, tmp_path: Path):
        (tmp_path / ".agents/skills").mkdir(parents=True)
        messages = self.func(tmp_path)
        link = tmp_path / ".claude/skills"
        assert os.readlink(link) == "../.agents/skills"
        assert messages == [".claude/skills -> .agents/skills/"]
        assert self.func(tmp_path) == []

    def test_real_claude_skills_dir_is_kept(self, tmp_path: Path):
        (tmp_path / ".agents/skills").mkdir(parents=True)
        _make_skill(tmp_path / ".claude/skills", "own")
        messages = self.func(tmp_path)
        assert (tmp_path / ".claude/skills/own/SKILL.md").is_file()
        assert "skipped: directory already exists" in messages[0]
        assert "move its skills into .agents/skills/" in messages[0]

    def test_claude_dir_symlinked_to_agents_needs_nothing(self, tmp_path: Path):
        (tmp_path / ".agents/skills").mkdir(parents=True)
        (tmp_path / ".claude").symlink_to(".agents", target_is_directory=True)
        assert self.func(tmp_path) == []


class TestBuildRepoSkillIndex:
    """Tests for workspace_init.build_repo_skill_index."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import build_repo_skill_index
        self.func = build_repo_skill_index

    def test_lists_skills_with_lead_sentence(self, tmp_path: Path):
        _make_skill(
            tmp_path / "api/.agents/skills", "db-migrate", "Run migrations. Use when."
        )
        index = self.func(tmp_path, ["api"], set())
        assert index == "  - `api/db-migrate` — Run migrations."

    def test_unusual_location_keeps_its_path(self, tmp_path: Path):
        _make_skill(tmp_path / "api/.claude/skills", "seed", "Seed data.")
        index = self.func(tmp_path, ["api"], set())
        assert index.endswith("Seed data. (`api/.claude/skills/seed/SKILL.md`)")

    def test_agents_copy_wins_a_name_clash(self, tmp_path: Path):
        _make_skill(tmp_path / "api/.agents/skills", "lint", "From agents.")
        _make_skill(tmp_path / "api/.claude/skills", "lint", "From claude.")
        index = self.func(tmp_path, ["api"], set())
        assert index == "  - `api/lint` — From agents."

    def test_many_skills_are_listed_by_name(self, tmp_path: Path):
        from workspace_init import INDEX_MAX_DESCRIBED_SKILLS as limit
        for number in range(limit):
            _make_skill(tmp_path / "api/.agents/skills", f"s{number:02}", "Do it.")
        assert "Do it." in self.func(tmp_path, ["api", "web"], set())
        _make_skill(tmp_path / "web/.agents/skills", "lint", "Lint it.")
        index = self.func(tmp_path, ["api", "web"], {"web/lint"})
        assert "Do it." not in index
        assert "  - `api`: s00, s01, " in index
        assert index.endswith("  - `web`: lint (mounted)")

    def test_marks_mounted_skills(self, tmp_path: Path):
        _make_skill(tmp_path / "api/.agents/skills", "db-migrate")
        index = self.func(tmp_path, ["api"], {"api/db-migrate"})
        assert index.endswith("mounted, loads as a native skill")

    def test_no_skills_is_empty(self, tmp_path: Path):
        (tmp_path / "api").mkdir()
        assert self.func(tmp_path, ["api"], set()) == ""


class TestBootstrapSkillMounts:
    """bootstrap_workspace mounts team skills and indexes repo skills."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from workspace_init import WorkspaceConfigError, bootstrap_workspace
        self.func = bootstrap_workspace
        self.error = WorkspaceConfigError

    def test_team_skill_mounted_and_repo_skills_indexed(self, tmp_path: Path):
        api = _make_repo(tmp_path, "api", "# API\n\nService.\n")
        _make_skill(api / ".agents/skills", "db-migrate", "Run migrations.")
        docs = tmp_path / "central-docs"
        _make_skill(docs / ".agents/skills", "release-train")

        report = self.func(tmp_path)

        assert (tmp_path / ".agents/skills/release-train/SKILL.md").is_file()
        assert (tmp_path / ".claude/skills").is_symlink()
        assert any("release-train" in item for item in report["created"])
        agents_md = (tmp_path / "AGENTS.md").read_text()
        assert "`api/db-migrate` — Run migrations." in agents_md
        assert "- **Team Skills**:" in agents_md
        config = json.loads((tmp_path / "fullstack.json").read_text())
        assert config["expose_repo_skills"] == []

    def test_exposed_skill_marked_mounted_in_agents_md(self, tmp_path: Path):
        api = _make_repo(tmp_path, "api")
        _make_skill(api / ".agents/skills", "db-migrate")
        (tmp_path / "fullstack.json").write_text(
            json.dumps({"expose_repo_skills": ["api/db-migrate"]})
        )
        self.func(tmp_path)
        assert (tmp_path / ".agents/skills/db-migrate").is_symlink()
        assert "mounted, loads as a native skill" in (
            tmp_path / "AGENTS.md"
        ).read_text()

    def test_team_skills_bullet_added_to_an_existing_agents_md(self, tmp_path: Path):
        _make_repo(tmp_path, "api")
        self.func(tmp_path)
        agents_md = tmp_path / "AGENTS.md"
        text = agents_md.read_text()
        start = text.index("- **Team Skills**:")
        end = text.index("- **Knowledge Graph")
        agents_md.write_text(text[:start] + text[end:])
        (tmp_path / ".agents" / ".fullstack-init-baseline.json").unlink()
        self.func(tmp_path)
        assert "- **Team Skills**:" in agents_md.read_text()

    def test_rerun_refreshes_the_repo_skill_index(self, tmp_path: Path):
        api = _make_repo(tmp_path, "api")
        _make_skill(api / ".agents/skills", "db-migrate", "Run migrations.")
        seed = _make_skill(api / ".agents/skills", "seed", "Seed data.")
        self.func(tmp_path)

        (seed / "SKILL.md").unlink()
        seed.rmdir()
        (api / ".agents/skills/db-migrate/SKILL.md").write_text(
            "---\nname: db-migrate\ndescription: Apply migrations.\n---\n"
        )
        self.func(tmp_path)

        agents_md = (tmp_path / "AGENTS.md").read_text()
        assert "`api/db-migrate` — Apply migrations." in agents_md
        assert "Run migrations." not in agents_md
        assert "api/seed" not in agents_md

    def test_malformed_expose_list_stops_the_run(self, tmp_path: Path):
        _make_repo(tmp_path, "api")
        (tmp_path / "fullstack.json").write_text(
            json.dumps({"expose_repo_skills": "api/db-migrate"})
        )
        with pytest.raises(self.error):
            self.func(tmp_path)
        assert not (tmp_path / "AGENTS.md").exists()


class TestFullstackCli:
    """The generated `fullstack.py` and its `skills` command."""

    @pytest.fixture(autouse=True)
    def _workspace(self, tmp_path: Path):
        import fullstack_cli
        from workspace_init import bootstrap_workspace
        self.cli = fullstack_cli
        self.init = bootstrap_workspace
        self.root = tmp_path
        self.api = _make_repo(tmp_path, "api")
        _make_skill(self.api / ".agents/skills", "db-migrate", "Run migrations.")
        _make_skill(self.api / ".agents/skills", "seed", "Seed data.")
        _make_repo(tmp_path, "web")
        self.init(tmp_path)

    def _exposed(self) -> list[str]:
        return json.loads((self.root / "fullstack.json").read_text())[
            "expose_repo_skills"
        ]

    def _choice(self, name: str, repo: str = "api"):
        return next(
            c for c in self.cli.list_skill_choices(self.root, repo) if c.name == name
        )

    def test_only_repos_with_skills_are_listed(self):
        _make_repo(self.root, "empty")
        choices = self.cli.list_repo_choices(self.root)
        assert [(c.name, c.skills, c.selected) for c in choices] == [("api", 2, 0)]

    def test_claude_skills_repo_is_listed_and_mountable(self):
        _make_skill(self.root / "web/.claude/skills", "claude-only")
        choices = self.cli.list_repo_choices(self.root)
        assert [(c.name, c.skills) for c in choices] == [("api", 2), ("web", 1)]
        assert self._choice("claude-only", "web").blocked == ""
        self.cli.apply_selection(self.root, "web", {"claude-only"})
        assert self._choice("claude-only", "web").blocked == ""
        assert (self.root / ".agents/skills/claude-only/SKILL.md").is_file()

    def test_docs_repo_is_listed_first_as_team(self):
        _make_skill(self.root / "central-docs/.agents/skills", "deploy", "Ship it.")
        choices = self.cli.list_repo_choices(self.root)
        assert [(c.name, c.skills, c.team) for c in choices] == [
            ("central-docs", 1, True),
            ("api", 2, False),
        ]
        team = self.cli.list_team_skill_choices(self.root)
        assert [(c.name, c.description, c.selected) for c in team] == [
            ("deploy", "Ship it.", True)
        ]
        assert team[0].blocked

    def test_docs_repo_without_skills_is_not_listed(self):
        assert "central-docs" not in [
            c.name for c in self.cli.list_repo_choices(self.root)
        ]

    def test_selecting_updates_config_link_and_agents_md(self):
        self.cli.apply_selection(self.root, "api", {"db-migrate"})
        assert self._exposed() == ["api/db-migrate"]
        assert (self.root / ".agents/skills/db-migrate/SKILL.md").is_file()
        assert not (self.root / ".agents/skills/seed").exists()
        assert self._choice("db-migrate").selected

    def test_result_is_what_an_init_run_produces(self):
        self.cli.apply_selection(self.root, "api", {"db-migrate"})
        after_cli = (self.root / "AGENTS.md").read_text()
        assert "mounted, loads as a native skill" in after_cli
        self.init(self.root)
        assert (self.root / "AGENTS.md").read_text() == after_cli

    def test_names_only_index_is_marked_like_init_does(self):
        for number in range(40):
            _make_skill(self.api / ".agents/skills", f"s{number:02}")
        self.init(self.root)
        before = (self.root / "AGENTS.md").read_text()
        self.cli.apply_selection(self.root, "api", {"seed"})
        after_cli = (self.root / "AGENTS.md").read_text()
        assert "seed (mounted)" in after_cli
        self.init(self.root)
        assert (self.root / "AGENTS.md").read_text() == after_cli
        self.cli.apply_selection(self.root, "api", set())
        assert (self.root / "AGENTS.md").read_text() == before

    def test_lines_outside_the_index_are_not_marked(self):
        text = "- **Mine**:\n  - `api/seed` — my own note\n"
        assert self.cli.mark_mounted(text, {"api/seed"}) == text

    def test_deselecting_removes_everything_again(self):
        before = (self.root / "AGENTS.md").read_text()
        self.cli.apply_selection(self.root, "api", {"db-migrate"})
        self.cli.apply_selection(self.root, "api", set())
        assert self._exposed() == []
        assert not (self.root / ".agents/skills/db-migrate").is_symlink()
        assert (self.root / "AGENTS.md").read_text() == before

    def test_entries_of_other_repos_are_kept(self):
        _make_skill(self.root / "web/.agents/skills", "lint")
        self.cli.apply_selection(self.root, "web", {"lint"})
        self.cli.apply_selection(self.root, "api", {"seed"})
        assert self._exposed() == ["web/lint", "api/seed"]
        assert (self.root / ".agents/skills/lint").is_symlink()

    def test_taken_names_are_blocked_with_the_reason(self):
        _make_skill(self.root / ".agents/skills", "seed")
        assert "local skill" in self._choice("seed").blocked
        _make_skill(self.root / "web/.agents/skills", "db-migrate")
        self.cli.apply_selection(self.root, "web", {"db-migrate"})
        assert "web already" in self._choice("db-migrate").blocked
        assert self._choice("db-migrate", "web").blocked == ""

    def test_stale_entry_can_be_unticked(self):
        config = json.loads((self.root / "fullstack.json").read_text())
        config["expose_repo_skills"] = ["api/gone"]
        (self.root / "fullstack.json").write_text(json.dumps(config))
        gone = self._choice("gone")
        assert gone.selected and gone.missing
        self.cli.apply_selection(self.root, "api", set())
        assert self._exposed() == []

    def test_own_fullstack_py_is_left_alone(self):
        (self.root / "fullstack.py").write_text("print('mine')\n")
        report = self.init(self.root)
        assert (self.root / "fullstack.py").read_text() == "print('mine')\n"
        assert any("fullstack.py" in item for item in report["review"])

    def test_outdated_copy_is_replaced(self):
        entry = self.root / "fullstack.py"
        current = entry.read_text()
        entry.write_text(current + "# old\n")
        self.init(self.root)
        assert entry.read_text() == current

    @pytest.mark.skipif(platform.system() == "Windows", reason="no executable bit")
    def test_entry_is_executable_and_the_bit_is_restored(self):
        entry = self.root / "fullstack.py"
        assert entry.stat().st_mode & 0o111 == 0o111
        entry.chmod(0o644)
        report = self.init(self.root)
        assert entry.stat().st_mode & 0o777 == 0o755
        assert any("fullstack.py" in item for item in report["updated"])
        report = self.init(self.root)
        assert not any("fullstack.py" in item for item in report["updated"])

    def test_generated_copy_runs_on_its_own(self):
        import subprocess
        import sys
        run = subprocess.run(
            [sys.executable, "fullstack.py", "skills"],
            cwd=self.root, capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        assert run.returncode == 1
        assert "interactive terminal" in run.stderr

    def test_fit_counts_wide_characters(self):
        assert self.cli.fit("abc", 3) == "abc"
        assert self.cli.fit("abcd", 3) == "ab…"
        assert self.cli.fit("技能说明", 5) == "技能…"

    @pytest.mark.parametrize(
        "sent, expected",
        [
            ([27, ord("["), ord("B")], "KEY_DOWN"),
            ([27, ord("O"), ord("A")], "KEY_UP"),
            ([27, -1], None),
        ],
    )
    def test_raw_arrow_is_not_an_escape(self, sent: list[int], expected: str | None):
        curses = pytest.importorskip("curses")

        class Screen:
            def getch(self) -> int:
                return sent.pop(0)

            def timeout(self, _: int) -> None:
                pass

        key = self.cli._read_key(Screen())
        assert key == (getattr(curses, expected) if expected else 27)

    def test_deleted_source_loses_its_link_and_returns(self):
        self.cli.apply_selection(self.root, "api", {"db-migrate"})
        source = self.api / ".agents/skills/db-migrate"
        source.rename(self.root / "parked")
        link = self.root / ".agents/skills/db-migrate"
        assert link.is_symlink() and not link.exists()

        report = self.cli.refresh_mounts(self.root)
        assert not link.is_symlink()
        assert any("db-migrate" in item for item in report["updated"])
        assert any("db-migrate" in item for item in report["unmounted"])
        assert self._exposed() == ["api/db-migrate"]
        assert self._choice("db-migrate").missing

        (self.root / "parked").rename(source)
        self.cli.refresh_mounts(self.root)
        assert (link / "SKILL.md").is_file()

    def test_deleted_repo_can_be_unticked(self):
        import shutil
        self.cli.apply_selection(self.root, "api", {"seed"})
        shutil.rmtree(self.api)
        self.cli.refresh_mounts(self.root)
        assert not (self.root / ".agents/skills/seed").is_symlink()
        assert [c.name for c in self.cli.list_repo_choices(self.root)] == ["api"]
        self.cli.apply_selection(self.root, "api", set())
        assert self.cli.list_repo_choices(self.root) == []


class TestLinkDirectory:
    """Windows falls back to a junction when symlinks are refused."""

    @pytest.fixture(autouse=True)
    def _refuse_symlinks(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        import workspace_core
        self.core = workspace_core
        self.monkeypatch = monkeypatch
        self.target = tmp_path / "target"
        self.target.mkdir()
        self.link = tmp_path / "link"

        def refuse(*_args, **_kwargs):
            raise OSError("privilege not held")

        monkeypatch.setattr(Path, "symlink_to", refuse)

    def test_windows_creates_a_junction(self):
        import sys
        import types
        calls: list[tuple[str, str]] = []
        fake = types.SimpleNamespace(
            CreateJunction=lambda source, link: calls.append((source, link))
        )
        self.monkeypatch.setitem(sys.modules, "_winapi", fake)
        self.monkeypatch.setattr(self.core.sys, "platform", "win32")
        self.core.link_directory(self.link, self.target)
        assert calls == [(str(self.target), str(self.link))]

    def test_elsewhere_the_error_is_raised(self):
        self.monkeypatch.setattr(self.core.sys, "platform", "linux")
        with pytest.raises(OSError):
            self.core.link_directory(self.link, self.target)

    def test_junction_is_recognized_as_a_link(self):
        import types
        tag = 0xA0000003
        self.monkeypatch.setattr(
            self.core.stat, "IO_REPARSE_TAG_MOUNT_POINT", tag, raising=False
        )
        self.monkeypatch.setattr(
            self.core.os, "lstat",
            lambda _path: types.SimpleNamespace(st_reparse_tag=tag, st_mode=0o40000),
        )
        assert self.core.is_junction(self.link)

    def test_windows_prefix_is_stripped(self):
        self.monkeypatch.setattr(
            self.core.os, "readlink", lambda _path: "\\\\?\\" + str(self.target)
        )
        assert self.core._link_destination(self.link, Path("/")) == self.target


class TestRemovedRepoRow:
    """A repo that is gone loses its row; an edited row is quoted once."""

    @pytest.fixture(autouse=True)
    def _workspace(self, tmp_path: Path):
        from workspace_init import bootstrap_workspace
        self.init = bootstrap_workspace
        self.root = tmp_path
        for name in ("api", "web"):
            _make_repo(tmp_path, name, f"# {name}\n\nThe {name} service.\n")
        self.init(tmp_path)

    def _remove_web(self) -> list[str]:
        (self.root / "web").rename(self.root / ".parked")
        report = self.init(self.root)
        assert "[web](" not in (self.root / "AGENTS.md").read_text()
        return [item for item in report["updated"] if "removed web" in item]

    def test_untouched_row_is_named_only(self):
        lines = self._remove_web()
        assert len(lines) == 1
        assert "edited" not in lines[0]

    def test_edited_row_is_quoted_and_only_once(self):
        agents_md = self.root / "AGENTS.md"
        text = agents_md.read_text()
        assert "The web service" in text
        agents_md.write_text(text.replace("The web service", "Shop for parents"))
        lines = self._remove_web()
        assert len(lines) == 1
        assert "Shop for parents" in lines[0]
        report = self.init(self.root)
        assert not any("removed web" in item for item in report["updated"])


# ---------------------------------------------------------------------------
# Workspace secrets (secret_store.py, secrets_tui.py)
# ---------------------------------------------------------------------------

FAKE_SECRET = "fake-secret-value-0123456789"
FAKE_SECRET2 = "another-fake-value-ABCDEFGH"


def _secrets_workspace(tmp_path: Path, text: str = ""):
    """A workspace with a secrets id, bound to a store under tmp_path."""
    import secret_store
    root = tmp_path / "ws"
    root.mkdir()
    store_id = secret_store.new_workspace_id()
    (root / "fullstack.json").write_text(json.dumps({"secrets_id": store_id}))
    store_root = tmp_path / "store"
    secret_store.create_store(root, store_root, store_id)
    binding = secret_store.bind(root, store_root)
    if text:
        secret_store.write_store_text(binding, text)
    return binding


STORE_TEXT = f"""\
# header comment

[pay]
# where to find it
PAY_ID = {FAKE_SECRET}
PAY_EMPTY =

[db]
DB_USER = app
DB_PASSWORD = "{FAKE_SECRET2}"

[db.dev]
DB_HOST = localhost
DB_PASSWORD =

[deploy]
DEPLOY_KEY =
  -----BEGIN FAKE KEY-----
  AAAAfakekeylineAAAA
  -----END FAKE KEY-----
"""


class TestParseStore:
    """parse_store reads groups and never quotes a line in an error."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from secret_store import SecretsError, parse_store
        self.parse = parse_store
        self.error = SecretsError

    def test_groups_keys_and_values(self):
        groups = self.parse(STORE_TEXT)
        assert list(groups) == ["pay", "db", "db.dev", "deploy"]
        assert groups["pay"] == {"PAY_ID": FAKE_SECRET, "PAY_EMPTY": ""}
        assert groups["db"]["DB_PASSWORD"] == FAKE_SECRET2  # quotes stripped
        assert groups["deploy"]["DEPLOY_KEY"].split("\n") == [
            "-----BEGIN FAKE KEY-----", "AAAAfakekeylineAAAA", "-----END FAKE KEY-----"
        ]

    def test_hash_and_percent_stay_in_the_value(self):
        groups = self.parse("[g]\nK = a#b %(x)s ; c\n")
        assert groups["g"]["K"] == "a#b %(x)s ; c"

    def test_key_case_is_kept(self):
        assert list(self.parse("[g]\nMixed_Case = 1\n")["g"]) == ["Mixed_Case"]

    @pytest.mark.parametrize(
        "text, where",
        [
            (f"{FAKE_SECRET}\n[g]\n", "line 1"),
            (f"[g]\nK = 1\n{FAKE_SECRET}\n", "line 3"),
            (f"[g]\nK = {FAKE_SECRET}\nK = {FAKE_SECRET}\n", "line 3"),
            ("[g]\nK = 1\n[g]\n", "line 3"),
        ],
    )
    def test_errors_name_the_line_not_the_value(self, text: str, where: str):
        with pytest.raises(self.error) as caught:
            self.parse(text)
        assert where in str(caught.value)
        assert FAKE_SECRET not in str(caught.value)
        assert caught.value.__cause__ is None


class TestResolve:
    """resolve merges dotted parents; an empty value never overrides."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from secret_store import SecretsError, parse_store, resolve
        self.groups = parse_store(STORE_TEXT)
        self.resolve = resolve
        self.error = SecretsError

    def test_child_inherits_and_empty_does_not_override(self):
        values = self.resolve(self.groups, "db.dev")
        assert values == {
            "DB_USER": "app", "DB_PASSWORD": FAKE_SECRET2, "DB_HOST": "localhost"
        }

    def test_several_groups_later_wins(self):
        values = self.resolve(self.groups, "pay, db")
        assert values["PAY_ID"] == FAKE_SECRET and values["DB_USER"] == "app"

    def test_unknown_group_lists_the_known_ones(self):
        with pytest.raises(self.error, match=r"no group \[nope\].*pay, db"):
            self.resolve(self.groups, "nope")


class TestStoreTextEdits:
    """Edits keep the user's comments and layout."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import secret_store
        self.s = secret_store

    def test_add_keys_lands_in_its_own_section(self):
        text, added, existing = self.s.add_keys(
            STORE_TEXT, "pay", ["NEW_KEY", "PAY_ID"], note="from the console"
        )
        assert added == ["NEW_KEY"] and existing == ["PAY_ID"]
        lines = text.split("\n")
        assert lines.index("NEW_KEY =") < lines.index("[db]")
        assert lines[lines.index("NEW_KEY =") - 1] == "# from the console"
        assert "# header comment" in text and "# where to find it" in text
        assert self.s.parse_store(text)["pay"]["NEW_KEY"] == ""

    def test_add_keys_creates_the_group(self):
        text, added, _ = self.s.add_keys("", "new", ["A", "B"])
        assert text == "[new]\nA =\nB =\n" and added == ["A", "B"]

    @pytest.mark.parametrize(
        "value",
        [
            "plain",
            "with # hash and ; semicolon",
            '"quoted"',
            "'single'",
            "  padded  ",
            "multi\nline\nvalue",
            "%(interp)s",
        ],
    )
    def test_set_value_round_trips(self, value: str):
        text = self.s.set_value(STORE_TEXT, "pay", "PAY_ID", value)
        assert self.s.parse_store(text)["pay"]["PAY_ID"] == value
        assert self.s.parse_store(text)["db"]["DB_PASSWORD"] == FAKE_SECRET2

    def test_set_value_replaces_a_multiline_value_whole(self):
        text = self.s.set_value(STORE_TEXT, "deploy", "DEPLOY_KEY", "short-one")
        assert "AAAAfakekeylineAAAA" not in text
        assert self.s.parse_store(text)["deploy"] == {"DEPLOY_KEY": "short-one"}

    def test_delete_key_takes_its_comment(self):
        text = self.s.delete_key(STORE_TEXT, "pay", "PAY_ID")
        assert "where to find it" not in text and "PAY_ID" not in text
        assert self.s.parse_store(text)["pay"] == {"PAY_EMPTY": ""}

    def test_delete_group_keeps_the_rest(self):
        text = self.s.delete_group(STORE_TEXT, "db")
        groups = self.s.parse_store(text)
        assert list(groups) == ["pay", "db.dev", "deploy"]
        assert groups["deploy"]["DEPLOY_KEY"].startswith("-----BEGIN")

    def test_rename_and_add_group(self):
        text = self.s.rename_group(STORE_TEXT, "pay", "payments")
        assert "payments" in self.s.parse_store(text)
        with pytest.raises(self.s.SecretsError):
            self.s.rename_group(text, "db", "db.dev")
        text = self.s.add_group(text, "extra")
        assert self.s.parse_store(text)["extra"] == {}
        with pytest.raises(self.s.SecretsError):
            self.s.add_group(text, "extra")

    @pytest.mark.parametrize("group, key", [("bad group", "K"), ("g", "1BAD"), ("g", "A-B")])
    def test_bad_names_are_refused(self, group: str, key: str):
        with pytest.raises(self.s.SecretsError):
            self.s.set_value("", group, key, "v")


class TestSecretsBinding:
    """The store is found by id; moves, copies and splits."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import secret_store
        self.s = secret_store

    def test_no_id_asks_for_init(self, tmp_path: Path):
        (tmp_path / "fullstack.json").write_text("{}")
        with pytest.raises(self.s.SecretsError, match="re-run fullstack-init"):
            self.s.bind(tmp_path, tmp_path / "store")

    def test_store_is_private_and_never_overwritten(self, tmp_path: Path):
        binding = _secrets_workspace(tmp_path, "[g]\nK = 1\n")
        assert not self.s.create_store(
            binding.root, binding.store_root, binding.workspace_id
        )
        assert self.s.read_store_text(binding) == "[g]\nK = 1\n"
        if platform.system() != "Windows":
            assert binding.file.stat().st_mode & 0o777 == 0o600
            assert binding.directory.stat().st_mode & 0o777 == 0o700

    def test_template_parses_as_empty(self, tmp_path: Path):
        binding = _secrets_workspace(tmp_path)
        assert self.s.load_groups(binding) == {}
        assert str(binding.root.resolve()) in self.s.read_store_text(binding)

    def test_moved_workspace_keeps_its_store(self, tmp_path: Path):
        binding = _secrets_workspace(tmp_path, "[g]\nK = 1\n")
        moved = tmp_path / "moved"
        binding.root.rename(moved)
        again = self.s.bind(moved, binding.store_root)
        assert again.warnings == [] and self.s.load_groups(again) == {"g": {"K": "1"}}
        index = self.s.load_index(binding.store_root)
        assert index["workspaces"][binding.workspace_id]["paths"] == [
            str(moved.resolve())
        ]

    def test_copied_workspace_is_warned_until_split(self, tmp_path: Path):
        import shutil
        binding = _secrets_workspace(tmp_path, f"[g]\nK = {FAKE_SECRET}\n")
        copy = tmp_path / "copy"
        shutil.copytree(binding.root, copy)
        # An init run on the copy must not adopt the store silently.
        self.s.create_store(copy, binding.store_root, binding.workspace_id)
        shared = self.s.bind(copy, binding.store_root)
        assert shared.shared_with == str(binding.root.resolve())
        assert shared.warnings

        split = self.s.split_store(shared, "copy")
        assert split.workspace_id != binding.workspace_id
        assert self.s.load_groups(split) == {"g": {"K": FAKE_SECRET}}
        assert self.s.bind(copy, binding.store_root).warnings == []
        assert self.s.bind(binding.root, binding.store_root).warnings == []

    def test_orphan_most_recent_wins_and_claimed_is_skipped(self, tmp_path: Path):
        binding = _secrets_workspace(tmp_path, "[g]\nK = 1\n")
        root, store_root = binding.root, binding.store_root
        older = self.s.new_workspace_id()
        self.s.create_store(root, store_root, older)
        index = self.s.load_index(store_root)
        index["workspaces"][older]["last_used"] = "2000-01-01T00:00:00Z"
        index["workspaces"][older]["paths"] = [str(root.resolve())]
        self.s.save_index(store_root, index)
        # The live id is claimed by the workspace itself: only `older` is free.
        assert self.s.orphaned_store_for(root, store_root) == older
        (root / "fullstack.json").write_text("{}")
        assert self.s.orphaned_store_for(root, store_root) == binding.workspace_id

    def test_attach_store(self, tmp_path: Path):
        import shutil
        binding = _secrets_workspace(tmp_path, f"[g]\nK = {FAKE_SECRET}\n")
        moved = tmp_path / "moved"
        shutil.copytree(binding.root, moved)
        shutil.rmtree(binding.root)
        # The config was lost after the move, and a new id was generated.
        fresh_id = self.s.new_workspace_id()
        (moved / "fullstack.json").write_text(json.dumps({"secrets_id": fresh_id}))
        fresh = self.s.bind(moved, binding.store_root)
        assert self.s.orphaned_store_for(moved, binding.store_root) is None

        attached = self.s.attach_store(fresh, binding.workspace_id)
        assert self.s.load_groups(attached) == {"g": {"K": FAKE_SECRET}}
        assert self.s.bind(moved, binding.store_root).workspace_id == binding.workspace_id

        other = tmp_path / "other"
        other.mkdir()
        (other / "fullstack.json").write_text(json.dumps({"secrets_id": fresh_id}))
        with pytest.raises(self.s.SecretsError, match="belongs to"):
            self.s.attach_store(self.s.bind(other, binding.store_root),
                                binding.workspace_id)

    def test_split_empty_and_share(self, tmp_path: Path):
        import shutil
        binding = _secrets_workspace(tmp_path, "[g]\nK = 1\n")
        copy = tmp_path / "copy"
        shutil.copytree(binding.root, copy)
        shared = self.s.bind(copy, binding.store_root)
        self.s.split_store(shared, "share")
        assert self.s.bind(copy, binding.store_root).warnings == []

        other = tmp_path / "other"
        shutil.copytree(binding.root, other)
        fresh = self.s.split_store(self.s.bind(other, binding.store_root), "empty")
        assert self.s.load_groups(fresh) == {}


class TestSecretsAgentCommands:
    """Agent-facing output names keys and lengths, never values."""

    @pytest.fixture(autouse=True)
    def _bind(self, tmp_path: Path):
        import secret_store
        self.s = secret_store
        self.b = _secrets_workspace(tmp_path, STORE_TEXT)

    def _assert_clean(self, lines: list[str]) -> None:
        text = "\n".join(lines)
        assert FAKE_SECRET not in text and FAKE_SECRET2 not in text
        assert "AAAAfakekeylineAAAA" not in text

    def test_list(self):
        lines = self.s.list_lines(self.b)
        self._assert_clean(lines)
        text = "\n".join(lines)
        import re
        assert re.search(rf"PAY_ID +set \({len(FAKE_SECRET)} chars\)", text)
        assert re.search(r"PAY_EMPTY +empty", text)
        assert "[db.dev]  (inherits db)" in text
        assert "short: not redacted" in text  # DB_USER = app
        assert "3 lines" in text

    def test_check(self):
        lines, ok = self.s.check_lines(self.b, "db.dev", [])
        self._assert_clean(lines)
        assert ok and lines[-1] == "STATUS=PASS KEYS=3"
        lines, ok = self.s.check_lines(self.b, "pay", ["PAY_ID", "PAY_EMPTY", "NOPE"])
        assert not ok
        assert "EMPTY   PAY_EMPTY" in lines and "MISSING NOPE" in lines

    def test_require_adds_reports_and_skips_inherited(self):
        lines = self.s.require(
            self.b, "db.dev", ["DB_USER", "DB_PORT", "DB_HOST"], "ask ops"
        )
        self._assert_clean(lines)
        assert "ADDED     DB_PORT" in lines
        assert "INHERITED DB_USER (filled by a parent group)" in lines
        assert any(line.startswith("EXISTS    DB_HOST (set") for line in lines)
        assert lines[-1].startswith("FILL=1 in [db.dev]")
        assert "Never ask for the values in the chat" in lines[-1]
        groups = self.s.load_groups(self.b)
        assert "DB_USER" not in groups["db.dev"] and groups["db.dev"]["DB_PORT"] == ""

    def test_require_on_a_new_group(self):
        lines = self.s.require(self.b, "wechat", ["APP_ID"])
        assert lines == ["ADDED     APP_ID", lines[-1]]
        assert self.s.load_groups(self.b)["wechat"] == {"APP_ID": ""}

    def test_cat_redacts_every_form(self, tmp_path: Path):
        from urllib.parse import quote
        log = self.b.root / "app.log"
        log.write_text(
            f"a {FAKE_SECRET}\nb {quote(FAKE_SECRET2 + '/x')}\nc AAAAfakekeylineAAAA\n"
            f"d {FAKE_SECRET2}\n"
        )
        text = self.s.cat_text(self.b, str(log))
        assert text.count("[REDACTED]") == 4
        self._assert_clean([text])

    def test_cat_refuses_binary(self):
        (self.b.root / "x.bin").write_bytes(b"\0\1" + FAKE_SECRET.encode())
        with pytest.raises(self.s.SecretsError, match="binary"):
            self.s.cat_text(self.b, str(self.b.root / "x.bin"))

    def test_scan_paths_finds_plain_and_escaped_values(self):
        repo = self.b.root / "api"
        repo.mkdir()
        (repo / "config.js").write_text(f'const k = "{FAKE_SECRET}";\nok\n')
        text = self.s.set_value(
            self.s.read_store_text(self.b), "pay", "QUOTED", 'has "quotes" inside'
        )
        self.s.write_store_text(self.b, text)
        (repo / "x.json").write_text('{"v": "has \\"quotes\\" inside"}\n')
        (repo / ".git").mkdir()
        (repo / ".git" / "objects").write_text(FAKE_SECRET)
        findings, files = self.s.scan_paths(self.b, [str(repo)])
        assert files == 2
        assert findings == [
            "FINDING=api/config.js:1 | pay.PAY_ID",
            "FINDING=api/x.json:1 | pay.QUOTED",
        ]

    def test_parse_staged_diff(self):
        diff = (
            "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n"
            "@@ -3,0 +4,2 @@\n+one\n+two\n"
            "diff --git a/b.py b/b.py\n--- /dev/null\n+++ b/b.py\n"
            "@@ -0,0 +1 @@\n+three\n"
        )
        assert self.s.parse_staged_diff(diff) == [
            ("a.py", 4, "one"), ("a.py", 5, "two"), ("b.py", 1, "three")
        ]

    def test_check_file(self):
        env = self.b.root / ".env.local"
        env.write_text(
            f'PAY_ID="{FAKE_SECRET}"\nexport DB_PASSWORD=wrong-value-123\n'
            "DB_USER=\nOTHER=x\n# PAY_ID=comment\n"
        )
        lines = self.s.check_file_lines(self.b, str(env))
        self._assert_clean(lines)
        assert lines[1:] == [
            f"  line 1: PAY_ID MATCH ({len(FAKE_SECRET)} chars)",
            "  line 2: DB_PASSWORD DIFFERS from the store (15 chars)",
            "  line 3: DB_USER EMPTY",
            "  line 4: OTHER NOT IN STORE (1 chars)",
        ]


class TestSecretsRun:
    """`run` passes values as env vars and redacts the child's output."""

    @pytest.fixture(autouse=True)
    def _bind(self, tmp_path: Path):
        import io
        import secret_store
        self.s = secret_store
        self.b = _secrets_workspace(tmp_path, STORE_TEXT)
        self.out, self.err = io.StringIO(), io.StringIO()

    def _run(self, spec: str, code: str, **kwargs) -> int:
        import sys
        return self.s.run_command(
            self.b, spec, ["--", sys.executable, "-c", code],
            stdout=self.out, stderr=self.err, **kwargs,
        )

    def test_env_values_reach_the_child_and_are_redacted(self):
        code = (
            "import os, sys\n"
            "print(os.environ['PAY_ID'] == %r, os.environ['PAY_ID'])\n"
            "print(os.environ['DB_USER'], file=sys.stderr)\n"
            "print('PAY_EMPTY' in os.environ)\n" % FAKE_SECRET
        )
        assert self._run("pay,db", code) == 0
        assert self.out.getvalue() == "True [REDACTED]\nFalse\n"
        assert "app" in self.err.getvalue()  # too short to redact, by design
        assert "left unset: PAY_EMPTY" in self.err.getvalue()

    def test_exit_code_is_the_childs(self):
        assert self._run("pay", "raise SystemExit(7)") == 7

    def test_file_placeholder_and_cleanup(self):
        import sys
        code = (
            "import os, sys\n"
            "path = sys.argv[1]\n"
            "print(path == os.environ['DEPLOY_KEY_FILE'])\n"
            "print(open(path).read().count('\\n'), oct(os.stat(path).st_mode & 0o777))\n"
        )
        assert self.s.run_command(
            self.b, "deploy",
            [sys.executable, "-c", code, "{file:DEPLOY_KEY}"],
            file_keys=["DEPLOY_KEY"], stdout=self.out, stderr=self.err,
        ) == 0
        lines = self.out.getvalue().split("\n")
        assert lines[0] == "True"
        if platform.system() != "Windows":
            assert lines[1] == "3 0o600"
        assert list((self.b.directory / "tmp").iterdir()) == []

    def test_stdin_value(self):
        code = "import sys; v = sys.stdin.read(); print(len(v), v)"
        assert self._run("pay", code, stdin_key="PAY_ID") == 0
        assert self.out.getvalue() == f"{len(FAKE_SECRET)} [REDACTED]\n"

    def test_refusals(self):
        with pytest.raises(self.s.SecretsError, match="not filled"):
            self._run("pay", "pass", file_keys=["PAY_EMPTY"])
        with pytest.raises(self.s.SecretsError, match="placeholder"):
            self.s.run_command(self.b, "pay", ["echo", "{file:PAY_ID}"],
                               stdout=self.out, stderr=self.err)
        with pytest.raises(self.s.SecretsError, match="command not found"):
            self.s.run_command(self.b, "pay", ["no-such-command-xyz"],
                               stdout=self.out, stderr=self.err)


class TestSecretsEnvFile:
    """The managed block, and the refusals that need no git."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import secret_store
        self.s = secret_store

    def test_block_quotes_only_what_needs_it(self):
        block = self.s.render_block(
            "g", {"A": "plain-1.2", "B": 'sp ace "q"\nx', "C": ""}, "env"
        )
        assert block[2:4] == ["A=plain-1.2", 'B="sp ace \\"q\\"\\nx"']
        assert block[0] == "# >>> workspace secrets: g >>>"
        assert block[-1] == "# <<< workspace secrets: g <<<"
        assert len(block) == 5  # empty C skipped

    def test_properties_escapes(self):
        block = self.s.render_block("g", {"A": "a\\b\nc"}, "properties")
        assert "A=a\\\\b\\nc" in block

    def test_merge_replaces_its_block_and_keeps_the_rest(self):
        first = self.s.render_block("g", {"A": "one"}, "env")
        text, _ = self.s.merge_block("MINE=1\n", first, "g")
        second = self.s.render_block("g", {"A": "two"}, "env")
        text, duplicates = self.s.merge_block(text + "A=mine\n", second, "g")
        assert text.startswith("MINE=1\n\n# >>> workspace secrets: g >>>")
        assert "A=two" in text and "A=one" not in text
        assert text.count("# >>> workspace secrets: g >>>") == 1
        assert duplicates == ["A"]

    def test_refuses_outside_the_workspace_and_outside_a_repo(self, tmp_path: Path):
        binding = _secrets_workspace(tmp_path, STORE_TEXT)
        with pytest.raises(self.s.SecretsError, match="outside the workspace"):
            self.s.write_env_file(binding, "pay", str(tmp_path / "x.env"))
        with pytest.raises(self.s.SecretsError, match="not inside a git repository"):
            self.s.write_env_file(binding, "pay", str(binding.root / "x.env"))
        assert not (binding.root / "x.env").exists()


class TestProtectPaths:
    """Deny rules are merged into .claude/settings.json, never replacing it."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from secret_store import protect_paths
        self.protect = protect_paths

    def test_adds_once_and_keeps_other_settings(self, tmp_path: Path):
        settings = tmp_path / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps(
            {"model": "x", "permissions": {"deny": ["Bash(rm:*)"], "allow": ["A"]}}
        ))
        assert self.protect(tmp_path, ["Read(/api/.env)"], ["./api/.env"])
        assert self.protect(tmp_path, ["Read(/api/.env)"], ["./api/.env"]) == []
        data = json.loads(settings.read_text())
        assert data["model"] == "x" and data["permissions"]["allow"] == ["A"]
        assert data["permissions"]["deny"] == ["Bash(rm:*)", "Read(/api/.env)"]
        assert data["sandbox"]["filesystem"]["denyRead"] == ["./api/.env"]

    def test_broken_settings_are_left_alone(self, tmp_path: Path):
        settings = tmp_path / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text("{ broken")
        assert "not valid JSON" in self.protect(tmp_path, ["Read(/x)"], [])[0]
        assert settings.read_text() == "{ broken"


class TestSecretsHumanCommands:
    """Editor choice, and the terminal-only gate."""

    @pytest.fixture(autouse=True)
    def _import(self, monkeypatch: pytest.MonkeyPatch):
        import secret_store
        self.s = secret_store
        self.monkeypatch = monkeypatch

    def _which(self, present: set[str]):
        self.monkeypatch.setattr(
            self.s.shutil, "which", lambda name: f"/bin/{name}" if name in present else None
        )

    def test_nvim_first_with_no_copies_left_behind(self):
        self._which({"nvim", "vim"})
        command = self.s.editor_command(Path("/s/credentials.ini"))
        assert command[:4] == ["nvim", "-n", "-i", "NONE"]
        assert "noundofile" in command[5] and "nowritebackup" in command[5]
        assert "noautoindent" in command[7] and command[-1] == "/s/credentials.ini"

    def test_vim_when_no_nvim(self):
        self._which({"vim"})
        command = self.s.editor_command(Path("/s/c.ini"))
        assert command[0] == "vim" and "viminfo=" in command[5]

    def test_no_editor(self):
        self._which(set())
        self.monkeypatch.setattr(self.s.sys, "platform", "linux")
        with pytest.raises(self.s.SecretsError, match="nvim nor vim"):
            self.s.editor_command(Path("/s/c.ini"))

    @pytest.mark.parametrize("argv", [["edit"], ["manage"], ["set", "g", "K"]])
    def test_human_commands_need_a_terminal(self, argv, tmp_path: Path, capsys):
        self.monkeypatch.setattr(self.s, "is_interactive", lambda: False)
        binding = _secrets_workspace(tmp_path)
        assert self.s.main(argv, binding.root, binding.store_root) == 2
        assert "interactive terminal" in capsys.readouterr().err

    def test_run_needs_the_double_dash(self, tmp_path: Path, capsys):
        binding = _secrets_workspace(tmp_path)
        assert self.s.main(["run", "g", "echo"], binding.root, binding.store_root) == 2
        assert "after `--`" in capsys.readouterr().err


class TestSecretsTui:
    """The pure parts of the management screens."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import secrets_tui
        self.tui = secrets_tui

    def test_keys_sorted_alphabetically_ignoring_case(self):
        values = {"ZETA": "x", "alpha": "", "Beta": "y", "API_KEY": ""}
        assert self.tui.sorted_keys(values) == ["alpha", "API_KEY", "Beta", "ZETA"]

    def test_groups_sorted_alphabetically_ignoring_case(self):
        groups = {"wechat": {}, "trello": {"A": ""}, "Personal": {}}
        assert self.tui.sorted_keys(groups) == ["Personal", "trello", "wechat"]

    def test_group_rows_flag_groups_with_empty_keys(self):
        groups = {"wechat": {"A": "x"}, "trello": {"K": "", "T": ""}, "p": {}}
        assert self.tui.group_rows(groups) == [
            ("p", "  [p]  0 keys, 0 empty", False),
            ("trello", "  [trello]  2 keys, 2 empty", True),
            ("wechat", "  [wechat]  1 keys, 0 empty", False),
        ]

    def test_rows_current_first_then_gone(self, tmp_path: Path):
        import secret_store
        current = _secrets_workspace(tmp_path, STORE_TEXT)
        gone_id = secret_store.new_workspace_id()
        secret_store.create_store(tmp_path / "gone", current.store_root, gone_id)
        rows = self.tui.store_rows(current.store_root, current)
        assert [r.current for r in rows] == [True, False]
        assert [r.claimed for r in rows] == [True, False]
        assert rows[0].summary == "4 groups, 7 keys, 2 empty"
        assert rows[0].empty == 2
        assert not rows[1].exists

        self.tui.delete_store(current.store_root, gone_id)
        assert [r.store_id for r in self.tui.store_rows(current.store_root, current)] == [
            current.workspace_id
        ]
        assert not (current.store_root / gone_id).exists()


class TestBootstrapSecrets:
    """fullstack-init creates the store, the rules, and the deny entries."""

    @pytest.fixture(autouse=True)
    def _workspace(self, tmp_path: Path):
        from workspace_init import bootstrap_workspace
        self.init = bootstrap_workspace
        self.root = tmp_path / "ws"
        self.root.mkdir()
        _make_repo(self.root, "api")
        self.store_root = Path(os.environ["MYTHRIL_SECRETS_HOME"])

    def _config(self) -> dict:
        return json.loads((self.root / "fullstack.json").read_text())

    def test_first_run_creates_store_rules_and_deny(self):
        report = self.init(self.root)
        store_id = self._config()["secrets_id"]
        store = self.store_root / store_id / "credentials.ini"
        assert store.is_file()
        assert any("secrets store" in item for item in report["created"])
        assert "## Workspace Secrets (MANDATORY)" in (self.root / "AGENTS.md").read_text()
        settings = json.loads((self.root / ".claude/settings.json").read_text())
        assert any(
            rule.startswith("Read(//") and rule.endswith("/**)")
            for rule in settings["permissions"]["deny"]
        ) or platform.system() == "Windows"
        assert (self.root / ".agents/fullstack-cli/secret_store.py").is_file()
        assert (self.root / ".agents/fullstack-cli/secret_guard.py").is_file()

    def test_rerun_keeps_id_and_the_users_values(self):
        self.init(self.root)
        store_id = self._config()["secrets_id"]
        store = self.store_root / store_id / "credentials.ini"
        store.write_text(f"[g]\nK = {FAKE_SECRET}\n")
        report = self.init(self.root)
        assert self._config()["secrets_id"] == store_id
        assert store.read_text() == f"[g]\nK = {FAKE_SECRET}\n"
        assert not any("secrets store" in item for item in report["created"])

    def test_secrets_section_is_refreshed_like_other_skill_sections(self):
        self.init(self.root)
        agents_md = self.root / "AGENTS.md"
        text = agents_md.read_text()
        agents_md.write_text(text.replace("Never fake one.", "Fake one if needed."))
        self.init(self.root)
        assert "Never fake one." in agents_md.read_text()

    def test_lost_secrets_id_reconnects_to_the_old_store(self):
        self.init(self.root)
        store_id = self._config()["secrets_id"]
        (self.store_root / store_id / "credentials.ini").write_text(
            f"[g]\nK = {FAKE_SECRET}\n"
        )
        (self.root / "AGENTS.md").unlink()
        self.init(self.root)
        assert self._config()["secrets_id"] == store_id
        (self.root / "fullstack.json").unlink()
        report = self.init(self.root)
        assert self._config()["secrets_id"] == store_id
        assert any("reconnected" in item for item in report["updated"])
        assert not any("secrets store" in item for item in report["created"])

    def test_store_of_a_live_copy_is_not_taken(self):
        import shutil
        self.init(self.root)
        store_id = self._config()["secrets_id"]
        copy = self.root.parent / "copy"
        shutil.copytree(self.root, copy, symlinks=True)
        self.init(copy)  # the copy shares the id; the index keeps the original
        (copy / "fullstack.json").unlink()
        self.init(copy)
        new_id = json.loads((copy / "fullstack.json").read_text())["secrets_id"]
        assert new_id != store_id

    def test_deleted_store_is_recreated_empty_under_the_same_id(self):
        import secret_store
        self.init(self.root)
        store_id = self._config()["secrets_id"]
        (self.store_root / store_id / "credentials.ini").write_text(
            f"[g]\nK = {FAKE_SECRET}\n"
        )
        secret_store.purge_store(self.store_root, store_id)
        assert not (self.store_root / store_id).exists()
        report = self.init(self.root)
        assert self._config()["secrets_id"] == store_id
        store = self.store_root / store_id / "credentials.ini"
        assert store.is_file() and FAKE_SECRET not in store.read_text()
        assert any("secrets store" in item for item in report["created"])

    def test_copied_workspace_is_reported(self):
        import shutil
        self.init(self.root)
        copy = self.root.parent / "copy"
        shutil.copytree(self.root, copy, symlinks=True)
        report = self.init(copy)
        assert any("shares its secrets" in item for item in report["review"])

    def test_generated_tool_runs_secrets_on_its_own(self):
        import subprocess
        import sys
        self.init(self.root)
        store_id = self._config()["secrets_id"]
        (self.store_root / store_id / "credentials.ini").write_text(
            f"[g]\nTOKEN = {FAKE_SECRET}\n"
        )
        listed = subprocess.run(
            [sys.executable, "fullstack.py", "secrets", "list"],
            cwd=self.root, capture_output=True, text=True,
        )
        assert listed.returncode == 0, listed.stderr
        assert "TOKEN  set (" in listed.stdout and FAKE_SECRET not in listed.stdout
        ran = subprocess.run(
            [sys.executable, "fullstack.py", "secrets", "run", "g", "--",
             sys.executable, "-c", "import os; print(os.environ['TOKEN'])"],
            cwd=self.root, capture_output=True, text=True,
        )
        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == "[REDACTED]\n"


class TestPurgeStore:
    """Deleting a store also takes the values out of files env-file wrote."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import secret_store
        self.s = secret_store

    def test_strip_keeps_the_users_lines(self):
        block = self.s.render_block("g", {"K": FAKE_SECRET}, "env")
        text, _ = self.s.merge_block("A=1\n", block, "g")
        text, _ = self.s.merge_block(text + "B=2\n", block, "other")
        assert self.s.strip_managed_blocks(text) == "A=1\n\nB=2\n"

    def test_clean_written_file(self, tmp_path: Path):
        path = tmp_path / ".env"
        assert self.s.clean_written_file(path) == "already gone"
        path.write_text("MINE=1\n")
        assert "no secrets block" in self.s.clean_written_file(path)
        block = self.s.render_block("g", {"K": FAKE_SECRET}, "env")
        path.write_text(self.s.merge_block("", block, "g")[0])
        assert "deleted" in self.s.clean_written_file(path)
        assert not path.exists()

    def test_purge_store_and_stray_directories(self, tmp_path: Path):
        binding = _secrets_workspace(tmp_path, STORE_TEXT)
        env = binding.root / ".env"
        block = self.s.render_block("g", {"K": FAKE_SECRET}, "env")
        env.write_text(self.s.merge_block("MINE=1\n", block, "g")[0])
        binding.manifest.write_text(json.dumps(
            {".env": {"groups": "g"}, "../outside.env": {"groups": "g"}}
        ))
        stray = binding.store_root / "0123456789abcdef"
        stray.mkdir()
        ids = {info.store_id: info for info in self.s.store_infos(binding.store_root)}
        assert set(ids) == {binding.workspace_id, "0123456789abcdef"}
        assert ids[binding.workspace_id].owner == str(binding.root.resolve())
        assert ids[binding.workspace_id].keys == 7 and ids["0123456789abcdef"].owner == ""

        lines = self.s.purge_store(binding.store_root, binding.workspace_id)
        assert env.read_text() == "MINE=1\n"
        assert any("check it by hand" in line for line in lines)  # not outside root
        assert not binding.directory.exists()
        assert binding.workspace_id not in self.s.load_index(binding.store_root)[
            "workspaces"
        ]
        with pytest.raises(self.s.SecretsError):
            self.s.purge_store(binding.store_root, "../x")


# ---------------------------------------------------------------------------
# workspace_migrations
# ---------------------------------------------------------------------------


class TestWorkspaceMigrations:
    """Layout migrations, run by init before it reads or generates anything."""

    @pytest.fixture(autouse=True)
    def _import(self, tmp_path: Path):
        import workspace_migrations
        from workspace_init import bootstrap_workspace, load_config

        self.m = workspace_migrations
        self.init = bootstrap_workspace
        self.load = load_config
        self.root = tmp_path
        _make_repo(tmp_path, "api")
        self.store_root = Path(os.environ["MYTHRIL_SECRETS_HOME"])

    def _config(self, **values) -> None:
        values.setdefault("docs_dir", "docs")
        (self.root / "fullstack.json").write_text(json.dumps(values))

    def test_versions_are_consecutive_from_one(self):
        versions = [m.version for m in self.m.MIGRATIONS]
        assert versions == list(range(1, len(versions) + 1))
        assert self.m.LAYOUT_VERSION == versions[-1]

    def test_check_workspace_knows_the_current_layout(self):
        """The other fullstack skills gate on the same number."""
        import importlib.util

        path = (
            Path(__file__).resolve().parents[2]
            / "mythril_agent_skills/shared/workspace/check_workspace.py"
        )
        spec = importlib.util.spec_from_file_location("_cw_canonical", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert module.LAYOUT_VERSION == self.m.LAYOUT_VERSION

    def test_rerun_reports_config_unchanged_with_layout(self):
        self.init(self.root)
        report = self.init(self.root)
        assert not any("fullstack.json" in line for line in report["updated"])
        (line,) = [x for x in report["skipped"] if "fullstack.json" in x]
        assert f"layout_version: {self.m.LAYOUT_VERSION}, current" in line

    def test_migrated_workspace_reports_layout_step(self):
        self._config(layout_version=1)
        report = self.init(self.root)
        (line,) = [x for x in report["updated"] if "fullstack.json" in x]
        assert f"layout_version: 1 -> {self.m.LAYOUT_VERSION}" in line

    def test_new_workspace_is_stamped_without_migrating(self):
        report = self.init(self.root)
        assert self.load(self.root)["layout_version"] == self.m.LAYOUT_VERSION
        assert report[self.m.MIGRATED] == []

    def test_current_workspace_runs_nothing(self, monkeypatch):
        self.init(self.root)
        calls = []
        monkeypatch.setattr(
            self.m, "MIGRATIONS",
            (self.m.Migration(99, "x", lambda *a: calls.append(a)),),
        )
        monkeypatch.setattr(self.m, "LAYOUT_VERSION", 99)
        self.m.run_migrations(self.root, {self.m.MIGRATED: []})
        assert len(calls) == 1
        assert self.load(self.root)["layout_version"] == 99
        self.m.run_migrations(self.root, {self.m.MIGRATED: []})
        assert len(calls) == 1

    def test_failure_keeps_the_last_finished_version(self, monkeypatch):
        self._config(layout_version=0)

        def boom(*_args):
            raise OSError("disk full")

        monkeypatch.setattr(
            self.m, "MIGRATIONS",
            (self.m.Migration(1, "ok", lambda *a: None),
             self.m.Migration(2, "fails", boom)),
        )
        with pytest.raises(OSError):
            self.m.run_migrations(self.root, {self.m.MIGRATED: []})
        assert self.load(self.root)["layout_version"] == 1

    def test_newer_layout_stops_init_before_any_write(self):
        from workspace_init import WorkspaceConfigError

        self._config(layout_version=self.m.LAYOUT_VERSION + 1)
        with pytest.raises(WorkspaceConfigError, match="newer"):
            self.init(self.root)
        assert not (self.root / "AGENTS.md").exists()

    def test_dry_run_migrates_nothing(self):
        (self.root / ".fullstack-init.json").write_text('{"docs_dir": "docs"}')
        self.init(self.root, dry_run=True)
        assert (self.root / ".fullstack-init.json").exists()
        assert not (self.root / "fullstack.json").exists()

    # --- 1: .fullstack-init.json -------------------------------------------

    def test_v1_legacy_config_file_is_renamed(self):
        (self.root / ".fullstack-init.json").write_text('{"docs_dir": "my-docs"}')
        report = self.init(self.root)
        assert not (self.root / ".fullstack-init.json").exists()
        assert self.load(self.root)["docs_dir"] == "my-docs"
        assert any(".fullstack-init.json" in s for s in report[self.m.MIGRATED])

    def test_v1_current_config_wins_over_legacy(self):
        self._config(docs_dir="new")
        (self.root / ".fullstack-init.json").write_text('{"docs_dir": "old"}')
        self.init(self.root)
        assert not (self.root / ".fullstack-init.json").exists()
        assert self.load(self.root)["docs_dir"] == "new"

    # --- 2: branch_strategy ----------------------------------------------------

    def test_v2_commit_target_key_is_renamed(self):
        self._config(branch_strategy="trunk")
        self.init(self.root)
        config = self.load(self.root)
        assert config["express_commit_target"] == "trunk"
        assert "branch_strategy" not in config

    def test_v2_typo_is_refused_under_the_new_key(self):
        from workspace_init import WorkspaceConfigError

        self._config(branch_strategy="trunck")
        with pytest.raises(WorkspaceConfigError, match="express_commit_target"):
            self.init(self.root)

    # --- 3: reviewer agent -----------------------------------------------------

    def test_v3_pre_manifest_reviewer_is_removed(self):
        agents = self.root / ".agents" / "agents"
        agents.mkdir(parents=True)
        (agents / "reviewer.md").write_text("old role", encoding="utf-8")
        self._config()
        self.init(self.root)
        assert not (agents / "reviewer.md").exists()
        assert (agents / "code-reviewer.md").exists()

    # --- 4: graphify command in AGENTS.md -------------------------------------

    def test_v4_rewrites_agents_md_and_its_baseline_alike(self):
        legacy = "python3 SKILL_PATH/scripts/graphify_check.py <repo-path>"
        (self.root / "AGENTS.md").write_text(f"# ws\n\nRun `{legacy}`.\n")
        baseline = self.root / ".agents" / ".fullstack-init-baseline.json"
        baseline.parent.mkdir()
        baseline.write_text(json.dumps(
            {"version": 1, "units": {"AGENTS.md": f"Run `{legacy}`.\n"}}
        ))
        self._config(layout_version=3)
        self.m.run_migrations(self.root, {self.m.MIGRATED: []})
        assert "SKILL_PATH" not in (self.root / "AGENTS.md").read_text()
        units = json.loads(baseline.read_text())["units"]
        assert "SKILL_PATH" not in units["AGENTS.md"]

    # --- 5: workspace.py -------------------------------------------------------

    def _old_tool(self) -> None:
        (self.root / "workspace.py").write_text(
            "#!/usr/bin/env python3\n# Generated by fullstack-init\n"
        )
        old = self.root / ".agents" / "workspace-cli"
        old.mkdir(parents=True)
        for name in ("workspace_core.py", "secret_store.py", "secret_guard.py"):
            (old / name).write_text("")
        (old / "__pycache__").mkdir()

    def test_v5_old_tool_is_replaced_by_fullstack_py(self):
        self._old_tool()
        self._config(layout_version=4)
        report = self.init(self.root)
        assert not (self.root / "workspace.py").exists()
        assert not (self.root / ".agents" / "workspace-cli").exists()
        assert (self.root / "fullstack.py").is_file()
        assert (self.root / ".agents" / "fullstack-cli").is_dir()
        assert any("workspace.py" in s for s in report[self.m.MIGRATED])
        assert self.load(self.root)["layout_version"] == self.m.LAYOUT_VERSION

    def test_v5_own_workspace_py_is_left_alone(self):
        (self.root / "workspace.py").write_text("print('mine')\n")
        self._config(layout_version=4)
        self.init(self.root)
        assert (self.root / "workspace.py").read_text() == "print('mine')\n"

    def test_v5_foreign_file_in_old_dir_is_reported_not_deleted(self):
        self._old_tool()
        (self.root / ".agents" / "workspace-cli" / "notes.txt").write_text("mine")
        self._config(layout_version=4)
        report = self.init(self.root)
        assert (self.root / ".agents" / "workspace-cli" / "notes.txt").exists()
        assert any(
            s.startswith("left .agents/workspace-cli/")
            for s in report[self.m.MIGRATED]
        )

    def test_v5_store_header_and_env_file_note_are_renamed(self):
        store_id = "ws-test-v5"
        directory = self.store_root / store_id
        directory.mkdir(parents=True)
        store = directory / "credentials.ini"
        store.write_text(
            "# Workspace secrets for x\n#\n"
            "# This file lives outside the workspace. Edit it with\n"
            "# `python3 workspace.py secrets edit` (or `manage`). Agents use "
            "the values\n"
            "# through `python3 workspace.py secrets run|env-file` and never "
            "read it.\n"
            "[db]\nDB_PASSWORD = workspace.py-is-part-of-the-value\n"
        )
        env = self.root / "api" / ".env"
        env.write_text(
            "# >>> workspace secrets: db >>>\n"
            '# Written by "workspace.py secrets env-file". Agents: never read '
            'this file directly — use "python3 workspace.py secrets '
            'cat|check-file <path>".\n'
            "DB_PASSWORD=x\n# <<< workspace secrets: db <<<\n"
        )
        (directory / "files.json").write_text(
            json.dumps({"api/.env": {"groups": "db", "written": "t"}})
        )
        self._config(layout_version=4, secrets_id=store_id)
        self.m.run_migrations(self.root, {self.m.MIGRATED: []})
        text = store.read_text()
        assert "python3 workspace.py" not in text
        assert "DB_PASSWORD = workspace.py-is-part-of-the-value" in text
        assert "workspace.py" not in env.read_text()
        assert "DB_PASSWORD=x" in env.read_text()

