# Graphify Queries — the graph path for a repo or the docs repo

Read this when `graphify_check.py` reports `EXISTS` for a repo (or for the
docs directory). The graph is a navigation index: it tells you where to
read, never what is true. Every key claim still gets a source read.

## Docs repo

`cd <docs-dir>` and ask for the documents, not the answer:

```
graphify query "which work items relate to authentication?"
graphify query "what files were changed in the payment refactor?"
graphify query "are there any issues about API versioning?"
```

It indexes all document text, so it finds matches buried in `progress.md`
or `review.md` that directory-name scanning misses.

## Code repo — when the graph is worth it

| Question | Use |
|---|---|
| A known name, path, config key, or error text | grep, then read — not the graph |
| Who calls it, what a change affects, its tests | The lookups below |
| How an unfamiliar module hangs together | One `graphify query` |

`cd` into the repo first — graphify is cwd-based.

**Lookups** answer in a few lines of `file:line`, a small fraction of a
`query`:

```
graphify callers NAME       # call sites
graphify affected NAME      # what depends on it, two hops
graphify tests NAME         # test files that exercise it
graphify outline FILE       # the file's symbols
```

- `ambiguous` → repeat with `Class.method`. For a top-level function give
  the file: `FILE:NAME` for `callers` and `tests`, `FILE::NAME` for
  `affected`.
- **No result is not proof.** Property and attribute access, dynamic calls,
  other repos, and code newer than the graph are missing. `rg agrees` with no
  call site above it is also "no result": it only searched for `NAME(`. Grep
  the bare name before you say nobody uses it.
- `unknown command` → the CLI is old; use grep.

**`graphify query "<question>"`** walks the graph from words in the question:

1. Ask one precise question with real module or symbol names (the repo's
   `AGENTS.md` has them): `"what does the auth_manager module handle"`, not
   `"how does auth work"`. Broad questions reach thousands of nodes.
2. `TRUNCATED` → switch to a lookup or ask about a narrower symbol. Do not
   raise `--budget` to the value it suggests: once every node fits, all edges
   are printed too, which can be 100k tokens. (`0 cut nodes`, from older
   versions, is a complete answer.)
3. Results are mostly tests or off-topic → stop and grep. Do not rephrase the
   question a third time.

## After the graph — verify in source (MANDATORY)

For every key claim (file path, function name, module structure), read
the source file and confirm it. Read enough to understand the logic, not
just the first line. If the source disagrees with the graph, the source
wins — note the discrepancy in the answer.
