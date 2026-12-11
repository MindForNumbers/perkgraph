# Doubletake — Spec (Relate by Neo4j Hackathon)

Name: Doubletake (formerly PerkGraph, renamed Dec 10, 2026; the repo, URLs, ids and this file name keep that name). Chosen Sat Dec 5, 2026. Replaces Tapin for the hackathon
(Tapin spec kept in `claude/tapin-spec.md` for later).
Deadline: Thu Dec 11, 2026, 6:00 PM PST. Feature freeze: Tue Dec 8 night.

## Pitch
Everything you're entitled to — from your cards, your job, your phone plan, your memberships, your insurer and your
library — in one private graph. Doubletake finds what you pay for twice, what you're leaving unused, what expires soon,
and what you'd lose if you cancel something. Every finding shows the path that proves it.
"Rocket Money tracks subscriptions. Card apps track card perks. Nobody connects them. The waste lives in the overlaps."

Why a graph: overlaps sit BETWEEN providers — two different paths from you to the same service or protection.
Why Relate: one private local file (`graph.rl`) holds your benefits; embedded, no server, agent-ready over MCP.
Plus: an AI agent (Ember) with four jobs (Intake, Watcher, Advisor, What-if), explainable keep/cancel scores, and
community "Stacks" (shared product combos anchored to graph nodes) you can try on your own graph.
Changed Dec 5 (session 1): added the agent jobs, Tapin-derived scoring and mechanics, life events and Stacks.

## Core questions (one .cypher file each in `queries/`)
1. Duplicates: which services/protections do I get through 2+ paths, and what does each duplicate cost me per year?
   Overlaps where no route costs money come back separately as "covered twice, nothing to cancel" ($0 waste) and
   are not counted in the summary total.
2. Unused & expiring: which credits/stipends/perks are unactivated, unused, or expire soon (use-it-or-lose-it)?
3. Cancel ripple: if I cancel product X, which perks disappear, and which are still covered by another path?
4. Best setup (simplified): greedy keep/drop over products using keep/cancel scores for the chosen goal; report
   savings vs today. Full set cover is out; What-if (below) covers custom changes.
5. Coverage check: "Am I covered for X?" (e.g. rental car damage, phone theft, extended warranty, roadside) — which
   paths cover it, with limits and conditions.
6. What's this product really worth to me? Value of perks I use vs its annual fee.
7. Keep or cancel? Explainable score per product = sum of reasons, each with its path (perks used, duplicates, fee),
   weighted by the user's goal preset.
8. What-if: apply a hypothetical add/remove of products (or a community Stack) to a copy of my holdings and diff
   duplicates, coverage and annual cost before vs after. Never changes the real graph.
9. Life event checklist: "Hawaii trip in March" → every perk, credit and protection that applies, which card to pay
   with, and what to activate first (spreading out ≤3 hops from the event's categories).
10. Stack match: which community Stacks overlap my holdings (Jaccard over products/services) and what each would save.

Implemented Dec 5 (queries 4–6, 8, 9; same route rules and `$today` as Q1–Q7):
- Q4 `q4_best_setup.cypher` lists the services I use with every route to each. `best_setup(goal)` repeatedly drops
  the lowest-scoring "consider cancelling" item and re-scores (Q7 rules, in Python, nothing written). It never drops
  the last remaining route to a used service that had 2+ routes today ("not both" pairs: keeps Walmart+ for
  Peacock). A used service with a single route may be dropped (Q7 already weighed it); each drop lists what it
  loses. "not enough data", "close call" and "keep" items are never dropped. A drop that would lose a favorite
  (effective strength >= 4) happens only if that service has its own retail price: the plan says "replace with
  <service> at $X/yr" and counts saving = fee − replacement (Apple One: $204 − iCloud+ $11.88 = $192.12);
  otherwise the item is kept. Dec 8: it never drops a product that is my only covered (not dispatch_only) route to a
  protection kind I hold; when that product's score is below the close-call band it is listed under
  kept_to_avoid_losing (why: "your only roadside coverage that pays; your cards only dispatch"; the page says "Keep AAA
  Plus. It's your only roadside coverage that pays; your cards only dispatch."). Taylor keeps AAA Plus.
- Q5 `q5_am_i_covered.cypher($kind)`: protections in Category `$kind` with limit, deductible, coverage, conditions
  and REQUIRES; `held` marks products I hold. Products I don't hold are listed for information only.
  Dec 8: `am_i_covered` splits held rows into `covered` and `dispatch_only` (coverage = "dispatch_only": a hotline
  that sends help while you pay the provider). A dispatch-only route never counts as real coverage. `answer` is one
  line, e.g. "covered by AAA Plus (100-mile tow); your cards only dispatch, you pay"; with only dispatch routes it
  is "not covered: your cards only dispatch, you pay".
- Q6 `q6_product_value.cypher($item)`: worth to me (perks used, Q7 value x use, $0 when covered elsewhere, plus
  credits used this year) vs fee, and available value (every perk's full value + each credit's yearly maximum).
  Net equals the Q7 save_most score.
- Q8 `q8_what_if.cypher($add)`: today's routes plus the routes, protections and fees an added Product (INCLUDES;
  pick-one perks only if already CHOSE), Bundle or Service (direct subscription at listed price) would bring.
  `what_if(add, remove)` drops removed items and add-ons taken via them, then diffs duplicates (Q1 rules), waste,
  services, used services lost, coverage by kind and annual cost. Never writes `graph.rl` (a test checks its hash).
  Cost is reported gross first, then "credits toward things you already pay for": credits (held or added) that
  APPLIES_TO a Product, Bundle or Service I pay for directly (not an add-on through another product), each with its
  conditions. A credit is netted only if its structured condition is met (`requires_billing` on the Credit vs
  `billing` on my HAS edge): Amex's Walmart+ credit needs a monthly membership, Alex's is annual, so it is listed
  but not netted. Netted amount = min(credit per year, what I pay for its targets per year).
- Q9 `q9_life_event.cypher($event)`: from the event's categories, <= 3 hops: services on my routes, credits that
  apply to the category (or to a service in it), protections and stipends. Each credit is evaluated as of `$today`
  and as of the event start. `plan_event` returns: use before it resets (left now, resets before the trip),
  activate first, pay with (per category, the held card with the most credit value or protections), and categories
  nothing covers.

## Perk sources (curated Dec 5, AAA added Dec 8: 12 files in `data/providers/`; graph.rl has 23 providers, 19 products, 54 services)
- Cards: Chase Sapphire Reserve, Amex Platinum, Capital One Venture X, Bank of America Premium Rewards,
  First Tech Choice Rewards (no fee; cell phone protection).
- Carrier: Verizon myPlan perks. T-Mobile skipped: its T-Mix plans let you choose "Picks", so no service is fixed to a
  plan (roadmap: model Picks as a choice group).
- Memberships: Amazon Prime, Walmart+ (pick Peacock OR Paramount+), Costco Gold Star/Executive, Uber One, Instacart+
  (includes Peacock Premium).
- Roadside (Dec 8): AAA Classic / Plus / Premier, $64.99 / $99.99 / $124.99 a year, from AAA Mountain West Group's
  pages (mwg.aaa.com: Northern California, Nevada, Utah and other states; prices vary by club and ZIP). Roadside
  coverage "covered": tows of 5 / 100 / 200 miles (Premier: one 200-mile tow a year, then 100), 4 calls a year,
  locksmith reimbursement $50 / $100 / $150, fuel delivery (fuel included on Plus and Premier). Covers the member in
  any eligible car, rentals included. Discounts from the same page: hotels up to 10%, Hertz up to 20% off the base rate.
  Card roadside, from issuer pages: Sapphire Reserve "covered" (up to $50 per incident, 4 times a year);
  Amex Platinum "dispatch_only" (Roadside Assistance Hotline terms: the Card Member pays every cost; the PDF is Amex's
  general hotline terms, the Platinum product page does not list it); Bank of America Premium Rewards
  "dispatch_only" (24/7 referral dispatch). Venture X: not listed on its page, not added. First Tech: page not
  readable on Dec 8, not added.
- Streaming direct: Netflix, Spotify (Student includes Hulu), YouTube Premium, Peacock, Paramount+, HBO Max, Apple One,
  Disney bundles.
- Employer: SYNTHETIC "Northwind Labs" package (wellness, learning, phone, commuter stipends, FSA, 401(k) match, EAP,
  Headspace, LinkedIn Learning, gym discount), every item marked synthetic.
- Insurer (example): Kaiser Permanente member extras (Calm, Headspace, ClassPass on-demand, One Pass gym rates).
- Library (example): San José Public Library (LinkedIn Learning, The Great Courses, Tutor.com, O'Reilly, Libby).
Built-in overlaps for the demo: Apple TV/Music (Chase vs Verizon Apple One), Peacock (Walmart+ vs Instacart+ vs paid),
Priority Pass (Chase, Amex, Venture X), cell phone protection (Amex, Venture X, First Tech), Global Entry credits
(Chase, Amex, BofA), Headspace and LinkedIn Learning (Kaiser/library vs employer), Walmart+ and Uber One paid by Amex.

## Data policy
- Provider perks are hand-curated from PUBLIC benefit pages. Every perk edge stores `source_url` and `as_of` (date
  checked). Perks change often: README explains how to refresh and that values are "as of" the date shown.
  Where the provider's own page could not be read and a third-party page is cited instead, the item also has
  `third_party: true` (on the node, and on the perk edge when that edge carries the source); the page shows
  "(third-party source)" after that link.
- The user's own data is only WHICH products they hold (no account numbers, no balances, no personal identifiers).
  Demo uses a synthetic persona, labeled as demo data. Employer packages are synthetic unless the user pastes their own
  benefits guide (stays local).
- Build your setup (live only) adds a real person, `(:Person {id: 'you', synthetic: false, source: 'user'})`, from the
  same kind of data: which products, how often each service is used (a frequency word), and a rough share (none / some
  / all) of yearly credits. The optional name is a nickname (≤30 letters), not an identifier. It stays in graph.rl and
  `private/user_perks.yaml`. It is never exported or published (see "Build your setup").
- Not financial advice: findings are informational; README + UI say so.
- Community Stacks in the demo are seed EXAMPLES written by us, labeled "Example stack" in data and UI, never presented
  as real users or testimonials. No referral links. A shared Stack holds products and tips only, no personal data.

Examples re-checked on live pages Dec 5, 2026 (curated in `data/providers/`; corrections from the first draft marked *):
- Sapphire Reserve ($795/yr): Apple TV + Apple Music for at least 12 months, activate by 6/22/2027, valued by Chase at
  $324/yr combined*; Apple One subscribers get $8/mo off*; DashPass 12 months or through 12/31/2029;
  StubHub/viagogo $150 per half-year (activation required, through 12/31/2027); Peloton $10/mo (max $120/yr,
  activation required, through 12/31/2027); Exclusive Tables dining $150 per half-year; also $300 travel credit,
  $10/mo Lyft (through 9/30/2027), $35/mo DoorDash promos, The Edit $500/yr, Priority Pass. Protections: see below.
  Source: creditcards.chase.com.
- Verizon myPlan perks: Apple One Individual perk $17/mo (Verizon's perks page, 2026-12-06; it was $15/mo with a stated $19.95 value; Apple now lists $21.95*);
  Disney+, Hulu, ESPN+ (with ads) perk $12/mo* (Disney now calls ESPN+ "ESPN Select"*); Netflix & HBO Max (with ads)
  perk $13/mo. myPlan plan prices not yet verified. Sources: verizon.com perk pages and terms.
- Apple One (apple.com): Individual $21.95, Family $27.95, Premier $39.95.
- Disney bundles (disneyplus.com): Disney+/Hulu with ads $12.99; ESPN Select bundle with ads $21.99; others in YAML.
- First Tech Choice Rewards: no annual fee (firsttechfed.com rates page); cell phone protection up to $600 per CNBC
  Select (confirm in First Tech's benefits guide). Point redemption value not yet verified*.
- Bank of America Premium Rewards: $95 fee, $100/yr airline incidental credit, $100 Global Entry/TSA credit.
- Sapphire Reserve protections (Dec 5): rental car primary up to $75,000 (decline the rental company's collision
  insurance, charge the whole rental to the card), purchase protection $10,000 per item / 120 days, trip
  cancellation/interruption and lost luggage ($2,000 per bag, $10,000 per trip) from Chase's page; trip delay $500 per
  ticket after 6 hours (LendingTree) and extended warranty +1 year on warranties of 3 years or less (Motley Fool),
  both third-party. No cell phone protection.
- Amex Platinum ($895): $25/mo digital entertainment (Disney+, Hulu, ESPN, Peacock, Paramount+, YouTube Premium…),
  Walmart+ up to $12.95/mo, Uber One up to $120/yr, Uber Cash $200/yr, phone protection $800/claim (pay bill with card).
→ Demo "aha": Sapphire Reserve already includes Apple TV + Apple Music, so a Verizon Apple One perk pays twice for both.

## Graph model
Nodes (every node: stable `id`, `source`):
- `Person` {id, name, is_me, synthetic, goal: save_most|keep_favorites|travel|fewest_products,
  nudge_style: early|monthly_checkin|just_tell_me}  — goal, nudge_style and the earliest PLANS event are read from
  this node (`queries/person.cypher`) as the defaults for Q4/Q7, the weekly brief and Q9
- `Provider` {id, name, kind: card_issuer|carrier|membership|streaming|employer|insurer|library|bank}
- `Product` {id, name, annual_fee, monthly_price, kind}            — e.g. Sapphire Reserve, Verizon Unlimited Plus, Costco
- `Bundle` {id, name, monthly_price}                                — e.g. Apple One, Disney Bundle
- `Service` {id, name, tier, retail_monthly}                        — e.g. Apple TV, Disney+ (ads), DashPass, Priority Pass
- `Protection` {id, kind: rental_car|phone|extended_warranty|purchase|travel|roadside, limit, conditions, coverage}
  `coverage`: rental_car primary|secondary; roadside covered|dispatch_only (dispatch_only = a hotline that sends
  help, you pay the provider). Roadside adds tow_miles, calls_per_year, locksmith_limit, fuel_included.
- `Credit` {id, name, amount, requires_billing (structured condition), period: monthly|quarterly|half_year|annual|anniversary_year|every_4_years|per_booking|once,
  resets_on, needs_activation, expires_on}
- `Stipend` {id, name, amount, period, use_by}                      — employer wellness/learning/phone, FSA
  Deadline rule (Credit and Stipend): `use_by` is a date or absent. When absent, the deadline is the end of the current
  calendar period for `$today`: monthly → last day of the month, half_year → Jun 30 / Dec 31, quarterly → quarter end,
  annual → Dec 31, anniversary_year → the next anniversary of the person's `HAS.renews_on` for that product (period
  label `<start>..<end>`, e.g. `2026-03-10..2027-03-10`). A Credit's `expires_on` (program end) caps it. Other periods (every_4_years, per_booking) have none.
- `Discount` {id, name, pct_or_amount, conditions}
- `Category` {id, name}                                             — streaming, delivery, travel, fitness, learning, …
- `Usage` {id, period, used_amount}                                — synthetic usage history (period: 2026-12, 2026-H2, 2026);
  id = `usage:<person>:<credit_or_stipend>:<period>`
- `LifeEvent` {id, kind: trip|move|new_job|baby|big_purchase, start, end, place}  — e.g. Hawaii trip in March
- `Stack` {id, title, summary, example: true}                        — a shared product combo (community)
- `Tip` {id, text, example: true}                                   — a tip attached to a perk

Relationships:
- `(Person)-[:HAS {since, renews_on, billing: monthly|annual}]->(Product)`, `(Person)-[:PAYS_FOR {monthly}]->(Service|Bundle)` (direct subs)
- A carrier perk the person took is `(Person)-[:PAYS_FOR {monthly, via_product, via: 'add_on'}]->(Bundle)`, priced from
  the product's `ADD_ON`. A held product's `ADD_ON` edge alone is only an offer and never counts as a path for duplicates.
- `(Person)-[:WORKS_AT]->(Provider {kind:'employer'})`, `(Person)-[:MEMBER_OF]->(Provider {kind:'library'|...})`
- `(Provider)-[:OFFERS]->(Product)`
- `(Product)-[:INCLUDES {until, value, needs_activation, source_url, as_of}]->(Service|Protection|Credit|Discount)`
- `(Product)-[:ADD_ON {monthly_price, savings, source_url, as_of}]->(Bundle|Service)`  — e.g. carrier perks
- `(Bundle)-[:CONTAINS]->(Service)`
- `(Provider {employer})-[:PROVIDES]->(Stipend|Service|Discount)`
- `(Credit|Stipend|Discount)-[:APPLIES_TO]->(Service|Bundle|Product|Category)`  — e.g. Sapphire's $8/mo off Apple One,
  Amex Platinum's Walmart+ and Uber One credits (a credit that pays for another product)
- `INCLUDES {choice_group}`: pick-one perks (Walmart+ streaming: Peacock Premium OR Paramount+ Essential). Only the
  persona's `(Person)-[:CHOSE {since, choice_group, via_product}]->(Service)` pick counts as a path for duplicates.
- `(Provider {employer})-[:PROVIDES {synthetic}]->(Service)` for employer-provided apps (Headspace, LinkedIn Learning).
- `(Protection)-[:IN_CATEGORY]->(Category {id: <kind>})` (rental_car, phone, travel, purchase, extended_warranty,
  roadside); question 9 matches life events to perks on categories only.
- `(Service|Protection)-[:IN_CATEGORY]->(Category)`, `(Service)-[:SAME_AS|SUPERSET_OF]->(Service)` (tiers: ad-free ⊃ ads)
- `(Person)-[:USES {freq, strength, last_used}]->(Service)`, `(Person)-[:ACTIVATED {on}]->(Credit)`,
  `(Person)-[:ACTIVATED {on, via_product}]->(Service)` (an included service that needs activation, e.g. Apple TV via Chase),
  `(Person)-[:LOGGED]->(Usage)-[:OF]->(Credit|Stipend)` (Dec 7: Q2, Q6, Q7 and Q9 read a person's usage through
  LOGGED, so one graph holds several people; before, they filtered on the Usage id prefix)
- `(Person)-[:PLANS]->(LifeEvent)`, `(LifeEvent)-[:IN_CATEGORY]->(Category)`
- `(Person)-[:SHARED]->(Stack)`, `(Stack)-[:HOLDS]->(Product)`, `(Stack)-[:PAYS_FOR]->(Service|Bundle)`,
  `(Tip)-[:ABOUT]->(Credit|Service|Protection|Product)`, `(Stack)-[:HAS_TIP]->(Tip)`
- `(Protection)-[:REQUIRES {condition}]->(Product)`  — e.g. "pay phone bill with this card", "pay rental with this card".
  In YAML the condition is the protection's `requires` text; the importer links it to the card that offers it.
- Import notes (`importers/import_all.py`): `(Product)-[:INCLUDES]->(Credit|Discount|Protection)` carries `source_url`,
  `as_of`, `needs_activation`; a Service's paying provider is the `provider_id` property (no edge); a file's top-level
  `provider` that only groups `providers:` (memberships, other_cards, streaming_direct) is not a node; a service defined
  in several files is one node, fields from the definition with a `source_url` win; nested YAML maps are flattened
  (`upgrade_bundle`) because Relate refuses map properties.

Duplicate = 2+ distinct paths from `(me)` to the same `Service`/`Protection` (or a SUPERSET_OF tier) where at least
one path costs money. Waste = cost of the redundant paid path(s), annualized.
Query form (decided Dec 5 after smoke tests): collect all paths per service (`MATCH p = ... *1..4 ... WITH s, collect(p)`),
not two path variables in one MATCH. The one-MATCH form drops path pairs that share a relationship (e.g. the same `HAS`
edge), so it would miss duplicates inside one provider. Keep only services where at least one route costs money, compute
annual waste, and mark the cheapest route as the one to keep.
Route cost (implemented Dec 5, `queries/q1_duplicates.cypher`): a route's cost is the `PAYS_FOR.monthly` on it x 12
(direct subscription or add-on taken); a perk included with a held product or provided by the employer costs $0 extra,
because the product is held for other reasons. Keep = cheapest route (ties: item id). The summary total counts each
redundant paid route once (Apple One duplicates Apple TV and Apple Music: $204, not $408). A redundant route that
reaches the service through SUPERSET_OF (I pay for a higher tier) wastes only the overlap: min(its cost, the lower
tier's retail price); a route's total waste is min(its cost, the sum of its overlaps). Protections overlap by `kind`
across two different held products (one card with trip insurance + trip delay is not an overlap) and are always
"covered twice, nothing to cancel". Each protection route shows its `coverage`. A dispatch_only protection is not a
route here (Dec 8): AAA Plus (covered) + Amex's hotline (dispatch only) is not "covered twice". The same holds for Q3
(cancelling AAA leaves roadside lost, not still covered by a hotline) and Q8 (coverage by kind).
Q2 statuses (`q2_unused_expiring.cypher`): not_activated | unused | partly_used | no_usage_logged (no Usage record for the
current period label: `2026-12`, `2026-H2`, `2026-Q4`, `2026`, `2026-03-10..2027-03-10`). "At stake" sums the first three; no_usage_logged is
listed but not counted. A credit whose only APPLIES_TO targets are products, bundles or services I don't hold (no HAS,
PAYS_FOR or CHOSE to it, and no held product/bundle INCLUDES/CONTAINS it) returns `needs` = those targets: core lists it
under `available_if_you_subscribe` with `needs_routes` (person → product → credit → target), not in `items` and not in
at stake (Dec 7: Alex's Peloton credit, Taylor's Walmart+ credit). A category target always counts.

## Today
`data/personas/alex.yaml` (the default person) sets `demo_today: 2026-12-05`; every persona file carries the same date. Every date-based query takes `$today`, defaulting to
`demo_today`, overridable with the `PERKGRAPH_TODAY` env var (YYYY-MM-DD).

## Scoring and mechanics (carried over from Tapin)
Relate has no GDS/APOC: these are Cypher patterns + aggregation, or small Python over query results.
- Keep/cancel score = sum of reasons, each a path and one plain-language sentence ("+$162 Apple TV you use",
  "−$204/yr duplicate via Verizon Apple One", "−$795 annual fee").
- Goal presets ($w weights): Save the most, Keep my favorites, Travel-heavy, Fewest products.
  Implemented Dec 5 (`queries/q7_keep_or_cancel.cypher` returns one row per reason with its path; `server/core.py`
  weighs and sums). Items: products held + bundles/services paid for. Not items: employer perks, and products of kind
  phone_plan, health_plan, library_card (their perks still count as routes everywhere).
  Reasons: fee (−annual cost), perk (+value x use; value = route's INCLUDES value_annual, else my bundle price split
  evenly over its services, else retail = the cheaper of retail_monthly x 12 and retail_annual; use = 1 for a favorite
  (effective strength >= 4), else min(1, effective_strength / 5); $0 when the route is the redundant one in Q1, or the
  perk is a lower tier reached by SUPERSET_OF), credit (+amount used in $today's calendar year, or in the current
  anniversary period for anniversary_year credits).
  Weights: fee, perk, credit scale those reasons; favorite and travel multiply perks, capped so a perk's weighted value is
  at most 2x its unweighted value (value x use); product is a flat penalty per item.

  | goal | fee | perk | credit | favorite | travel | product |
  | --- | --- | --- | --- | --- | --- | --- |
  | save_most | 1 | 1 | 1 | 1 | 1 | 0 |
  | keep_favorites | 0.5 | 1 | 1 | 2 | 1 | 0 |
  | travel | 1 | 1 | 1 | 1 | 2 | 0 |
  | fewest_products | 1 | 0.75 | 0.75 | 2 | 1 | 50 |

  Verdict: "price not listed" if the item's fee is unknown; else, with band = max($25, 5% of the item's annual fee):
  "not enough data" if a perk I use has no value AND score <= band (a missing value can only add, so it matters only
  when the score isn't already above the band; Dec 7); else "close call" if |score| <= band; else keep (score > 0) or
  consider cancelling. A "keep" with unvalued perks gets a $0 reason: "Keep, plus perks with no price in the data
  (<names>): they can only add to this". When two "consider cancelling" items are each other's only other
  route to a service I use (Peacock direct vs Walmart+), both get a $0 reason "Cancel one of these, not both".
  Dec 8: protections have no price in the data. The only held product that really covers a protection kind (coverage
  not dispatch_only) gets a $0 reason, one per set of dispatch-only products, e.g. "Your only roadside coverage that
  pays (American Express Platinum Card only dispatches); no price in the data, so this can only add". It counts like an
  unvalued perk I use: "not enough data" when score <= band (AAA Plus for Taylor, First Tech for Jordan), not
  "consider cancelling". Q7 lists every held protection as a `protection` row with {coverage, product_kind}.
- Usage fade: effective strength = strength × 0.5^(days_since_last_used / 90) → "You pay for Max but haven't used it
  in 74 days." Logging a use strengthens USES (+1, capped) and resets last_used (Hebbian).
- Perk calendar rhythm (Director): peaks at half-year resets (Jun 30, Dec 31), renewals, FSA/stipend deadlines and
  life events; quiet otherwise. nudge_style decides timing (early / monthly check-in / just tell me).
- Stretch: unused perks one Category hop from what you already use (you pay for Peloton → insurer gym discount).
- Gentle streaks for monthly credits ("Lyft credit used 5 months running"); celebrate, never threaten.
- Your perk year (Wrapped): saved, used, left on the table.

## Agent ("Ember" — one agent, four jobs; same companion pattern as Tapin)
AI does language, the graph does facts; every claim carries its path. Never cancels, buys or sends anything: drafts only.
- Intake: read a pasted benefits guide, plan page or welcome email → propose Stipend/Service/Protection/Credit nodes
  for the user to confirm (local only) → re-run duplicates/expiring.
- Watcher: weekly brief (activate, use-by, renewals, money found), timed by nudge_style.
- Advisor: "Am I covered if I rent a car in Hawaii?", "Should I keep Walmart+?" — answers with paths.
- What-if: question 8, including "try this Stack on my graph".
UI: Ember orb on every screen (44px, "Ask Ember": opens Ember with a short intro). One nudge bubble per browser
session, on the first screen shown (after the tour, if it opens); it collapses to the orb after 8 s, on the first scroll or on close, and never
returns that session. Motion only when prefers-reduced-motion allows it.
Demo person switcher (sidebar; a row under the links on narrow screens): Alex (default), Jordan, Taylor from
`data/personas/`; kept for the session, linkable with `?person=`. Every read API call takes an optional `person`.
Onboarding tour (Dec 7, replaces the first-run welcome): a modal card (max 560px, radius 24, dimmed backdrop), "Step n of
4", Skip tour, progress dots, Back / Next, last "Start exploring". 1 "Every number has a path" (the person's top
paid-twice routes), 2 "Ask Ember why" (a sample Ember bubble from the same duplicate; Ember's gradient only there),
3 "Try another person, or a what-if" (person chips + "What if…", which jumps to Home's What if…), 4 "Find your way"
(Dec 9: the sidebar grouped by question: What do I do now? Home, Full plan · Where am I wasting money? Paid twice,
Keep or cancel, Cancel ripple · What's about to lapse? Use it or lose it, the trip · See the connections: Your graph ·
Add my own: Add a benefits guide; one line each, each a link). Once per browser (localStorage `pg_tour_done`: `1`
when finished, `skipped` when closed early; until finished Home shows "New here? Take the 1-minute tour"). Every
screen header carries the one question it answers (SCREENS `q`). First visit to Your graph and Cancel ripple: a
dismissible "How to read it" line (localStorage `pg_hints_done`). In try/catch; sidebar "How it works" reopens it. Esc = skip, Tab stays in the card,
focus returns to the page heading (or "How it works"). The nudge bubble and its 8 s wait until the tour closes.
Add to calendar (Use it or lose it, trip): one .ics (RFC 5545, all-day events) of the API's lapses, resets,
renewals and the trip, each naming its path and source; made in the browser, so it works on the static copy.
Layers: (1) MCP tools for Claude Desktop/Code — core demo, no key needed; (2) optional in-app chat with a model key from
env (README names provider, model, where to enter key; video shows it working). Layer 2 (Dec 7):
- `server/ember_llm.py`, official `anthropic` Python SDK (pinned). Key only from env `ANTHROPIC_API_KEY` (never logged,
  sent to the browser or written to disk); model from env `PERKGRAPH_MODEL`, default `claude-sonnet-5-5`. No refusal
  fallback (Dec 8): the named model always answers; a refusal is one plain sentence.
- `GET /api/ember_status` → `{llm, model}` (llm true only when the key is set). `POST /api/ember_chat {person,
  messages: [{role, content}]}` → `{answer, tools_called: [{name, input}], paths, ids}` (ids feed the page's source line).
- Tool-use loop over read-only registry entries only: summary, my_perks, duplicates, expiring, cancel_ripple,
  best_setup, am_i_covered, product_value, keep_or_cancel, what_if, what_if_summary, plan_event (event id only, never
  creates), graph_view (read-only), weekly_brief, run_cypher (`$person` bound). confirm_perks, log_usage, propose_perks and plan_event creation are
  never offered; a call to any other name is refused. Every call gets the request's person.
- System prompt = the MCP INSTRUCTIONS + "the person is a synthetic demo persona". Limits: 6 tool rounds, max_tokens
  1024, last 10 messages of ≤ 2,000 chars each, 60 s overall; tool calls go through the worker queue. Errors return a
  plain message ("Ember couldn't reach the model"), no stack traces. 127.0.0.1 only.
- Dec 8: the page-chat note asks for at most ~120 words (one direct sentence, then up to 4 short bullets), the
  person's name or "you", no not-financial-advice line and no paths as text (the panel shows both); it overrides the
  MCP INSTRUCTIONS on those points. The answer bubble renders only blank-line paragraphs, **bold** and "- " bullets,
  as DOM nodes (never innerHTML); everything else stays text. Sources under an answer: one entry per domain (first
  label, date span), the first 4, then "and N more", which expands in place.
- Dec 8: live Intake. `POST /api/ember_extract {person, text}` (503 without a key, same plain errors as ember_chat).
  `ember_llm.extract`: text ≤ 20,000 chars; the model gets the person's sources (held products, WORKS_AT/MEMBER_OF
  providers) as the only allowed `from` ids and returns `{items: [...]}` through structured output
  (`output_config.format`, json_schema) in the propose_perks input shape (type, name, from, amount, period, kind,
  category, coverage, limit, needs_activation, use_by, conditions, requires, quote). No tools are offered (forced tool
  use is not available on Sonnet 5.5, and the model must not reach any write tool). The server keeps at most 30 items,
  drops items whose quote is not in the text (whitespace normalized), calls propose_perks itself (items it rejects are
  dropped with the reason, the rest proposed) and returns {ok, items, proposal (preview, proposal_id, questions,
  warnings), dropped_no_quote, dropped_invalid, dropped_over_limit}. Page (#/add-guide, only when ember_status.llm):
  "Paste your own" + "Ask Ember to read it" for any person (the sample stays Alex's); questions one at a time (yes
  links the item to existing_id and re-proposes), then the preview; only "Save to my graph" calls confirm_perks.
- Dec 8: Intake fixes.
  - Same-category questions (propose_perks) only when plausibly the same thing: difflib ratio ≥ 0.6 on lowercased
    names, or a shared distinctive word (stop words such as membership, plan, service, plus, perks ignored), or a
    narrow category (fitness, wellness) where it is the only service the person uses there. One question per item
    (best match), at most 3 per proposal. AAA "Travel advisors" vs Capital One / Centurion Lounges: no question; the
    Northwind gym still asks.
  - A Credit/Discount/Stipend naming several categories ("dining, entertainment, travel, and shopping", or
    `categories: [...]`) APPLIES_TO each existing one; names with no existing category are skipped with a warning
    (a single new name still creates its category). A Service keeps one category. `new_categories` lists the
    categories a save would create.
  - ember_extract: when most items come from one product the person holds and its name is in the text, `about`
    names it and the page says "These are AAA Plus perks, which Taylor already has. Saving adds the ones missing from
    the graph." Items that product already INCLUDES (same label, and the same protection kind or a plausibly same
    name) go to `already_in_graph` and are not proposed.
  - Preview for people: the perks with their quotes, then one plain summary ("3 perks from AAA Plus: 1 discount,
    2 services. New category: identity protection."); the raw create lines and per-item notes sit in a closed
    "Technical details". No ids or code font outside it.
- Dec 8: one price-date phrase from the data, "Prices read <earliest as_of> – <latest as_of>" (Full plan and sidebar).
  Best setup card with no drops: "Nothing to drop." plus each kept_to_avoid_losing reason.
- Page: on load it calls ember_status. llm true → the panel's "Ask a follow-up" box is a real chat (Send, Enter,
  "Ember is checking your graph…", answers in the soft bubble with "Called <tools> on graph.rl" under each); the
  instant "Ask Ember why" answers stay as they are and a follow-up continues from them. llm false or static →
  unchanged ("Copy for Claude Code") plus "Run make serve with ANTHROPIC_API_KEY set to chat with Ember here."
  `make export` never calls the model.

## Community Stacks
A Stack = a shared product combo + tips, anchored to the same Product/Service/Credit nodes as your graph, so it can be
matched (question 10) and tried (question 8). Hackathon scope: read-only feed of labeled example Stacks from
`data/stacks.yaml`, with "Try on my graph". Real posting, accounts and moderation are roadmap.

## Architecture
One Python process owns `graph.rl` (single writer). One worker thread inside it holds the only Relate connection; every
HTTP and MCP request is put on a queue and executed by that thread, so reads and writes (Intake, `log_usage`) never
contend for the store lock. (Smoke tests: while a writer handle is open, Relate refuses any other handle, even read-only
in the same process.) The process serves MCP itself; `relate serve --mcp` is not used while the app runs.
`run_cypher(query)` runs inside a transaction that is always rolled back, appends `LIMIT 100` when the query has no
LIMIT, and rejects queries with unlabeled node patterns.
Implemented Dec 5 (`server/main.py`, `server/api.py`): `python -m server --http PORT` (make serve) and/or `--mcp`
(stdio, launched by Claude Desktop, optionally with `--http` so the same process serves the page). One registry in
`server/api.py` backs both: HTTP `GET/POST /api/<name>` on 127.0.0.1 and MCP tools (Python `mcp` SDK 2.x, `MCPServer`):
`summary()`, `my_perks()`, `duplicates()`, `expiring(days)`, `cancel_ripple(product)`, `best_setup(goal?)`,
`am_i_covered(kind, context?)`, `product_value(product)`, `keep_or_cancel(product?, goal?)`, `what_if(add[], remove[])`,
`plan_event(event? | kind, start, end?, place?, categories[])`, `weekly_brief()`, `run_cypher(query, params?)`,
`propose_perks(items)`, `confirm_perks(proposal_id)`, `log_usage(item, amount?, date?)`.
The MCP server passes Ember's rules as `MCPServer(instructions=...)` (`server/main.py` INSTRUCTIONS): answer only from
tool results and cite each finding's path; Intake always calls propose_perks, shows the preview, and confirms only after
the person says yes; never claim to cancel, buy or send anything; findings are informational, not financial advice.
- Dec 9 (review items #2, #4, #6, #11; read-only, existing queries): `summary` adds `save_breakdown` (best_setup's
  drops split into paid twice = a Q1 redundant item, barely used = the rest, less replacements; Home and Full plan
  say "$648 = $360 you pay twice + $300 for things you barely use (…) − $12 to keep iCloud+ 50GB on its own") and
  `credits_toward_what_you_pay` (Q8 credit rows with no change, with Q2's status now). With nothing to save the
  headline is "Use $495 by Dec 31" (no "Save $0/yr"). Home's idea with nothing paid twice: an at-stake credit that
  pays for something the person pays for ("Your card already pays for this": Taylor → Amex Platinum → Uber One
  credit → Uber One vs Taylor → Uber One, $119.88/yr), else the largest lapsing credit. What if… on a person with no
  examples says "Examples from Alex and Jordan". `cancel_ripple` adds `flips_to_paid` (a still-covered service whose
  Q1 keep route went with the item, so only paid routes remain) and `trip` (Q9 checklist protections and credits
  from the item that are lost); Cancel ripple's chips add every held card and membership (`holdings.kind`).
  Paid-twice waste is brick, "not enough data" names the perks with no price, function names stay in the Ember
  panel and the Cypher box, and the static banner has one date (the demo date).
- Full plan headline is two numbers, never summed: "Save $X/yr" (best setup saving) · "Use $Y by <date>" (Q2 `due_total`:
  at stake AND lapsing within 30 days; date = latest deadline among those. Decided Dec 10: a not-activated perk with a
  later deadline is listed under activate, not counted. See "Build your setup".)
- Intake is two tools: `propose_perks` validates agent-extracted items (type Service|Stipend|Credit|Discount|Protection,
  name, from = a product I hold or my employer/membership provider, plus type-specific fields: amount + period for
  Stipend/Credit, kind for Protection, category for a new Service) and returns a preview + proposal id; it writes
  nothing. A Service matching an existing id or name is linked, not duplicated. `confirm_perks(proposal_id)` (single use)
  writes it in one transaction, MERGE on id, `source = 'user'` on nodes and relationships, then re-runs duplicates and
  expiring. Changed Dec 6: it also appends the proposal (its node/link ops) to the gitignored
  `private/user_perks.yaml` (`PERKGRAPH_USER_PERKS` overrides the path); `importers/import_all.py` replays that file
  when present (source='user'; `--user-perks PATH`), so `make graph` keeps user perks. A user node whose id now belongs
  to curated data, or a link with a missing endpoint, is skipped with a warning. A graph.rl built with that file holds
  the person's own perks and must not be committed (the importer says so).
- Intake rule (Dec 6, in the MCP instructions and `propose_perks`): benefit text saying the employer covers or provides
  a membership or service itself (not a cash allowance) is a Service the employer PROVIDES, not a Stipend; a Stipend
  whose `quote` says so (and names no money) is rejected. For a new Service, any service in the same category that I
  USES or PAYS_FOR comes back in `questions` ("Is your current Neighborhood gym membership the same as the Partner gym
  membership from northwind_labs?"); on yes the agent re-proposes with `id` = that service, which links it (e.g.
  linking `local_gym_membership` makes it a $540/yr paid duplicate: employer route $0 vs $45/mo direct).
- Intake categories (Dec 6): `propose_perks` maps a category to an existing Category before it would create one:
  exact id, then `CATEGORY_ALIASES` in `server/api.py` (gym → fitness, meditation → wellness, food delivery →
  delivery, ...), then name match (plural, `<id>_...` prefix, close spelling via difflib, cutoff 0.8). A mapped
  category is reported in `warnings` and the preview ("category fitness (you said 'gym')"); a new Category is created
  only when nothing is close, and the preview says "new category: nothing close exists". Linking an existing curated
  service never adds a category edge to it. The MCP instructions also say: for every factual question call a tool
  again; never answer from an earlier tool result.
- Category is an edge, not a property: every Service (provider data and persona `synthetic_services`) gets
  `(s)-[:IN_CATEGORY]->(c:Category)`; there is no `s.category` property. Read it with
  `MATCH (s:Service)-[:IN_CATEGORY]->(c:Category)`.
- `log_usage(item, amount?, date?)` (Dec 6): a Service → `(me)-[:USES]->(s)` strength +1 capped at 10, `last_used` =
  date (never moved backwards; MERGE creates the edge with source='user'). A Credit (of a product I hold) or Stipend
  (from my employer) → `amount` (required) added to the Usage row for date's period (Q2 labels: `2026-12`, `2026-H2`,
  `2026-Q4`, `2026`, anniversary `<start>..<end>` from HAS.renews_on; other periods use the year), MERGE on
  `usage:<person>:<id>:<period>` with `(me)-[:LOGGED]->(u)`, new rows source='user'. Date defaults to `$today`; future dates are refused.
- `plan_event` (Dec 6): an `event` id reads that LifeEvent as before; with no id, kind (trip|move|new_job|baby|
  big_purchase), start, end (default start), place and categories (existing Category ids) MERGE a LifeEvent
  `user_<kind>_<place>_<yyyymmdd>` (source='user') with PLANS and IN_CATEGORY, then return its checklist.
- Every write (confirm_perks, log_usage, plan_event) runs on the worker thread, through the same queue as reads.
- `run_cypher`: one statement; every node pattern labeled (or bound with a label earlier); variable-length bounded;
  `LIMIT 100` appended when missing; executed with autocommit off and always rolled back (Relate connections default to
  autocommit on, so this is explicit).
- weekly_brief window by nudge_style: early 45 days, monthly_checkin 30, just_tell_me 14; renewals come from
  `queries/renewals.cypher` (HAS.renews_on rolled to the next anniversary).
- Not built yet (spec'd earlier): `add_product`, `stacks`, `try_stack`. log_usage and created LifeEvents live only in
  `graph.rl` (not in `private/user_perks.yaml`), so `make graph` drops them.
Curated provider data lives in `data/providers/*.yaml` (one file per provider, each perk with source_url + as_of);
importer MERGEs into graph.rl. Synthetic personas in `data/personas/*.yaml` (one person each; Alex is the default); example Stacks in `data/stacks.yaml`.
What-if never writes to graph.rl: it computes over query results in Python with the hypothetical holdings.

## UI (one page)
Hearth palette: paper #FAF7F2, ink #1C1917, savings green #17704A, deadline amber #9A5600, problem brick #A12D1E.
Ember's coral→amber gradient appears only on the orb, the short nudge bubble and the "Ask Ember" dots; Ember's answers
(side panel, Intake, tour step 2) are ink on #FDF1EA (15.9:1) with a 4px gradient bar on the left. Buttons are solid ink.
Ember panel: a full-height column (100dvh): header, the answer and its path scroll, "Ask a follow-up" pinned at the bottom.
Type: Bricolage Grotesque (display) + DM Sans (body), tabular digits. Mockups: `docs/design/`; `web/` implements them.
Plain-language findings first; path on the card, Cypher behind a closed "Cypher" toggle on every finding card (Dec 9:
the query file, the params the card used, MATCH lines highlighted, comments muted, and the `relate --database ./graph.rl
--read-only` line to copy; `CYPHER_PARAMS` in web/app.js lists each file's parameters and tests/test_web.py checks it).
Your graph (Dec 9) opens on a Paid-twice focus (only the paid-twice routes, drawn on their own; "Show everything" next);
phones open on its List view; the side note sits under the graph below 1440px so pills never clip; a "you → service"
edge passes between source pills. Narrow screens: the nav wraps (all 9 links), Keep or cancel's Why opens under the row.
Home (`#/`, Dec 7; max 1100px): eyebrow "<person> · synthetic demo person · <today>", 52px headline "Save $X/yr. Use $Y
by Dec 31." (summary's numbers, green/amber), a lede; one idea card ("The same thing, two ways": the top paid-twice item
as keep vs paid route, "That second route costs $N/yr", Ask Ember why; no duplicates → "Use it before it resets" with
the largest lapsing credit); three doors (Paid twice $/yr + count, Use it or lose it at stake + count lapsing, Plan a
trip name + perks count, hidden with no trip); What if…; ink "See your full plan" → `#/plan`; one source line.
What if… (Q8): three example cases computed by `core.what_if` through `api.whatif_examples` (WHATIF_EXAMPLES in
`server/api.py`: alex − verizon_unlimited_plus, alex + amex_platinum, jordan − disney_hulu_ads), exported as
`web/data/whatif_examples.json`; Home shows the person on screen's cases (buttons name the change), or all three
naming their person when none are theirs; tiles Cost per year (net_cost change; fees less credits netted; unpriced items named) /
You'd lose (services_lost with USES.freq) / New overlaps (duplicates_added). Live only: "Try your own" (`holdings`:
what the person HAS or PAYS_FOR, plus products they don't hold; `what_if_summary`); static: "Run locally to try your own".
Rules unchanged; never writes.
Your graph (`#/graph`, Dec 9; sidebar link after Full plan; Home's idea card links to it: "See the whole graph →"):
the person's own graph as one picture. Data: `api.graph_view(person)` → `{person, nodes: [{id, label, name, kind,
held, coverage?}], edges: [{from, to, type, cost?, via_product?, choice_group?, chosen?}], dropped: {discounts, not_held, over_cap}}`,
read-only, in the REGISTRY, the MCP tools and Ember's read tools, exported per person by `make export`. Nodes: the
Person; sources = what they HAS (cards, plans, memberships), PAYS_FOR (bundles, and services paid directly that no other
source gives), WORKS_AT (employer), MEMBER_OF (library); what those INCLUDES / CONTAINS / PROVIDES (services,
protections, credits, stipends, discounts). A service paid directly that another source also gives sits with what
they give, reached by a PAYS_FOR edge from the person (Peacock: direct + via Walmart+). A pick-one INCLUDES
(choice_group) counts only for the CHOSE pick: the others are `held: false` ("not chosen"). `cost` = PAYS_FOR monthly
× 12 ($/yr); `via_product` names the product an add-on is billed through. At most 80 nodes: not-held items go first,
then discounts, then the rest beyond the cap (`dropped` counts them). `kind`: person | card | plan | membership |
employer | library | subscription | service | protection | credit | stipend | discount.
Layout (vanilla JS + SVG, no libraries; works on the static copy): fixed columns left to right, person → sources
(cards, plans, memberships, employer, library, subscriptions) → what they give, grouped Services / Protections /
Credits & stipends / Discounts (Dec 9 polish: crossing minimisation, `graphOrder` in web/app.js. The left layer is
the sources plus one pass-through slot per service paid directly. Barycenter sweeps run both ways, at least 6 and
until stable, then adjacent swaps, and the order with the fewest crossings wins. Items in a group with the same
sources stay together. Every order of the groups is tried and the fewest-crossings one is drawn, headings kept.
Source edges leave from one exit line past the widest source pill, and the right column sits 150px beyond it, so
no edge runs under a pill. Alex, Show everything: 203 → 109 crossings; Taylor 34 → 15); curved edges; Route-style pills (buttons,
keyboard focus). Highlights come from the same API results as the other screens, never recomputed: Paid twice
(`duplicates.paid`: each keep route green, each paid route brick, both bold; the service says "paid twice", the paid
source "paid $N/yr"), Use it or lose it (`expiring?days=30` items with an at-stake status: amber ring + "use by <date>"),
roadside `coverage: dispatch_only` edges dashed with "dispatch only" on the pill and in the edge's title. Filter chips
All · Paid twice · Use it or lose it · Protections fade everything else to 15%. Clicking a node opens a side note:
name, each route that reaches it as text (as in "The path behind this"), source + as_of (`nodes`), and "Ask Ember why"
for a paid-twice or lapsing item (the same answer as Home / Use it or lose it). "List view" shows the same routes as a
nested list. Colour is never the only label; narrow screens scroll the picture sideways inside its card.
Screens (priority):
- MUST (built): Full plan (`#/plan`, formerly Summary: "Save $648/yr · Use $2,230 by Dec 31": best setup saving · at stake, two numbers never summed), Duplicates (each with both paths + annual cost),
  Use it or lose it (deadline timeline), Cancel ripple (pick a product → lost vs still-covered),
  Keep or cancel (score with reasons + goal switcher), Paste benefits guide (Intake), Hawaii trip (life event
  checklist), Ember side panel (orb → answer with its path and sources).
- SHOULD: What-if (before/after), Weekly brief, Your perks (grouped by source),
  "Am I covered?" checker, Your perk year (Wrapped).
- COULD: Stacks feed (example stacks, match %, "Try on my graph"), Product value vs fee chart. (Graph visualization: built Dec 9 as Your graph.)

## Build your setup (Dec 9; live only)
A real person enters their own setup and gets every screen for themselves. `#/setup`, sidebar "Build your setup",
and Home's "Use your own setup" (or "Switch to your setup" once saved). The static copy shows the screen with "Run
locally to build your own (make serve)" and nothing to fill in.

Flow (one screen, four numbered parts; each appears as the one before it has an answer):
1. **Pick what you have.** A searchable checklist from `api.setup_catalog()`, built from graph.rl. Groups:
   - **Cards:** Product kind `credit_card`.
   - **Phone plan:** `phone_plan`, one at most. Under the plan, "Which add-ons did you take?" lists its ADD_ON
     targets with their monthly price.
   - **Memberships & plans:** `membership`, `health_plan`, `library_card`. A pick-one perk (INCLUDES
     `choice_group`, e.g. Walmart+) asks "Which did you choose?". A product's own ADD_ONs (Prime Video Ultra) are
     asked the same way as the plan's.
   - **Streaming & subscriptions:** Bundles with a `monthly_price`, and Services with `retail_monthly` /
     `retail_annual`. The price comes from the data and is shown.
   - **Employer:** Provider kind `employer`; only the synthetic Northwind Labs, labelled synthetic.

   Synthetic products and services are left out, except the employer.
2. **How often do you use these?** One row for each service your picks give you (INCLUDES, CONTAINS, PROVIDES, the
   chosen pick only, plus each direct subscription): daily / weekly / monthly / rarely / never. A blank row means no
   USES edge (counts as not used).
3. **Used any of it this year?** (optional). Only for credits and stipends with `period: annual` and an amount:
   none / some / all, plus "not activated yet" when the credit needs activation.
4. **Preview, then save.** `setup_person(..., dry_run=true)` returns "Doubletake will add you with N products, M
   services, K usage answers" and the lines it would write. "Save my setup" calls it for real.

Write: `api.setup_person(name?, items, uses, credits, dry_run=False)`. POST only (the HTTP server refuses GET for
writes). A page tool: not an MCP tool, so Ember never creates or changes a setup.
- `items`: product, bundle, service or employer ids, or `{id, add_ons: [target ids], choices: {choice_group:
  service id}}`.
- `uses`: `{service id: freq}`.
- `credits`: `{credit or stipend id: none|some|all|not_activated}`.

Every id is checked against the catalog, and every value against its enum; anything unknown is refused with a
message and nothing is written. One transaction:
1. Delete every `source='user'` edge from `(:Person {id:'you'})`, and its `usage:you:*` Usage nodes.
2. MERGE `Person {id:'you', name: name or 'You', synthetic: false, source: 'user', is_me: false, goal: 'save_most',
   nudge_style: 'monthly_checkin'}`.
3. MERGE these edges, all `source='user'`:
   - HAS → Product (cards, plan, memberships);
   - PAYS_FOR → Bundle | Service, `{monthly}` from `monthly_price` / `retail_monthly` / `retail_annual/12`;
   - an add-on: PAYS_FOR `{monthly: ADD_ON monthly_price, via_product, via: 'add_on'}`;
   - CHOSE `{choice_group, via_product, since: today}`;
   - WORKS_AT → Provider;
   - USES `{freq, strength, last_used}`;
   - ACTIVATED;
   - LOGGED → Usage `{id: usage:you:<credit>:<year>, period: <year>, used_amount}` -OF-> Credit | Stipend.

The "Use $X by <date>" headline (decided Dec 10) counts only at-stake items (not activated, unused, partly used)
whose deadline is within the 30-day window: Q2's `due_total` / `due_by`, the same items Use it or lose it leads with.
The nav badge, Home's Use-it door and Full plan's tile show the same number. A not-activated perk with a later deadline
(Apple Music through Sapphire Reserve, resetting next June) stays listed on Use it or lose it under activate, not in
the headline. `at_stake_total` (every at-stake item in the response) is unchanged for agents and the 120-day view.
`use_by` shows its year if it isn't this year; summary returns `today` for that.

Usage scale (strength, days before today for `last_used`): daily 8, 1 · weekly 5, 4 · monthly 3, 20 · rarely 1, 100 ·
never 0, none.

Activation is inferred, never asked:
- a service that needs activation and that you use (not never) gets ACTIVATED `{via_product}`;
- a credit answered some, all or none gets ACTIVATED; "not activated yet" doesn't.

Credit amounts: some = half the amount, all = the amount, none = 0.

Re-running replaces your setup. Your setup never touches curated data or the demo people. The same ops (resolved,
with labels) are kept in `private/user_perks.yaml` under `setup:` (one entry, replaced on each save). The importer
replays them with `source='user'` on `make graph`, skipping any op whose endpoint no longer exists.
`api.remove_setup()` (POST, behind a confirm in the page) DETACH DELETEs `you` and its Usage nodes and drops
`setup:` from the file. `make reset` deletes the file, so it removes the setup too.

After saving:
- `people` lists You first (`synthetic: false`), and the page picks You by default while it exists. Because the
  server's default person is still `core.me()` (Alex), the page passes `person=you` explicitly.
- Every screen already takes `person`.
- Copy that says "synthetic demo persona" reads "your own setup" for You.
- Cancel ripple's chips for You: everything you hold or pay for.
- Your setup has no trip, so the trip link stays hidden.
- Dates use the demo today (`core.today()`), the same as the rest of the page.

Privacy copy on the screen:
- It stays in graph.rl (and `private/user_perks.yaml`) on this computer, and nothing is sent anywhere.
- Ember's model chat is separate and only runs with a key.
- Only WHICH products you hold, and how often you use them: no account numbers, balances or identifiers. The
  optional name is a nickname for the switcher.

Export and publish:
- `make export` exports synthetic people only: it deletes every non-synthetic Person (and its Usage) in its
  temporary copy of graph.rl before reading, so no response can include `you`.
- `make pages` refuses while `private/user_perks.yaml` exists (as before). It also refuses when graph.rl holds any
  `source='user'` node or edge (`scripts/export_web.py --check-public`).

## Demo persona & story (2-min video)
Two more synthetic people (Dec 7), only from curated products, each with a real finding: Jordan, a student
(First Tech no-fee card, Spotify Premium Student, Disney+ Hulu bundle → Hulu paid twice, $155.88/yr) and Taylor, a
frequent traveler (Amex Platinum, Venture X, Uber One, CLEAR+ → the Amex Uber One credit, not enrolled, $120 lapses
Dec 31). Alex stays the default and the story below.
"Alex, marketing manager, holds Sapphire Reserve + Verizon Unlimited Plus with Apple One and Disney perks + Prime +
Costco + Walmart+ (picked Peacock) + Kaiser + a San José library card, and pays Netflix, Peacock, Spotify and a gym
directly; the (synthetic) employer gives a $50/mo wellness stipend, learning budget and FSA." (`data/personas/alex.yaml`)
Expected findings: Peacock paid twice (Walmart+ pick + $12.99/mo direct); Apple TV/Music via Chase AND Verizon Apple
One (cancelling Apple One would lose iCloud+ 50GB, which Alex uses daily: cancel ripple shows it; best setup replaces it
at $0.99/mo); StubHub and dining credits ($150 each) + wellness stipend + $750 learning budget + $1,100 FSA lapse Dec 31;
Peloton credit never activated (needs a Peloton membership Alex doesn't have, so listed as available if you
subscribe, not at stake); Disney bundle and Spotify fading (90+ days unused); $160 travel credit resets Mar 10,
two days before the Hawaii trip.
1. Full plan: "Save $648/yr · Use $2,230 by Dec 31" (best setup saving · at stake; never summed).  2. Duplicate: Apple TV + Apple Music via Sapphire Reserve AND Verizon Apple One (path shown).
3. Use it or lose it: StubHub $150 half-year credit + FSA balance + wellness stipend before Dec 31.
4. Paste employer benefits guide → Ember (Intake) adds perks → new duplicate appears (gym discount vs paid gym).
5. Keep or cancel Verizon Apple One: score with reasons (−$204 fee, +$51 iCloud+, Apple TV/Music "also via Sapphire
   Reserve"); switch goal save_most → keep_favorites: "consider cancelling" (−153) → "close call" (0).
6. "Hawaii trip in March" → checklist: use the $160 travel credit before it resets Mar 10 (a fresh $300 covers the
   trip), Priority Pass, The Edit, rental car covered by Sapphire Reserve (primary, $75k: decline the rental
   company's collision insurance, pay with the card), trip delay/lost luggage; pay with Sapphire Reserve.
7. Best setup (save_most): drop Peacock direct, Apple One (replace iCloud+ at $11.88/yr), Disney add-on, Spotify;
   keep Walmart+ (last route to Peacock): $648/yr. (If built) Example Stack → "Try on my graph" → What-if.  8. With/without graph comparison.
9. Close: "Everything you're entitled to. One private file."

## Judge experience
`make graph` · `make demo` (prints all findings with paths) · `make serve` (page + MCP). Pinned Relate version.
One pytest per core question (fixed persona). README: GIF, try-in-60-seconds, schema diagram, questions + Cypher,
storage mode + why (single file, private, portable), what the graph models, where data lives, data freshness (`as_of`),
not-financial-advice note, AI tools + paid-service disclosure, license, `relate` topic.

## Rules for code (same as project rules)
MERGE on stable `id`; `$parameters` only; commit in batches; one connection per thread; single writer then serve;
label nodes, bound var-length paths, LIMIT agent reads; no secrets in repo.

## Build order
1. Sat Dec 5: Relate smoke tests (MERGE, var-length `*1..4`, SHORTEST 1, reduce(), properties on rels in WHERE,
   multiple path matching for duplicates); repo skeleton; curate ~4 providers (Sapphire Reserve, Verizon, Apple One,
   Disney Bundle) with source_url/as_of.
   DONE early on Sat: all 11 provider files + `data/persona.yaml` (validated by `make check`).
2. Sat PM / Sun: importer; queries 1–3 and 7 (keep/cancel score, goal presets, usage fade) + tests.
3. Mon: queries 4–6, 8 (what-if), 9 (life event); single process HTTP + MCP tools; Ember's four jobs in Claude Desktop
   (Intake, Watcher, Advisor, What-if); `make demo`. If time: `data/stacks.yaml` (3–5 labeled example Stacks) + query 10.
4. Tue: page (MUST screens, then SHOULD, then Stacks feed if query 10 landed); README. Feature freeze tonight.
5. Wed: polish, video, Devpost draft. Thu: buffer; submit before 6 PM.
Cut order if behind: Stacks feed → Wrapped → Weekly brief screen (keep the MCP tool) → Life event → What-if UI (keep tool).

## Out of scope (README roadmap)
"Build your setup" (catalog checklist → read-only results for those holdings; deferred Dec 7 for the freeze),
Bank/card account linking, automatic usage detection, auto-cancel, multi-user households, live price tracking,
credit-union "member perks value" white-label version, real community posting (accounts, moderation, referral-link
policy), freshness-checker agent that re-reads each source_url and flags changed perks.
