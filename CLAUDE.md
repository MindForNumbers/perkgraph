# Project: PerkGraph (Relate by Neo4j Hackathon)

## Goal
One private Relate store (`graph.rl`) that connects everything a person is entitled to — cards, employer, carrier,
memberships, streaming, insurer, library — and finds what they pay for twice, leave unused, are about to lose,
or would lose by cancelling. Every finding shows the graph path that proves it. Served to an agent (Ember: Intake,
Watcher, Advisor, What-if) over MCP, with explainable keep/cancel scores and labeled example community "Stacks".
Hackathon theme: "Context, connected." Deadline: Thu Dec 11, 2026, 6:00 PM PST. Feature freeze: Tue Dec 8 night.

## Source of truth
- `docs/perkgraph-spec.md` — model, questions, sources, UI, build order. Follow it.
  If you change the schema, say so and update the spec in the same change.
- `docs/relate-reference.md` — Relate API, Cypher dialect, limits. Check it before writing Cypher.
- `docs/hackathon-checklist.md` — submission requirements. Keep them satisfiable.

## Stack
- Python 3.11+, `relate-db` client (`import relate`), PyYAML for curated data.
- Embeddings (only if needed for search): local `sentence-transformers/all-MiniLM-L6-v2` (384 dims). No paid APIs in the core path.
- Repo layout:
  - `data/providers/*.yaml` — one file per provider; every perk has `source_url` and `as_of`
  - `data/personas/*.yaml` — synthetic demo personas, one per file, Alex the default (products held, usage, goal, nudge style), labeled synthetic
  - `data/stacks.yaml` — example community Stacks + tips, each marked `example: true`
  - `importers/` — load YAML into Relate
  - `queries/` — one .cypher file per core question
  - `server/` — single process: HTTP JSON + MCP tools
  - `web/` — one page
  - `tests/` — one test per core question
  - `graph.rl` — the committed store (root)
  - `Makefile` — `make graph`, `make demo`, `make serve`, `make test`

## Rules for code
- Every node gets a stable `id` and a `source` property; write with MERGE on `id`, never CREATE.
- Pass all values as `$parameters`; never format values into Cypher strings.
- Commit in batches (~2,000 rows); Relate refuses commits over 64 MiB.
- One connection per thread.
- Server: one worker thread owns the single Relate connection; every HTTP and MCP request goes through a queue to it.
  Our process serves MCP itself (no `relate serve --mcp` while the app runs). `run_cypher` always rolls back,
  appends `LIMIT 100` when missing, and rejects unlabeled node patterns.
- Only one process may have `graph.rl` open for writing; nothing else can open it meanwhile.
- Always label nodes in MATCH, bound variable-length paths (e.g. `*1..4`), and add LIMIT to agent-facing reads.
- No account numbers, balances or personal identifiers in the graph. No secrets in the repo.
- Findings are informational, not financial advice.
- The agent never cancels, buys or sends anything; What-if never writes to `graph.rl`.
- Example Stacks are labeled as examples everywhere; never present them as real users. No referral links.

## Before writing Cypher
Relate targets Cypher 25 and differs from Neo4j in places. If unsure a feature is supported, write the smallest
test query first: `relate --database ./graph.rl --read-only --mode table "<query>"`.

## Definition of done for each step
Its core question returns correct results from the CLI, and the change is committed with `graph.rl` rebuilt.

## How to work with me
- Keep changes small and runnable; show me the command to verify each one.
- If the spec turns out wrong or unsupported by Relate, stop and tell me instead of working around it.
- Keep the README current: storage mode and why, what the graph models, setup, where the data lives,
  data freshness (as_of), and AI tools used (required by the rules).
