"""PerkGraph core: run the queries in queries/*.cypher against graph.rl and shape the results.

The graph does the facts (every row carries its route); this module only adds what the spec allows in "small Python
over query results": summary totals, goal weights and plain-language reasons. Never writes to graph.rl.

    python -m server.core                       # prints questions 1, 2, 3 and 7 for the demo persona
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
PERSONA = ROOT / "data" / "persona.yaml"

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


def connect(path: Path = GRAPH):
    return relate.connect(str(path), read_only=True)


def run(conn, name: str, **params) -> list[dict]:
    return [dict(r) for r in conn.execute((QUERIES / f"{name}.cypher").read_text(), params)]


def money(x: float) -> str:
    return f"${x:,.0f}" if float(x).is_integer() or abs(x) >= 100 else f"${x:,.2f}"


# Q1 ------------------------------------------------------------------------------------------------------------------
def duplicates(conn, person: str | None = None) -> dict:
    rows = run(conn, "q1_duplicates", person=person or me())
    paid = [r for r in rows if r["status"] == "paid_duplicate"]
    free = [r for r in rows if r["status"] == "covered_twice_nothing_to_cancel"]
    # A redundant paid route can duplicate several services (Apple One → Apple TV and Apple Music): count it once.
    redundant = {x["item"]: x["annual_cost"] for r in paid for x in r["redundant"] if x["annual_cost"] > 0}
    return {"paid": paid, "free_overlaps": free, "redundant_routes": redundant,
            "annual_waste_total": round(sum(redundant.values()), 2)}


# Q2 ------------------------------------------------------------------------------------------------------------------
AT_STAKE = ("not_activated", "unused", "partly_used")


def expiring(conn, days: int = 30, person: str | None = None, on: date | None = None) -> dict:
    rows = run(conn, "q2_unused_expiring", person=person or me(), today=on or today(), days=days)
    total = sum(r["remaining"] or 0 for r in rows if r["status"] in AT_STAKE)
    return {"items": rows, "at_stake_total": round(total, 2),
            "no_usage_logged": [r for r in rows if r["status"] == "no_usage_logged"]}


# Q3 ------------------------------------------------------------------------------------------------------------------
def cancel_ripple(conn, item: str, person: str | None = None) -> dict:
    rows = run(conn, "q3_cancel_ripple", person=person or me(), item=item)
    costs = [r for r in rows if r["kind"] == "Cost"]
    return {
        "item": item,
        "lost": [r for r in rows if r["status"] == "lost"],
        "still_covered": [r for r in rows if r["status"] == "still_covered"],
        "stops_paying": costs,
        "annual_saving": round(sum(r["annual_amount"] or 0 for r in costs), 2),
        "unknown_costs": [r["id"] for r in costs if r["annual_amount"] is None],
    }


# Q7 ------------------------------------------------------------------------------------------------------------------
def _reason(r: dict, w: dict) -> tuple[float, str, str | None]:
    """(points, sentence, flag); flag is 'unpriced' (fee unknown) or 'no_value' (a used perk without a value)."""
    name, amt = r["target_name"], r["amount"]
    if r["reason"] == "fee":
        if amt is None:
            return 0.0, f"{name}: price not listed yet", "unpriced"
        return -w["fee"] * amt, f"−{money(amt)}/yr fee", None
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
        return 0.0, f"$0 {name}: you use it ({r['freq']}), value not listed", "no_value"
    favorite = eff >= FAVORITE_STRENGTH
    use = 1.0 if favorite else min(1.0, eff / FULL_USE_STRENGTH)
    k = w["perk"] * (w["favorite"] if favorite else 1) * (w["travel"] if r["travel"] else 1)
    pts = min(k, PERK_CAP) * amt * use
    faded = r["days_since"] is not None and r["days_since"] >= 60
    how = f"not used in {r['days_since']} days" if faded else f"you use it ({r['freq']})"
    return pts, f"+{money(pts)} {name}, {how}", None


def keep_or_cancel(conn, goal: str | None = None, item: str | None = None,
                   person: str | None = None, on: date | None = None) -> list[dict]:
    goal = goal or _persona()["person"]["goal"]
    w = GOALS[goal]
    who = person or me()
    rows = run(conn, "q7_keep_or_cancel", person=who, today=on or today())
    items: dict[str, dict] = {}
    for r in rows:
        it = items.setdefault(r["item"], {"item": r["item"], "name": r["item_name"], "owner": r["item_owner"],
                                          "goal": goal, "score": 0.0, "reasons": [], "flags": set()})
        pts, text, flag = _reason(r, w)
        it["score"] += pts
        it["reasons"].append({"points": round(pts, 2), "text": text, "route": r["route"]})
        if flag:
            it["flags"].add(flag)
    for it in items.values():
        if w["product"]:
            it["score"] -= w["product"]
            it["reasons"].append({"points": -w["product"], "text": f"−{w['product']} one more product to manage",
                                  "route": [who, it["item"]]})
        it["score"] = round(it["score"], 2)
        fee = next((r["amount"] for r in rows if r["item"] == it["item"] and r["reason"] == "fee"), None) or 0
        close = max(CLOSE_CALL_MIN, CLOSE_CALL_PCT * fee)
        it["verdict"] = ("price not listed" if "unpriced" in it["flags"]
                         else "not enough data" if "no_value" in it["flags"]
                         else "close call" if abs(it["score"]) <= close
                         else "keep" if it["score"] > 0 else "consider cancelling")
    # Two "consider cancelling" items that are each other's only other route to a service I use: warn on both.
    cancel = {k for k, v in items.items() if v["verdict"] == "consider cancelling"}
    seen = set()
    for r in rows:
        if r["reason"] != "perk" or not (r["effective_strength"] or 0) or not r["route_items"]:
            continue
        routes = set(r["route_items"])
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
    out = sorted(items.values(), key=lambda x: x["score"])
    return [x for x in out if x["item"] == item] if item else out


# CLI -----------------------------------------------------------------------------------------------------------------
def _route(r: list) -> str:
    return " → ".join(r)


def main() -> int:
    t = today()
    with connect() as conn:
        print(f"PerkGraph — {me()} (synthetic demo persona) — today {t} — informational, not financial advice\n")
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
