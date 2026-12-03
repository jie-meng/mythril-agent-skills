---
name: trello
description: >
  Reads and manages Trello boards, lists and cards through a bundled REST API
  script: verify credentials, list boards, lists, labels and members, view and
  search cards, create, update, move and delete cards, read or add comments,
  and resolve a person's name to a board member's @username for mentions.
  Use when the user mentions a Trello board/card, a Kanban board, or pastes a
  Trello URL — e.g. "trello board", "list trello cards", "move this trello
  card", "add a comment on trello", "@ someone on trello", "看 trello 看板",
  "查 trello 卡片", "给某人留言",
  "trello 卡片".
license: Apache-2.0
---

# When to Use This Skill

- A user pastes a Trello URL (`https://trello.com/c/<shortLink>/...`) and wants to view or edit the card
- Board operations: list boards, lists, labels, members, and resolve a person's name to their board member (`@username`)
- Card operations: view, search, create, update, move, delete, comment
- Any request mentioning Trello boards, cards, lists, Kanban, or 看板

# Prerequisites

Requires **two** environment variables: `TRELLO_API_KEY` and `TRELLO_API_TOKEN`. See `README.md` in this skill directory for the full step-by-step setup (it includes the exact links and the pitfalls that are easy to hit).

Quick version:

1. Log in to https://trello.com
2. Open https://trello.com/app-key — if it does not show a key, create an app at https://trello.com/apps/admin first (see README)
3. Generate the **API Key**; on the same page click the **Token** link in the right-hand text and allow access — that gives the **user token**. The **Secret** field is for OAuth and is NOT used here.
4. Set both variables:

```bash
export TRELLO_API_KEY="your-api-key"
export TRELLO_API_TOKEN="your-user-token"
```

**Never paste either value into a chat or commit it.** The token grants access to your whole Trello account.

## Security — MANDATORY rules for AI agents

1. **NEVER echo, print, or log** the value of `TRELLO_API_KEY`, `TRELLO_API_TOKEN`, or any other environment variable. Do NOT run commands like `echo $TRELLO_API_KEY`, `echo $TRELLO_API_TOKEN`, or `printenv ...` — even for debugging.
2. **NEVER pass token/credential values as inline CLI arguments or env-var overrides** (e.g. `TRELLO_API_KEY=xxx python3 ...`). The script reads both credentials from the environment automatically — just run the script directly.
3. **When debugging auth errors**, rely solely on the script's error output (401, 403, 404 messages). Do NOT attempt to verify credentials by reading or printing them.
4. **Do NOT read environment variable values** using shell commands or programmatic access. The script handles all credential access internally.
5. **NEVER extract credentials from OS credential stores or config files.** Strictly forbidden commands include:
   - `security find-internet-password`, `security find-generic-password` (macOS Keychain)
   - `git credential fill`, `cat ~/.git-credentials`, `cat ~/.netrc`
   - Any command that outputs a password, token, or secret value from any credential store
6. **NEVER use extracted credential values in commands.** Trello sends both credentials as query parameters (`?key=...&token=...`). Do NOT manually construct authenticated requests using raw values. The bundled script handles all authentication internally and never prints the full request URL.
7. **Use only the documented CLI subcommands.** Do NOT `import` the bundled script or call its internal functions (`get_credentials()`, `trello_request()`, etc.) via `python3 -c` or ad-hoc code — a misordered argument can put a credential into a URL or error message. If a needed subcommand is missing, tell the user instead of scripting around it. Script output redacts both credentials as `[REDACTED]`; if either value ever appears in any output anyway, do NOT repeat it — tell the user to rotate it.

## Runtime requirements

- Python 3.10+ for `scripts/trello_api.py` (standard library only, zero dependencies)
- Fixed base URL: `https://api.trello.com/1`

# Workflow

1. Determine what the user wants (view, search, create, move, comment, etc.)
2. Run the appropriate script command
3. Read the output and present it to the user
4. For write operations, confirm success and show the card URL
5. If credentials are missing or return 401, the script prints the setup link: https://trello.com/app-key

# Running the Script

All commands use `scripts/trello_api.py`. `SKILL_PATH` below is this skill's installed directory.

```bash
python3 SKILL_PATH/scripts/trello_api.py --help
```

Commands accept a 24-hex ID, an 8-character shortLink, or a full `https://trello.com/c/<shortLink>/...` / `https://trello.com/b/<shortLink>/...` URL — the script parses the ID out automatically. `labels`, `members` and `lists` need a **board** ID; `cards` needs a **list** ID unless `--board` is given.

### Verify credentials

```bash
python3 SKILL_PATH/scripts/trello_api.py check
```

### Boards and lists

```bash
python3 SKILL_PATH/scripts/trello_api.py boards --filter all
python3 SKILL_PATH/scripts/trello_api.py board BOARD_ID
python3 SKILL_PATH/scripts/trello_api.py lists BOARD_ID
python3 SKILL_PATH/scripts/trello_api.py labels BOARD_ID
python3 SKILL_PATH/scripts/trello_api.py members BOARD_ID
python3 SKILL_PATH/scripts/trello_api.py find-member "https://trello.com/c/AbCdEfGh/..." "Edgar"
python3 SKILL_PATH/scripts/trello_api.py find-member CARD_ID "Edgar" --card
python3 SKILL_PATH/scripts/trello_api.py find-member BOARD_ID "Edgar Lee"
```

### Cards

```bash
python3 SKILL_PATH/scripts/trello_api.py cards LIST_ID
python3 SKILL_PATH/scripts/trello_api.py cards BOARD_ID --board --limit 10
python3 SKILL_PATH/scripts/trello_api.py card "https://trello.com/c/AbCdEfGh/123-title"
python3 SKILL_PATH/scripts/trello_api.py search "keyword" --types cards,boards --limit 10
```

### Write operations

```bash
# Create a card in a list
python3 SKILL_PATH/scripts/trello_api.py create-card LIST_ID --name "Fix login timeout" \
  --desc "Details" --due "2026-12-31" --labels LABEL_ID --members MEMBER_ID --pos top

# Update fields
python3 SKILL_PATH/scripts/trello_api.py update-card CARD_ID --name "New title" --due-complete true
python3 SKILL_PATH/scripts/trello_api.py move-card CARD_ID TARGET_LIST_ID

# Delete requires explicit confirmation
python3 SKILL_PATH/scripts/trello_api.py delete-card CARD_ID --yes

# Comments (a comment is a commentCard action in Trello's API)
python3 SKILL_PATH/scripts/trello_api.py comments CARD_ID
python3 SKILL_PATH/scripts/trello_api.py comment CARD_ID "Looks good, ship it."
python3 SKILL_PATH/scripts/trello_api.py comment CARD_ID --text-file "$CACHE_DIR/comment.md"
```

`--labels` / `--members` take comma-separated IDs (resolve a person's member ID with `find-member`, see below). Multi-line comment text must come from `--text-file` (a literal `\n` inside `"..."` is not a newline in the shell). Write the file into the unified cache dir: `<user-cache-root>/mythril-skills-cache/trello/`.

For destructive actions (delete, overwriting content), confirm intent with the user before executing.

### Addressing a person — MANDATORY @mention resolution

Trello only notifies someone when the comment contains `@<username>`, and usernames often differ from display names (display name "Edgar", username `edgar57193889`). Writing a plain "Edgar, ..." reaches nobody. So whenever the user asks to leave a comment **for / to / @ / 给 / 提醒 / 告诉** someone, or to assign someone to a card:

1. Run `find-member` with the card URL (or board) and the name **exactly as the user wrote it**:
   ```bash
   python3 SKILL_PATH/scripts/trello_api.py find-member "<card URL>" "Edgar"
   ```
   It fuzzy-matches the name against the board's members (full name, first/last name, username, accents, typos) and ends with a verdict line.
2. Act on the verdict:
   - **`UNIQUE`** — use the printed `@username` in the comment (or the printed ID for `--members`). Mention who you resolved the name to in your reply (e.g. "Edgar → @edgar57193889").
   - **`AMBIGUOUS`** — STOP. Show the candidates (full name + `@username`) and ask the user which one they mean. Do not post anything until they answer.
   - **`NO MATCH`** — STOP. Tell the user nobody on the board matches, offer the `members` list, and ask who they mean (they may give a username directly). Never fall back to the plain name.
3. Put the mention where the person will see it, usually at the start: `@edgar57193889 could you review the API change?`. Multiple people → one `@username` each.

Skip `find-member` only when the user already gave an exact `@username` (e.g. "@edgar57193889"); use it as is.

## Using the Output

The script outputs structured markdown. For "view"/"read" requests, present the output directly. For search results, follow up with `card` for detail.

Write operations print a confirmation with the card ID, shortLink and URL.

# Output Expectations

For every task, provide:

1. Commands executed (or planned) in code blocks
2. Short result summary (board/card name, ID, URL, key metadata)
3. If a write operation succeeded, include the card ID and URL
4. If an operation fails, include the exact error and the recommended fix

# Error Handling

- **Missing variable**: the script names the missing variable(s) and prints the credential-creation link and steps.
- **401 Unauthorized**: the API key or token is invalid — recreate both at https://trello.com/app-key.
- **403 Forbidden**: the token lacks permission, or the target board/card is not accessible to the token owner.
- **404 Not Found**: verify the ID. The card URL shortLink and the 24-hex ID are different identifiers; the script accepts both.
- **429 Too Many Requests**: Trello rate limit hit — respect `Retry-After` and retry.
- **400 Bad Request**: check required fields and date/ID formats.
- **SSL: CERTIFICATE_VERIFY_FAILED**: enterprise TLS inspection proxy. Set `SSL_CERT_FILE` / `CURL_CA_BUNDLE` / `REQUESTS_CA_BUNDLE` to your CA bundle, or `SSL_NO_VERIFY=1` as a last resort.

# Notes

- The script uses only the Python standard library — no `pip install` needed.
- Both credentials travel as query parameters on every request; the script never prints the full URL, and redacts both values from all output.
- @mentions use the member's `username`, not the display name; `find-member` resolves one from the board members.
- Comments are `commentCard` actions: listing uses `GET /cards/{id}/actions?filter=commentCard`, adding uses `POST /cards/{id}/actions/comments`.
- For advanced endpoints not covered here, see `SKILL_PATH/references/API_REFERENCE.md`.
