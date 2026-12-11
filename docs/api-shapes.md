# API response shapes (for the web page)

Captured on 2026-12-06 from `make serve` against the committed `graph.rl` (demo persona Alex, today = 2026-12-05).
Each block shows the keys and the first item of each list, with one example value. Regenerate by curling
`http://127.0.0.1:8765/api/<name>`. All GETs below are read-only; `propose_perks` writes nothing; `confirm_perks`
writes (source='user').

## What each screen uses

| Screen | Calls |
| --- | --- |
| Nav badges | `duplicates` (annual_waste_total), `expiring?days=30` (at_stake_total), `plan_event?event=hawaii_trip_2027` (start) |
| Home | `summary`, `duplicates`, `expiring?days=30`, `plan_event`, `weekly_brief`, `whatif_examples`; live only `holdings`, `what_if_summary?add=&remove=` |
| Your graph (`#/graph`) | `graph_view`, `duplicates`, `expiring?days=30`, `nodes` (source_url, as_of in the side note) |
| Full plan (`#/plan`) | `summary`, `duplicates`, `expiring?days=30`, `expiring?days=120`, `best_setup`, `weekly_brief`, `plan_event`, `my_perks` (count of sources), `nodes` |
| Paid twice | `duplicates`, `nodes` (names, `source_url`, `as_of`); every finding card's Cypher toggle: `query_text?file=<q1…q9>` (loaded when opened) |
| Use it or lose it | `expiring?days=30`, `expiring?days=120`, `nodes`; Add to calendar also `renewals?days=365`, `plan_event` |
| Keep or cancel | `keep_or_cancel?goal=<save_most, keep_favorites, travel, fewest_products>`, `nodes` |
| Cancel ripple | `holdings` (chips: the person's paid items plus every held card and membership), `cancel_ripple?product=<each chip>`, `best_setup`, `nodes` |
| Hawaii trip | `plan_event?event=hawaii_trip_2027`, `am_i_covered?kind=rental_car`, `am_i_covered?kind=travel`, `nodes` (place, end); Add to calendar as above |
| Add a benefits guide | `sample_guide`, POST `propose_perks`, POST `confirm_perks` |

## Gaps the page fills with read-only adapters in `server/api.py` (core.py and queries/ unchanged)

- Every `route` / `lost_routes` / `remaining_routes` is a list of node **ids**, not names. `GET /api/nodes` returns
  `{nodes: {id: {label, name, source_url?, as_of?, synthetic?, ...every property}}}` for all named nodes, so the page
  can show names and source lines. It also returns `paid_add_ons: {target id: {product, target, monthly_price,
  source_url, as_of, ...every ADD_ON property}}` for each add-on the person pays for through a product
  (`PAYS_FOR.via_product`): the page cites that add-on's `source_url` / `as_of` for the target instead of its own page.
- `duplicates`, `keep_or_cancel`, `cancel_ripple`, `expiring` and `plan_event` carry no `source_url` / `as_of`; the
  page looks them up in `nodes` for the products, bundles, credits and services on each route. Providers and
  Stipends have no `source_url` (the employer is synthetic), so their source line comes from `synthetic`.
- `plan_event` returns `start` but not `end`, `place` or `kind`: read from the LifeEvent in `nodes`.
- `GET /api/query_text?file=q1_duplicates` returns the Cypher file behind a card's "Cypher" toggle; `make export` writes one
  per `queries/*.cypher`.
- `GET /api/sample_guide` returns the demo benefits text (`data/demo/northwind-benefits.txt`) for Intake.
- Every read endpoint takes an optional `person=<id>` (default: the `is_me` Person, Alex); an unknown id is a 400.
  `GET /api/people` returns `{people: [{id, name, role, synthetic, is_me}]}`, the default first. The page adds
  `person` only for someone other than the default, so the default's requests and exported files are unchanged.
- `GET /api/whatif_examples` returns `{examples: [{id, person, add, remove, label, ...what_if_summary}]}`: Home's three
  cases (`WHATIF_EXAMPLES`), each `what_if_summary` of it, exported as `web/data/whatif_examples.json`.
- `GET /api/what_if_summary?add=<id>&remove=<id>` (each repeatable, `person` optional) returns `{person, add, remove,
  label, unknown_ids, cost_per_year: {change (net_cost.change), gross_change (annual_cost.change), credits: [{name,
  netted, route}], unpriced: [changed ids with no price]}, lose: [{name, freq, last_used, used}], new_overlaps: [{id,
  name, keep, redundant, annual_waste}], what_if: <core.what_if output, unchanged>}`. Read-only.
- `GET /api/holdings` returns `{held: [{id, name, label, kind}] (HAS or PAYS_FOR; kind = the product's kind:
  credit_card, membership, phone_plan, ...; null for bundles and services), addable: [{id, name}] (products not
  held)}` for "Try your own" (live only) and Cancel ripple's chips (exported, Dec 9).
- `GET /api/renewals?days=365` returns `{items: [{id, name, renews_on, days_left, billing, annual_fee, route}]}`:
  `core.renewals` (queries/renewals.cypher, the same rows `weekly_brief` uses) for a whole year, for Add to calendar.

### `GET /api/summary`

```yaml
headline: string ("Save $648/yr · Use $2,230 by Dec 31")
save_per_year: number (647.88)
goal: string ("save_most")
use_amount: number (2230)
use_by: string ("2026-12-31")
today: string ("2026-12-05")   # Dec 9: the demo today; the headline adds use_by's year if it ever differs
# Dec 10: use_amount / use_by = expiring?days=30 due_total / due_by (at stake and lapsing in 30 days)
informational: string ("Not financial advice.")
# Dec 9. With nothing to save the headline is only "Use $495 by Dec 31" (Taylor); "Save $0/yr" only when nothing is at stake either.
save_breakdown:            # how save_per_year splits; paid_twice + barely_used - replacements == save_per_year
  paid_twice: [{item, name, annual_fee}]     # best_setup drops that are a redundant route in duplicates.paid
  barely_used: [{item, name, annual_fee}]    # the other drops (worth less to you than they cost)
  replacements: [{for, service, annual}]     # best_setup's "replace with iCloud+ 50GB at $11.88/yr"
  totals: {paid_twice: 359.88, barely_used: 299.88, replacements: 11.88}
credits_toward_what_you_pay:   # card credits that APPLIES_TO something the person pays for directly (q8 rows, no change)
  - credit, name, from, from_id, per_year, paid_per_year, netted, pays_for (names), pays_for_ids, route,
    conditions, needs_activation, status (what_if's netting status), status_now (q2: not_activated|unused|...),
    remaining, deadline, at_stake        # at-stake first, largest first. Taylor: amex_plat_uber_one -> uber_one, $120 vs $119.88
```

### `GET /api/duplicates`

```yaml
paid:
  - [3 items, each]
    kind: string ("Service")
    id: string ("apple_music")
    name: string ("Apple Music")
    status: string ("paid_duplicate")
    keep:
      annual_cost: number (0.0)
      item: string ("chase_sapphire_reserve")
      item_name: string ("Chase Sapphire Reserve")
      overlap_cost: number (0.0)
      route:
        [string ("alex"), string ("chase_sapphire_reserve"), string ("apple_music")]
      via:
        [string ("HAS"), string ("INCLUDES")]
      via_product: null
    redundant:
      - [1 items, each]
        annual_cost: number (204.0)
        item: string ("apple_one_individual")
        item_name: string ("Apple One Individual")
        overlap_cost: number (204.0)
        route:
          [string ("alex"), string ("apple_one_individual"), string ("apple_music")]
        via:
          [string ("PAYS_FOR"), string ("CONTAINS")]
        via_product: string ("verizon_unlimited_plus")
    annual_waste: number (204.0)
free_overlaps:
  - [2 items, each]
    kind: string ("Service")
    id: string ("headspace")
    name: string ("Headspace")
    status: string ("covered_twice_nothing_to_cancel")
    keep:
      annual_cost: number (0.0)
      item: string ("kaiser_health_plan")
      item_name: string ("Kaiser Permanente health plan (member extras)")
      overlap_cost: number (0.0)
      route:
        [string ("alex"), string ("kaiser_health_plan"), string ("headspace")]
      via:
        [string ("HAS"), string ("INCLUDES")]
      via_product: null
    redundant:
      - [1 items, each]
        annual_cost: number (0.0)
        item: string ("northwind_labs")
        item_name: string ("Northwind Labs (synthetic example employer)")
        overlap_cost: number (0.0)
        route:
          [string ("alex"), string ("northwind_labs"), string ("headspace")]
        via:
          [string ("WORKS_AT"), string ("PROVIDES")]
        via_product: null
    annual_waste: number (0.0)
redundant_routes:
  apple_one_individual: number (204.0)
  peacock_premium: number (155.88)
annual_waste_total: number (359.88)
```

### `GET /api/expiring?days=120 (same shape for ?days=30)`

```yaml
items:
  - [10 items, each]
    kind: string ("Credit")
    id: string ("csr_dining_credit")
    name: string ("Exclusive Tables dining credit")
    from_id: string ("chase_sapphire_reserve")
    from_name: string ("Chase Sapphire Reserve")
    period: string ("half_year")
    period_label: string ("2026-H2")
    amount: number (150)
    used: number (0)
    remaining: number (150)
    deadline: string ("2026-12-31")
    days_left: number (26)
    status: string ("unused")
    route:
      [string ("alex"), string ("chase_sapphire_reserve"), string ("csr_dining_credit")]
at_stake_total: number (2390)
# Dec 10: due = at stake AND lapsing within ?days; summary's "Use $X by <date>" is due_total / due_by
due_total: number (2230)
due_by: string ("2026-12-31") | null
due_ids: [string]
no_usage_logged:
  - [2 items, each]
    kind: string ("Stipend")
    id: string ("nw_commuter")
    name: string ("Commuter benefit (pre-tax)")
    from_id: string ("northwind_labs")
    from_name: string ("Northwind Labs (synthetic example employer)")
    period: string ("monthly")
    period_label: string ("2026-12")
    amount: number (325)
    used: number (0)
    remaining: number (325)
    deadline: string ("2026-12-31")
    days_left: number (26)
    status: string ("no_usage_logged")
    route:
      [string ("alex"), string ("northwind_labs"), string ("nw_commuter")]
available_if_you_subscribe:   # credits whose only targets are products/bundles/services the person doesn't hold;
  - [1 item, each]             # not in items, not in at_stake_total
    (the items fields) + needs: [string ("peloton_app_membership")]
    needs_routes: [[string ("alex"), string ("chase_sapphire_reserve"), string ("csr_peloton_credit"), string ("peloton_app_membership")]]
```

### `GET /api/keep_or_cancel?goal=save_most (also keep_favorites, travel, fewest_products)`

```yaml
items:
  - [10 items, each]
    item: string ("peacock_premium")
    name: string ("Peacock Premium (With Ads)")
    owner: string ("peacock_premium")
    goal: string ("save_most")
    score: number (-155.88)
    reasons:
      - [3 items, each]
        points: number (-155.88)
        text: string ("−$156/yr fee")
        route:
          [string ("alex"), string ("peacock_premium")]
    fee: number (155.88)
    verdict: string ("consider cancelling")
```

### `GET /api/best_setup?goal=save_most`

```yaml
goal: string ("save_most")
drop:
  - [4 items, each]
    item: string ("peacock_premium")
    name: string ("Peacock Premium (With Ads)")
    score: number (-155.88)
    annual_fee: number (155.88)
    replace: []
    saving: number (155.88)
    loses: []
kept_to_avoid_losing:
  - [1 items, each]
    item: string ("walmart_plus")
    name: string ("Walmart+")
    score: number (-53.37)
    why: string ("last remaining route to Peacock Premium (With Ads), which yo")
annual_cost_today: number (2512.64)
annual_cost_after: number (1888.76)
annual_saving: number (647.88)
unpriced_items: []
```

### `GET /api/cancel_ripple?product=verizon_unlimited_plus (also any product the person holds or bundle/service they pay for)`

Dec 9, added at the end of the response (read-only joins with Q1 and Q9):

```yaml
flips_to_paid:             # still covered only through a paid route, because the cancelled item gave Q1's free keep route
  - {id: "apple_music", name, was_free_via: "chase_sapphire_reserve",
     now_paid: [{item: "apple_one_individual", item_name, annual_cost: 204.0, via_product: "verizon_unlimited_plus", route}]}
trip:                      # null when no event is planned
  event: "hawaii_trip_2027"
  start: "2027-03-12"
  protections_lost: [{id: "csr_rental_car", name, category, route}]   # on the event's checklist, from this item, lost
  credits_lost: [{id, name, category, route}]
```

```yaml
item: string ("verizon_unlimited_plus")
lost:
  - [5 items, each]
    kind: string ("Service")
    id: string ("apple_arcade")
    name: string ("Apple Arcade")
    status: string ("lost")
    lost_routes:
      - [1 items, each]
        [string ("alex"), string ("apple_one_individual"), string ("apple_arcade")]
    remaining_routes: []
    you_use: null
    last_used: null
    annual_amount: null
still_covered:
  - [2 items, each]
    kind: string ("Service")
    id: string ("apple_music")
    name: string ("Apple Music")
    status: string ("still_covered")
    lost_routes:
      - [1 items, each]
        [string ("alex"), string ("apple_one_individual"), string ("apple_music")]
    remaining_routes:
      - [1 items, each]
        [string ("alex"), string ("chase_sapphire_reserve"), string ("apple_music")]
    you_use: string ("daily")
    last_used: string ("2026-12-05")
    annual_amount: null
stops_paying:
  - [3 items, each]
    kind: string ("Cost")
    id: string ("apple_one_individual")
    name: string ("Apple One Individual")
    status: string ("stops_paying")
    lost_routes:
      - [1 items, each]
        [string ("alex"), string ("apple_one_individual")]
    remaining_routes: []
    you_use: null
    last_used: null
    annual_amount: number (204.0)
annual_saving: number (348.0)
unknown_costs:
  [string ("verizon_unlimited_plus")]
```

### `GET /api/plan_event?event=hawaii_trip_2027`

```yaml
event: string ("hawaii_trip_2027")
start: string ("2027-03-12")
categories:
  [string ("dining"), string ("rental_car"), string ("travel")]
checklist:
  - [8 items, each]
    kind: string ("Credit")
    id: string ("csr_dining_credit")
    name: string ("Exclusive Tables dining credit")
    category: string ("dining")
    from_id: string ("chase_sapphire_reserve")
    from_name: string ("Chase Sapphire Reserve")
    from_kind: string ("credit_card")
    amount: number (150)
    now:
      anchor: string ("now")
      deadline: string ("2026-12-31")
      period: string ("2026-H2")
      remaining: number (150)
      used: number (0)
    at_event:
      anchor: string ("event")
      deadline: string ("2027-06-30")
      period: string ("2027-H1")
      remaining: number (150)
      used: number (0)
    needs_activation: bool (false)
    activated: bool (false)
    requires: null
    event_start: string ("2027-03-12")
    route:
      [string ("alex"), string ("chase_sapphire_reserve"), string ("csr_dining_credit"), string ("dining")]
use_before_it_resets:
  - [2 items, each]
    name: string ("Exclusive Tables dining credit")
    from: string ("Chase Sapphire Reserve")
    remaining: number (150)
    by: string ("2026-12-31")
    fresh_at_event: number (150)
    route:
      [string ("alex"), string ("chase_sapphire_reserve"), string ("csr_dining_credit"), string ("dining")]
activate_first: []
pay_with:
  dining: string ("Chase Sapphire Reserve")
  rental_car: string ("Chase Sapphire Reserve")
  travel: string ("Chase Sapphire Reserve")
nothing_covers: []
no_protection_for:
  [string ("dining")]
```

### `GET /api/am_i_covered?kind=rental_car`

Dec 8: `answer` and `dispatch_only` added; each row also has product_kind, tow_miles, calls_per_year, locksmith_limit,
fuel_included (roadside). `dispatch_only` holds held rows with coverage "dispatch_only" (a hotline, you pay the
provider); they are never in `covered`. Taylor, kind=roadside: answer "covered by AAA Plus (100-mile tow); your cards
only dispatch, you pay", dispatch_only [amex_platinum].

```yaml
kind: string ("rental_car")
answer: string ("covered by Chase Sapphire Reserve (primary, up to $75,000)")
covered:
  - [1 items, each]
    held: bool (true)
    product: string ("chase_sapphire_reserve")
    product_name: string ("Chase Sapphire Reserve")
    product_kind: string ("credit_card")
    protection: string ("csr_rental_car")
    name: string ("Auto rental collision damage waiver")
    kind: string ("rental_car")
    limit: number (75000)
    deductible: null
    max_claims_per_year: null
    coverage: string ("primary")
    conditions: null
    notes: null
    requires: string ("Decline the rental company's collision insurance and charge ")
    pay_with: string ("chase_sapphire_reserve")
    route:
      [string ("alex"), string ("chase_sapphire_reserve"), string ("csr_rental_car"), string ("rental_car")]
    source_url: string ("https://creditcards.chase.com/rewards-credit-cards/sapphire/")
    as_of: string ("2026-12-05")
dispatch_only: []
not_held:
  - [2 items, each]
    held: bool (false)
    product: string ("amex_platinum")
    product_name: string ("American Express Platinum Card")
    protection: string ("amex_plat_car_rental")
    name: string ("Car rental loss and damage insurance")
    kind: string ("rental_car")
    limit: null
    deductible: null
    max_claims_per_year: null
    coverage: string ("secondary")
    conditions: string ("No liability coverage; not available in Australia, Italy or ")
    notes: null
    requires: string ("Reserve and pay for the entire rental with the card; decline")
    pay_with: string ("amex_platinum")
    route:
      [string ("amex_platinum"), string ("amex_plat_car_rental"), string ("rental_car")]
    source_url: string ("https://www.americanexpress.com/us/credit-cards/card/platinu")
    as_of: string ("2026-10-27")
```

### `GET /api/product_value?product=chase_sapphire_reserve`

```yaml
item: string ("chase_sapphire_reserve")
name: string ("Chase Sapphire Reserve")
annual_fee: number (795)
worth_to_you: number (1108.45)
available: number (2979.0)
net: number (313.45)
used_without_value: []
lines:
  - [12 items, each]
    name: string ("DoorDash promos")
    kind: string ("credit")
    worth: number (285)
    available: number (420)
    note: string ("")
    route:
      [string ("alex"), string ("chase_sapphire_reserve"), string ("csr_doordash_promos")]
```

### `GET /api/weekly_brief`

```yaml
today: string ("2026-12-05")
window_days: number (30)
nudge_style: string ("monthly_checkin")
headline: string ("Save $648/yr · Use $2,230 by Dec 31")
activate:
  - [1 item, each]
    kind: string ("Credit")
    id: string ("csr_stubhub_credit")
    name: string ("StubHub / viagogo credit")
    from_id: string ("chase_sapphire_reserve")
    from_name: string ("Chase Sapphire Reserve")
    period: string ("half_year")
    period_label: string ("2026-H2")
    amount: number (150)
    used: number (0)
    remaining: number (150)
    deadline: string ("2026-12-31")
    days_left: number (26)
    status: string ("not_activated")
    route:
      [string ("alex"), string ("chase_sapphire_reserve"), string ("csr_stubhub_credit")]
use_by:
  - [6 items, each]
    kind: string ("Credit")
    id: string ("csr_dining_credit")
    name: string ("Exclusive Tables dining credit")
    from_id: string ("chase_sapphire_reserve")
    from_name: string ("Chase Sapphire Reserve")
    period: string ("half_year")
    period_label: string ("2026-H2")
    amount: number (150)
    used: number (0)
    remaining: number (150)
    deadline: string ("2026-12-31")
    days_left: number (26)
    status: string ("unused")
    route:
      [string ("alex"), string ("chase_sapphire_reserve"), string ("csr_dining_credit")]
no_usage_logged:
  - [2 items, each]
    kind: string ("Stipend")
    id: string ("nw_commuter")
    name: string ("Commuter benefit (pre-tax)")
    from_id: string ("northwind_labs")
    from_name: string ("Northwind Labs (synthetic example employer)")
    period: string ("monthly")
    period_label: string ("2026-12")
    amount: number (325)
    used: number (0)
    remaining: number (325)
    deadline: string ("2026-12-31")
    days_left: number (26)
    status: string ("no_usage_logged")
    route:
      [string ("alex"), string ("northwind_labs"), string ("nw_commuter")]
renewals:
  - [1 items, each]
    id: string ("walmart_plus")
    name: string ("Walmart+")
    renews_on: string ("2026-12-20")
    days_left: number (15)
    billing: string ("annual")
    annual_fee: number (98)
    route:
      [string ("alex"), string ("walmart_plus")]
    verdict: string ("consider cancelling")
    note: string ("keep: last remaining route to Peacock Premium (With Ads), wh")
money_found:
  best_setup_saving: number (647.88)
  duplicates_waste: number (359.88)
  at_stake: number (2230)
```

### `POST /api/propose_perks (first call: a question comes back)`

```yaml
ok: bool (true)
proposal_id: string ("385b090bb097")
preview:
  [string ("create Service 'Gym membership at partner gyms' (user_servic")]
warnings:
  [string ("item 1 (Service 'Gym membership at partner gyms'): category ")]
writes: string ("nothing yet")
next: string ("ask the user each question first. Yes: call propose_perks ag")
questions:
  - [1 items, each]
    item: number (1)
    name: string ("Gym membership at partner gyms")
    existing_id: string ("local_gym_membership")
    existing_name: string ("Neighborhood gym membership (synthetic)")
    you_pay_for_it: bool (true)
    ask: string ("Is your current Neighborhood gym membership (synthetic) the ")
    if_yes: string ("call propose_perks again with this item's id set to 'local_g")
    if_no: string ("confirm this proposal as is")
```

### `POST /api/propose_perks (again, with id = existing_id)`

```yaml
ok: bool (true)
proposal_id: string ("b19ce6e91a84")
preview:
  [string ("link Service 'Gym membership at partner gyms' (local_gym_mem")]
warnings:
  [string ("item 1 (Service 'Gym membership at partner gyms'): matches e"), string ("item 1 (Service 'Gym membership at partner gyms'): category ")]
writes: string ("nothing yet")
next: string ("show the preview to the user; call confirm_perks(proposal_id")
```


### `GET /api/graph_view`

Read-only (`server/api.py` graph_view): the person's own graph for Your graph (`#/graph`). At most 80 nodes: not-held
items are dropped first, then discounts, then the rest; `dropped` counts each.

```yaml
person: string ("alex")
nodes:
  - id: string ("chase_sapphire_reserve")
    label: string ("Product")            # Person | Product | Bundle | Service | Provider | Protection | Credit | Stipend | Discount
    name: string ("Chase Sapphire Reserve")
    kind: string ("card")                # person | card | plan | membership | employer | library | subscription |
                                         # service | protection | credit | stipend | discount
    held: boolean (true)                 # false: a pick-one option the person didn't CHOSE ("not chosen")
    coverage: string ("dispatch_only")   # Protection only, when set: primary | secondary | covered | dispatch_only
edges:
  - from: string ("alex")
    to: string ("apple_one_individual")
    type: string ("PAYS_FOR")            # HAS | PAYS_FOR | WORKS_AT | MEMBER_OF | INCLUDES | CONTAINS | PROVIDES
    cost: number (204)                   # PAYS_FOR only: monthly x 12, $/yr
    via_product: string ("verizon_unlimited_plus")   # an add-on billed through a product
    choice_group: string ("walmart_streaming")       # pick-one INCLUDES only, with chosen: boolean
dropped: {not_held: 0, discounts: 0, over_cap: 0}
```
