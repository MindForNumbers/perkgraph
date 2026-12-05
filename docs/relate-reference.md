# Relate Quick Reference (for the codebase context graph)

Summarized from relatedb.ai docs (read Dec 2, 2026). Check the live docs if something fails: https://relatedb.ai/docs/

## What Relate is

Open-source (Apache-2.0) embedded graph database for agents. Runs inside your process, no server. Queried with Cypher (targets Cypher 25 as Neo4j runs it). Has an agent skill and an MCP endpoint.

## Install

```bash
# macOS / Linux / WSL
curl -sSfL https://relatedb.ai/install.sh | bash
export PATH="$HOME/.local/bin:$PATH"

# Windows PowerShell
irm https://relatedb.ai/install.ps1 | iex

# Python client (Python 3.9+), imported as `relate`
pip install relate-db
```

Other clients: `npm install @relate/relate` (Node 18+), `@relate/relate-wasm`, `cargo add relate`, Maven `ai.relatedb:relate`, Go, Swift, .NET (from source).

Checked Dec 5, 2026: install page verified against **Relate 1.5.0** (updated 2026-11-25). The installer needs
`curl` and `ssh-keygen`, installs to `~/.local/bin`, and verifies the release signature and SHA-256.
Claude Code skill: `relate skill install --agent claude-code`. MCP guide: https://relatedb.ai/docs/guides/serve/mcp/
CLI exit codes: 0 ok, 1 runtime failure, 2 usage error, 5 conflict or locked store, 6 rejected statement, 7 timeout.

## CLI commands you'll use

```bash
relate --version
relate --mode table "RETURN 1 AS ok"
relate --database ./graph.rl --read-only --mode envelope "MATCH (n) RETURN count(n) AS n"
relate skill install --agent <name>      # teach your agent Cypher
relate agent-context
relate serve --mcp stdio --database ./graph.rl --read-only   # MCP for the agent
relate clone ...                         # writes a compact copy of a store
relate upgrade --check && relate upgrade
```

## Python API

```python
import relate

with relate.connect("./graph.rl") as conn:          # or ":memory:", or read_only=True
    conn.execute(
        "MERGE (f:Function {id: $id}) SET f.path = $path",
        {"id": "httpx._client.Client.send", "path": "httpx/_client.py"},
    )
    conn.commit()

    for row in conn.execute("MATCH (f:Function) RETURN f.id AS id LIMIT 5"):
        print(row["id"])                             # rows are dicts keyed by RETURN alias

    n = conn.execute("MATCH (n) RETURN count(n) AS n").single()["n"]
```

Also: `cursor.consume()`, `cursor.to_df()`, `cursor.columns`, `conn.autocommit`, `conn.rollback()`. Errors: `relate.Error`, `relate.ProgrammingError`, `relate.OperationalError`.

**Each connection is bound to the thread that opened it** — don't share one across threads.

## Storage modes

| Mode | Path | Use it for |
| --- | --- | --- |
| In memory | `:memory:` | Scratch / tests; lost on exit |
| Single file | `graph.rl` | **This project** — one portable file to commit |
| Directory | `graph/` | When another process must read while a writer is open |
| Markdown vault | directory with `markdown` codec | Human-readable, one note per node |

- Snapshot codecs: `parquet` (default), `json`, `markdown`; fixed at creation.
- The whole graph and its indexes are held in memory.
- A `.rl` file never shrinks; run `relate clone` to get a compact copy before committing.

## Durability (per open: `--durability-mode` or `RELATE_DURABILITY_MODE`)

| Mode | Behaviour | Use for |
| --- | --- | --- |
| `full` (default) | WAL synced before each commit returns | Normal use |
| `everysecond` | May lose ~1 s of writes on crash | — |
| `snapshot` | May lose everything since last checkpoint | Bulk imports you can re-run (faster) |

## Limits that matter for this project

- **One writer process at a time.** While a writer holds a `.rl` file, nothing else can open it — not even read-only. Finish all importers before starting `relate serve --mcp`.
- **64 MiB cap per commit.** Import in batches (e.g. commit every few thousand rows), don't load the whole repo in one transaction.
- Variable-length paths: capped at 500 hops by default (2,000 max). Bound them anyway, e.g. `*1..4`.
- Query text max 4 MiB; nesting max 500 levels.
- Large `CALL { … } IN TRANSACTIONS` may hit the 100,000-pass limit; split it.
- Safe mode may refuse unbounded reads without `LIMIT` and unlabeled named nodes — always label nodes and add `LIMIT` to agent queries.
- No nested transactions or savepoints; write-write conflicts fail the later commit and are not retried.
- Store formats migrate forward only: pin your Relate version in the README.
- Python client 3.9+.

## Cypher dialect notes

Supported (beyond the basics):
- Variable-length relationships and quantified paths; `SHORTEST 1` path selectors
- `COUNT { }` and `COLLECT { }` subqueries; `CALL (x) { }`; `CALL { } IN TRANSACTIONS`
- `LET`, `FILTER`, `NEXT` (Cypher 25 clauses)
- Label expressions `&`, `|`, `!`; dynamic labels with `$(…)`
- Vector and UUID types; `SEARCH` over vector and full-text indexes

Not supported:
- Multiple databases (`USE` only accepts `neo4j` and `system`)
- Users, roles, clustering, most admin commands
- `CYPHER 5` or other version prefixes
- Preview features unless enabled via `RELATE_PREVIEW` (e.g. `hybrid-search`)

Full comparison: https://relatedb.ai/docs/reference/cypher/differences-from-neo4j/

## Vector and full-text search

```cypher
CREATE VECTOR INDEX function_e IF NOT EXISTS
  FOR (f:Function) ON (f.embedding)
  OPTIONS {indexConfig: {`vector.dimensions`: 384,
                         `vector.similarity_function`: 'cosine'}};

CREATE FULLTEXT INDEX doc_t IF NOT EXISTS FOR (d:Doc) ON EACH [d.title, d.summary];

// write a vector (wrong length = write fails)
MATCH (f:Function {id: $id}) SET f.embedding = vector($e, 384, FLOAT32);

// vector search
MATCH (f:Function)
SEARCH f IN (VECTOR INDEX function_e FOR $v LIMIT 5) SCORE AS score
RETURN f.id, score;

// full-text search
MATCH (d:Doc)
SEARCH d IN (FULLTEXT INDEX doc_t FOR $q LIMIT 10) SCORE AS score
RETURN d.id, score;

// procedure form (no filter)
CALL db.index.vector.queryNodes('function_e', 5, $v);
```

Recipe combining both: https://relatedb.ai/cookbook/hybrid-recall/

## Useful links

- Install: https://relatedb.ai/docs/get-started/install/
- Python: https://relatedb.ai/docs/get-started/python/
- Parameters: https://relatedb.ai/docs/guides/cypher/parameters/
- Cypher overview: https://relatedb.ai/docs/reference/cypher/overview/
- Cypher dialect: https://relatedb.ai/docs/concepts/cypher-dialect/
- Limitations: https://relatedb.ai/docs/reference/limitations/
- Storage and durability: https://relatedb.ai/docs/concepts/storage-and-durability/
- Errors: https://relatedb.ai/docs/reference/errors/
- Ideas repo: https://github.com/jexp/relate-ideas
- Relate source: https://github.com/relatedb/relate
