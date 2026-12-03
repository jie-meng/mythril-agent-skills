# Trello REST API Reference

Official docs: https://developer.atlassian.com/cloud/trello/rest/
Getting credentials: https://trello.com/app-key

Base URL used by this skill: `https://api.trello.com/1`

## Authentication

Every request carries both credentials as **query parameters**:

```
GET https://api.trello.com/1/members/me?key=<TRELLO_API_KEY>&token=<TRELLO_API_TOKEN>
```

| Variable | Meaning | Scope |
|---|---|---|
| `TRELLO_API_KEY` | Identifies the Trello app/Power-Up | Public by itself; grants no data access |
| `TRELLO_API_TOKEN` | User token authorizing the account | Secret — grants access to the whole account |

Required scopes for this skill: `read,write`. `account` is only needed to read member emails.

Never log or print the full request URL — it contains both credentials.

## Identifiers

| Identifier | Format | Where used |
|---|---|---|
| Card / board / list / label / member ID | 24 hex characters | All resource endpoints |
| Card / board shortLink | 8 alphanumeric characters, case-sensitive | Card and board URLs (`/c/...`, `/b/...`) and most card/board endpoints |
| Full URL | `https://trello.com/c/<shortLink>/<slug>` or `https://trello.com/b/<shortLink>/<slug>` | Accepted by the script's ID parser |

The script's `extract_id()` accepts a bare 24-hex ID, a bare shortLink, or a full Trello URL.

## Endpoint map

| Skill command | Method and endpoint | Key response fields |
|---|---|---|
| `check` | `GET /members/me` | `id`, `username`, `fullName`, `url` |
| `boards` | `GET /members/me/boards` | array of boards; `?filter=all\|members\|starred\|organization` |
| `board` | `GET /boards/{id}` | `name`, `desc`, `url`, `shortLink`, `closed` |
| `lists` | `GET /boards/{id}/lists` | `id`, `name`, `closed` |
| `labels` | `GET /boards/{id}/labels` | `id`, `name`, `color` |
| `members` | `GET /boards/{id}/members` | `id`, `username`, `fullName` |
| `find-member` | `GET /cards/{id}?fields=idBoard` (card target only), then `GET /boards/{id}/members` | matched `username` (for `@username` mentions), `id` (for `idMembers`) |
| `cards --board` | `GET /boards/{id}/cards` | `id`, `name`, `shortLink`, `due`, `labels`, `idMembers` |
| `cards` | `GET /lists/{id}/cards` | same as board cards |
| `card` | `GET /cards/{id}?checklists=all&members=true&attachments=true` | full card: `idBoard`, `idList`, `desc`, `start`, `due`, `dueReminder`, `dueComplete`, `labels`, `members`, `checklists`, `attachments`, `url` |
| `search` | `GET /search` | `cards`, `boards`, `members` arrays; params `query`, `types`, `limit` |
| `create-label` | `POST /boards/{id}/labels` | body `name`, `color` (or `null`) |
| `create-card` | `POST /cards` | body `idList`, `name`, `desc`, `start`, `due`, `dueReminder`, `pos`, `idLabels` (comma-separated), `idMembers` (comma-separated); label names / usernames are resolved via `GET /lists/{id}?fields=idBoard` + board labels/members |
| `update-card` | `PUT /cards/{id}` | any of `name`, `desc`, `start`, `due` (`null` clears), `dueReminder` (minutes, `-1` = none), `dueComplete` (`--complete`: the card's "mark complete" circle, independent of a due date), `pos`, `closed` |
| `update-card --add-labels` / `--remove-labels` | `POST /cards/{id}/idLabels?value=<labelId>` / `DELETE /cards/{id}/idLabels/{labelId}` | |
| `update-card --add-members` / `--remove-members` | `POST /cards/{id}/idMembers?value=<memberId>` / `DELETE /cards/{id}/idMembers/{memberId}` | |
| `move-card` | `PUT /cards/{id}/idList` | `value=<targetListId>` |
| `delete-card` | `DELETE /cards/{id}` | destructive |
| `comments` | `GET /cards/{id}/actions?filter=commentCard` | action objects: `id`, `date`, `idMemberCreator`, `data.text` |
| `comment` | `POST /cards/{id}/actions/comments` | body `text`; max length 16384 |
| `checklists` | `GET /cards/{id}/checklists` | `id`, `name`, `pos`, `checkItems[]` (`id`, `name`, `state` = `complete`/`incomplete`, `pos`, `due`) |
| `add-checklist` | `POST /cards/{id}/checklists` then `POST /checklists/{id}/checkItems` per item | body `name`, `pos`; item body `name`, `pos`, `checked` (the card route accepts a shortLink; `POST /checklists` needs a 24-hex `idCard`) |
| `add-checkitem` | `POST /checklists/{id}/checkItems` | body `name`, `pos`, `checked` |
| `check-item` / `uncheck-item` / `rename-checkitem` | `PUT /cards/{cardId}/checkItem/{itemId}` | body `state` or `name` |
| `delete-checkitem` | `DELETE /checklists/{id}/checkItems/{itemId}` | destructive |
| `delete-checklist` | `DELETE /checklists/{id}` | destructive |
| `attachments` | `GET /cards/{id}/attachments` | `id`, `name`, `fileName`, `url`, `bytes`, `mimeType`, `isUpload`, `date` |
| `attach --url` | `POST /cards/{id}/attachments` | JSON body `url`, `name`, `setCover` |
| `attach --file` | `POST /cards/{id}/attachments` | `multipart/form-data`: `file`, `name`, `setCover` |
| `download-attachment` | `GET <attachment url>` (`https://trello.com/1/cards/{id}/attachments/{id}/download/{file}`) | header `Authorization: OAuth oauth_consumer_key="<key>", oauth_token="<token>"` — query-string credentials are rejected for files |
| `delete-attachment` | `DELETE /cards/{id}/attachments/{attachmentId}` | destructive |

The older `GET /cards/{id}/comments` and `POST /cards/{id}/comments` routes are no longer available; use the `/actions` forms above.

## Limits

- Trello applies rate limits per token; bulk operations should back off on HTTP 429 and respect `Retry-After`.
- `/search` `limit` is capped per type; the script clamps to 1–100.
- Comment text: 1–16384 characters.
- Attachment uploads: 10 MB per file on free workspaces, 250 MB on paid (HTTP 413 above the limit).
- Custom fields (`/cards/{id}/customFieldItems`) need the Custom Fields Power-Up and are not wrapped by the script.
- List cards: the script truncates client-side with `--limit` (default 100).

## Error codes

| Code | Meaning | Fix |
|---|---|---|
| 400 | Bad request | Check required fields, date format and IDs |
| 401 | Invalid API key or token | Regenerate both at https://trello.com/app-key |
| 403 | Forbidden | Token lacks permission or resource is not visible to the token owner |
| 404 | Not found | Verify the ID and that the resource exists |
| 429 | Rate limited | Back off and retry; respect `Retry-After` |
| 5xx | Trello-side error | Retry later; check https://status.trello.com |

## Security notes

- The API key alone is public and grants no data access; the token is a full account credential.
- Revoke a leaked token immediately from the app's API Key page.
- This skill's script registers both values with `secret_guard`, redacting them (including URL-encoded forms) from all stdout/stderr, and refuses misordered arguments that could place a credential into a URL path or error message.
