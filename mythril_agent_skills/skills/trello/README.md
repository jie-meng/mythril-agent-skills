# Trello

Read and manage Trello boards, lists and cards from an AI coding assistant.

## Setup: getting the API key and token (read this first)

Trello needs **two** credentials. Both are required on every API call — the key identifies your app, the token authorizes access to your account. The key alone cannot read any data.

> **Do not paste either value into a chat, issue, or commit.** The token grants access to your entire Trello account.

### Step 1 — Log in

Log in to Trello at https://trello.com.

### Step 2 — Create an app (needed before a key exists)

Open https://trello.com/app-key first. If the page does not show an API key, you must create an app:

1. Go to https://trello.com/apps/admin (also works: https://trello.com/power-ups/admin)
2. Click **New** in the upper-right corner
3. On the "New App" form:
   - **My app will use Power-up capabilities** vs **My app doesn't use Power-up capabilities** → choose **"My app doesn't use Power-up capabilities"**. This controls whether the app can modify the Trello UI and **cannot be changed after creation**. You only need API access, so the "doesn't use" option is correct.
   - **App name**: anything, e.g. `mythril-skills` (can be changed later)
   - **Workspace**: pick your workspace
   - **Callback URL(s) (required)**: Trello requires a value even for key-only usage. Fill a local placeholder such as `http://localhost:8766/callback`. It is never used because we do not use OAuth flows.
   - **Client security type**: **Public** (we do not need a client secret)
4. Click **Create**

### Step 3 — Generate the API key

In the new app's page, find the **API Key** section:

1. Click **Generate a new API Key** (some versions show a confirmation dialog — confirm)
2. Copy the 32-character **Key**

Page reference: https://trello.com/app-key

### Step 4 — Generate the user token (this is the confusing part)

On the same **API Key** page there is a paragraph on the right:

> "Most developers will need to ask each user to **authorize** your application. If you are looking to build an application for yourself, or are doing local testing, you can manually generate a **Token**."

The word **Token** at the end is a **clickable link**. Click it → the authorization page appears → click **Allow** → the resulting long string is your **user token**.

Equivalent manual URL (replace `<KEY>` with your API key):

```
https://trello.com/1/authorize?expiration=never&name=mythril-skills&scope=read,write&response_type=token&key=<KEY>
```

- `scope=read,write` is enough for this skill. Add `account` only if you need member email addresses.
- `expiration=never` keeps the token valid until revoked.

**Common mistake:** the **Secret** field next to the key is **not** the token. It is for OAuth 1 / server-side flows and is not used by this skill. The token is only obtained through the **Token** link / `/1/authorize` flow.

### Step 5 — Set the environment variables

Add both variables to your shell config (`~/.zshrc` on macOS with zsh):

```bash
export TRELLO_API_KEY="your-api-key"
export TRELLO_API_TOKEN="your-user-token"
```

Then reload:

```bash
source ~/.zshrc
```

Notes for zsh:
- `read -p` is a **bash** option; in zsh it means "read from coprocess" and will fail. Use `echo -n "prompt: "; read -rs VAR` if you want a hidden prompt.
- A non-interactive shell (as most AI agents use) does not source `.zshrc`. You do not need to work around that: when the variables are missing, the script loads them from your shell config itself, without printing them.

### Step 6 — Verify

```bash
python3 mythril_agent_skills/skills/trello/scripts/trello_api.py check
```

A successful run prints your Trello username, name, ID and profile URL, and no credential values.

## Commands

All commands are:

```bash
python3 SKILL_PATH/scripts/trello_api.py <subcommand> [args]
```

| Subcommand | Purpose |
|---|---|
| `check` | Verify both credentials and show your identity |
| `boards [--filter all\|members\|starred\|organization]` | List your boards |
| `board BOARD_ID` | Show board detail |
| `lists BOARD_ID` | List lists on a board |
| `labels BOARD_ID` | List labels on a board |
| `members BOARD_ID` | List members of a board |
| `find-member BOARD_OR_CARD NAME [--card]` | Fuzzy-match a person's name to a board member and print the `@username` to mention (verdict: unique / ambiguous / no match) |
| `cards TARGET [--board] [--limit N]` | List cards in a list (or board with `--board`) |
| `card CARD_ID` | Show full card detail |
| `search QUERY [--types cards,boards] [--limit N]` | Search cards/boards/members |
| `create-card LIST_ID --name NAME [--desc] [--start] [--due] [--due-reminder] [--labels] [--members] [--pos]` | Create a card (labels by name or ID, members by ID or username) |
| `update-card CARD_ID [--name] [--desc] [--start\|--clear-start] [--due\|--clear-due] [--due-reminder] [--complete] [--pos] [--closed] [--add-labels] [--remove-labels] [--add-members] [--remove-members]` | Update card fields, completion (`--complete true\|false`), dates, labels and members |
| `move-card CARD_ID LIST_ID` | Move a card to another list |
| `delete-card CARD_ID --yes` | Delete a card (requires `--yes`) |
| `comments CARD_ID` | List comments on a card |
| `comment CARD_ID [TEXT] [--text-file PATH]` | Add a comment |
| `checklists CARD_ID` | List checklists with progress and items |
| `add-checklist CARD_ID --name NAME [--item TEXT]... [--items-file PATH]` | Create a checklist, optionally with items |
| `add-checkitem CARD_ID [--checklist NAME_OR_ID] --item TEXT... [--checked]` | Add items to a checklist |
| `check-item` / `uncheck-item CARD_ID ITEM [--checklist]` | Tick / untick an item (by ID or text) |
| `rename-checkitem CARD_ID ITEM --name TEXT` | Rename an item |
| `delete-checkitem CARD_ID ITEM --yes` / `delete-checklist CARD_ID CHECKLIST --yes` | Delete an item / a whole checklist |
| `attachments CARD_ID` | List attachments (kind: image, video, audio, pdf, other, link) |
| `attach CARD_ID (--url URL \| --file PATH) [--name] [--set-cover]` | Attach a link or upload a file |
| `download-attachment CARD_ID [ATTACHMENT...] [--kind image,video] [--out DIR]` | Download uploads into the cache so images/videos/PDFs can be viewed |
| `delete-attachment CARD_ID ATTACHMENT_ID --yes` | Delete an attachment |

IDs can be a 24-hex ID, an 8-character shortLink, or a `trello.com/c/...` / `trello.com/b/...` URL.

## Cache

Temporary artifacts (e.g. a multi-line comment body) and downloaded attachments (`attachments/<card>/`) go under the unified cache directory:

```
<user-cache-root>/mythril-skills-cache/trello/
```

On macOS that is `~/Library/Caches/mythril-skills-cache/trello/`.

## Notes

- Standard library only — no `pip install` needed.
- Credentials are sent as query parameters (`?key=...&token=...`) on every request. Script errors print only the HTTP method and path, never the full URL, and both values are redacted as `[REDACTED]` in all output.
- Comments are `commentCard` actions in Trello's API: listing uses `GET /cards/{id}/actions?filter=commentCard`, adding uses `POST /cards/{id}/actions/comments`.
- Attachment downloads use an `Authorization: OAuth ...` header (Trello rejects query-string credentials for files). The script only downloads `https://trello.com` attachment URLs and strips the header if a redirect leaves Trello.
- Custom fields are not supported.
- See `references/API_REFERENCE.md` for endpoints, fields, limits and error codes.
