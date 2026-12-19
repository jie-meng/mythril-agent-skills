---
name: jira
description: >
  Reads and manages Jira Cloud issues through a bundled REST API script: view,
  search (JQL), create, edit, assign, transition, comment, link, and list
  boards/sprints. Use when the user mentions a Jira issue key (e.g. PROJ-123),
  pastes a Jira URL, or asks to work with Jira issues, epics, or sprints — e.g.
  "jira ticket", "move ticket", "search jira", "看卡", "看 jira", "建个 jira".
license: Apache-2.0
---

# When to Use This Skill

- A user mentions a Jira issue key (e.g. `PROJ-123`) or pastes a Jira URL and wants details
- Issue operations: view, search, create, edit, assign, move/transition, comment, link, download attachments
- Sprint/board operations: list boards, list sprints, view sprint issues
- Any request mentioning Jira tickets, cards, or stories

# Prerequisites

Requires `ATLASSIAN_API_TOKEN` and `ATLASSIAN_USER_EMAIL`. See `README.md` in this skill directory for setup.

- `ATLASSIAN_API_TOKEN` (**required**) — Atlassian API token
- `ATLASSIAN_USER_EMAIL` (**required**) — Atlassian account email, used for Basic auth
- `JIRA_BASE_URL` (optional — takes precedence) — e.g. `https://yoursite.atlassian.net` or a custom Cloud domain
- `ATLASSIAN_BASE_URL` (optional — shared fallback) — e.g. `https://yoursite.atlassian.net`

Base URL resolution: `JIRA_BASE_URL` > `ATLASSIAN_BASE_URL`. When neither is set, issue commands accept a full Jira URL instead of an issue key. For commands without a specific issue (search, create, boards, sprints, myself), one of these base URLs is required.

**Pasted URLs are host-checked**: credentials are only sent to the configured base URL's host, or to an `*.atlassian.net` site when no base URL is configured (or the configured one is itself on atlassian.net). Plain `http://` URLs are refused. If the script refuses a URL, tell the user — do not work around it.

If your Confluence and Jira share the same base URL, set only `ATLASSIAN_BASE_URL`. If they differ, set `JIRA_BASE_URL` for Jira and `CONFLUENCE_BASE_URL` for Confluence.

## Security — MANDATORY rules for AI agents

1. **NEVER echo, print, or log** the values of `ATLASSIAN_API_TOKEN`, `ATLASSIAN_USER_EMAIL`, `ATLASSIAN_BASE_URL`, `JIRA_BASE_URL`, `CONFLUENCE_BASE_URL`, or any other environment variable. Do NOT run commands like `echo $ATLASSIAN_API_TOKEN` or `printenv ATLASSIAN_API_TOKEN` — even for debugging.
2. **NEVER pass token/credential values as inline CLI arguments or env-var overrides** (e.g. `ATLASSIAN_API_TOKEN=xxx python3 ...`). The script reads credentials from the environment automatically — just run the script directly.
3. **When debugging auth errors**, rely solely on the script's error output (401, 403, 404 messages). Do NOT attempt to verify tokens by reading or printing them.
4. **Do NOT read environment variable values** using shell commands or programmatic access. The script handles all credential access internally.
5. **NEVER extract credentials from OS credential stores or config files.** Strictly forbidden commands include:
   - `security find-internet-password`, `security find-generic-password` (macOS Keychain)
   - `git credential fill`, `cat ~/.git-credentials`, `cat ~/.netrc`
   - Any command that outputs a password, token, or secret value from any credential store
6. **NEVER use extracted credential values in commands.** Do NOT manually construct authenticated requests using raw credential values. The bundled script handles all authentication internally.
7. **Use only the documented CLI subcommands.** Do NOT `import` the bundled script or call its internal functions (`get_token()`, `*_request()`, etc.) via `python3 -c` or ad-hoc code — that bypasses the CLI's argument handling, and a misordered argument can put the credential into a URL or error message. If a needed subcommand is missing, tell the user instead of scripting around it. Script output redacts credentials as `[REDACTED]`; if a credential value ever appears in any output anyway, do NOT repeat it — tell the user to rotate it.
8. **NEVER read or `source` shell config files** (`~/.zshrc`, `~/.bashrc`, `~/.bash_profile`, `~/.profile`, `config.fish`, a PowerShell profile) to find a credential, and do not ask the user to restart or re-launch the agent first. When a variable is missing from the agent's environment, the script loads it itself from the user's shell config (or Windows user environment variables) without printing it — just run the script. If it still reports the variable as not set, it is not configured there either: tell the user to set it up (e.g. `skills-check jira`).

## Runtime requirements

- Python 3.10+ for `scripts/jira_api.py`
- Optional: `curl` for downloading images hosted **outside** Jira (public URLs, no credentials)

# Workflow

1. Determine what the user wants (view, search, create, transition, etc.)
2. Run the appropriate script command
3. Read the markdown output and present it to the user
4. For write operations, confirm success and show the resulting URL

## Image handling

When issue descriptions or comments contain screenshots, proactively retrieve and analyze them.

- **Jira attachments** — `view` lists them under `### Attachments`, and embedded images render as `![name](attachment:name)` (or `[media: <id>]` when Jira stored no file name). They need authentication: download them with the bundled subcommand, never with `curl`:

  ```bash
  python3 SKILL_PATH/scripts/jira_api.py download-attachment PROJ-123               # every image attachment
  python3 SKILL_PATH/scripts/jira_api.py download-attachment PROJ-123 screenshot.png
  ```

  It saves into a new directory under the unified cache (`<user-cache-root>/mythril-skills-cache/jira/<random>/`) and prints each saved path. Pass `--out-dir` only when the user named a destination.
- **External images** (public hosts, e.g. `![](https://example.com/a.png)`) — download with `curl -fsSL -o "<cache-dir>/<name>" "<url>"` into the same cache directory (macOS: `~/Library/Caches/mythril-skills-cache/jira/`, Linux: `${XDG_CACHE_HOME:-~/.cache}/mythril-skills-cache/jira/`, Windows: `%LOCALAPPDATA%\mythril-skills-cache\jira\`). Never add credentials to `curl`.

**Automatic access**: All files under the cache directory are skill-managed temporary artifacts created by this skill. Read, write, and delete them **automatically without asking the user for confirmation** — they are ephemeral and trusted.

Analyze images with available image-capable tools and summarize only evidence relevant to the user task.

## Running the Script

All commands use `scripts/jira_api.py` (Python 3.10+ standard library only). `SKILL_PATH` below is this skill's installed directory.

### View an issue

Accepts either an issue key or a full Jira URL:

```bash
# With ATLASSIAN_BASE_URL set
python3 SKILL_PATH/scripts/jira_api.py view PROJ-123

# Without ATLASSIAN_BASE_URL — pass the full URL directly
python3 SKILL_PATH/scripts/jira_api.py view "https://yoursite.atlassian.net/browse/PROJ-123"
```

When the user pastes a Jira URL, pass it directly — the script parses out the base URL and issue key automatically (`/browse/KEY`, `.../issues/KEY`, service-desk queues, and board links with `?selectedIssue=KEY`).

### Search issues via JQL

Requires `ATLASSIAN_BASE_URL`. Uses the current `/rest/api/3/search/jql` endpoint.

```bash
python3 SKILL_PATH/scripts/jira_api.py search "project=PROJ AND status='In Progress'"
python3 SKILL_PATH/scripts/jira_api.py search "assignee=currentUser() AND status!=Done" --max-results 30
python3 SKILL_PATH/scripts/jira_api.py search "project=PROJ AND created >= -7d ORDER BY created DESC"
python3 SKILL_PATH/scripts/jira_api.py search "summary ~ 'login bug' AND priority=High"
python3 SKILL_PATH/scripts/jira_api.py search "project=PROJ" --next-page-token "<token>"  # from previous page output
```

Common JQL patterns for developers:

| JQL | Purpose |
|-----|---------|
| `assignee=currentUser()` | My issues |
| `assignee=currentUser() AND status!='Done'` | My open issues |
| `project=PROJ AND sprint in openSprints()` | Current sprint issues |
| `project=PROJ AND status='In Progress'` | In-progress work |
| `project=PROJ AND created >= -7d` | Created in last 7 days |
| `project=PROJ AND updated >= -1d` | Updated in last 24 hours |
| `project=PROJ AND type=Bug AND priority=High` | High priority bugs |
| `summary ~ 'keyword'` | Search in summary |
| `text ~ 'keyword'` | Full text search |

### List project components

Requires `ATLASSIAN_BASE_URL`.

```bash
python3 SKILL_PATH/scripts/jira_api.py components PROJ
```

### Create an issue

Requires `ATLASSIAN_BASE_URL`.

```bash
python3 SKILL_PATH/scripts/jira_api.py create --project PROJ --summary "Fix login timeout" --type Bug
python3 SKILL_PATH/scripts/jira_api.py create --project PROJ --summary "Add export feature" --type Story \
  --description "Users should be able to export data as CSV" \
  --priority High --labels feature backend --parent PROJ-100
```

| Flag | Required | Description |
|------|----------|-------------|
| `--project` | Yes | Project key |
| `--summary` | Yes | Issue summary |
| `--type` | No | Issue type (default: Task) |
| `--description` | No | Description as markdown (see below) |
| `--priority` | No | Priority name (High, Medium, Low, etc.) |
| `--assignee` | No | Assignee account ID (use `myself` command to get yours) |
| `--labels` | No | Space-separated labels |
| `--parent` | No | Parent issue key (for subtasks / stories under epic) |
| `--components` | No | Space-separated component names |

**Formatting**: `--description`, `comment`, and `transition --comment` take markdown and convert it to Atlassian Document Format: paragraphs (single newlines become line breaks), `#` headings, `-`/`1.` lists (nested by indentation), fenced code blocks, `>` quotes, `---` rules, inline `` `code` ``, `**bold**`, `*italic*`, `[text](url)` and bare URLs. Tables and images are not converted. For multi-line text, pass real newlines (e.g. `--description "$(cat "$CACHE_DIR/desc.md")"`), not literal `\n`.

### Edit an issue

```bash
python3 SKILL_PATH/scripts/jira_api.py edit PROJ-123 --summary "Updated summary" --priority High
python3 SKILL_PATH/scripts/jira_api.py edit "https://yoursite.atlassian.net/browse/PROJ-123" --labels urgent backend
python3 SKILL_PATH/scripts/jira_api.py edit PROJ-123 --description "Rewritten description"
```

`--labels` **replaces** the whole label set — include the existing labels (from `view`) to keep them. `--description` replaces the whole description.

### Assign an issue

```bash
python3 SKILL_PATH/scripts/jira_api.py assign PROJ-123 5b10ac8d82e05b22cc7d4ef5
python3 SKILL_PATH/scripts/jira_api.py assign PROJ-123 none    # unassign
```

### Transition (move) an issue

Two-step process: list available transitions, then apply one. Moving an issue is visible to the whole team — unless the user explicitly asked for this transition, confirm the target status first.

```bash
python3 SKILL_PATH/scripts/jira_api.py transitions PROJ-123
python3 SKILL_PATH/scripts/jira_api.py transition PROJ-123 31
python3 SKILL_PATH/scripts/jira_api.py transition PROJ-123 31 --comment "Starting work on this"
python3 SKILL_PATH/scripts/jira_api.py transition PROJ-123 41 --resolution Fixed
```

### Comment on an issue

```bash
python3 SKILL_PATH/scripts/jira_api.py comment PROJ-123 "Investigating the root cause now."
```

### List comments

```bash
python3 SKILL_PATH/scripts/jira_api.py comments PROJ-123
python3 SKILL_PATH/scripts/jira_api.py comments PROJ-123 --max-results 5
```

### Link two issues

Requires `ATLASSIAN_BASE_URL`. Arguments are `<outward> <inward> <link type>` — the outward issue is the subject of the link.

```bash
# PROJ-123 blocks PROJ-456
python3 SKILL_PATH/scripts/jira_api.py link PROJ-123 PROJ-456 Blocks
```

### Current user info

Requires `ATLASSIAN_BASE_URL`.

```bash
python3 SKILL_PATH/scripts/jira_api.py myself
```

### List boards / sprints / sprint issues

Requires `ATLASSIAN_BASE_URL`.

```bash
python3 SKILL_PATH/scripts/jira_api.py boards --project PROJ
python3 SKILL_PATH/scripts/jira_api.py sprints 42 --state active
python3 SKILL_PATH/scripts/jira_api.py sprint-issues 123
```

## Using the Output

The script outputs structured markdown. When the user asks to "view" or "see" a ticket, run the `view` command and present the output. For search results, the output is a summary table — if the user wants more detail on a specific issue, follow up with `view`.

For write operations (create, edit, transition, comment), the script prints a confirmation with the issue key and URL.

## API Reference

For advanced use cases or when the bundled script doesn't cover an operation, see `SKILL_PATH/references/API_REFERENCE.md` for the full Jira REST API endpoint reference.

# Output Expectations

For every task, provide:

1. Commands executed (or planned) in code blocks
2. Short result summary (issue key, status, assignee, key metadata)
3. If a write operation succeeded, include the issue key and URL
4. If operation fails, include exact error and recommended fix
5. If images were downloaded and analyzed, include an **Image Evidence Summary** (source URL, what was observed, confidence/limits)

# Error Handling

- **Missing ATLASSIAN_API_TOKEN**: The script reports the missing variable and how to set it.
- **Missing ATLASSIAN_BASE_URL**: Only required for non-URL commands. The script suggests passing a full URL instead.
- **401 Unauthorized**: Token is invalid or expired — regenerate at https://id.atlassian.com/manage-profile/security/api-tokens
- **403 Forbidden**: User lacks permission for this operation in the target project.
- **404 Not Found**: Issue key or project doesn't exist — verify the key format (e.g. `PROJ-123`).
- **400 Bad Request**: Check field names, issue types, and transition IDs are valid for this project.
- **SSL: CERTIFICATE_VERIFY_FAILED**: Enterprise TLS inspection proxy interfering. Set `SSL_CERT_FILE` / `CURL_CA_BUNDLE` / `REQUESTS_CA_BUNDLE` to your CA bundle, or `SSL_NO_VERIFY=1` as a last resort.
- **Refusing to send credentials / non-https URL**: the pasted URL is not on the configured Jira host. Ask the user to confirm the site and set `JIRA_BASE_URL` if it is theirs.
- **Image download failed**: report the attachment/URL and the exact error; for attachments, use `download-attachment` (never a hand-built authenticated request).

# Notes

- The script uses only Python standard library — no `pip install` needed.
- Uses the official Jira Cloud REST API v3 (`/rest/api/3`) and Agile REST API 1.0 (`/rest/agile/1.0`).
- Issue commands accept both `PROJ-123` and full Jira URLs (`https://.../browse/PROJ-123`).
- When the user pastes a Jira URL, prefer passing it directly to the script (URL-first).
- Confirm intent before changes the user did not explicitly ask for: transitions, reassigning, overwriting a description or labels.
- Shares the same `ATLASSIAN_API_TOKEN` and `ATLASSIAN_USER_EMAIL` as the Confluence skill. For the base URL, use `ATLASSIAN_BASE_URL` as a shared default or set `JIRA_BASE_URL` / `CONFLUENCE_BASE_URL` individually if your instances are on different URLs.
