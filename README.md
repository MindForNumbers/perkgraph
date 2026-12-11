# Doubletake

**Take a second look at everything you pay for: what you pay for twice, what you're about to lose, and the path that
proves it, all from one private graph.**

Formerly PerkGraph; the repo and URLs keep that name.

**Live demo:** https://mindfornumbers.github.io/perkgraph/ (static copy: three synthetic demo people, nothing to install)

### How to try it

| | Demo screens & Cypher boxes | Build your setup | Live what-if | Intake (paste any guide) | Ember chat | MCP tools |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Live link** (no install) | ✓ | — ("Run locally") | — (3 fixed examples) | — (sample guide, read-only) | — ("Ask Ember why" answers, no chat) | — |
| **Local** (`make serve`) | ✓ | ✓ | ✓ | — (sample guide only) | — (follow-ups copied for Claude Code) | — |
| **Local + Anthropic key** (`ANTHROPIC_API_KEY`) | ✓ | ✓ | ✓ | ✓ (up to 20,000 characters) | ✓ (read-only tools) | — |
| **Claude Desktop / Code** (MCP) | ✓ (with `--http`) | ✓ (with `--http`) | ✓ | ✓ (Claude reads it, saves after your yes) | ✓ (your Claude client is Ember) | ✓ (answer for Alex) |

MCP setup: [Server and MCP](#server-and-mcp-claude-desktop). The key's details: [Ember with a model](#ember-with-a-model-optional).

Every finding shows the graph path that proves it, the Cypher query behind it and the source page it came from.
Built for the [Relate by Neo4j hackathon](https://relate.devpost.com/) ("Context, connected").

> Findings are informational, not financial advice. Alex, Jordan and Taylor are synthetic demo people built from real,
> cited prices; no real person's data is in the graph.

![Home for Alex: Save $648/yr. Use $2,230 by Dec 31, with the saving split and the top paid-twice route drawn as two paths to Apple Music and Apple TV](docs/img/home-alex.png)

## Try it in 60 seconds

Needs Python 3.11+ and `git`. No account, API key or paid service.

```bash
git clone https://github.com/MindForNumbers/perkgraph.git && cd perkgraph
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # make uses .venv automatically
make test     # 96 tests: one or more per core question, against the committed graph.rl (no key needed)
make serve    # open http://127.0.0.1:8765/ (Ctrl-C to stop; it holds graph.rl while it runs)
```

`graph.rl` is committed, so there is nothing to build first; `make graph` rebuilds it from `data/` if you want to.
The `relate` CLI is optional (for running the Cypher files yourself and `make smoke`):
`curl -sSfL https://relatedb.ai/install.sh | bash`, then use Relate **1.5.0** (see [Relate version](#relate-version)).

## What it finds

Figures are for the demo date, Dec 5, 2026, from the committed `graph.rl`.

- **Paid twice.** Alex pays **$360/yr** for things they already get another way: Apple One ($204/yr, billed through
  Verizon) repeats Apple Music and Apple TV that Chase Sapphire Reserve includes, and Peacock Premium ($155.88/yr)
  also comes with Walmart+. Each duplicate is two routes from Alex to one service; Doubletake keeps the cheaper one.
- **Use it or lose it.** **$2,230** of Alex's card credits and stipends lapses **by Dec 31**: used vs left per credit,
  what needs activating first, and an "Add to calendar" file with every deadline.
- **Cancel ripple.** Cancel Chase Sapphire Reserve and the Apple duplicate *flips*: Apple Music and Apple TV stay, but
  only through the paid Apple One route ($204/yr). The planned Hawaii trip loses the card's auto rental collision
  damage waiver, trip delay and trip cancellation cover, plus 4 credits that apply to it.
- **Keep or cancel, with reasons.** Each paid item gets a score of worth minus cost, and each reason has its own path:
  Chase Sapphire Reserve scores **+$313** (−$795 fee, +$285 DoorDash promos used, +$162 Apple Music used daily…);
  Spotify Premium scores −$126 (−$156 fee, +$30: not used in 95 days).
- **A card credit that already pays for something.** Taylor's Amex Platinum has a $120/yr Uber One credit that covers
  the Uber One they pay $119.88/yr for. It isn't enrolled yet, so it counts toward Taylor's **$495 to use by Dec 31**.

Also:
- **Build your setup** (live app): tick your own cards, plan, memberships and subscriptions, and every screen is about
  you. It stays on your computer ([details](#build-your-setup-live-only)).
- **Intake with Ember:** paste a benefits guide; Ember proposes the perks it found and asks before linking one to
  something you already have ("Is your current gym the same as…?"). Nothing is saved until you click Save.
- **Roadside, covered vs dispatch only:** AAA's tows (paid up to a limit) count as coverage; a card's roadside hotline
  that only sends help while you pay is drawn dashed and never counts as "covered twice".

![Cancel ripple for Chase Sapphire Reserve: the free route to Apple Music and Apple TV is cut, the paid Apple One route stays, and the Hawaii trip loses rental-car and trip cover](docs/img/cancel-sapphire.png)

![Your graph, Paid-twice focus: Alex's three services reached by two routes, green to keep and brick for the route paid twice](docs/img/graph-focus.png)

![Taylor's Home: Use $495 by Dec 31, and the Amex Platinum Uber One credit that already pays for Uber One](docs/img/taylor-home.png)

## Why a graph

A duplicate is two different paths from you to the same service, through different providers. In Cypher that is one
pattern (trimmed from `queries/q1_duplicates.cypher`):

```cypher
MATCH p = (me:Person {id: $person})
          -[:HAS|INCLUDES|PAYS_FOR|CONTAINS|WORKS_AT|PROVIDES|SUPERSET_OF*1..4]->(s:Service)
WHERE type(relationships(p)[0]) IN ['HAS', 'PAYS_FOR', 'WORKS_AT']
  AND all(r IN relationships(p) WHERE r.choice_group IS NULL
      OR EXISTS { MATCH (me)-[c:CHOSE]->(x:Service) WHERE c.choice_group = r.choice_group AND x = endNode(r) })
WITH s, p, reduce(c = 0.0, r IN relationships(p) | c + coalesce(r.monthly, 0)) * 12 AS cost
ORDER BY cost
WITH s, collect({route: [n IN nodes(p) | n.id], annual_cost: cost}) AS routes
WHERE size(routes) >= 2
RETURN s.name, routes[0] AS keep, routes[1..] AS redundant
```

The same question in SQL (a sketch, not run) needs one join chain per route shape, UNIONed, plus a recursive CTE for
tiers and a subquery for pick-one perks:

```sql
WITH RECURSIVE tiers(svc, covers) AS (                       -- a bigger tier covers the smaller ones
  SELECT id, id FROM service
  UNION SELECT t.svc, s.smaller FROM tiers t JOIN superset_of s ON s.bigger = t.covers),
routes AS (
  SELECT h.product AS item, i.service, 0 AS cost              -- a perk of a product I hold
    FROM has h JOIN includes i ON i.product = h.product
   WHERE h.person = :p AND (i.choice_group IS NULL OR EXISTS (  -- pick-one perks: only the one I chose
         SELECT 1 FROM chose c WHERE c.person = :p AND c.choice_group = i.choice_group AND c.service = i.service))
  UNION ALL SELECT pf.item, pf.item, pf.monthly * 12           -- a direct subscription
    FROM pays_for pf WHERE pf.person = :p AND pf.item IN (SELECT id FROM service)
  UNION ALL SELECT pf.item, bc.service, pf.monthly * 12        -- a bundle, or a carrier add-on
    FROM pays_for pf JOIN bundle_contains bc ON bc.bundle = pf.item WHERE pf.person = :p
  UNION ALL SELECT w.employer, pv.service, 0                   -- my employer
    FROM works_at w JOIN provides pv ON pv.provider = w.employer WHERE w.person = :p)
SELECT t.covers AS service, count(*) AS n_routes, min(r.cost) AS keep_cost
  FROM routes r JOIN tiers t ON t.svc = r.service
 GROUP BY t.covers HAVING count(*) >= 2;
```

Every new kind of route (a membership that includes a bundle, an employer stipend) is one more UNION branch in SQL,
and a new relationship type in the Cypher pattern. Effects are multi-hop too. Cancelling a card in Cancel ripple
removes one `Product` and re-checks every path: `Alex → Chase Sapphire Reserve → Apple Music` disappears, so
`Alex → Apple One → Apple Music` (paid, billed through Verizon) becomes the only route (the duplicate flips to the paid one),
and `Chase Sapphire Reserve → Auto rental collision damage waiver → rental car ← Hawaii trip` goes too, so the trip
loses its rental-car cover. No query names Apple Music or Hawaii; the paths do.

## Why Relate (and how Doubletake uses it)

- **One private file: `graph.rl`.** Storage mode is single file. Not in-memory, because the graph has to outlive a
  process: Build your setup, Intake and `log_usage` write to it, and the page and the agent must see the same data. Not
  a directory, because one file is the product's promise: everything you're entitled to, in one file you can keep
  local, back up or delete. It's committed, so judges open exactly the store the tests run against.
- **Embedded: no database server and no account.** `pip install relate-db` and open the file. One process owns it: one
  worker thread holds the only connection and every request goes through a queue to it.
- **One store, three ways in.** The same `graph.rl` and the same functions serve the page (HTTP JSON), Claude over MCP
  (Claude Desktop or Claude Code: Ember's tools) and the optional in-app chat with a model.
- **Cypher 25 features used:** bounded variable-length paths (`*1..4`), `CALL () { … UNION ALL … }` subqueries,
  `EXISTS { }` and `COUNT { }` subqueries, `reduce()` for route costs and list comprehensions over `nodes(p)`. Each
  core question is one file in `queries/`.
- **Every finding shows its query.** Each finding card has a "Cypher" toggle: the query file with its MATCH lines
  highlighted, the parameters that card used, and the `relate` CLI line to run it yourself on the committed graph.

![A Paid twice card with its Cypher box open: queries/q1_duplicates.cypher with the MATCH line highlighted and the relate CLI command to run it](docs/img/paid-twice-cypher.png)

## Schema

Node labels and relationship types, as they are in the committed `graph.rl` (240 nodes, 452 relationships):

```mermaid
flowchart LR
  Person -->|HAS| Product
  Person -->|PAYS_FOR| Bundle
  Person -->|PAYS_FOR| Service
  Person -->|WORKS_AT| Provider
  Person -->|MEMBER_OF| Provider
  Person -->|CHOSE| Service
  Person -->|USES| Service
  Person -->|ACTIVATED| Credit
  Person -->|ACTIVATED| Service
  Person -->|LOGGED| Usage
  Person -->|PLANS| LifeEvent
  Provider -->|OFFERS| Product
  Provider -->|PROVIDES| Service
  Provider -->|PROVIDES| Stipend
  Provider -->|PROVIDES| Discount
  Product -->|INCLUDES| Service
  Product -->|INCLUDES| Credit
  Product -->|INCLUDES| Protection
  Product -->|INCLUDES| Discount
  Product -->|ADD_ON| Bundle
  Product -->|ADD_ON| Service
  Bundle -->|CONTAINS| Service
  Service -->|SUPERSET_OF| Service
  Usage -->|OF| Credit
  Usage -->|OF| Stipend
  Credit -->|APPLIES_TO| Service
  Credit -->|APPLIES_TO| Product
  Credit -->|APPLIES_TO| Category
  Stipend -->|APPLIES_TO| Category
  Discount -->|APPLIES_TO| Category
  Discount -->|APPLIES_TO| Bundle
  Protection -->|REQUIRES| Product
  Protection -->|IN_CATEGORY| Category
  Service -->|IN_CATEGORY| Category
  LifeEvent -->|IN_CATEGORY| Category
```

Full model, properties and rules: `docs/perkgraph-spec.md` (Graph model). On the page: Paid twice is two paths from
`Person` to one `Service`; Use it or lose it is each `Credit`/`Stipend` with its `Usage` this period; Cancel ripple
removes one `Product`/`Bundle` and re-checks every path; Keep or cancel scores each paid item from the services it
reaches and how often you use them (`USES`); the trip follows a `LifeEvent`'s `IN_CATEGORY` links to the credits and
`Protection`s that apply.

## Status

| Part | Done |
| --- | --- |
| Data | 12 curated provider files (`data/providers/`): Chase Sapphire Reserve, Amex Platinum, other cards, Verizon perks, Apple One, Disney bundles, direct streaming, memberships, AAA (Classic / Plus / Premier), Kaiser, San José library, a synthetic employer. Every perk has `source_url` and `as_of` |
| Graph | `make graph` → `graph.rl`: 240 nodes, 452 relationships, 3 synthetic demo people |
| Questions | 9 core questions, one Cypher file each: duplicates, use it or lose it, cancel ripple, best setup, am I covered, product value, keep or cancel, what-if, life event (trip). 96 tests (`make test`) |
| Server | one process: one worker thread + queue, HTTP JSON on 127.0.0.1, MCP tools over stdio, Intake (propose, then confirm) |
| Page | Home (with What if…), Full plan, Your graph, Paid twice, Use it or lose it, Keep or cancel, Cancel ripple, Trip, Add a benefits guide, Build your setup (live only), Ember side panel, onboarding tour; works at phone width |
| Static copy | `make export` → `dist/`, published at https://mindfornumbers.github.io/perkgraph/ (`make pages`) |
| Optional chat | Ember with a Claude model when `ANTHROPIC_API_KEY` is set (read-only tools) |
| Relate | smoke tests pass on Relate 1.5.0 (`make smoke`, `docs/smoke-test-results.md`) |

## Questions a judge might ask

**My card isn't listed.** The catalog is hand-curated: 12 provider files, 19 products, each value read from a public
page. To add one, write a YAML file in `data/providers/` with `source_url` and `as_of` on every perk, then
`make check && make graph`. Or paste its benefits guide into Add a benefits guide: Ember proposes the perks it finds
(live with a key, or from Claude Code over MCP) and saves them only after you confirm.

**How fresh is the data?** Every product, bundle and perk carries `source_url` and `as_of`, the date the page was read
(Oct 23 – Dec 8, 2026), and every card on the page shows them. Nine values come from a third-party page rather than the
provider's own; those are marked `third_party: true` and shown as "(third-party source)".
Prices change: values are correct only as of the date shown. There is no live price tracking (see Roadmap).

**Where does my data go?** Nowhere by default. Build your setup and Intake write only to `graph.rl` and
`private/user_perks.yaml` (gitignored) on your computer; the server listens on 127.0.0.1 only. The graph holds which
products you have and how often you use them: no account numbers, balances or personal details. The published static
copy holds only the synthetic demo people (`make export` leaves out anyone else, and `make pages` refuses while
`graph.rl` holds your data). Only if you set `ANTHROPIC_API_KEY`: your question or pasted text, and the tool results the
model asks for, go to Anthropic ([details](#ember-with-a-model-optional)).

**Can I use my own setup?** Yes, locally: `make serve`, open `#/setup` (Build your setup), tick what you have, preview,
save. Every screen then answers for you. "Remove my setup" or `make reset` deletes it. The published copy can't save.

**Why is AAA not "covered twice" with a card's roadside hotline?** Because a hotline isn't coverage. Roadside
protections carry `coverage`: `covered` (pays up to a limit: AAA's tows, Sapphire Reserve's $50 per incident) or
`dispatch_only` (a number that sends help while you pay: Amex's and Bank of America's hotlines). A dispatch-only route
never counts as coverage, so AAA plus a hotline is one real cover, not a duplicate.

---

# Reference

## All commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # Python 3.11+; make uses .venv automatically
make check                         # validates data/providers/*.yaml
make smoke                         # Relate feature smoke tests
make graph                         # check, then build graph.rl from data/ (fresh build each time)
make reset                         # delete private/user_perks.yaml (Intake perks, your setup) and rebuild graph.rl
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
| Cancel ripple | `#/cancel-ripple?product=` | cancel_ripple for paid items and every held card and membership (holdings): routes that stay vs are cut, lost / still covered / stops paying (and prices not in the data), a duplicate that flips to its paid route (cancel Sapphire Reserve: Apple Music and TV stay only through the paid Apple One), what the planned trip loses, plus best_setup's replacement and must-keep routes |
| Build your setup | `#/setup` | live only: setup_catalog, then POST setup_person (dry_run preview, then save) / POST remove_setup. The published copy says "Run locally to build your own" |
| Trip (the person's planned trip) | `#/trip` | plan_event?event=hawaii_trip_2027 (pay-with card, use before it resets, credits, conditions, uncovered categories) + am_i_covered for its protection kinds; Add to calendar |
| Add a benefits guide | `#/add-guide` | sample_guide, then POST propose_perks (Ember's question), propose_perks again on yes, POST confirm_perks only after "Save to my graph". The browser has no model: for the sample text (`data/demo/northwind-benefits.txt`) the extraction is fixed; Ember in Claude Code reads any guide |
| Your graph | `#/graph` | graph_view (the person's own nodes and edges, max 80), highlights from duplicates and expiring?days=30: paid-twice routes green (keep) / brick (paid), credits and stipends at stake ringed amber, roadside dispatch-only edges dashed; opens on a Paid-twice focus (only those routes), then Show everything, Use it or lose it, Protections; a side note per node (routes, source, as_of, Ask Ember why) and a List view with the same routes as text (the default on phones) |
| Paid twice | `#/duplicates` | duplicates (both routes, waste/yr), cancel_ripple (what the paid route also gives you), best_setup (which free route must stay) |

Home (`#/`) is short: the headline ("Save $648/yr. Use $2,230 by Dec 31.", the same numbers as the full plan; "Use
$495 by Dec 31." when there is nothing to save) with one line that splits the saving ("$648 = $360 you pay twice + $300
for things you barely use (…) − $12 to keep iCloud+ 50GB on its own"), one idea (the person's top paid-twice item as a
keep-vs-paid route; with none, a card credit that pays for something they already pay for, as for Taylor's Uber One;
else their largest credit about to reset), three doors (Paid twice, Use it or lose it, Plan a trip; the trip door is hidden when the person has no trip),
What if… and "See your full plan" (`#/plan`). The idea card links to Your graph (`#/graph`):
the whole graph drawn in plain SVG (no libraries), which works on the static copy too.

What if… on Home: three fixed cases, each computed by `what_if()` (`GET /api/whatif_examples`, exported to
`web/data/whatif_examples.json`, never hand-typed): Alex drops Verizon Unlimited Plus, Alex adds the Amex Platinum,
Jordan drops the Disney+/Hulu bundle. Home shows the cases for the person on screen (Alex two, Jordan one); for
someone with none (Taylor) it shows all three, each button naming its person. Each shows cost per year (net of credits toward what you already pay; unpriced
items named), what you'd lose (with how often you use it) and new overlaps. Live (`make serve`) adds "Try your own":
add a product, remove one you hold, for the person on screen (`holdings`, `what_if_summary`). Nothing is written.
The static copy shows "Run locally to try your own."

Onboarding tour: four steps (every number has a path, Ask Ember why, try another person or a what-if, and a map of the
sidebar by question), shown once per browser (`localStorage` `pg_tour_done`); "How it works" in the sidebar and, until
the tour is finished, "New here? Take the 1-minute tour" on Home reopen it. Esc skips; focus stays in the
card and returns to the page when it closes. Ember's tip bubble waits until the tour is closed.

"Add to calendar" (Use it or lose it, Trip) downloads one `.ics` with every deadline the API returns: lapses
in the next 30 days, resets up to 120 days, renewals within a year (`renewals`) and the trip. Each event names its
path ("Alex → Chase Sapphire Reserve → StubHub / viagogo credit") and its source URL with `as_of`. `web/ics.js` builds
it in the browser, so the static copy has it too; `tests/test_calendar.py` checks it in Node (skipped without Node).

"Ask Ember why" opens Ember's side panel: the question, an answer written from the same API result the screen shows,
the path behind it, and the tool it came from ("Called duplicates() on graph.rl"). Without a key the page makes no
model calls: follow-up questions go to Ember in Claude Code (the Doubletake MCP server), which answers from the same
tools; with a key, see [Ember with a model](#ember-with-a-model-optional).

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
behind every finding card through `GET /api/query_text?file=<query>` (a "Cypher" toggle: the file, the params that card
used, MATCH lines highlighted, and the `relate` CLI line to run it yourself): read-only adapters in `server/api.py`.

### Build your setup (live only)

`make serve`, open `#/setup` (sidebar "Build your setup", or Home's "Use your own setup"). Tick what you have (cards,
phone plan and the add-ons you took, memberships and the pick you chose, streaming and subscriptions at their listed
prices, the synthetic Northwind employer), say how often you use each service they give you, optionally how much of
each yearly credit you used, preview, then "Save my setup". Doubletake adds you as `(:Person {id: 'you'})`, every edge
`source='user'`, in one transaction. Then You is in the person switcher (the default), and every screen is about you.
Saving again replaces your setup; "Remove my setup" deletes it. Curated data and the demo people are never touched.

It stays on this computer: in `graph.rl` and `private/user_perks.yaml` (gitignored, under `setup:`, so `make graph`
keeps it). Nothing is sent anywhere; Ember's model chat is separate and only runs with a key. Only which products you
have and how often you use them: no account numbers, balances or personal details (the optional name is a nickname).
`make export` leaves out every non-synthetic person, and `make pages` refuses while graph.rl holds any `source='user'`
data. `make reset` removes it. The setup endpoints are POST only and are page tools, not MCP tools, so Ember can't
create or change a setup.

Verify: `make test` (`tests/test_setup.py`), or
`curl -s -X POST -d '{"items":["chase_sapphire_reserve",{"id":"verizon_unlimited_plus","add_ons":["apple_one_individual"]}],"dry_run":true}' http://127.0.0.1:8765/api/setup_person`.

## Where the data lives

- `data/providers/*.yaml`: one file per provider, hand-curated from public benefit pages.
- `data/personas/*.yaml`: synthetic demo people, one per file, built only from products in `data/providers/` (no
  real person): `alex.yaml` (the default: products held, choices, usage, a Hawaii trip), `jordan.yaml` (a student:
  a no-fee card, Spotify Premium Student and the Disney+, Hulu bundle, so Hulu comes two ways) and `taylor.yaml` (a
  frequent traveler: Amex Platinum, Venture X, Uber One, CLEAR+, AAA Plus; the Amex Uber One credit isn't enrolled).
- `data/demo/northwind-benefits.txt`: the sample benefits guide for the Intake demo (synthetic employer).
- `queries/*.cypher`: one Cypher file per core question.
- `graph.rl`: the built store, committed. `make graph` rebuilds it from scratch into a temp `.rl` file and swaps it in.
  The committed one is built from `data/` only (curated providers + the synthetic persona), never from `private/`.
- `private/user_perks.yaml`: your own confirmed perks (`confirmed:`) and your setup (`setup:`), local only (gitignored).
  `make pages` refuses while it exists.
- `web/data/` and `dist/`: generated by `make export` (gitignored); `make pages` publishes `dist/` to `gh-pages`.

## Data freshness

Every product, bundle and perk records `source_url` and `as_of` (the date the page was read). Perks and prices change
often; values are correct only as of the date shown. To refresh, re-read each `source_url`, update the value and
`as_of`, then run `make check && make graph`.

Roadside protections carry `coverage`: `covered` (pays up to a limit: AAA's tows and locksmith reimbursement, Sapphire
Reserve's $50 per incident) or `dispatch_only` (a hotline that sends help while you pay the provider: Amex's Roadside
Assistance Hotline, Bank of America's Roadside Dispatch). A dispatch-only route never counts as coverage, so AAA plus
an Amex hotline is not "covered twice". Venture X's page lists no roadside, so none is added; First Tech's page could
not be read on Dec 8, so none is added there either.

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

The MCP server id stays `perkgraph` (as in the config above), so existing client configs keep working; clients show
it as Doubletake.

Tools: `summary`, `my_perks`, `duplicates`, `expiring`, `cancel_ripple`, `best_setup`, `am_i_covered`, `product_value`,
`keep_or_cancel`, `what_if`, `what_if_summary`, `plan_event` (an event id, or kind/start/end/place/categories to create one),
`weekly_brief`, `graph_view` (the person's own graph as nodes and edges), `log_usage` (a service: strength +1, last used; a credit/stipend: amount used this period), `run_cypher`
(read-only: labeled nodes, LIMIT 100, always rolled back), and Intake as `propose_perks` (preview, writes nothing) +
`confirm_perks` (writes with `source='user'`). The server gives the agent its rules as MCP instructions: answer only from
tool results and cite each path, confirm Intake only after a yes, never claim to cancel, buy or send anything, and
findings are informational, not financial advice.

Your own perks: `confirm_perks` also appends to `private/user_perks.yaml` (gitignored, local only), and `make graph`
loads it when present, so a rebuild keeps them. A `graph.rl` built with that file holds your own perks: don't commit
it. Logged usage and life events created by `plan_event` live only in `graph.rl`. `make reset` deletes that file and
rebuilds, so the demo starts clean (stop the MCP server or `make serve` first; it refuses while graph.rl is open).

## Ember with a model (optional)

By default the page's Ember answers are written from the API results and the "Ask a follow-up" box copies your
question for Claude Code. Set a key and the same box becomes a real chat: a Claude model answers by calling
Doubletake's read-only tools on `graph.rl`, and each answer shows which tools it called and the sources behind them.

- **Provider:** Anthropic (the Claude API, paid per use; tokens billed to your API key's account).
- **Model:** `claude-sonnet-5-5` by default; override with `PERKGRAPH_MODEL` (e.g. `export PERKGRAPH_MODEL=claude-opus-5-5`).
  No refusal fallback: the named model always answers; if it declines, Ember says so in one plain sentence.
- **Key:** only from the environment variable `ANTHROPIC_API_KEY` (create one in the Claude Console under API keys).
  Enter it in the terminal you run the server from, so it isn't echoed or saved in your shell history:

  ```bash
  read -s ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY    # paste the key, press Enter (nothing is shown)
  make serve                                               # then open http://127.0.0.1:8765/ and Ask Ember why
  ```

  Never put the key in the repo or in a file. The server never logs it, never sends it to the browser and never writes
  it to disk; `GET /api/ember_status` only says whether chat is on (`{"llm": true, "model": ...}`).
- **What is sent to Anthropic:** your question, the Ember answers already on screen that it follows up on, and the tool
  results from `graph.rl` that the model asks for: the demo persona's holdings, perks, usage, prices and paths. No
  account numbers or balances (the graph has none). If you have added your own perks with Intake, their names and
  amounts can be in those tool results.
- **What the model can do:** only read: summary, my_perks, duplicates, expiring, cancel_ripple, best_setup,
  am_i_covered, product_value, keep_or_cancel, what_if, what_if_summary, plan_event (an existing event only),
  weekly_brief, graph_view and run_cypher (always rolled back). log_usage and creating events stay in Claude Code over MCP; Intake
  from the page is the separate, propose-only reader below.
  At most 6 tool rounds and 1,024 output tokens per answer, the last 10 messages, 60 s per question; the server binds
  to 127.0.0.1 only.
- **Without a key** nothing changes: the core app, `make test`, the MCP tools and the static site (`make export`, which
  never calls the model) need no key. The panel then says "Run make serve with ANTHROPIC_API_KEY set to chat with Ember
  here."

**Live Intake ("Paste your own" on Add a benefits guide, only with a key):**
- **What is sent to Anthropic:** the text you paste (at most 20,000 characters) and the ids and names of the demo
  person's products and employer, so the model can say where each perk comes from. Don't paste anything you wouldn't
  send to the Claude API.
- The model returns perks as JSON (structured output) in the `propose_perks` item shape, each with the exact sentence
  it came from. It is offered no tools at all, so it can't save anything. The server drops items whose sentence isn't
  in your text ("2 items dropped: no matching sentence") and items `propose_perks` rejects (with the reason), keeps at
  most 30, and then calls `propose_perks` itself: a preview, nothing written.
- Ember's questions come first ("Is your current gym the same as …?"), then the preview: each perk with its sentence,
  what would be added, warnings. Only **Save to my graph** writes, through `confirm_perks`: to `graph.rl` with
  source=user and to `private/user_perks.yaml` (gitignored); `make reset` removes them. Then the new duplicates show.

Code: `server/ember_llm.py` (tool loop and `extract`, official `anthropic` Python SDK), `/api/ember_status`,
`/api/ember_chat` and `/api/ember_extract` in `server/main.py`; tests with a faked client in `tests/test_ember_llm.py`
and `tests/test_ember_extract.py`.

## Relate version

Pinned: **relate-db 1.5.0** (Python client) with the **Relate 1.5.0** CLI. All smoke tests passed on Dec 5, 2026
(`make smoke`, results in `docs/smoke-test-results.md`). Relate store formats migrate forward only, so use this exact
version to open the committed `graph.rl`.

## No paid services (one optional)

Nothing in the core path needs a key or a paid service: no LLM or embeddings API. Without a key the page makes no
model calls (Ember's answers on the page are written from the API results). The one optional paid service is the
Claude API for [Ember with a model](#ember-with-a-model-optional), used only when you set `ANTHROPIC_API_KEY`. To talk to Ember as an agent, connect the MCP server
to your own Claude Code or Claude Desktop (see above); that is optional. The page loads two free Google Fonts
(Bricolage Grotesque, DM Sans), with system-font fallbacks.

## AI tools used

- **Claude Code** (Anthropic): wrote most of the code with me: smoke tests, importer, Cypher queries, server (HTTP +
  MCP), web page, tests and docs, and helped curate provider data from public pages. Every curated value links to its
  source (`source_url`, `as_of`); I re-checked changed prices by hand (e.g. Apple One's $17/mo).
- **Claude** (claude.ai): the visual design: the mockups in `docs/design/`, which `web/` implements.
- Ember, the agent persona, runs on whatever Claude client you connect over MCP; it answers only from tool results.
- **Claude API** (Anthropic, paid per use, optional): with `ANTHROPIC_API_KEY` set, the page's Ember chat runs on
  `claude-sonnet-5-5` (or `PERKGRAPH_MODEL`) through the official `anthropic` SDK, calling read-only tools only.

## Earlier work and libraries reused

- No code from earlier projects. All code in this repo was written during the hackathon (history starts Dec 5, 2026).
  The keep/cancel scoring mechanics and the Ember companion idea come from the spec of my earlier project
  Tapin (ideas only; see `docs/perkgraph-spec.md`).
- Libraries: `relate-db` 1.5.0 and the Relate 1.5.0 CLI (Apache-2.0), PyYAML (MIT), `mcp` 2.3.0, the MCP Python SDK
  (MIT), pytest (MIT), `anthropic` 2.18.0, the Anthropic Python SDK (Apache-2.0; optional chat only). Fonts: Bricolage Grotesque and DM Sans (SIL Open Font License) via Google Fonts.

## Roadmap (after the hackathon)

- Query 10 and example community Stacks (labeled examples of setups people use, with "Try on my graph"): specified in
  `docs/perkgraph-spec.md`, not built.
- Live usage: read card transactions or credit-confirmation emails to fill in `Usage`, instead of entering it.
- Households: several people sharing one graph, so a family plan or a spouse's card counts once.
- A freshness checker that re-reads each `source_url` and flags perks and prices that changed since `as_of`.
- The weekly brief (`weekly_brief`) as an email.
- Ember in Claude Code (MCP) for any person: the HTTP API takes `person`; the MCP tools still answer for the default
  demo person, Alex.
- From the spec's out-of-scope list: bank/card account linking, auto-cancel, live price tracking.

## License

MIT: see [LICENSE](LICENSE).
