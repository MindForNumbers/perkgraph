"""Home's "What if…" examples: web/data/whatif_examples.json is what what_if() says, never hand-typed."""
import json
import sys

from server import api, core
from server.main import WEB


def test_examples_are_what_if_output(conn):
    ex = api.call(conn, "whatif_examples")["examples"]
    assert [(e["person"], e["add"], e["remove"]) for e in ex] == [
        ("alex", [], ["verizon_unlimited_plus"]), ("alex", ["amex_platinum"], []), ("jordan", [], ["disney_hulu_ads"])]
    for e in ex:
        w = core.what_if(conn, e["add"], e["remove"], person=e["person"])
        assert e["what_if"] == w
        assert e["cost_per_year"]["change"] == w["net_cost"]["change"]
        assert e["cost_per_year"]["gross_change"] == w["annual_cost"]["change"]
        assert [x["name"] for x in e["lose"]] == w["services_lost"]
        assert {x["name"] for x in e["lose"] if x["used"]} == set(w["used_services_lost"])
        assert {o["id"] for o in e["new_overlaps"]} == set(w["duplicates_added"])
    drop_verizon, add_amex, drop_disney = ex
    assert drop_verizon["cost_per_year"]["change"] == -348.0 and drop_verizon["cost_per_year"]["unpriced"] == ["verizon_unlimited_plus"]
    assert {x["name"]: x["freq"] for x in drop_verizon["lose"]}["iCloud+ 50GB"] == "daily"
    assert add_amex["cost_per_year"]["change"] == 739.12 and add_amex["cost_per_year"]["gross_change"] == 895.0
    assert [o["id"] for o in add_amex["new_overlaps"]] == ["priority_pass_select"]
    assert drop_disney["cost_per_year"]["change"] == -155.88 and drop_disney["label"].startswith("Jordan drops ")


def test_exported_file_matches_what_if(conn, tmp_path):
    """The exported file holds exactly the adapter's answer (export_web writes api.call's body as JSON)."""
    sys.path.insert(0, str(WEB.parent / "scripts"))
    import export_web
    assert ("whatif_examples", {}) in export_web.GETS and "whatif_examples" in export_web.NO_PERSON
    body = api.call(conn, "whatif_examples")
    f = WEB / "data" / "whatif_examples.json"
    if f.exists():                                   # after make export: the file on disk is the same answer
        assert json.loads(f.read_text()) == json.loads(json.dumps(body))


def test_holdings_and_try_your_own(conn):
    h = api.call(conn, "holdings", person="taylor")
    held = {x["id"] for x in h["held"]}
    assert {"amex_platinum", "capital_one_venture_x", "uber_one", "clear_plus"} <= held
    assert not held & {x["id"] for x in h["addable"]} and "chase_sapphire_reserve" in {x["id"] for x in h["addable"]}
    e = api.call(conn, "what_if_summary", add=["chase_sapphire_reserve"], remove=["amex_platinum"], person="taylor")
    assert e["what_if"] == core.what_if(conn, ["chase_sapphire_reserve"], ["amex_platinum"], person="taylor")
