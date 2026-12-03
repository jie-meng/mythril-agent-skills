#!/usr/bin/env python3
"""Trello REST API client for common developer workflows.

Required environment variables:
  TRELLO_API_KEY   — API key of a Trello Power-Up/app
  TRELLO_API_TOKEN — user token authorizing access to your Trello account

Both credentials are sent as query parameters on every request. Uses only
Python 3.10+ standard library (zero dependencies).
Get credentials: https://trello.com/app-key
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import platform
import re
import ssl
import sys
import unicodedata
import urllib.error
import urllib.request
import uuid
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from secret_guard import guard_args, install as install_secret_guard  # noqa: E402

BASE_URL = "https://api.trello.com/1"
KEY_ENV = "TRELLO_API_KEY"
TOKEN_ENV = "TRELLO_API_TOKEN"
CRED_URL = "https://trello.com/app-key"

CRED_HELP = f"""Get Trello credentials:
  1. Log in and open {CRED_URL}
  2. Create an app, then in its API Key section click 'Generate a new API Key'
  3. Click the 'Token' link, allow access, and copy the user token
Then set: export {KEY_ENV}=... and export {TOKEN_ENV}=..."""

_ID24_RE = re.compile(r"^[0-9a-fA-F]{24}$")
_SHORT_RE = re.compile(r"^[0-9A-Za-z]{8}$")
_URL_SHORT_RE = re.compile(r"/(?:c|b)/([0-9A-Za-z]{8})(?:/|$)")
_CARD_URL_RE = re.compile(r"/c/[0-9A-Za-z]{8}(?:/|$)")
_NAME_TOKEN_RE = re.compile(r"[^\W_]+")

# A top score at or above this, with a clear lead over the runner-up, counts
# as one confident match; anything weaker must be confirmed with the user.
MATCH_CONFIDENT = 70
MATCH_MIN = 40
MATCH_LEAD = 15


# ---------------------------------------------------------------------------
# Auth / HTTP
# ---------------------------------------------------------------------------


def _create_ssl_context() -> ssl.SSLContext | None:
    """Build an SSL context respecting enterprise network configuration."""
    if os.environ.get("SSL_NO_VERIFY", "").strip() == "1":
        return ssl._create_unverified_context()
    cert_file = (
        os.environ.get("SSL_CERT_FILE", "")
        or os.environ.get("CURL_CA_BUNDLE", "")
        or os.environ.get("REQUESTS_CA_BUNDLE", "")
    ).strip()
    if cert_file:
        return ssl.create_default_context(cafile=cert_file)
    return None


def get_credentials() -> tuple[str, str]:
    """Return (TRELLO_API_KEY, TRELLO_API_TOKEN); never print either value."""
    api_key = os.environ.get(KEY_ENV, "").strip()
    api_token = os.environ.get(TOKEN_ENV, "").strip()
    missing = [name for name, value in ((KEY_ENV, api_key), (TOKEN_ENV, api_token)) if not value]
    if missing:
        print(f"ERROR: {' and '.join(missing)} not set.", file=sys.stderr)
        print("", file=sys.stderr)
        print(CRED_HELP, file=sys.stderr)
        sys.exit(1)
    install_secret_guard((KEY_ENV, TOKEN_ENV))
    return api_key, api_token


def build_auth_params(api_key: str, api_token: str) -> dict[str, str]:
    """Return the two query parameters Trello uses for authentication."""
    return {"key": api_key, "token": api_token}


def trello_request(
    method: str,
    path: str,
    api_key: str,
    api_token: str,
    params: dict | None = None,
    data: dict | None = None,
) -> dict | list | None:
    """Make an authenticated request to the Trello REST API.

    Credentials are appended to the query string here; callers never pass them
    as CLI arguments. Error messages include only method and path, never the
    full URL (which contains both credentials).
    """
    guard_args(method=method, path=path, data=data)
    query = dict(params or {})
    query.update(build_auth_params(api_key, api_token))
    url = f"{BASE_URL}{path}?{urlencode(query)}"
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    return _send(req, method, path)


def trello_upload(
    path: str,
    api_key: str,
    api_token: str,
    fields: dict[str, str],
    filename: str,
    content: bytes,
    mime_type: str,
) -> dict | list | None:
    """POST a file as multipart/form-data (field name ``file``) to Trello.

    Credentials stay in the query string exactly as in trello_request; the
    multipart body carries only the file and the non-credential FIELDS.
    """
    guard_args(
        path=path,
        filename=filename,
        mime_type=mime_type,
        **{f"field_{k}": v for k, v in fields.items()},
    )
    query = build_auth_params(api_key, api_token)
    url = f"{BASE_URL}{path}?{urlencode(query)}"
    boundary = f"----mythril-trello-{uuid.uuid4().hex}"
    body = build_multipart(fields, "file", filename, content, mime_type, boundary)
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    return _send(req, "POST", path, timeout=120)


def _send(
    req: urllib.request.Request, method: str, path: str, timeout: int = 30
) -> dict | list | None:
    """Send REQ and decode JSON; on failure print method + path only and exit."""
    try:
        ctx = _create_ssl_context()
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        body_text = e.read().decode(errors="replace")
        print(f"ERROR: Trello API {e.code} {method} {path}: {body_text}", file=sys.stderr)
        if e.code == 401:
            print("HINT: the API key or token is invalid.", file=sys.stderr)
            print(CRED_HELP, file=sys.stderr)
        elif e.code == 403:
            print("HINT: the token lacks permission for this resource.", file=sys.stderr)
        elif e.code == 404:
            print("HINT: verify the ID and that the resource still exists.", file=sys.stderr)
        elif e.code == 429:
            print("HINT: rate limited. Respect Retry-After and retry.", file=sys.stderr)
        elif e.code == 400:
            print("HINT: check required fields and value formats.", file=sys.stderr)
        elif e.code == 413:
            print("HINT: file too large for this board's attachment limit.", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"ERROR: Network error: {e.reason}", file=sys.stderr)
        sys.exit(1)


class _StripAuthOnForeignRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but never forward Authorization off a Trello host.

    urllib copies every request header onto the redirected request, so a
    redirect to a signed storage URL would otherwise carry the credentials.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        target = urlsplit(newurl)
        if new is not None and (
            target.scheme != "https" or not is_trello_host(target.hostname or "")
        ):
            new.remove_header("Authorization")
        return new


def trello_download(url: str, dest: Path, api_key: str, api_token: str) -> int:
    """Stream an uploaded attachment into DEST; return the bytes written.

    Trello serves attachment files only with an ``Authorization: OAuth``
    header (query-string credentials are rejected). The header is built
    here and never printed; errors show only the URL path. The body is
    streamed in chunks so large videos are never held in memory.
    """
    guard_args(url=url, dest=str(dest))
    check_download_url(url)
    path = urlsplit(url).path
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", build_oauth_header(api_key, api_token))
    handlers: list = [_StripAuthOnForeignRedirect()]
    ctx = _create_ssl_context()
    if ctx is not None:
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    opener = urllib.request.build_opener(*handlers)
    partial = dest.with_name(dest.name + ".part")
    written = 0
    try:
        with opener.open(req, timeout=120) as resp, open(partial, "wb") as f:
            while chunk := resp.read(1024 * 1024):
                f.write(chunk)
                written += len(chunk)
        partial.replace(dest)
        return written
    except urllib.error.HTTPError as e:
        partial.unlink(missing_ok=True)
        print(f"ERROR: Trello download {e.code} GET {path}", file=sys.stderr)
        if e.code in (401, 403):
            print("HINT: the token cannot read this attachment.", file=sys.stderr)
        elif e.code == 404:
            print("HINT: the attachment no longer exists.", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        partial.unlink(missing_ok=True)
        print(f"ERROR: Network error: {e.reason}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Pure helpers / formatters (no network calls)
# ---------------------------------------------------------------------------


def extract_id(value: str) -> str | None:
    """Extract a Trello ID/shortLink from a bare value or a Trello URL."""
    v = value.strip()
    if _ID24_RE.fullmatch(v):
        return v
    if "://" in v:
        match = _URL_SHORT_RE.search(urlsplit(v).path)
        if match:
            return match.group(1)
    if _SHORT_RE.fullmatch(v):
        return v
    return None


def parse_id(value: str) -> str:
    """Extract a Trello ID/shortLink; exit with an error if absent."""
    found = extract_id(value)
    if found is None:
        print(f"ERROR: cannot find a Trello ID in: {value}", file=sys.stderr)
        print("Expected a 24-hex ID, an 8-char shortLink, or a trello.com/c/... URL.", file=sys.stderr)
        sys.exit(1)
    return found


def parse_csv(value: str | None) -> list[str]:
    """Parse a comma-separated CLI value into a list of trimmed IDs."""
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def is_card_url(value: str) -> bool:
    """Return True when VALUE is a trello.com/c/... card URL."""
    v = value.strip()
    return "://" in v and bool(_CARD_URL_RE.search(urlsplit(v).path))


def name_tokens(value: str) -> list[str]:
    """Split a name into lowercase, accent-free word tokens (keeps CJK)."""
    decomposed = unicodedata.normalize("NFKD", value or "")
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return [t.lower() for t in _NAME_TOKEN_RE.findall(stripped)]


def _username_core(username: str) -> str:
    """Drop the digits Trello appends to auto-generated usernames."""
    return re.sub(r"\d+$", "", username.lower()) or username.lower()


def score_member(query: str, member: dict) -> int:
    """Score how well QUERY (a name the user typed) identifies a board member.

    100 = exact full name/username; 90 = all query words are whole words of the
    full name; 80 = username equals the query (ignoring trailing digits) or
    starts with it; 70 = every query word starts a full-name word; 60 = the
    query is a substring of the name or username; below that, fuzzy similarity
    (typos, e.g. "Edgr"). 0 = no plausible match.
    """
    q_tokens = name_tokens(query)
    if not q_tokens:
        return 0
    q_joined = "".join(q_tokens)
    full = member.get("fullName") or ""
    username = (member.get("username") or "").lower()
    f_tokens = name_tokens(full)
    f_joined = "".join(f_tokens)
    core = _username_core(username)

    if q_joined in (f_joined, username) and q_joined:
        return 100
    if f_tokens and all(t in f_tokens for t in q_tokens):
        return 90
    if username and (core == q_joined or username.startswith(q_joined)):
        return 80
    if f_tokens and all(any(f.startswith(t) for f in f_tokens) for t in q_tokens):
        return 70
    if (f_joined and q_joined in f_joined) or (username and q_joined in username):
        return 60

    candidates = f_tokens + [f_joined, core]
    best = 0.0
    for t in q_tokens + [q_joined]:
        for c in candidates:
            if c:
                best = max(best, SequenceMatcher(None, t, c).ratio())
    return int(best * 60) if best >= 0.75 else 0


def match_members(query: str, members: list[dict]) -> list[tuple[int, dict]]:
    """Return (score, member) pairs worth showing, best first."""
    scored = [(score_member(query, m), m) for m in members]
    hits = [(s, m) for s, m in scored if s >= MATCH_MIN]
    hits.sort(key=lambda sm: (-sm[0], (sm[1].get("fullName") or "").lower()))
    return hits


def classify_matches(matches: list[tuple[int, dict]]) -> str:
    """Classify ranked matches as 'unique', 'ambiguous' or 'none'."""
    if not matches:
        return "none"
    top = matches[0][0]
    runner_up = matches[1][0] if len(matches) > 1 else 0
    if top >= MATCH_CONFIDENT and top - runner_up >= MATCH_LEAD:
        return "unique"
    return "ambiguous"


def format_member_matches(query: str, matches: list[tuple[int, dict]], total: int) -> str:
    """Render ranked member matches plus a verdict the agent acts on."""
    verdict = classify_matches(matches)
    lines = [f"## Member matches for \"{_cell(query)}\" ({len(matches)} of {total} board members)", ""]
    for score, member in matches:
        name = member.get("fullName") or member.get("username") or "(unnamed)"
        lines.append(
            f"- **{_cell(name)}** — mention: @{member.get('username', '')} | "
            f"ID: {member.get('id', '')} | score: {score}"
        )
    if not matches:
        lines.append("(none)")
    lines.append("")
    if verdict == "unique":
        lines.append(f"Verdict: UNIQUE — use @{matches[0][1].get('username', '')}")
    elif verdict == "ambiguous":
        lines.append("Verdict: AMBIGUOUS — ask the user which person they mean before writing")
    else:
        lines.append("Verdict: NO MATCH — ask the user who they mean (run `members` to list everyone)")
    return "\n".join(lines)


TRELLO_HOSTS = ("trello.com", "api.trello.com")


def is_trello_host(host: str) -> bool:
    """Return True for trello.com and its subdomains."""
    host = host.lower().rstrip(".")
    return host == "trello.com" or host.endswith(".trello.com")


def check_download_url(url: str) -> None:
    """Raise ValueError unless URL is an https Trello attachment download URL."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not is_trello_host(parts.hostname or ""):
        raise ValueError(
            "refusing download: only https://trello.com attachment URLs carry "
            "credentials; open link attachments directly instead"
        )
    if "/attachments/" not in parts.path or "/download/" not in parts.path:
        raise ValueError("refusing download: not a Trello attachment download URL")


def build_oauth_header(api_key: str, api_token: str) -> str:
    """Return the Authorization header value Trello uses for file downloads."""
    return f'OAuth oauth_consumer_key="{api_key}", oauth_token="{api_token}"'


def safe_filename(name: str, fallback: str = "attachment") -> str:
    """Reduce NAME to a file name that cannot escape its directory."""
    base = name.replace("\\", "/").split("/")[-1].strip()
    base = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", base).strip(" .")
    return base or fallback


def _header_value(value: str) -> str:
    """Make VALUE safe inside a quoted multipart header parameter."""
    return value.replace("\r", " ").replace("\n", " ").replace('"', "%22")


def build_multipart(
    fields: dict[str, str],
    file_field: str,
    filename: str,
    content: bytes,
    mime_type: str,
    boundary: str,
) -> bytes:
    """Encode FIELDS plus one file as a multipart/form-data body."""
    out = bytearray()
    for key, value in fields.items():
        out += f"--{boundary}\r\n".encode()
        out += f'Content-Disposition: form-data; name="{_header_value(key)}"\r\n\r\n'.encode()
        out += f"{value}\r\n".encode()
    out += f"--{boundary}\r\n".encode()
    out += (
        f'Content-Disposition: form-data; name="{_header_value(file_field)}"; '
        f'filename="{_header_value(filename)}"\r\n'
    ).encode()
    out += f"Content-Type: {mime_type}\r\n\r\n".encode()
    out += content
    out += f"\r\n--{boundary}--\r\n".encode()
    return bytes(out)


def attachment_kind(attachment: dict) -> str:
    """Classify an attachment as image, video, audio, pdf, other, or link."""
    if not attachment.get("isUpload"):
        return "link"
    mime = (attachment.get("mimeType") or "").lower()
    if not mime:
        mime = guess_mime_type(attachment.get("fileName") or attachment.get("name") or "")
    if mime.startswith(("image/", "video/", "audio/")):
        return mime.split("/", 1)[0]
    if mime == "application/pdf":
        return "pdf"
    return "other"


def select_attachments(
    attachments: list[dict], ids: list[str], kinds: set[str] | None
) -> list[dict]:
    """Pick uploads to download: by ID (or name), else by kind, else all uploads."""
    uploads = [a for a in attachments if a.get("isUpload")]
    if ids:
        picked = []
        for ref in ids:
            hits = [a for a in attachments if a.get("id") == ref] or [
                a for a in attachments if (a.get("name") or "").lower() == ref.lower()
            ]
            if not hits:
                raise ValueError(f'"{ref}" matches no attachment. Run attachments to list them.')
            if not hits[0].get("isUpload"):
                raise ValueError(
                    f'"{ref}" is a link attachment, not an upload; open its URL directly.'
                )
            picked.append(hits[0])
        return picked
    if kinds:
        return [a for a in uploads if attachment_kind(a) in kinds]
    return uploads


def attachment_filename(attachment: dict) -> str:
    """Local file name for an attachment: Trello's fileName is URL-encoded."""
    raw = unquote(attachment.get("fileName") or "") or attachment.get("name") or ""
    return safe_filename(raw, f"attachment-{attachment.get('id', '')}")


def unique_path(directory: Path, name: str, taken: set[str]) -> Path:
    """Return DIRECTORY/NAME, suffixing -2, -3... if NAME is already in TAKEN."""
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    candidate, n = name, 2
    while candidate.lower() in taken:
        candidate = f"{stem}-{n}.{ext}" if ext else f"{stem}-{n}"
        n += 1
    taken.add(candidate.lower())
    return directory / candidate


def guess_mime_type(filename: str) -> str:
    """Guess a MIME type from FILENAME, defaulting to octet-stream."""
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


def is_hex_id(value: str) -> bool:
    """Return True for a 24-hex Trello object ID."""
    return bool(_ID24_RE.fullmatch(value.strip()))


def resolve_labels(refs: list[str], labels: list[dict]) -> list[str]:
    """Map label refs (ID, name, or color of an unnamed label) to label IDs.

    Names match case-insensitively. Raises ValueError for an unknown or
    ambiguous ref, listing the board's labels so the caller can choose.
    """
    ids: list[str] = []
    for ref in refs:
        if is_hex_id(ref):
            ids.append(ref)
            continue
        key = ref.strip().lower()
        hits = [l for l in labels if (l.get("name") or "").strip().lower() == key]
        if not hits:
            hits = [
                l for l in labels
                if not (l.get("name") or "").strip() and (l.get("color") or "").lower() == key
            ]
        if len(hits) != 1:
            known = ", ".join(
                f"{l.get('name') or '(no name)'} [{l.get('color') or 'no color'}]" for l in labels
            ) or "(none)"
            problem = "matches several labels" if hits else "matches no label"
            raise ValueError(f'label "{ref}" {problem}. Board labels: {known}')
        ids.append(hits[0]["id"])
    return ids


def resolve_member_refs(refs: list[str], members: list[dict]) -> list[str]:
    """Map member refs (ID, username, or @username) to member IDs.

    Only exact usernames are accepted here; a display name must go through
    find-member first so an ambiguous name is confirmed with the user.
    """
    ids: list[str] = []
    for ref in refs:
        if is_hex_id(ref):
            ids.append(ref)
            continue
        key = ref.strip().lstrip("@").lower()
        hits = [m for m in members if (m.get("username") or "").lower() == key]
        if not hits:
            raise ValueError(
                f'"{ref}" is not a board member username. Run find-member to '
                "resolve a person's name, then pass the printed ID or @username."
            )
        ids.append(hits[0]["id"])
    return ids


def checklist_progress(checklist: dict) -> tuple[int, int]:
    """Return (completed, total) check items of CHECKLIST."""
    items = checklist.get("checkItems") or []
    done = sum(1 for i in items if i.get("state") == "complete")
    return done, len(items)


def _sorted_by_pos(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda i: i.get("pos") or 0)


def resolve_checklist(checklists: list[dict], ref: str | None) -> dict:
    """Pick one checklist by ID or name; with REF None the card needs exactly one."""
    if ref is None:
        if len(checklists) == 1:
            return checklists[0]
        names = ", ".join(c.get("name", "") for c in checklists) or "(none)"
        raise ValueError(
            f"the card has {len(checklists)} checklists; pass --checklist. Checklists: {names}"
        )
    hits = [c for c in checklists if c.get("id") == ref.strip()]
    if not hits:
        key = ref.strip().lower()
        hits = [c for c in checklists if (c.get("name") or "").strip().lower() == key]
    if len(hits) != 1:
        names = ", ".join(c.get("name", "") for c in checklists) or "(none)"
        problem = "matches several checklists" if hits else "matches no checklist"
        raise ValueError(f'"{ref}" {problem}. Checklists: {names}')
    return hits[0]


def resolve_check_item(
    checklists: list[dict], ref: str, checklist_ref: str | None = None
) -> tuple[dict, dict]:
    """Find one check item by ID or text; return (checklist, item).

    Text matches exactly (case-insensitive) first, then as a unique
    substring. Raises ValueError for no match or several matches.
    """
    pool = [resolve_checklist(checklists, checklist_ref)] if checklist_ref else checklists
    pairs = [(c, i) for c in pool for i in c.get("checkItems") or []]
    hits = [(c, i) for c, i in pairs if i.get("id") == ref.strip()]
    key = ref.strip().lower()
    if not hits:
        hits = [(c, i) for c, i in pairs if (i.get("name") or "").strip().lower() == key]
    if not hits:
        hits = [(c, i) for c, i in pairs if key and key in (i.get("name") or "").lower()]
    if len(hits) != 1:
        if hits:
            listed = "; ".join(f"{i.get('name', '')} (in {c.get('name', '')}, ID {i.get('id', '')})" for c, i in hits)
            raise ValueError(f'"{ref}" matches several items: {listed}. Pass the item ID or --checklist.')
        raise ValueError(f'"{ref}" matches no check item on this card. Run checklists to list them.')
    return hits[0]


def read_items(items: list[str] | None, items_file_text: str | None) -> list[str]:
    """Merge --item values and an items file (one item per line, blanks skipped)."""
    out = [i.strip() for i in items or [] if i.strip()]
    if items_file_text:
        out += [line.strip() for line in items_file_text.splitlines() if line.strip()]
    return out


def format_bytes(size: object) -> str:
    """Render a byte count compactly (e.g. 1.5 MB)."""
    if not isinstance(size, (int, float)) or size < 0:
        return "-"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return "-"


def format_checklists(checklists: list[dict], level: int = 2) -> str:
    """Render checklists with progress and items (incl. IDs)."""
    h = "#" * level
    lines = [f"{h} Checklists ({len(checklists)})", ""]
    for cl in _sorted_by_pos(checklists):
        done, total = checklist_progress(cl)
        lines.append(f"{h}# {_cell(cl.get('name', '(unnamed)'))} ({done}/{total}) — ID: {cl.get('id', '')}")
        for item in _sorted_by_pos(cl.get("checkItems") or []):
            mark = "x" if item.get("state") == "complete" else " "
            extra = f" | due: {item['due']}" if item.get("due") else ""
            lines.append(f"- [{mark}] {_cell(item.get('name', ''))} — ID: {item.get('id', '')}{extra}")
        if not cl.get("checkItems"):
            lines.append("(no items)")
        lines.append("")
    if not checklists:
        lines.append("(none)")
    return "\n".join(lines).rstrip()


def format_attachments(attachments: list[dict], level: int = 2) -> str:
    """Render card attachments; uploads are downloadable, links are not."""
    h = "#" * level
    lines = [f"{h} Attachments ({len(attachments)})", ""]
    for a in attachments:
        meta = [attachment_kind(a)]
        if a.get("mimeType"):
            meta.append(a["mimeType"])
        if a.get("isUpload"):
            meta.append(format_bytes(a.get("bytes")))
        lines.append(
            f"- **{_cell(a.get('name') or '(unnamed)')}** — ID: {a.get('id', '')} | "
            f"{' | '.join(meta)} | {a.get('url', '')}"
        )
    if not attachments:
        lines.append("(none)")
    return "\n".join(lines)


def default_download_dir() -> Path:
    """Return the per-user cache dir for downloads (see docs/CACHE.md)."""
    home = Path.home()
    system = platform.system()
    if system == "Darwin":
        root = home / "Library" / "Caches"
    elif system == "Windows":
        local = os.environ.get("LOCALAPPDATA")
        root = Path(local) if local else home / "AppData" / "Local"
    else:
        xdg = os.environ.get("XDG_CACHE_HOME")
        root = Path(xdg) if xdg else home / ".cache"
    return root / "mythril-skills-cache" / "trello" / "attachments"


def _cell(value: object) -> str:
    """Escape a value for a markdown table cell."""
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def format_boards(boards: list[dict]) -> str:
    """Render a list of boards."""
    lines = [f"## Boards ({len(boards)})", ""]
    for board in boards:
        lines.append(
            f"- **{_cell(board.get('name', '(unnamed)'))}** — ID: {board.get('id', '')} | "
            f"shortLink: {board.get('shortLink', '')} | {board.get('url', '')}"
        )
    if not boards:
        lines.append("(none)")
    return "\n".join(lines)


def format_lists(lists: list[dict]) -> str:
    """Render a list of lists on a board."""
    lines = [f"## Lists ({len(lists)})", ""]
    for item in lists:
        state = "closed" if item.get("closed") else "open"
        lines.append(f"- **{_cell(item.get('name', '(unnamed)'))}** — ID: {item.get('id', '')} ({state})")
    if not lists:
        lines.append("(none)")
    return "\n".join(lines)


def format_cards(cards: list[dict]) -> str:
    """Render a list of cards."""
    lines = [f"## Cards ({len(cards)})", ""]
    for card in cards:
        labels = ", ".join(l.get("name", "") for l in card.get("labels", []) if isinstance(l, dict))
        due = card.get("due") or "-"
        mark = "[x] " if card.get("dueComplete") else ""
        lines.append(
            f"- {mark}**{_cell(card.get('name', '(unnamed)'))}** — ID: {card.get('id', '')} | "
            f"shortLink: {card.get('shortLink', '')} | due: {due} | labels: {_cell(labels) or '-'}"
        )
    if not cards:
        lines.append("(none)")
    return "\n".join(lines)


def format_reminder(minutes: object) -> str:
    """Render a dueReminder value (minutes before due; -1 = none)."""
    if not isinstance(minutes, int) or minutes < 0:
        return "none"
    if minutes == 0:
        return "at due time"
    if minutes % 1440 == 0:
        return f"{minutes // 1440} day(s) before"
    if minutes % 60 == 0:
        return f"{minutes // 60} hour(s) before"
    return f"{minutes} min before"


def format_card(card: dict) -> str:
    """Render full card detail, incl. checklists and attachments when present."""
    lines = [f"## {_cell(card.get('name', '(unnamed)'))}", ""]
    for label, key in (("ID", "id"), ("Short link", "shortLink"), ("URL", "url"), ("Board", "idBoard"), ("List", "idList")):
        if card.get(key):
            lines.append(f"- **{label}**: {card[key]}")
    if card.get("start"):
        lines.append(f"- **Start**: {card['start']}")
    if "dueComplete" in card:
        lines.append(f"- **Complete**: {bool(card.get('dueComplete'))}")
    if card.get("due"):
        lines.append(f"- **Due**: {card['due']}")
        if "dueReminder" in card:
            lines.append(f"- **Reminder**: {format_reminder(card.get('dueReminder'))}")
    lines.append(f"- **Closed**: {card.get('closed', False)}")
    labels = ", ".join(
        f"{l.get('name') or '(no name)'} [{l.get('color') or 'no color'}]"
        for l in card.get("labels", []) if isinstance(l, dict)
    )
    if labels:
        lines.append(f"- **Labels**: {_cell(labels)}")
    members = card.get("members")
    if isinstance(members, list) and members:
        shown = ", ".join(
            f"{m.get('fullName') or m.get('username', '')} (@{m.get('username', '')})" for m in members
        )
        lines.append(f"- **Members**: {_cell(shown)}")
    elif card.get("idMembers"):
        lines.append(f"- **Members**: {', '.join(card['idMembers'])}")
    lines += ["", "### Description", "", card.get("desc") or "(empty)"]
    if card.get("checklists"):
        lines += ["", format_checklists(card["checklists"], level=3)]
    if card.get("attachments"):
        lines += ["", format_attachments(card["attachments"], level=3)]
    return "\n".join(lines)


def format_comments(comments: list[dict]) -> str:
    """Render comments on a card."""
    lines = [f"## Comments ({len(comments)})", ""]
    for comment in comments:
        data = comment.get("data") or {}
        text = _cell(data.get("text", "")).replace("\n", " ")
        lines.append(f"- [{comment.get('date', '')}] {comment.get('id', '')} — {comment.get('idMemberCreator', '')}: {text}")
    if not comments:
        lines.append("(none)")
    return "\n".join(lines)


def format_labels(labels: list[dict]) -> str:
    """Render board labels."""
    lines = [f"## Labels ({len(labels)})", ""]
    for label in labels:
        lines.append(f"- **{_cell(label.get('name') or '(no name)')}** — ID: {label.get('id', '')} | color: {label.get('color') or 'none'}")
    if not labels:
        lines.append("(none)")
    return "\n".join(lines)


def format_members(members: list[dict]) -> str:
    """Render board members."""
    lines = [f"## Members ({len(members)})", ""]
    for member in members:
        name = member.get("fullName") or member.get("username") or "(unnamed)"
        lines.append(f"- **{_cell(name)}** — ID: {member.get('id', '')} | username: {member.get('username', '')}")
    if not members:
        lines.append("(none)")
    return "\n".join(lines)


def format_search_results(data: dict) -> str:
    """Render Trello /search results (cards, boards, members)."""
    lines = []
    for kind in ("cards", "boards", "members"):
        # Trello returns plain arrays by default; with partial=true it wraps
        # them as {"results": [...]}. Accept both shapes.
        section = data.get(kind) or []
        if isinstance(section, dict):
            results = section.get("results", [])
        else:
            results = section
        lines += [f"## {kind.capitalize()} ({len(results)})", ""]
        for item in results:
            name = item.get("name") or item.get("fullName") or item.get("username") or "(unnamed)"
            lines.append(f"- **{_cell(name)}** — ID: {item.get('id', '')} | {item.get('url', '')}")
        if not results:
            lines.append("(none)")
        lines.append("")
    return "\n".join(lines).rstrip()


def format_check_result(member: dict) -> str:
    """Render the identity confirmed by a successful check."""
    return "\n".join(
        [
            "Trello credentials verified.",
            f"- **Username**: {member.get('username', '')}",
            f"- **Name**: {member.get('fullName', '')}",
            f"- **ID**: {member.get('id', '')}",
            f"- **URL**: {member.get('url', '')}",
        ]
    )


def format_write_result(action: str, obj: dict) -> str:
    """Print a confirmation for a write operation."""
    lines = [f"{action}: {obj.get('id', '')}"]
    if obj.get("shortLink"):
        lines.append(f"Short link: {obj['shortLink']}")
    if obj.get("url"):
        lines.append(f"URL: {obj['url']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_check(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    member = trello_request("GET", "/members/me", api_key, api_token) or {}
    print(format_check_result(member))
    print(f"\nNeed credentials? {CRED_URL}")


def cmd_boards(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    params = {"filter": args.filter}
    boards = trello_request("GET", "/members/me/boards", api_key, api_token, params=params)
    print(format_boards(boards if isinstance(boards, list) else []))


def cmd_board(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    board_id = parse_id(args.board)
    params = {"fields": "name,desc,url,shortLink,closed"}
    board = trello_request("GET", f"/boards/{board_id}", api_key, api_token, params=params) or {}
    print(format_boards([board]))


def cmd_lists(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    board_id = parse_id(args.board)
    params = {"fields": "name,closed"}
    cards = trello_request("GET", f"/boards/{board_id}/lists", api_key, api_token, params=params)
    print(format_lists(cards if isinstance(cards, list) else []))


def cmd_cards(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    target = parse_id(args.target)
    path = f"/boards/{target}/cards" if args.board else f"/lists/{target}/cards"
    cards = trello_request("GET", path, api_key, api_token) or []
    if not isinstance(cards, list):
        cards = []
    print(format_cards(cards[: max(args.limit, 1)]))


CARD_DETAIL_PARAMS = {
    "checklists": "all",
    "members": "true",
    "member_fields": "fullName,username",
    "attachments": "true",
    "attachment_fields": "name,url,bytes,date,isUpload,mimeType,fileName",
}


def cmd_card(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    card = trello_request(
        "GET", f"/cards/{card_id}", api_key, api_token, params=CARD_DETAIL_PARAMS
    ) or {}
    print(format_card(card))


def cmd_search(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    params = {
        "query": args.query,
        "types": args.types,
        "limit": min(max(args.limit, 1), 100),
    }
    result = trello_request("GET", "/search", api_key, api_token, params=params) or {}
    print(format_search_results(result))


def _fail(message: str) -> None:
    """Print an error and exit 1."""
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(1)


def _needs_lookup(refs: list[str]) -> bool:
    return any(not is_hex_id(r) for r in refs)


def _resolve_labels_on_board(board_id: str, refs: list[str], key: str, token: str) -> list[str]:
    if not _needs_lookup(refs):
        return refs
    labels = trello_request("GET", f"/boards/{board_id}/labels", key, token) or []
    try:
        return resolve_labels(refs, labels if isinstance(labels, list) else [])
    except ValueError as e:
        _fail(str(e))
    return []


def _resolve_members_on_board(board_id: str, refs: list[str], key: str, token: str) -> list[str]:
    if not _needs_lookup(refs):
        return refs
    members = trello_request(
        "GET", f"/boards/{board_id}/members", key, token, params={"fields": "id,username,fullName"}
    ) or []
    try:
        return resolve_member_refs(refs, members if isinstance(members, list) else [])
    except ValueError as e:
        _fail(str(e))
    return []


def _board_of(kind: str, obj_id: str, key: str, token: str) -> str:
    obj = trello_request("GET", f"/{kind}/{obj_id}", key, token, params={"fields": "idBoard"}) or {}
    board_id = obj.get("idBoard", "") if isinstance(obj, dict) else ""
    if not board_id:
        _fail(f"could not resolve the board of {kind[:-1]} {obj_id}.")
    return board_id


def _parse_reminder(value: str | None) -> int | None:
    if value is None:
        return None
    if value.strip().lower() == "none":
        return -1
    try:
        minutes = int(value)
    except ValueError:
        _fail("--due-reminder takes minutes before due (e.g. 60, 1440) or 'none'.")
    if minutes < -1:
        _fail("--due-reminder must be >= 0, or 'none'.")
    return minutes


def cmd_create_card(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    list_id = parse_id(args.list_id)
    body: dict = {"idList": list_id, "name": args.name}
    for key, value in (("desc", args.desc), ("due", args.due), ("start", args.start), ("pos", args.pos)):
        if value:
            body[key] = value
    reminder = _parse_reminder(args.due_reminder)
    if reminder is not None:
        body["dueReminder"] = reminder
    labels = parse_csv(args.labels)
    members = parse_csv(args.members)
    board_id = ""
    if _needs_lookup(labels) or _needs_lookup(members):
        board_id = _board_of("lists", list_id, api_key, api_token)
    if labels:
        body["idLabels"] = ",".join(_resolve_labels_on_board(board_id, labels, api_key, api_token))
    if members:
        body["idMembers"] = ",".join(_resolve_members_on_board(board_id, members, api_key, api_token))
    card = trello_request("POST", "/cards", api_key, api_token, data=body) or {}
    print(format_write_result("Created card", card))


def cmd_update_card(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    if args.due and args.clear_due:
        _fail("use either --due or --clear-due, not both.")
    if args.start and args.clear_start:
        _fail("use either --start or --clear-start, not both.")
    body: dict = {}
    for key, value in (
        ("name", args.name),
        ("desc", args.desc),
        ("due", args.due),
        ("start", args.start),
        ("dueComplete", args.due_complete),
        ("pos", args.pos),
        ("closed", args.closed),
    ):
        if value is not None:
            body[key] = value
    # Trello ignores JSON null for dates; an empty string clears them.
    if args.clear_due:
        body["due"] = ""
    if args.clear_start:
        body["start"] = ""
    reminder = _parse_reminder(args.due_reminder)
    if reminder is not None:
        body["dueReminder"] = reminder

    add_labels, remove_labels = parse_csv(args.add_labels), parse_csv(args.remove_labels)
    add_members, remove_members = parse_csv(args.add_members), parse_csv(args.remove_members)
    if not body and not (add_labels or remove_labels or add_members or remove_members):
        _fail("provide at least one field to update.")

    board_id = ""
    if any(_needs_lookup(r) for r in (add_labels, remove_labels, add_members, remove_members)):
        board_id = _board_of("cards", card_id, api_key, api_token)
    add_labels = _resolve_labels_on_board(board_id, add_labels, api_key, api_token)
    remove_labels = _resolve_labels_on_board(board_id, remove_labels, api_key, api_token)
    add_members = _resolve_members_on_board(board_id, add_members, api_key, api_token)
    remove_members = _resolve_members_on_board(board_id, remove_members, api_key, api_token)

    card: dict = {}
    if body:
        card = trello_request("PUT", f"/cards/{card_id}", api_key, api_token, data=body) or {}
    current: dict = {}
    if add_labels or remove_labels or add_members or remove_members:
        current = trello_request(
            "GET", f"/cards/{card_id}", api_key, api_token,
            params={"fields": "idLabels,idMembers,shortLink,url"},
        ) or {}
    have_labels = set(current.get("idLabels") or [])
    have_members = set(current.get("idMembers") or [])
    changes: list[str] = []
    for label_id in add_labels:
        if label_id not in have_labels:
            trello_request("POST", f"/cards/{card_id}/idLabels", api_key, api_token, params={"value": label_id})
            changes.append(f"+label {label_id}")
    for label_id in remove_labels:
        if label_id in have_labels:
            trello_request("DELETE", f"/cards/{card_id}/idLabels/{label_id}", api_key, api_token)
            changes.append(f"-label {label_id}")
    for member_id in add_members:
        if member_id not in have_members:
            trello_request("POST", f"/cards/{card_id}/idMembers", api_key, api_token, params={"value": member_id})
            changes.append(f"+member {member_id}")
    for member_id in remove_members:
        if member_id in have_members:
            trello_request("DELETE", f"/cards/{card_id}/idMembers/{member_id}", api_key, api_token)
            changes.append(f"-member {member_id}")
    result = dict(card or current or {})
    result.setdefault("id", card_id)
    print(format_write_result("Updated card", result))
    if changes:
        print("Changes: " + ", ".join(changes))


def cmd_move_card(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    list_id = parse_id(args.list_id)
    card = trello_request(
        "PUT", f"/cards/{card_id}/idList", api_key, api_token, params={"value": list_id}
    ) or {}
    print(format_write_result("Moved card", card))


def cmd_delete_card(args: argparse.Namespace) -> None:
    if not args.yes:
        print("ERROR: deleting a card is destructive. Re-run with --yes to confirm.", file=sys.stderr)
        sys.exit(1)
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    result = trello_request("DELETE", f"/cards/{card_id}", api_key, api_token) or {}
    print(f"Deleted card: {card_id}")
    if isinstance(result, dict) and result.get("shortLink"):
        print(f"Short link: {result['shortLink']}")


def cmd_comments(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    # Comments are commentCard actions; the old /cards/{id}/comments route is
    # no longer available.
    params = {"filter": "commentCard"}
    comments = trello_request(
        "GET", f"/cards/{card_id}/actions", api_key, api_token, params=params
    ) or []
    print(format_comments(comments if isinstance(comments, list) else []))


def cmd_comment(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    if args.text_file:
        if args.text:
            print("ERROR: use either TEXT or --text-file, not both.", file=sys.stderr)
            sys.exit(1)
        if args.text_file == "-":
            text = sys.stdin.read()
        else:
            with open(args.text_file, encoding="utf-8") as f:
                text = f.read()
    else:
        text = args.text or ""
    if not text.strip():
        print("ERROR: comment text is empty.", file=sys.stderr)
        sys.exit(1)
    comment = trello_request(
        "POST", f"/cards/{card_id}/actions/comments", api_key, api_token, data={"text": text}
    ) or {}
    print(f"Added comment: {comment.get('id', '')} on card {card_id}")


def cmd_members(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    board_id = parse_id(args.board)
    params = {"fields": "id,username,fullName"}
    members = trello_request("GET", f"/boards/{board_id}/members", api_key, api_token, params=params)
    print(format_members(members if isinstance(members, list) else []))


def cmd_find_member(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    target = parse_id(args.target)
    if args.card or is_card_url(args.target):
        card = trello_request(
            "GET", f"/cards/{target}", api_key, api_token, params={"fields": "idBoard"}
        ) or {}
        board_id = card.get("idBoard", "")
        if not board_id:
            print(f"ERROR: could not resolve the board of card {target}.", file=sys.stderr)
            sys.exit(1)
    else:
        board_id = target
    params = {"fields": "id,username,fullName"}
    members = trello_request("GET", f"/boards/{board_id}/members", api_key, api_token, params=params)
    members = members if isinstance(members, list) else []
    print(format_member_matches(args.name, match_members(args.name, members), len(members)))


def cmd_labels(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    board_id = parse_id(args.board)
    labels = trello_request("GET", f"/boards/{board_id}/labels", api_key, api_token)
    print(format_labels(labels if isinstance(labels, list) else []))


def cmd_create_label(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    board_id = parse_id(args.board)
    body: dict = {"name": args.name, "color": None if args.color == "none" else args.color}
    label = trello_request("POST", f"/boards/{board_id}/labels", api_key, api_token, data=body) or {}
    print(f"Created label: {label.get('id', '')} ({label.get('name', '')} [{label.get('color') or 'no color'}])")


def _card_checklists(card_id: str, key: str, token: str) -> list[dict]:
    data = trello_request("GET", f"/cards/{card_id}/checklists", key, token) or []
    return data if isinstance(data, list) else []


def _read_text_file(path: str | None) -> str | None:
    if not path:
        return None
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as f:
        return f.read()


def cmd_checklists(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    print(format_checklists(_card_checklists(card_id, api_key, api_token)))


def _add_items(checklist_id: str, items: list[str], checked: bool, key: str, token: str) -> None:
    for item in items:
        body: dict = {"name": item, "pos": "bottom"}
        if checked:
            body["checked"] = True
        trello_request("POST", f"/checklists/{checklist_id}/checkItems", key, token, data=body)


def cmd_add_checklist(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    items = read_items(args.item, _read_text_file(args.items_file))
    body: dict = {"name": args.name}
    if args.pos:
        body["pos"] = args.pos
    # The card-scoped route accepts a shortLink; POST /checklists needs idCard
    # as a 24-hex ID, which a pasted card URL does not give us.
    checklist = trello_request(
        "POST", f"/cards/{card_id}/checklists", api_key, api_token, data=body
    ) or {}
    checklist_id = checklist.get("id", "")
    if not checklist_id:
        _fail("Trello did not return the new checklist's ID; no items were added.")
    _add_items(checklist_id, items, False, api_key, api_token)
    print(f"Created checklist: {checklist_id} ({args.name}) with {len(items)} item(s) on card {card_id}")


def cmd_add_checkitem(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    items = read_items(args.item, _read_text_file(args.items_file))
    if not items:
        _fail("provide --item (repeatable) or --items-file.")
    try:
        checklist = resolve_checklist(_card_checklists(card_id, api_key, api_token), args.checklist)
    except ValueError as e:
        _fail(str(e))
    _add_items(checklist["id"], items, args.checked, api_key, api_token)
    print(f"Added {len(items)} item(s) to checklist {checklist.get('name', '')} ({checklist['id']})")


def _set_item_state(args: argparse.Namespace, state: str) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    try:
        checklist, item = resolve_check_item(
            _card_checklists(card_id, api_key, api_token), args.item, args.checklist
        )
    except ValueError as e:
        _fail(str(e))
    trello_request(
        "PUT", f"/cards/{card_id}/checkItem/{item['id']}", api_key, api_token, data={"state": state}
    )
    mark = "x" if state == "complete" else " "
    print(f"[{mark}] {item.get('name', '')} — ID: {item['id']} (checklist: {checklist.get('name', '')})")


def cmd_check_item(args: argparse.Namespace) -> None:
    _set_item_state(args, "complete")


def cmd_uncheck_item(args: argparse.Namespace) -> None:
    _set_item_state(args, "incomplete")


def cmd_rename_checkitem(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    try:
        _, item = resolve_check_item(_card_checklists(card_id, api_key, api_token), args.item, args.checklist)
    except ValueError as e:
        _fail(str(e))
    trello_request(
        "PUT", f"/cards/{card_id}/checkItem/{item['id']}", api_key, api_token, data={"name": args.name}
    )
    print(f"Renamed item {item['id']}: {item.get('name', '')} -> {args.name}")


def cmd_delete_checkitem(args: argparse.Namespace) -> None:
    if not args.yes:
        _fail("deleting a check item is destructive. Re-run with --yes to confirm.")
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    try:
        checklist, item = resolve_check_item(
            _card_checklists(card_id, api_key, api_token), args.item, args.checklist
        )
    except ValueError as e:
        _fail(str(e))
    trello_request("DELETE", f"/checklists/{checklist['id']}/checkItems/{item['id']}", api_key, api_token)
    print(f"Deleted item {item['id']}: {item.get('name', '')}")


def cmd_delete_checklist(args: argparse.Namespace) -> None:
    if not args.yes:
        _fail("deleting a checklist is destructive. Re-run with --yes to confirm.")
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    try:
        checklist = resolve_checklist(_card_checklists(card_id, api_key, api_token), args.checklist)
    except ValueError as e:
        _fail(str(e))
    trello_request("DELETE", f"/checklists/{checklist['id']}", api_key, api_token)
    done, total = checklist_progress(checklist)
    print(f"Deleted checklist {checklist['id']}: {checklist.get('name', '')} ({done}/{total} items)")


def _card_attachments(card_id: str, key: str, token: str) -> list[dict]:
    data = trello_request(
        "GET", f"/cards/{card_id}/attachments", key, token,
        params={"fields": CARD_DETAIL_PARAMS["attachment_fields"]},
    ) or []
    return data if isinstance(data, list) else []


def cmd_attachments(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    print(format_attachments(_card_attachments(card_id, api_key, api_token)))


def cmd_attach(args: argparse.Namespace) -> None:
    if bool(args.url) == bool(args.file):
        _fail("pass exactly one of --url or --file.")
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    path = f"/cards/{card_id}/attachments"
    if args.url:
        body: dict = {"url": args.url}
        if args.name:
            body["name"] = args.name
        if args.set_cover:
            body["setCover"] = True
        result = trello_request("POST", path, api_key, api_token, data=body) or {}
    else:
        file_path = Path(args.file).expanduser()
        if not file_path.is_file():
            _fail(f"file not found: {file_path}")
        name = args.name or file_path.name
        fields = {"name": name}
        if args.set_cover:
            fields["setCover"] = "true"
        result = trello_upload(
            path, api_key, api_token, fields, file_path.name,
            file_path.read_bytes(), guess_mime_type(file_path.name),
        ) or {}
    print(f"Attached: {result.get('id', '')} ({result.get('name', '')}) on card {card_id}")
    if result.get("url"):
        print(f"URL: {result['url']}")


def cmd_download_attachment(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    attachments = _card_attachments(card_id, api_key, api_token)
    kinds = set(parse_csv(args.kind)) if args.kind else None
    try:
        picked = select_attachments(attachments, args.attachment or [], kinds)
    except ValueError as e:
        _fail(str(e))
    if not picked:
        _fail("no uploaded attachment matches; run attachments to list them.")
    out_dir = Path(args.out).expanduser() if args.out else default_download_dir() / card_id
    out_dir.mkdir(parents=True, exist_ok=True)
    taken = {p.name.lower() for p in out_dir.iterdir()} if args.no_overwrite else set()
    lines = [f"## Downloaded ({len(picked)}) to {out_dir}", ""]
    for a in picked:
        name = attachment_filename(a)
        dest = unique_path(out_dir, name, taken)
        try:
            size = trello_download(a.get("url", ""), dest, api_key, api_token)
        except ValueError as e:
            _fail(str(e))
        lines.append(f"- [{attachment_kind(a)}] {dest} ({format_bytes(size)})")
    print("\n".join(lines))


def cmd_delete_attachment(args: argparse.Namespace) -> None:
    if not args.yes:
        _fail("deleting an attachment is destructive. Re-run with --yes to confirm.")
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    attachment_id = args.attachment.strip()
    if not is_hex_id(attachment_id):
        _fail("pass the 24-hex attachment ID (see attachments).")
    trello_request("DELETE", f"/cards/{card_id}/attachments/{attachment_id}", api_key, api_token)
    print(f"Deleted attachment {attachment_id} from card {card_id}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Trello REST API client for developer workflows."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check", help="Verify both credentials and API connectivity")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("boards", help="List boards you belong to")
    p.add_argument(
        "--filter",
        choices=("all", "members", "starred", "organization"),
        default="all",
        help="Board filter (default: all)",
    )
    p.set_defaults(func=cmd_boards)

    p = sub.add_parser("board", help="Show board detail")
    p.add_argument("board", help="Board ID, shortLink, or trello.com/b/... URL")
    p.set_defaults(func=cmd_board)

    p = sub.add_parser("lists", help="List lists on a board")
    p.add_argument("board", help="Board ID, shortLink, or URL")
    p.set_defaults(func=cmd_lists)

    p = sub.add_parser("cards", help="List cards in a list or board")
    p.add_argument("target", help="List ID (default) or board ID with --board")
    p.add_argument("--board", action="store_true", help="Treat TARGET as a board ID")
    p.add_argument("--limit", type=int, default=100, help="Max cards (default 100)")
    p.set_defaults(func=cmd_cards)

    p = sub.add_parser("card", help="Show full card detail")
    p.add_argument("card", help="Card ID, shortLink, or trello.com/c/... URL")
    p.set_defaults(func=cmd_card)

    p = sub.add_parser("search", help="Search cards, boards and members")
    p.add_argument("query", help="Search text")
    p.add_argument("--types", default="cards,boards", help="Comma-separated types (default cards,boards)")
    p.add_argument("--limit", type=int, default=20, help="Max results per type (default 20)")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("create-card", help="Create a card in a list")
    p.add_argument("list_id", help="Target list ID")
    p.add_argument("--name", required=True, help="Card name")
    p.add_argument("--desc", help="Card description")
    p.add_argument("--due", help="Due date (any ISO-8601 date Trello accepts)")
    p.add_argument("--start", help="Start date (ISO-8601)")
    p.add_argument("--due-reminder", dest="due_reminder", help="Reminder in minutes before due (e.g. 60, 1440) or 'none'")
    p.add_argument("--labels", help="Comma-separated label IDs or names")
    p.add_argument("--members", help="Comma-separated member IDs or usernames")
    p.add_argument("--pos", help="Position: top, bottom, or a number")
    p.set_defaults(func=cmd_create_card)

    p = sub.add_parser("update-card", help="Update card fields")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("--name", help="New name")
    p.add_argument("--desc", help="New description")
    p.add_argument("--due", help="New due date")
    p.add_argument("--clear-due", dest="clear_due", action="store_true", help="Remove the due date")
    p.add_argument("--start", help="New start date")
    p.add_argument("--clear-start", dest="clear_start", action="store_true", help="Remove the start date")
    p.add_argument("--due-reminder", dest="due_reminder", help="Reminder in minutes before due, or 'none'")
    p.add_argument(
        "--complete", "--due-complete", dest="due_complete", choices=("true", "false"),
        help="Mark the card complete (true) or not complete (false) — the circle on the card; works without a due date",
    )
    p.add_argument("--pos", help="New position: top, bottom, or a number")
    p.add_argument("--closed", choices=("true", "false"), help="Archive (true) or unarchive (false)")
    p.add_argument("--add-labels", dest="add_labels", help="Comma-separated label IDs or names to add")
    p.add_argument("--remove-labels", dest="remove_labels", help="Comma-separated label IDs or names to remove")
    p.add_argument("--add-members", dest="add_members", help="Comma-separated member IDs or usernames to add")
    p.add_argument("--remove-members", dest="remove_members", help="Comma-separated member IDs or usernames to remove")
    p.set_defaults(func=cmd_update_card)

    p = sub.add_parser("move-card", help="Move a card to another list")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("list_id", help="Target list ID")
    p.set_defaults(func=cmd_move_card)

    p = sub.add_parser("delete-card", help="Delete a card (destructive)")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("--yes", action="store_true", help="Confirm deletion")
    p.set_defaults(func=cmd_delete_card)

    p = sub.add_parser("comments", help="List comments on a card")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.set_defaults(func=cmd_comments)

    p = sub.add_parser("comment", help="Add a comment to a card")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("text", nargs="?", default="", help="Comment text")
    p.add_argument("--text-file", help="Read comment text from a file ('-' = stdin)")
    p.set_defaults(func=cmd_comment)

    p = sub.add_parser("members", help="List members of a board")
    p.add_argument("board", help="Board ID, shortLink, or URL")
    p.set_defaults(func=cmd_members)

    p = sub.add_parser(
        "find-member",
        help="Find the board member a name refers to (for @mentions and --members)",
    )
    p.add_argument("target", help="Board ID/URL, or a card URL (or card ID with --card)")
    p.add_argument("name", help="Name as the user wrote it, e.g. 'Edgar' or 'Edgar Lee'")
    p.add_argument("--card", action="store_true", help="Treat TARGET as a card ID and use its board")
    p.set_defaults(func=cmd_find_member)

    p = sub.add_parser("labels", help="List labels on a board")
    p.add_argument("board", help="Board ID, shortLink, or URL")
    p.set_defaults(func=cmd_labels)

    p = sub.add_parser("create-label", help="Create a label on a board")
    p.add_argument("board", help="Board ID, shortLink, or URL")
    p.add_argument("--name", required=True, help="Label name")
    p.add_argument("--color", default="none", help="green, yellow, orange, red, purple, blue, sky, lime, pink, black (or *_light/*_dark), or none")
    p.set_defaults(func=cmd_create_label)

    # Checklists
    item_help = "Check item ID, or its text (exact, else a unique substring)"
    p = sub.add_parser("checklists", help="List checklists and items on a card")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.set_defaults(func=cmd_checklists)

    p = sub.add_parser("add-checklist", help="Create a checklist on a card, optionally with items")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("--name", required=True, help="Checklist name")
    p.add_argument("--item", action="append", help="Item text (repeatable)")
    p.add_argument("--items-file", dest="items_file", help="File with one item per line ('-' = stdin)")
    p.add_argument("--pos", help="Position: top, bottom, or a number")
    p.set_defaults(func=cmd_add_checklist)

    p = sub.add_parser("add-checkitem", help="Add items to a checklist on a card")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("--checklist", help="Checklist ID or name (optional if the card has one)")
    p.add_argument("--item", action="append", help="Item text (repeatable)")
    p.add_argument("--items-file", dest="items_file", help="File with one item per line ('-' = stdin)")
    p.add_argument("--checked", action="store_true", help="Add the items already checked")
    p.set_defaults(func=cmd_add_checkitem)

    for name, func, help_text in (
        ("check-item", cmd_check_item, "Mark a check item complete"),
        ("uncheck-item", cmd_uncheck_item, "Mark a check item incomplete"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("card", help="Card ID, shortLink, or URL")
        p.add_argument("item", help=item_help)
        p.add_argument("--checklist", help="Limit the match to this checklist (ID or name)")
        p.set_defaults(func=func)

    p = sub.add_parser("rename-checkitem", help="Rename a check item")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("item", help=item_help)
    p.add_argument("--name", required=True, help="New item text")
    p.add_argument("--checklist", help="Limit the match to this checklist (ID or name)")
    p.set_defaults(func=cmd_rename_checkitem)

    p = sub.add_parser("delete-checkitem", help="Delete a check item (destructive)")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("item", help=item_help)
    p.add_argument("--checklist", help="Limit the match to this checklist (ID or name)")
    p.add_argument("--yes", action="store_true", help="Confirm deletion")
    p.set_defaults(func=cmd_delete_checkitem)

    p = sub.add_parser("delete-checklist", help="Delete a whole checklist (destructive)")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("checklist", help="Checklist ID or name")
    p.add_argument("--yes", action="store_true", help="Confirm deletion")
    p.set_defaults(func=cmd_delete_checklist)

    # Attachments
    p = sub.add_parser("attachments", help="List attachments on a card")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.set_defaults(func=cmd_attachments)

    p = sub.add_parser("attach", help="Attach a link (--url) or upload a local file (--file)")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("--url", help="Link to attach")
    p.add_argument("--file", help="Local file to upload")
    p.add_argument("--name", help="Attachment name (defaults to the file name)")
    p.add_argument("--set-cover", dest="set_cover", action="store_true", help="Use as the card cover (images)")
    p.set_defaults(func=cmd_attach)

    p = sub.add_parser("download-attachment", help="Download uploaded attachments (images, videos, files) into the cache")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("attachment", nargs="*", help="Attachment IDs or names (default: all uploads)")
    p.add_argument("--kind", help="Only these kinds: image, video, audio, pdf, other (comma-separated)")
    p.add_argument("--out", help="Output directory (default: the trello cache dir)")
    p.add_argument("--no-overwrite", dest="no_overwrite", action="store_true", help="Keep existing files; save as name-2.ext")
    p.set_defaults(func=cmd_download_attachment)

    p = sub.add_parser("delete-attachment", help="Delete an attachment (destructive)")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("attachment", help="Attachment ID")
    p.add_argument("--yes", action="store_true", help="Confirm deletion")
    p.set_defaults(func=cmd_delete_attachment)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
