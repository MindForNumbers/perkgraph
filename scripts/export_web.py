"""make export: write every API response the page uses to web/data/<key>.json, then copy web/ to dist/.

dist/ then works as a static site (e.g. GitHub Pages): web/app.js falls back to data/<key>.json when /api is not
reachable, and Intake shows its flow read-only. Keys match apiKey() in web/app.js: name, or name__k-v_k2-v2.
Reads a temporary copy of graph.rl, so the committed store is never opened for writing. Run it while no server
holds graph.rl. Informational, not financial advice.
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
EVENT = "hawaii_trip_2027"                                    # web/app.js EVENT
GOALS = ["save_most", "keep_favorites", "travel", "fewest_products"]
RIPPLE_ITEMS = ["apple_one_individual", "verizon_unlimited_plus", "peacock_premium", "walmart_plus"]
PROTECTION_KINDS = ["rental_car", "phone", "travel", "purchase", "extended_warranty", "roadside"]

# Every GET the screens make: (name, params)
GETS: list[tuple[str, dict]] = [
    ("nodes", {}), ("summary", {}), ("duplicates", {}), ("weekly_brief", {}), ("my_perks", {}), ("best_setup", {}),
    ("expiring", {"days": 30}), ("expiring", {"days": 120}), ("plan_event", {"event": EVENT}),
    ("query_text", {"file": "q1_duplicates"}), ("sample_guide", {}), ("renewals", {"days": 365}),
    *[("best_setup", {"goal": g}) for g in GOALS],
    *[("keep_or_cancel", {"goal": g}) for g in GOALS],
    *[("cancel_ripple", {"product": p}) for p in RIPPLE_ITEMS],
]


def key(name: str, params: dict) -> str:
    return name + ("__" + "_".join(f"{k}-{v}" for k, v in params.items()) if params else "")


def main() -> int:
    out = WEB / "data"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "graph.rl"
        shutil.copy(core.GRAPH, db)
        with relate.connect(str(db)) as conn:
            written = {}
            def save(k, body):
                (out / f"{k}.json").write_text(json.dumps(body, indent=1))
                written[k] = True
            for name, params in GETS:
                save(key(name, params), api.call(conn, name, **params))
            # am_i_covered for each protection kind among the trip's categories (as the trip screen asks)
            for kind in [c for c in api.call(conn, "plan_event", event=EVENT)["categories"] if c in PROTECTION_KINDS]:
                save(key("am_i_covered", {"kind": kind}), api.call(conn, "am_i_covered", kind=kind))
            # Intake, read-only: the two propose_perks answers for the sample text (propose writes nothing)
            text = api.call(conn, "sample_guide")["text"]
            item = {"type": "Service", "name": "Gym membership at partner gyms", "from": "northwind_labs",
                    "category": "gym", "quote": text}                  # web/app.js SAMPLE_EXTRACTION
            first = api.call(conn, "propose_perks", items=[item])
            save("propose_perks__sample", first)
            existing = (first.get("questions") or [{}])[0].get("existing_id")
            if existing:
                save("propose_perks__sample_linked", api.call(conn, "propose_perks", items=[{**item, "id": existing}]))
    today = core.today().isoformat()
    (out / "meta.json").write_text(json.dumps({"exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                               "today": today, "files": sorted(written)}, indent=1))
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(WEB, DIST)
    print(f"wrote {len(written)} responses to {out.relative_to(ROOT)}/ and copied web/ to dist/ (demo today {today})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
