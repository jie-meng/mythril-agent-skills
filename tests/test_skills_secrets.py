"""Tests for mythril_agent_skills.cli.skills_secrets."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from mythril_agent_skills.cli import skills_secrets as cli

FAKE = "fake-secret-value-0123456789"


def _workspace(tmp_path: Path, name: str, values: str = f"[g]\nTOKEN = {FAKE}\n"):
    """A workspace with a store under MYTHRIL_SECRETS_HOME."""
    import secret_store
    root = tmp_path / name
    (root / "api").mkdir(parents=True)
    store_id = secret_store.new_workspace_id()
    (root / "fullstack.json").write_text(json.dumps({"secrets_id": store_id}))
    store_root = Path(os.environ["MYTHRIL_SECRETS_HOME"])
    secret_store.create_store(root, store_root, store_id)
    binding = secret_store.bind(root, store_root)
    secret_store.write_store_text(binding, values)
    return binding


def _written_file(binding, relative: str, extra: str = "") -> Path:
    """Simulate `env-file` (which needs git): a managed block + the manifest."""
    import secret_store
    target = binding.root / relative
    block = secret_store.render_block("g", {"TOKEN": FAKE}, "env")
    text, _ = secret_store.merge_block(extra, block, "g")
    target.write_text(text)
    binding.manifest.write_text(json.dumps({relative: {"groups": "g"}}))
    return target


class TestLoadEntries:
    def test_status_of_each_kind(self, tmp_path: Path):
        import shutil
        live = _workspace(tmp_path, "live")
        gone = _workspace(tmp_path, "gone")
        shutil.rmtree(gone.root)
        lost = _workspace(tmp_path, "lost")
        (lost.root / "fullstack.json").unlink()
        other = _workspace(tmp_path, "other")
        (other.root / "fullstack.json").write_text('{"secrets_id": "0000000000000000"}')

        entries = {e.info.store_id: e for e in cli.load_entries(live.store_root)}
        assert entries[live.workspace_id].status == "in use"
        assert entries[gone.workspace_id].status == "not referenced (workspace gone)"
        assert "no fullstack.json" in entries[lost.workspace_id].status
        assert "names another store" in entries[other.workspace_id].status
        ordered = cli.load_entries(live.store_root)
        assert ordered[-1].info.store_id == live.workspace_id  # in use last

    def test_summary_never_holds_a_value(self, tmp_path: Path):
        binding = _workspace(tmp_path, "ws", f"[a]\nX = {FAKE}\nY =\n[b]\nZ = 1\n")
        _written_file(binding, "api/.env.local")
        entry = cli.load_entries(binding.store_root)[0]
        line = cli.format_entry(entry)
        assert FAKE not in line
        assert line.startswith("in use  ")
        assert "2 groups, 3 keys, 1 written file" in line

    def test_unused_tag_comes_before_the_path(self, tmp_path: Path):
        import shutil
        gone = _workspace(tmp_path, "gone")
        shutil.rmtree(gone.root)
        line = cli.format_entry(cli.load_entries(gone.store_root)[0])
        assert line.startswith(f"UNUSED  {gone.root}  — workspace gone; 1 group, 1 key")


class TestMain:
    def test_list(self, tmp_path: Path, capsys):
        binding = _workspace(tmp_path, "ws")
        assert cli.main(["--list"]) == 0
        out = capsys.readouterr().out
        assert str(binding.root) in out and "in use" in out and FAKE not in out

    def test_empty(self, capsys):
        assert cli.main(["--list"]) == 0
        assert "No secrets stores" in capsys.readouterr().out

    def test_prune_deletes_only_unreferenced_and_cleans_files(self, tmp_path: Path):
        keep = _workspace(tmp_path, "keep")
        done = _workspace(tmp_path, "done")
        written = _written_file(done, "api/.env.local", "MINE=1\n")
        only_secrets = done.root / "api" / "only.env"
        only_secrets.write_text(_written_file(done, "api/only.env").read_text())
        done.manifest.write_text(json.dumps(
            {"api/.env.local": {"groups": "g"}, "api/only.env": {"groups": "g"}}
        ))
        (done.root / "fullstack.json").unlink()  # the project is finished

        assert cli.main(["--prune", "--yes"]) == 0
        assert not done.directory.exists()
        assert keep.directory.exists()
        assert written.read_text() == "MINE=1\n"
        assert not only_secrets.exists()
        ids = [e.info.store_id for e in cli.load_entries(keep.store_root)]
        assert ids == [keep.workspace_id]

    def test_prune_asks_and_can_be_declined(self, tmp_path: Path, monkeypatch):
        done = _workspace(tmp_path, "done")
        (done.root / "fullstack.json").unlink()
        monkeypatch.setattr("builtins.input", lambda _prompt: "n")
        assert cli.main(["--prune"]) == 0
        assert done.directory.exists()

    def test_prune_with_everything_in_use(self, tmp_path: Path, capsys):
        _workspace(tmp_path, "ws")
        assert cli.main(["--prune", "--yes"]) == 0
        assert "nothing to prune" in capsys.readouterr().out


def test_wrapper_script_runs(tmp_path: Path):
    import subprocess
    import sys
    script = Path(__file__).resolve().parent.parent / "scripts" / "skills-secrets.py"
    result = subprocess.run(
        [sys.executable, str(script), "--list"], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert "No secrets stores" in result.stdout
