---
name: trello
description: >
  Reads and manages Trello boards, lists and cards through a bundled REST API
  script: list boards, lists, labels and members; view, search, create,
  update, move and delete cards; set dates, labels and members; manage
  checklists (add, check off, rename, delete items); list, attach, upload and
  download attachments so images, videos and PDFs on a card can be viewed;
  read or add comments; resolve a person's name to a board member's @username.
  Use when the user mentions a Trello board/card, a Kanban board, or pastes a
  Trello URL — e.g. "trello board", "move this trello card", "check off the
  checklist", "mark card complete", "看看卡片上的截图", "add a comment on trello", "@ someone on
  trello", "看 trello 看板", "查 trello 卡片", "勾掉 checklist", "给某人留言",
  "trello 卡片".
license: Apache-2.0
---

# When to Use This Skill

- A user pastes a Trello URL (`https://trello.com/c/<shortLink>/...`) and wants to view or edit the card
- Board operations: list boards, lists, labels, members, and resolve a person's name to their board member (`@username`)
- Card operations: view, search, create, update, move, delete, comment
- Card details: mark complete / not complete, start/due dates and reminders, adding/removing labels and members
- Checklists: list, create (with items), add items, check/uncheck, rename, delete
- Attachments: list, attach a link, upload a local file, **download images / videos / PDFs to look at them**, delete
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
8. **NEVER read or `source` shell config files** (`~/.zshrc`, `~/.bashrc`, `~/.bash_profile`, `~/.profile`, `config.fish`, a PowerShell profile) to find a credential, and do not ask the user to restart or re-launch the agent first. When a variable is missing from the agent's environment, the script loads it itself from the user's shell config (or Windows user environment variables) without printing it — just run the script. If it still reports the variable as not set, it is not configured there either: tell the user to set it up (e.g. `skills-check trello`).

## Runtime requirements

- Python 3.10+ for `scripts/trello_api.py` (standard library only, zero dependencies)
- Fixed base URL: `https://api.trello.com/1`

# Workflow

1. Determine what the user wants (view, search, create, move, comment, etc.)
2. Run the appropriate script command
3. Read the output and present it to the user
4. For write operations, confirm success and show the card URL
5. When the question depends on what a card's images or videos show, download them and look (see Attachments) instead of guessing from the file name
6. If credentials are missing or return 401, the script prints the setup link: https://trello.com/app-key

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
python3 SKILL_PATH/scripts/trello_api.py card "https://trello.com/c/AbCdEfGh/123-title"   # incl. checklists + attachments
python3 SKILL_PATH/scripts/trello_api.py search "keyword" --types cards,boards --limit 10
```

### Write operations

```bash
# Create a card in a list
python3 SKILL_PATH/scripts/trello_api.py create-card LIST_ID --name "Fix login timeout" \
  --desc "Details" --due "2026-12-31" --labels LABEL_ID --members MEMBER_ID --pos top

# Update fields
python3 SKILL_PATH/scripts/trello_api.py update-card CARD_ID --name "New title"

# Mark complete — the circle next to the card title (no due date needed); false = reopen
python3 SKILL_PATH/scripts/trello_api.py update-card CARD_ID --complete true
python3 SKILL_PATH/scripts/trello_api.py move-card CARD_ID TARGET_LIST_ID

# Dates: start, due, reminder (minutes before due, or 'none'); clear with --clear-due / --clear-start
python3 SKILL_PATH/scripts/trello_api.py update-card CARD_ID --start 2026-12-01 --due 2026-12-15T10:00:00Z --due-reminder 1440

# Labels and members on an existing card (labels by name or ID; members by ID or @username)
python3 SKILL_PATH/scripts/trello_api.py update-card CARD_ID --add-labels "Bug,Urgent" --remove-labels Feature
python3 SKILL_PATH/scripts/trello_api.py update-card CARD_ID --add-members @edgar57193889 --remove-members MEMBER_ID

# Delete requires explicit confirmation
python3 SKILL_PATH/scripts/trello_api.py delete-card CARD_ID --yes

# Comments (a comment is a commentCard action in Trello's API)
python3 SKILL_PATH/scripts/trello_api.py comments CARD_ID
python3 SKILL_PATH/scripts/trello_api.py comment CARD_ID "Looks good, ship it."
python3 SKILL_PATH/scripts/trello_api.py comment CARD_ID --text-file "$CACHE_DIR/comment.md"
```

`--labels` / `--add-labels` / `--remove-labels` take comma-separated label IDs or **names** (an unnamed label can be given by its color); an unknown or duplicate name fails and lists the board's labels — ask the user which one they mean. The card's current labels are on the `Labels:` line of `card`. The skill only adds and removes existing labels; it does not create or delete board labels (create those in Trello). `--members` / `--add-members` / `--remove-members` take member IDs or exact usernames; a person's **name** must go through `find-member` first (see below). Adding a label/member already on the card, or removing one that is not, is skipped. Multi-line comment text must come from `--text-file` (a literal `\n` inside `"..."` is not a newline in the shell). Write the file into the unified cache dir: `<user-cache-root>/mythril-skills-cache/trello/`.

For destructive actions (delete, overwriting content), confirm intent with the user before executing.

### Checklists

```bash
python3 SKILL_PATH/scripts/trello_api.py checklists CARD_ID
python3 SKILL_PATH/scripts/trello_api.py add-checklist CARD_ID --name "Release" --item "Write changelog" --item "Tag release"
python3 SKILL_PATH/scripts/trello_api.py add-checklist CARD_ID --name "QA" --items-file "$CACHE_DIR/items.txt"   # one item per line
python3 SKILL_PATH/scripts/trello_api.py add-checkitem CARD_ID --checklist "Release" --item "Publish"
python3 SKILL_PATH/scripts/trello_api.py check-item CARD_ID "changelog"
python3 SKILL_PATH/scripts/trello_api.py uncheck-item CARD_ID "Tag release" --checklist Release
python3 SKILL_PATH/scripts/trello_api.py rename-checkitem CARD_ID "Publish" --name "Publish to PyPI"
python3 SKILL_PATH/scripts/trello_api.py delete-checkitem CARD_ID ITEM_ID --yes
python3 SKILL_PATH/scripts/trello_api.py delete-checklist CARD_ID "QA" --yes
```

Items are addressed by item ID or by text: an exact (case-insensitive) match wins, otherwise a unique substring. When the text matches several items the command fails and lists them — pass the item ID or `--checklist` instead of guessing. `--checklist` may be omitted when the card has only one checklist.

### Attachments — viewing images, videos and files

```bash
python3 SKILL_PATH/scripts/trello_api.py attachments CARD_ID
python3 SKILL_PATH/scripts/trello_api.py download-attachment CARD_ID                     # all uploads
python3 SKILL_PATH/scripts/trello_api.py download-attachment CARD_ID --kind image,video
python3 SKILL_PATH/scripts/trello_api.py download-attachment CARD_ID "screenshot.png" ATTACHMENT_ID
python3 SKILL_PATH/scripts/trello_api.py attach CARD_ID --file ./screenshot.png [--set-cover]
python3 SKILL_PATH/scripts/trello_api.py attach CARD_ID --url "https://github.com/org/repo/pull/12" --name "PR #12"
python3 SKILL_PATH/scripts/trello_api.py delete-attachment CARD_ID ATTACHMENT_ID --yes
```

Each attachment is tagged `image`, `video`, `audio`, `pdf`, `other` (uploads) or `link`. `download-attachment` saves uploads into the unified cache, `<user-cache-root>/mythril-skills-cache/trello/attachments/<card>/`, and prints each saved path. Then look at the content:

- **image** → open the printed path with your image-reading tool (e.g. Read). If the user asked about a card "with a screenshot", always download and look before answering.
- **video** → you cannot watch a video directly. Extract frames with ffmpeg (the `ffmpeg` skill if installed), e.g. one frame every 2 seconds, capped at about 20 frames, into the same cache folder, then view the frames in order; `ffprobe` gives the duration. Say that your understanding comes from sampled frames.
- **pdf** → read it with the `pdf` skill if installed; **audio** → describe metadata via `ffprobe` unless a transcription tool is available.
- **link** attachments are external URLs — they are never downloaded with Trello credentials; open them with a web tool if needed.

Downloads send the credentials in an `Authorization` header (Trello requires it for files); the script refuses any non-`https://trello.com` URL and drops the header on a redirect to another host. Never try to fetch an attachment URL yourself with curl or a web tool.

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
- **413 Payload Too Large**: the upload exceeds the board's attachment limit (10 MB on free workspaces, 250 MB on paid).
- **SSL: CERTIFICATE_VERIFY_FAILED**: enterprise TLS inspection proxy. Set `SSL_CERT_FILE` / `CURL_CA_BUNDLE` / `REQUESTS_CA_BUNDLE` to your CA bundle, or `SSL_NO_VERIFY=1` as a last resort.

# Notes

- The script uses only the Python standard library — no `pip install` needed.
- Both credentials travel as query parameters on every request; the script never prints the full URL, and redacts both values from all output.
- @mentions use the member's `username`, not the display name; `find-member` resolves one from the board members.
- Comments are `commentCard` actions: listing uses `GET /cards/{id}/actions?filter=commentCard`, adding uses `POST /cards/{id}/actions/comments`.
- Custom fields are not supported (they need the Custom Fields Power-Up and per-type value shapes); tell the user if they ask.
- For advanced endpoints not covered here, see `SKILL_PATH/references/API_REFERENCE.md`.
