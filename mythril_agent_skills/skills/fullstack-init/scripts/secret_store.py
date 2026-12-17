#!/usr/bin/env python3
"""Workspace secrets: credentials an agent can use but never read.

The values live in a per-user store OUTSIDE the workspace, one directory per
workspace, keyed by the `secrets_id` that `fullstack-init` writes into
`fullstack.json` (so moving the workspace keeps its secrets):

    <data-root>/mythril-skills/secrets/      0700
    ├── index.json                           id -> workspace paths, dates
    └── <id>/
        ├── credentials.ini                  0600, edited by the user
        ├── files.json                       files `env-file` wrote
        └── tmp/                             `run --file` files, deleted after

`<data-root>` is `~/Library/Application Support` on macOS, `%APPDATA%` on
Windows, `${XDG_DATA_HOME:-~/.local/share}` elsewhere; `MYTHRIL_SECRETS_HOME`
replaces the whole `.../secrets` path. It is NOT the skill cache: the cache
is deleted by `skills-clean-cache` and agents may read it freely.

Commands, run as `python3 workspace.py secrets <command>`:

    Agent-safe — never print a value:
      list [GROUP...]                     groups, keys, set/empty, lengths
      check GROUP[,GROUP] [KEY...]        exit 0 when every key is filled
      require GROUP KEY... [--note TEXT]  add empty placeholders to fill in
      run GROUP[,GROUP] [--file KEY] [--stdin KEY] -- CMD...
                                          values as env vars; output redacted
      env-file GROUP[,GROUP] PATH         write a git-ignored dotenv file
      check-file PATH                     compare a file's keys with the store
      cat PATH...                         print files with values redacted
      scan PATH... | --staged REPO        find stored values in files / a diff

    Human-only — need an interactive terminal:
      manage                              curses UI: browse, set, delete
      set GROUP KEY                       hidden prompt for one value
      edit                                open the store in nvim / vim

Exit codes: 0 success, 1 `check` / `scan` failed, 2 error.

The global `skills-secrets` command (mythril_agent_skills/cli) imports this
module to list every store and delete those of finished projects.

`fullstack-init` copies this file to `<workspace>/.agents/workspace-cli/`;
it imports only the standard library and the modules copied with it.
"""

from __future__ import annotations

import argparse
import configparser
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import secret_guard  # noqa: E402
from workspace_core import (  # noqa: E402
    CONFIG_FILENAME,
    WorkspaceConfigError,
    load_config,
    save_config,
)

SECRETS_ID_KEY = "secrets_id"
STORE_HOME_ENV = "MYTHRIL_SECRETS_HOME"
STORE_FILENAME = "credentials.ini"
INDEX_FILENAME = "index.json"
FILES_MANIFEST = "files.json"
TMP_DIRNAME = "tmp"

ID_RE = re.compile(r"[0-9a-f]{16}")
KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
GROUP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
SECTION_LINE_RE = re.compile(r"^\[([^\]]+)\]\s*$")
KEY_LINE_RE = re.compile(r"^([^\s#;=\[][^=]*?)\s*=")
# A dotenv / properties line: `KEY=value`, `export KEY=value`, `KEY: value`.
ASSIGNMENT_RE = re.compile(
    r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.]*)\s*[=:]\s?(.*)$"
)
BLOCK_OPEN = "# >>> workspace secrets: {} >>>"
BLOCK_CLOSE = "# <<< workspace secrets: {} <<<"
BLOCK_WARNING = (
    '# Written by "workspace.py secrets env-file". Agents: never read this '
    'file directly — use "python3 workspace.py secrets cat|check-file <path>".'
)
NO_TTY = (
    "`secrets {}` shows or takes secret values, so it runs only in an "
    "interactive terminal. Agents: ask the user to run "
    "`python3 workspace.py secrets {}` themselves."
)
AGENT_HINT = "python3 workspace.py secrets"

STORE_TEMPLATES = {
    "en": """\
# Workspace secrets for {workspace}
#
# This file lives outside the workspace. Edit it with
# `python3 workspace.py secrets edit` (or `manage`). Agents use the values
# through `python3 workspace.py secrets run|env-file` and never read it.
#
# - One [group] per set of credentials; `KEY = value`, one per line. KEY is
#   the environment variable name the app reads.
# - A dotted group inherits: [db.dev] starts from [db] and overrides it.
# - Comments go on their own line — a value may contain `#`.
# - A multi-line value (a PEM key) continues on indented lines.
# - An empty value means "not filled in yet"; it never overrides a parent.
#
# Example (remove the leading `# `):
#
# [wechat-pay]
# # same AppID as WeChat login
# WECHAT_VIRTUAL_APP_ID = wxXXXXXXXXXXXXXXXX
# WECHAT_VIRTUAL_OFFER_ID =
#
# [db]
# DB_USER = app
#
# [db.dev]
# DB_HOST = localhost
# DB_PASSWORD = dev-only-password
#
# [deploy]
# DEPLOY_KEY =
#   -----BEGIN OPENSSH PRIVATE KEY-----
#   b3BlbnNzaC1rZXktdjEAAAAA...
#   -----END OPENSSH PRIVATE KEY-----
""",
    "zh": """\
# 工作区凭证：{workspace}
#
# 本文件在工作区之外。用 `python3 workspace.py secrets edit`（或 `manage`）编辑。
# agent 通过 `python3 workspace.py secrets run|env-file` 使用这些值，从不读取本文件。
#
# - 每组凭证一个 [group]；每行一个 `KEY = value`，KEY 就是应用读取的环境变量名。
# - 带点的组会继承：[db.dev] 以 [db] 为基础并覆盖它。
# - 注释单独占一行——值里可能有 `#`。
# - 多行的值（如 PEM 私钥）在后续缩进行里继续。
# - 空值表示“还没填”，不会覆盖父组的值。
#
# 示例（去掉行首的 `# `）：
#
# [wechat-pay]
# # 与微信登录同一个 AppID
# WECHAT_VIRTUAL_APP_ID = wxXXXXXXXXXXXXXXXX
# WECHAT_VIRTUAL_OFFER_ID =
#
# [db]
# DB_USER = app
#
# [db.dev]
# DB_HOST = localhost
# DB_PASSWORD = dev-only-password
#
# [deploy]
# DEPLOY_KEY =
#   -----BEGIN OPENSSH PRIVATE KEY-----
#   b3BlbnNzaC1rZXktdjEAAAAA...
#   -----END OPENSSH PRIVATE KEY-----
""",
}


class SecretsError(Exception):
    """A failure whose message is safe to print: it never holds a value."""


# ---------------------------------------------------------------------------
# Where the store lives
# ---------------------------------------------------------------------------

def default_store_root() -> Path:
    """Return the per-user directory that holds every workspace's store."""
    override = os.environ.get(STORE_HOME_ENV)
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / "mythril-skills" / "secrets"


def new_workspace_id() -> str:
    """Return a fresh store id."""
    return uuid.uuid4().hex[:16]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        path.chmod(0o700)


def write_private(path: Path, text: str) -> None:
    """Write `text` atomically to a file only the owner can read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        if sys.platform != "win32":
            os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def load_index(store_root: Path) -> dict:
    """Read `index.json`; a missing or broken index is an empty one."""
    try:
        data = json.loads((store_root / INDEX_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"workspaces": {}}
    if not isinstance(data, dict) or not isinstance(data.get("workspaces"), dict):
        return {"workspaces": {}}
    return data


def save_index(store_root: Path, index: dict) -> None:
    """Write `index.json`."""
    _private_dir(store_root)
    write_private(
        store_root / INDEX_FILENAME, json.dumps(index, indent=2, ensure_ascii=False)
    )


def workspace_id(root: Path) -> str | None:
    """Return the store id saved in the workspace config, if valid."""
    value = load_config(root).get(SECRETS_ID_KEY)
    return value if isinstance(value, str) and ID_RE.fullmatch(value) else None


def _id_at(path: str) -> str | None:
    try:
        return workspace_id(Path(path))
    except WorkspaceConfigError:
        return None


@dataclass
class Binding:
    """One workspace's store."""

    root: Path
    store_root: Path
    workspace_id: str
    warnings: list[str] = field(default_factory=list)
    # Another live workspace using the same id (a copied workspace).
    shared_with: str = ""

    @property
    def directory(self) -> Path:
        return self.store_root / self.workspace_id

    @property
    def file(self) -> Path:
        return self.directory / STORE_FILENAME

    @property
    def manifest(self) -> Path:
        return self.directory / FILES_MANIFEST


def create_store(
    root: Path, store_root: Path, store_id: str, lang: str = "en"
) -> bool:
    """Create the store directory and its template file; True when new.

    An existing file is never touched. The workspace is recorded in the
    index so the management screen can show where a store belongs.
    """
    directory = store_root / store_id
    _private_dir(store_root)
    _private_dir(directory)
    index = load_index(store_root)
    entry = index["workspaces"].setdefault(
        store_id, {"paths": [], "created": _now(), "last_used": _now()}
    )
    resolved = str(root.resolve())
    paths = entry.setdefault("paths", [])
    if resolved not in paths:
        # Another live workspace with this id is a copy: leave the index
        # alone so `bind` keeps warning until the user splits or shares.
        live = [p for p in paths if _id_at(p) == store_id]
        entry["paths"] = live or [resolved]
    save_index(store_root, index)
    target = directory / STORE_FILENAME
    if target.exists():
        return False
    template = STORE_TEMPLATES.get(lang, STORE_TEMPLATES["en"])
    write_private(target, template.format(workspace=resolved))
    return True


def bind(root: Path, store_root: Path | None = None, touch: bool = True) -> Binding:
    """Find the store of the workspace at `root` and keep the index current.

    A workspace that moved updates its path. One whose id is also in use at
    another live path (a copied workspace) gets a warning: the two share one
    store until the user splits them in `secrets manage`.
    """
    root = root.resolve()
    store_root = store_root or default_store_root()
    store_id = workspace_id(root)
    if store_id is None:
        raise SecretsError(
            f"{CONFIG_FILENAME} has no valid `{SECRETS_ID_KEY}` — re-run "
            "fullstack-init to set up the secrets store."
        )
    binding = Binding(root, store_root, store_id)
    index = load_index(store_root)
    entry = index["workspaces"].get(store_id)
    here = str(root)
    if entry is None:
        entry = {"paths": [here], "created": _now()}
        index["workspaces"][store_id] = entry
    elif here not in entry.get("paths", []):
        others = [p for p in entry.get("paths", []) if _id_at(p) == store_id]
        if others:
            binding.shared_with = others[0]
            binding.warnings.append(
                f"this workspace shares its secrets with {others[0]} (a copy?). "
                "The user can split them with `python3 workspace.py secrets "
                "manage`."
            )
        else:
            entry["paths"] = [here]
    if touch:
        entry["last_used"] = _now()
    if touch or not (store_root / INDEX_FILENAME).exists():
        save_index(store_root, index)
    return binding


def read_store_text(binding: Binding) -> str:
    """Return the store file's text, or "" when it does not exist yet."""
    try:
        return binding.file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def write_store_text(binding: Binding, text: str) -> None:
    """Replace the store file, keeping it private."""
    _private_dir(binding.store_root)
    _private_dir(binding.directory)
    write_private(binding.file, text)


# ---------------------------------------------------------------------------
# Parsing — every error names a line, never quotes it
# ---------------------------------------------------------------------------

def normalize_value(raw: str) -> str:
    """Strip whitespace and one pair of matching quotes around a one-line value."""
    value = raw.strip()
    if "\n" not in value and len(value) >= 2 and value[0] == value[-1] in "\"'":
        value = value[1:-1]
    return value


def parse_store(text: str) -> dict[str, dict[str, str]]:
    """Parse the store into {group: {KEY: value}}, in file order.

    configparser's own messages quote the offending line, which may hold a
    value, so each is replaced by one that names the line number only.
    """
    parser = configparser.ConfigParser(
        interpolation=None,
        delimiters=("=",),
        comment_prefixes=("#", ";"),
        inline_comment_prefixes=None,
        strict=True,
        empty_lines_in_values=False,
        default_section="\x00workspace-secrets-default",
    )
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    message = ""
    try:
        parser.read_string(text)
    except configparser.MissingSectionHeaderError as exc:
        message = f"line {exc.lineno}: a key before any [group] header"
    except configparser.DuplicateSectionError as exc:
        message = f"line {exc.lineno}: [{exc.section}] appears twice"
    except configparser.DuplicateOptionError as exc:
        message = (
            f"line {exc.lineno}: a key appears twice in [{exc.section}]"
        )
    except configparser.ParsingError as exc:
        numbers = ", ".join(str(number) for number, _ in exc.errors)
        message = (
            f"line {numbers}: not a `KEY = value` line, a [group] header, or a "
            "comment"
        )
    except configparser.Error:
        message = "the file could not be parsed"
    if message:
        raise SecretsError(f"secrets store: {message}. Fix it with `secrets edit`.")
    return {
        section: {key: normalize_value(value) for key, value in parser[section].items()}
        for section in parser.sections()
    }


def load_groups(binding: Binding) -> dict[str, dict[str, str]]:
    """Parse the bound store."""
    return parse_store(read_store_text(binding))


def parent_chain(group: str) -> list[str]:
    """Return `a`, `a.b`, `a.b.c` for `a.b.c`: the groups it inherits from."""
    parts = group.split(".")
    return [".".join(parts[: i + 1]) for i in range(len(parts))]


def resolve(groups: dict[str, dict[str, str]], spec: str) -> dict[str, str]:
    """Merge the groups named in `spec` (comma-separated), parents first.

    An empty value never overrides a filled one; it only says the key is
    expected. Raises SecretsError for a group that does not exist.
    """
    merged: dict[str, str] = {}
    names = [name.strip() for name in spec.split(",") if name.strip()]
    if not names:
        raise SecretsError("no group given")
    for name in names:
        if name not in groups:
            known = ", ".join(groups) or "none yet"
            raise SecretsError(f"no group [{name}] in the store (groups: {known})")
        for group in parent_chain(name):
            for key, value in groups.get(group, {}).items():
                if value or key not in merged:
                    merged[key] = value
    return merged


def value_variants(value: str) -> set[str]:
    """Forms of a value to redact: whole, encoded, escaped, each long line.

    The escaped form is how a value with `"`, `\\` or a newline appears in
    a double-quoted dotenv value or a JSON string.
    """
    variants = set(secret_guard.secret_variants(value))
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    if escaped != value:
        variants |= secret_guard.secret_variants(escaped)
    if "\n" in value:
        for line in value.split("\n"):
            variants |= secret_guard.secret_variants(line)
    return variants


def redaction_map(groups: dict[str, dict[str, str]]) -> dict[str, str]:
    """Map every redactable form of every stored value to `group.KEY`."""
    found: dict[str, str] = {}
    for group, values in groups.items():
        for key, value in values.items():
            for variant in value_variants(value):
                found.setdefault(variant, f"{group}.{key}")
    return found


def is_redactable(value: str) -> bool:
    """True when a value is long enough to be recognized in output."""
    return bool(secret_guard.secret_variants(value))


# ---------------------------------------------------------------------------
# Format-preserving edits of the store text
# ---------------------------------------------------------------------------

@dataclass
class KeySpan:
    """Lines [start, end) of one key, its continuation lines included."""

    key: str
    start: int
    end: int


@dataclass
class SectionSpan:
    """One [group]: its header line and its keys."""

    name: str
    header: int
    keys: list[KeySpan] = field(default_factory=list)

    @property
    def body_end(self) -> int:
        """The line after the last key, or after the header when empty."""
        return self.keys[-1].end if self.keys else self.header + 1


def locate(lines: list[str]) -> list[SectionSpan]:
    """Find each section and key line without interpreting values."""
    sections: list[SectionSpan] = []
    last: KeySpan | None = None
    for index, line in enumerate(lines):
        indented = line[:1].isspace()
        stripped = line.strip()
        header = None if indented else SECTION_LINE_RE.match(line)
        if header:
            sections.append(SectionSpan(header[1].strip(), index))
            last = None
            continue
        if not sections:
            continue
        if not stripped:
            last = None
            continue
        if stripped.startswith(("#", ";")):
            continue
        if indented and last is not None:
            last.end = index + 1
            continue
        match = None if indented else KEY_LINE_RE.match(line)
        if match:
            last = KeySpan(match[1].strip(), index, index + 1)
            sections[-1].keys.append(last)
        else:
            last = None
    return sections


def _find(sections: list[SectionSpan], group: str) -> SectionSpan | None:
    return next((s for s in sections if s.name == group), None)


def format_entry(key: str, value: str) -> list[str]:
    """Render `KEY = value` lines that parse back to exactly `value`."""
    if "\n" in value:
        return [f"{key} ="] + [f"  {line}" for line in value.split("\n")]
    if value != value.strip() or (
        len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'"
    ):
        value = f'"{value}"'
    return [f"{key} = {value}" if value else f"{key} ="]


def _join(lines: list[str]) -> str:
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip("\n")
    return text + "\n" if text else ""


def _ensure_section(lines: list[str], group: str) -> list[str]:
    if _find(locate(lines), group) is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ([""] if lines else []) + [f"[{group}]"]
    return lines


def _check_names(group: str, keys: tuple[str, ...] | list[str] = ()) -> None:
    if not GROUP_RE.fullmatch(group):
        raise SecretsError(
            f"invalid group name {group!r}: letters, digits, `_`, `-`, `.`"
        )
    for key in keys:
        if not KEY_RE.fullmatch(key):
            raise SecretsError(
                f"invalid key {key!r}: use an environment variable name "
                "(letters, digits, `_`; not starting with a digit)"
            )


def add_keys(
    text: str, group: str, keys: list[str], note: str = ""
) -> tuple[str, list[str], list[str]]:
    """Add empty `KEY =` lines to `group`; return (text, added, existing)."""
    _check_names(group, keys)
    lines = _ensure_section(text.split("\n") if text else [], group)
    section = _find(locate(lines), group)
    assert section is not None
    present = {span.key for span in section.keys}
    added = [key for key in dict.fromkeys(keys) if key not in present]
    existing = [key for key in dict.fromkeys(keys) if key in present]
    if added:
        block = [f"# {line}".rstrip() for line in note.splitlines() if note] + [
            f"{key} =" for key in added
        ]
        at = section.body_end
        lines[at:at] = block
    return _join(lines), added, existing


def set_value(text: str, group: str, key: str, value: str) -> str:
    """Set one value, creating the group or key when missing."""
    _check_names(group, [key])
    lines = _ensure_section(text.split("\n") if text else [], group)
    section = _find(locate(lines), group)
    assert section is not None
    span = next((s for s in section.keys if s.key == key), None)
    entry = format_entry(key, value)
    if span is None:
        lines[section.body_end:section.body_end] = entry
    else:
        lines[span.start:span.end] = entry
    return _join(lines)


def _comment_start(lines: list[str], start: int, floor: int) -> int:
    """Extend `start` upwards over comment lines directly above it."""
    while start - 1 > floor and lines[start - 1].lstrip().startswith(("#", ";")):
        start -= 1
    return start


def delete_key(text: str, group: str, key: str) -> str:
    """Remove a key, its continuation lines and the comment right above it."""
    lines = text.split("\n")
    section = _find(locate(lines), group)
    span = next((s for s in section.keys if s.key == key), None) if section else None
    if section is None or span is None:
        raise SecretsError(f"no key {key} in [{group}]")
    start = _comment_start(lines, span.start, section.header)
    del lines[start:span.end]
    return _join(lines)


def delete_group(text: str, group: str) -> str:
    """Remove a group header and its keys.

    Comments after its last key are kept: they usually describe the next
    group.
    """
    lines = text.split("\n")
    section = _find(locate(lines), group)
    if section is None:
        raise SecretsError(f"no group [{group}]")
    del lines[section.header:section.body_end]
    return _join(lines)


def rename_group(text: str, old: str, new: str) -> str:
    """Rename a group header; its keys and comments stay."""
    _check_names(new)
    lines = text.split("\n")
    sections = locate(lines)
    section = _find(sections, old)
    if section is None:
        raise SecretsError(f"no group [{old}]")
    if _find(sections, new) is not None:
        raise SecretsError(f"[{new}] already exists")
    lines[section.header] = f"[{new}]"
    return _join(lines)


def add_group(text: str, group: str) -> str:
    """Add an empty group at the end."""
    _check_names(group)
    lines = text.split("\n") if text else []
    if _find(locate(lines), group) is not None:
        raise SecretsError(f"[{group}] already exists")
    return _join(_ensure_section(lines, group))


# ---------------------------------------------------------------------------
# Agent-safe commands
# ---------------------------------------------------------------------------

def describe(value: str) -> str:
    """Say what a value looks like without showing it."""
    if not value:
        return "empty"
    lines = value.count("\n") + 1
    shape = f"set ({len(value)} chars" + (f", {lines} lines)" if lines > 1 else ")")
    if not is_redactable(value):
        shape += " — short: not redacted from output"
    return shape


def load_manifest(binding: Binding) -> dict[str, dict]:
    """Return {workspace-relative path: {"groups", "written"}}."""
    try:
        data = json.loads(binding.manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def list_lines(binding: Binding, only: list[str] | None = None) -> list[str]:
    """Render `secrets list`."""
    groups = load_groups(binding)
    shown = [g for g in groups if not only or g in only]
    missing = [g for g in only or [] if g not in groups]
    keys = sum(len(groups[g]) for g in shown)
    empty = sum(1 for g in shown for v in groups[g].values() if not v)
    out = [
        f"STORE={binding.workspace_id} GROUPS={len(shown)} KEYS={keys} "
        f"EMPTY={empty}"
    ]
    for group in shown:
        parents = [p for p in parent_chain(group)[:-1] if p in groups]
        inherits = f"  (inherits {', '.join(parents)})" if parents else ""
        out.append(f"[{group}]{inherits}")
        if not groups[group]:
            out.append("  (no keys)")
        width = max((len(k) for k in groups[group]), default=0)
        for key, value in groups[group].items():
            flag = "" if KEY_RE.fullmatch(key) else "  (not a variable name)"
            out.append(f"  {key:<{width}}  {describe(value)}{flag}")
    out += [f"NO_GROUP={name}" for name in missing]
    for path, info in load_manifest(binding).items():
        groups_of = info.get("groups", "?")
        out.append(f"FILE={path} (from [{groups_of}]; read with `secrets cat`)")
    return out


def check_lines(
    binding: Binding, spec: str, keys: list[str]
) -> tuple[list[str], bool]:
    """Render `secrets check`; return (lines, every key filled)."""
    values = resolve(load_groups(binding), spec)
    wanted = list(dict.fromkeys(keys)) or list(values)
    out, ok = [], True
    for key in wanted:
        if key not in values:
            out.append(f"MISSING {key}")
            ok = False
        elif not values[key]:
            out.append(f"EMPTY   {key}")
            ok = False
        else:
            out.append(f"OK      {key} {describe(values[key]).removeprefix('set ')}")
    if not wanted:
        out.append(f"(no keys in [{spec}])")
        ok = False
    out.append(f"STATUS={'PASS' if ok else 'FAIL'} KEYS={len(wanted)}")
    return out, ok


def require(binding: Binding, group: str, keys: list[str], note: str = "") -> list[str]:
    """Add placeholders for keys the agent needs; render the result.

    A key a parent group already fills is not added — the placeholder
    would add nothing — and the report says where the value comes from.
    """
    text = read_store_text(binding)
    groups = parse_store(text)
    own = groups.get(group, {})
    from_parents = {
        key: value
        for parent in parent_chain(group)[:-1]
        for key, value in groups.get(parent, {}).items()
        if value
    }
    keys = list(dict.fromkeys(keys))
    inherited = [k for k in keys if k not in own and k in from_parents]
    wanted = [k for k in keys if k not in inherited]
    added: list[str] = []
    existing: list[str] = []
    if wanted:
        text_after, added, existing = add_keys(text, group, wanted, note)
        if text_after != text:
            write_store_text(binding, text_after)
        own = parse_store(text_after).get(group, {})
    out = [f"ADDED     {key}" for key in added]
    out += [f"EXISTS    {key} ({describe(own.get(key, ''))})" for key in existing]
    out += [f"INHERITED {key} (filled by a parent group)" for key in inherited]
    to_fill = [k for k in added + existing if not own.get(k)]
    if to_fill:
        out.append(
            f"FILL={len(to_fill)} in [{group}] — ask the user to run "
            f"`{AGENT_HINT} edit` (or `manage`) in a terminal, fill "
            f"{', '.join(to_fill)}, and tell you when done. Never ask for the "
            "values in the chat."
        )
    else:
        out.append(f"FILL=0 — every requested key in [{group}] is filled")
    return out


def _pump(source, sink, secrets_map: dict[str, str]) -> None:
    """Copy a child's output line by line with stored values redacted."""
    for raw in iter(source.readline, b""):
        text = raw.decode("utf-8", errors="replace")
        sink.write(secret_guard.redact_text(text, set(secrets_map)))
        sink.flush()
    source.close()


def run_command(
    binding: Binding,
    spec: str,
    command: list[str],
    file_keys: list[str] | None = None,
    stdin_key: str | None = None,
    stdout=None,
    stderr=None,
) -> int:
    """Run `command` with the group's values in its environment.

    Values never appear on the command line: a tool that needs a file gets
    `{file:KEY}` replaced by the path of a private temporary file (also in
    `$KEY_FILE`), deleted when the command ends. All child output passes
    through redaction of every stored value.
    """
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        raise SecretsError("no command given — `secrets run GROUP -- <command>`")
    groups = load_groups(binding)
    values = resolve(groups, spec)
    bad = [key for key in values if not KEY_RE.fullmatch(key)]
    if bad:
        raise SecretsError(f"not environment variable names: {', '.join(bad)}")
    for key in list(file_keys or []) + ([stdin_key] if stdin_key else []):
        if not values.get(key):
            raise SecretsError(f"{key} is not filled in [{spec}]")
    empty = [key for key, value in values.items() if not value]
    env = dict(os.environ)
    env.update({key: value for key, value in values.items() if value})
    secrets_map = redaction_map(groups)

    temp_dir: Path | None = None
    try:
        replacements: dict[str, str] = {}
        if file_keys:
            _private_dir(binding.directory / TMP_DIRNAME)
            temp_dir = Path(tempfile.mkdtemp(dir=binding.directory / TMP_DIRNAME))
            for key in file_keys:
                value = values[key]
                path = temp_dir / key
                write_private(path, value + ("\n" if "\n" in value else ""))
                env[f"{key}_FILE"] = str(path)
                replacements[f"{{file:{key}}}"] = str(path)
        argv = []
        for arg in command:
            for placeholder, path in replacements.items():
                arg = arg.replace(placeholder, path)
            if "{file:" in arg:
                raise SecretsError(
                    "a `{file:KEY}` placeholder names a key not passed with --file"
                )
            argv.append(arg)
        count = len(values) - len(empty)
        plural = "" if count == 1 else "s"
        note = f"secrets: running with {count} key{plural} from [{spec}]"
        stderr.write(note + " (output redacted)\n")
        if empty:
            stderr.write(f"secrets: not filled in, left unset: {', '.join(empty)}\n")
        stderr.flush()
        try:
            child = subprocess.Popen(
                argv,
                env=env,
                stdin=subprocess.PIPE if stdin_key else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError:
            raise SecretsError(f"command not found: {argv[0]}") from None
        pumps = [
            threading.Thread(target=_pump, args=(child.stdout, stdout, secrets_map)),
            threading.Thread(target=_pump, args=(child.stderr, stderr, secrets_map)),
        ]
        for pump in pumps:
            pump.daemon = True
            pump.start()
        if stdin_key and child.stdin is not None:
            try:
                child.stdin.write(values[stdin_key].encode("utf-8"))
                child.stdin.close()
            except BrokenPipeError:
                pass
        try:
            code = child.wait()
        except KeyboardInterrupt:
            code = child.wait()
        for pump in pumps:
            pump.join()
        return code
    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)


def _dotenv_quote(value: str) -> str:
    if value and re.fullmatch(r"[A-Za-z0-9_./:@+,-]+", value):
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def _properties_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")
        .replace("\t", "\\t")
    )


def render_block(spec: str, values: dict[str, str], fmt: str) -> list[str]:
    """Render the managed block `env-file` writes."""
    lines = [BLOCK_OPEN.format(spec), BLOCK_WARNING]
    for key, value in values.items():
        if not value:
            continue
        if fmt == "properties":
            lines.append(f"{key}={_properties_escape(value)}")
        else:
            lines.append(f"{key}={_dotenv_quote(value)}")
    lines.append(BLOCK_CLOSE.format(spec))
    return lines


def merge_block(existing: str, block: list[str], spec: str) -> tuple[str, list[str]]:
    """Put `block` in place of the old block for `spec`, or append it.

    Returns the new text and the keys also assigned outside any managed
    block (the app may read either copy).
    """
    lines = existing.split("\n") if existing else []
    if lines and lines[-1] == "":
        lines.pop()
    opener, closer = BLOCK_OPEN.format(spec), BLOCK_CLOSE.format(spec)
    if opener in lines and closer in lines[lines.index(opener):]:
        start = lines.index(opener)
        end = lines.index(closer, start) + 1
        lines[start:end] = block
    else:
        lines += ([""] if lines and lines[-1].strip() else []) + block
    outside, inside = [], False
    for line in lines:
        if line.startswith("# >>> workspace secrets:"):
            inside = True
        elif line.startswith("# <<< workspace secrets:"):
            inside = False
        elif not inside and (match := ASSIGNMENT_RE.match(line)):
            outside.append(match[1])
    keys = {ASSIGNMENT_RE.match(line)[1] for line in block if ASSIGNMENT_RE.match(line)}
    return "\n".join(lines) + "\n", sorted(set(outside) & keys)


def _display(binding: Binding, path: Path) -> str:
    """A path relative to the workspace when it is inside it."""
    try:
        return path.relative_to(binding.root).as_posix()
    except ValueError:
        return str(path)


def _enclosing_repo(path: Path, root: Path) -> Path | None:
    for parent in path.parents:
        if parent == root or root not in parent.parents:
            return None
        if (parent / ".git").exists():
            return parent
    return None


def _workspace_path(binding: Binding, raw: str) -> Path:
    path = Path(raw).expanduser()
    path = path if path.is_absolute() else Path.cwd() / path
    return path.parent.resolve() / path.name


def is_git_ignored(repo: Path, path: Path) -> bool:
    """True when git would neither track nor commit `path` in `repo`."""
    result = subprocess.run(
        ["git", "-C", str(repo), "check-ignore", "-q", str(path)],
        capture_output=True,
    )
    return result.returncode == 0


def write_env_file(
    binding: Binding, spec: str, raw_path: str, fmt: str | None = None
) -> list[str]:
    """Write the group's values into a git-ignored file in a workspace repo."""
    path = _workspace_path(binding, raw_path)
    root = binding.root
    if root not in path.parents:
        raise SecretsError(f"{raw_path} is outside the workspace {root}")
    repo = _enclosing_repo(path, root)
    if repo is None:
        raise SecretsError(
            f"{raw_path} is not inside a git repository of this workspace"
        )
    if path.is_dir():
        raise SecretsError(f"{raw_path} is a directory")
    if not is_git_ignored(repo, path):
        relative = path.relative_to(repo).as_posix()
        raise SecretsError(
            f"{relative} is not ignored by git in {repo.name} (or is tracked) — "
            f"add it to {repo.name}/.gitignore first, so it can never be "
            "committed"
        )
    values = resolve(load_groups(binding), spec)
    fmt = fmt or ("properties" if path.suffix == ".properties" else "env")
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    new_text, duplicates = merge_block(existing, render_block(spec, values, fmt), spec)
    if path.is_file():
        mode = path.stat().st_mode & 0o777
        write_private(path, new_text)
        if sys.platform != "win32":
            path.chmod(mode)
    else:
        write_private(path, new_text)
    relative = path.relative_to(root).as_posix()
    manifest = load_manifest(binding)
    manifest[relative] = {"groups": spec, "written": _now()}
    _private_dir(binding.directory)
    write_private(binding.manifest, json.dumps(manifest, indent=2))
    protected = protect_paths(
        root, [f"Read(/{relative})"], [f"./{relative}"]
    )
    written = [k for k, v in values.items() if v]
    empty = [k for k, v in values.items() if not v]
    out = [f"WROTE={relative} GROUPS={spec} FORMAT={fmt} KEYS={len(written)}"]
    if written:
        out.append(f"KEYS: {', '.join(written)}")
    if empty:
        out.append(f"SKIPPED (not filled in): {', '.join(empty)}")
    if duplicates:
        out.append(
            "WARNING: also assigned outside the managed block (the app may read "
            f"either copy): {', '.join(duplicates)}"
        )
    out += protected
    out.append(f"Read it only with `{AGENT_HINT} cat {relative}` or `check-file`.")
    return out


def _unquote_assignment(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        inner = value[1:-1]
        return re.sub(
            r"\\(.)",
            lambda m: {"n": "\n", "r": "\r", "t": "\t"}.get(m[1], m[1]),
            inner,
        )
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1]
    if " #" in value:
        value = value.split(" #", 1)[0].rstrip()
    return value


def check_file_lines(binding: Binding, raw_path: str) -> list[str]:
    """Compare a dotenv / properties file's keys with the store."""
    path = _workspace_path(binding, raw_path)
    if not path.is_file():
        raise SecretsError(f"no file {raw_path}")
    groups = load_groups(binding)
    relative = _display(binding, path)
    info = load_manifest(binding).get(relative)
    expected = resolve(groups, info["groups"]) if info else {}
    by_name: dict[str, set[str]] = {}
    for values in groups.values():
        for key, value in values.items():
            if value:
                by_name.setdefault(key, set()).add(value)
    out = [f"FILE={relative}" + (f" (from [{info['groups']}])" if info else "")]
    seen: set[str] = set()
    text = path.read_text(encoding="utf-8", errors="replace")
    for number, line in enumerate(text.split("\n"), 1):
        match = ASSIGNMENT_RE.match(line)
        if not match or line.lstrip().startswith(("#", "!")):
            continue
        key, value = match[1], _unquote_assignment(match[2])
        seen.add(key)
        if not value:
            state = "EMPTY"
        elif key in expected:
            state = "MATCH" if value == expected[key] else "DIFFERS from the store"
        elif key in by_name:
            state = "MATCH" if value in by_name[key] else "DIFFERS from the store"
        else:
            state = "NOT IN STORE"
        size = f" ({len(value)} chars)" if value else ""
        out.append(f"  line {number}: {key} {state}{size}")
    for key, value in expected.items():
        if value and key not in seen:
            out.append(f"  MISSING {key} (in the store, not in the file)")
    return out


def cat_text(binding: Binding, raw_path: str) -> str:
    """Return a text file with every stored value redacted."""
    path = _workspace_path(binding, raw_path)
    if not path.is_file():
        raise SecretsError(f"no file {raw_path}")
    data = path.read_bytes()
    if b"\0" in data[:8192]:
        raise SecretsError(f"{raw_path} is a binary file")
    text = data.decode("utf-8", errors="replace")
    return secret_guard.redact_text(text, set(redaction_map(load_groups(binding))))


def _finder(secrets_map: dict[str, str]) -> re.Pattern[str] | None:
    if not secrets_map:
        return None
    ordered = sorted(secrets_map, key=len, reverse=True)
    return re.compile("|".join(re.escape(s) for s in ordered))


def scan_paths(binding: Binding, raw_paths: list[str]) -> tuple[list[str], int]:
    """Find stored values in files and directories (`.git` skipped)."""
    secrets_map = redaction_map(load_groups(binding))
    finder = _finder(secrets_map)
    findings: list[str] = []
    files = 0
    for raw in raw_paths:
        start = _workspace_path(binding, raw)
        if not start.exists():
            raise SecretsError(f"no such path: {raw}")
        candidates = [start] if start.is_file() else sorted(
            p for p in start.rglob("*") if p.is_file() and ".git" not in p.parts
        )
        for path in candidates:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:8192]:
                continue
            files += 1
            if finder is None:
                continue
            text = data.decode("utf-8", errors="replace")
            for number, line in enumerate(text.split("\n"), 1):
                for match in finder.finditer(line):
                    findings.append(
                        f"FINDING={_display(binding, path)}:{number} | "
                        f"{secrets_map[match[0]]}"
                    )
    return findings, files


def parse_staged_diff(diff: str) -> list[tuple[str, int, str]]:
    """Return (file, new line number, text) for each added line of a diff."""
    added: list[tuple[str, int, str]] = []
    current, number = "", 0
    for line in diff.split("\n"):
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            number = int(match[1]) if match else 0
        elif line.startswith("+") and not line.startswith("+++"):
            added.append((current, number, line[1:]))
            number += 1
        elif not line.startswith("-"):
            number += 1 if line.startswith(" ") else 0
    return added


def scan_staged(binding: Binding, repo_raw: str) -> tuple[list[str], int]:
    """Find stored values in the lines a repo's staged diff adds."""
    repo = _workspace_path(binding, repo_raw)
    if not (repo / ".git").exists():
        raise SecretsError(f"{repo_raw} is not a git repository")
    result = subprocess.run(
        ["git", "-C", str(repo), "diff", "--cached", "--no-color", "--no-ext-diff",
         "-U0"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise SecretsError(f"git diff --cached failed in {repo_raw}")
    secrets_map = redaction_map(load_groups(binding))
    finder = _finder(secrets_map)
    added = parse_staged_diff(result.stdout)
    findings = []
    if finder is not None:
        for name, number, text in added:
            for match in finder.finditer(text):
                findings.append(
                    f"FINDING={repo.name}/{name}:{number} | {secrets_map[match[0]]}"
                )
    return findings, len({name for name, _, _ in added})


# ---------------------------------------------------------------------------
# Claude Code permission rules
# ---------------------------------------------------------------------------

def protect_paths(
    root: Path, read_rules: list[str], sandbox_paths: list[str]
) -> list[str]:
    """Add deny rules to the workspace's `.claude/settings.json`.

    `read_rules` go to `permissions.deny` (`Read(/rel)` is relative to the
    workspace root, `Read(//abs)` absolute); they block Claude Code's Read,
    Grep and Glob tools and are enforced in every permission mode.
    `sandbox_paths` go to `sandbox.filesystem.denyRead` (`./rel` relative,
    `/abs` absolute), which blocks shell commands when the sandbox is on.
    Existing entries are kept; a broken file is reported, not rewritten.
    """
    settings_path = root / ".claude" / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        settings = {}
    except (OSError, ValueError):
        return [
            "NOTE: .claude/settings.json is not valid JSON — deny rules not added"
        ]
    if not isinstance(settings, dict):
        return [
            "NOTE: .claude/settings.json is not a JSON object — deny rules not added"
        ]
    deny = settings.setdefault("permissions", {}).setdefault("deny", [])
    deny_read = (
        settings.setdefault("sandbox", {})
        .setdefault("filesystem", {})
        .setdefault("denyRead", [])
    )
    if not isinstance(deny, list) or not isinstance(deny_read, list):
        return [
            "NOTE: unexpected shape in .claude/settings.json — deny rules not added"
        ]
    added = [rule for rule in read_rules if rule not in deny]
    added_sandbox = [p for p in sandbox_paths if p not in deny_read]
    if not added and not added_sandbox:
        return []
    deny.extend(added)
    deny_read.extend(added_sandbox)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(
        json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    shown = ", ".join(added or added_sandbox)
    return [f"PROTECTED: .claude/settings.json deny rule added: {shown}"]


def protect_store(root: Path, store_root: Path) -> list[str]:
    """Deny Claude Code reads of the whole store from this workspace."""
    if sys.platform == "win32":
        return []
    absolute = store_root.expanduser().resolve().as_posix()
    return protect_paths(root, [f"Read(/{absolute}/**)"], [absolute])


# ---------------------------------------------------------------------------
# Human-only commands
# ---------------------------------------------------------------------------

def is_interactive() -> bool:
    """True when a person is at the terminal (stdin and stdout are TTYs)."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def editor_command(path: Path) -> list[str]:
    """Return nvim or vim, set to leave no plaintext copy behind.

    `-n` writes no swap file and `-i NONE` no viminfo / shada (which would
    keep yanked values); backup and undo files are switched off too, and so
    is auto-indent.
    """
    flags = "set nobackup nowritebackup noundofile"
    # After the user's vimrc: autoindent would indent a line typed below a
    # multi-line value, silently making it part of that value.
    plain = ["-c", "setlocal noautoindent nosmartindent nocindent indentexpr="]
    if shutil.which("nvim"):
        return ["nvim", "-n", "-i", "NONE", "--cmd", f"{flags} shada=", *plain,
                str(path)]
    if shutil.which("vim"):
        return ["vim", "-n", "-i", "NONE", "--cmd", f"{flags} viminfo=", *plain,
                str(path)]
    if sys.platform == "win32":
        return ["notepad", str(path)]
    raise SecretsError("neither nvim nor vim is installed — install one of them")


def summary_line(binding: Binding) -> str:
    """One line saying what the store holds, without values."""
    groups = load_groups(binding)
    keys = sum(len(v) for v in groups.values())
    empty = sum(1 for v in groups.values() for value in v.values() if not value)
    return f"{len(groups)} groups, {keys} keys, {empty} empty"


def cmd_edit(binding: Binding, lang: str = "en") -> int:
    """Open the store in an editor, then check that it still parses."""
    if not binding.file.exists():
        create_store(binding.root, binding.store_root, binding.workspace_id, lang)
    subprocess.run(editor_command(binding.file))
    if sys.platform != "win32" and binding.file.exists():
        binding.file.chmod(0o600)
    try:
        print(f"Saved: {summary_line(binding)}.")
    except SecretsError as exc:
        print(f"Problem: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_set(binding: Binding, group: str, key: str) -> int:
    """Prompt for one value without echo and store it."""
    _check_names(group, [key])
    value = getpass.getpass(f"Value for [{group}] {key} (hidden, Enter to cancel): ")
    if not value:
        print("Nothing entered; nothing changed.")
        return 0
    text = read_store_text(binding)
    parse_store(text)  # refuse to edit a file that no longer parses
    write_store_text(binding, set_value(text, group, key, value))
    print(f"Saved [{group}] {key} ({len(value)} chars).")
    return 0


def is_claimed(store_root: Path, store_id: str, but: Path | None = None) -> str:
    """Return a live workspace path (other than `but`) using `store_id`, or ""."""
    entry = load_index(store_root)["workspaces"].get(store_id) or {}
    skip = str(but.resolve()) if but else ""
    for path in entry.get("paths") or []:
        if path != skip and _id_at(path) == store_id:
            return path
    return ""


def orphaned_store_for(root: Path, store_root: Path) -> str | None:
    """Return the store last used at `root` that no live workspace claims.

    A workspace whose `fullstack.json` lost its `secrets_id` (the file was
    deleted or rewritten) gets its store back on the next init instead of a
    new empty one. Among several, the most recently used wins.
    """
    here = str(root.resolve())
    found = []
    for store_id, entry in load_index(store_root)["workspaces"].items():
        if not ID_RE.fullmatch(store_id) or here not in (entry.get("paths") or []):
            continue
        if not (store_root / store_id / STORE_FILENAME).is_file():
            continue
        if is_claimed(store_root, store_id):
            continue
        found.append((str(entry.get("last_used", "")), store_id))
    return max(found)[1] if found else None


def attach_store(binding: Binding, store_id: str) -> Binding:
    """Make this workspace use an existing store that no live workspace claims.

    For a store whose workspace was moved after losing its `fullstack.json`:
    path matching cannot find it, so the user picks it in `secrets manage`.
    The workspace's previous store is kept; the user may delete it there.
    """
    if not ID_RE.fullmatch(store_id) or not (binding.store_root / store_id).is_dir():
        raise SecretsError("no such store")
    owner = is_claimed(binding.store_root, store_id, but=binding.root)
    if owner:
        raise SecretsError(f"that store belongs to {owner}")
    config = load_config(binding.root)
    config[SECRETS_ID_KEY] = store_id
    save_config(binding.root, config)
    index = load_index(binding.store_root)
    here = str(binding.root)
    old = index["workspaces"].get(binding.workspace_id)
    if old is not None:
        old["paths"] = [p for p in old.get("paths", []) if p != here]
    entry = index["workspaces"].setdefault(store_id, {"created": _now()})
    entry["paths"] = [here]
    entry["last_used"] = _now()
    save_index(binding.store_root, index)
    return Binding(binding.root, binding.store_root, store_id)


@dataclass(frozen=True)
class StoreInfo:
    """What a store holds and who uses it — never a value."""

    store_id: str
    paths: tuple[str, ...]
    owner: str  # a live workspace whose fullstack.json names this store, or ""
    groups: int
    keys: int
    empty: int
    files: int  # files `env-file` wrote from it
    last_used: str
    error: str = ""


def store_infos(store_root: Path) -> list[StoreInfo]:
    """Describe every store: those in the index and stray directories."""
    index = load_index(store_root)["workspaces"]
    ids = [i for i in index if ID_RE.fullmatch(i)]
    if store_root.is_dir():
        ids += sorted(
            d.name for d in store_root.iterdir()
            if d.is_dir() and ID_RE.fullmatch(d.name) and d.name not in index
        )
    infos = []
    for store_id in ids:
        entry = index.get(store_id) or {}
        directory = store_root / store_id
        error = ""
        try:
            text = (directory / STORE_FILENAME).read_text(encoding="utf-8")
            groups = parse_store(text)
        except FileNotFoundError:
            groups = {}
        except (OSError, UnicodeDecodeError, SecretsError):
            groups, error = {}, "the store file has an error"
        try:
            files = json.loads((directory / FILES_MANIFEST).read_text("utf-8"))
        except (OSError, ValueError):
            files = {}
        infos.append(
            StoreInfo(
                store_id,
                tuple(entry.get("paths") or []),
                is_claimed(store_root, store_id),
                len(groups),
                sum(len(v) for v in groups.values()),
                sum(1 for v in groups.values() for x in v.values() if not x),
                len(files) if isinstance(files, dict) else 0,
                str(entry.get("last_used", ""))[:10],
                error,
            )
        )
    return infos


def strip_managed_blocks(text: str) -> str:
    """Remove every block `env-file` wrote, keeping the user's own lines."""
    kept, inside = [], False
    for line in text.split("\n"):
        if line.startswith("# >>> workspace secrets:"):
            inside = True
        elif line.startswith("# <<< workspace secrets:"):
            inside = False
        elif not inside:
            kept.append(line)
    return _join(kept)


def clean_written_file(path: Path) -> str:
    """Take the stored values out of a file `env-file` wrote; say what happened."""
    if not path.is_file():
        return "already gone"
    text = path.read_text(encoding="utf-8", errors="replace")
    if "# >>> workspace secrets:" not in text:
        return "no secrets block, left as is"
    cleaned = strip_managed_blocks(text)
    if not cleaned.strip():
        path.unlink()
        return "deleted (it held only secrets)"
    mode = path.stat().st_mode & 0o777
    write_private(path, cleaned)
    if sys.platform != "win32":
        path.chmod(mode)
    return "secrets block removed, your lines kept"


def purge_store(store_root: Path, store_id: str) -> list[str]:
    """Delete a store and the values `env-file` copied into workspace files.

    The workspace keeps its `secrets_id`: the next `fullstack-init` there
    creates a new, empty store under the same id. Nothing deleted here can
    be recovered.
    """
    if not ID_RE.fullmatch(store_id):
        raise SecretsError("not a store id")
    directory = store_root / store_id
    index = load_index(store_root)
    entry = index["workspaces"].get(store_id) or {}
    try:
        manifest = json.loads((directory / FILES_MANIFEST).read_text("utf-8"))
    except (OSError, ValueError):
        manifest = {}
    out = []
    for relative in manifest if isinstance(manifest, dict) else {}:
        bases = [Path(p) for p in entry.get("paths") or [] if Path(p).is_dir()]
        for base in bases:
            target = (base / relative).resolve()
            if base.resolve() in target.parents:
                out.append(f"{target}: {clean_written_file(target)}")
                break
        else:
            out.append(f"{relative}: workspace not found, check it by hand")
    shutil.rmtree(directory, ignore_errors=True)
    index["workspaces"].pop(store_id, None)
    save_index(store_root, index)
    return out


def split_store(binding: Binding, mode: str) -> Binding:
    """Give a copied workspace its own store: `copy` the values or start `empty`.

    `share` keeps one store for both paths and silences the warning.
    """
    index = load_index(binding.store_root)
    entry = index["workspaces"].setdefault(binding.workspace_id, {"paths": []})
    here = str(binding.root)
    if mode == "share":
        if here not in entry["paths"]:
            entry["paths"].append(here)
        save_index(binding.store_root, index)
        return binding
    new_id = new_workspace_id()
    config = load_config(binding.root)
    config[SECRETS_ID_KEY] = new_id
    save_config(binding.root, config)
    entry["paths"] = [p for p in entry.get("paths", []) if p != here]
    save_index(binding.store_root, index)
    new = Binding(binding.root, binding.store_root, new_id)
    create_store(binding.root, binding.store_root, new_id)
    if mode == "copy" and binding.file.exists():
        write_store_text(new, read_store_text(binding))
    return new


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    """Return the `workspace.py secrets` argument parser."""
    parser = argparse.ArgumentParser(
        prog="workspace.py secrets",
        description=(
            "Credentials an agent uses without reading them. Values live "
            "outside the workspace and are never printed."
        ),
    )
    sub = parser.add_subparsers(dest="cmd", metavar="<command>")
    p = sub.add_parser("list", help="groups, keys, set/empty, lengths")
    p.add_argument("groups", nargs="*")
    p = sub.add_parser("check", help="exit 0 when every key is filled")
    p.add_argument("groups", help="GROUP or GROUP,GROUP")
    p.add_argument("keys", nargs="*")
    p = sub.add_parser("require", help="add empty placeholders for the user")
    p.add_argument("group")
    p.add_argument("keys", nargs="+")
    p.add_argument("--note", default="", help="comment above the new keys")
    p = sub.add_parser("run", help="run a command with values as env vars")
    p.add_argument("groups", help="GROUP or GROUP,GROUP")
    p.add_argument(
        "--file", action="append", default=[], metavar="KEY",
        help="also write KEY to a temp file: {file:KEY} in the command, $KEY_FILE",
    )
    p.add_argument("--stdin", metavar="KEY", help="send KEY's value on stdin")
    p.epilog = "The command follows `--`: secrets run GROUP [--file KEY] -- CMD..."
    p = sub.add_parser("env-file", help="write values into a git-ignored file")
    p.add_argument("groups", help="GROUP or GROUP,GROUP")
    p.add_argument("path")
    p.add_argument("--format", choices=["env", "properties"])
    p = sub.add_parser("check-file", help="compare a file's keys with the store")
    p.add_argument("path")
    p = sub.add_parser("cat", help="print files with stored values redacted")
    p.add_argument("paths", nargs="+")
    p = sub.add_parser("scan", help="find stored values in files or staged changes")
    p.add_argument("paths", nargs="*")
    p.add_argument("--staged", metavar="REPO")
    sub.add_parser("manage", help="(terminal) browse, set and delete secrets")
    p = sub.add_parser("set", help="(terminal) enter one value, hidden")
    p.add_argument("group")
    p.add_argument("key")
    sub.add_parser("edit", help="(terminal) open the store in nvim / vim")
    return parser


HUMAN_COMMANDS = ("manage", "set", "edit")


def _guard_own_output(binding: Binding) -> None:
    """Redact stored values from everything this process prints."""
    try:
        groups = load_groups(binding)
    except SecretsError:
        return
    secret_guard.register(*redaction_map(groups))
    secret_guard.install(())


def main(argv: list[str], root: Path, store_root: Path | None = None) -> int:
    """Run one `secrets` command for the workspace at `root`."""
    parser = build_parser()
    command: list[str] = []
    asks_help = any(arg in ("-h", "--help") for arg in argv[:2])
    if argv[:1] == ["run"] and not asks_help:
        if "--" not in argv:
            print(
                "Error: put the command after `--`: "
                "secrets run GROUP [--file KEY] [--stdin KEY] -- <command>",
                file=sys.stderr,
            )
            return 2
        split = argv.index("--")
        argv, command = argv[:split], argv[split + 1:]
    args = parser.parse_args(argv)
    args.command = command
    if args.cmd is None:
        parser.print_help()
        return 0
    if args.cmd in HUMAN_COMMANDS and not is_interactive():
        print(f"Error: {NO_TTY.format(args.cmd, args.cmd)}", file=sys.stderr)
        return 2
    try:
        binding = bind(root, store_root)
        for warning in binding.warnings:
            print(f"WARNING: {warning}", file=sys.stderr)
        if args.cmd not in HUMAN_COMMANDS:
            _guard_own_output(binding)
        return _dispatch(args, binding)
    except (SecretsError, WorkspaceConfigError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


def _dispatch(args: argparse.Namespace, binding: Binding) -> int:
    if args.cmd == "list":
        print("\n".join(list_lines(binding, args.groups)))
        return 0
    if args.cmd == "check":
        lines, ok = check_lines(binding, args.groups, args.keys)
        print("\n".join(lines))
        return 0 if ok else 1
    if args.cmd == "require":
        print("\n".join(require(binding, args.group, args.keys, args.note)))
        return 0
    if args.cmd == "run":
        return run_command(binding, args.groups, args.command, args.file, args.stdin)
    if args.cmd == "env-file":
        print("\n".join(write_env_file(binding, args.groups, args.path, args.format)))
        return 0
    if args.cmd == "check-file":
        print("\n".join(check_file_lines(binding, args.path)))
        return 0
    if args.cmd == "cat":
        for path in args.paths:
            sys.stdout.write(cat_text(binding, path))
        return 0
    if args.cmd == "scan":
        if bool(args.paths) == bool(args.staged):
            raise SecretsError("give either paths or --staged REPO")
        if args.staged:
            findings, files = scan_staged(binding, args.staged)
        else:
            findings, files = scan_paths(binding, args.paths)
        print("\n".join(findings + [
            f"STATUS={'FAIL' if findings else 'PASS'} FILES={files} "
            f"FINDINGS={len(findings)}"
        ]))
        return 1 if findings else 0
    lang = str(load_config(binding.root).get("readme_lang") or "en")
    if args.cmd == "edit":
        return cmd_edit(binding, lang)
    if args.cmd == "set":
        return cmd_set(binding, args.group, args.key)
    from secrets_tui import run_manage  # noqa: E402 — curses only when needed
    return run_manage(binding)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], Path.cwd()))
