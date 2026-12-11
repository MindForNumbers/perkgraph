"""Doubletake core: run the queries in queries/*.cypher against graph.rl and shape the results.

The graph does the facts (every row carries its route); this module only adds what the spec allows in "small Python
over query results": summary totals, goal weights and plain-language reasons. Never writes to graph.rl.

    python -m server.core                       # prints questions 1-9 for the demo persona
    PERKGRAPH_TODAY=2026-12-20 python -m server.core

Informational only, not financial advice.
"""
from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import relate
import yaml

ROOT = Path(__file__).resolve().parent.parent
GRAPH = ROOT / "graph.rl"
QUERIES = ROOT / "queries"
PERSONA = ROOT / "data" / "personas" / "alex.yaml"     # the default person (me()) and the demo's today

# Goal presets ($w). fee/perk/credit scale those reasons; favorite multiplies perks I use a lot
# (effective strength >= FAVORITE_STRENGTH); travel multiplies travel perks and credits; product is a flat
# per-item penalty ("one more thing to manage"). A perk's combined multiplier is capped at PERK_CAP, so its weighted
# value is never more than 2x its unweighted value (value x use).
GOALS = {
    "save_most":       {"fee": 1.0, "perk": 1.0,  "credit": 1.0,  "favorite": 1.0, "travel": 1.0, "product": 0},
    "keep_favorites":  {"fee": 0.5, "perk": 1.0,  "credit": 1.0,  "favorite": 2.0, "travel": 1.0, "product": 0},
    "travel":          {"fee": 1.0, "perk": 1.0,  "credit": 1.0,  "favorite": 1.0, "travel": 2.0, "product": 0},
    "fewest_products": {"fee": 1.0, "perk": 0.75, "credit": 0.75, "favorite": 2.0, "travel": 1.0, "product": 50},
}
FULL_USE_STRENGTH = 5.0    # effective strength at which a perk counts at full value (favorites always do)
FAVORITE_STRENGTH = 4.0
PERK_CAP = 2.0
CLOSE_CALL_MIN, CLOSE_CALL_PCT = 25.0, 0.05   # |score| <= max($25, 5% of the item's annual fee)


def _persona() -> dict:
    return yaml.safe_load(PERSONA.read_text())


def today() -> date:
    """$today: PERKGRAPH_TODAY (YYYY-MM-DD) if set, else persona demo_today."""
    env = os.environ.get("PERKGRAPH_TODAY")
    return date.fromisoformat(env) if env else _persona()["demo_today"]


def me() -> str:
    return _persona()["person"]["id"]


def person_settings(conn, person: str | None = None) -> dict:
    """goal, nudge_style and first_event (earliest planned LifeEvent) of a Person node in the graph."""
    rows = run(conn, "person", person=person or me())
    if not rows:
        raise ValueError(f"unknown person {person!r}")
    return rows[0]


def connect(path: Path = GRAPH):
    return relate.connect(str(path), read_only=True)


def run(conn, name: str, **params) -> list[dict]:
    return [dict(r) for r in conn.execute((QUERIES / f"{name}.cypher").read_text(), params)]


def money(x: float) -> str:
    return f"${x:,.0f}" if float(x).is_integer() or abs(x) >= 100 else f"${x:,.2f}"


def money_exact(x: float) -> str:
    """Like money(), but keeps cents at any size: for sentences whose numbers must multiply out."""
    return f"${x:,.0f}" if float(x).is_integer() else f"${x:,.2f}"


def listing(names: list[str]) -> str:
    """'A', 'A and B', 'A, B and C'."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


# Q1 ------------------------------------------------------------------------------------------------------------------
def duplicates(conn, person: str | None = None) -> dict:
    rows = run(conn, "q1_duplicates", person=person or me())
    paid = [r for r in rows if r["status"] == "paid_duplicate"]
    free = [r for r in rows if r["status"] == "covered_twice_nothing_to_cancel"]
    # A redundant paid route can duplicate several services (Apple One → Apple TV and Apple Music): count it once,
    # at most its cost: min(route cost, sum of its overlap costs).
    cost, overlap = {}, {}
    for r in paid:
        for x in r["redundant"]:
            if x["annual_cost"] > 0:
                cost[x["item"]] = x["annual_cost"]
                overlap[x["item"]] = overlap.get(x["item"], 0) + x["overlap_cost"]
    redundant = {k: round(min(cost[k], overlap[k]), 2) for k in cost}
    return {"paid": paid, "free_overlaps": free, "redundant_routes": redundant,
            "annual_waste_total": round(sum(redundant.values()), 2)}


# Q2 ------------------------------------------------------------------------------------------------------------------
AT_STAKE = ("not_activated", "unused", "partly_used")


def expiring(conn, days: int = 30, person: str | None = None, on: date | None = None) -> dict:
    rows = run(conn, "q2_unused_expiring", person=person or me(), today=on or today(), days=days)
    # A credit for products/bundles/services I hold none of isn't money I'm losing: it is usable only if I subscribe.
    subscribe = [{**r, "needs_routes": [[*r["route"], t] for t in r["needs"]]} for r in rows if r["needs"]]
    rows = [{k: v for k, v in r.items() if k != "needs"} for r in rows if not r["needs"]]
    total = sum(r["remaining"] or 0 for r in rows if r["status"] in AT_STAKE)
    # Due: at stake AND lapsing within the window. The headline's "Use $X by <date>" and Use it or lose it's lead
    # group; a not-activated perk with a later deadline stays in items (under activate), not in the due total.
    due = [r for r in rows if r["status"] in AT_STAKE and r["deadline"] and r["days_left"] is not None
           and 0 <= r["days_left"] <= days]
    return {"items": rows, "at_stake_total": round(total, 2),
            "due_total": round(sum(r["remaining"] or 0 for r in due), 2),
            "due_by": max((r["deadline"] for r in due), default=None), "due_ids": [r["id"] for r in due],
            "no_usage_logged": [r for r in rows if r["status"] == "no_usage_logged"],
            "available_if_you_subscribe": subscribe}


# Q3 ------------------------------------------------------------------------------------------------------------------
def cancel_ripple(conn, item: str, person: str | None = None) -> dict:
    """Q3 rows, plus two read-only joins with other questions:
    flips_to_paid: services that stay covered only through a paid route, because $item gave the free route Q1 keeps
      (cancel Chase Sapphire Reserve: Apple Music and Apple TV stay, now only through the paid Apple One).
    trip: the person's first planned event (Q9) and the protections and credits on its checklist that come from
      $item and are lost (no other held product covers them). None when no event is planned."""
    who = person or me()
    rows = run(conn, "q3_cancel_ripple", person=who, item=item)
    costs = [r for r in rows if r["kind"] == "Cost"]
    lost = [r for r in rows if r["status"] == "lost"]
    still = [r for r in rows if r["status"] == "still_covered"]
    still_ids = {r["id"] for r in still}
    flips = [{"id": d["id"], "name": d["name"], "was_free_via": item,
              "now_paid": [{k: x[k] for k in ("item", "item_name", "annual_cost", "via_product", "route")}
                           for x in d["redundant"]]}
             for d in duplicates(conn, person=who)["paid"]
             if d["kind"] == "Service" and d["keep"]["item"] == item and d["id"] in still_ids]
    trip = None
    ev = plan_event(conn, person=who)
    if ev["start"]:
        gone = {r["id"] for r in lost}
        hit = [r for r in ev["checklist"] if r["from_id"] == item and r["id"] in gone]
        pick = lambda kind: [{"id": r["id"], "name": r["name"], "category": r["category"], "route": r["route"]}
                             for r in hit if r["kind"] == kind]
        trip = {"event": ev["event"], "start": ev["start"],
                "protections_lost": pick("Protection"), "credits_lost": pick("Credit")}
    return {
        "item": item,
        "lost": lost,
        "still_covered": still,
        "stops_paying": costs,
        "annual_saving": round(sum(r["annual_amount"] or 0 for r in costs), 2),
        "unknown_costs": [r["id"] for r in costs if r["annual_amount"] is None],
        "flips_to_paid": flips,
        "trip": trip,
    }


# Q7 ------------------------------------------------------------------------------------------------------------------
def _how_often(freq: str | None) -> str:
    """How often you use something, as words for a sentence: " daily", " rarely", or "" when not recorded."""
    return f" {freq.replace('_', ' ')}" if freq else ""


GOAL_WHEN = {"save_most": "saving the most", "keep_favorites": "keeping favorites", "travel": "travel-heavy",
             "fewest_products": "keeping fewest products"}
_FRACTION = {0.25: "¼", 0.5: "½", 0.75: "¾"}


def _reason(r: dict, w: dict, goal: str | None = None) -> tuple[float, str, str | None]:
    """(points, sentence, flag); flag is 'unpriced' (fee unknown) or 'no_value' (a used perk without a value).
    A sentence that carries an amount starts with the points it counts (tests/test_q7_keep_or_cancel.py checks)."""
    name, amt = r["target_name"], r["amount"]
    if r["reason"] == "fee":
        if amt is None:
            return 0.0, f"{name}: price not listed yet", "unpriced"
        pts = w["fee"] * amt
        if w["fee"] == 1:
            return -pts, f"−{money(amt)}/yr fee", None
        weight = _FRACTION.get(w["fee"], f"×{w['fee']:g}")
        when = f" when {GOAL_WHEN[goal]}" if goal in GOAL_WHEN else ""
        # to the cent (money() rounds to whole dollars over $100), so fee × weight visibly equals the points
        return -pts, f"−{money_exact(pts)}: {money_exact(amt)}/yr fee, weighted {weight}{when}", None
    if r["reason"] == "credit":
        if r["needs_activation"] and not r["activated"]:
            return 0.0, f"$0 {name}: not activated", None
        if not amt:
            return 0.0, f"$0 {name}: none used this year", None
        k = w["credit"] * (w["travel"] if r["travel"] else 1)
        return k * amt, f"+{money(k * amt)} {name} used this year", None
    # perk
    if r["covered_by"]:
        return 0.0, f"$0 {name}: also via {r['covered_by']}, no extra value", None
    eff = r["effective_strength"] or 0
    if eff == 0:
        return 0.0, f"$0 {name}: not used", None
    if amt is None:
        return 0.0, f"$0 {name}: you use it{_how_often(r['freq'])}, value not listed", "no_value"
    favorite = eff >= FAVORITE_STRENGTH
    use = 1.0 if favorite else min(1.0, eff / FULL_USE_STRENGTH)
    k = w["perk"] * (w["favorite"] if favorite else 1) * (w["travel"] if r["travel"] else 1)
    pts = min(k, PERK_CAP) * amt * use
    faded = r["days_since"] is not None and r["days_since"] >= 60
    how = f"not used in {r['days_since']} days" if faded else f"you use it{_how_often(r['freq'])}"
    return pts, f"+{money(pts)} {name}, {how}", None


def q7_rows(conn, person: str | None = None, on: date | None = None) -> list[dict]:
    return run(conn, "q7_keep_or_cancel", person=person or me(), today=on or today())


class Routes:
    """Which route items are still alive once `removed` items are gone (an add-on dies with its via_product)."""

    def __init__(self, rows: list[dict], removed=frozenset()):
        self.removed = set(removed)
        self.owner = {r["item"]: r["item_owner"] for r in rows}
        self.names = {}
        for r in rows:
            if r.get("route_items"):
                self.names.update(zip(r["route_items"], r["route_names"]))

    def alive(self, item: str) -> bool:
        return item not in self.removed and self.owner.get(item, item) not in self.removed

    def of(self, row: dict) -> list[str]:
        """Alive first hops of every route to this row's service, cheapest first (Q1 order)."""
        return [i for i in row["route_items"] if self.alive(i)]


PROTECTION_LABEL = {"rental_car": "rental car", "phone": "phone", "travel": "travel", "purchase": "purchase",
                    "extended_warranty": "extended warranty", "roadside": "roadside"}


def only_coverage(rows: list[dict], rt: Routes) -> dict[str, list[dict]]:
    """item -> protection kinds it is the only alive product to really cover (coverage not dispatch_only), each with
    the alive products that only dispatch for that kind (a hotline: you pay the provider)."""
    prot = [r for r in rows if r["reason"] == "protection" and rt.alive(r["item"])]
    out: dict[str, list[dict]] = {}
    for kind in dict.fromkeys(r["target"] for r in prot):
        real = [r for r in prot if r["target"] == kind and r["detail"]["coverage"] != "dispatch_only"]
        if len({r["item"] for r in real}) != 1:
            continue
        disp = [r for r in prot if r["target"] == kind and r["detail"]["coverage"] == "dispatch_only"]
        out.setdefault(real[0]["item"], []).append({
            "kind": kind, "route": real[0]["route"],
            "dispatch": list(dict.fromkeys(r["item_name"] for r in disp)),
            "dispatch_cards": bool(disp) and all(r["detail"]["product_kind"] == "credit_card" for r in disp)})
    return out


def _only_label(c: dict) -> str:
    return f"your only {PROTECTION_LABEL.get(c['kind'], c['kind'])} coverage that pays"


def score_items(rows: list[dict], goal: str, removed=frozenset(), who: str | None = None) -> list[dict]:
    """Q7 scoring over q7_rows, optionally with items removed (Q4 greedy, Q8 what-if). Pure Python, no writes.
    The only product that really covers a protection kind (not dispatch_only) gets a $0 reason with no price, like
    an unvalued perk I use: it can only add, so the item is "not enough data" rather than "consider cancelling"."""
    w = GOALS[goal]
    who = who or me()
    rt = Routes(rows, removed)
    only = only_coverage(rows, rt)
    live = []
    for r in rows:
        if r["reason"] == "protection" or not rt.alive(r["item"]):
            continue
        if r["reason"] == "perk":          # the cheapest remaining route keeps the value; the others are covered_by it
            first = rt.of(r)[0]
            r = {**r, "covered_by": None if first == r["item"] else rt.names.get(first, first)}
        live.append(r)
    items: dict[str, dict] = {}
    for r in live:
        it = items.setdefault(r["item"], {"item": r["item"], "name": r["item_name"], "owner": r["item_owner"],
                                          "goal": goal, "score": 0.0, "reasons": [], "flags": set(), "fee": None})
        pts, text, flag = _reason(r, w, goal)
        it["score"] += pts
        it["reasons"].append({"points": round(pts, 2), "text": text, "route": r["route"]})
        if r["reason"] == "fee":
            it["fee"] = r["amount"]
        if flag:
            it["flags"].add(flag)
    for item, kinds in only.items():
        if item not in items:                # a phone plan, health plan or library card: not an item
            continue
        it = items[item]
        it["only_coverage"] = [c["kind"] for c in kinds]
        it["flags"].add("no_value")
        groups: dict[tuple, list[dict]] = {}           # one line per set of dispatch-only products
        for c in kinds:
            groups.setdefault(tuple(c["dispatch"]), []).append(c)
        for disp, cs in groups.items():
            labels = listing([PROTECTION_LABEL.get(c["kind"], c["kind"]) for c in cs])
            note = f" ({listing(list(disp))} only dispatch{'es' if len(disp) == 1 else ''})" if disp else ""
            it["reasons"].append({"points": 0.0, "route": cs[0]["route"],
                                  "text": f"Your only {labels} coverage that pays{note}; no price in the data, "
                                          "so this can only add"})
    for it in items.values():
        it.setdefault("only_coverage", [])
        if w["product"]:
            it["score"] -= w["product"]
            it["reasons"].append({"points": -w["product"], "text": f"−{money(w['product'])} one more product to manage",
                                  "route": [who, it["item"]]})
        it["score"] = round(it["score"], 2)
        close = _band(it["fee"])
        # A perk with no value in the data can only add to the score. So it matters only when the score without it is
        # not already above the close-call band: then "not enough data"; above the band it is "keep" either way.
        unvalued = "no_value" in it["flags"]
        it["verdict"] = ("price not listed" if "unpriced" in it["flags"]
                         else "not enough data" if unvalued and it["score"] <= close
                         else "close call" if abs(it["score"]) <= close
                         else "keep" if it["score"] > 0 else "consider cancelling")
        names = [r["text"].split(":")[0].removeprefix("$0 ") for r in it["reasons"] if r["text"].endswith("value not listed")]
        if names and it["verdict"] == "keep":
            it["reasons"].append({"points": 0.0, "route": [who, it["item"]],
                                  "text": f"Keep, plus perks with no price in the data ({', '.join(names)}): they can only add to this"})
    # Two "consider cancelling" items that are each other's only other route to a service I use: warn on both.
    cancel = {k for k, v in items.items() if v["verdict"] == "consider cancelling"}
    seen = set()
    for r in live:
        if r["reason"] != "perk" or not (r["effective_strength"] or 0) or not r["route_items"]:
            continue
        routes = set(rt.of(r))
        if len(routes) == 2 and routes <= cancel and (r["target"], *sorted(routes)) not in seen:
            seen.add((r["target"], *sorted(routes)))
            a, b = sorted(routes)
            for this, other in ((a, b), (b, a)):
                via = (f"paying for {r['target_name']} directly" if other == r["target"] else items[other]["name"])
                items[this]["reasons"].append({
                    "points": 0.0,
                    "text": f"Cancel one of these, not both: {via} is your only other route to {r['target_name']}",
                    "route": [who, other, r["target"]]})
    for it in items.values():
        it["reasons"].sort(key=lambda x: -abs(x["points"]))
        del it["flags"]
    return sorted(items.values(), key=lambda x: x["score"])


def keep_or_cancel(conn, goal: str | None = None, item: str | None = None,
                   person: str | None = None, on: date | None = None, removed=frozenset()) -> list[dict]:
    goal = goal or person_settings(conn, person)["goal"]
    out = score_items(q7_rows(conn, person, on), goal, removed, person)
    return [x for x in out if x["item"] == item] if item else out


# Q4 ------------------------------------------------------------------------------------------------------------------
def _band(fee) -> float:
    return max(CLOSE_CALL_MIN, CLOSE_CALL_PCT * (fee or 0))


def _kept_coverage(x: dict, rows: list[dict], removed) -> dict:
    """'your only roadside coverage that pays; your cards only dispatch' (the page: "Keep AAA Plus. It's …")."""
    whys = []
    for c in only_coverage(rows, Routes(rows, removed))[x["item"]]:
        who = "your cards" if c["dispatch_cards"] else listing(c["dispatch"]) if c["dispatch"] else ""
        whys.append(_only_label(c) + (f"; {who} only dispatch" if who else ""))
    return {"item": x["item"], "name": x["name"], "score": x["score"], "why": ". It's also ".join(whys)}


def best_setup(conn, goal: str | None = None, person: str | None = None, on: date | None = None) -> dict:
    """Greedy keep/drop over Q7 scores; re-scores after each drop. Never drops the last remaining route to a used
    service that had 2+ routes today ("not both" pairs), nor one that loses a favorite (effective strength >= 4)
    unless that service has its own retail price: then it is dropped with "replace with <service> at $X/yr" and
    saving = fee - replacement. Never drops the only product that really covers a protection kind I hold (coverage
    not dispatch_only): it is listed under kept_to_avoid_losing when its score is below the close-call band.
    Pure Python over query results; never writes."""
    goal = goal or person_settings(conn, person)["goal"]
    who = person or me()
    rows = q7_rows(conn, who, on)
    used = run(conn, "q4_best_setup", person=who, today=on or today())
    before = {x["item"]: x for x in score_items(rows, goal, who=who)}
    removed: list[str] = []
    steps, kept = [], {}
    while True:
        scored = score_items(rows, goal, removed, who)
        cands = [x for x in scored if x["verdict"] == "consider cancelling" and x["item"] not in kept]
        if not cands:
            break
        c = cands[0]                                   # lowest score first
        if c["only_coverage"]:                         # Q7 already makes these "not enough data"; kept to be sure
            kept[c["item"]] = _kept_coverage(c, rows, removed)
            continue
        now, after = Routes(rows, removed), Routes(rows, set(removed) | {c["item"]})
        gone = [u for u in used if any(now.alive(r["item"]) for r in u["routes"])
                and not any(after.alive(r["item"]) for r in u["routes"])]
        pair = [u for u in gone if len({r["item"] for r in u["routes"]}) >= 2]
        favs = [u for u in gone if u["effective_strength"] >= FAVORITE_STRENGTH]
        unpriced = [u for u in favs if u["retail_annual"] is None]
        if pair or unpriced:
            u = (pair or unpriced)[0]
            kept[c["item"]] = {"item": c["item"], "name": c["name"], "score": c["score"],
                               "why": (f"last remaining route to {u['name']}, which you use{_how_often(u['freq'])}" if pair
                                       else f"you use {u['name']}{_how_often(u['freq']) or ' a lot'} and it has no price of its own")}
            continue
        replace = [{"service": u["name"], "annual": u["retail_annual"],
                    "text": f"replace with {u['name']} at {money(u['retail_annual'])}/yr"} for u in favs]
        removed.append(c["item"])
        fee = c["fee"] or 0
        steps.append({"item": c["item"], "name": c["name"], "score": c["score"], "annual_fee": fee,
                      "replace": replace, "saving": round(fee - sum(x["annual"] for x in replace), 2),
                      "loses": [f"{u['name']} ({u['freq']})" for u in gone if u not in favs]})
    for x in score_items(rows, goal, removed, who):     # kept only because they are the only real coverage
        if x["only_coverage"] and x["item"] not in kept and x["score"] < -_band(x["fee"]):
            kept[x["item"]] = _kept_coverage(x, rows, removed)
    fees = {k: v["fee"] for k, v in before.items()}
    known_today = sum(f for f in fees.values() if f)
    saving = round(sum(s["saving"] for s in steps), 2)
    return {"goal": goal, "drop": steps, "kept_to_avoid_losing": list(kept.values()),
            "annual_cost_today": round(known_today, 2), "annual_cost_after": round(known_today - saving, 2),
            "annual_saving": saving, "unpriced_items": [k for k, f in fees.items() if f is None]}


# Q5 ------------------------------------------------------------------------------------------------------------------
def _cover_detail(r: dict) -> str:
    """'primary, up to $75,000' / '100-mile tow' / 'up to $50': the one fact that says how far a protection goes."""
    parts = [r["coverage"]] if r["coverage"] in ("primary", "secondary") else []
    if r["tow_miles"]:
        parts.append(f"{r['tow_miles']:,}-mile tow")
    elif r["limit"]:
        parts.append(f"up to {money_exact(r['limit'])}")
    return ", ".join(parts)


def am_i_covered(conn, kind: str, person: str | None = None) -> dict:
    """Held protections of `kind`. A dispatch_only one (a hotline: you pay the provider) never counts as coverage:
    it is listed under dispatch_only, and `answer` says so in one line."""
    rows = run(conn, "q5_am_i_covered", person=person or me(), kind=kind)
    held = [r for r in rows if r["held"]]
    covered = [r for r in held if r["coverage"] != "dispatch_only"]
    dispatch = [r for r in held if r["coverage"] == "dispatch_only"]
    first: dict[str, dict] = {}                  # one entry per product: its first (largest) protection of the kind
    for r in covered:
        first.setdefault(r["product"], r)
    names = [f"{r['product_name']} ({d})" if (d := _cover_detail(r)) else r["product_name"] for r in first.values()]
    answer = f"covered by {listing(names)}" if names else "not covered"
    if dispatch:
        who = ("your cards" if all(r["product_kind"] == "credit_card" for r in dispatch)
               else listing(list(dict.fromkeys(r["product_name"] for r in dispatch))))
        answer += f"{';' if names else ':'} {who} only dispatch, you pay"
    elif not names:
        answer += " by anything you hold"
    return {"kind": kind, "answer": answer, "covered": covered, "dispatch_only": dispatch,
            "not_held": [r for r in rows if not r["held"]]}       # informational only, not a recommendation


# Q6 ------------------------------------------------------------------------------------------------------------------
def _use(eff: float) -> float:
    return 1.0 if eff >= FAVORITE_STRENGTH else min(1.0, eff / FULL_USE_STRENGTH)


def product_value(conn, item: str, person: str | None = None, on: date | None = None) -> dict:
    rows = run(conn, "q6_product_value", person=person or me(), item=item, today=on or today())
    fee = next((r["amount"] for r in rows if r["reason"] == "fee"), None)
    lines, worth, available, unvalued = [], 0.0, 0.0, []
    for r in rows:
        if r["reason"] == "perk":
            amt, eff = r["amount"], r["effective_strength"] or 0
            if amt is None:
                if eff > 0 and not r["covered_by"]:
                    unvalued.append(r["target_name"])
                continue
            available += amt
            got = 0.0 if r["covered_by"] else round(amt * _use(eff), 2)
            worth += got
            lines.append({"name": r["target_name"], "kind": "perk", "worth": got, "available": amt,
                          "note": f"also via {r['covered_by']}" if r["covered_by"] else
                                  ("not used" if eff == 0 else r["freq"]), "route": r["route"]})
        elif r["reason"] == "credit":
            available += r["max_per_year"] or 0
            worth += r["amount"] or 0
            lines.append({"name": r["target_name"], "kind": "credit", "worth": r["amount"] or 0,
                          "available": r["max_per_year"],
                          "note": "not activated" if r["needs_activation"] and not r["activated"] else "",
                          "route": r["route"]})
    lines.sort(key=lambda x: -(x["worth"] or 0))
    return {"item": item, "name": rows[0]["item_name"] if rows else item, "annual_fee": fee,
            "worth_to_you": round(worth, 2), "available": round(available, 2),
            "net": None if fee is None else round(worth - fee, 2), "used_without_value": unvalued, "lines": lines}


# Q8 ------------------------------------------------------------------------------------------------------------------
def _setup(rows: list[dict], removed: set[str], hypothetical: bool) -> dict:
    """Routes, duplicates (Q1 rules), coverage, gross cost and credits for one side of a what-if."""
    def alive(r):
        return (hypothetical or not r["hypothetical"]) and r["item"] not in removed and r["owner"] not in removed
    routes: dict[str, list] = {}
    for r in rows:
        if r["row"] == "route" and alive(r):
            routes.setdefault(r["target"], []).append(r)
    dups, cost, overlap = {}, {}, {}
    for sid, rs in routes.items():
        firsts = {}
        for r in sorted(rs, key=lambda r: (r["annual_cost"], r["item"])):
            firsts.setdefault(r["item"], r)                # one route per item, cheapest
        rs = list(firsts.values())
        if len(rs) < 2:
            continue
        waste = 0.0
        for r in rs[1:]:
            d = r["detail"] or {}
            ov = d["retail"] if d.get("superset") and d.get("retail") is not None and d["retail"] < r["annual_cost"] \
                else r["annual_cost"]
            waste += ov
            if r["annual_cost"] > 0:
                cost[r["item"]] = r["annual_cost"]
                overlap[r["item"]] = overlap.get(r["item"], 0) + ov
        dups[sid] = {"name": rs[0]["target_name"], "keep": rs[0]["item"], "redundant": [r["item"] for r in rs[1:]],
                     "annual_waste": round(waste, 2)}
    redundant = {k: min(cost[k], overlap[k]) for k in cost}
    coverage: dict[str, list] = {}
    for r in rows:
        if r["row"] == "protection" and alive(r) and r["item"] not in coverage.get(r["target"], []):
            coverage.setdefault(r["target"], []).append(r["item"])
    fee_rows = [r for r in rows if r["row"] == "fee" and alive(r)]
    fees = {r["item"]: r["annual_cost"] for r in fee_rows}
    direct = {r["item"]: r for r in fee_rows if r["detail"]["direct"] and r["annual_cost"]}
    # Credits toward things I pay for directly. Net one only if its conditions are met (structured: requires_billing).
    by_credit: dict[str, dict] = {}
    for r in rows:
        if r["row"] == "credit" and alive(r) and r["target"] in direct:
            c = by_credit.setdefault(r["target_name"], {"credit": r["target_name"], "name": r["detail"]["name"],
                                                        "from": r["item_name"], "from_id": r["item"],
                                                        "conditions": r["detail"]["conditions"],
                                                        "needs_activation": r["detail"]["needs_activation"],
                                                        "per_year": r["detail"]["per_year"], "pays_for": [],
                                                        "requires_billing": r["detail"]["requires_billing"],
                                                        "route": r["route"]})
            c["pays_for"].append(r["target"])
    credits = []
    for c in by_credit.values():
        need = c.pop("requires_billing")
        bad = [t for t in c["pays_for"] if need and direct[t]["detail"]["billing"] != need]
        paid = sum(direct[t]["annual_cost"] for t in c["pays_for"] if t not in bad)
        if bad:
            c["status"] = (f"not counted: requires {need} billing, yours is "
                           f"{direct[bad[0]]['detail']['billing'] or 'unknown'}")
        c["netted"] = round(min(c["per_year"] or 0, paid), 2) if not bad else 0.0
        c.setdefault("status", "counted" + (" (needs enrollment/activation)" if c["needs_activation"] else ""))
        c["paid_per_year"] = round(paid, 2)
        c["pays_for_ids"] = c["pays_for"]
        c["pays_for"] = [direct[t]["item_name"] for t in c["pays_for"]]
        credits.append(c)
    gross = round(sum(f for f in fees.values() if f), 2)
    netted = round(sum(c["netted"] for c in credits), 2)
    return {"services": set(routes), "duplicates": dups, "waste": round(sum(redundant.values()), 2),
            "coverage": coverage, "annual_cost": gross, "credits": credits, "net_cost": round(gross - netted, 2),
            "unpriced": sorted(k for k, f in fees.items() if f is None), "items": set(fees)}


def what_if(conn, add: list[str] = (), remove: list[str] = (), person: str | None = None,
            on: date | None = None) -> dict:
    """Hypothetical add/remove, computed in Python over q8 rows. Never writes to graph.rl."""
    rows = run(conn, "q8_what_if", person=person or me(), add=list(add), today=on or today())
    names = {r["item"]: r["item_name"] for r in rows if r["item"]}
    names.update({r["target"]: r["target_name"] for r in rows if r["row"] in ("route", "uses")})
    unknown = [x for x in add if x not in names]
    b, a = _setup(rows, set(), False), _setup(rows, set(remove), True)
    used = {r["target"] for r in rows if r["row"] == "uses"}
    before_credits = {c["credit"] for c in b["credits"]}
    return {
        "add": list(add), "remove": list(remove), "unknown_ids": unknown,
        "annual_cost": {"before": b["annual_cost"], "after": a["annual_cost"],
                        "change": round(a["annual_cost"] - b["annual_cost"], 2),
                        "unpriced": sorted(set(b["unpriced"]) | set(a["unpriced"]))},
        "credits_toward_what_you_pay": [c for c in a["credits"] if c["credit"] not in before_credits],
        "net_cost": {"before": b["net_cost"], "after": a["net_cost"],
                     "change": round(a["net_cost"] - b["net_cost"], 2)},
        "waste": {"before": b["waste"], "after": a["waste"]},
        "duplicates_added": {k: v for k, v in a["duplicates"].items() if k not in b["duplicates"]},
        "duplicates_resolved": {k: v for k, v in b["duplicates"].items() if k not in a["duplicates"]},
        "services_gained": sorted(names.get(s, s) for s in a["services"] - b["services"]),
        "services_lost": sorted(names.get(s, s) for s in b["services"] - a["services"]),
        "used_services_lost": sorted(names.get(s, s) for s in (b["services"] - a["services"]) & used),
        "coverage_gained": sorted(set(a["coverage"]) - set(b["coverage"])),
        "coverage_lost": sorted(set(b["coverage"]) - set(a["coverage"])),
        "coverage_after": a["coverage"],
    }


# Q9 ------------------------------------------------------------------------------------------------------------------
def plan_event(conn, event: str | None = None, person: str | None = None, on: date | None = None) -> dict:
    who = person or me()
    event = event or person_settings(conn, who)["first_event"]
    rows = run(conn, "q9_life_event", person=who, event=event, today=on or today())
    cats = [r["id"] for r in rows if r["kind"] == "Category"]
    perks = [r for r in rows if r["kind"] != "Category"]
    start = rows[0]["event_start"] if rows else None
    use_before = [r for r in perks if r["kind"] == "Credit" and r["now"]["deadline"] and start
                  and r["now"]["deadline"] < start and (r["now"]["remaining"] or 0) > 0]
    activate = [r for r in perks if r["needs_activation"] and not r["activated"]]
    pay_with = {}
    for c in cats:
        score: dict[str, float] = {}
        for r in perks:
            if r["category"] == c and r["from_kind"] == "credit_card" and r["kind"] in ("Credit", "Protection"):
                v = (r["at_event"]["remaining"] or 0) if r["kind"] == "Credit" else (r["amount"] or 1)
                score[r["from_name"]] = score.get(r["from_name"], 0) + v
        pay_with[c] = max(score, key=score.get) if score else None
    return {"event": event, "start": start, "categories": cats,
            "checklist": perks,
            "use_before_it_resets": [{"name": r["name"], "from": r["from_name"], "remaining": r["now"]["remaining"],
                                      "by": r["now"]["deadline"], "fresh_at_event": r["at_event"]["remaining"],
                                      "route": r["route"]} for r in use_before],
            "activate_first": activate,
            "pay_with": pay_with,
            "nothing_covers": [c for c in cats if not any(r["category"] == c for r in perks)],
            "no_protection_for": [c for c in cats if not any(r["category"] == c and r["kind"] == "Protection"
                                                             for r in perks)]}


# Summary, my perks, renewals, weekly brief ---------------------------------------------------------------------------
def _day(d, ref: date | None = None) -> str:
    """"Dec 31"; with the year when it isn't ref's year ("Dec 31, 2029": a not-activated perk can run years)."""
    return f"{d:%b} {d.day}" + (f", {d.year}" if ref and d.year != ref.year else "")


def summary(conn, person: str | None = None, on: date | None = None) -> dict:
    """Headline = two separate numbers, never summed: what the best setup saves per year (Q4) and what is at stake
    and lapses in the next 30 days (Q2's due_total; a not-activated perk with a later deadline isn't in it)."""
    b = best_setup(conn, person=person, on=on)
    e = expiring(conn, days=30, person=person, on=on)
    counted, by = e["due_ids"], e["due_by"]            # at stake and lapsing in the next 30 days
    parts = []
    if b["annual_saving"] or not counted:              # "Save $0/yr" only when there is nothing else to say
        parts.append(f"Save {money(b['annual_saving'])}/yr")
    if counted:
        parts.append(f"Use {money(e['due_total'])} by {_day(by, on or today())}")
    return {"headline": " · ".join(parts), "save_per_year": b["annual_saving"], "goal": b["goal"],
            "save_breakdown": save_breakdown(conn, b, person=person),
            "use_amount": e["due_total"], "use_by": by, "today": on or today(),
            "credits_toward_what_you_pay": credits_toward_paid(conn, person=person, on=on, expiring_now=e),
            "informational": "Not financial advice."}


def save_breakdown(conn, best: dict, person: str | None = None) -> dict:
    """How the best setup's saving splits: drops that are a paid-twice route (Q1 redundant items), other drops (worth
    less to you than they cost, mostly things you barely use), less what replacing a favorite costs.
    totals: paid_twice + barely_used - replacements == best["annual_saving"] (each drop saves its fee less its
    replacements)."""
    paid = {r["item"] for d in duplicates(conn, person=person)["paid"] for r in d["redundant"]}
    out = {"paid_twice": [], "barely_used": [], "replacements": []}
    for d in best["drop"]:
        out["paid_twice" if d["item"] in paid else "barely_used"].append(
            {"item": d["item"], "name": d["name"], "annual_fee": d["annual_fee"]})
        out["replacements"] += [{"for": d["item"], "service": r["service"], "annual": r["annual"]} for r in d["replace"]]
    totals = {"paid_twice": round(sum(x["annual_fee"] for x in out["paid_twice"]), 2),
              "barely_used": round(sum(x["annual_fee"] for x in out["barely_used"]), 2),
              "replacements": round(sum(x["annual"] for x in out["replacements"]), 2)}
    return {**out, "totals": totals}


def credits_toward_paid(conn, person: str | None = None, on: date | None = None,
                        expiring_now: dict | None = None) -> list[dict]:
    """Credits on a card I hold that pay for something I already pay for directly (Q8 rows with no change: Amex
    Platinum's Uber One credit -> the Uber One Taylor pays $119.88/yr for), each with its status this period from Q2
    (not_activated, unused, partly_used = at stake) and what is left. At-stake ones first, largest first. Read-only."""
    who = person or me()
    rows = run(conn, "q8_what_if", person=who, add=[], today=on or today())
    now = {r["id"]: r for r in (expiring_now or expiring(conn, days=30, person=who, on=on))["items"]}
    out = []
    for c in _setup(rows, set(), False)["credits"]:
        x = now.get(c["credit"]) or {}
        out.append({**c, "status_now": x.get("status"), "remaining": x.get("remaining"), "deadline": x.get("deadline"),
                    "at_stake": x.get("status") in AT_STAKE})
    return sorted(out, key=lambda c: (not c["at_stake"], -(c["remaining"] or 0), -c["netted"], c["credit"]))


def my_perks(conn, person: str | None = None) -> dict:
    rows = run(conn, "my_perks", person=person or me())
    groups: dict[str, dict] = {}
    for r in rows:
        g = groups.setdefault(r["from_id"], {"from_id": r["from_id"], "from": r["from_name"], "perks": []})
        g["perks"].append({k: r[k] for k in ("kind", "id", "name", "amount", "period", "category", "source", "route")})
    return {"count": len(rows), "by_source": list(groups.values())}


def renewals(conn, days: int = 30, person: str | None = None, on: date | None = None) -> list[dict]:
    return run(conn, "renewals", person=person or me(), today=on or today(), days=days)


BRIEF_WINDOW = {"early": 45, "monthly_checkin": 30, "just_tell_me": 14}   # days ahead, by nudge_style


def weekly_brief(conn, person: str | None = None, on: date | None = None) -> dict:
    """Watcher: what to activate, what to use by when, what renews, money found. Window set by nudge_style."""
    persona = person_settings(conn, person)
    days = BRIEF_WINDOW.get(persona.get("nudge_style"), 30)
    e = expiring(conn, days=days, person=person, on=on)
    verdicts = {x["item"]: x for x in keep_or_cancel(conn, person=person, on=on)}
    plan = best_setup(conn, person=person, on=on)
    dropping = {x["item"]: x for x in plan["drop"]}
    kept = {x["item"]: x for x in plan["kept_to_avoid_losing"]}
    renew = []
    for r in renewals(conn, days=days, person=person, on=on):
        v = verdicts.get(r["id"])
        note = ("best setup drops it" if r["id"] in dropping else
                f"keep: {kept[r['id']]['why']}" if r["id"] in kept else (v["verdict"] if v else None))
        renew.append({**r, "verdict": v["verdict"] if v else None, "note": note})
    return {
        "today": on or today(), "window_days": days, "nudge_style": persona.get("nudge_style"),
        "headline": summary(conn, person=person, on=on)["headline"],
        "activate": [r for r in e["items"] if r["status"] == "not_activated"],
        "use_by": [r for r in e["items"] if r["status"] in ("unused", "partly_used")],
        "no_usage_logged": e["no_usage_logged"],
        "renewals": renew,
        "money_found": {"best_setup_saving": plan["annual_saving"], "duplicates_waste": duplicates(conn, person)[
            "annual_waste_total"], "at_stake": e["at_stake_total"]},
    }


# CLI -----------------------------------------------------------------------------------------------------------------
def _route(r: list) -> str:
    return " → ".join(r)


def main() -> int:
    t = today()
    with connect() as conn:
        print(f"Doubletake — {me()} (synthetic demo persona) — today {t} — informational, not financial advice\n")
        d = duplicates(conn)
        print(f"Q1 DUPLICATES — {money(d['annual_waste_total'])}/yr in redundant paid routes")
        for r in d["paid"]:
            print(f"  {r['name']}: keep {_route(r['keep']['route'])}")
            for x in r["redundant"]:
                print(f"      redundant {_route(x['route'])}  ({money(x['annual_cost'])}/yr)")
        print("  Covered twice, nothing to cancel ($0):")
        for r in d["free_overlaps"]:
            print(f"    {r['name']}: " + " | ".join(_route(x["route"]) for x in [r["keep"], *r["redundant"]]))

        e = expiring(conn, days=30)
        print(f"\nQ2 USE IT OR LOSE IT (next 30 days) — {money(e['at_stake_total'])} at stake")
        for r in e["items"]:
            print(f"  {r['status']:<16} {money(r['remaining'] or 0):>7}  {r['name']} ({r['from_name']}) "
                  f"by {r['deadline']} [{r['days_left']}d]")

        for item in ("apple_one_individual", "verizon_unlimited_plus"):
            c = cancel_ripple(conn, item)
            print(f"\nQ3 CANCEL RIPPLE — {item}: saves {money(c['annual_saving'])}/yr"
                  + (f" + unknown ({', '.join(c['unknown_costs'])})" if c["unknown_costs"] else ""))
            for r in c["lost"]:
                print(f"  lost          {r['name']}" + (f"  (you use it {r['you_use']})" if r["you_use"] else ""))
            for r in c["still_covered"]:
                print(f"  still covered {r['name']} via {_route(r['remaining_routes'][0])}")

        for goal in ("save_most", "keep_favorites"):
            print(f"\nQ7 KEEP OR CANCEL — goal {goal}")
            for it in keep_or_cancel(conn, goal=goal):
                print(f"  {it['score']:>9.2f}  {it['verdict']:<19} {it['name']}")
        a1 = keep_or_cancel(conn, goal="save_most", item="apple_one_individual")[0]
        print(f"\n  Reasons for {a1['name']} (save_most, score {a1['score']}):")
        for r in a1["reasons"]:
            print(f"    {r['text']}   [{_route(r['route'])}]")

        b = best_setup(conn)
        print(f"\nQ4 BEST SETUP ({b['goal']}) — save {money(b['annual_saving'])}/yr")
        for x in b["drop"]:
            print(f"  drop {x['name']} ({x['score']}) saves {money(x['saving'])}/yr"
                  + "".join(f" — {r['text']}" for r in x["replace"])
                  + (f" — loses {', '.join(x['loses'])}" if x["loses"] else ""))
        for k in b["kept_to_avoid_losing"]:
            print(f"  keep {k['name']} ({k['score']}) — {k['why']}")
        for kind in ("rental_car", "phone", "roadside"):
            cv = am_i_covered(conn, kind)
            print(f"\nQ5 AM I COVERED: {kind} — {cv['answer']}")
            for r in cv["not_held"]:
                print(f"  (not held, info only) {r['product_name']}: limit {r['limit']}; {r['requires'] or ''}")
        v = product_value(conn, "chase_sapphire_reserve")
        print(f"\nQ6 VALUE {v['name']}: worth {money(v['worth_to_you'])} vs fee {money(v['annual_fee'])} "
              f"(net {money(v['net'])}; {money(v['available'])} available)")
        for add, rem in (([], ["apple_one_individual"]), (["amex_platinum"], [])):
            w = what_if(conn, add, rem)
            print(f"\nQ8 WHAT IF +{add} -{rem}: cost {w['annual_cost']['change']:+}/yr, waste "
                  f"{w['waste']['before']} -> {w['waste']['after']}, lose {w['used_services_lost']}, "
                  f"coverage +{w['coverage_gained']}")
        e = plan_event(conn)
        print(f"\nQ9 {e['event']} ({e['start']}): pay with {e['pay_with']}; nothing covers {e['nothing_covers']}")
        for u in e["use_before_it_resets"]:
            print(f"  use {money(u['remaining'])} {u['name']} by {u['by']} (fresh {money(u['fresh_at_event'])} at the trip)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
