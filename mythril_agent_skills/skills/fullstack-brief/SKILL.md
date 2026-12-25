---
name: fullstack-brief
description: >
  Exports a multi-repo fullstack workspace, a single repo, or a user-named
  directory into ONE self-contained Markdown brief to paste into a web AI
  (ChatGPT, Claude.ai, Gemini) and continue design discussions there. Pure
  text with mermaid and web links, secrets redacted; the destination path is
  confirmed with the user before writing. Triggers: "fullstack brief",
  "context brief", "export context", "导出上下文", "上下文简报", "生成简报", "喂给网页AI".
license: Apache-2.0
---

# Fullstack Brief

Export the knowledge of a multi-repo fullstack workspace, a single repo, or a
user-specified directory into **one self-contained Markdown brief** whose
reader is another AI, not a
human. The user pastes this file into a web AI session (ChatGPT, Claude.ai,
Gemini, ...) and continues solution discussions there — instead of paying
local CLI agent tokens for every message.

This skill never edits existing files in any repo. It writes a draft into
its cache directory and, after the user confirms the destination, exactly
one output file: the brief.

## Core Principles

1. **Written for an AI reader** — dense, factual, well-structured prose.
   Completeness beats brevity within the size budget. No marketing tone,
   no filler. Every sentence must transfer information the external AI
   cannot guess.
2. **Self-contained** — the file must survive being pasted into a web chat:
   - NO relative markdown links to local files, NO images, NO embeds.
   - File paths appear as inline code (`path/to/file.py`) — quoted text,
     not links. This is expected and encouraged.
   - Mermaid diagrams are allowed and encouraged (if the target does not
     render them, they still read as plain structured text).
   - Internet URLs (public docs, spec pages) are allowed.
3. **Snapshot semantics** — record generation date and per-repo commit SHA.
   State inside the document that it is a snapshot, so the external AI
   treats it accordingly.
4. **Verified claims** — same rule as `fullstack-explore`: documents and
   graphify tell you WHERE to look; source code tells you WHAT is true.
   Read actual files before asserting architecture facts in the brief.

## Security — MANDATORY rules for AI agents

The output file will be pasted into THIRD-PARTY web services. Therefore:

1. **NEVER open credential files** to copy their contents into the brief:
   `.env`, `.env.*`, `*.pem`, `*.key`, `credentials.json`,
   `service-account*.json`, `.netrc`, IDE auth caches. You MAY note that
   such files EXIST and list variable NAMES only (e.g. "`.env` defines
   `DATABASE_URL`, `REDIS_URL`") — never values.
2. **NEVER include token/key/password values** in any form: API keys, JWTs,
   connection strings with credentials, private keys, cookies,
   `Authorization` headers. Refer to them by variable name only.
3. **Scan gate (blocking)**: run the bundled scanner on the draft before
   asking for the destination, and again on the written file:

   ```bash
   python3 SKILL_PATH/scripts/secret_scan.py <file>
   ```

   `STATUS=FAIL` → replace every reported value with its variable name or
   `[REDACTED]` and re-run until `STATUS=PASS`. Never finish with a
   failing scan. Findings print masked excerpts only — do not open the
   source file to "see" the value. A false positive (e.g. a public test
   fixture) may be kept only after the user confirms it, by adding
   `secret-scan: allow` on that line.
   In a fullstack workspace (`fullstack.py` at its root), also run
   `python3 fullstack.py secrets scan <file>` from the workspace
   root: it matches the workspace's real stored credentials exactly, which
   a pattern scanner can miss. `STATUS=FAIL` there is fixed the same way.
   Files listed as `FILE=` by `python3 fullstack.py secrets list` are
   credential files too: names only, never contents.
4. **Internal-only URLs** (intranet wikis, VPN-only Jira/Confluence,
   staging hosts) are unreachable from a web AI session. Include only with
   an "(internal)" marker, or drop when they add nothing.
5. **Warn once at confirmation**: when presenting the destination
   (Step 3), remind the user the file is meant to be pasted into
   third-party web AI services.

## Step 0 — Determine Scope: User Override Wins, Then Auto-Detect

### User override wins (honor the user first)

If the prompt names an explicit scope, the user decides — never let
auto-detection override the user's instruction:

- **User names a specific directory** (absolute or workspace-relative path):
  that directory IS the scope root. Run `detect_scope.py <dir>` to classify it:
  - `SCOPE=workspace` → workspace mode rooted at the user's directory.
  - `SCOPE=repo` → single-repo mode rooted there.
  - `SCOPE=none` → explicit-directory mode: brief that folder as-is (a git
    repo is NOT required). The user's directory becomes the scope.
- **User names specific subjects/modules** ("只总结支付模块", "只讲订单
  服务", "summarize only the auth service") → those subjects are the mandatory
  Topic Focus AND the set of repos/modules to read; do not widen to the whole
  default workspace.
- **Default — no explicit scope** → run the auto-detection below.

### Auto-detection (script call)

Run `detect_scope.py` from this skill's bundled `scripts/` directory:

```bash
python3 SKILL_PATH/scripts/detect_scope.py
```

`SKILL_PATH` is this skill's own installed directory (the folder holding
this `SKILL.md`), wherever the host installed it.

Output keys:

| Key | Meaning |
|-----|---------|
| `SCOPE=workspace\|repo\|none` | Detected mode |
| `ROOT=<path>` | Root used for detection |
| `DOCS_DIR=<name>` | Docs repo dir name (workspace mode, from `fullstack.json`) |
| `GITHUB_REPOS=true\|false` | Workspace flag (informational here) |
| `IS_GIT=true\|false` | Whether ROOT itself is a git repo |
| `LAYOUT_WARNING=<text>` | Workspace layout is older or newer than this skill knows; empty when it matches |

Decision logic:

- `SCOPE=workspace` → workspace mode. If `DOCS_DIR` is empty (corrupt
  config), ask the user for the docs directory name before Step 3.
  If `LAYOUT_WARNING` is not empty, tell the user in one line what it says
  and which fix it names, then continue — never stop for it, and keep it
  out of the brief.
- `SCOPE=repo` → single-repo mode.
- `SCOPE=none` → if the user explicitly requested this scope, proceed in
  explicit-directory mode (see "User override wins"). Otherwise STOP and tell
  the user: run this skill on a git repo, or at a workspace root initialized
  by `fullstack-init`.

### Announce the Scope contract

After detection, output EXACTLY this line before continuing:

```
Scope: <workspace|repo|dir> | root=<ROOT> | docs_dir=<DOCS_DIR|->
```

Use English regardless of conversation language — machine-readable marker.

## Language Selection

The brief's language matches the language of the user's prompt:

1. If the user **explicitly requests a language** → use that language.
2. If the user's prompt contains **any Chinese characters** → Chinese.
3. Otherwise → English (default).

Filenames stay lowercase-hyphenated English regardless of document language.

## Depth & Focus Selection

Infer silently from the prompt; ask nothing when defaults fit.

| Depth | When | Target size |
|-------|------|-------------|
| quick | "快速简报", "quick brief" | ~20 KB (~5k tokens) |
| standard (default) | otherwise | ~80 KB (~20k tokens) |
| deep | "深入", "详细", "deep", "all details" | up to ~200 KB |

**Topic focus**: if the prompt names a topic ("针对支付重构的简报"),
allocate extra depth to related repos/modules and compress unrelated ones.

**Trimming order** (cut from the bottom first): open questions → glossary →
current state → conventions → code map → key flows → repo map → mission &
architecture. Never trim the snapshot header, and never skip the scan gate.

## Step 1 — Gather Context

Follow the token-efficient chain (workspace docs → graphify → source files).

### Workspace mode

1. **Workspace docs**: `fullstack.json`, workspace `AGENTS.md` (repo table,
   conventions), `<docs-dir>/AGENTS.md`.
2. **Active work items**: list `<docs-dir>/changes/{feat,refactor,fix}/`
   directories; for each, skim `plan.md` / `analysis.md` headers only (an
   express item has only `record.md` — skim its header and Approach) —
   extract name, objective, status, affected repos. Do NOT paste whole
   work documents into the brief.
3. **Active issues**: list `<docs-dir>/issues/` (excluding
   `issues/archive/`) — an active issue is a recorded, not-yet-triaged
   problem (`fullstack-issue-create`); capture each one's name, one-line
   symptom, and domain from its README. Do NOT paste issue READMEs into
   the brief.
4. **Per repo** (from the AGENTS.md repo table):
   - `README.md`, package manifests (`package.json`, `pyproject.toml`,
     `go.mod`, `build.gradle*`, `Podfile`, ...) → stack + versions
   - graphify: run `python3 SKILL_PATH/scripts/graphify_check.py <repo>`.
     When `graphify-out/` exists, `cd <repo> && graphify query "<question>"`
     for module/relationship structure before grepping.
   - key entry points: main/app bootstrap files, route definitions,
     public API surfaces.
5. **Cross-repo relationships**: who calls whom (HTTP routes, clients,
   shared schemas/events). Verify by reading both sides of each boundary.

### Single-repo mode

Same as above minus cross-repo parts; the repo IS the scope. Detect
monorepo layouts naturally (workspaces/packages dirs) and describe them as
internal modules.

### Explicit-directory mode

The user-named directory IS the scope, repo or not. Apply the single-repo
chain to it: enumerate its top-level entries (subdirs, key files) into the
Module Map, read each submodule's entry points, and describe structure
honestly — no framework jargon if none is present. If the folder sits inside
a workspace, skip workspace-only sections (docs-dir changes, work items,
cross-repo map) unless the user asked for them.

### Verification budget

Read enough source to back every architecture claim with at least one real
file you opened. Mark anything you could not verify as "⚠️ unverified" in
the brief instead of guessing.

## Step 2 — Compose the Document

Use this template. Section sizes adapt to depth; keep heading numbering.

```markdown
# <Workspace, Repo, or Directory Name> — Context Brief

> Snapshot generated YYYY-MM-DD by fullstack-brief for use in an external
> AI session. Scope: N repos @ <sha short> | single repo @ <sha> | explicit
> dir <path>.
> Self-contained: paths are quoted text, not live links. Code has evolved
> since this snapshot — verify critical details against the repo when it matters.

## Reader Notes (for the AI consuming this brief)
- This is a point-in-time export; treat it as ground truth for the listed
  commits only.
- Claims marked ⚠️ were not fully verified against source.
- Ask for missing details rather than inventing them.

## 1. Mission & Overview
What the product/system does, users, and the problem space. 2-4 paragraphs.

## 2. Architecture Overview
Prose + ONE mermaid `graph TD` (LR only for chains of 4 or fewer) of major components and boundaries
(frontend/api/db/queue/external services). Annotate tech per node.

## 3. Repositories & Responsibilities
| Repo | Role | Stack & versions | Key entry points |
(For single-repo or explicit-directory mode: "Module Map" with top-level
entries instead.)

## 4. Key Flows
2-4 mermaid `sequenceDiagram`/`flowchart` for the most important flows,
e.g. auth, core business transaction, deploy pipeline. One paragraph each.

## 5. Code Map — Key Modules
Per repo/module: path (inline code) → purpose → notable symbols
(classes/functions) → gotchas. This is the largest section at deep depth;
at quick depth keep only the most load-bearing modules.

## 6. Conventions & Constraints
Languages/frameworks with versions; coding standards actually observed in
the codebase; branch naming; commit style; PR process; test/build/run
commands; environment/config strategy (names only); known constraints
(perf budgets, compliance, supported platforms).

## 7. Current State
Active work items (name, type, status, repos touched, one-line objective);
active issues from `<docs-dir>/issues/` (an active issue is a recorded,
not-yet-triaged problem); recently completed items if relevant; known
issues / TODO clusters; in-flight migrations.

## 8. Domain Glossary
Table: term → meaning. Include internal jargon the external AI cannot know.

## 9. Open Questions for the Session
What the user plans to discuss (if stated). Empty if none.
```

### Mermaid authoring rules

- Read bundled `references/MERMAID-RULES.md` before authoring diagrams.
- Keep diagrams under ~30 nodes; prefer several small diagrams over one giant.

### Write the draft, then gate it

Write the composed brief to a draft file in this skill's cache directory
(never into a repo — the destination is not confirmed yet):

```bash
if [[ "$(uname -s)" == "Darwin" ]]; then
  CACHE_ROOT="$HOME/Library/Caches/mythril-skills-cache"
else
  CACHE_ROOT="${XDG_CACHE_HOME:-$HOME/.cache}/mythril-skills-cache"
fi
mkdir -p "$CACHE_ROOT/fullstack-brief"
DRAFT=$(mktemp "$CACHE_ROOT/fullstack-brief/draft-XXXXXXXX")
```

(Windows: `%LOCALAPPDATA%\mythril-skills-cache\fullstack-brief\`.) Then run
both gates on the draft and fix it until both pass:

```bash
python3 SKILL_PATH/scripts/mermaid_lint.py "$DRAFT"   # STATUS=PASS required
python3 SKILL_PATH/scripts/secret_scan.py "$DRAFT"    # STATUS=PASS required
```

## Step 3 — Confirm Destination & Write (user confirms first)

Propose the destination BEFORE writing anything:

- Workspace mode default:
  `<workspace-root>/<DOCS_DIR>/docs/<filename>.md`
- Single-repo mode default: `<repo-root>/docs/<filename>.md`
  (create `docs/` if missing)
- Explicit-directory mode default:
  `<explicit-dir>/docs/<filename>.md` (create `docs/` if missing; when
  unsure, ask the user for a destination)
- Filename default: `context-brief-YYYY-MM-DD.md`, or
  `brief-<topic>-YYYY-MM-DD.md` when a topic was given
  (lowercase-hyphenated English).

Present to the user, then WAIT for confirmation:

```
Destination: <absolute path>
Depth: <quick|standard|deep> | Focus: <topic|->
Estimated size: <N KB ≈ N tokens>
Note: this file is intended to be pasted into third-party web AI services.
Confirm? (Enter = write here, or provide another path/filename)
```

After confirmation:

1. `mkdir -p` the destination directory and copy the gated draft there.
2. Run `secret_scan.py` on the written file. `STATUS=FAIL` → redact it in
   place and re-run; never report success with a failing scan.
3. Report: final path, size in KB, estimated tokens (~chars/4 for mixed
   CJK content count CJK chars individually), and usage hint:
   "Paste the entire file as your first message in the web AI session."

## Requirements

- Python 3.10+ (stdlib only); bundled `secret_scan.py` and `mermaid_lint.py`
- Optional: `graphify` CLI for knowledge-graph queries (checked via
  bundled `graphify_check.py`; skipped gracefully when absent)
