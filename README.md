# PerkGraph

Everything you're entitled to (from your cards, your job, your phone plan, your memberships, your insurer and your
library) in one private graph. PerkGraph finds what you pay for twice, what you're leaving unused, what expires soon,
and what you'd lose if you cancel something. Every finding shows the graph path that proves it.

Built for the [Relate by Neo4j hackathon](https://relate.devpost.com/).

> Findings are informational, not financial advice. Demo data is a synthetic persona.

## Quick start (from a clean clone)

Needs Python 3.11+ and `git`. No account, API key or paid service.

```bash
git clone https://github.com/MindForNumbers/perkgraph.git && cd perkgraph
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # make uses .venv automatically
make test     # 28 tests: one or more per core question, against the committed graph.rl
make serve    # open http://127.0.0.1:8765/ (Ctrl-C to stop; it holds graph.rl while it runs)
```

`graph.rl` is committed, so there is nothing to build first; `make graph` rebuilds it from `data/` if you want to.
The `relate` CLI is optional (only for the direct Cypher queries below and `make smoke`):
`curl -sSfL https://relatedb.ai/install.sh | bash`, then use Relate **1.5.0** (see [Relate version](#relate-version)).

## Status

| Step | State |
| --- | --- |
| Relate smoke tests (`make smoke`) | done: all pass on Relate 1.5.0, see `docs/smoke-test-results.md` |
| Curated providers (`data/providers/`, 11 files) | Chase Sapphire Reserve, Amex Platinum, other cards, Verizon perks, Apple One, Disney bundles, direct streaming, memberships, Kaiser, San José library, synthetic employer |
| Importer (`make graph` → `graph.rl`) | done: 225 nodes, 426 relationships (3 synthetic demo people) |
| Queries 1–9 + tests (`make test`) | done: duplicates, use it or lose it, cancel ripple, best setup, am I covered, product value, keep or cancel, what-if, life event |
| Server: one worker thread + queue, HTTP JSON, MCP stdio tools, Intake (`make serve`, `make demo`) | done |
| Web page (`web/`, served by `make serve` at `/`; `make export` → static `dist/`; `make pages` → `gh-pages`) | done: Home (with What if…), Full plan, onboarding tour, Paid twice, Use it or lose it, Keep or cancel, Cancel ripple, Hawaii trip, Add a benefits guide, Ember side panel |
| Query 10 and example community Stacks | not started |

## All commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # Python 3.11+; make uses .venv automatically
make check                         # validates data/providers/*.yaml
make smoke                         # Relate feature smoke tests
make graph                         # check, then build graph.rl from data/ (fresh build each time)
make reset                         # delete private/user_perks.yaml and rebuild graph.rl: the demo starts clean
make test                          # one pytest per core question, against graph.rl
make serve                         # the page at http://127.0.0.1:8765/ and JSON at /api
make export                        # static copy: API responses to web/data/, web/ copied to dist/ (stop the server first)
.venv/bin/python3 -m server.core   # questions 1–9 for the demo persona
PERKGRAPH_TODAY=2026-12-20 .venv/bin/python3 -m server.core   # "today" defaults to demo_today in data/personas/alex.yaml
```

Each core question is one Cypher file in `queries/` and runs from the Relate CLI (quote date params as JSON):

```bash
relate --database ./graph.rl --read-only --mode table --param person=alex "$(cat queries/q1_duplicates.cypher)"
relate --database ./graph.rl --read-only --mode table --param person=alex --param 'today="2026-12-05"' \
  --param days=30 "$(cat queries/q2_unused_expiring.cypher)"
relate --database ./graph.rl --read-only --mode table --param person=alex --param item=apple_one_individual \
  "$(cat queries/q3_cancel_ripple.cypher)"
relate --database ./graph.rl --read-only --mode table --param person=alex --param 'today="2026-12-05"' \
  "$(cat queries/q7_keep_or_cancel.cypher)"
relate --database ./graph.rl --read-only --mode table --param person=alex --param 'today="2026-12-05"' \
  "$(cat queries/q4_best_setup.cypher)"
relate --database ./graph.rl --read-only --mode table --param person=alex --param kind=rental_car \
  "$(cat queries/q5_am_i_covered.cypher)"
relate --database ./graph.rl --read-only --mode table --param person=alex --param item=chase_sapphire_reserve \
  --param 'today="2026-12-05"' "$(cat queries/q6_product_value.cypher)"
relate --database ./graph.rl --read-only --mode table --param person=alex --param 'add=["amex_platinum"]' \
  --param 'today="2026-12-05"' "$(cat queries/q8_what_if.cypher)"
relate --database ./graph.rl --read-only --mode table --param person=alex --param event=hawaii_trip_2027 \
  --param 'today="2026-12-05"' "$(cat queries/q9_life_event.cypher)"
```

## The page

`make serve`, then open http://127.0.0.1:8765/. One page (`web/index.html`, `web/app.css`, `web/app.js`: plain
HTML/CSS/JS, no build step; the only outside resource is the Google Fonts stylesheet, with system-font fallbacks).
Every figure, path, date and source on it comes from the API (`/api/<name>`, the same functions the MCP tools call);
the designs in `docs/design/` are layout references only. Response shapes: `docs/api-shapes.md`.

| Screen | Hash | API |
| --- | --- | --- |
| Home | `#/` | summary, duplicates, expiring?days=30, plan_event, weekly_brief, whatif_examples; live only: holdings, what_if_summary |
| Full plan | `#/plan` (old `#/summary` links redirect) | summary, duplicates, expiring, best_setup, weekly_brief, plan_event, my_perks |
| Use it or lose it | `#/use-it` (`?days=120`) | expiring?days=30 / ?days=120: used/left per credit or stipend, grouped by deadline, activate first; Add to calendar |
| Keep or cancel | `#/keep-or-cancel` (`?goal=`, `&item=`) | keep_or_cancel per goal: score, verdict, cost (negative reason points) vs worth (positive ones), each reason with its path |
| Cancel ripple | `#/cancel-ripple?product=` | cancel_ripple: routes that stay vs are cut, lost / still covered / stops paying (and prices not in the data), plus best_setup's replacement and must-keep routes |
| Hawaii trip | `#/trip` | plan_event?event=hawaii_trip_2027 (pay-with card, use before it resets, credits, conditions, uncovered categories) + am_i_covered for its protection kinds; Add to calendar |
| Add a benefits guide | `#/add-guide` | sample_guide, then POST propose_perks (Ember's question), propose_perks again on yes, POST confirm_perks only after "Save to my graph". The browser has no model: for the sample text (`data/demo/northwind-benefits.txt`) the extraction is fixed; Ember in Claude Code reads any guide |
| Paid twice | `#/duplicates` | duplicates (both routes, waste/yr), cancel_ripple (what the paid route also gives you), best_setup (which free route must stay) |

Home (`#/`) is short: the headline ("Save $648/yr. Use $2,230 by Dec 31.", the same numbers as the full plan), one
idea (the person's top paid-twice item as a keep-vs-paid route; with none, as for Taylor, their largest credit about to
reset), three doors (Paid twice, Use it or lose it, Plan a trip; the trip door is hidden when the person has no trip),
What if… and "See your full plan" (`#/plan`, the former Summary).

What if… on Home: three fixed cases, each computed by `what_if()` (`GET /api/whatif_examples`, exported to
`web/data/whatif_examples.json`, never hand-typed): Alex drops Verizon Unlimited Plus, Alex adds the Amex Platinum,
Jordan drops the Disney+/Hulu bundle. Home shows the cases for the person on screen (Alex two, Jordan one); for
someone with none (Taylor) it shows all three, each button naming its person. Each shows cost per year (net of credits toward what you already pay; unpriced
items named), what you'd lose (with how often you use it) and new overlaps. Live (`make serve`) adds "Try your own":
add a product, remove one you hold, for the person on screen (`holdings`, `what_if_summary`). Nothing is written.
The static copy shows "Run locally to try your own."

Onboarding tour: three steps (every number has a path, Ask Ember why, try another person or a what-if), shown once
per browser (`localStorage` `pg_tour_done`); "How it works" in the sidebar reopens it. Esc skips; focus stays in the
card and returns to the page when it closes. Ember's tip bubble waits until the tour is closed.

Screenshots: TODO (Home, tour, Paid twice, Use it or lose it at 1280 and 390) before submission.

"Add to calendar" (Use it or lose it, Hawaii trip) downloads one `.ics` with every deadline the API returns: lapses
in the next 30 days, resets up to 120 days, renewals within a year (`renewals`) and the trip. Each event names its
path ("Alex → Chase Sapphire Reserve → StubHub / viagogo credit") and its source URL with `as_of`. `web/ics.js` builds
it in the browser, so the static copy has it too; `tests/test_calendar.py` checks it in Node (skipped without Node).

"Ask Ember why" opens Ember's side panel: the question, an answer written from the same API result the screen shows,
the path behind it, and the tool it came from ("Called duplicates() on graph.rl"). The page makes no model calls:
follow-up questions go to Ember in Claude Code (the PerkGraph MCP server), which answers from the same tools.

Demo person: the sidebar switcher (a row under the links on narrow screens) shows Alex, Jordan or Taylor; the choice
stays for the browser session and can be linked with `?person=<id>`. Every read endpoint takes an optional
`person` (default: the graph's `is_me` person, Alex); `GET /api/people` lists them. Add a benefits guide runs on
Alex only (the sample guide is from Alex's synthetic employer).

Static copy: `make export` writes every response the page uses, for every demo person, to `web/data/<key>.json` (from a temporary copy of
`graph.rl`) and copies `web/` to `dist/` (both gitignored). Served without the API (e.g. GitHub Pages), the page reads
those files and says it is a static copy; Add a benefits guide shows the flow read-only. Re-run `make export` after
the data changes.

Every finding is drawn as a route graph (`renderRoute` in `web/app.js`): you on the left, each route through its
providers, joining at the service on the right. Green solid = keep, brick solid = paid, brick dashed = would be cut,
amber = deadline, coral dashed = proposed by Ember, gray = plain. Under 600px wide each route becomes a vertical trail;
screen readers get each route as a text list.

The page reads route ids through `GET /api/nodes` (names, `source_url`, `as_of` of every node, plus the `ADD_ON` edge of
each add-on Alex pays for through a product, so Apple One and the Disney bundle cite Verizon's add-on page and price, not
their own) and shows the Cypher
behind a finding through `GET /api/query_text?file=<query>`: read-only adapters in `server/api.py`.

## How PerkGraph uses Relate, and why

Overlaps sit *between* providers: a duplicate is two different paths from you to the same service. That's a graph
question. Every core question is one Cypher query (`queries/*.cypher`) run by the embedded Relate engine through the
Python client; the page and the agent's MCP tools call the same functions.

**Storage mode: single file (`graph.rl`).** Not in-memory, because the graph has to outlive a process: the Intake
writes perks you confirm, `log_usage` records use, and the page and agent must see the same data. Not a directory,
because one file is the product's promise ("everything you're entitled to, in one private file"): easy to keep
local, back up or delete, and easy to commit, so judges open exactly the store the tests run against. Relate is
embedded, so there is no database server to run; one process opens the file, and everything goes through it.

## What the graph models

See `docs/perkgraph-spec.md` (Graph model). In short: `Person`, `Provider`, `Product`, `Bundle`, `Service`,
`Protection`, `Credit`, `Stipend`, `Discount`, `Category`, `Usage`, linked by `HAS`, `PAYS_FOR`, `INCLUDES`,
`ADD_ON`, `CONTAINS`, `APPLIES_TO`, `SUPERSET_OF` and others.

On the page: Paid twice is two paths from `Person` to one `Service` (through `HAS`/`PAYS_FOR`, `INCLUDES`,
`CONTAINS`, `WORKS_AT`/`PROVIDES`); Use it or lose it is each `Credit`/`Stipend` with its `Usage` this period; Cancel
ripple removes one `Product`/`Bundle` and re-checks every path; Keep or cancel scores each paid item from the
services it reaches and how you use them (`USES`); the trip follows a `LifeEvent`'s `IN_CATEGORY` links to the
credits and `Protection`s that apply. Every screen shows the path (node ids from the API, named via `nodes`).

## Where the data lives

- `data/providers/*.yaml`: one file per provider, hand-curated from public benefit pages.
- `data/personas/*.yaml`: synthetic demo people, one per file, built only from products in `data/providers/` (no
  real person): `alex.yaml` (the default: products held, choices, usage, a Hawaii trip), `jordan.yaml` (a student:
  a no-fee card, Spotify Premium Student and the Disney+, Hulu bundle, so Hulu comes two ways) and `taylor.yaml` (a
  frequent traveler: Amex Platinum, Venture X, Uber One, CLEAR+; the Amex Uber One credit isn't enrolled).
- `data/demo/northwind-benefits.txt`: the sample benefits guide for the Intake demo (synthetic employer).
- `queries/*.cypher`: one Cypher file per core question.
- `graph.rl`: the built store, committed. `make graph` rebuilds it from scratch into a temp `.rl` file and swaps it in.
  The committed one is built from `data/` only (curated providers + the synthetic persona), never from `private/`.
- `private/user_perks.yaml`: your own confirmed perks, local only (gitignored). `make pages` refuses while it exists.
- `web/data/` and `dist/`: generated by `make export` (gitignored); `make pages` publishes `dist/` to `gh-pages`.

## Data freshness

Every product, bundle and perk records `source_url` and `as_of` (the date the page was read). Perks and prices change
often; values are correct only as of the date shown. To refresh, re-read each `source_url`, update the value and
`as_of`, then run `make check && make graph`.

## Server and MCP (Claude Desktop)

```bash
make serve            # HTTP JSON on http://127.0.0.1:8765/api (GET /api lists every endpoint)
make demo             # every finding with its path (read-only; stop the server first)
```

One process owns `graph.rl`: one worker thread holds the only Relate connection and every HTTP/MCP request goes
through a queue to it. While it runs, nothing else (not even the `relate` CLI) can open `graph.rl`, so run either
`make serve` or Claude Desktop's MCP server, not both. Claude Desktop config
(`~/Library/Application Support/Claude/claude_desktop_config.json`), with the page/JSON served by the same process:

```json
{
  "mcpServers": {
    "perkgraph": {
      "command": "/ABSOLUTE/PATH/TO/perkgraph/.venv/bin/python3",
      "args": ["-m", "server", "--mcp", "--http", "8765",
               "--db", "/ABSOLUTE/PATH/TO/perkgraph/graph.rl"],
      "env": {"PYTHONPATH": "/ABSOLUTE/PATH/TO/perkgraph"}
    }
  }
}
```

Tools: `summary`, `my_perks`, `duplicates`, `expiring`, `cancel_ripple`, `best_setup`, `am_i_covered`, `product_value`,
`keep_or_cancel`, `what_if`, `plan_event` (an event id, or kind/start/end/place/categories to create one),
`weekly_brief`, `log_usage` (a service: strength +1, last used; a credit/stipend: amount used this period), `run_cypher`
(read-only: labeled nodes, LIMIT 100, always rolled back), and Intake as `propose_perks` (preview, writes nothing) +
`confirm_perks` (writes with `source='user'`). The server gives the agent its rules as MCP instructions: answer only from
tool results and cite each path, confirm Intake only after a yes, never claim to cancel, buy or send anything, and
findings are informational, not financial advice.

Your own perks: `confirm_perks` also appends to `private/user_perks.yaml` (gitignored, local only), and `make graph`
loads it when present, so a rebuild keeps them. A `graph.rl` built with that file holds your own perks: don't commit
it. Logged usage and life events created by `plan_event` live only in `graph.rl`. `make reset` deletes that file and
rebuilds, so the demo starts clean (stop the MCP server or `make serve` first; it refuses while graph.rl is open).

## Relate version

Pinned: **relate-db 1.5.0** (Python client) with the **Relate 1.5.0** CLI. All smoke tests passed on Dec 5, 2026
(`make smoke`, results in `docs/smoke-test-results.md`). Relate store formats migrate forward only, so use this exact
version to open the committed `graph.rl`.

## No paid services

Nothing in the core path needs a key or a paid service: no LLM or embeddings API. The page makes no model calls
(Ember's answers on the page are written from the API results). To talk to Ember as an agent, connect the MCP server
to your own Claude Code or Claude Desktop (see above); that is optional. The page loads two free Google Fonts
(Bricolage Grotesque, DM Sans), with system-font fallbacks.

## AI tools used

- **Claude Code** (Anthropic): wrote most of the code with me: smoke tests, importer, Cypher queries, server (HTTP +
  MCP), web page, tests and docs, and helped curate provider data from public pages. Every curated value links to its
  source (`source_url`, `as_of`); I re-checked changed prices by hand (e.g. Apple One's $17/mo).
- **Claude** (claude.ai): the visual design: the mockups in `docs/design/`, which `web/` implements.
- Ember, the agent persona, runs on whatever Claude client you connect over MCP; it answers only from tool results.

## Earlier work and libraries reused

- No code from earlier projects. All code in this repo was written during the hackathon (history starts Dec 5, 2026).
  The keep/cancel scoring mechanics and the Ember companion idea come from the spec of my earlier project
  Tapin (ideas only; see `docs/perkgraph-spec.md`).
- Libraries: `relate-db` 1.5.0 and the Relate 1.5.0 CLI (Apache-2.0), PyYAML (MIT), `mcp` 2.3.0, the MCP Python SDK
  (MIT), pytest (MIT). Fonts: Bricolage Grotesque and DM Sans (SIL Open Font License) via Google Fonts.

## Roadmap (after the hackathon)

- **Build your setup** (live app only): tick what you hold from the catalog, grouped by kind (cards, phone plan
  perks, memberships, subscriptions), and see Paid twice, Keep or cancel and what you'd lose for exactly those
  holdings, computed read-only over the same queries (`what_if`), without writing `graph.rl`; selections stay in the
  browser. Planned, not built: the feature freeze came first.
- Ember in Claude Code (MCP) for any demo person: the HTTP API takes `person`, the MCP tools still answer for Alex.
- From the spec's out-of-scope list: bank/card account linking, automatic usage detection, auto-cancel, multi-user
  households, live price tracking, a freshness checker that re-reads each `source_url` and flags changed perks.

## License

MIT: see [LICENSE](LICENSE).
