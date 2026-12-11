"""make demo: print every finding for the demo persona, each with the graph path that proves it.

Opens graph.rl read-only, so it cannot run while the server holds the store. Informational, not financial advice.
"""
from __future__ import annotations

import sys

from server import core

P = lambda route: " → ".join(str(x) for x in route)  # noqa: E731
m = core.money


def main() -> int:
    t = core.today()
    with core.connect() as c:
        s = core.summary(c)
        print(f"Doubletake · {core.me()} (synthetic demo persona) · today {t} · informational, not financial advice")
        print(f"\n  {s['headline']}   (best setup for goal {s['goal']} · perks about to lapse; two numbers, never summed)")

        d = core.duplicates(c)
        print(f"\n1 DUPLICATES — {m(d['annual_waste_total'])}/yr in redundant paid routes")
        for r in d["paid"]:
            print(f"  {r['name']}: waste {m(r['annual_waste'])}/yr")
            print(f"     keep       {P(r['keep']['route'])}")
            for x in r["redundant"]:
                print(f"     redundant  {P(x['route'])}  ({m(x['annual_cost'])}/yr)")
        for r in d["free_overlaps"]:
            print(f"  {r['name']}: covered twice, nothing to cancel")
            for x in [r["keep"], *r["redundant"]]:
                print(f"     {P(x['route'])}")

        e = core.expiring(c, days=30)
        print(f"\n2 USE IT OR LOSE IT (30 days) — {m(e['at_stake_total'])} at stake")
        for r in e["items"]:
            print(f"  {r['status']:<16} {m(r['remaining'] or 0):>7} by {r['deadline']}  {r['name']}   [{P(r['route'])}]")

        k = core.keep_or_cancel(c)
        print(f"\n3 KEEP OR CANCEL (goal {k[0]['goal'] if k else '-'})")
        for it in k:
            print(f"  {it['verdict']:<20} {it['score']:>9.2f}  {it['name']}")
            for r in it["reasons"]:
                print(f"       {r['text']}   [{P(r['route'])}]")

        b = core.best_setup(c)
        print(f"\n4 BEST SETUP ({b['goal']}) — save {m(b['annual_saving'])}/yr "
              f"({m(b['annual_cost_today'])} → {m(b['annual_cost_after'])})")
        for x in b["drop"]:
            extra = [r["text"] for r in x["replace"]] + ([f"loses {', '.join(x['loses'])}"] if x["loses"] else [])
            print(f"  drop {x['name']}: saves {m(x['saving'])}/yr" + (f" — {'; '.join(extra)}" if extra else ""))
        for x in b["kept_to_avoid_losing"]:
            print(f"  keep {x['name']}: {x['why']}")

        print("\n5 COVERAGE (protections you hold)")
        for kind in ("rental_car", "travel", "purchase", "extended_warranty", "phone", "roadside"):
            cv = core.am_i_covered(c, kind)
            print(f"  {kind}: {cv['answer']}")
            for r in cv["covered"] + cv["dispatch_only"]:
                print(f"    {r['name']} ({r['coverage'] or 'coverage n/a'}) — limit {r['limit']}; {r['conditions'] or ''} "
                      f"{('· requires: ' + r['requires']) if r['requires'] else ''}   [{P(r['route'])}]")

        ev = core.plan_event(c)
        print(f"\n6 LIFE EVENT {ev['event']} (starts {ev['start']}) — pay with {ev['pay_with']}")
        for u in ev["use_before_it_resets"]:
            print(f"  use {m(u['remaining'])} {u['name']} by {u['by']} (fresh {m(u['fresh_at_event'])} at the event)"
                  f"   [{P(u['route'])}]")
        for r in ev["checklist"]:
            print(f"  [{r['category']}] {r['kind']} {r['name']}   [{P(r['route'])}]")
        if ev["nothing_covers"]:
            print(f"  nothing covers: {ev['nothing_covers']}")

        w = core.weekly_brief(c)
        print(f"\n7 WEEKLY BRIEF (next {w['window_days']} days, nudge style {w['nudge_style']})")
        for r in w["activate"]:
            print(f"  activate {r['name']} ({m(r['remaining'] or 0)} by {r['deadline']})   [{P(r['route'])}]")
        for r in w["renewals"]:
            print(f"  renews {r['renews_on']}: {r['name']} {m(r['annual_fee'] or 0)}/yr — {r['note']}   [{P(r['route'])}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
