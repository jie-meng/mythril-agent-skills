#!/usr/bin/env python3
r"""Mermaid diagram lint + label-escape helpers (shared across skills).

CANONICAL SOURCE: mythril_agent_skills/shared/mermaid/mermaid_lint.py
Bundled identical copies live under each consuming skill's scripts/
directory. To update, edit the canonical source and run:

    python3 scripts/sync-shared-assets.py

The drift test (tests/test_shared_assets_sync.py) fails CI if any
bundled copy diverges from the canonical source.

# ---------------------------------------------------------------------
# Why this exists
# ---------------------------------------------------------------------

Many platforms used to render Markdown (older GitHub Enterprise,
Confluence, Notion exports, internal wikis, IDE preview plugins) ship
Mermaid 10.2.3 or earlier. Newer syntax causes "Syntax error in text"
rendering failures that block readers — most commonly when the agent
writes ```mermaid blocks with unquoted parentheses inside edge labels
or with literal `\n` instead of `<br/>` for line breaks.

This script extracts every fenced ```mermaid block from each input
file and runs a focused static lint against patterns that are KNOWN
to fail on Mermaid 10.2.3. Each rule is empirically verified against
`mermaid@10.2.3`.

Rules:

    1. [unquoted-edge-label]  Edge labels (`A -->|...| B`) in
       `flowchart` / `graph` blocks MUST be wrapped in double quotes
       when the label contains any of `(`, `)`, `[`, `]`, `{`, `}`.
       Other characters work unquoted.

           A -->|hello (world)| B          ← FAIL
           A -->|"hello (world)"| B        ← OK

    2. [unquoted-subgraph-title]  `subgraph` titles MUST be wrapped in
       double quotes when they contain `(` or `)`.

           subgraph My (Group)             ← FAIL
           subgraph "My (Group)"           ← OK

    3. [new-shape-syntax]  Post-10.2.3 node-shape syntax `<id>@{ ... }`
       is not supported.

           A@{ shape: rect, label: "x" }   ← FAIL

    4. [beta-diagram-type]  Beta diagram types introduced after 10.2.3
       are not supported.

           block-beta, quadrantChart, xychart-beta, sankey-beta,
           packet-beta, architecture-beta, treemap, radar, kanban
                                            ← FAIL

    5. [literal-backslash-n]  Literal `\n` (backslash + n) in
       `flowchart` / `graph` block bodies renders as the two
       characters `\` and `n` on Mermaid 10.2.3 + GitHub + many
       other renderers. Use the HTML break tag `<br/>` instead.

           A[xxx-api\n(Domain API)]        ← FAIL
           A["xxx-api<br/>(Domain API)"]   ← OK

    6. [bare-br-tag]  `<br>` (no closing slash) renders visually on
       GitHub but produces invalid SVG and breaks Confluence,
       Notion exports, and any strict XML/SVG parser. Use `<br/>`.

           A[line1<br>line2]               ← FAIL
           A[line1<br/>line2]              ← OK

    7. [custom-style]  No colors or styling the user did not ask for:
       `classDef`, `class`, `:::name`, `style`, `linkStyle`, and
       `%%{init: ...}%%` theme directives. The renderer's own theme
       (light or dark) keeps every diagram readable and consistent; a
       hand-picked fill does not. Pass `--allow-style` only when the
       user explicitly asked for colors.

           classDef changed fill:#fde68a   ← FAIL
           A["foo()"]:::changed            ← FAIL
           A["foo() — changed"]            ← OK

    8. [raw-angle-tag]  A `<word>` placeholder inside a quoted label is
       parsed as an HTML tag and silently dropped from the rendered
       box. Write the brackets as entity codes `#60;` / `#62;`. Real
       formatting tags (`<br/>`, `<b>`, `<i>`, `<code>`, …) are fine.

           A["git checkout <branch>"]      ← FAIL (renders "git checkout ")
           A["git checkout #60;branch#62;"] ← OK

    9. [wide-lr]  WARNING, not a failure: it never changes STATUS or
       the exit code, so a complex diagram is never blocked. A chain of
       more than MAX_LR_CHAIN (4) nodes that actually renders left to
       right — under a `flowchart LR` / `RL` header, or inside a
       `subgraph` whose own `direction LR` / `RL` takes effect. The
       renderer shrinks the whole diagram to the page width, so every
       box becomes too small to read. Switch that direction to `TB`.

       A subgraph's `direction` takes effect only when none of its nodes
       is linked to a node outside it; otherwise mermaid ignores it and
       the subgraph inherits its parent's direction. The check follows
       the same rule, so an ignored `direction LR` is never reported.

           flowchart LR
               A --> B --> C --> D --> E    ← WARN (5 nodes in a row)
           flowchart TB
               A --> B --> C --> D --> E    ← OK

Usage:
    python3 mermaid_lint.py [--allow-style] FILE [FILE ...]

Output (machine + human readable):
    STATUS=PASS|FAIL
    BLOCKS_CHECKED=<N>
    Followed by one line per finding:
        ERROR: <file>:<line>: [<rule>] <message>
        WARN: <file>:<line>: [<rule>] <message>
    Only ERROR lines make STATUS=FAIL; WARN lines are advice.

Exit codes:
    0 — no errors (warnings allowed)
    1 — at least one error detected
    2 — invocation error (no files, missing file)
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

MERMAID_FENCE_OPEN = re.compile(r"^(\s*)```mermaid\s*$")
MERMAID_FENCE_CLOSE = re.compile(r"^\s*```\s*$")

EDGE_LABEL_RE = re.compile(r"\|([^|\n]*)\|")
SUBGRAPH_RE = re.compile(r"^\s*subgraph\s+(.*?)\s*$")
NEW_SHAPE_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*@\{")
LITERAL_BACKSLASH_N_RE = re.compile(r"\\n")
# Bare <br> with no closing slash, allowing optional whitespace and
# common attribute-less form. Matches <br>, <br >, <BR>, but NOT <br/>
# or <br />.
BARE_BR_RE = re.compile(r"<br(?:\s*)>", re.IGNORECASE)

# Styling statements and the `:::class` shorthand (rule 7). Checked on the
# raw line for `%%{init`, since `%%` otherwise starts a comment.
STYLE_STATEMENT_RE = re.compile(r"^\s*(classDef|class|style|linkStyle)\s+\S")
CLASS_SHORTHAND_RE = re.compile(r":::\s*[A-Za-z_]")
INIT_DIRECTIVE_RE = re.compile(r"%%\{\s*init\b", re.IGNORECASE)

# Rule 8: `<word ...>` inside a quoted label that is not a real formatting
# tag. Only quoted strings are scanned, so arrows (`<-->`) and class
# annotations (`<<interface>>`) never match.
QUOTED_LABEL_RE = re.compile(r'"([^"\n]*)"')
ANGLE_TAG_RE = re.compile(r"<(/?)([A-Za-z][^<>\n]*)>")
ALLOWED_HTML_TAGS = frozenset(
    {"a", "b", "br", "code", "em", "font", "i", "s", "small", "span",
     "strong", "sub", "sup", "u"}
)

BETA_DIAGRAM_TYPES = (
    "block-beta",
    "quadrantChart",
    "xychart-beta",
    "sankey-beta",
    "packet-beta",
    "architecture-beta",
    "treemap",
    "radar",
    "kanban",
)

FLOWCHART_PREFIXES = ("flowchart", "graph")

# Rule 9: the longest chain a left-to-right flowchart may hold before it
# must switch to top-to-bottom.
MAX_LR_CHAIN = 4
HORIZONTAL_DIRECTIONS = frozenset({"LR", "RL"})
# Statements that carry no edges.
NON_EDGE_STATEMENT_RE = re.compile(
    r"^\s*(subgraph|end|direction|classDef|class|style|linkStyle|click)\b"
)
# Inline edge text: `A -- text --> B`, `A == text ==> B`, `A -. text .-> B`.
INLINE_EDGE_TEXT_RE = re.compile(
    r"(--|==|-\.)\s+[^\s>][^>]*?\s*(-{2,}>|={2,}>|\.-+>|-{3,}|={3,})"
)
# Innermost node-shape bracket group, removed repeatedly.
NODE_SHAPE_RE = re.compile(r"[\[\(\{>][^\[\]\(\)\{\}]*[\]\)\}]")
ARROW_RE = re.compile(
    r"\s*(?:<?(?:-{2,}|={2,}|-\.+-)(?:>|[ox](?=\s))?|~~~)\s*"
)
NODE_ID_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")

EDGE_LABEL_BAD_CHARS = "()[]{}"

# Characters that REQUIRE a quoted label in flowchart-family diagrams.
# These break unquoted labels (parsed as syntax tokens by mermaid).
LABEL_NEEDS_QUOTING_CHARS = "()[]{}\"<>|"


@dataclass
class MermaidBlock:
    """A single ```mermaid block extracted from a Markdown file."""

    start_line: int
    end_line: int
    body: list[str]

    @property
    def diagram_type(self) -> str:
        """First non-empty word from the block body (e.g. 'flowchart')."""
        for line in self.body:
            stripped = line.strip()
            if not stripped or stripped.startswith("%%"):
                continue
            return stripped.split()[0] if stripped else ""
        return ""


@dataclass
class Issue:
    """A single lint finding for one mermaid block."""

    file: str
    line: int
    rule: str
    message: str
    severity: str = "ERROR"

    @property
    def is_error(self) -> bool:
        return self.severity == "ERROR"

    def format(self) -> str:
        return (
            f"{self.severity}: {self.file}:{self.line}: [{self.rule}] "
            f"{self.message}"
        )


def extract_mermaid_blocks(text: str) -> list[MermaidBlock]:
    """Extract every ```mermaid block from Markdown text.

    Returns blocks with 1-based line numbers pointing at the opening and
    closing fences. The body excludes the fences themselves.
    """
    lines = text.splitlines()
    blocks: list[MermaidBlock] = []
    in_block = False
    cur_start = 0
    cur_body: list[str] = []
    for idx, line in enumerate(lines, start=1):
        if not in_block:
            if MERMAID_FENCE_OPEN.match(line):
                in_block = True
                cur_start = idx
                cur_body = []
            continue
        if MERMAID_FENCE_CLOSE.match(line):
            blocks.append(
                MermaidBlock(start_line=cur_start, end_line=idx, body=cur_body)
            )
            in_block = False
            cur_body = []
            continue
        cur_body.append(line)
    return blocks


def is_quoted(label: str) -> bool:
    """Return True iff label is wrapped in matching double quotes."""
    s = label.strip()
    return len(s) >= 2 and s.startswith('"') and s.endswith('"')


def find_edge_label_issues(line: str) -> list[tuple[int, str]]:
    """Return (column, label) tuples for unquoted edge labels with bad chars.

    The column is 1-based and points at the opening pipe of the offending
    label. Only the labels that actually need quoting are returned.
    """
    issues: list[tuple[int, str]] = []
    for match in EDGE_LABEL_RE.finditer(line):
        label = match.group(1)
        if is_quoted(label):
            continue
        if any(ch in label for ch in EDGE_LABEL_BAD_CHARS):
            issues.append((match.start() + 1, label))
    return issues


def find_subgraph_issue(line: str) -> str | None:
    """Return the offending title if a subgraph line has unquoted parens."""
    match = SUBGRAPH_RE.match(line)
    if not match:
        return None
    title = match.group(1).strip()
    if not title:
        return None
    if is_quoted(title):
        return None
    if "(" in title or ")" in title:
        return title
    return None


def find_new_shape_issue(line: str) -> str | None:
    """Return the offending substring if line uses post-10.2.3 @{ ... }."""
    match = NEW_SHAPE_RE.search(line)
    return match.group(0) if match else None


def find_literal_backslash_n_issue(line: str) -> bool:
    r"""Return True iff line contains a literal `\n` (backslash + n).

    The character sequence is the agent's most common mistake when
    trying to add a line break inside a flowchart node label. On
    Mermaid 10.2.3 + GitHub + many other renderers, `\n` does NOT
    become a newline — it stays as the two literal characters and
    appears inside the rendered box. The correct syntax is `<br/>`.
    """
    return bool(LITERAL_BACKSLASH_N_RE.search(line))


def find_bare_br_issue(line: str) -> bool:
    """Return True iff line contains a bare `<br>` (no closing slash).

    Bare `<br>` renders visually on GitHub but produces invalid SVG
    and fails strict XML parsers (Confluence storage format, Notion
    exports, many wiki engines). Always use `<br/>` (XHTML-style
    self-closing tag) inside mermaid labels.
    """
    return bool(BARE_BR_RE.search(line))


def find_custom_style_issue(raw_line: str, diagram_type: str = "") -> str | None:
    """Return the styling construct a line uses (rule 7), or None.

    In a classDiagram, `class Foo` declares a class, so it is not styling.
    """
    if INIT_DIRECTIVE_RE.search(raw_line):
        return "%%{init}%%"
    line = _strip_line_comment(raw_line)
    statement = STYLE_STATEMENT_RE.match(line)
    if statement and not (
        statement.group(1) == "class" and diagram_type.startswith("classDiagram")
    ):
        return statement.group(1)
    if CLASS_SHORTHAND_RE.search(line):
        return ":::"
    return None


def _is_allowed_tag(body: str) -> bool:
    """True when `<body>` is a real formatting tag such as `br/` or `b`."""
    name = re.split(r"[\s/]", body.strip(), maxsplit=1)[0].lower()
    return name in ALLOWED_HTML_TAGS


def find_raw_angle_issue(line: str) -> str | None:
    """Return the first `<placeholder>` inside a quoted label (rule 8)."""
    for quoted in QUOTED_LABEL_RE.finditer(line):
        for tag in ANGLE_TAG_RE.finditer(quoted.group(1)):
            if not _is_allowed_tag(tag.group(2)):
                return tag.group(0)
    return None


def _escape_angle_placeholders(text: str) -> str:
    """Rewrite `<placeholder>` as `#60;placeholder#62;`, keeping real tags."""

    def _sub(match: re.Match[str]) -> str:
        if _is_allowed_tag(match.group(2)):
            return match.group(0)
        return f"#60;{match.group(1)}{match.group(2)}#62;"

    return ANGLE_TAG_RE.sub(_sub, text)


def find_beta_diagram_issue(diagram_type: str) -> str | None:
    """Return the diagram type if it is a post-10.2.3 beta type."""
    if diagram_type in BETA_DIAGRAM_TYPES:
        return diagram_type
    return None


def _statement_node_groups(statement: str) -> list[list[str]]:
    """Split one flowchart statement into its chain of node-id groups.

    `A & B --> C --> D` → [["A", "B"], ["C"], ["D"]]. Labels, shapes,
    edge text, and `:::class` suffixes are stripped first.
    """
    text = re.sub(r'"[^"\n]*"', "", statement)
    text = EDGE_LABEL_RE.sub("", text)
    text = INLINE_EDGE_TEXT_RE.sub(lambda m: m.group(2), text)
    text = re.sub(r":::\s*[A-Za-z_][\w-]*", "", text)
    previous = None
    while previous != text:
        previous = text
        text = NODE_SHAPE_RE.sub("", text)
    groups: list[list[str]] = []
    for segment in ARROW_RE.split(text):
        ids = []
        for part in segment.split("&"):
            match = NODE_ID_RE.match(part.strip())
            if match:
                ids.append(match.group(0))
        if ids:
            groups.append(ids)
    return groups


def flowchart_edges(block_body: list[str]) -> list[tuple[str, str]]:
    """Return every (source, target) edge declared in a flowchart body."""
    edges: list[tuple[str, str]] = []
    seen_header = False
    for raw_line in block_body:
        line = _strip_line_comment(raw_line).strip()
        if not line:
            continue
        if not seen_header:
            seen_header = True
            continue
        for statement in line.split(";"):
            if not statement.strip() or NON_EDGE_STATEMENT_RE.match(statement):
                continue
            groups = _statement_node_groups(statement)
            for left, right in zip(groups, groups[1:]):
                edges.extend((a, b) for a in left for b in right)
    return edges


def longest_chain(edges: list[tuple[str, str]]) -> int:
    """Return the node count of the longest path, ignoring back edges."""
    graph: dict[str, list[str]] = {}
    for source, target in edges:
        graph.setdefault(source, []).append(target)
        graph.setdefault(target, [])
    memo: dict[str, int] = {}
    visiting: set[str] = set()

    def depth(node: str) -> int:
        if node in memo:
            return memo[node]
        visiting.add(node)
        best = 1
        for nxt in graph[node]:
            if nxt in visiting:
                continue
            best = max(best, 1 + depth(nxt))
        visiting.discard(node)
        memo[node] = best
        return best

    return max((depth(node) for node in graph), default=0)


@dataclass
class _Scope:
    """The top-level graph (index 0) or one subgraph of a flowchart."""

    name: str
    parent: int | None
    direction: str
    line_index: int
    members: set[str]


def _subgraph_name(rest: str) -> str:
    """Return the id of a `subgraph` statement (its title when unnamed)."""
    rest = rest.strip()
    if rest.startswith('"'):
        return rest.strip('"')
    match = NODE_ID_RE.match(rest)
    return match.group(0) if match else rest


def _ancestors(scopes: list[_Scope], index: int) -> list[int]:
    """Return `index` followed by each enclosing scope up to the root."""
    chain = [index]
    while scopes[chain[-1]].parent is not None:
        chain.append(scopes[chain[-1]].parent)  # type: ignore[arg-type]
    return chain


def wide_lr_chains(block_body: list[str]) -> list[tuple[int, int, str]]:
    """Return (body_index, chain, scope_name) for each too-wide LR region.

    Each edge is laid out by the direction in effect at the innermost
    scope holding both of its ends. A subgraph's declared direction is in
    effect only when no member is linked to a node outside it — mermaid
    otherwise ignores it and the subgraph inherits its parent's. Edges
    are grouped by the scope whose declaration is in effect, and every
    left-to-right group whose longest chain exceeds MAX_LR_CHAIN is
    reported at that declaration's line.
    """
    scopes: list[_Scope] = []
    stack: list[int] = []
    node_scope: dict[str, int] = {}
    scoped_edges: list[tuple[str, str]] = []
    for index, raw_line in enumerate(block_body):
        line = _strip_line_comment(raw_line).strip()
        if not line:
            continue
        if not scopes:
            parts = line.split()
            if parts[0] not in FLOWCHART_PREFIXES:
                return []
            header = parts[1].rstrip(";").upper() if len(parts) > 1 else "TB"
            scopes.append(_Scope("", None, header, index, set()))
            stack.append(0)
            continue
        for statement in line.split(";"):
            words = statement.split()
            if not words:
                continue
            keyword = words[0]
            if keyword == "subgraph":
                rest = statement.strip()[len("subgraph"):]
                scopes.append(
                    _Scope(_subgraph_name(rest), stack[-1], "", index, set())
                )
                stack.append(len(scopes) - 1)
                continue
            if keyword == "end":
                if len(stack) > 1:
                    stack.pop()
                continue
            if keyword == "direction" and len(words) > 1:
                scopes[stack[-1]].direction = words[1].upper()
                scopes[stack[-1]].line_index = index
                continue
            if NON_EDGE_STATEMENT_RE.match(statement):
                continue
            groups = _statement_node_groups(statement)
            for node in (n for group in groups for n in group):
                if stack[-1] != 0 or node not in node_scope:
                    node_scope[node] = stack[-1]
                for scope_index in stack[1:]:
                    scopes[scope_index].members.add(node)
            for left, right in zip(groups, groups[1:]):
                scoped_edges.extend((a, b) for a in left for b in right)
    if not scopes:
        return []

    def crosses(scope: _Scope) -> bool:
        return any(
            (a in scope.members) != (b in scope.members) for a, b in scoped_edges
        )

    source: list[int] = []
    for index, scope in enumerate(scopes):
        if index == 0 or (scope.direction and not crosses(scope)):
            source.append(index)
        else:
            source.append(source[scope.parent])  # type: ignore[index]

    groups_by_source: dict[int, list[tuple[str, str]]] = {}
    for a, b in scoped_edges:
        a_chain = _ancestors(scopes, node_scope.get(a, 0))
        b_scopes = set(_ancestors(scopes, node_scope.get(b, 0)))
        common = next(i for i in a_chain if i in b_scopes)
        groups_by_source.setdefault(source[common], []).append((a, b))

    findings: list[tuple[int, int, str]] = []
    for scope_index, edges in sorted(groups_by_source.items()):
        scope = scopes[scope_index]
        if scope.direction not in HORIZONTAL_DIRECTIONS:
            continue
        chain = longest_chain(edges)
        if chain > MAX_LR_CHAIN:
            findings.append((scope.line_index, chain, scope.name))
    return findings


def lint_block(
    block: MermaidBlock, file: str, allow_style: bool = False
) -> list[Issue]:
    """Lint one mermaid block, returning all issues found.

    `allow_style` skips rule 7 — only when the user asked for colors.

    File is the displayed path passed through to the issue. Line numbers
    are 1-based against the original Markdown file (i.e. block.start_line
    + index inside the body + 1).
    """
    issues: list[Issue] = []
    diagram_type = block.diagram_type

    beta = find_beta_diagram_issue(diagram_type)
    if beta is not None:
        issues.append(
            Issue(
                file=file,
                line=block.start_line + 1,
                rule="beta-diagram-type",
                message=(
                    f"diagram type '{beta}' is not supported in Mermaid 10.2.3 "
                    f"(introduced after 10.2.3)"
                ),
            )
        )

    is_flowchart = any(
        diagram_type.startswith(prefix) for prefix in FLOWCHART_PREFIXES
    )

    wide_findings = wide_lr_chains(block.body) if is_flowchart else []
    for body_index, chain, scope_name in wide_findings:
        where = (
            f"subgraph '{scope_name}' runs left to right"
            if scope_name
            else "left-to-right flowchart"
        )
        fix = (
            "change its 'direction' to TB"
            if scope_name
            else "switch the header to 'flowchart TB'"
        )
        issues.append(
            Issue(
                file=file,
                line=block.start_line + body_index + 1,
                rule="wide-lr",
                severity="WARN",
                message=(
                    f"{where} with a chain of {chain} nodes (max "
                    f"{MAX_LR_CHAIN}); the renderer shrinks it to the page "
                    f"width and the boxes become hard to read — {fix}. "
                    "Change only the direction; keep the diagram"
                ),
            )
        )

    for offset, raw_line in enumerate(block.body, start=1):
        line_no = block.start_line + offset
        line_for_lint = _strip_line_comment(raw_line)

        style = None if allow_style else find_custom_style_issue(raw_line, diagram_type)
        if style is not None:
            issues.append(
                Issue(
                    file=file,
                    line=line_no,
                    rule="custom-style",
                    message=(
                        f"'{style}' sets colors or styling; leave diagrams on "
                        "the renderer's default theme unless the user asked "
                        "for colors (then re-run with --allow-style). Mark a "
                        "changed node in its label text instead"
                    ),
                )
            )

        raw_angle = find_raw_angle_issue(line_for_lint)
        if raw_angle is not None:
            inner = raw_angle[1:-1]
            issues.append(
                Issue(
                    file=file,
                    line=line_no,
                    rule="raw-angle-tag",
                    message=(
                        f"'{raw_angle}' inside a label is parsed as an HTML "
                        "tag and disappears from the rendered box; write it "
                        f"as '#60;{inner}#62;'"
                    ),
                )
            )

        new_shape = find_new_shape_issue(line_for_lint)
        if new_shape:
            issues.append(
                Issue(
                    file=file,
                    line=line_no,
                    rule="new-shape-syntax",
                    message=(
                        f"node-shape syntax '{new_shape}...' is not supported "
                        f"in Mermaid 10.2.3 (introduced in 11.x); use the "
                        f"basic shapes [rect], (round), {{diamond}}, etc."
                    ),
                )
            )

        if is_flowchart:
            for col, label in find_edge_label_issues(line_for_lint):
                issues.append(
                    Issue(
                        file=file,
                        line=line_no,
                        rule="unquoted-edge-label",
                        message=(
                            f"edge label '{label.strip()}' contains "
                            f"'(', ')', '[', ']', '{{' or '}}' but is not "
                            f"wrapped in double quotes; this fails to parse "
                            f"in Mermaid 10.2.3 — wrap the label in quotes: "
                            f'|"{label.strip()}"|'
                        ),
                    )
                )

            sub_title = find_subgraph_issue(line_for_lint)
            if sub_title is not None:
                issues.append(
                    Issue(
                        file=file,
                        line=line_no,
                        rule="unquoted-subgraph-title",
                        message=(
                            f"subgraph title '{sub_title}' contains parens "
                            f"but is not quoted; wrap it: "
                            f'subgraph "{sub_title}"'
                        ),
                    )
                )

            if find_literal_backslash_n_issue(line_for_lint):
                issues.append(
                    Issue(
                        file=file,
                        line=line_no,
                        rule="literal-backslash-n",
                        message=(
                            r"line contains literal '\n' (backslash + n) "
                            "which renders as the two characters '\\' and "
                            "'n' inside the box on Mermaid 10.2.3 + GitHub "
                            r"+ many other renderers; replace every '\n' "
                            "with '<br/>' to get a real line break"
                        ),
                    )
                )

            if find_bare_br_issue(line_for_lint):
                issues.append(
                    Issue(
                        file=file,
                        line=line_no,
                        rule="bare-br-tag",
                        message=(
                            "line contains a bare '<br>' tag (no closing "
                            "slash); this is invalid XML/SVG and fails on "
                            "Confluence storage format, Notion exports, and "
                            "strict wiki engines — replace every '<br>' "
                            "with '<br/>' (self-closing)"
                        ),
                    )
                )

    return issues


def _strip_line_comment(line: str) -> str:
    """Strip Mermaid line comments (`%% ...`) from a line of source."""
    idx = line.find("%%")
    if idx < 0:
        return line
    return line[:idx]


def escape_label_for_mermaid(text: str) -> str:
    r"""Convert free-form text into a safe mermaid node-label expression.

    Use this when programmatically building a mermaid diagram from user
    or persisted data (e.g. a stage label coming from journey.json).
    The returned string is suitable to drop inside `[...]`, `(...)`,
    `{...}`, or as a subgraph title.

    Transformations:

    - Real newlines (`\n`, `\r\n`, `\r`) → `<br/>`
    - Literal backslash-n (`\\n` written by the model) → `<br/>`
    - Embedded double quotes → `&quot;` HTML entity (mermaid-supported)
    - `<placeholder>` → `#60;placeholder#62;` (rule 8); real formatting
      tags such as `<br/>` are kept
    - Wraps the whole result in double quotes IFF the ORIGINAL text
      contained any character from LABEL_NEEDS_QUOTING_CHARS (parens,
      brackets, braces, double quote, angle bracket, pipe) OR any
      newline (which becomes `<br/>` and therefore needs quoting).

    Examples:

        escape_label_for_mermaid("xxx-api\n(Domain API)")
        → '"xxx-api<br/>(Domain API)"'

        escape_label_for_mermaid("Simple")
        → 'Simple'

        escape_label_for_mermaid('He said "hi"')
        → '"He said &quot;hi&quot;"'
    """
    if text is None:
        return '""'
    s = str(text)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    # Decide on quoting from the ORIGINAL text BEFORE we replace `"`
    # with `&quot;` (which would otherwise hide the trigger).
    needs_quotes = (
        "\n" in s
        or "\\n" in s
        or any(ch in s for ch in LABEL_NEEDS_QUOTING_CHARS)
    )
    s = s.replace("\\n", "<br/>")
    s = s.replace("\n", "<br/>")
    s = _escape_angle_placeholders(s)
    s = s.replace('"', "&quot;")
    if needs_quotes:
        return f'"{s}"'
    return s


def lint_file(path: Path, allow_style: bool = False) -> tuple[int, list[Issue]]:
    """Lint a single Markdown file. Returns (block_count, issues)."""
    text = path.read_text(encoding="utf-8")
    blocks = extract_mermaid_blocks(text)
    all_issues: list[Issue] = []
    for block in blocks:
        all_issues.extend(lint_block(block, str(path), allow_style))
    return len(blocks), all_issues


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    allow_style = "--allow-style" in args
    args = [arg for arg in args if arg != "--allow-style"]
    if not args:
        print(
            "usage: mermaid_lint.py [--allow-style] FILE [FILE ...]",
            file=sys.stderr,
        )
        return 2

    total_blocks = 0
    total_issues: list[Issue] = []
    for raw in args:
        path = Path(raw)
        if not path.is_file():
            print(f"ERROR: file not found: {path}", file=sys.stderr)
            return 2
        blocks, issues = lint_file(path, allow_style)
        total_blocks += blocks
        total_issues.extend(issues)

    has_error = any(issue.is_error for issue in total_issues)
    print(f"STATUS={'FAIL' if has_error else 'PASS'}")
    print(f"BLOCKS_CHECKED={total_blocks}")
    for issue in total_issues:
        print(issue.format())
    return 1 if has_error else 0


if __name__ == "__main__":
    sys.exit(main())
