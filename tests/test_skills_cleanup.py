"""Tests for mythril_agent_skills.cli.skills_cleanup."""

from pathlib import Path

import pytest
from mythril_agent_skills.cli.skills_cleanup import (
    SkillEntry,
    ToolGroup,
    _build_rows,
    _build_skill_rows,
    collect_skills_by_name,
    delete_selected_unions,
    format_tool_list,
    get_builtin_skill_names,
    parse_mode,
    remove_skill_path,
)


def _make_group(tmp_path: Path, label: str, config_dir: str) -> ToolGroup:
    """Create a ToolGroup whose skills_dir contains a mix of builtin/other."""
    skills_dir = tmp_path / config_dir / "skills"
    skills_dir.mkdir(parents=True)
    group = ToolGroup(label, config_dir, skills_dir)
    return group


class TestGetBuiltinSkillNames:
    @pytest.fixture(autouse=True)
    def _import(self):
        from mythril_agent_skills.cli import skills_cleanup as sc
        self.builtin_dir = sc.BUILTIN_SKILLS_DIR
        self.func = get_builtin_skill_names

    def test_returns_package_skill_names(self):
        names = self.func()
        # The package bundles real skills; assert a known subset.
        assert "jira" in names
        assert "figma" in names
        assert "fullstack-init" in names
        assert all(not n.startswith(".") for n in names)

    def test_missing_dir_returns_empty(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            "mythril_agent_skills.cli.skills_cleanup.BUILTIN_SKILLS_DIR",
            tmp_path / "nonexistent",
        )
        assert self.func() == set()


class TestScanBuiltinMarking:
    """SkillEntry.is_builtin is set from the builtin-name set at scan time."""

    def test_marks_builtin_and_other(self, tmp_path: Path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir(parents=True)
        (skills_dir / "jira").mkdir()
        (skills_dir / "my-custom").mkdir()

        group = ToolGroup("Test", ".test", skills_dir)
        group.scan(builtin_names={"jira", "figma"})

        by_name = {s.name: s for s in group.skills}
        assert by_name["jira"].is_builtin is True
        assert by_name["my-custom"].is_builtin is False

    def test_skips_hidden_dirs(self, tmp_path: Path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir(parents=True)
        (skills_dir / "jira").mkdir()
        (skills_dir / ".hidden").mkdir()

        group = ToolGroup("Test", ".test", skills_dir)
        group.scan(builtin_names={"jira"})

        assert [s.name for s in group.skills] == ["jira"]


class TestBuildRows:
    """Row kinds and ordering for the cleanup tree view."""

    def _make_groups(self, tmp_path: Path) -> list[ToolGroup]:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir(parents=True)
        for name in ("jira", "my-custom", "figma"):
            (skills_dir / name).mkdir()

        group = ToolGroup("Claude", ".claude", skills_dir)
        group.scan(builtin_names={"jira", "figma"})
        return [group]

    def test_sections_split_builtin_first(self, tmp_path: Path):
        rows = _build_rows(self._make_groups(tmp_path))
        kinds = [r[0] for r in rows]
        texts = [r[1] for r in rows]

        assert kinds == ["tool", "section", "skill", "skill", "section", "skill"]
        assert texts[0] == "Claude"
        assert texts[1] == "  Builtin Skills (2)"
        assert texts[4] == "  Other Skills (1)"

        # Builtin section lists jira + figma; other section lists my-custom.
        section_skills = [r[3].name for r in rows if r[0] == "skill"]
        assert section_skills == ["figma", "jira", "my-custom"]

    def test_only_builtin_no_other_section(self, tmp_path: Path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir(parents=True)
        (skills_dir / "jira").mkdir()
        group = ToolGroup("Claude", ".claude", skills_dir)
        group.scan(builtin_names={"jira"})

        rows = _build_rows([group])
        kinds = [r[0] for r in rows]
        texts = [r[1] for r in rows]
        assert kinds == ["tool", "section", "skill"]
        assert texts[1] == "  Builtin Skills (1)"
        assert "Other" not in texts

    def test_only_other_no_builtin_section(self, tmp_path: Path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir(parents=True)
        (skills_dir / "my-custom").mkdir()
        group = ToolGroup("Claude", ".claude", skills_dir)
        group.scan(builtin_names={"jira"})

        rows = _build_rows([group])
        kinds = [r[0] for r in rows]
        texts = [r[1] for r in rows]
        assert kinds == ["tool", "section", "skill"]
        assert texts[1] == "  Other Skills (1)"
        assert "Builtin" not in texts

    def test_multiple_groups_each_get_sections(self, tmp_path: Path):
        g1_dir = tmp_path / "skills_a"
        g1_dir.mkdir(parents=True)
        (g1_dir / "jira").mkdir()
        g1 = ToolGroup("Claude", ".claude", g1_dir)
        g1.scan(builtin_names={"jira"})

        g2_dir = tmp_path / "skills_b"
        g2_dir.mkdir(parents=True)
        (g2_dir / "my-custom").mkdir()
        g2 = ToolGroup("Cursor", ".cursor", g2_dir)
        g2.scan(builtin_names={"jira"})

        rows = _build_rows([g1, g2])
        kinds = [r[0] for r in rows]
        texts = [r[1] for r in rows]
        assert kinds == ["tool", "section", "skill", "tool", "section", "skill"]
        assert texts[0] == "Claude"
        assert texts[3] == "Cursor"
        assert texts[4] == "  Other Skills (1)"


class TestSkillEntry:
    def test_defaults(self, tmp_path: Path):
        entry = SkillEntry("x", tmp_path / "x")
        assert entry.is_builtin is False
        assert entry.selected is False


def _tool(tmp_path: Path, label: str, names: list[str], builtin: set[str]) -> ToolGroup:
    """A scanned ToolGroup whose skills dir holds `names`."""
    skills_dir = tmp_path / label / "skills"
    skills_dir.mkdir(parents=True)
    for name in names:
        (skills_dir / name).mkdir()
        (skills_dir / name / "SKILL.md").write_text("x", encoding="utf-8")
    group = ToolGroup(label, f".{label.lower()}", skills_dir)
    group.scan(builtin_names=builtin)
    return group


class TestCollectSkillsByName:
    """Union of skills across tools, for the by-skill view."""

    def test_union_sorted_with_tools_in_scan_order(self, tmp_path: Path):
        claude = _tool(tmp_path, "Claude", ["web-tester", "jira"], {"jira"})
        cursor = _tool(tmp_path, "Cursor", ["jira", "zeta"], {"jira"})
        codex = _tool(tmp_path, "Codex", ["web-tester"], {"jira"})

        unions = collect_skills_by_name([claude, cursor, codex])

        assert [u.name for u in unions] == ["jira", "web-tester", "zeta"]
        by_name = {u.name: u for u in unions}
        assert by_name["web-tester"].tool_labels == ["Claude", "Codex"]
        assert by_name["jira"].tool_labels == ["Claude", "Cursor"]
        assert by_name["jira"].is_builtin is True
        assert by_name["web-tester"].is_builtin is False
        assert all(u.selected is False for u in unions)

    def test_empty(self):
        assert collect_skills_by_name([]) == []


class TestBuildSkillRows:
    def test_builtin_section_first_then_other(self, tmp_path: Path):
        group = _tool(
            tmp_path, "Claude", ["web-tester", "jira", "figma"], {"jira", "figma"}
        )
        rows = _build_skill_rows(collect_skills_by_name([group]))
        assert [(r[0], r[1]) for r in rows] == [
            ("section", "  Builtin Skills (2)"),
            ("skill", "figma"),
            ("skill", "jira"),
            ("section", "  Other Skills (1)"),
            ("skill", "web-tester"),
        ]

    def test_no_empty_sections(self, tmp_path: Path):
        group = _tool(tmp_path, "Claude", ["mine"], {"jira"})
        rows = _build_skill_rows(collect_skills_by_name([group]))
        assert [r[1] for r in rows] == ["  Other Skills (1)", "mine"]


class TestFormatToolList:
    def test_fits(self):
        assert format_tool_list(["Claude Code", "Cursor"], 40) == "Claude Code, Cursor"

    def test_truncates_with_more_count(self):
        labels = ["Claude Code", "Cursor", "Codex", "Gemini CLI"]
        assert format_tool_list(labels, 30) == "Claude Code, Cursor +2 more"

    def test_falls_back_to_count(self):
        assert format_tool_list(["Claude Code", "Cursor"], 8) == "2 tools"


class TestParseMode:
    def test_modes(self):
        assert parse_mode([]) is None
        assert parse_mode(["--by-skill"]) == "skill"
        assert parse_mode(["--by-tool"]) == "tool"

    def test_unknown_argument(self):
        with pytest.raises(ValueError):
            parse_mode(["--nope"])


class TestRemoveSkillPath:
    def test_removes_directory(self, tmp_path: Path):
        d = tmp_path / "skill"
        (d / "sub").mkdir(parents=True)
        assert remove_skill_path(d) is True
        assert not d.exists()

    def test_symlink_removes_only_the_link(self, tmp_path: Path):
        target = tmp_path / "real-skill"
        target.mkdir()
        (target / "SKILL.md").write_text("x", encoding="utf-8")
        link = tmp_path / "skills" / "linked"
        link.parent.mkdir()
        link.symlink_to(target, target_is_directory=True)

        assert remove_skill_path(link) is True
        assert not link.exists() and not link.is_symlink()
        assert (target / "SKILL.md").is_file()

    def test_missing_path(self, tmp_path: Path):
        assert remove_skill_path(tmp_path / "gone") is False


class TestDeleteSelectedUnions:
    def test_removes_every_copy_of_selected_skills_only(self, tmp_path: Path, capsys):
        claude = _tool(tmp_path, "Claude", ["web-tester", "jira"], {"jira"})
        cursor = _tool(tmp_path, "Cursor", ["web-tester", "jira"], {"jira"})
        unions = collect_skills_by_name([claude, cursor])
        {u.name: u for u in unions}["web-tester"].selected = True

        delete_selected_unions(unions)

        assert not (claude.skills_dir / "web-tester").exists()
        assert not (cursor.skills_dir / "web-tester").exists()
        assert (claude.skills_dir / "jira").is_dir()
        assert (cursor.skills_dir / "jira").is_dir()
        out = capsys.readouterr().out
        assert "web-tester" in out and "Claude, Cursor" in out
        assert "Removed" in out and "2" in out

    def test_nothing_selected(self, tmp_path: Path, capsys):
        claude = _tool(tmp_path, "Claude", ["jira"], {"jira"})
        delete_selected_unions(collect_skills_by_name([claude]))
        assert (claude.skills_dir / "jira").is_dir()
        assert "No skills were removed." in capsys.readouterr().out
