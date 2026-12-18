#!/usr/bin/env python3
"""Scan a repository's engineering baseline and report what is missing.

Collects facts only — which ecosystems the repo uses, which docs, ignore
rules, linters, formatters, type checkers, tests, git hooks, CI and
toolchain pins are present — and turns them into findings with a status
and a severity. Judging whether a README is accurate or a lint config is
strict enough is left to the agent reading the report.

Usage:
    repo_scan.py [ROOT]                 # text report, open findings first,
                                        # each with a `fix:` line
    repo_scan.py [ROOT] --json          # full machine-readable report
    repo_scan.py [ROOT] --all           # text report including OK findings

Exit code is 0 whenever the scan ran, whatever it found.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

STATUSES = ("missing", "issue", "outdated", "review", "ok", "info")
SEVERITIES = ("must", "should", "nice")

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    "target", ".gradle", "Pods", "DerivedData", ".next", ".nuxt", ".tox",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "vendor", ".terraform",
    ".idea", "coverage", "htmlcov", ".dart_tool", ".expo", ".build",
    ".turbo", ".cache", "graphify-out",
}
FIXTURE_DIRS = {"fixtures", "testdata", "__fixtures__", "test-fixtures"}
MAX_WALK_FILES = 60000
MAX_EVIDENCE_JSON = 100  # evidence items kept per finding
MAX_DEPTH_MANIFEST = 4


@dataclass
class Finding:
    """One check result."""

    id: str
    area: str
    status: str
    severity: str
    title: str
    detail: str = ""
    evidence: list[str] = field(default_factory=list)
    scope: str = "."
    fix: str = ""


@dataclass
class Ecosystem:
    """A language/toolchain found in the repo, with its package roots."""

    id: str
    dirs: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)


@dataclass
class RepoFacts:
    """Everything the checks read: file lists plus cached file contents."""

    root: Path
    is_git: bool
    files: list[str]
    tracked: set[str]
    untracked: list[str]
    _cache: dict[str, str] = field(default_factory=dict)

    def exists(self, rel: str) -> bool:
        return (self.root / rel).exists()

    def read(self, rel: str, limit: int = 400_000) -> str:
        if rel not in self._cache:
            try:
                data = (self.root / rel).read_bytes()[:limit]
                self._cache[rel] = data.decode("utf-8", errors="replace")
            except OSError:
                self._cache[rel] = ""
        return self._cache[rel]

    def listed(self, rel: str) -> bool:
        """Whether REL is in the file listing with this exact case.

        exists() is case-insensitive on macOS and Windows, so it would
        report both `Makefile` and `makefile` for one file.
        """
        if "_listed" not in self._cache:
            self._cache["_listed"] = "\0".join(self.files)
        return f"\0{rel}\0" in f"\0{self._cache['_listed']}\0"

    def first_existing(self, names: list[str], base: str = ".") -> str | None:
        for name in names:
            rel = join(base, name)
            if self.exists(rel):
                return rel
        return None


def join(base: str, name: str) -> str:
    """Join a repo-relative dir and a name, keeping '.' out of the result."""
    if base in ("", "."):
        return name
    return f"{base}/{name}"


# ---------------------------------------------------------------------------
# Git helpers (the only subprocess users)
# ---------------------------------------------------------------------------


def git(root: Path, *args: str, check: bool = False) -> str:
    """Run git in ROOT and return stdout ('' on failure unless check)."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        if check:
            raise
        return ""
    if proc.returncode != 0:
        if check:
            raise RuntimeError(proc.stderr.strip())
        return ""
    return proc.stdout


def split_z(out: str) -> list[str]:
    return [p for p in out.split("\0") if p]


def collect_facts(root: Path) -> RepoFacts:
    """List files via git when possible, else by walking the tree."""
    top = git(root, "rev-parse", "--show-toplevel").strip()
    if top:
        root = Path(top)
        tracked = set(split_z(git(root, "ls-files", "-z")))
        untracked = split_z(
            git(root, "ls-files", "-z", "-o", "--exclude-standard")
        )
        files = sorted(
            p for p in tracked | set(untracked) if (root / p).is_file()
            or (root / p).is_symlink()
        )
        return RepoFacts(root, True, files, tracked, untracked)

    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        for name in filenames:
            files.append(join(rel_dir, name))
            if len(files) >= MAX_WALK_FILES:
                break
        if len(files) >= MAX_WALK_FILES:
            break
    return RepoFacts(root, False, sorted(files), set(), [])


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def parts(path: str) -> tuple[str, ...]:
    return PurePosixPath(path).parts


def is_skipped(path: str) -> bool:
    """True when the path sits in a dependency/build/fixture directory."""
    return any(p in SKIP_DIRS or p in FIXTURE_DIRS for p in parts(path)[:-1])


def is_vendored(path: str) -> bool:
    """True when the path sits in a third-party source tree."""
    return any(p.lower() in VENDOR_DIRS for p in parts(path)[:-1])


def ancestors(base: str) -> list[str]:
    """BASE and every dir above it, ending with the repo root '.'."""
    if base in ("", "."):
        return ["."]
    chain = [base]
    parent = PurePosixPath(base).parent
    while parent.as_posix() not in ("", "."):
        chain.append(parent.as_posix())
        parent = parent.parent
    return chain + ["."]


def parent_dir(path: str) -> str:
    parent = PurePosixPath(path).parent.as_posix()
    return "." if parent in ("", ".") else parent


def under(path: str, base: str) -> bool:
    return base in ("", ".") or path == base or path.startswith(base + "/")


# ---------------------------------------------------------------------------
# Ecosystem detection
# ---------------------------------------------------------------------------

MANIFESTS: dict[str, tuple[str, ...]] = {
    "python": ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile",
               "requirements.txt"),
    "node": ("package.json",),
    "go": ("go.mod",),
    "rust": ("Cargo.toml",),
    "jvm": ("pom.xml", "build.gradle", "build.gradle.kts"),
    "swift": ("Package.swift", "Podfile"),
    "dart": ("pubspec.yaml",),
    "ruby": ("Gemfile",),
    "php": ("composer.json",),
    "cpp": ("CMakeLists.txt", "meson.build"),
}
CPP_SUFFIXES = (".c", ".cc", ".cpp", ".cxx")
CPP_MIN_LOOSE_FILES = 10
# Third-party source trees: not the repo's own code.
VENDOR_DIRS = {"third_party", "third-party", "thirdparty", "3rdparty",
               "external", "extern", "deps", "submodules"}
# Ecosystems whose nested manifests belong to the enclosing project, so a
# nested dir is checked as part of its parent rather than on its own.
NESTED_SAME_PROJECT = {"jvm", "cpp", "python"}
MANIFESTLESS: dict[str, tuple[str, ...]] = {
    "node": (".js", ".ts", ".mjs", ".jsx", ".tsx"),
    "python": (".py",),
}
SUFFIX_ECOSYSTEMS: dict[str, tuple[str, ...]] = {
    "dotnet": (".csproj", ".fsproj", ".sln"),
    "terraform": (".tf",),
    "shell": (".sh", ".bash"),
}


def detect_ecosystems(files: list[str]) -> list[Ecosystem]:
    """Find ecosystems and their package roots from manifest file names."""
    found: dict[str, Ecosystem] = {}

    def add(eco: str, directory: str, evidence: str) -> None:
        item = found.setdefault(eco, Ecosystem(eco))
        if directory not in item.dirs:
            item.dirs.append(directory)
        if len(item.evidence) < 6:
            item.evidence.append(evidence)

    for path in files:
        if is_skipped(path):
            continue
        name = PurePosixPath(path).name
        depth = len(parts(path)) - 1
        for eco, names in MANIFESTS.items():
            if name in names and depth <= MAX_DEPTH_MANIFEST:
                # Nested Gradle modules belong to the root Gradle build.
                add(eco, parent_dir(path), path)
        for eco, suffixes in SUFFIX_ECOSYSTEMS.items():
            if name.endswith(suffixes):
                directory = "." if eco in ("shell", "terraform") else (
                    parent_dir(path)
                )
                add(eco, directory, path)
        if ".xcodeproj/" in path and depth <= MAX_DEPTH_MANIFEST + 1:
            proj = path.split(".xcodeproj/")[0] + ".xcodeproj"
            add("swift", parent_dir(proj), proj)

    if not any(e in MANIFESTS or e == "dotnet" for e in found):
        # No manifest at all (plain scripts, a static site): infer the
        # language from file extensions so its checks still run.
        for eco, suffixes in MANIFESTLESS.items():
            hits = [p for p in files if p.endswith(suffixes)
                    and not is_skipped(p) and ".min." not in p]
            if hits:
                add(eco, ".", f"no manifest: {len(hits)} {suffixes[0]} files")
                found[eco].evidence[-1:] = [f"no manifest: {len(hits)} "
                                            f"{'/'.join(suffixes)} files"]

    # C/C++ built by make, a vendor SDK or an IDE has no CMake/meson file:
    # count hand-written sources outside the dirs already found.
    cpp_dirs = found["cpp"].dirs if "cpp" in found else []
    loose_cpp = [p for p in files if p.endswith(CPP_SUFFIXES)
                 and not is_skipped(p) and not is_vendored(p)
                 and not any(under(p, d) for d in cpp_dirs)]
    if len(loose_cpp) >= CPP_MIN_LOOSE_FILES:
        add("cpp", ".", f"{len(loose_cpp)} C/C++ files without CMake/meson")

    for item in found.values():
        item.dirs = collapse_dirs(item.dirs) if item.id in NESTED_SAME_PROJECT \
            else sorted(item.dirs, key=lambda d: (d != ".", d))
    order = list(MANIFESTS) + list(SUFFIX_ECOSYSTEMS)
    return sorted(found.values(), key=lambda e: order.index(e.id))


def collapse_dirs(dirs: list[str]) -> list[str]:
    """Drop dirs nested in another listed dir (Gradle modules, ESP-IDF
    components, a tools/requirements.txt under a Python project)."""
    result: list[str] = []
    for d in sorted(dirs, key=lambda x: (x != ".", len(parts(x)), x)):
        if not any(under(d, kept) for kept in result):
            result.append(d)
    return result


def detect_platforms(facts: RepoFacts) -> list[str]:
    """Platforms and frameworks that change which checks apply."""
    files = facts.files
    names = {PurePosixPath(p).name for p in files if not is_skipped(p)}
    platforms: list[str] = []
    if any(p.endswith("AndroidManifest.xml") for p in files):
        platforms.append("android")
    if any(".xcodeproj/" in p or p.endswith(".xcworkspace") for p in files):
        platforms.append("ios")
    for pub in (p for p in files if p.endswith("pubspec.yaml")):
        if re.search(r"^\s*flutter\s*:", facts.read(pub), re.M):
            platforms.append("flutter")
            break
    if names & {"Dockerfile", "compose.yaml", "compose.yml",
                "docker-compose.yml", "docker-compose.yaml"} or any(
        p.endswith(".Dockerfile") for p in files
    ):
        platforms.append("docker")
    if any(p.startswith(".github/workflows/") for p in files):
        platforms.append("github-actions")
    if ".gitlab-ci.yml" in names:
        platforms.append("gitlab-ci")
    return platforms


# ---------------------------------------------------------------------------
# Manifest readers
# ---------------------------------------------------------------------------


def package_json(facts: RepoFacts, base: str) -> dict:
    text = facts.read(join(base, "package.json"))
    try:
        data = json.loads(text) if text else {}
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def node_deps(pkg: dict) -> dict[str, str]:
    deps: dict[str, str] = {}
    for key in ("dependencies", "devDependencies", "peerDependencies",
                "optionalDependencies"):
        value = pkg.get(key)
        if isinstance(value, dict):
            deps.update({str(k): str(v) for k, v in value.items()})
    return deps


def toml_tables(text: str) -> set[str]:
    """Table names in a TOML file, e.g. {'tool.ruff', 'tool.ruff.lint'}."""
    return {m.group(1).strip() for m in re.finditer(
        r"^\s*\[\[?([A-Za-z0-9_.\-\"' ]+)\]\]?\s*$", text, re.M
    )}


def ini_sections(text: str) -> set[str]:
    return {m.group(1).strip() for m in re.finditer(
        r"^\s*\[([^\]]+)\]\s*$", text, re.M
    )}


def makefile_targets(text: str) -> set[str]:
    targets: set[str] = set()
    for m in re.finditer(r"^([A-Za-z0-9_.\-/]+(?:\s+[A-Za-z0-9_.\-/]+)*)\s*:"
                         r"(?!=)", text, re.M):
        targets.update(m.group(1).split())
    return {t for t in targets if not t.startswith(".")}


def justfile_recipes(text: str) -> set[str]:
    return {m.group(1) for m in re.finditer(
        r"^@?([A-Za-z0-9_\-]+)(?:\s+[^:=\n]*)?:(?!=)", text, re.M
    )}


# ---------------------------------------------------------------------------
# Tool specifications
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    """How to recognise one lint/format/type/test tool."""

    name: str
    kind: str  # lint | format | types | test
    files: tuple[str, ...] = ()
    tables: tuple[str, ...] = ()  # pyproject/Cargo [tool.X] tables
    sections: tuple[str, ...] = ()  # setup.cfg / tox.ini sections
    deps: tuple[str, ...] = ()  # dependency names (node, python, ruby...)
    pkg_keys: tuple[str, ...] = ()  # top-level package.json keys
    builtin: bool = False  # ships with the toolchain
    command: str = ""  # word to look for in hooks/CI/task scripts
    replaced_by: str = ""  # non-empty: legacy tool, suggest this one
    wire: str = ""  # regex overriding `command` for the wiring check


GRADLE_TASK = r"(?:gradlew?|mvnw?)\b[^\n]*?\b(?:\S*:)?{task}\w*"
ESLINT_LEGACY = (".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json",
                 ".eslintrc.yml", ".eslintrc.yaml")

TOOLS: dict[str, tuple[ToolSpec, ...]] = {
    "python": (
        ToolSpec("ruff", "lint", ("ruff.toml", ".ruff.toml"), ("tool.ruff",),
                 deps=("ruff",), command="ruff"),
        ToolSpec("ruff-format", "format", ("ruff.toml", ".ruff.toml"),
                 ("tool.ruff.format",), command="ruff format"),
        ToolSpec("black", "format", (), ("tool.black",), deps=("black",),
                 command="black"),
        ToolSpec("flake8", "lint", (".flake8",), (), ("flake8",),
                 deps=("flake8",), command="flake8", replaced_by="ruff"),
        ToolSpec("pylint", "lint", (".pylintrc", "pylintrc"),
                 ("tool.pylint",), deps=("pylint",), command="pylint"),
        ToolSpec("isort", "format", (".isort.cfg",), ("tool.isort",),
                 ("isort",), deps=("isort",), command="isort",
                 replaced_by="ruff (rule I)"),
        ToolSpec("mypy", "types", ("mypy.ini", ".mypy.ini"), ("tool.mypy",),
                 ("mypy",), deps=("mypy",), command="mypy"),
        ToolSpec("pyright", "types", ("pyrightconfig.json",),
                 ("tool.pyright", "tool.basedpyright"),
                 deps=("pyright", "basedpyright"), command="pyright"),
        ToolSpec("pytest", "test", ("pytest.ini", "conftest.py"),
                 ("tool.pytest.ini_options", "tool.pytest"),
                 ("tool:pytest", "pytest"), deps=("pytest",),
                 command="pytest"),
    ),
    "node": (
        ToolSpec("eslint", "lint", ("eslint.config.js", "eslint.config.mjs",
                                    "eslint.config.cjs", "eslint.config.ts",
                                    "eslint.config.mts") + ESLINT_LEGACY,
                 deps=("eslint",), pkg_keys=("eslintConfig",),
                 command="eslint"),
        ToolSpec("biome", "lint", ("biome.json", "biome.jsonc"),
                 deps=("@biomejs/biome",), command="biome"),
        ToolSpec("oxlint", "lint", (".oxlintrc.json",), deps=("oxlint",),
                 command="oxlint"),
        ToolSpec("tslint", "lint", ("tslint.json",), deps=("tslint",),
                 command="tslint", replaced_by="eslint + typescript-eslint"),
        ToolSpec("jshint", "lint", (".jshintrc",), deps=("jshint",),
                 command="jshint", replaced_by="eslint"),
        ToolSpec("prettier", "format", (".prettierrc", ".prettierrc.json",
                                        ".prettierrc.js", ".prettierrc.cjs",
                                        ".prettierrc.mjs", ".prettierrc.yml",
                                        ".prettierrc.yaml", ".prettierrc.toml",
                                        "prettier.config.js",
                                        "prettier.config.mjs",
                                        "prettier.config.cjs"),
                 deps=("prettier",), pkg_keys=("prettier",),
                 command="prettier"),
        ToolSpec("biome-format", "format", ("biome.json", "biome.jsonc"),
                 command="biome"),
        ToolSpec("tsc", "types", ("tsconfig.json",), deps=("typescript",),
                 command="tsc"),
        ToolSpec("vitest", "test", ("vitest.config.ts", "vitest.config.js",
                                    "vitest.config.mts"),
                 deps=("vitest",), command="vitest"),
        ToolSpec("jest", "test", ("jest.config.js", "jest.config.ts",
                                  "jest.config.cjs", "jest.config.mjs"),
                 deps=("jest",), pkg_keys=("jest",), command="jest"),
        ToolSpec("mocha", "test", (".mocharc.json", ".mocharc.yml",
                                   ".mocharc.js"),
                 deps=("mocha",), command="mocha"),
        ToolSpec("playwright", "test", ("playwright.config.ts",
                                        "playwright.config.js"),
                 deps=("@playwright/test",), command="playwright"),
    ),
    "go": (
        ToolSpec("golangci-lint", "lint", (".golangci.yml", ".golangci.yaml",
                                           ".golangci.toml", ".golangci.json"),
                 command="golangci-lint"),
        ToolSpec("go vet", "lint", builtin=True, command="go vet"),
        ToolSpec("gofmt", "format", builtin=True, command="fmt"),
        ToolSpec("go test", "test", builtin=True, command="go test"),
    ),
    "rust": (
        ToolSpec("clippy", "lint", ("clippy.toml", ".clippy.toml"),
                 builtin=True, command="clippy"),
        ToolSpec("rustfmt", "format", ("rustfmt.toml", ".rustfmt.toml"),
                 builtin=True, command="fmt"),
        ToolSpec("cargo test", "test", builtin=True, command="cargo test"),
    ),
    "jvm": (
        ToolSpec("spotless", "format", deps=("spotless",), command="spotless",
                 wire=r"spotless\w*"),
        # ktlint both lints and formats; its config lives in .editorconfig
        # (ktlint_* keys), which detect_tools checks separately.
        ToolSpec("ktlint", "lint", (".ktlint",), deps=("ktlint",),
                 command="ktlint", wire=r"ktlint\w*"),
        ToolSpec("ktlint-format", "format", (".ktlint",), deps=("ktlint",),
                 command="ktlint", wire=r"ktlint\w*"),
        ToolSpec("detekt", "lint", ("detekt.yml", "config/detekt/detekt.yml"),
                 deps=("detekt",), command="detekt", wire=r"detekt\w*"),
        ToolSpec("checkstyle", "lint", ("checkstyle.xml",
                                        "config/checkstyle/checkstyle.xml"),
                 deps=("checkstyle",), command="checkstyle"),
        ToolSpec("android-lint", "lint", ("lint.xml",), deps=("lintOptions",
                                                             "lint {"),
                 command="lint", wire=GRADLE_TASK.format(task="lint")),
        ToolSpec("junit", "test", deps=("junit", "kotest", "testng"),
                 command="test", wire=GRADLE_TASK.format(task="test")
                 + r"|connected\w*AndroidTest"),
    ),
    "swift": (
        ToolSpec("swiftlint", "lint", (".swiftlint.yml", ".swiftlint.yaml"),
                 command="swiftlint"),
        ToolSpec("swiftformat", "format", (".swiftformat",),
                 command="swiftformat"),
        ToolSpec("swift-format", "format", (".swift-format",),
                 command="swift-format"),
        ToolSpec("xctest", "test", command="test"),
    ),
    "dart": (
        ToolSpec("dart analyze", "lint", ("analysis_options.yaml",),
                 command="analyze"),
        ToolSpec("dart format", "format", builtin=True, command="format"),
        ToolSpec("dart test", "test", deps=("test", "flutter_test"),
                 command="test"),
    ),
    "ruby": (
        ToolSpec("rubocop", "lint", (".rubocop.yml",), deps=("rubocop",),
                 command="rubocop"),
        ToolSpec("standard", "lint", (".standard.yml",), deps=("standard",),
                 command="standardrb"),
        # RuboCop's Layout cops and Standard are the Ruby formatters too.
        ToolSpec("rubocop-format", "format", (".rubocop.yml",),
                 deps=("rubocop",), command="rubocop"),
        ToolSpec("standard-format", "format", (".standard.yml",),
                 deps=("standard",), command="standardrb"),
        ToolSpec("rspec", "test", (".rspec",), deps=("rspec",),
                 command="rspec"),
        ToolSpec("minitest", "test", deps=("minitest",), command="test"),
    ),
    "php": (
        ToolSpec("php-cs-fixer", "format", (".php-cs-fixer.php",
                                            ".php-cs-fixer.dist.php"),
                 deps=("friendsofphp/php-cs-fixer",),
                 command="php-cs-fixer"),
        ToolSpec("pint", "format", ("pint.json",), deps=("laravel/pint",),
                 command="pint"),
        ToolSpec("phpstan", "lint", ("phpstan.neon", "phpstan.neon.dist"),
                 deps=("phpstan/phpstan",), command="phpstan"),
        ToolSpec("psalm", "lint", ("psalm.xml",), deps=("vimeo/psalm",),
                 command="psalm"),
        ToolSpec("phpunit", "test", ("phpunit.xml", "phpunit.xml.dist"),
                 deps=("phpunit/phpunit", "pestphp/pest"), command="phpunit"),
    ),
    "dotnet": (
        ToolSpec("dotnet format", "format", builtin=True, command="format"),
        ToolSpec("analyzers", "lint", ("Directory.Build.props",
                                       ".editorconfig"), command="build"),
        ToolSpec("dotnet test", "test", deps=("xunit", "nunit", "mstest"),
                 command="dotnet test"),
    ),
    "cpp": (
        ToolSpec("clang-tidy", "lint", (".clang-tidy",), command="clang-tidy"),
        ToolSpec("clang-format", "format", (".clang-format",),
                 command="clang-format"),
        ToolSpec("ctest", "test", deps=("enable_testing", "gtest", "catch2",
                                        "doctest"), command="ctest"),
    ),
    "shell": (
        ToolSpec("shellcheck", "lint", (".shellcheckrc",),
                 command="shellcheck"),
        ToolSpec("shfmt", "format", command="shfmt"),
    ),
    "terraform": (
        ToolSpec("tflint", "lint", (".tflint.hcl",), command="tflint"),
        ToolSpec("terraform fmt", "format", builtin=True, command="fmt"),
        ToolSpec("terraform validate", "types", builtin=True,
                 command="validate"),
    ),
}

MARKUP_MIN_FILES = 10
MARKUP_TOOLS: dict[str, tuple[str, ...]] = {
    "markdownlint": (".markdownlint.json", ".markdownlint.jsonc",
                     ".markdownlint.yaml", ".markdownlint.yml",
                     ".markdownlint-cli2.jsonc", ".markdownlint-cli2.yaml",
                     ".markdownlint-cli2.cjs", ".markdownlint-cli2.mjs",
                     ".markdownlintrc"),
    "yamllint": (".yamllint", ".yamllint.yml", ".yamllint.yaml"),
    "prettier": (".prettierrc", ".prettierrc.json", ".prettierrc.yml",
                 ".prettierrc.yaml", ".prettierrc.js", ".prettierrc.cjs",
                 ".prettierrc.mjs", "prettier.config.js",
                 "prettier.config.mjs"),
    "dprint": ("dprint.json", ".dprint.json"),
    "mdformat": (".mdformat.toml",),
}

KIND_SEVERITY = {"lint": "must", "format": "should", "types": "should",
                 "test": "must"}
# Type checking only applies where the language is dynamically typed or
# offers an optional checker.
TYPES_APPLY = {"python", "node", "terraform"}
# (ecosystem, kind) pairs whose default severity differs from KIND_SEVERITY.
SEVERITY_OVERRIDES = {("shell", "format"): "nice", ("terraform", "types"): "nice"}
# The entry point each quality kind belongs in (SKILL.md principle 4).
ENTRY_POINTS = {"lint": "lint", "format": "format-check",
                "types": "typecheck", "test": "test"}
# Default tool per (ecosystem, kind) for a repo that has none yet: the
# short form of the TOOLCHAINS.md table, so a finding can name its fix.
DEFAULT_TOOLS: dict[tuple[str, str], str] = {
    ("python", "lint"): "ruff check",
    ("python", "format"): "ruff format",
    ("python", "types"): "mypy or pyright",
    ("python", "test"): "pytest",
    ("node", "lint"): "ESLint 9 flat config (or Biome)",
    ("node", "format"): "Prettier (or Biome)",
    ("node", "types"): "tsc --noEmit with strict",
    ("node", "test"): "Vitest (Jest if already used)",
    ("go", "lint"): "golangci-lint",
    ("go", "format"): "gofmt / goimports",
    ("go", "test"): "go test ./...",
    ("rust", "lint"): "cargo clippy -- -D warnings",
    ("rust", "format"): "cargo fmt --check",
    ("rust", "test"): "cargo test",
    ("jvm", "lint"): "detekt or ktlint (Kotlin), Checkstyle or PMD (Java)",
    ("jvm", "format"): "ktlint or Spotless",
    ("jvm", "test"): "JUnit 5",
    ("swift", "lint"): "SwiftLint",
    ("swift", "format"): "SwiftFormat or swift-format",
    ("swift", "test"): "Swift Testing / XCTest",
    ("dart", "lint"): "dart analyze with flutter_lints",
    ("dart", "format"): "dart format --set-exit-if-changed",
    ("dart", "test"): "flutter test / dart test",
    ("ruby", "lint"): "RuboCop (or standardrb)",
    ("ruby", "format"): "RuboCop",
    ("ruby", "test"): "RSpec or Minitest",
    ("php", "lint"): "PHPStan or Psalm",
    ("php", "format"): "PHP-CS-Fixer or Pint",
    ("php", "test"): "PHPUnit or Pest",
    ("dotnet", "lint"): "built-in analyzers + TreatWarningsAsErrors",
    ("dotnet", "format"): "dotnet format --verify-no-changes",
    ("dotnet", "test"): "xUnit or NUnit",
    ("cpp", "lint"): "clang-tidy",
    ("cpp", "format"): "clang-format",
    ("cpp", "test"): "CTest + GoogleTest or Catch2",
    ("shell", "lint"): "shellcheck",
    ("shell", "format"): "shfmt",
    ("terraform", "lint"): "tflint",
    ("terraform", "format"): "terraform fmt -check",
    ("terraform", "types"): "terraform validate",
    ("terraform", "test"): "terraform test",
}


def quality_fix(eco: str, kind: str) -> str:
    """The fix line for a missing lint/format/types/test tool."""
    tool = DEFAULT_TOOLS.get((eco, kind), "a tool from TOOLCHAINS.md")
    if kind == "test":
        return (f"add {tool} with one real test of an existing pure function,"
                " run by the `test` entry point")
    return f"add {tool}, run by the `{ENTRY_POINTS[kind]}` entry point"


# Commands too generic to prove that a specific tool is wired in.
GENERIC_COMMANDS = {"test", "lint", "fmt", "format", "build", "analyze",
                    "validate", "check"}


def dep_text(facts: RepoFacts, eco: str, base: str) -> str:
    """Text blob of dependency declarations, for name searches."""
    names = {
        "python": ["pyproject.toml", "setup.cfg", "setup.py", "Pipfile",
                   "tox.ini", "requirements.txt", "requirements-dev.txt",
                   "requirements_dev.txt", "requirements/dev.txt",
                   "dev-requirements.txt", "requirements-test.txt"],
        "jvm": ["build.gradle", "build.gradle.kts", "pom.xml",
                "gradle/libs.versions.toml", "app/build.gradle",
                "app/build.gradle.kts", "settings.gradle.kts"],
        "dart": ["pubspec.yaml"],
        "ruby": ["Gemfile", "Gemfile.lock"],
        "php": ["composer.json"],
        "dotnet": [],
        "cpp": ["CMakeLists.txt", "meson.build", "conanfile.txt",
                "vcpkg.json"],
    }.get(eco, [])
    blobs = [facts.read(join(base, n)) for n in names]
    if eco == "dotnet":
        blobs += [facts.read(p) for p in facts.files
                  if p.endswith((".csproj", ".fsproj")) and under(p, base)]
    if eco == "jvm":
        blobs += [facts.read(p) for p in facts.files
                  if p.endswith(("build.gradle", "build.gradle.kts"))
                  and under(p, base) and not is_skipped(p)][:30]
    return "\n".join(blobs)


def has_dep(blob: str, dep: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(dep)}(?![\w-])", blob) is not None


def detect_tools(facts: RepoFacts, eco: str, base: str,
                 precommit: str, android: bool = False) -> list[ToolSpec]:
    """Tools of ECO configured for the package at BASE.

    ANDROID marks a JVM package with Android sources: the Android Gradle
    plugin ships Android Lint, so it counts as available.
    """
    found: list[ToolSpec] = []
    pkg = package_json(facts, base) if eco == "node" else {}
    deps = node_deps(pkg)
    # Config files apply to the dirs below them (.clang-format, ruff,
    # ESLint, Prettier, .editorconfig all search upwards), so a package
    # inherits what its ancestors configure. JS workspace packages are the
    # exception: each declares its own tooling and dependencies.
    chain = [base] if eco == "node" else ancestors(base)
    tables: set[str] = set()
    for d in chain:
        tables |= toml_tables(facts.read(join(d, "pyproject.toml")))
    sections = ini_sections("\n".join(
        facts.read(join(d, n)) for d in chain for n in ("setup.cfg",
                                                         "tox.ini")))
    blob = "\n".join(dep_text(facts, eco, d) for d in chain)
    automation = automation_text(facts) if base in ("", ".") else (
        package_automation(facts, base))
    editorconfig = "\n".join(facts.read(join(d, ".editorconfig"))
                             for d in chain) if eco == "jvm" else ""
    for spec in TOOLS.get(eco, ()):
        hit = spec.builtin
        hit = hit or any(facts.exists(join(d, f)) for d in chain
                         for f in spec.files)
        hit = hit or any(t in tables or any(x.startswith(t + ".")
                                            for x in tables)
                         for t in spec.tables)
        hit = hit or any(s in sections for s in spec.sections)
        hit = hit or any(k in pkg for k in spec.pkg_keys)
        if eco == "node":
            hit = hit or any(d in deps for d in spec.deps)
        else:
            hit = hit or any(has_dep(blob, d) for d in spec.deps)
        specific = bool(spec.command) and not spec.builtin and (
            spec.command.split()[0] not in GENERIC_COMMANDS)
        # pre-commit framework hooks count as configuration
        hit = hit or (specific and has_dep(precommit,
                                           spec.command.split()[0]))
        # so does a hook, CI job or task script that runs the tool
        hit = hit or (specific and tool_is_wired(spec, automation))
        if spec.name.startswith("ktlint") and "ktlint" in editorconfig:
            hit = True
        if spec.name == "android-lint" and android:
            hit = True
        if hit:
            found.append(spec)
    names = {t.name for t in found}
    if "ruff" in names and "ruff-format" not in names and has_dep(
        automation, "ruff format"
    ):
        found.append(next(t for t in TOOLS["python"] if t.name ==
                          "ruff-format"))
    return found


# ---------------------------------------------------------------------------
# Automation text: hooks, CI, task runners — "is this tool actually run?"
# ---------------------------------------------------------------------------

HOOK_NAMES = {
    "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit",
    "pre-merge-commit", "prepare-commit-msg", "commit-msg", "post-commit",
    "pre-rebase", "post-checkout", "post-merge", "pre-push", "pre-receive",
    "update", "post-receive", "post-update", "push-to-checkout",
    "pre-auto-gc", "post-rewrite", "sendemail-validate", "reference-transaction",
}
HOOK_DIR_CANDIDATES = (".githooks", "githooks", ".git-hooks", "git-hooks",
                       ".hooks", "hooks", "scripts/git-hooks", "scripts/hooks",
                       "tools/git-hooks", "tools/hooks", ".config/git-hooks")
CI_FILES = (".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml",
            "bitbucket-pipelines.yml", ".travis.yml", "appveyor.yml",
            ".drone.yml", "buildkite.yml")
TASK_FILES = ("Makefile", "makefile", "GNUmakefile", "justfile", "Justfile",
              ".justfile", "Taskfile.yml", "Taskfile.yaml", "noxfile.py",
              "tox.ini", "package.json", "Rakefile", "build.gradle",
              "build.gradle.kts", "lefthook.yml", ".lefthook.yml",
              "lefthook.yaml", ".pre-commit-config.yaml", "mise.toml",
              ".mise.toml")

_AUTOMATION_CACHE: dict[str, str] = {}


def ci_files(facts: RepoFacts) -> list[str]:
    result = [p for p in facts.files if p.startswith(".github/workflows/")
              and p.endswith((".yml", ".yaml"))]
    result += [p for p in facts.files if p.startswith(".circleci/")]
    result += [p for p in CI_FILES if facts.exists(p)]
    return result


def hook_files_in_repo(facts: RepoFacts) -> dict[str, list[str]]:
    """In-repo hook directories → hook files they hold."""
    result: dict[str, list[str]] = {}
    for cand in HOOK_DIR_CANDIDATES + (".husky",):
        hooks = [p for p in facts.files if parent_dir(p) == cand
                 and PurePosixPath(p).name in HOOK_NAMES]
        if hooks:
            result[cand] = sorted(hooks)
    return result


def automation_text(facts: RepoFacts) -> str:
    """Concatenated text of everything that runs commands automatically."""
    key = str(facts.root)
    if key in _AUTOMATION_CACHE:
        return _AUTOMATION_CACHE[key]
    paths = [p for p in TASK_FILES if facts.listed(p)]
    paths += [p for p in facts.files if p.endswith("/package.json")
              and not is_skipped(p)][:30]
    paths += ci_files(facts)
    for hooks in hook_files_in_repo(facts).values():
        paths += hooks
    paths += [p for p in facts.files if parent_dir(p) in ("scripts", "tools",
                                                           "bin", "ci")
              and p.endswith((".sh", ".bash", ".py", ".ps1", ".mjs", ".js"))]
    blobs = []
    for path in paths[:200]:
        if PurePosixPath(path).name == "package.json":
            # Only scripts run anything; dependencies merely install.
            scripts = package_json(facts, parent_dir(path)).get("scripts")
            if isinstance(scripts, dict):
                blobs += [f"{k}: {v}" for k, v in scripts.items()]
            continue
        blobs.append(facts.read(path, 200_000))
    text = "\n".join(blobs)
    _AUTOMATION_CACHE[key] = text
    return text


def package_automation(facts: RepoFacts, base: str) -> str:
    """Commands run by a sub-package's own scripts and task files.

    Used to decide what a monorepo package has set up, so a tool the root
    runs is not credited to every package.
    """
    blobs = []
    scripts = package_json(facts, base).get("scripts")
    if isinstance(scripts, dict):
        blobs += [f"{k}: {v}" for k, v in scripts.items()]
    for name in ("Makefile", "makefile", "justfile", "Taskfile.yml",
                 "tox.ini", "noxfile.py"):
        blobs.append(facts.read(join(base, name)))
    return "\n".join(blobs)


def test_entry_calls(automation: str, name: str) -> int:
    """How often the entry point NAME appears in automation text."""
    return len(re.findall(rf"(?<![\w\-]){re.escape(name)}(?![\w\-])",
                          automation))


def tool_is_wired(spec: ToolSpec, automation: str) -> bool:
    """Whether some hook, CI job or task script appears to run the tool."""
    if spec.wire:
        return re.search(spec.wire, automation) is not None
    if not spec.command:
        return False
    return has_dep(automation, spec.command)


# ---------------------------------------------------------------------------
# Test detection
# ---------------------------------------------------------------------------

TEST_PATTERNS: dict[str, tuple[str, ...]] = {
    "python": ("test_*.py", "*_test.py", "tests/*.py", "*/tests/*.py"),
    "node": ("*.test.*", "*.spec.*", "__tests__/*", "*/__tests__/*"),
    "go": ("*_test.go",),
    "rust": ("tests/*.rs", "*/tests/*.rs"),
    "jvm": ("*/src/test/*", "src/test/*"),
    "swift": ("*Tests.swift", "*Tests/*.swift"),
    "dart": ("test/*_test.dart", "*_test.dart"),
    "ruby": ("*_spec.rb", "*_test.rb", "spec/*", "test/*"),
    "php": ("*Test.php",),
    "dotnet": ("*Tests.cs", "*Test.cs", "*.Tests/*", "*.Test/*"),
    "cpp": ("*_test.cc", "*_test.cpp", "test_*.cpp", "tests/*", "test/*"),
    "shell": ("*.bats",),
    "terraform": ("*.tftest.hcl",),
}
SOURCE_SUFFIXES: dict[str, tuple[str, ...]] = {
    "python": (".py",), "node": (".js", ".jsx", ".ts", ".tsx", ".mjs",
                                 ".cjs", ".vue", ".svelte"),
    "go": (".go",), "rust": (".rs",), "jvm": (".java", ".kt", ".kts"),
    "swift": (".swift",), "dart": (".dart",), "ruby": (".rb",),
    "php": (".php",), "dotnet": (".cs", ".fs"),
    "cpp": (".c", ".cc", ".cpp", ".h", ".hpp"), "shell": (".sh", ".bash"),
    "terraform": (".tf",),
}


def test_files(files: list[str], eco: str, base: str) -> list[str]:
    """Test files of ECO under BASE (dependency dirs excluded)."""
    pats = TEST_PATTERNS.get(eco, ())
    suffixes = SOURCE_SUFFIXES.get(eco, ())
    result = []
    for path in files:
        if not under(path, base) or is_skipped(path) or is_vendored(path):
            continue
        if eco != "shell" and suffixes and not path.endswith(suffixes):
            continue
        rel = path if base in ("", ".") else path[len(base) + 1:]
        name = PurePosixPath(path).name
        if any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p)
               for p in pats):
            result.append(path)
    return result


def source_files(files: list[str], eco: str, base: str) -> list[str]:
    suffixes = SOURCE_SUFFIXES.get(eco, ())
    return [p for p in files if under(p, base) and not is_skipped(p)
            and not is_vendored(p) and p.endswith(suffixes)]


# ---------------------------------------------------------------------------
# .gitignore expectations
# ---------------------------------------------------------------------------

# (label, sample path, severity) — the sample is checked with
# `git check-ignore`; a label is reported when its sample is not ignored.
COMMON_IGNORES: tuple[tuple[str, str, str], ...] = (
    (".env", ".env", "should"),
    (".env.local / .env.*.local", ".env.local", "should"),
    ("*.log", "debug.log", "should"),
    (".DS_Store", ".DS_Store", "nice"),
    ("Thumbs.db", "Thumbs.db", "nice"),
    (".idea/", ".idea/workspace.xml", "nice"),
    ("*.swp", "src/.main.swp", "nice"),
    ("CLAUDE.local.md", "CLAUDE.local.md", "nice"),
)
ECO_IGNORES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "python": (
        ("__pycache__/", "pkg/__pycache__/mod.cpython-312.pyc", "must"),
        ("*.py[cod]", "pkg/mod.pyc", "must"),
        (".venv/", ".venv/bin/python", "must"),
        ("*.egg-info/", "pkg.egg-info/PKG-INFO", "should"),
        ("dist/", "dist/pkg-1.0.tar.gz", "should"),
        ("build/", "build/lib/pkg.py", "should"),
        (".pytest_cache/", ".pytest_cache/README.md", "should"),
        (".coverage / htmlcov/", ".coverage", "nice"),
        (".mypy_cache/", ".mypy_cache/x", "nice"),
        (".ruff_cache/", ".ruff_cache/x", "nice"),
    ),
    "node": (
        ("node_modules/", "node_modules/pkg/index.js", "must"),
        ("coverage/", "coverage/lcov.info", "should"),
        ("npm-debug.log*", "npm-debug.log", "nice"),
        ("*.tsbuildinfo", "tsconfig.tsbuildinfo", "nice"),
    ),
    "go": (
        ("coverage output", "coverage.out", "nice"),
    ),
    "rust": (
        ("target/", "target/debug/app", "must"),
    ),
    "jvm": (
        (".gradle/", ".gradle/8.0/x", "must"),
        ("build/", "build/classes/A.class", "must"),
        ("*.class", "out/A.class", "should"),
        ("local.properties", "local.properties", "should"),
    ),
    "swift": (
        ("xcuserdata/", "App.xcodeproj/xcuserdata/u.xcuserdatad/x", "must"),
        ("DerivedData/", "DerivedData/x", "should"),
        (".build/ (SwiftPM)", ".build/debug/x", "should"),
    ),
    "dart": (
        (".dart_tool/", ".dart_tool/package_config.json", "must"),
        ("build/", "build/app/outputs/x", "must"),
    ),
    "ruby": (
        (".bundle/", ".bundle/config", "should"),
        ("log/ tmp/", "log/development.log", "should"),
    ),
    "php": (
        ("vendor/", "vendor/autoload.php", "must"),
    ),
    "dotnet": (
        ("bin/", "bin/Debug/app.dll", "must"),
        ("obj/", "obj/project.assets.json", "must"),
        (".vs/", ".vs/x", "should"),
        ("*.user", "App.csproj.user", "should"),
    ),
    "cpp": (
        ("build dirs", "build/CMakeCache.txt", "should"),
        ("*.o", "src/main.o", "should"),
    ),
    "terraform": (
        (".terraform/", ".terraform/providers/x", "must"),
        ("*.tfstate", "terraform.tfstate", "must"),
        ("*.tfstate.*", "terraform.tfstate.backup", "must"),
    ),
}
PLATFORM_IGNORES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "android": (
        ("local.properties", "local.properties", "must"),
        ("*.keystore / *.jks", "release.jks", "must"),
        (".cxx/", "app/.cxx/x", "should"),
        ("captures/", "captures/x", "nice"),
    ),
    "ios": (
        ("xcuserdata/", "App.xcodeproj/xcuserdata/u.xcuserdatad/x", "must"),
        ("*.xcuserstate", "App.xcworkspace/u.xcuserstate", "should"),
    ),
    "flutter": (
        (".flutter-plugins-dependencies", ".flutter-plugins-dependencies",
         "should"),
    ),
}
LOCKFILES: dict[str, tuple[str, ...]] = {
    "node": ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock",
             "bun.lockb", "npm-shrinkwrap.json"),
    "python": ("uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock",
               "requirements.txt", "requirements.lock"),
    "rust": ("Cargo.lock",),
    "go": ("go.sum",),
    "ruby": ("Gemfile.lock",),
    "php": ("composer.lock",),
    "dart": ("pubspec.lock",),
    "swift": ("Package.resolved", "Podfile.lock"),
}

# Tracked files that almost never belong in git: (label, glob, severity).
JUNK_PATTERNS: tuple[tuple[str, str, str], ...] = (
    ("node_modules/", "node_modules", "must"),
    ("__pycache__/", "__pycache__", "must"),
    ("*.pyc", "*.pyc", "must"),
    (".venv/", ".venv", "must"),
    (".DS_Store", ".DS_Store", "should"),
    ("Thumbs.db", "Thumbs.db", "should"),
    (".pytest_cache/", ".pytest_cache", "should"),
    (".mypy_cache/", ".mypy_cache", "should"),
    (".ruff_cache/", ".ruff_cache", "should"),
    (".gradle/", ".gradle", "must"),
    ("xcuserdata/", "xcuserdata", "should"),
    ("DerivedData/", "DerivedData", "should"),
    (".dart_tool/", ".dart_tool", "must"),
    (".terraform/", ".terraform", "must"),
    ("*.egg-info/", "*.egg-info", "should"),
    ("*.log", "*.log", "should"),
    ("*.swp", "*.swp", "nice"),
    (".idea/", ".idea", "review"),
    ("*.class", "*.class", "should"),
    ("*.o", "*.o", "should"),
    (".coverage", ".coverage", "should"),
    ("htmlcov/", "htmlcov", "should"),
    (".next/", ".next", "must"),
    ("CLAUDE.local.md", "CLAUDE.local.md", "should"),
)
SECRET_PATTERNS: tuple[str, ...] = (
    ".env", ".env.*", "*.pem", "*.key", "id_rsa", "id_dsa", "id_ecdsa",
    "id_ed25519", "*.p12", "*.pfx", "*.jks", "*.keystore", "credentials.json",
    "*service-account*.json", "*.tfstate", "*.tfstate.*", ".pypirc",
    "*.mobileprovision", ".netrc", ".git-credentials",
)
SECRET_ALLOW = (".env.example", ".env.sample", ".env.template", ".env.dist",
                ".env.defaults", ".env.schema")


def match_component(path: str, glob: str) -> bool:
    """Whether any component of PATH matches GLOB."""
    return any(fnmatch.fnmatch(p, glob) for p in parts(path))


def find_junk(paths: list[str] | set[str]) -> dict[str, list[str]]:
    """Group PATHS by the junk pattern they match."""
    hits: dict[str, list[str]] = {}
    for path in sorted(paths):
        for label, glob, _sev in JUNK_PATTERNS:
            if match_component(path, glob):
                hits.setdefault(label, []).append(path)
                break
    return hits


def find_secrets(paths: list[str] | set[str]) -> list[str]:
    """Tracked paths that look like credentials or private keys."""
    result = []
    for path in sorted(paths):
        name = PurePosixPath(path).name
        if name in SECRET_ALLOW or name.endswith((".example", ".sample",
                                                  ".template")):
            continue
        if any(fnmatch.fnmatch(name, g) for g in SECRET_PATTERNS):
            result.append(path)
    return result


def parse_check_ignore(output: str) -> dict[str, tuple[str, str]]:
    """Parse `git check-ignore -v -n` output → path: (source, pattern).

    Paths that are not ignored (no match, or matched by a negation) map to
    ('', '').
    """
    result: dict[str, tuple[str, str]] = {}
    for line in output.splitlines():
        if "\t" not in line:
            continue
        meta, path = line.split("\t", 1)
        if meta == "::":
            result[path] = ("", "")
            continue
        source, _, rest = meta.partition(":")
        _lineno, _, pattern = rest.partition(":")
        if pattern.startswith("!"):
            result[path] = ("", "")
        else:
            result[path] = (source, pattern)
    return result


def check_ignored(facts: RepoFacts, paths: list[str]) -> dict[str, tuple[str,
                                                                        str]]:
    """Which PATHS the repo's own ignore files ignore.

    The user's global excludes file is disabled, and matches that come only
    from .git/info/exclude are treated as not ignored: teammates do not get
    either of them.
    """
    if not facts.is_git or not paths:
        return {}
    try:
        proc = subprocess.run(
            ["git", "-c", f"core.excludesFile={os.devnull}", "check-ignore",
             "--no-index", "-v", "-n", "--stdin"],
            cwd=facts.root, input="\n".join(paths) + "\n", capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    parsed = parse_check_ignore(proc.stdout)
    for path, (source, pattern) in list(parsed.items()):
        if source and "info/exclude" in source.replace("\\", "/"):
            parsed[path] = ("", "")
    return parsed


GENERATED_MARKER = re.compile(
    rb"auto-?generated|do not edit|generated by|code generated .* do not edit",
    re.IGNORECASE)
GENERATED_SCAN_LIMIT = 4000
ALL_SOURCE_SUFFIXES = tuple(sorted({s for v in SOURCE_SUFFIXES.values()
                                    for s in v} | {".h", ".hpp", ".hh"}))


def is_generated_text(head: bytes) -> bool:
    """Whether a file's first bytes carry a generated-code marker."""
    return GENERATED_MARKER.search(head) is not None


def find_generated(facts: RepoFacts) -> list[str]:
    """Tracked source files whose header marks them as generated."""
    result = []
    candidates = [p for p in sorted(facts.tracked or facts.files)
                  if p.endswith(ALL_SOURCE_SUFFIXES) and not is_skipped(p)
                  and not is_vendored(p)][:GENERATED_SCAN_LIMIT]
    for path in candidates:
        try:
            with open(facts.root / path, "rb") as f:
                head = f.read(600)
        except OSError:
            continue
        if is_generated_text(head):
            result.append(path)
    return result


# ---------------------------------------------------------------------------
# Docs: README, agent instructions, stale references
# ---------------------------------------------------------------------------

README_NAMES = ("README.md", "README.rst", "README.txt", "README",
                "readme.md", "Readme.md", "README.adoc")
README_TOPICS: dict[str, tuple[str, ...]] = {
    "setup/install": ("install", "setup", "getting started", "quick start",
                      "quickstart", "prerequisite", "requirement", "安装",
                      "快速开始", "环境", "依赖"),
    "usage": ("usage", "example", "how to use", "run ", "使用", "用法",
              "运行"),
    "testing": ("test", "测试"),
    "development": ("develop", "contribut", "lint", "开发", "贡献", "规范"),
}
AGENT_FILES = ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md",
               ".github/copilot-instructions.md", ".cursorrules",
               ".windsurfrules", "CLAUDE.local.md")
KNOWN_EXT = (".py", ".md", ".json", ".toml", ".yaml", ".yml", ".sh", ".js",
             ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java",
             ".kt", ".kts", ".swift", ".dart", ".rb", ".php", ".cs", ".txt",
             ".cfg", ".ini", ".lock", ".xml", ".gradle", ".html", ".css",
             ".sql", ".ps1", ".env", ".tf", ".proto", ".vue", ".svelte")


def readme_topics(text: str) -> tuple[list[str], list[str]]:
    """(covered topics, missing topics) judged by keywords in headings+body."""
    lower = text.lower()
    covered, missing = [], []
    for topic, words in README_TOPICS.items():
        (covered if any(w in lower for w in words) else missing).append(topic)
    return covered, missing


def code_spans(markdown: str) -> list[str]:
    """Inline code spans and fenced block bodies of a Markdown text."""
    spans: list[str] = []
    fence = re.compile(r"^(```|~~~)[^\n]*\n(.*?)^\1\s*$", re.M | re.S)
    for m in fence.finditer(markdown):
        spans.append(m.group(2))
    stripped = fence.sub("", markdown)
    spans += re.findall(r"`([^`\n]+)`", stripped)
    return spans


def looks_like_path(token: str) -> bool:
    """Heuristic: a repo-relative path worth checking for existence."""
    t = token.strip().rstrip(".,;:")
    if not t or len(t) > 150 or " " in t:
        return False
    if t.startswith(("http:", "https:", "~", "/", "$", "-", "@", "#", "<",
                     "*", "git@", "../", "C:", "%")):
        return False
    if any(c in t for c in "<>*{}()|=,;'\"[]!?&^`\\"):
        return False
    if re.fullmatch(r"\.[\w-]+\.\w+", t):  # a suffix such as `.en.md`
        return False
    if "/" in t:
        last = t.rstrip("/").split("/")[-1]
        return t.endswith("/") or last.endswith(KNOWN_EXT) or "." in last
    return t.endswith(KNOWN_EXT) and t.count(".") >= 1


def extract_doc_refs(markdown: str) -> dict[str, list[str]]:
    """Paths, markdown links, npm scripts and make targets a doc mentions."""
    refs: dict[str, list[str]] = {"paths": [], "links": [], "npm": [],
                                  "make": []}
    for span in code_spans(markdown):
        if "\n" not in span and looks_like_path(span):
            refs["paths"].append(re.sub(r":\d+(-\d+)?$", "", span.strip()))
        for m in re.finditer(r"\b(?:npm|pnpm|yarn|bun)\s+run\s+([\w:@./\-]+)",
                             span):
            refs["npm"].append(m.group(1))
        for m in re.finditer(r"(?:^|[\s;&|(])make\s+([A-Za-z][\w.\-]*)",
                             span):
            refs["make"].append(m.group(1))
    no_code = re.sub(r"```.*?```", "", markdown, flags=re.S)
    for m in re.finditer(r"\]\(([^)\s]+)\)", no_code):
        target = m.group(1).split("#")[0]
        if target and not re.match(r"^[a-z][a-z0-9+.\-]*:", target, re.I):
            refs["links"].append(target)
    for key in refs:
        refs[key] = sorted(set(refs[key]))
    return refs


def submodule_dirs(facts: RepoFacts) -> list[str]:
    """Checked-out git submodules (tracked dirs: gitlinks)."""
    return [p for p in facts.tracked if (facts.root / p).is_dir()
            and not (facts.root / p).is_symlink()]


def in_submodule(sub: Path, rel: str, cap: int = 20000) -> bool:
    """Whether REL exists in submodule SUB, as a path or a bare name."""
    if (sub / rel).exists():
        return True
    if "/" in rel:
        return False
    seen = 0
    for _dirpath, dirnames, filenames in os.walk(sub):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if rel in filenames or rel in dirnames:
            return True
        seen += len(filenames)
        if seen > cap:
            return False
    return False


def stale_refs(facts: RepoFacts, doc: str) -> list[str]:
    """References in DOC to paths, scripts or targets that do not exist."""
    refs = extract_doc_refs(facts.read(doc))
    doc_dir = parent_dir(doc)
    file_set = set(facts.files)
    dir_set = {parent_dir(p) for p in facts.files}
    all_dirs: set[str] = set()
    for d in dir_set:
        p = PurePosixPath(d)
        all_dirs.update(x.as_posix() for x in [p, *p.parents])

    def exists(rel: str) -> bool:
        rel = rel.rstrip("/")
        for cand in (rel, join(doc_dir, rel)):
            norm = os.path.normpath(cand).replace("\\", "/")
            if norm in file_set or norm in all_dirs or facts.exists(norm):
                return True
        # a nested reference, e.g. `scripts/run.py` inside some skill dir
        if any(p.endswith("/" + rel) for p in file_set) or any(
                d.endswith("/" + rel) for d in all_dirs):
            return True
        # git does not list files inside submodules; look on disk
        return any(in_submodule(facts.root / sub, rel) for sub in submodules)

    submodules = submodule_dirs(facts)

    missing = [f"path `{p}`" for p in refs["paths"] if not exists(p)]
    missing += [f"link ({p})" for p in refs["links"]
                if not p.startswith("..") and not exists(p)]
    scripts = package_json(facts, ".").get("scripts") or {}
    if refs["npm"] and isinstance(scripts, dict):
        missing += [f"npm script `{s}`" for s in refs["npm"]
                    if s not in scripts]
    mk = facts.first_existing(["Makefile", "makefile", "GNUmakefile"])
    if mk and refs["make"]:
        targets = makefile_targets(facts.read(mk))
        missing += [f"make target `{t}`" for t in refs["make"]
                    if t not in targets]
    return missing


def classify_agent_docs(root: Path) -> dict[str, str]:
    """How AGENTS.md and CLAUDE.md relate.

    Returns {"relation": ..., "detail": ...}; relation is one of
    none, agents-only, claude-only, claude-links-agents, agents-links-claude,
    claude-imports-agents, identical, divergent.
    """
    agents = root / "AGENTS.md"
    claude = root / "CLAUDE.md"
    if not claude.exists() and (root / ".claude" / "CLAUDE.md").exists():
        claude = root / ".claude" / "CLAUDE.md"
    has_a, has_c = agents.exists(), claude.exists()
    if not has_a and not has_c:
        return {"relation": "none", "detail": ""}
    if has_a and not has_c:
        return {"relation": "agents-only", "detail": ""}
    if has_c and not has_a:
        return {"relation": "claude-only", "detail": ""}
    if claude.is_symlink() and claude.resolve() == agents.resolve():
        return {"relation": "claude-links-agents", "detail": ""}
    if agents.is_symlink() and agents.resolve() == claude.resolve():
        return {"relation": "agents-links-claude", "detail": ""}
    c_text = claude.read_text(encoding="utf-8", errors="replace")
    a_text = agents.read_text(encoding="utf-8", errors="replace")
    if re.search(r"^\s*@(\./)?AGENTS\.md\b", c_text, re.M):
        return {"relation": "claude-imports-agents", "detail": ""}
    if c_text.strip() == a_text.strip():
        return {"relation": "identical", "detail": "two copies of one text"}
    return {"relation": "divergent",
            "detail": f"AGENTS.md {len(a_text.splitlines())} lines, "
                      f"CLAUDE.md {len(c_text.splitlines())} lines"}


# ---------------------------------------------------------------------------
# Git hooks
# ---------------------------------------------------------------------------

FRAMEWORK_MARKERS = {
    "husky": ("husky",),
    "lefthook": ("lefthook",),
    "pre-commit": ("pre-commit.com", "generated by pre-commit",
                   "from pre_commit"),
    "simple-git-hooks": ("simple-git-hooks",),
    "overcommit": ("overcommit",),
}


@dataclass
class InstalledHook:
    """A hook file in the active hooks directory."""

    name: str
    kind: str  # linked | dangling | external-link | framework | local
    target: str = ""
    framework: str = ""


def classify_installed_hook(path: Path, repo_root: Path) -> InstalledHook:
    """Classify one hook in the active hooks dir by what it is."""
    name = path.name
    if path.is_symlink():
        raw = os.readlink(path)
        target = (path.parent / raw).resolve()
        if not target.exists():
            return InstalledHook(name, "dangling", raw)
        try:
            rel = target.relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            return InstalledHook(name, "external-link", str(target))
        return InstalledHook(name, "linked", rel)
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        head = ""
    lower = head.lower()
    for framework, markers in FRAMEWORK_MARKERS.items():
        if any(m in lower for m in markers):
            return InstalledHook(name, "framework", framework=framework)
    return InstalledHook(name, "local")


def hook_body_lines(text: str) -> int:
    """Non-blank, non-comment lines in a hook script."""
    return sum(1 for line in text.splitlines()
               if line.strip() and not line.strip().startswith("#"))


def hook_script_refs(text: str) -> list[str]:
    """Repo-relative scripts a hook calls, e.g. scripts/lint.sh.

    Comment lines are skipped: templates name example scripts there.
    """
    text = "\n".join(line for line in text.splitlines()
                     if not line.lstrip().startswith("#"))
    found = re.findall(
        r"(?:^|[\s\"'=(])(?:\./)?((?:scripts|tools|bin|ci|hack|dev)/"
        r"[\w./\-]+\.(?:sh|py|js|mjs|ts|rb|ps1|bash))", text, re.M)
    return sorted(set(found))


def active_hooks_dir(facts: RepoFacts) -> tuple[Path | None, str]:
    """(active hooks dir, core.hooksPath value or '')."""
    if not facts.is_git:
        return None, ""
    hooks_path = git(facts.root, "config", "--get", "core.hooksPath").strip()
    if hooks_path:
        p = Path(os.path.expanduser(hooks_path))
        return (p if p.is_absolute() else facts.root / p), hooks_path
    common = git(facts.root, "rev-parse", "--git-common-dir").strip()
    if not common:
        return None, ""
    common_path = Path(common)
    if not common_path.is_absolute():
        common_path = facts.root / common_path
    return common_path / "hooks", ""


def detect_hook_frameworks(facts: RepoFacts) -> list[str]:
    frameworks = []
    if any(p.startswith(".husky/") for p in facts.files):
        frameworks.append("husky")
    if facts.first_existing(["lefthook.yml", ".lefthook.yml", "lefthook.yaml",
                             ".lefthook.yaml", "lefthook.toml"]):
        frameworks.append("lefthook")
    if facts.exists(".pre-commit-config.yaml"):
        frameworks.append("pre-commit")
    pkg = package_json(facts, ".")
    if "simple-git-hooks" in pkg or "simple-git-hooks" in node_deps(pkg):
        frameworks.append("simple-git-hooks")
    if facts.exists(".overcommit.yml"):
        frameworks.append("overcommit")
    return frameworks


def find_hook_installer(facts: RepoFacts, hook_dirs: list[str]) -> list[str]:
    """Repo files that appear to install the in-repo hooks."""
    result = []
    candidates = [p for p in facts.files if parent_dir(p) in
                  ("scripts", "tools", "bin", ".", "dev", "hack")
                  and p.endswith((".sh", ".py", ".ps1", ".bash", ".js",
                                  ".mjs"))]
    candidates += [p for p in TASK_FILES if facts.listed(p)]
    for path in candidates:
        text = facts.read(path, 200_000)
        if not text:
            continue
        mentions_dir = any(d in text for d in hook_dirs) if hook_dirs else True
        installs = ("hooksPath" in text or "git/hooks" in text
                    or "--git-path hooks" in text or "git-common-dir" in text)
        if installs and mentions_dir:
            result.append(path)
    return sorted(set(result))


# ---------------------------------------------------------------------------
# Toolchain end-of-life data (dates as published by the projects)
# ---------------------------------------------------------------------------

PYTHON_EOL = {(3, 7): "2023-06-27", (3, 8): "2024-10-07", (3, 9): "2025-10-31",
              (3, 10): "2026-10-31", (3, 11): "2027-10-31",
              (3, 12): "2028-10-31", (3, 13): "2029-10-31",
              (3, 14): "2030-10-31"}
NODE_EOL = {14: "2023-04-30", 16: "2023-09-11", 17: "2022-06-01",
            18: "2025-04-30", 19: "2023-06-01", 20: "2026-04-30",
            21: "2024-06-01", 22: "2027-04-30", 23: "2025-06-01",
            24: "2028-04-30", 25: "2026-06-01", 26: "2029-04-30"}
RUBY_EOL = {(2, 7): "2023-03-31", (3, 0): "2024-04-23", (3, 1): "2025-03-31",
            (3, 2): "2026-03-31", (3, 3): "2027-03-31", (3, 4): "2028-03-31"}


def min_python(spec: str) -> tuple[int, int] | None:
    """Lowest Python version a requires-python spec allows."""
    m = re.search(r">=?\s*(\d+)\.(\d+)", spec) or re.search(
        r"[~^=]=?\s*(\d+)\.(\d+)", spec)
    return (int(m.group(1)), int(m.group(2))) if m else None


def min_node(spec: str) -> int | None:
    """Lowest Node major an engines/.nvmrc spec allows ('lts/*' → None)."""
    nums = [int(n) for n in re.findall(r"(?<![\d.])v?(\d{1,2})(?=[.x\s|]|$)",
                                       spec)]
    return min(nums) if nums else None


def eol_status(version: object, table: dict, today: dt.date) -> str | None:
    """EOL date string when VERSION is past end of life on TODAY."""
    date = table.get(version)
    if date and dt.date.fromisoformat(date) <= today:
        return date
    return None


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


class Scanner:
    """Runs every check against one repository."""

    def __init__(self, facts: RepoFacts, today: dt.date | None = None):
        self.facts = facts
        self.today = today or dt.date.today()
        self.findings: list[Finding] = []
        self.ecosystems = detect_ecosystems(facts.files)
        self.platforms = detect_platforms(facts)
        self.automation = automation_text(facts)
        self.precommit = facts.read(".pre-commit-config.yaml")
        self.hooks: dict = {}

    def add(self, fid: str, area: str, status: str, severity: str,
            title: str, detail: str = "", evidence: list[str] | None = None,
            scope: str = ".", fix: str = "") -> None:
        """Record a finding: DETAIL says why, FIX the action that closes it."""
        items = list(evidence or [])
        if len(items) > MAX_EVIDENCE_JSON:
            extra = len(items) - MAX_EVIDENCE_JSON
            items = items[:MAX_EVIDENCE_JSON] + [f"… {extra} more not listed"]
        self.findings.append(Finding(fid, area, status, severity, title,
                                     detail, items, scope, fix))

    def run(self) -> list[Finding]:
        self.check_git()
        self.check_readme()
        self.check_agent_docs()
        self.check_stale_refs()
        self.check_gitignore()
        self.check_quality()
        self.check_task_runner()
        self.check_hooks()
        self.check_ci()
        self.check_toolchain()
        self.check_legacy()
        self.check_generated()
        self.check_editor()
        self.check_security()
        self.check_community()
        return self.findings

    # -- git ---------------------------------------------------------------

    def check_git(self) -> None:
        if not self.facts.is_git:
            self.add("git.repo", "git", "missing", "must",
                     "Not a git repository",
                     "Most checks (ignore rules, hooks) need git",
                     fix="ask the user, then git init")

    # -- docs --------------------------------------------------------------

    def check_readme(self) -> None:
        name = self.facts.first_existing(list(README_NAMES))
        if not name:
            self.add("docs.readme", "docs", "missing", "must", "No README",
                     fix="write README.md: what it is, prerequisites, setup, "
                     "run, test, development workflow")
            return
        text = self.facts.read(name)
        lines = len(text.splitlines())
        headings = len(re.findall(r"^#{1,6}\s", text, re.M))
        covered, missing = readme_topics(text)
        if lines < 15 or len(missing) >= 2:
            self.add("docs.readme", "docs", "issue", "should",
                     f"{name} is thin ({lines} lines, {headings} headings)",
                     "Missing topics: " + (", ".join(missing) or "-"),
                     [name], fix="add the missing topics, with commands "
                     "that work for this stack")
        else:
            self.add("docs.readme", "docs", "ok", "must",
                     f"{name} ({lines} lines; covers {', '.join(covered)})",
                     "Missing topics: " + ", ".join(missing) if missing else "",
                     [name])

    def check_agent_docs(self) -> None:
        rel = classify_agent_docs(self.facts.root)
        relation = rel["relation"]
        present = [f for f in AGENT_FILES if self.facts.exists(f)]
        if relation == "none":
            self.add("agents.instructions", "agents", "missing", "must",
                     "No AGENTS.md / CLAUDE.md",
                     "Agents start every session without project context",
                     present, fix="write AGENTS.md from the AGENTS-MD.md "
                     "template; CLAUDE.md = `@AGENTS.md` or a symlink")
        elif relation == "agents-only":
            self.add("agents.instructions", "agents", "issue", "should",
                     "AGENTS.md without CLAUDE.md",
                     "Claude Code reads CLAUDE.md, not AGENTS.md",
                     present, fix="ln -s AGENTS.md CLAUDE.md, or a CLAUDE.md "
                     "whose first line is @AGENTS.md")
        elif relation == "claude-only":
            self.add("agents.instructions", "agents", "issue", "should",
                     "CLAUDE.md without AGENTS.md",
                     "Other agents (Codex, Cursor, Copilot, Gemini…) read "
                     "AGENTS.md", present,
                     fix="move the shared content to AGENTS.md; CLAUDE.md "
                     "becomes `@AGENTS.md` plus Claude-only notes, or a "
                     "symlink")
        elif relation in ("identical", "divergent"):
            self.add("agents.instructions", "agents", "issue", "should",
                     f"AGENTS.md and CLAUDE.md are separate files ({relation})",
                     rel["detail"] + "; two copies drift", present,
                     fix="merge into AGENTS.md; keep only Claude-only notes "
                     "in CLAUDE.md under `@AGENTS.md`")
        else:
            self.add("agents.instructions", "agents", "ok", "must",
                     f"Agent instructions present ({relation})", "", present)
        for name in ("AGENTS.md", "CLAUDE.md"):
            path = self.facts.root / name
            if not path.exists() or path.is_symlink():
                continue
            lines = len(self.facts.read(name).splitlines())
            if lines < 15 and relation not in ("claude-imports-agents",):
                self.add(f"agents.size.{name}", "agents", "issue", "should",
                         f"{name} is very short ({lines} lines)",
                         "", [name], fix="add the commands, layout and "
                         "conventions (AGENTS-MD.md template)")
            elif lines > 500:
                self.add(f"agents.size.{name}", "agents", "review", "nice",
                         f"{name} is long ({lines} lines)",
                         "Loaded into every session", [name],
                         fix="move detail into linked docs, and rules a "
                         "script can verify into checks")
        if self.facts.exists(".cursorrules"):
            self.add("agents.cursorrules", "agents", "outdated", "nice",
                     ".cursorrules is the legacy Cursor format",
                     "Cursor reads AGENTS.md and .cursor/rules/",
                     [".cursorrules"], fix="fold it into AGENTS.md "
                     "(Cursor-only rules into .cursor/rules/)")
        if "CLAUDE.local.md" in self.facts.tracked:
            self.add("agents.local-tracked", "agents", "issue", "should",
                     "CLAUDE.local.md is committed",
                     "It holds personal notes", ["CLAUDE.local.md"],
                     fix="ask first, then git rm --cached CLAUDE.local.md "
                     "and ignore it")

    def check_stale_refs(self) -> None:
        docs = [self.facts.first_existing(list(README_NAMES)), "AGENTS.md",
                "CLAUDE.md", "CONTRIBUTING.md", ".github/copilot-instructions.md"]
        seen: set[Path] = set()
        for doc in docs:
            if not doc or not self.facts.exists(doc):
                continue
            real = (self.facts.root / doc).resolve()
            if real in seen:
                continue
            seen.add(real)
            missing = stale_refs(self.facts, doc)
            if missing:
                self.add(f"docs.stale-refs.{doc}", "docs", "review", "should",
                         f"{doc} mentions {len(missing)} thing(s) not in the "
                         "repo", "Fine as they are: paths in other repos or "
                         "workspaces the doc describes, files created at "
                         "runtime, example names", missing,
                         fix="check each; fix or remove only the stale ones")

    # -- .gitignore --------------------------------------------------------

    def check_gitignore(self) -> None:
        facts = self.facts
        if not facts.exists(".gitignore"):
            self.add("gitignore.exists", "gitignore", "missing", "must",
                     "No root .gitignore",
                     fix="create it from the TOOLCHAINS.md essentials for "
                     "the detected stacks")
        if not facts.is_git:
            return
        samples: list[tuple[str, str, str, str]] = [
            (label, sample, sev, ".") for label, sample, sev in COMMON_IGNORES]
        for eco in self.ecosystems:
            for base in eco.dirs[:5]:
                for label, sample, sev in ECO_IGNORES.get(eco.id, ()):
                    samples.append((label, join(base, sample), sev, base))
        for plat in self.platforms:
            samples += [(label, sample, sev, ".") for label, sample, sev
                        in PLATFORM_IGNORES.get(plat, ())]
        result = check_ignored(facts, [s[1] for s in samples])
        missing: dict[str, list[str]] = {"must": [], "should": [], "nice": []}
        for label, sample, sev, scope in samples:
            if sample in result and not result[sample][0]:
                text = label if scope == "." else f"{label} (in {scope}/)"
                if text not in missing[sev]:
                    missing[sev].append(text)
        for sev in SEVERITIES:
            if missing[sev]:
                self.add(f"gitignore.patterns.{sev}", "gitignore", "missing",
                         sev, f"Not ignored ({sev}): "
                         + ", ".join(missing[sev][:12]),
                         fix="add these patterns to .gitignore")
        if not any(missing.values()) and facts.exists(".gitignore"):
            self.add("gitignore.patterns", "gitignore", "ok", "must",
                     "Ignore rules cover the expected patterns")

        # lockfiles must not be ignored
        lock_samples = [join(b, lf) for e in self.ecosystems
                        for b in e.dirs[:5] for lf in LOCKFILES.get(e.id, ())
                        if lf != "requirements.txt"]
        ignored_locks = [p for p, (src, _pat) in check_ignored(
            facts, lock_samples).items() if src and (facts.exists(p) or
                                                     p.endswith(("go.sum",)))]
        if ignored_locks:
            self.add("gitignore.lockfiles", "gitignore", "review", "should",
                     "Lockfiles are ignored",
                     "Apps should commit lockfiles for reproducible installs "
                     "(libraries sometimes skip Cargo.lock/pubspec.lock)",
                     ignored_locks, fix="app: stop ignoring and commit them; "
                     "library: ask")

        ignored_tracked = split_z(git(facts.root, "ls-files", "-z", "-ci",
                                      "--exclude-standard"))
        if ignored_tracked:
            self.add("gitignore.tracked-ignored", "gitignore", "issue",
                     "should", f"{len(ignored_tracked)} tracked file(s) match "
                     "ignore rules", "", ignored_tracked,
                     fix="ask first, then git rm --cached <paths> (keeps "
                     "the local copy)")

        junk = find_junk(facts.tracked)
        for label, paths in junk.items():
            sev = next(s for lab, _g, s in JUNK_PATTERNS if lab == label)
            status = "review" if sev == "review" else "issue"
            self.add(f"gitignore.tracked-junk.{label}", "gitignore", status,
                     "should" if sev == "review" else sev,
                     f"Tracked {label}: {len(paths)} file(s)", "", paths,
                     fix="ask first, then git rm -r --cached <paths> and "
                     "ignore the pattern")

        secrets = find_secrets(facts.tracked)
        if secrets:
            self.add("gitignore.tracked-secrets", "security", "issue", "must",
                     "Credential-like files are committed",
                     "History still holds them", secrets,
                     fix="ask first, then untrack and ignore them; tell the "
                     "user to rotate anything real (mention git filter-repo, "
                     "do not run it)")

        loose = find_junk(facts.untracked)
        if loose:
            examples = [f"{k}: {v[0]}" for k, v in loose.items()][:8]
            self.add("gitignore.untracked-junk", "gitignore", "missing",
                     "should", "Junk in the working tree is not ignored",
                     "These would be committed by `git add .`", examples,
                     fix="add ignore patterns for them")

        big = []
        attrs = facts.read(".gitattributes")
        for path in facts.tracked:
            try:
                size = (facts.root / path).stat().st_size
            except OSError:
                continue
            if size > 5 * 1024 * 1024:
                big.append(f"{path} ({size // (1024 * 1024)} MB)")
        if big and "filter=lfs" not in attrs:
            self.add("gitignore.large-files", "gitignore", "review", "nice",
                     f"{len(big)} tracked file(s) over 5 MB without Git LFS",
                     "", big, fix="ask: Git LFS, an artifact store, or keep")

    # -- lint / format / types / tests ------------------------------------

    def check_quality(self) -> None:
        for eco in self.ecosystems:
            if any(ev.startswith("no manifest") for ev in eco.evidence):
                manifest = {"node": "package.json",
                            "python": "pyproject.toml"}[eco.id]
                self.add(f"deps.manifest.{eco.id}", "deps", "missing",
                         "should", f"{eco.id} code but no {manifest}",
                         "Without a manifest there is nowhere to declare "
                         "dev tools, scripts and the runtime version",
                         eco.evidence[:1], fix=f"add a {manifest}")
        for eco in self.ecosystems:
            if eco.id not in TOOLS:
                continue
            for base in eco.dirs[:8]:
                self.check_package_quality(eco.id, base)
        self.check_markup()

    def check_markup(self) -> None:
        """Markdown/YAML/JSON lint or format — only for doc-heavy repos."""
        facts = self.facts
        markup = [p for p in facts.files if not is_skipped(p)
                  and p.endswith((".md", ".yml", ".yaml"))]
        if len(markup) < MARKUP_MIN_FILES:
            return
        tools = [name for name, cfgs in MARKUP_TOOLS.items()
                 if facts.first_existing(list(cfgs))
                 or has_dep(self.automation + self.precommit,
                            name.split()[0])]
        if any("prettier" in node_deps(package_json(facts, d))
               for e in self.ecosystems if e.id == "node" for d in e.dirs):
            tools.append("prettier")
        if tools:
            self.add("quality.markup.format", "quality", "ok", "nice",
                     f"Markdown/YAML via {', '.join(sorted(set(tools)))}")
        else:
            self.add("quality.markup.format", "quality", "missing", "nice",
                     f"{len(markup)} Markdown/YAML files, no linter or "
                     "formatter for them", "Optional; worth it in doc-heavy "
                     "repos", fix="markdownlint-cli2, yamllint or Prettier, "
                     "run from the check entry point")

    def check_package_quality(self, eco: str, base: str) -> None:
        tools = detect_tools(self.facts, eco, base, self.precommit,
                             android="android" in self.platforms)
        by_kind: dict[str, list[ToolSpec]] = {}
        for spec in tools:
            by_kind.setdefault(spec.kind, []).append(spec)
        kinds = ["lint", "format", "test"]
        if eco in TYPES_APPLY:
            kinds.insert(2, "types")
        if eco == "shell":
            kinds = ["lint", "format"]
        if eco == "node" and not self.is_typescript(base):
            kinds = [k for k in kinds if k != "types"]
        for kind in kinds:
            fid = f"quality.{eco}.{kind}" + ("" if base == "." else f"@{base}")
            specs = [s for s in by_kind.get(kind, []) if not s.replaced_by]
            legacy = [s for s in by_kind.get(kind, []) if s.replaced_by]
            if kind == "test":
                self.check_tests(eco, base, specs, fid)
                continue
            sev = SEVERITY_OVERRIDES.get((eco, kind), KIND_SEVERITY[kind])
            if not specs and not legacy:
                self.add(fid, "quality", "missing", sev,
                         f"{eco}: no {kind} tool configured", scope=base,
                         fix=quality_fix(eco, kind))
                continue
            if not specs and legacy:
                names = ", ".join(s.name for s in legacy)
                self.add(fid, "quality", "outdated", "should",
                         f"{eco}: {kind} via legacy {names}", scope=base,
                         fix=f"migrate to {legacy[0].replaced_by}, as its own "
                         "fix item")
                continue
            names = ", ".join(s.name for s in specs)
            wired = [s for s in specs if tool_is_wired(s, self.automation)]
            if wired:
                self.add(fid, "quality", "ok", sev, f"{eco}: {kind} via "
                         f"{names}", "Run by: hooks/CI/task scripts",
                         scope=base)
            else:
                builtin = all(s.builtin or s.name == "android-lint"
                          for s in specs)
                self.add(fid, "quality", "review", sev,
                         f"{eco}: {kind} {'available' if builtin else 'configured'}"
                         f" ({names}) but nothing runs it", scope=base,
                         fix=f"call it from the `{ENTRY_POINTS[kind]}` entry "
                         "point that hooks and CI run")
        if eco == "node" and self.is_typescript(base):
            self.check_ts_strict(base)

    def is_typescript(self, base: str) -> bool:
        if self.facts.exists(join(base, "tsconfig.json")):
            return True
        return "typescript" in node_deps(package_json(self.facts, base))

    def check_ts_strict(self, base: str) -> None:
        text = self.facts.read(join(base, "tsconfig.json"))
        if text and not re.search(r'"strict"\s*:\s*true', text):
            extends = re.search(r'"extends"\s*:', text)
            self.add("quality.node.ts-strict" + ("" if base == "." else
                                                 f"@{base}"),
                     "quality", "review", "should",
                     "tsconfig.json does not set \"strict\": true"
                     + (" (check the extended config)" if extends else ""),
                     scope=base, fix='set "strict": true; expect type errors '
                     "to fix or baseline")

    def check_tests(self, eco: str, base: str, runners: list[ToolSpec],
                    fid: str) -> None:
        tests = test_files(self.facts.files, eco, base)
        if eco == "rust" and not tests:
            tests = [p for p in source_files(self.facts.files, eco, base)[:300]
                     if "#[test]" in self.facts.read(p)]
        sources = source_files(self.facts.files, eco, base)
        if eco == "node":
            scripts = package_json(self.facts, base).get("scripts") or {}
            test_script = str(scripts.get("test", "")) if isinstance(
                scripts, dict) else ""
            if "no test specified" in test_script:
                test_script = ""
        else:
            test_script = ""
        if not tests:
            sev = "nice" if eco in ("shell", "terraform") else "must"
            self.add(fid, "tests", "missing", sev,
                     f"{eco}: no test files found ({len(sources)} source "
                     "files)", scope=base, fix=quality_fix(eco, "test"))
            return
        ratio = f"{len(tests)} test files / {len(sources)} source files"
        runner_names = ", ".join(r.name for r in runners) or "none detected"
        wired = any(tool_is_wired(r, self.automation) for r in runners) or (
            bool(test_script) and has_dep(self.automation, "test")) or (
            self.test_entry_is_called())
        if eco == "node" and not test_script:
            self.add(fid, "tests", "issue", "should",
                     f"{eco}: tests exist but package.json has no test script",
                     ratio, scope=base,
                     fix='add a "test" script and call it from pre-push and CI')
        elif not wired:
            self.add(fid, "tests", "review", "should",
                     f"{eco}: tests exist ({runner_names}) but no hook or CI "
                     "runs them", ratio, scope=base,
                     fix="call the `test` entry point from pre-push and CI")
        else:
            via = ", ".join(r.name for r in runners) or "a repo test entry point"
            self.add(fid, "tests", "ok", "must",
                     f"{eco}: tests via {via}", ratio, scope=base)

    def test_entry_is_called(self) -> bool:
        """Whether a test entry point (`test-host`, `test`, …) is invoked.

        A name seen at least twice in hooks, CI and task files means it is
        defined and also called: by a hook, a CI job, or another target such
        as `check: lint test-host`.
        """
        names = {n for entries in self.task_entries().values()
                 for n in entries if re.search(r"test", n, re.I)}
        return any(test_entry_calls(self.automation, n) >= 2 for n in names)

    # -- task runner -------------------------------------------------------

    def task_entries(self) -> dict[str, list[str]]:
        """Named entry points (lint/test/format/check...) per task source."""
        facts = self.facts
        entries: dict[str, list[str]] = {}
        scripts = package_json(facts, ".").get("scripts") or {}
        if isinstance(scripts, dict) and scripts:
            entries["package.json"] = sorted(scripts)
        mk = facts.first_existing(["Makefile", "makefile", "GNUmakefile"])
        if mk:
            entries[mk] = sorted(makefile_targets(facts.read(mk)))
        jf = facts.first_existing(["justfile", "Justfile", ".justfile"])
        if jf:
            entries[jf] = sorted(justfile_recipes(facts.read(jf)))
        tf = facts.first_existing(["Taskfile.yml", "Taskfile.yaml"])
        if tf:
            entries[tf] = sorted(set(re.findall(r"^  ([\w:\-]+):\s*$",
                                                facts.read(tf), re.M)))
        script_names = [PurePosixPath(p).stem for p in facts.files
                        if parent_dir(p) in ("scripts", "tools", "bin")]
        if script_names:
            entries["scripts/"] = sorted(set(script_names))
        return entries

    def check_task_runner(self) -> None:
        entries = self.task_entries()
        flat = {n.lower() for names in entries.values() for n in names}
        has_lint = any(re.search(r"(lint|check|analy[sz]e|static|style)", n)
                       for n in flat)
        has_test = any(re.search(r"test", n) for n in flat)
        evidence = [f"{src}: {', '.join(names[:12])}"
                    for src, names in entries.items()]
        if has_lint and has_test:
            self.add("tasks.entrypoints", "tasks", "ok", "should",
                     "Lint and test entry points exist", "", evidence)
        else:
            gaps = [k for k, ok in (("lint", has_lint), ("test", has_test))
                    if not ok]
            self.add("tasks.entrypoints", "tasks", "missing", "should",
                     f"No single repo entry point for: {', '.join(gaps)}",
                     "Hooks, CI and humans should all call the same repo "
                     "command", evidence,
                     fix=f"add {', '.join(gaps)} to the existing task runner, "
                     "or as steps of scripts/check.sh (CHECK-OUTPUT.md)")

    # -- hooks -------------------------------------------------------------

    def check_hooks(self) -> None:
        facts = self.facts
        repo_hooks = hook_files_in_repo(facts)
        frameworks = detect_hook_frameworks(facts)
        hooks_dir, hooks_path = active_hooks_dir(facts)
        installed: list[InstalledHook] = []
        hooks_dir_in_repo = bool(hooks_path) and hooks_dir is not None and (
            hooks_dir.resolve() == facts.root.resolve()
            or facts.root.resolve() in hooks_dir.resolve().parents)
        if hooks_dir and hooks_dir.is_dir() and not hooks_dir_in_repo:
            for entry in sorted(hooks_dir.iterdir()):
                if entry.name in HOOK_NAMES and (entry.is_file()
                                                 or entry.is_symlink()):
                    installed.append(classify_installed_hook(entry,
                                                             facts.root))
        managed_dirs = [d for d in repo_hooks if d != ".husky"]
        installers = find_hook_installer(facts, managed_dirs)
        self.hooks = {
            "repo_dirs": repo_hooks, "frameworks": frameworks,
            "core_hooks_path": hooks_path,
            "active_dir": str(hooks_dir) if hooks_dir else "",
            "installed": [asdict(h) for h in installed],
            "installers": installers,
        }
        if not facts.is_git:
            return
        all_repo_hooks = [p for d in repo_hooks.values() for p in d]
        repo_hook_names = {PurePosixPath(p).name for p in all_repo_hooks}

        if not all_repo_hooks and not frameworks:
            self.add("hooks.in-repo", "hooks", "missing", "must",
                     "No git hooks managed in the repo",
                     "", [f"{h.name} ({h.kind})" for h in installed],
                     fix="commit hooks in .githooks/ from assets/githooks and "
                     "link them with scripts/install-git-hooks.sh (HOOKS.md)")
        else:
            src = ", ".join(list(repo_hooks) + frameworks)
            self.add("hooks.in-repo", "hooks", "ok", "must",
                     f"Hooks managed in repo: {src}", "", all_repo_hooks)

        for name, sev in (("pre-commit", "must"), ("pre-push", "should")):
            fw_has = self.framework_has_hook(frameworks, name)
            if all_repo_hooks or frameworks:
                if name not in repo_hook_names and not fw_has:
                    self.add(f"hooks.{name}", "hooks", "missing", sev,
                             f"No {name} hook in the repo",
                             fix=f"add {name} from the assets/githooks "
                             "template, calling the repo entry points")

        # local install state
        hooks_path_in_repo = hooks_dir_in_repo
        if hooks_path:
            self.add("hooks.mechanism", "hooks", "info", "nice",
                     f"core.hooksPath = {hooks_path}",
                     "Hooks run straight from that directory; symlinks in "
                     ".git/hooks are not used while it is set")
        linked_targets = {h.target for h in installed if h.kind == "linked"}
        for path in all_repo_hooks:
            if PurePosixPath(path).parent.as_posix() == ".husky":
                continue
            if not hooks_path_in_repo and path not in linked_targets:
                self.add(f"hooks.not-installed.{PurePosixPath(path).name}",
                         "hooks", "issue", "must",
                         f"{path} is not installed locally", "", [path],
                         fix="run the repo's hook installer")
            mode = git(facts.root, "ls-files", "-s", "--", path).split(" ")[0]
            if mode and mode != "100755":
                self.add(f"hooks.not-executable.{PurePosixPath(path).name}",
                         "hooks", "issue", "must",
                         f"{path} is not executable in git (mode {mode})",
                         "", [path],
                         fix=f"git update-index --chmod=+x {path}")
            text = facts.read(path)
            body = hook_body_lines(text)
            if body > 40:
                self.add(f"hooks.thick.{PurePosixPath(path).name}", "hooks",
                         "review", "should",
                         f"{path} has {body} lines of logic", "", [path],
                         fix="move the logic into a repo script the hook "
                         "calls")
            for ref in hook_script_refs(text):
                if not facts.exists(ref):
                    self.add(f"hooks.broken-ref.{PurePosixPath(path).name}",
                             "hooks", "issue", "must",
                             f"{path} calls {ref}, which does not exist",
                             "", [path],
                             fix=f"fix the path or add {ref}")
        if managed_dirs and not installers and not hooks_path_in_repo:
            self.add("hooks.installer", "hooks", "missing", "should",
                     "No hook installer script found",
                     fix="add scripts/install-git-hooks.sh from assets/"
                     "githooks and run it from setup / npm prepare")
        for hook in installed:
            if hook.kind == "dangling":
                self.add(f"hooks.dangling.{hook.name}", "hooks", "issue",
                         "should", f"Installed {hook.name} is a broken "
                         f"symlink → {hook.target}",
                         fix="rerun the hook installer")
            elif hook.kind == "local" and not hooks_path:
                self.add(f"hooks.local.{hook.name}", "hooks", "review",
                         "nice", f"Local-only {hook.name} hook (not from the "
                         "repo)", "Personal hook or leftover",
                         fix="ask what it is: a team check moves into "
                         f".githooks/; a personal one stays as {hook.name}"
                         ".local")

    def framework_has_hook(self, frameworks: list[str], name: str) -> bool:
        facts = self.facts
        if "husky" in frameworks and facts.exists(f".husky/{name}"):
            return True
        if "pre-commit" in frameworks:
            if name == "pre-commit":
                return True
            return name in self.precommit
        if "lefthook" in frameworks:
            cfg = facts.first_existing(["lefthook.yml", ".lefthook.yml",
                                        "lefthook.yaml", ".lefthook.yaml"])
            return bool(cfg) and re.search(rf"^{name}:", facts.read(cfg),
                                           re.M) is not None
        if "simple-git-hooks" in frameworks:
            return f'"{name}"' in facts.read("package.json")
        return False

    # -- CI ----------------------------------------------------------------

    def check_ci(self) -> None:
        files = ci_files(self.facts)
        if not files:
            self.add("ci.config", "ci", "missing", "nice", "No CI config",
                     "Optional: some teams rely on hooks only",
                     fix="a CI job that runs the `check` entry point")
            return
        text = "\n".join(self.facts.read(p) for p in files)
        runs = [k for k in ("lint", "test") if re.search(k, text, re.I)]
        self.add("ci.config", "ci", "ok" if len(runs) == 2 else "review",
                 "nice", f"CI present ({len(files)} file(s)); runs: "
                 + (", ".join(runs) or "no lint/test step found"), "",
                 files[:6], fix="" if len(runs) == 2 else
                 "call the lint and test entry points from CI")

    # -- toolchain pins & lockfiles ---------------------------------------

    def check_toolchain(self) -> None:
        facts = self.facts
        for eco in self.ecosystems:
            if any(ev.startswith("no manifest") for ev in eco.evidence):
                continue  # deps.manifest already covers pins and lockfiles
            base = eco.dirs[0] if eco.dirs else "."
            if eco.id == "node":
                self.check_node_toolchain(base)
            elif eco.id == "python":
                self.check_python_toolchain(base)
            elif eco.id == "rust":
                pinned = facts.first_existing(["rust-toolchain.toml",
                                               "rust-toolchain"], base) or (
                    "rust-version" in facts.read(join(base, "Cargo.toml")))
                if not pinned:
                    self.add("toolchain.rust", "toolchain", "missing", "nice",
                              "No rust-toolchain.toml / rust-version",
                             scope=base, fix="add rust-toolchain.toml, or "
                             "rust-version in Cargo.toml")
            elif eco.id == "jvm":
                if not facts.first_existing(["gradlew", "mvnw"], base):
                    self.add("toolchain.jvm", "toolchain", "missing", "should",
                              "No Gradle/Maven wrapper (gradlew / mvnw)",
                             scope=base, fix="gradle wrapper / mvn -N "
                             "wrapper:wrapper, and commit it")
            elif eco.id == "ruby":
                rv = facts.read(join(base, ".ruby-version")).strip()
                m = re.match(r"(?:ruby-)?(\d+)\.(\d+)", rv)
                if not rv:
                    self.add("toolchain.ruby", "toolchain", "missing", "nice",
                              "No .ruby-version", scope=base,
                             fix="add .ruby-version")
                elif m and (eol := eol_status((int(m.group(1)),
                                                int(m.group(2))), RUBY_EOL,
                                               self.today)):
                    self.add("toolchain.ruby-eol", "toolchain", "outdated",
                             "should", f"Ruby {rv} reached end of life {eol}",
                             scope=base, fix="raise .ruby-version, Gemfile and "
                             "CI to a supported Ruby")
            for lf_eco, names in LOCKFILES.items():
                if lf_eco != eco.id:
                    continue
                for d in eco.dirs[:5]:
                    if eco.id == "swift" and not facts.exists(
                            join(d, "Package.swift")) and not facts.exists(
                            join(d, "Podfile")):
                        continue
                    if eco.id == "python" and not facts.exists(
                            join(d, "pyproject.toml")):
                        continue
                    if not any(facts.exists(join(d, n)) for n in names):
                        if eco.id == "node" and self.in_node_workspace(d):
                            continue
                        self.add(f"deps.lockfile.{eco.id}" + (
                            "" if d == "." else f"@{d}"), "deps", "missing",
                            "should" if eco.id != "python" else "nice",
                            f"{eco.id}: no lockfile ({', '.join(names[:3])}…)",
                            scope=d, fix="generate it with the project's own "
                            "package manager and commit it")

    def in_node_workspace(self, d: str) -> bool:
        """A sub-package of a JS workspace shares the root lockfile."""
        if d == ".":
            return False
        return any(self.facts.exists(n) for n in LOCKFILES["node"])

    def check_node_toolchain(self, base: str) -> None:
        facts = self.facts
        pkg = package_json(facts, base)
        engines = pkg.get("engines", {}) if isinstance(pkg.get("engines"),
                                                       dict) else {}
        pin_file = facts.first_existing([".nvmrc", ".node-version",
                                         ".tool-versions", "mise.toml",
                                         ".mise.toml"], base)
        if not pin_file and "node" not in engines and "volta" not in pkg:
            self.add("toolchain.node", "toolchain", "missing", "should",
                     "Node version not pinned (.nvmrc / engines.node)",
                     scope=base, fix="add .nvmrc and engines.node")
        if "packageManager" not in pkg and base == ".":
            self.add("toolchain.node-pm", "toolchain", "missing", "nice",
                     "No packageManager field (corepack pin)", scope=base,
                     fix="corepack use <pm>@<version>")
        spec = str(engines.get("node", ""))
        if pin_file and pin_file.endswith((".nvmrc", ".node-version")):
            spec = spec or facts.read(pin_file).strip()
        major = min_node(spec) if spec else None
        if major and (eol := eol_status(major, NODE_EOL, self.today)):
            self.add("toolchain.node-eol", "toolchain", "outdated", "should",
                     f"Node {major} allowed by '{spec}' reached end of life "
                     f"{eol}", scope=base, fix="raise engines.node, .nvmrc "
                     "and CI to a supported LTS")

    def check_python_toolchain(self, base: str) -> None:
        facts = self.facts
        pyproject = facts.read(join(base, "pyproject.toml"))
        m = re.search(r"requires-python\s*=\s*[\"']([^\"']+)", pyproject)
        pin = facts.first_existing([".python-version", ".tool-versions",
                                    "mise.toml", ".mise.toml"], base)
        if not m and not pin:
            self.add("toolchain.python", "toolchain", "missing", "should",
                     "Python version not declared (requires-python / "
                     ".python-version)", scope=base,
                     fix="set requires-python in pyproject.toml (and "
                     ".python-version)")
            return
        if m and (low := min_python(m.group(1))):
            eol = eol_status(low, PYTHON_EOL, self.today)
            if eol:
                self.add("toolchain.python-eol", "toolchain", "outdated",
                         "should", f"requires-python '{m.group(1)}' still "
                         f"allows Python {low[0]}.{low[1]} (EOL {eol})",
                         scope=base, fix="raise requires-python and CI to a "
                         "supported Python")

    # -- legacy tooling ----------------------------------------------------

    def check_legacy(self) -> None:
        facts = self.facts
        for eco in self.ecosystems:
            for base in eco.dirs[:8]:
                if eco.id == "node":
                    self.check_node_legacy(base)
                if eco.id == "python":
                    if facts.exists(join(base, "setup.py")) and not \
                            facts.exists(join(base, "pyproject.toml")):
                        self.add("legacy.python.setup-py", "legacy",
                                 "outdated", "should",
                                 "setup.py without pyproject.toml",
                                 scope=base, fix="declare the project in "
                                 "pyproject.toml (PEP 621)")
                    tools = {t.name for t in detect_tools(facts, "python",
                                                          base, self.precommit)}
                    old = tools & {"black", "flake8", "isort"}
                    if len(old) >= 2 and "ruff" not in tools:
                        self.add("legacy.python.ruff", "legacy", "outdated",
                                 "nice", f"{' + '.join(sorted(old))} can be "
                                 "replaced by ruff (one fast tool)",
                                 scope=base, fix="migrate to ruff check (I, UP "
                                 "rules) + ruff format")
                if eco.id == "jvm":
                    gradle = dep_text(facts, "jvm", base)
                    if "jcenter()" in gradle:
                        self.add("legacy.jvm.jcenter", "legacy", "outdated",
                                 "should", "jcenter() repository is shut down",
                                 scope=base, fix="use mavenCentral()")
                if eco.id == "go" and re.search(
                        r"\bgolint\b|gometalinter", self.automation):
                    self.add("legacy.go.golint", "legacy", "outdated",
                             "should", "golint/gometalinter are deprecated",
                             fix="use golangci-lint (or staticcheck)")
        if facts.exists(".travis.yml"):
            self.add("legacy.travis", "legacy", "outdated", "nice",
                     ".travis.yml present",
                     fix="check it still runs; if not, move to the team's CI "
                     "or delete it (ask)")
        for path in hook_files_in_repo(facts).get(".husky", []):
            if "husky.sh" in facts.read(path):
                self.add("legacy.husky-v8", "legacy", "outdated", "nice",
                         f"{path} sources husky.sh (husky ≤ 8 style)",
                         "husky 9 hooks are plain scripts", [path],
                         fix="drop the husky.sh line")
                break

    def check_node_legacy(self, base: str) -> None:
        facts = self.facts
        pkg = package_json(facts, base)
        deps = node_deps(pkg)
        legacy_cfg = [f for f in ESLINT_LEGACY if facts.exists(join(base, f))]
        if "eslintConfig" in pkg:
            legacy_cfg.append("package.json#eslintConfig")
        eslint_ver = re.search(r"(\d+)", deps.get("eslint", ""))
        if legacy_cfg:
            self.add("legacy.node.eslintrc" + ("" if base == "." else
                                               f"@{base}"), "legacy",
                     "outdated", "should",
                     "Legacy .eslintrc config (ESLint 9+ uses "
                     "eslint.config.js flat config)", "", legacy_cfg,
                     scope=base,
                     fix="npx @eslint/migrate-config <file>")
        elif eslint_ver and int(eslint_ver.group(1)) < 9:
            self.add("legacy.node.eslint-version", "legacy", "outdated",
                     "nice", f"eslint {deps['eslint']} (current major is 9+)",
                     scope=base, fix="upgrade to ESLint 9+ with a flat config")
        if isinstance(pkg.get("husky"), dict):
            self.add("legacy.node.husky-v4", "legacy", "outdated", "should",
                     "package.json#husky is husky v4 config", scope=base,
                     fix="move the hooks into .husky/ (husky 9) or "
                     ".githooks/")

    # -- editor / attributes ----------------------------------------------

    def check_generated(self) -> None:
        """List generated sources so formatters and linters can skip them."""
        generated = find_generated(self.facts)
        if generated:
            dirs = sorted({parent_dir(p) for p in generated})
            self.add("quality.generated", "quality", "info", "should",
                     f"{len(generated)} generated source file(s) in "
                     + ", ".join(dirs[:4]) + ("…" if len(dirs) > 4 else ""),
                     "Keep them out of format/lint scope (formatter ignore "
                     "file, tool excludes) or regeneration fails the checks",
                     generated)

    def check_editor(self) -> None:
        facts = self.facts
        if not facts.exists(".editorconfig"):
            self.add("editor.editorconfig", "editor", "missing", "nice",
                     "No .editorconfig (indent/EOL/charset for every editor)",
                     fix="add .editorconfig matching the existing "
                     "indentation")
        if "docker" in self.platforms and not facts.exists(".dockerignore"):
            self.add("editor.dockerignore", "editor", "missing", "should",
                     "Dockerfile without .dockerignore",
                     "The build context then ships .git, node_modules, "
                     ".env… into the image build",
                     fix="add .dockerignore (.git, dependencies, .env, build "
                     "output)")
        attrs = facts.read(".gitattributes")
        has_scripts = any(p.endswith((".sh", ".bash")) for p in facts.files)
        if not attrs:
            self.add("editor.gitattributes", "editor", "missing", "nice",
                     "No .gitattributes",
                     "Line endings drift across Windows/macOS/Linux",
                     fix="add `* text=auto` and `*.sh text eol=lf`"
                     if has_scripts else "add `* text=auto`")

    # -- security ----------------------------------------------------------

    def check_security(self) -> None:
        facts = self.facts
        scanner = (facts.first_existing([".gitleaks.toml", ".secrets.baseline",
                                         ".trufflehog.yml"])
                   or re.search(r"gitleaks|trufflehog|detect-secrets",
                                self.automation))
        if not scanner:
            self.add("security.secret-scan", "security", "missing", "nice",
                     "No secret scanning (gitleaks / detect-secrets) in hooks "
                     "or CI", fix="gitleaks protect --staged in pre-commit, "
                     "or gitleaks in CI")
        env_example = any(facts.exists(n) for n in SECRET_ALLOW)
        env_used = facts.exists(".env") or re.search(
            r"dotenv|load_dotenv|env_file", "\n".join(
                facts.read(p) for p in ("package.json", "pyproject.toml",
                                        "requirements.txt",
                                        "docker-compose.yml", "compose.yaml")
            ))
        if env_used and not env_example:
            self.add("security.env-example", "security", "missing", "should",
                     "Uses .env but has no .env.example",
                     fix="commit .env.example with the names and dummy "
                     "values")
        if not facts.first_existing([".github/dependabot.yml",
                                     ".github/dependabot.yaml", "renovate.json",
                                     "renovate.json5", ".renovaterc",
                                     ".renovaterc.json",
                                     ".github/renovate.json"]):
            self.add("deps.updates", "deps", "missing", "nice",
                     "No dependency update bot (Dependabot / Renovate)",
                     fix="add .github/dependabot.yml or renovate.json")

    def check_community(self) -> None:
        facts = self.facts
        wanted = {
            "LICENSE": ["LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"],
            "CONTRIBUTING": ["CONTRIBUTING.md", ".github/CONTRIBUTING.md",
                             "docs/CONTRIBUTING.md"],
            "CHANGELOG": ["CHANGELOG.md", "CHANGES.md", "HISTORY.md"],
            "CODEOWNERS": ["CODEOWNERS", ".github/CODEOWNERS",
                           "docs/CODEOWNERS"],
            "PR template": [".github/pull_request_template.md",
                            ".github/PULL_REQUEST_TEMPLATE.md",
                            "PULL_REQUEST_TEMPLATE.md",
                            ".gitlab/merge_request_templates"],
            "SECURITY": ["SECURITY.md", ".github/SECURITY.md"],
        }
        missing = [k for k, names in wanted.items()
                   if not facts.first_existing(names)]
        present = [k for k in wanted if k not in missing]
        if missing:
            self.add("docs.community", "docs", "missing", "nice",
                     "Missing: " + ", ".join(missing),
                     "Mostly for shared/open-source repos; skip for private "
                     "solo projects", [f"present: {k}" for k in present],
                     fix="add only what the audience needs")


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

STATUS_ORDER = {s: i for i, s in enumerate(STATUSES)}
SEVERITY_ORDER = {s: i for i, s in enumerate(SEVERITIES)}


def sort_findings(findings: list[Finding]) -> list[Finding]:
    def key(f: Finding) -> tuple:
        open_ = f.status not in ("ok", "info")
        return (not open_, SEVERITY_ORDER.get(f.severity, 9),
                STATUS_ORDER.get(f.status, 9), f.area, f.id)
    return sorted(findings, key=key)


def summarize(findings: list[Finding]) -> dict[str, int]:
    counts = {"must": 0, "should": 0, "nice": 0, "ok": 0}
    for f in findings:
        if f.status in ("ok", "info"):
            counts["ok"] += f.status == "ok"
        else:
            counts[f.severity] += 1
    return counts


def build_report(scanner: Scanner) -> dict:
    findings = sort_findings(scanner.findings)
    facts = scanner.facts
    branch = git(facts.root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    return {
        "root": str(facts.root),
        "is_git": facts.is_git,
        "branch": branch,
        "scanned_at": scanner.today.isoformat(),
        "file_count": len(facts.files),
        "ecosystems": [asdict(e) for e in scanner.ecosystems],
        "platforms": scanner.platforms,
        "hooks": scanner.hooks,
        "tasks": scanner.task_entries(),
        "summary": summarize(findings),
        "findings": [asdict(f) for f in findings],
    }


MAX_EVIDENCE = 8  # evidence lines per finding in the text report


def render_text(report: dict, show_all: bool = False) -> str:
    out: list[str] = []
    eco = ", ".join(
        f"{e['id']} ({', '.join(e['dirs'][:4])}"
        f"{'…' if len(e['dirs']) > 4 else ''})" for e in report["ecosystems"]
    ) or "none detected"
    out.append(f"Repo baseline scan: {report['root']}")
    out.append(f"  git: {'yes' if report['is_git'] else 'no'}"
               + (f", branch {report['branch']}" if report["branch"] else "")
               + f", {report['file_count']} files")
    out.append(f"  ecosystems: {eco}")
    out.append(f"  platforms: {', '.join(report['platforms']) or '-'}")
    hooks = report.get("hooks") or {}
    if hooks:
        inst = ", ".join(f"{h['name']}={h['kind']}"
                         + (f"→{h['target']}" if h["target"] else "")
                         for h in hooks.get("installed", [])) or "none"
        out.append(f"  hooks: repo={list(hooks.get('repo_dirs', {})) or '-'}"
                   f" frameworks={hooks.get('frameworks') or '-'}"
                   f" core.hooksPath={hooks.get('core_hooks_path') or '-'}")
        out.append(f"  installed hooks: {inst}")
        if hooks.get("installers"):
            out.append(f"  hook installer: {', '.join(hooks['installers'])}")
    out.append("")
    ok_ids: list[str] = []
    for f in report["findings"]:
        if f["status"] in ("ok", "info") and not show_all:
            if f["status"] == "ok":
                where = f" ({f['scope']})" if f["scope"] not in (".", "") \
                    else ""
                ok_ids.append(f["title"] + where)
            else:
                out.append(f"  [INFO]     {f['title']}"
                           + (f" — {f['detail']}" if f["detail"] else ""))
            continue
        tag = f"[{f['status'].upper()}]".ljust(10)
        sev = f["severity"].ljust(6)
        scope = f" ({f['scope']})" if f["scope"] not in (".", "") else ""
        out.append(f"{sev} {tag} {f['id']}{scope}: {f['title']}")
        if f["detail"]:
            out.append(f"{'':18}{f['detail']}")
        evidence = f["evidence"]
        for ev in evidence[:MAX_EVIDENCE]:
            out.append(f"{'':18}- {ev}")
        if len(evidence) > MAX_EVIDENCE:
            out.append(f"{'':18}- … {len(evidence) - MAX_EVIDENCE} more "
                       "(see --json)")
        if f["fix"]:
            out.append(f"{'':18}fix: {f['fix']}")
    if ok_ids:
        out.append("")
        out.append("OK:")
        out.extend(f"  - {t}" for t in ok_ids)
    s = report["summary"]
    out.append("")
    out.append(f"Summary: {s['must']} must, {s['should']} should, "
               f"{s['nice']} nice-to-have open; {s['ok']} ok")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", nargs="?", default=".",
                        help="repository root (default: current directory)")
    parser.add_argument("--json", action="store_true",
                        help="print the full report as JSON")
    parser.add_argument("--all", action="store_true",
                        help="text mode: also list OK findings in full")
    args = parser.parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    facts = collect_facts(root)
    scanner = Scanner(facts)
    scanner.run()
    report = build_report(scanner)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_text(report, args.all))
    return 0


if __name__ == "__main__":
    sys.exit(main())
