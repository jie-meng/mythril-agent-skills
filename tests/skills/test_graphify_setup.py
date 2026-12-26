"""Tests for the graphify-setup skill script (graphify_setup.py).

Covers the deterministic helpers: version parsing, tool selection, ignore
patterns, the managed block, scope detection, snapshots, and which workspace
repos are picked. Functions that run git, uv or graphify are not unit-tested.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.fixture
def mod():
    import graphify_setup

    return graphify_setup


class TestParseVersion:
    def test_ignores_stale_skill_warnings(self, mod):
        output = (
            "  warning: skill at /x is from graphify 0.9.36, package is 0.9.61.\n"
            "graphify 0.9.61\n"
        )
        assert mod.parse_version(output) == "0.9.61"

    def test_no_version(self, mod):
        assert mod.parse_version("command not found") is None


class TestSelectTools:
    def _names(self, tools):
        return [t.name for t in tools]

    def test_refreshes_only_registered_tools(self, mod, tmp_path):
        (tmp_path / ".claude/skills/graphify").mkdir(parents=True)
        (tmp_path / ".copilot").mkdir()
        chosen, others = mod.select_tools(tmp_path, [])
        assert self._names(chosen) == ["claude"]
        assert self._names(others) == ["copilot"]

    def test_wanted_tool_is_added(self, mod, tmp_path):
        (tmp_path / ".claude/skills/graphify").mkdir(parents=True)
        (tmp_path / ".copilot").mkdir()
        chosen, others = mod.select_tools(tmp_path, ["copilot"])
        assert self._names(chosen) == ["claude", "copilot"]
        assert others == []

    def test_first_registration_takes_every_detected_tool(self, mod, tmp_path):
        (tmp_path / ".claude").mkdir()
        (tmp_path / ".pi").mkdir()
        chosen, _ = mod.select_tools(tmp_path, [])
        assert self._names(chosen) == ["claude", "pi"]


class TestCopySkill:
    def test_drops_stale_references_keeps_user_files(self, mod, tmp_path):
        source, target = tmp_path / "new", tmp_path / "old"
        (source / "references").mkdir(parents=True)
        (source / "SKILL.md").write_text("new")
        (source / "references/a.md").write_text("a")
        (target / "references").mkdir(parents=True)
        (target / "references/gone.md").write_text("x")
        (target / "notes.txt").write_text("mine")
        mod.copy_skill(source, target)
        assert (target / "SKILL.md").read_text() == "new"
        assert not (target / "references/gone.md").exists()
        assert (target / "notes.txt").read_text() == "mine"


class TestSplitShared:
    def test_linked_directories_have_one_owner(self, mod, tmp_path):
        (tmp_path / ".agents/skills/graphify").mkdir(parents=True)
        (tmp_path / ".claude/skills").mkdir(parents=True)
        (tmp_path / ".claude/skills/graphify").symlink_to(
            tmp_path / ".agents/skills/graphify")
        chosen, _ = mod.select_tools(tmp_path, [])
        owners, shared = mod.split_shared(chosen, tmp_path)
        assert [t.name for t in owners] == ["agents"]
        assert shared == {"claude": "agents"}

    def test_separate_directories_all_write(self, mod, tmp_path):
        for name in (".agents", ".claude"):
            (tmp_path / name / "skills/graphify").mkdir(parents=True)
        chosen, _ = mod.select_tools(tmp_path, [])
        owners, shared = mod.split_shared(chosen, tmp_path)
        assert len(owners) == 2 and shared == {}


class TestResolveScopePath:
    def test_relative_and_absolute(self, mod, tmp_path):
        repo = tmp_path.resolve()
        (repo / "tests").mkdir()
        for value in ("tests/", str(repo / "tests")):
            assert mod.resolve_scope_path(repo, value, []) == "tests"

    def test_tracked_but_not_on_disk(self, mod, tmp_path):
        assert mod.resolve_scope_path(
            tmp_path.resolve(), "gen", ["gen/a.py"]) == "gen"

    def test_rejects_wrong_case(self, mod, tmp_path):
        (tmp_path / "tests").mkdir()
        with pytest.raises(ValueError):
            mod.resolve_scope_path(tmp_path.resolve(), "Tests", ["tests/a.py"])

    @pytest.mark.parametrize("value", ["tets", "/etc", "../x"])
    def test_rejects_typos_and_outside_paths(self, mod, tmp_path, value):
        with pytest.raises(ValueError):
            mod.resolve_scope_path(tmp_path.resolve(), value, ["tests/a.py"])


class TestUnlistedPatterns:
    def test_accepts_equivalent_lines(self, mod):
        text = "esp-idf/\n/gen\n"
        assert mod.unlisted_patterns(text, ["esp-idf", "gen", "lib"]) == ["/lib"]


class TestPaths:
    @pytest.mark.parametrize("raw", ["src/gen/", "./src/gen", "src\\gen"])
    def test_normalize(self, mod, raw):
        assert mod.normalize_rel(raw) == "src/gen"

    @pytest.mark.parametrize("raw", ["../x", "", ".", "a/../../b"])
    def test_rejects_outside_paths(self, mod, raw):
        with pytest.raises(ValueError):
            mod.normalize_rel(raw)

    def test_pattern_is_anchored_and_escaped(self, mod):
        assert mod.escape_pattern("a/[id]*") == r"/a/\[id\]\*"

    def test_is_under_respects_boundaries(self, mod):
        assert mod.is_under("lib/x.py", ["lib"])
        assert not mod.is_under("library/x.py", ["lib"])


class TestManagedBlock:
    def test_round_trip_keeps_user_text_and_choices(self, mod):
        scope = mod.Scope({"docs"}, {"vendor"}, True)
        body = mod.render_scope(scope, ["esp-idf"])
        text = mod.replace_block(
            "*.min.js\n", mod.BLOCK_START, mod.BLOCK_END, body)
        assert text.startswith("*.min.js\n")
        assert "/esp-idf\n" in text and "/docs\n" in text
        assert mod.parse_scope(text) == scope
        again = mod.replace_block(text, mod.BLOCK_START, mod.BLOCK_END, body)
        assert again == text

    def test_empty_body_removes_block(self, mod):
        text = mod.replace_block("a\n", mod.BLOCK_START, mod.BLOCK_END, "/x\n")
        assert mod.replace_block(
            text, mod.BLOCK_START, mod.BLOCK_END, "") == "a\n"

    def test_missing_final_newline(self, mod):
        text = mod.replace_block("a", mod.BLOCK_START, mod.BLOCK_END, "/x\n")
        assert text.startswith(f"a\n{mod.BLOCK_START}\n")


class TestScopeDetection:
    def test_parse_index_separates_submodules(self, mod):
        output = ("100644 aaa 0\tsrc/a b.py\0" "160000 bbb 0\tesp-idf\0")
        assert mod.parse_index(output) == (["src/a b.py"], ["esp-idf"])

    def test_vendor_needs_a_manifest(self, mod):
        files = ["go.mod", "vendor/x/a.go", "src/vendor/model.py",
                 "ios/Pods/A/a.m", "a/third_party/b/third_party/c.c"]
        assert mod.find_vendor_dirs(files) == [
            "a/third_party", "ios/Pods", "vendor"]

    def test_code_files_and_shares(self, mod):
        files = ["a.py", "docs/x.md", "gen/b.py", "tests/t.py"]
        code = mod.code_files(files, ["gen"])
        assert code == ["a.py", "tests/t.py"]
        assert mod.test_share(code) == 0.5
        assert mod.test_share([]) == 0.0

    def test_top_dirs(self, mod):
        files = ["a/b/c/1.py", "a/b/2.py", "x.py"]
        assert mod.top_dirs(files) == [("a/b", 2), ("(root)", 1)]


class TestScopedRoot:
    def _repo(self, tmp_path: Path, root: str) -> Path:
        repo = tmp_path.resolve() / "repo"
        (repo / "main/server").mkdir(parents=True)
        (repo / "graphify-out").mkdir()
        (repo / "graphify-out/.graphify_root").write_text(root)
        return repo

    def test_subdirectory(self, mod, tmp_path):
        repo = self._repo(tmp_path, "main/server")
        assert mod.scoped_root(repo) == "main/server"

    @pytest.mark.parametrize("root", [".", "", "/moved/elsewhere", "gone"])
    def test_root_or_stale_path(self, mod, tmp_path, root):
        assert mod.scoped_root(self._repo(tmp_path, root)) is None


class TestGraphAndSnapshots:
    def test_load_graph_rejects_unusable_files(self, mod, tmp_path):
        out = tmp_path / "graphify-out"
        out.mkdir()
        assert mod.load_graph(out) is None
        (out / "graph.json").write_text("{")
        assert mod.load_graph(out) is None
        (out / "graph.json").write_text(json.dumps({"nodes": [{"id": "a"}]}))
        assert mod.load_graph(out)["nodes"]

    def test_only_dated_directories(self, mod, tmp_path):
        for name in ("2026-12-02", "2026-11-30", "cache", "2026-12-02-mine"):
            (tmp_path / name).mkdir()
        (tmp_path / "2026-12-03").write_text("a file")
        (tmp_path / "2026-12-04").symlink_to(tmp_path / "cache")
        assert [p.name for p in mod.list_snapshots(tmp_path)] == [
            "2026-11-30", "2026-12-02"]

    def test_nested_outputs_skip_root_and_submodules(self, mod, tmp_path):
        for name in ("graphify-out", "main/graphify-out", "sub/graphify-out"):
            (tmp_path / name).mkdir(parents=True)
        assert mod.nested_outputs(tmp_path, ["sub"]) == ["main/graphify-out"]

    def test_human_size(self, mod):
        assert mod.human_size(512) == "512 B"
        assert mod.human_size(3 * 1024**3) == "3.0 GB"


AST = {"id": "a", "_origin": "ast", "source_file": "a.py"}
PAID = {"id": "p", "_origin": "semantic", "source_file": "a.md"}
# Written by graphify 0.9.68-0.9.76 and 0.9.36: stamped, but never paid for.
STAMPED_STUB = {"id": "os", "_origin": "semantic", "external": True,
                "type": "external", "source_file": ""}
PLACEHOLDER = {"id": "namedtuple", "_origin": "semantic", "source_file": "",
               "file_type": "code"}


def _snapshot(out: Path, name: str, *nodes: dict) -> Path:
    path = out / name
    path.mkdir(parents=True)
    (path / "graph.json").write_text(json.dumps({"nodes": list(nodes)}))
    return path


class TestCountSemantic:
    @pytest.mark.parametrize("node, expected", [
        (PAID, 1),
        (AST, 0),
        (STAMPED_STUB, 0),
        (PLACEHOLDER, 0),
        ({"id": "os", "type": "external", "external": True}, 0),
        ({"source_file": "a.py", "source_location": "L3"}, 0),
        ({"source_file": "a.md", "source_location": None}, 1),
    ])
    def test_node_kinds(self, mod, node, expected):
        assert mod.count_semantic({"nodes": [node]}) == expected


class TestSnapshotSafety:
    def _split(self, mod, out):
        old, kept = mod.split_snapshots(mod.list_snapshots(out))
        return [p.name for p in old], kept and kept.name

    def test_restores_newest_readable(self, mod, tmp_path):
        _snapshot(tmp_path, "2026-12-01", AST)
        (_snapshot(tmp_path, "2026-12-02") / "graph.json").write_text("{")
        assert mod.restore_snapshot(tmp_path) == "2026-12-01"
        assert mod.load_graph(tmp_path)["nodes"] == [AST]

    @pytest.mark.parametrize("node", [AST, STAMPED_STUB, PLACEHOLDER])
    def test_restore_prefers_semantic_nodes(self, mod, tmp_path, node):
        _snapshot(tmp_path, "2026-12-01", PAID)
        _snapshot(tmp_path, "2026-12-02", AST, node)
        assert mod.restore_snapshot(tmp_path) == "2026-12-01"

    def test_nothing_to_restore(self, mod, tmp_path):
        assert mod.restore_snapshot(tmp_path) is None

    @pytest.mark.parametrize("node", [AST, STAMPED_STUB, PLACEHOLDER])
    def test_richest_snapshot_is_never_deleted(self, mod, tmp_path, node):
        _snapshot(tmp_path, "2026-11-01", PAID)
        _snapshot(tmp_path, "2026-12-01", PAID, PAID)
        _snapshot(tmp_path, "2026-12-02", PAID, node)
        _snapshot(tmp_path, "2026-12-03", AST, node)
        assert self._split(mod, tmp_path) == (
            ["2026-11-01", "2026-12-02"], "2026-12-01")

    def test_unstamped_llm_nodes_beside_stamped_code(self, mod, tmp_path):
        # graphify 0.9.0-0.9.80 stamped parsed code only.
        unstamped = {"id": "p", "source_file": "a.md", "source_location": None}
        _snapshot(tmp_path, "2026-08-01", AST, unstamped)
        _snapshot(tmp_path, "2026-12-01", AST)
        assert self._split(mod, tmp_path) == ([], "2026-08-01")

    def test_newest_wins_a_tie(self, mod, tmp_path):
        _snapshot(tmp_path, "2026-12-01", PAID)
        _snapshot(tmp_path, "2026-12-02", PAID)
        assert self._split(mod, tmp_path) == (["2026-12-01"], None)

    def test_code_only_snapshots_keep_the_newest(self, mod, tmp_path):
        _snapshot(tmp_path, "2026-12-01", AST)
        _snapshot(tmp_path, "2026-12-02", AST)
        assert self._split(mod, tmp_path) == (["2026-12-01"], None)

    def test_single_snapshot(self, mod, tmp_path):
        _snapshot(tmp_path, "2026-12-01", PAID)
        assert self._split(mod, tmp_path) == ([], None)

    def test_prune_reports_what_it_could_not_delete(
        self, mod, tmp_path, monkeypatch
    ):
        gone = _snapshot(tmp_path, "2026-12-01", AST)
        stuck = _snapshot(tmp_path, "2026-12-02", AST)
        real = mod.shutil.rmtree
        monkeypatch.setattr(
            mod.shutil, "rmtree",
            lambda p, **kw: None if p == stuck else real(p, **kw))
        count, freed, left = mod.prune([gone, stuck])
        assert (count, left) == (1, ["2026-12-02"])
        assert freed > 0 and not gone.exists()


class TestWorkspaceRepos:
    def test_splits_configured_from_the_rest(self, mod, tmp_path):
        for name in ("a/.git", "a/graphify-out", "b/.git", "notes",
                     ".hidden/.git"):
            (tmp_path / name).mkdir(parents=True)
        configured, others = mod.workspace_repos(tmp_path)
        assert [p.name for p in configured] == ["a"]
        assert [p.name for p in others] == ["b"]


class TestMain:
    def test_scope_options_need_one_repo(self, mod, tmp_path):
        (tmp_path / "fullstack.json").write_text("{}")
        with pytest.raises(SystemExit) as exc:
            mod.main([str(tmp_path), "--exclude", "x"])
        assert exc.value.code == 2
