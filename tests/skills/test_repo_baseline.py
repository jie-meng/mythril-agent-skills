"""Tests for repo-baseline skill scripts (repo_scan.py).

Covers the deterministic helpers — ecosystem detection, junk/secret
matching, `git check-ignore` output parsing, doc reference extraction,
AGENTS.md/CLAUDE.md classification, installed-hook classification, EOL
logic — and a Scanner run over a non-git tmp_path tree (no subprocess).
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import pytest


def _write(root: Path, rel: str, text: str = "") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _facts(root: Path):
    from repo_scan import RepoFacts

    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                   if p.is_file() or p.is_symlink())
    return RepoFacts(root, False, files, set(), [])


class TestDetectEcosystems:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import detect_ecosystems
        self.func = detect_ecosystems

    def test_python_and_node_monorepo(self):
        files = ["pyproject.toml", "web/package.json", "web/src/a.ts",
                 "packages/api/package.json", "scripts/x.sh"]
        ecos = {e.id: e for e in self.func(files)}
        assert ecos["python"].dirs == ["."]
        assert ecos["node"].dirs == ["packages/api", "web"]
        assert ecos["shell"].dirs == ["."]

    def test_dependency_dirs_are_skipped(self):
        files = ["node_modules/x/package.json", "package.json",
                 "tests/fixtures/proj/go.mod"]
        ecos = {e.id: e for e in self.func(files)}
        assert ecos["node"].dirs == ["."]
        assert "go" not in ecos

    def test_gradle_submodules_collapse_into_root(self):
        files = ["build.gradle.kts", "app/build.gradle.kts",
                 "core/data/build.gradle.kts"]
        ecos = {e.id: e for e in self.func(files)}
        assert ecos["jvm"].dirs == ["."]

    def test_xcodeproj_detected_as_swift(self):
        files = ["ios/App.xcodeproj/project.pbxproj"]
        ecos = {e.id: e for e in self.func(files)}
        assert ecos["swift"].dirs == ["ios"]

    def test_manifestless_scripts_inferred(self):
        ecos = {e.id: e for e in self.func(["index.html", "js/game.js",
                                             "js/lib.min.js"])}
        assert ecos["node"].dirs == ["."]
        assert ecos["node"].evidence[0].startswith("no manifest: 1 ")

    def test_manifestless_ignored_when_a_manifest_exists(self):
        ecos = {e.id for e in self.func(["pyproject.toml", "web/app.js"])}
        assert ecos == {"python"}

    def test_order_is_stable(self):
        files = ["main.tf", "go.mod", "pyproject.toml"]
        assert [e.id for e in self.func(files)] == ["python", "go",
                                                     "terraform"]


class TestCollapseDirs:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import collapse_dirs
        self.func = collapse_dirs

    def test_nested_dropped(self):
        assert self.func(["a/b", "a", "c"]) == ["a", "c"]

    def test_root_covers_all(self):
        assert self.func(["x", ".", "y/z"]) == ["."]


class TestFindJunk:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import find_junk
        self.func = find_junk

    def test_groups_by_pattern(self):
        hits = self.func(["src/__pycache__/a.pyc", ".DS_Store",
                          "web/node_modules/x/index.js", "src/main.py"])
        assert hits["__pycache__/"] == ["src/__pycache__/a.pyc"]
        assert hits[".DS_Store"] == [".DS_Store"]
        assert hits["node_modules/"] == ["web/node_modules/x/index.js"]
        assert "src/main.py" not in str(hits)

    def test_clean_tree(self):
        assert self.func(["README.md", "src/app.ts"]) == {}


class TestFindSecrets:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import find_secrets
        self.func = find_secrets

    def test_flags_env_and_keys(self):
        result = self.func([".env", "config/.env.production", "certs/a.pem",
                            "app/release.jks", "infra/terraform.tfstate"])
        assert len(result) == 5

    def test_templates_allowed(self):
        assert self.func([".env.example", ".env.sample",
                          "config/settings.json.template"]) == []


class TestParseCheckIgnore:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import parse_check_ignore
        self.func = parse_check_ignore

    def test_matches_and_non_matches(self):
        out = (".gitignore:1:node_modules/\tnode_modules/x.js\n"
               "::\tsrc/a.py\n"
               ".gitignore:4:!keep.log\tkeep.log\n")
        result = self.func(out)
        assert result["node_modules/x.js"] == (".gitignore", "node_modules/")
        assert result["src/a.py"] == ("", "")
        assert result["keep.log"] == ("", "")

    def test_pattern_with_colon(self):
        result = self.func("sub/.gitignore:2:a:b\ta:b\n")
        assert result["a:b"] == ("sub/.gitignore", "a:b")


class TestLooksLikePath:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import looks_like_path
        self.func = looks_like_path

    @pytest.mark.parametrize("token", ["scripts/lint.sh", "src/", "AGENTS.md",
                                       "docs/guide.md", "pyproject.toml"])
    def test_paths(self, token):
        assert self.func(token)

    @pytest.mark.parametrize("token", ["https://x.io/a.md", "~/.claude/x.md",
                                       "npm run lint", "owner/repo",
                                       "<skill>/SKILL.md", ".en.md",
                                       "$HOME/a.sh", "--flag", "/abs/a.py"])
    def test_not_paths(self, token):
        assert not self.func(token)


class TestExtractDocRefs:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import extract_doc_refs
        self.func = extract_doc_refs

    def test_collects_all_kinds(self):
        doc = (
            "Run `scripts/check.sh` and see [guide](docs/guide.md#top).\n"
            "```bash\nnpm run build\nmake test\n```\n"
            "Make sure it works. [site](https://example.com)\n"
        )
        refs = self.func(doc)
        assert refs["paths"] == ["scripts/check.sh"]
        assert refs["links"] == ["docs/guide.md"]
        assert refs["npm"] == ["build"]
        assert refs["make"] == ["test"]

    def test_prose_make_is_ignored(self):
        assert self.func("Make sure you make coffee.")["make"] == []

    def test_line_suffix_stripped(self):
        assert self.func("see `src/app.py:12`")["paths"] == ["src/app.py"]


class TestStaleRefs:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import stale_refs
        self.func = stale_refs

    def test_reports_missing_only(self, tmp_path):
        _write(tmp_path, "README.md",
               "Use `scripts/ok.sh`, `scripts/gone.sh`, `make lint`, "
               "`make nope`, `npm run dev`, `npm run ghost`, [a](docs/a.md)\n")
        _write(tmp_path, "scripts/ok.sh")
        _write(tmp_path, "docs/a.md")
        _write(tmp_path, "Makefile", "lint:\n\techo\n")
        _write(tmp_path, "package.json", '{"scripts": {"dev": "vite"}}')
        missing = self.func(_facts(tmp_path), "README.md")
        assert sorted(missing) == sorted([
            "path `scripts/gone.sh`", "npm script `ghost`",
            "make target `nope`",
        ])

    def test_nested_reference_resolves(self, tmp_path):
        _write(tmp_path, "AGENTS.md", "Each skill has `scripts/run.py`.\n")
        _write(tmp_path, "skills/a/scripts/run.py")
        assert self.func(_facts(tmp_path), "AGENTS.md") == []


class TestClassifyAgentDocs:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import classify_agent_docs
        self.func = classify_agent_docs

    def test_none(self, tmp_path):
        assert self.func(tmp_path)["relation"] == "none"

    def test_agents_only(self, tmp_path):
        _write(tmp_path, "AGENTS.md", "x")
        assert self.func(tmp_path)["relation"] == "agents-only"

    def test_symlink(self, tmp_path):
        _write(tmp_path, "AGENTS.md", "x")
        os.symlink("AGENTS.md", tmp_path / "CLAUDE.md")
        assert self.func(tmp_path)["relation"] == "claude-links-agents"

    def test_import(self, tmp_path):
        _write(tmp_path, "AGENTS.md", "x")
        _write(tmp_path, "CLAUDE.md", "@AGENTS.md\n\nClaude notes\n")
        assert self.func(tmp_path)["relation"] == "claude-imports-agents"

    def test_identical_and_divergent(self, tmp_path):
        _write(tmp_path, "AGENTS.md", "same\n")
        _write(tmp_path, "CLAUDE.md", "same\n")
        assert self.func(tmp_path)["relation"] == "identical"
        _write(tmp_path, "CLAUDE.md", "other\n")
        assert self.func(tmp_path)["relation"] == "divergent"

    def test_dot_claude_location(self, tmp_path):
        _write(tmp_path, ".claude/CLAUDE.md", "x")
        assert self.func(tmp_path)["relation"] == "claude-only"


class TestClassifyInstalledHook:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import classify_installed_hook
        self.func = classify_installed_hook

    def test_linked_into_repo(self, tmp_path):
        _write(tmp_path, ".githooks/pre-commit", "#!/bin/sh\n")
        hooks = tmp_path / ".git" / "hooks"
        hooks.mkdir(parents=True)
        os.symlink("../../.githooks/pre-commit", hooks / "pre-commit")
        hook = self.func(hooks / "pre-commit", tmp_path)
        assert (hook.kind, hook.target) == ("linked", ".githooks/pre-commit")

    def test_dangling(self, tmp_path):
        hooks = tmp_path / ".git" / "hooks"
        hooks.mkdir(parents=True)
        os.symlink("../../.githooks/gone", hooks / "pre-push")
        assert self.func(hooks / "pre-push", tmp_path).kind == "dangling"

    def test_framework_shim(self, tmp_path):
        path = _write(tmp_path, ".git/hooks/pre-commit",
                      "#!/usr/bin/env bash\n# File generated by pre-commit: "
                      "https://pre-commit.com\n")
        hook = self.func(path, tmp_path)
        assert (hook.kind, hook.framework) == ("framework", "pre-commit")

    def test_local(self, tmp_path):
        path = _write(tmp_path, ".git/hooks/commit-msg", "#!/bin/sh\nexit 0\n")
        assert self.func(path, tmp_path).kind == "local"


class TestHookHelpers:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import hook_body_lines, hook_script_refs
        self.lines = hook_body_lines
        self.refs = hook_script_refs

    def test_body_lines_skip_comments(self):
        assert self.lines("#!/bin/sh\n# c\n\nset -e\nmake lint\n") == 2

    def test_script_refs_skip_comments(self):
        text = ("#!/bin/sh\n# Example: ./scripts/example.sh\n"
                "./scripts/lint.sh --staged\npython3 tools/check.py\n")
        assert self.refs(text) == ["scripts/lint.sh", "tools/check.py"]


class TestVersions:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import NODE_EOL, PYTHON_EOL, eol_status, min_node, \
            min_python
        self.min_python = min_python
        self.min_node = min_node
        self.eol = eol_status
        self.py = PYTHON_EOL
        self.node = NODE_EOL

    @pytest.mark.parametrize("spec,expected", [
        (">=3.10", (3, 10)), (">=3.9,<4", (3, 9)), ("~=3.11", (3, 11)),
        ("^3.12", (3, 12)), ("any", None)])
    def test_min_python(self, spec, expected):
        assert self.min_python(spec) == expected

    @pytest.mark.parametrize("spec,expected", [
        (">=18", 18), ("^20 || ^22", 20), ("v22.11.0", 22), ("20.x", 20),
        ("lts/*", None)])
    def test_min_node(self, spec, expected):
        assert self.min_node(spec) == expected

    def test_eol_by_date(self):
        assert self.eol((3, 9), self.py, dt.date(2026, 1, 1)) == "2025-10-31"
        assert self.eol((3, 12), self.py, dt.date(2026, 1, 1)) is None
        assert self.eol(99, self.node, dt.date(2026, 1, 1)) is None


class TestTaskParsers:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import justfile_recipes, makefile_targets, toml_tables
        self.make = makefile_targets
        self.just = justfile_recipes
        self.toml = toml_tables

    def test_makefile(self):
        text = ".PHONY: lint test\nlint test:\n\truff .\nVAR := 1\nbuild: dep\n"
        assert self.make(text) == {"lint", "test", "build"}

    def test_justfile(self):
        assert self.just("lint:\n  ruff .\ntest *args:\n  pytest\n") == {
            "lint", "test"}

    def test_toml_tables(self):
        text = "[project]\n[tool.ruff.lint]\n[[tool.mypy.overrides]]\n"
        assert self.toml(text) == {"project", "tool.ruff.lint",
                                   "tool.mypy.overrides"}


class TestReadmeTopics:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import readme_topics
        self.func = readme_topics

    def test_bilingual(self):
        covered, missing = self.func("# 安装\n# 使用\n## 测试\n")
        assert covered == ["setup/install", "usage", "testing"]
        assert missing == ["development"]


class TestScanner:
    """End-to-end over a non-git tree: no subprocess is started."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import Scanner, build_report, render_text
        self.scanner = Scanner
        self.build = build_report
        self.render = render_text

    def _run(self, root: Path):
        scanner = self.scanner(_facts(root), today=dt.date(2026, 12, 1))
        return {f.id: f for f in scanner.run()}, scanner

    def test_bare_python_project(self, tmp_path):
        _write(tmp_path, "pyproject.toml",
               '[project]\nname="x"\nrequires-python=">=3.9"\n')
        _write(tmp_path, "src/x/app.py", "print(1)\n")
        found, _ = self._run(tmp_path)
        assert found["git.repo"].status == "missing"
        assert found["docs.readme"].status == "missing"
        assert found["agents.instructions"].status == "missing"
        assert found["quality.python.lint"].status == "missing"
        assert found["quality.python.test"].status == "missing"
        assert found["toolchain.python-eol"].status == "outdated"

    def test_configured_and_wired_python(self, tmp_path):
        _write(tmp_path, "pyproject.toml",
               '[project]\nrequires-python=">=3.12"\n[tool.ruff]\n'
               '[tool.ruff.format]\n[tool.mypy]\n[tool.pytest.ini_options]\n')
        _write(tmp_path, "Makefile", "lint:\n\truff check . && ruff format "
               "--check . && mypy .\ntest:\n\tpytest\n")
        _write(tmp_path, "src/x/app.py")
        _write(tmp_path, "tests/test_app.py")
        found, _ = self._run(tmp_path)
        for kind in ("lint", "format", "types", "test"):
            assert found[f"quality.python.{kind}"].status == "ok", kind
        assert found["tasks.entrypoints"].status == "ok"
        assert "toolchain.python-eol" not in found

    def test_configured_but_not_wired(self, tmp_path):
        _write(tmp_path, "package.json",
               '{"devDependencies": {"eslint": "^9.0.0", "vitest": "^2"},'
               ' "scripts": {"test": "vitest"}}')
        _write(tmp_path, "eslint.config.js")
        _write(tmp_path, "src/a.js")
        _write(tmp_path, "src/a.test.js")
        found, _ = self._run(tmp_path)
        assert found["quality.node.lint"].status == "review"
        assert found["quality.node.format"].status == "missing"
        assert "quality.node.types" not in found  # plain JS

    def test_legacy_node_tooling(self, tmp_path):
        _write(tmp_path, "package.json",
               '{"devDependencies": {"eslint": "^8.0.0", "tslint": "^6"},'
               ' "husky": {"hooks": {}}, "engines": {"node": ">=18"}}')
        _write(tmp_path, ".eslintrc.json", "{}")
        _write(tmp_path, "tslint.json", "{}")
        _write(tmp_path, "tsconfig.json", '{"compilerOptions": {}}')
        found, _ = self._run(tmp_path)
        assert found["legacy.node.eslintrc"].status == "outdated"
        assert found["legacy.node.husky-v4"].status == "outdated"
        assert found["toolchain.node-eol"].status == "outdated"
        assert found["quality.node.ts-strict"].status == "review"

    def test_agent_doc_relation_reported(self, tmp_path):
        _write(tmp_path, "AGENTS.md", "\n".join(f"line {i}" for i in range(30)))
        os.symlink("AGENTS.md", tmp_path / "CLAUDE.md")
        found, _ = self._run(tmp_path)
        assert found["agents.instructions"].status == "ok"

    def test_report_renders(self, tmp_path):
        _write(tmp_path, "README.md", "# x\n")
        _, scanner = self._run(tmp_path)
        report = self.build(scanner)
        text = self.render(report)
        assert "Summary:" in text
        assert report["summary"]["must"] >= 1


class TestFormatDetection:
    """Format checks per ecosystem, including tools without config files."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import Scanner
        self.scanner = Scanner

    def _run(self, root: Path):
        scanner = self.scanner(_facts(root), today=dt.date(2026, 12, 1))
        return {f.id: f for f in scanner.run()}

    def test_rubocop_counts_as_formatter(self, tmp_path):
        _write(tmp_path, "Gemfile", 'gem "rubocop"\ngem "rspec"\n')
        _write(tmp_path, ".rubocop.yml", "AllCops: {}\n")
        _write(tmp_path, "Rakefile", "task :lint do\n  sh 'rubocop'\nend\n")
        _write(tmp_path, "lib/app.rb")
        found = self._run(tmp_path)
        assert found["quality.ruby.lint"].status == "ok"
        assert found["quality.ruby.format"].status == "ok"

    def test_ktlint_counts_as_formatter(self, tmp_path):
        _write(tmp_path, "build.gradle.kts",
               'plugins { id("org.jlleitschuh.gradle.ktlint") }\n')
        _write(tmp_path, "src/main/kotlin/App.kt")
        found = self._run(tmp_path)
        assert found["quality.jvm.lint"].status != "missing"
        assert found["quality.jvm.format"].status != "missing"

    def test_plain_editorconfig_is_not_ktlint(self, tmp_path):
        _write(tmp_path, "build.gradle.kts", "plugins { java }\n")
        _write(tmp_path, ".editorconfig", "root = true\n[*]\nindent_size = 4\n")
        _write(tmp_path, "src/main/java/App.java")
        found = self._run(tmp_path)
        assert found["quality.jvm.lint"].status == "missing"
        assert found["quality.jvm.format"].status == "missing"

    def test_ktlint_keys_in_editorconfig(self, tmp_path):
        _write(tmp_path, "build.gradle.kts", "plugins { kotlin }\n")
        _write(tmp_path, ".editorconfig",
               "[*.{kt,kts}]\nktlint_standard_no-wildcard-imports = disabled\n")
        _write(tmp_path, "src/main/kotlin/App.kt")
        found = self._run(tmp_path)
        assert found["quality.jvm.format"].status != "missing"

    def test_shell_tools_without_config_detected_when_run(self, tmp_path):
        _write(tmp_path, "scripts/deploy.sh", "#!/bin/sh\n")
        _write(tmp_path, "Makefile",
               "lint:\n\tshellcheck scripts/*.sh\n\tshfmt -d scripts\n")
        found = self._run(tmp_path)
        assert found["quality.shell.lint"].status == "ok"
        assert found["quality.shell.format"].status == "ok"

    def test_shell_format_missing_is_nice(self, tmp_path):
        _write(tmp_path, "scripts/deploy.sh", "#!/bin/sh\n")
        found = self._run(tmp_path)
        assert found["quality.shell.lint"].severity == "must"
        assert found["quality.shell.format"].status == "missing"
        assert found["quality.shell.format"].severity == "nice"

    def test_prettier_run_via_npx_counts(self, tmp_path):
        _write(tmp_path, "package.json",
               '{"scripts": {"format:check": "npx prettier --check ."}}')
        _write(tmp_path, "src/a.js")
        found = self._run(tmp_path)
        assert found["quality.node.format"].status == "ok"

    def test_root_command_not_credited_to_sub_package(self, tmp_path):
        _write(tmp_path, "package.json",
               '{"devDependencies": {"eslint": "^9"},'
               ' "scripts": {"lint": "eslint ."}}')
        _write(tmp_path, "eslint.config.js")
        _write(tmp_path, "src/a.js")
        _write(tmp_path, "site/package.json", '{"scripts": {"dev": "vite"}}')
        _write(tmp_path, "site/main.js")
        found = self._run(tmp_path)
        assert found["quality.node.lint"].status == "ok"
        assert found["quality.node.lint@site"].status == "missing"

    def test_generic_command_does_not_imply_tool(self, tmp_path):
        _write(tmp_path, "Gemfile", "source 'https://rubygems.org'\n")
        _write(tmp_path, "Makefile", "check:\n\tbundle exec rake test\n")
        _write(tmp_path, "lib/app.rb")
        found = self._run(tmp_path)
        assert found["quality.ruby.format"].status == "missing"


class TestMarkupCheck:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import Scanner
        self.scanner = Scanner

    def _markup(self, root: Path):
        scanner = self.scanner(_facts(root), today=dt.date(2026, 12, 1))
        return {f.id: f for f in scanner.run()}.get("quality.markup.format")

    def _docs(self, root: Path, count: int) -> None:
        for i in range(count):
            _write(root, f"docs/page{i}.md", "# x\n")

    def test_skipped_for_few_docs(self, tmp_path):
        self._docs(tmp_path, 3)
        assert self._markup(tmp_path) is None

    def test_missing_for_doc_heavy_repo(self, tmp_path):
        self._docs(tmp_path, 12)
        finding = self._markup(tmp_path)
        assert (finding.status, finding.severity) == ("missing", "nice")

    def test_markdownlint_config_ok(self, tmp_path):
        self._docs(tmp_path, 12)
        _write(tmp_path, ".markdownlint.json", "{}")
        assert self._markup(tmp_path).status == "ok"

    def test_prettier_dependency_ok(self, tmp_path):
        self._docs(tmp_path, 12)
        _write(tmp_path, "package.json",
               '{"devDependencies": {"prettier": "^3"}}')
        assert self._markup(tmp_path).status == "ok"


class TestAncestors:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import ancestors
        self.func = ancestors

    def test_root(self):
        assert self.func(".") == ["."]

    def test_nested(self):
        assert self.func("c3/main") == ["c3/main", "c3", "."]


class TestCppAndNesting:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import detect_ecosystems
        self.func = detect_ecosystems

    def test_cpp_without_cmake(self):
        files = [f"src/mod{i}.cpp" for i in range(12)]
        ecos = {e.id: e for e in self.func(files)}
        assert ecos["cpp"].dirs == ["."]

    def test_few_c_files_are_not_a_cpp_project(self):
        files = ["pyproject.toml", "ext/speedups.c"]
        assert "cpp" not in {e.id for e in self.func(files)}

    def test_vendored_sources_do_not_count(self):
        files = [f"third_party/opus/f{i}.c" for i in range(30)]
        assert "cpp" not in {e.id for e in self.func(files)}

    def test_nested_cmake_components_collapse(self):
        files = ["c3/CMakeLists.txt", "c3/main/CMakeLists.txt"]
        ecos = {e.id: e for e in self.func(files)}
        assert ecos["cpp"].dirs == ["c3"]

    def test_nested_python_requirements_collapse(self):
        files = ["pyproject.toml", "tools/requirements.txt"]
        ecos = {e.id: e for e in self.func(files)}
        assert ecos["python"].dirs == ["."]


class TestGenerated:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import find_generated, is_generated_text
        self.find = find_generated
        self.is_gen = is_generated_text

    @pytest.mark.parametrize("head", [
        b"/* AUTO-GENERATED by tools/gen.py - do not edit by hand. */",
        b"// Code generated by protoc-gen-go. DO NOT EDIT.",
        b"# This file is autogenerated",
    ])
    def test_markers(self, head):
        assert self.is_gen(head)

    def test_plain_source(self):
        assert not self.is_gen(b"#include <stdio.h>\nint main(void);\n")

    def test_find_generated(self, tmp_path):
        _write(tmp_path, "src/data.h", "/* AUTO-GENERATED - do not edit */\n")
        _write(tmp_path, "src/main.c", "int main(void) { return 0; }\n")
        _write(tmp_path, "third_party/x/gen.c", "/* DO NOT EDIT */\n")
        assert self.find(_facts(tmp_path)) == ["src/data.h"]


class TestInheritanceAndWiring:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import Scanner
        self.scanner = Scanner

    def _run(self, root: Path):
        scanner = self.scanner(_facts(root), today=dt.date(2026, 12, 1))
        return {f.id: f for f in scanner.run()}

    def test_nested_package_inherits_clang_format(self, tmp_path):
        _write(tmp_path, "fw/CMakeLists.txt")
        _write(tmp_path, "fw/.clang-format", "BasedOnStyle: LLVM\n")
        _write(tmp_path, "fw/app/CMakeLists.txt")
        _write(tmp_path, "fw/app/main.c")
        _write(tmp_path, "Makefile", "fmt:\n\tclang-format --dry-run fw/app/*.c\n")
        found = self._run(tmp_path)
        assert found["quality.cpp.format@fw"].status == "ok"

    def test_test_entry_called_by_another_target(self, tmp_path):
        _write(tmp_path, "CMakeLists.txt")
        _write(tmp_path, "src/a.cpp")
        _write(tmp_path, "tests/test_a.cpp")
        _write(tmp_path, "Makefile",
               "test-host:\n\tpython3 tools/host_test.py\n"
               "check: lint test-host\n")
        found = self._run(tmp_path)
        assert found["quality.cpp.test"].status == "ok"

    def test_test_entry_defined_but_never_called(self, tmp_path):
        _write(tmp_path, "CMakeLists.txt")
        _write(tmp_path, "src/a.cpp")
        _write(tmp_path, "tests/test_a.cpp")
        _write(tmp_path, "Makefile", "test-host:\n\tpython3 tools/host_test.py\n")
        found = self._run(tmp_path)
        assert found["quality.cpp.test"].status == "review"

    def test_generated_files_reported_as_info(self, tmp_path):
        _write(tmp_path, "CMakeLists.txt")
        _write(tmp_path, "src/table.h", "/* AUTO-GENERATED - do not edit */\n")
        found = self._run(tmp_path)
        assert found["quality.generated"].status == "info"
        assert found["quality.generated"].evidence == ["src/table.h"]


class TestListed:
    def test_exact_case(self, tmp_path):
        from repo_scan import RepoFacts
        facts = RepoFacts(tmp_path, True, ["Makefile", "src/a.py"],
                          {"Makefile"}, [])
        assert facts.listed("Makefile")
        assert not facts.listed("makefile")
        assert not facts.listed("src")


class TestQualityFix:
    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import quality_fix
        self.func = quality_fix

    def test_names_tool_and_entry_point(self):
        fix = self.func("python", "format")
        assert "ruff format" in fix
        assert "`format-check`" in fix

    def test_missing_tests_ask_for_a_real_test(self):
        assert "one real test" in self.func("node", "test")

    def test_unknown_ecosystem_points_at_toolchains(self):
        assert "TOOLCHAINS.md" in self.func("cobol", "lint")

    def test_every_checked_kind_has_a_default_tool(self):
        from repo_scan import (DEFAULT_TOOLS, MANIFESTS, SUFFIX_ECOSYSTEMS,
                               TYPES_APPLY)
        for eco in [*MANIFESTS, *SUFFIX_ECOSYSTEMS]:
            kinds = ["lint", "format"]
            if eco != "shell":
                kinds.append("test")
            if eco in TYPES_APPLY:
                kinds.append("types")
            for kind in kinds:
                assert (eco, kind) in DEFAULT_TOOLS, (eco, kind)


class TestFixLines:
    """Every open finding tells the agent what to do, without CHECKS.md."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from repo_scan import Scanner, build_report, render_text
        self.scanner = Scanner
        self.build = build_report
        self.render = render_text

    def _open(self, root: Path) -> list:
        scanner = self.scanner(_facts(root), today=dt.date(2026, 12, 1))
        return [f for f in scanner.run() if f.status not in ("ok", "info")]

    def test_open_findings_have_a_fix(self, tmp_path):
        bare = tmp_path / "bare"
        _write(bare, "pyproject.toml",
               '[project]\nname="x"\nrequires-python=">=3.9"\n')
        _write(bare, "src/x/app.py", "print(1)\n")
        _write(bare, "run.sh", "echo hi\n")
        _write(bare, "Dockerfile", "FROM python:3.12\n")
        _write(bare, ".env", "A=1\n")
        _write(bare, ".cursorrules", "x\n")
        _write(bare, "AGENTS.md", "# short\n")
        legacy = tmp_path / "legacy"
        _write(legacy, "package.json",
               '{"devDependencies": {"eslint": "^8.0.0", "tslint": "^6"},'
               ' "husky": {"hooks": {}}, "engines": {"node": ">=18"}}')
        _write(legacy, ".eslintrc.json", "{}")
        _write(legacy, "tsconfig.json", '{"compilerOptions": {}}')
        _write(legacy, "src/a.ts")
        _write(legacy, "src/a.test.ts")
        _write(legacy, ".travis.yml")
        _write(legacy, "README.md", "# x\nsee `docs/gone.md`\n")
        findings = self._open(bare) + self._open(legacy)
        assert len(findings) > 20
        missing = [f.id for f in findings if not f.fix]
        assert missing == []

    def test_every_open_add_call_passes_a_fix(self):
        """Static guard for the checks the tmp_path runs cannot reach (git)."""
        import ast

        import repo_scan
        tree = ast.parse(Path(repo_scan.__file__).read_text(encoding="utf-8"))
        missing = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "add"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "self"):
                continue
            status = node.args[2]
            if isinstance(status, ast.Constant) and status.value in (
                    "ok", "info"):
                continue
            if not any(k.arg == "fix" for k in node.keywords):
                missing.append(node.lineno)
        assert missing == []

    def test_render_prints_fix_and_counts_cut_evidence(self, tmp_path):
        scanner = self.scanner(_facts(tmp_path), today=dt.date(2026, 12, 1))
        scanner.add("x.many", "x", "missing", "must", "Many things",
                    evidence=[f"item{i}" for i in range(12)],
                    fix="do the thing")
        text = self.render(self.build(scanner))
        assert "item7" in text and "item8" not in text
        assert "… 4 more (see --json)" in text
        assert "fix: do the thing" in text

    def test_json_evidence_capped_with_a_count(self, tmp_path):
        from repo_scan import MAX_EVIDENCE_JSON
        scanner = self.scanner(_facts(tmp_path))
        scanner.add("x.huge", "x", "issue", "should", "Huge",
                    evidence=[str(i) for i in range(MAX_EVIDENCE_JSON + 50)])
        evidence = scanner.findings[0].evidence
        assert len(evidence) == MAX_EVIDENCE_JSON + 1
        assert evidence[-1] == "… 50 more not listed"

    def test_stale_refs_keep_every_candidate(self, tmp_path):
        refs = "\n".join(f"- `docs/gone{i}.md`" for i in range(20))
        _write(tmp_path, "README.md", "# x\n" + refs + "\n")
        scanner = self.scanner(_facts(tmp_path))
        scanner.check_stale_refs()
        (finding,) = scanner.findings
        assert len(finding.evidence) == 20
        assert finding.fix
