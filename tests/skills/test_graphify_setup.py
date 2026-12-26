"""Tests for the graphify-setup skill script (graphify_setup.py).

Covers the deterministic helpers: version parsing, tool selection, ignore
patterns, the managed block, scope detection, snapshots, and which workspace
repos are picked. Functions that run git, uv or graphify are not unit-tested.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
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
        assert self._names(chosen) == ["claude", "agents"]

    def test_pi_copy_registers_the_shared_directory(self, mod, tmp_path):
        (tmp_path / ".claude/skills/graphify").mkdir(parents=True)
        (tmp_path / ".pi/agent/skills/graphify").mkdir(parents=True)
        chosen, _ = mod.select_tools(tmp_path, [])
        assert self._names(chosen) == ["claude", "agents"]


class TestReportPiCopy:
    def test_names_a_separate_copy(self, mod, tmp_path):
        (tmp_path / ".pi/agent/skills/graphify").mkdir(parents=True)
        report = mod.Report("t")
        mod.report_pi_copy(report, tmp_path)
        assert "~/.pi/agent/skills/graphify" in report.lines[0]

    def test_silent_without_a_copy_or_with_a_link(self, mod, tmp_path):
        report = mod.Report("t")
        mod.report_pi_copy(report, tmp_path)
        shared = tmp_path / ".agents/skills/graphify"
        shared.mkdir(parents=True)
        (tmp_path / ".pi/agent/skills").mkdir(parents=True)
        (tmp_path / ".pi/agent/skills/graphify").symlink_to(shared)
        mod.report_pi_copy(report, tmp_path)
        assert report.lines == []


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

    def test_nested_outputs_skip_clones_and_links(self, mod, tmp_path):
        for name in ("clone/.git", "clone/graphify-out", "real"):
            (tmp_path / name).mkdir(parents=True)
        (tmp_path / "a").mkdir()
        (tmp_path / "a/graphify-out").symlink_to(tmp_path / "real")
        (tmp_path / "wt/graphify-out").mkdir(parents=True)
        (tmp_path / "wt/.git").write_text("gitdir: x")
        assert mod.nested_outputs(tmp_path, []) == []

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


class TestAssessment:
    @pytest.mark.parametrize("version, latest, expected", [
        ("0.9.36", "0.9.133", True), ("0.9.133", "0.9.133", False),
        ("0.10.0", "0.9.133", False), (None, "1.0", False),
        ("1.0", None, False),
    ])
    def test_is_older(self, mod, version, latest, expected):
        assert mod.is_older(version, latest) is expected

    @pytest.mark.parametrize("repairs, updates, expected", [
        ([], [], "nothing to do"),
        ([], ["b"], "update: b"),
        (["a"], ["b"], "repair: a; b"),
    ])
    def test_verdict(self, mod, repairs, updates, expected):
        report = mod.Report("r", repairs=repairs, updates=updates)
        report.judge()
        assert report.verdict == expected

    def _manifest(self, repo, entries):
        (repo / "graphify-out").mkdir()
        (repo / "graphify-out/manifest.json").write_text(json.dumps(entries))

    def _changed(self, mod, repo, code, excluded=()):
        return mod.changed_files(repo, {}, code, [*excluded])

    def test_changed_files(self, mod, tmp_path):
        for name in ("same.py", "edited.py", "out/x.py", "README.md"):
            (tmp_path / name).parent.mkdir(exist_ok=True)
            (tmp_path / name).write_text("x")
        digest = hashlib.md5(b"x").hexdigest()
        self._manifest(tmp_path, {
            "same.py": {"ast_hash": digest},
            "edited.py": {"ast_hash": "old"},
            "gone.py": {"ast_hash": digest},
            "out/x.py": {"ast_hash": "old"},
            "README.md": {"ast_hash": digest},
        })
        assert sorted(self._changed(
            mod, tmp_path, ["same.py", "edited.py"], ["out"])) == [
                "edited.py", "gone.py"]

    def test_docs_only_graph_is_known(self, mod, tmp_path):
        (tmp_path / "a.md").write_text("x")
        self._manifest(tmp_path, {
            "a.md": {"ast_hash": hashlib.md5(b"x").hexdigest()}})
        assert self._changed(mod, tmp_path, []) == []

    def test_unknown_without_hashes(self, mod, tmp_path):
        assert self._changed(mod, tmp_path, []) is None
        self._manifest(tmp_path, {"a.py": 123.0})
        assert self._changed(mod, tmp_path, ["a.py"]) is None

    def test_files_graphify_skips_are_settled(self, mod, tmp_path):
        for name in ("a.py", "db.sql", "gen.py"):
            (tmp_path / name).write_text("x")
        self._manifest(tmp_path, {
            "a.py": {"ast_hash": hashlib.md5(b"x").hexdigest()}})
        code = ["a.py", "db.sql", "gen.py"]
        mod.save_state(tmp_path, code, [], "")
        assert self._changed(mod, tmp_path, code) == []
        (tmp_path / "db2.sql").write_text("y")  # no parser: still nothing
        (tmp_path / "new.py").write_text("y")
        (tmp_path / "gen.py").write_text("y")
        code += ["db2.sql", "new.py"]
        assert sorted(self._changed(mod, tmp_path, code)) == ["gen.py", "new.py"]

    def test_excluded_share(self, mod):
        nodes = [{"source_file": "sub/a.c"}, {"source_file": "main.c"},
                 {"source_file": ""}, {}]
        assert mod.excluded_share({"nodes": nodes}, ["sub"]) == 0.25

    @pytest.mark.parametrize("output, expected", [
        ("post-commit: installed\npost-merge: installed\n"
         "merge driver: not registered", None),
        ("post-commit: installed\npost-merge: not installed", "missing"),
        ("post-commit: installed (out of date: run it)", "outdated"),
        ("", "missing"),
    ])
    def test_hook_problem(self, mod, tmp_path, monkeypatch, output, expected):
        monkeypatch.setattr(mod, "git_path", lambda repo, name: repo)
        monkeypatch.setattr(mod, "run", lambda cmd, **_: (
            subprocess.CompletedProcess(cmd, 0, output, "")))
        assert mod.hook_problem(tmp_path, "graphify") == expected


class TestAdvice:
    @pytest.mark.parametrize("code, active, expected", [
        (10, True, "skip"), (49, True, "skip"), (50, True, "optional"),
        (299, True, "optional"), (300, True, "add"), (5000, False, "skip"),
    ])
    def test_new(self, mod, code, active, expected):
        assert mod.advise_new(code, active)[0] == expected

    @pytest.mark.parametrize("code, indexed, expected", [
        (25, 44, "remove"), (9, 1451, "optional"), (50, 60, None),
        (1400, 1600, None),
    ])
    def test_existing(self, mod, code, indexed, expected):
        advice = mod.advise_existing(code, indexed)
        assert (advice and advice[0]) == expected


class TestTargets:
    def _error(self, mod, capsys, *argv):
        with pytest.raises(SystemExit) as exc:
            mod.main([str(a) for a in argv])
        assert exc.value.code == 2
        return capsys.readouterr().err

    def test_remove_needs_named_repos(self, mod, tmp_path, capsys):
        assert "needs the path" in self._error(mod, capsys, "--remove")
        (tmp_path / "fullstack.json").write_text("{}")
        assert "whole workspace" in self._error(
            mod, capsys, tmp_path, "--remove")

    def test_remove_rejects_setup_options(self, mod, tmp_path, capsys):
        assert "--remove goes only" in self._error(
            mod, capsys, tmp_path, "--remove", "--reminder")

    def test_workspace_does_not_mix_with_repos(self, mod, tmp_path, capsys):
        (tmp_path / "repo").mkdir()
        (tmp_path / "fullstack.json").write_text("{}")
        assert "not both" in self._error(
            mod, capsys, tmp_path, tmp_path / "repo")


class TestRemoval:
    BLOCK = ("# graphify-hook-start\nrun\n# graphify-hook-end\n")

    @pytest.mark.parametrize("text, expected", [
        ("#!/bin/sh\n" + BLOCK, ""),
        ("#!/bin/sh\necho mine\n" + BLOCK, "#!/bin/sh\necho mine\n"),
        ("#!/bin/sh\n# graphify-checkout-hook-start\nx\n"
         "# graphify-checkout-hook-end\necho z\n", "#!/bin/sh\necho z\n"),
    ])
    def test_strip_hook(self, mod, text, expected):
        assert mod.strip_hook(text) == expected

    def test_block_without_end_is_left_for_the_user(self, mod):
        text = "#!/bin/sh\n# graphify-hook-start\nrun\n"
        assert mod.HOOK_START_RE.search(mod.strip_hook(text))

    def test_exclude_lines_of_the_user_stay(self, mod):
        users = "secret/\ngraphify-out/\n/CLAUDE.local.md\n"
        assert mod.trim_exclude(users, set()) == users
        ours = mod.replace_block(users, mod.BLOCK_START, mod.BLOCK_END,
                                 "graphify-out/\n/.graphifyignore\n")
        assert mod.trim_exclude(ours, set()) == users
        kept = mod.trim_exclude(ours, {"/.graphifyignore"})
        assert kept.endswith(
            f"{mod.BLOCK_START}\n/.graphifyignore\n{mod.BLOCK_END}\n")

    def test_config_edits_keep_the_users_lines(self, mod, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "is_tracked", lambda repo, rel: False)
        (tmp_path / ".graphifyignore").write_text(
            f"mine/\n{mod.BLOCK_START}\n/sub\n{mod.BLOCK_END}\n")
        (tmp_path / ".gitattributes").write_text(
            "graphify-out/graph.json merge=graphify\n*.png binary\n")
        (tmp_path / "CLAUDE.local.md").write_text("my own graphify notes\n")
        assert {p.name: rest for p, rest in mod.config_edits(tmp_path)} == {
            ".graphifyignore": "mine/\n", ".gitattributes": "*.png binary\n"}

    def test_blocks_written_on_windows(self, mod, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "is_tracked", lambda repo, rel: False)
        block = f"{mod.BLOCK_START}\r\n/sub\r\n{mod.BLOCK_END}\r\n"
        (tmp_path / ".graphifyignore").write_bytes(
            f"mine/\r\n{block}".encode())
        assert mod.config_edits(tmp_path) == [
            (tmp_path / ".graphifyignore", "mine/\r\n")]
        assert mod.trim_exclude(f"secret/\r\n{block}", set()) == "secret/\r\n"

    def test_own_hook_comment_is_not_a_block(self, mod):
        text = "#!/bin/sh\n# graphify-out is local\necho mine\n"
        assert not mod.HOOK_START_RE.search(text)
        assert mod.strip_hook(text) == text

    def test_committed_config_is_not_edited(self, mod, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "is_tracked", lambda repo, rel: True)
        (tmp_path / ".gitattributes").write_text(
            "graphify-out/graph.json merge=graphify\n")
        assert mod.config_edits(tmp_path) == []

    def test_indexed_count_without_manifest(self, mod, tmp_path):
        graph = {"nodes": [{"source_file": "a"}, {"source_file": "a"},
                           {"source_file": "b"}, {}]}
        assert mod.indexed_count(tmp_path, graph) == 2


class TestNestedLeftovers:
    def _out(self, tmp_path, *files):
        out = tmp_path / "sub/graphify-out"
        (out / "cache").mkdir(parents=True)
        for name in files:
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (out / name).write_text("{}")
        return out

    def test_parse_cache_only(self, mod, tmp_path):
        out = self._out(tmp_path, "cache/ast/v1/a.json",
                        "cache/stat-index.json")
        (out / "cache/semantic").mkdir()
        assert mod.is_cache_only(out)

    @pytest.mark.parametrize("name", [
        "cache/semantic/v1/a.json", "cache/semantic-deep/p1/a.json",
        "cache/old.json", "graph.json", "2026-12-01/graph.json",
        "memory/note.md"])
    def test_anything_else_is_kept(self, mod, tmp_path, name):
        assert not mod.is_cache_only(self._out(tmp_path, name))

    @pytest.mark.parametrize("name", [
        "cache/semantic-deep/p1/a.json", ".graphify_chunk_01.json",
        "memory/note.md"])
    def test_description_names_possible_llm_output(self, mod, tmp_path, name):
        out = self._out(tmp_path, name)
        (out / "graph.json").write_text(json.dumps({"nodes": [AST]}))
        text = mod.describe_output(out)
        assert "possibly LLM output" in text
        assert "nothing an LLM produced" not in text

    def test_description_of_code_only_graph(self, mod, tmp_path):
        out = self._out(tmp_path, "cache/ast/a.json", "manifest.json")
        (out / "graph.json").write_text(json.dumps({"nodes": [AST]}))
        assert "nothing an LLM produced" in mod.describe_output(out)

    def test_unnamed_communities_are_not_llm_output(self, mod, tmp_path):
        out = self._out(tmp_path, ".graphify_labels.json", mod.STATE_FILE,
                        ".graphify_labels.json.sig",
                        ".graphify_labels.pending.json")
        assert mod.unknown_content(out) == []
        (out / ".graphify_labels.json").write_text('{"0": "Billing"}')
        assert mod.unknown_content(out) == [".graphify_labels.json"]

    def test_description_of_unreadable_graph(self, mod, tmp_path):
        out = self._out(tmp_path)
        (out / "graph.json").write_text("{")
        text = mod.describe_output(out)
        assert "unknown" in text and "nothing an LLM" not in text

    def test_description_always_has_a_date(self, mod, tmp_path):
        out = self._out(tmp_path, "cache/semantic/a.json")
        assert re.search(r"no graph, files from \d{4}-", mod.describe_output(out))
        _snapshot(out, "2026-12-01", PAID)
        text = mod.describe_output(out)
        assert re.search(r"graph from \d{4}-", text) and "no graph" not in text
        assert "1 semantic nodes" in text

    def test_deletes_caches_and_named_only(self, mod, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "is_tracked", lambda repo, rel: "kept" in rel)
        names = ["cache", "named", "other", "kept"]
        for name in names:
            (tmp_path / name / "graphify-out/cache").mkdir(parents=True)
        for name in ("named", "other"):
            (tmp_path / name / "graphify-out/graph.json").write_text("{}")
        nested = [f"{name}/graphify-out" for name in names]
        report = mod.Report("r")
        mod.clean_nested(tmp_path, nested, ["named/graphify-out"], report)
        assert [n for n in names
                if (tmp_path / n / "graphify-out").exists()] == ["other", "kept"]
        assert not report.failed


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
