"""Tests for the shared env_loader shell-config credential loader."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SHARED = REPO_ROOT / "mythril_agent_skills" / "shared" / "secrets"
sys.path.insert(0, str(SHARED))

import env_loader  # noqa: E402

MARK = "@@mark@@"
FAKE = "tok_FAKE_0123456789abcdef"


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reset the per-process lookup state and enable the lookup."""
    monkeypatch.setattr(env_loader, "_attempted", set())
    monkeypatch.setattr(env_loader, "_sources", [])
    monkeypatch.delenv(env_loader.DISABLE_ENV, raising=False)
    monkeypatch.delenv(env_loader.PROBE_MARKER_ENV, raising=False)


class TestParseProbeOutput:
    """Tests for env_loader.parse_probe_output."""

    def test_ignores_rc_noise_around_markers(self):
        out = f"Welcome!\n{MARK}{json.dumps({'A_TOKEN': FAKE})}{MARK}bye\n"
        assert env_loader.parse_probe_output(out, MARK) == {"A_TOKEN": FAKE}

    def test_missing_end_marker(self):
        assert env_loader.parse_probe_output(f"{MARK}{{}}", MARK) == {}

    def test_no_marker(self):
        assert env_loader.parse_probe_output('{"A": "b"}', MARK) == {}

    def test_malformed_json(self):
        assert env_loader.parse_probe_output(f"{MARK}{{nope{MARK}", MARK) == {}

    def test_non_dict_json(self):
        assert env_loader.parse_probe_output(f"{MARK}[1]{MARK}", MARK) == {}

    def test_drops_bad_names_and_values(self):
        data = {"OK": "v", "bad name": "v", "EMPTY": "", "NUM": 3}
        out = f"{MARK}{json.dumps(data)}{MARK}"
        assert env_loader.parse_probe_output(out, MARK) == {"OK": "v"}


class TestShellKind:
    """Tests for env_loader.shell_kind."""

    @pytest.mark.parametrize(
        "path,kind",
        [
            ("/bin/zsh", "zsh"),
            ("/opt/homebrew/bin/bash", "bash"),
            ("/usr/local/bin/fish", "fish"),
            ("/bin/dash", "sh"),
            ("", "sh"),
        ],
    )
    def test_kinds(self, path: str, kind: str):
        assert env_loader.shell_kind(path) == kind


class TestBuildShellCommand:
    """Tests for env_loader.build_shell_command."""

    def test_zsh_is_interactive_login(self, tmp_path: Path):
        argv = env_loader.build_shell_command(
            "/bin/zsh", ["A_TOKEN"], MARK, "/usr/bin/python3", tmp_path
        )
        assert argv[:4] == ["/bin/zsh", "-i", "-l", "-c"]
        assert "A_TOKEN" in argv[4]
        assert ".bashrc" not in argv[4]

    def test_bash_sources_bashrc_when_present(self, tmp_path: Path):
        (tmp_path / ".bashrc").write_text("")
        argv = env_loader.build_shell_command(
            "/bin/bash", ["A_TOKEN"], MARK, "/usr/bin/python3", tmp_path
        )
        assert argv[4].startswith(". ")
        assert str(tmp_path / ".bashrc") in argv[4]

    def test_bash_without_bashrc(self, tmp_path: Path):
        argv = env_loader.build_shell_command(
            "/bin/bash", ["A_TOKEN"], MARK, "/usr/bin/python3", tmp_path
        )
        assert not argv[4].startswith(". ")

    def test_probe_code_needs_no_quoting(self):
        """The probe must survive single-quoting in sh, fish and PowerShell."""
        for ch in ("'", '"', "\\", "$", "`"):
            assert ch not in env_loader._PROBE_CODE


class TestBuildPowershellCommand:
    """Tests for env_loader.build_powershell_command."""

    def test_quotes_python_path(self):
        argv = env_loader.build_powershell_command(
            "pwsh", ["A_TOKEN"], MARK, "C:\\Users\\o'neil\\python.exe"
        )
        assert argv[:4] == ["pwsh", "-NoLogo", "-NonInteractive", "-Command"]
        assert "'C:\\Users\\o''neil\\python.exe'" in argv[4]
        assert "'A_TOKEN'" in argv[4]


class TestCandidateShells:
    """Tests for env_loader.candidate_shells."""

    def test_login_shell_first_then_configured_other(self, tmp_path: Path):
        (tmp_path / ".bashrc").write_text("")
        login = tmp_path / "zsh"
        login.write_text("")
        shells = env_loader.candidate_shells(
            str(login), tmp_path, which=lambda name: f"/bin/{name}"
        )
        assert shells == [str(login), "/bin/bash"]

    def test_skips_unconfigured_shells(self, tmp_path: Path):
        shells = env_loader.candidate_shells(
            "", tmp_path, which=lambda name: f"/bin/{name}"
        )
        assert shells == []

    def test_missing_login_shell_ignored(self, tmp_path: Path):
        (tmp_path / ".zshrc").write_text("")
        shells = env_loader.candidate_shells(
            "/nonexistent/zsh", tmp_path, which=lambda name: f"/bin/{name}"
        )
        assert shells == ["/bin/zsh"]


class TestEnsureEnv:
    """Tests for env_loader.ensure_env decision logic (probes stubbed)."""

    @pytest.fixture()
    def calls(self, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
        seen: list[list[str]] = []

        def fake_probe(names: list[str], required: list[str]) -> None:
            seen.append(list(names))
            if "A_TOKEN" in names:
                os.environ["A_TOKEN"] = FAKE

        monkeypatch.setattr(env_loader, "_probe_unix", fake_probe)
        monkeypatch.setattr(env_loader, "_probe_windows", fake_probe)
        monkeypatch.delenv("A_TOKEN", raising=False)
        monkeypatch.delenv("A_URL", raising=False)
        return seen

    def test_no_lookup_when_required_set(self, calls, monkeypatch):
        monkeypatch.setenv("A_TOKEN", "already")
        env_loader.ensure_env(["A_TOKEN"], ["A_URL"])
        assert calls == []

    def test_lookup_loads_required_and_optional(self, calls):
        env_loader.ensure_env(["A_TOKEN"], ["A_URL"])
        assert len(calls) == 1
        assert calls[0][:2] == ["A_TOKEN", "A_URL"]
        assert "HTTPS_PROXY" in calls[0]
        assert os.environ["A_TOKEN"] == FAKE

    def test_looks_up_once_per_process(self, calls, monkeypatch):
        monkeypatch.setattr(
            env_loader, "_probe_unix", lambda n, r: calls.append(list(n))
        )
        monkeypatch.setattr(
            env_loader, "_probe_windows", lambda n, r: calls.append(list(n))
        )
        env_loader.ensure_env(["A_TOKEN"])
        env_loader.ensure_env(["A_TOKEN"])
        assert len(calls) == 1

    def test_disabled(self, calls, monkeypatch):
        monkeypatch.setenv(env_loader.DISABLE_ENV, "1")
        env_loader.ensure_env(["A_TOKEN"])
        assert calls == []
        assert env_loader.DISABLE_ENV in env_loader.lookup_note()

    def test_never_runs_inside_a_probe(self, calls, monkeypatch):
        monkeypatch.setenv(env_loader.PROBE_MARKER_ENV, "1")
        env_loader.ensure_env(["A_TOKEN"])
        assert calls == []

    def test_invalid_names_ignored(self, calls):
        env_loader.ensure_env(["$(rm -rf ~)"])
        assert calls == []


class TestApply:
    """Tests for env_loader._apply."""

    def test_never_overrides_existing(self, monkeypatch):
        monkeypatch.setenv("A_TOKEN", "mine")
        monkeypatch.delenv("A_URL", raising=False)
        applied = env_loader._apply(
            {"A_TOKEN": "theirs", "A_URL": "https://x"}, ["A_TOKEN", "A_URL"]
        )
        assert applied == ["A_URL"]
        assert os.environ["A_TOKEN"] == "mine"


class TestLookupNote:
    """Tests for env_loader.lookup_note."""

    def test_empty_before_lookup(self):
        assert env_loader.lookup_note() == ""

    def test_names_sources_and_forbids_reading_rc(self, monkeypatch):
        monkeypatch.setattr(env_loader, "_sources", ["zsh config (via /bin/zsh)"])
        note = env_loader.lookup_note()
        assert "zsh config" in note
        assert "Do not read or source" in note


def _probe_in_fake_home(shell: str, home: Path) -> subprocess.CompletedProcess:
    """Run ensure_env in a child with HOME pointed at ``home``."""
    code = (
        f"import sys; sys.path.insert(0, {str(SHARED)!r})\n"
        "import os, env_loader\n"
        "env_loader.ensure_env(['MYTHRIL_FAKE_TOKEN'], ['MYTHRIL_FAKE_OPT'])\n"
        "t = os.environ.get('MYTHRIL_FAKE_TOKEN', '')\n"
        "print('ok' if t.startswith('fake-') else 'missing',"
        " os.environ.get('MYTHRIL_FAKE_OPT', '-'))\n"
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("MYTHRIL_FAKE") and k != env_loader.DISABLE_ENV
    }
    env.update({"HOME": str(home), "SHELL": shell})
    return subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX shells only")
class TestRealShells:
    """End-to-end: a real shell loads a fake rc file in a temporary HOME."""

    @pytest.mark.skipif(not shutil.which("zsh"), reason="zsh not installed")
    def test_zshrc(self, tmp_path: Path):
        (tmp_path / ".zshrc").write_text(
            'echo "rc noise"\nexport MYTHRIL_FAKE_TOKEN="fake-zsh-0123456789"\n'
        )
        result = _probe_in_fake_home(shutil.which("zsh") or "", tmp_path)
        assert result.stdout.split() == ["ok", "-"]
        assert "fake-zsh" not in result.stdout + result.stderr

    @pytest.mark.skipif(not shutil.which("bash"), reason="bash not installed")
    def test_bashrc_with_non_interactive_guard(self, tmp_path: Path):
        (tmp_path / ".bashrc").write_text(
            "case $- in *i*) ;; *) return;; esac\n"
            'echo "rc noise"\n'
            'export MYTHRIL_FAKE_TOKEN="fake-bash-0123456789"\n'
            'export MYTHRIL_FAKE_OPT="opt"\n'
        )
        result = _probe_in_fake_home(shutil.which("bash") or "", tmp_path)
        assert result.stdout.split() == ["ok", "opt"]

    @pytest.mark.skipif(not shutil.which("bash"), reason="bash not installed")
    def test_not_configured_anywhere(self, tmp_path: Path):
        result = _probe_in_fake_home(shutil.which("bash") or "", tmp_path)
        assert result.stdout.split() == ["missing", "-"]


SKILLS_DIR = REPO_ROOT / "mythril_agent_skills" / "skills"

# (skill, module, getter, variables the getter needs)
CONSUMERS = [
    ("jira", "jira_api", "get_token()", ["ATLASSIAN_API_TOKEN"]),
    ("confluence", "confluence_api", "get_token()", ["ATLASSIAN_API_TOKEN"]),
    ("notion", "notion_api", "get_token()", ["NOTION_API_KEY"]),
    ("figma", "figma_common", "get_token()", ["FIGMA_ACCESS_TOKEN"]),
    (
        "jenkins",
        "jenkins_api",
        "get_env()",
        ["JENKINS_URL", "JENKINS_USER", "JENKINS_API_TOKEN"],
    ),
    (
        "trello",
        "trello_api",
        "get_credentials()",
        ["TRELLO_API_KEY", "TRELLO_API_TOKEN"],
    ),
]


def _run_getter(
    skill: str, module: str, getter: str, names: list[str], extra: dict[str, str]
) -> subprocess.CompletedProcess:
    """Call a consumer's getter with its variables removed from the env."""
    env = {k: v for k, v in os.environ.items() if k not in names}
    env.pop(env_loader.DISABLE_ENV, None)
    env.update(extra)
    return subprocess.run(
        [sys.executable, "-c", f"import {module} as m; m.{getter}; print('LOADED')"],
        cwd=SKILLS_DIR / skill / "scripts",
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    "skill,module,getter,names", CONSUMERS, ids=[c[0] for c in CONSUMERS]
)
def test_consumer_prints_lookup_note_when_missing(
    skill: str, module: str, getter: str, names: list[str]
) -> None:
    result = _run_getter(skill, module, getter, names, {env_loader.DISABLE_ENV: "1"})
    assert result.returncode == 1
    assert "Shell-config lookup is off" in result.stderr


@pytest.mark.skipif(
    os.name == "nt" or not shutil.which("bash"), reason="needs a POSIX bash"
)
@pytest.mark.parametrize(
    "skill,module,getter,names", CONSUMERS, ids=[c[0] for c in CONSUMERS]
)
def test_consumer_loads_from_shell_config(
    skill: str, module: str, getter: str, names: list[str], tmp_path: Path
) -> None:
    exports = "".join(
        f'export {n}="https://fake-{n.lower()}-0123456789"\n' for n in names
    )
    (tmp_path / ".bashrc").write_text(
        "case $- in *i*) ;; *) return;; esac\n" + exports
    )
    result = _run_getter(
        skill,
        module,
        getter,
        names,
        {"HOME": str(tmp_path), "SHELL": shutil.which("bash") or ""},
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "LOADED"
