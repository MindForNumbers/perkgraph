"""make export: write every API response the page uses to web/data/<key>.json, then copy web/ to dist/.

dist/ then works as a static site (e.g. GitHub Pages): web/app.js falls back to data/<key>.json when /api is not
reachable, and Intake shows its flow read-only. Keys match apiKey() in web/app.js: name, or name__k-v_k2-v2.
Reads a temporary copy of graph.rl, so the committed store is never opened for writing. Run it while no server
holds graph.rl. Synthetic people only: every Person that isn't synthetic (your own setup, 'you') is deleted from the
copy before anything is read, so no response can include it.

    python scripts/export_web.py                 # make export
    python scripts/export_web.py --check-public  # make pages: exit 1 if graph.rl holds any source='user' data

Informational, not financial advice.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import relate  # noqa: E402

from server import api, core  # noqa: E402

WEB, DIST = ROOT / "web", ROOT / "dist"
GOALS = ["save_most", "keep_favorites", "travel", "fewest_products"]
RIPPLE_ITEMS = {                                              # web/app.js RIPPLE
    "alex": ["apple_one_individual", "verizon_unlimited_plus", "peacock_premium", "walmart_plus"],
    "jordan": ["disney_hulu_ads", "spotify_premium_student"],
    "taylor": ["amex_platinum", "capital_one_venture_x", "uber_one", "clear_plus"],
}
RIPPLE_KINDS = {"credit_card", "membership"}                  # web/app.js RIPPLE_KINDS: held cards and memberships too
PROTECTION_KINDS = ["rental_car", "phone", "travel", "purchase", "extended_warranty", "roadside"]
NO_PERSON = {"people", "query_text", "sample_guide", "setup_catalog", "whatif_examples"}           # web/app.js NO_PERSON

# Live only (Home's "Try your own" results, Build your setup): never exported; the static copy says "Run locally".
LIVE_ONLY = {"what_if_summary", "setup_catalog"}   # setup_catalog: Build your setup is live only

# Every GET the screens make for one person: (name, params)
GETS: list[tuple[str, dict]] = [
    ("nodes", {}), ("summary", {}), ("duplicates", {}), ("weekly_brief", {}), ("my_perks", {}), ("best_setup", {}),
    ("expiring", {"days": 30}), ("expiring", {"days": 120}), ("plan_event", {}),
    *[("query_text", {"file": f.stem}) for f in sorted(core.QUERIES.glob("*.cypher"))],   # every file: the Cypher toggles
    ("sample_guide", {}), ("renewals", {"days": 365}), ("people", {}),
    ("whatif_examples", {}), ("graph_view", {}), ("holdings", {}),   # holdings: Cancel ripple's chips     # Home's three what-if cases, computed by what_if (web/data/whatif_examples.json)
    *[("best_setup", {"goal": g}) for g in GOALS],
    *[("keep_or_cancel", {"goal": g}) for g in GOALS],
]


def key(name: str, params: dict) -> str:
    return name + ("__" + "_".join(f"{k}-{v}" for k, v in params.items()) if params else "")


USER_LABELS = "Person|Provider|Product|Bundle|Service|Credit|Stipend|Protection|Discount|Category|Usage|LifeEvent"


def strip_private_people(conn) -> list[str]:
    """Delete every Person that isn't synthetic (and the Usage rows it logged) from this connection's store: the
    export's temporary copy, never graph.rl. Returns the ids removed."""
    ids = [r["id"] for r in conn.execute("MATCH (p:Person) WHERE coalesce(p.synthetic, true) = false "
                                         "OR p.source = 'user' RETURN p.id AS id LIMIT 50")]
    for pid in ids:
        conn.execute("MATCH (:Person {id: $p})-[:LOGGED]->(u:Usage) DETACH DELETE u", {"p": pid})
        conn.execute("MATCH (p:Person {id: $p}) DETACH DELETE p", {"p": pid})
    conn.commit()
    return ids


def user_data(conn) -> dict:
    """How many nodes and edges in the store carry source='user' (Intake perks, your setup)."""
    nodes = conn.execute(f"MATCH (n:{USER_LABELS}) WHERE n.source = 'user' RETURN count(n) AS n").single()["n"]
    rels = conn.execute(f"MATCH (:{USER_LABELS})-[r]->(:{USER_LABELS}) WHERE r.source = 'user' "
                        "RETURN count(r) AS n").single()["n"]
    return {"nodes": nodes, "edges": rels}


def check_public() -> int:
    with relate.connect(str(core.GRAPH), read_only=True) as conn:
        u = user_data(conn)
    if u["nodes"] or u["edges"]:
        print(f"graph.rl holds your own data ({u['nodes']} nodes, {u['edges']} edges with source='user': Intake perks or "
              "Build your setup). Run make reset before publishing.", file=sys.stderr)
        return 1
    return 0


STATIC_META = '<meta name="perkgraph-static" content="1">'


def mark_static(html: str) -> str:
    """dist/index.html: add the meta tag web/app.js reads to go static without asking the API (the live page has none)."""
    if STATIC_META in html:
        return html
    head = '<meta charset="utf-8">'
    assert head in html, "web/index.html has no <meta charset> to put the static marker after"
    return html.replace(head, head + "\n" + STATIC_META, 1)


def main() -> int:
    if "--check-public" in sys.argv[1:]:
        return check_public()
    out = WEB / "data"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "graph.rl"
        shutil.copy(core.GRAPH, db)
        with relate.connect(str(db)) as conn:
            conn.autocommit = False
            gone = strip_private_people(conn)
            conn.autocommit = True
            if gone:
                print(f"left out of the export (not synthetic): {', '.join(gone)}")
            written = {}
            def save(name, params, body):
                k = key(name, params)
                (out / f"{k}.json").write_text(json.dumps(body, indent=1))
                written[k] = True
            default = core.me()
            people = [p["id"] for p in api.call(conn, "people")["people"] if p["synthetic"]]
            for who in people:
                # the default person's calls carry no person (web/app.js api()); the others end in person-<id>
                P = {} if who == default else {"person": who}
                def get(name, **params):
                    params = params if name in NO_PERSON else {**params, **P}
                    body = api.call(conn, name, **params)
                    save(name, params, body)
                    return body
                for name, params in GETS:
                    get(name, **params)
                dup_items = {r["item"] for d in api.call(conn, "duplicates", **P)["paid"] for r in d["redundant"]}
                held = {x["id"] for x in api.call(conn, "holdings", **P)["held"] if x["kind"] in RIPPLE_KINDS}
                for item in sorted(set(RIPPLE_ITEMS.get(who, [])) | dup_items | held):
                    get("cancel_ripple", product=item)
                # am_i_covered for each protection kind among the trip's categories (as the trip screen asks)
                ev = api.call(conn, "plan_event", **P)
                for kind in [c for c in ev.get("categories", []) if c in PROTECTION_KINDS]:
                    get("am_i_covered", kind=kind)
            # Intake, read-only, on the default person: the two propose_perks answers for the sample text
            text = api.call(conn, "sample_guide")["text"]
            item = {"type": "Service", "name": "Gym membership at partner gyms", "from": "northwind_labs",
                    "category": "gym", "quote": text}                  # web/app.js SAMPLE_EXTRACTION
            first = api.call(conn, "propose_perks", items=[item])
            (out / "propose_perks__sample.json").write_text(json.dumps(first, indent=1)); written["propose_perks__sample"] = True
            existing = (first.get("questions") or [{}])[0].get("existing_id")
            if existing:
                (out / "propose_perks__sample_linked.json").write_text(
                    json.dumps(api.call(conn, "propose_perks", items=[{**item, "id": existing}]), indent=1))
                written["propose_perks__sample_linked"] = True
    today = core.today().isoformat()
    (out / "meta.json").write_text(json.dumps({"exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                               "today": today, "files": sorted(written)}, indent=1))
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(WEB, DIST)
    index = DIST / "index.html"
    index.write_text(mark_static(index.read_text()))
    print(f"wrote {len(written)} responses to {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}/ and copied "
          f"web/ to dist/ (demo today {today})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
