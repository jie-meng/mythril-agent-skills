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
import os
import re
import ssl
import sys
import unicodedata
import urllib.error
import urllib.request
from difflib import SequenceMatcher
from urllib.parse import urlencode, urlsplit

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
    try:
        ctx = _create_ssl_context()
        with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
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
        sys.exit(1)
    except urllib.error.URLError as e:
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
        lines.append(
            f"- **{_cell(card.get('name', '(unnamed)'))}** — ID: {card.get('id', '')} | "
            f"shortLink: {card.get('shortLink', '')} | due: {due} | labels: {_cell(labels) or '-'}"
        )
    if not cards:
        lines.append("(none)")
    return "\n".join(lines)


def format_card(card: dict) -> str:
    """Render full card detail."""
    lines = [f"## {_cell(card.get('name', '(unnamed)'))}", ""]
    for label, key in (("ID", "id"), ("Short link", "shortLink"), ("URL", "url"), ("Board", "idBoard"), ("List", "idList")):
        if card.get(key):
            lines.append(f"- **{label}**: {card[key]}")
    if card.get("due"):
        lines.append(f"- **Due**: {card['due']} (complete: {card.get('dueComplete', False)})")
    lines.append(f"- **Closed**: {card.get('closed', False)}")
    labels = ", ".join(l.get("name", "") for l in card.get("labels", []) if isinstance(l, dict))
    if labels:
        lines.append(f"- **Labels**: {_cell(labels)}")
    members = card.get("idMembers") or []
    if members:
        lines.append(f"- **Members**: {', '.join(members)}")
    lines += ["", "### Description", "", card.get("desc") or "(empty)"]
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
        lines.append(f"- **{_cell(label.get('name', '(unnamed)'))}** — ID: {label.get('id', '')} | color: {label.get('color', '')}")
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


def cmd_card(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    card = trello_request("GET", f"/cards/{card_id}", api_key, api_token) or {}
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


def cmd_create_card(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    list_id = parse_id(args.list_id)
    body: dict = {"idList": list_id, "name": args.name}
    if args.desc:
        body["desc"] = args.desc
    if args.due:
        body["due"] = args.due
    if args.pos:
        body["pos"] = args.pos
    labels = parse_csv(args.labels)
    if labels:
        body["idLabels"] = ",".join(labels)
    members = parse_csv(args.members)
    if members:
        body["idMembers"] = ",".join(members)
    card = trello_request("POST", "/cards", api_key, api_token, data=body) or {}
    print(format_write_result("Created card", card))


def cmd_update_card(args: argparse.Namespace) -> None:
    api_key, api_token = get_credentials()
    card_id = parse_id(args.card)
    body: dict = {}
    for key, value in (
        ("name", args.name),
        ("desc", args.desc),
        ("due", args.due),
        ("dueComplete", args.due_complete),
        ("pos", args.pos),
        ("closed", args.closed),
    ):
        if value is not None:
            body[key] = value
    if not body:
        print("ERROR: provide at least one field to update.", file=sys.stderr)
        sys.exit(1)
    card = trello_request("PUT", f"/cards/{card_id}", api_key, api_token, data=body) or {}
    print(format_write_result("Updated card", card))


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
    p.add_argument("--labels", help="Comma-separated label IDs")
    p.add_argument("--members", help="Comma-separated member IDs")
    p.add_argument("--pos", help="Position: top, bottom, or a number")
    p.set_defaults(func=cmd_create_card)

    p = sub.add_parser("update-card", help="Update card fields")
    p.add_argument("card", help="Card ID, shortLink, or URL")
    p.add_argument("--name", help="New name")
    p.add_argument("--desc", help="New description")
    p.add_argument("--due", help="New due date")
    p.add_argument("--due-complete", dest="due_complete", choices=("true", "false"), help="Mark due complete/incomplete")
    p.add_argument("--pos", help="New position: top, bottom, or a number")
    p.add_argument("--closed", choices=("true", "false"), help="Archive (true) or unarchive (false)")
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

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
