"""Your graph (#/graph): api.graph_view is the person's own graph, nodes and edges, and make export writes it."""
from server import api

KINDS = {"person", "card", "plan", "membership", "employer", "library", "subscription", "service", "protection",
         "credit", "stipend", "discount"}


def view(conn, who):
    g = api.call(conn, "graph_view", person=who)
    ids = [n["id"] for n in g["nodes"]]
    assert g["person"] == who and len(ids) == len(set(ids)) <= api.GRAPH_MAX_NODES
    assert all(set(n) >= {"id", "label", "name", "kind", "held"} and n["kind"] in KINDS for n in g["nodes"])
    assert all(e["from"] in ids and e["to"] in ids and e["type"] for e in g["edges"])
    return g, {n["id"]: n for n in g["nodes"]}, {(e["from"], e["to"]): e for e in g["edges"]}


def test_alex_apple_routes(conn):
    g, n, e = view(conn, "alex")
    assert n["alex"]["kind"] == "person" and n["chase_sapphire_reserve"]["kind"] == "card"
    assert n["northwind_labs"]["kind"] == "employer" and n["apple_one_individual"]["kind"] == "subscription"
    # both of Q1's routes to Apple TV: included with the card, and paid for in Apple One (billed through Verizon)
    for route in (["alex", "chase_sapphire_reserve", "apple_tv"], ["alex", "apple_one_individual", "apple_tv"]):
        assert all(pair in e for pair in zip(route, route[1:])), route
    assert e[("alex", "apple_one_individual")] == {"from": "alex", "to": "apple_one_individual", "type": "PAYS_FOR",
                                                   "cost": 204, "via_product": "verizon_unlimited_plus"}
    # Peacock: paid directly and chosen through Walmart+, so it is drawn with what sources give
    assert n["peacock_premium"]["kind"] == "service" and e[("alex", "peacock_premium")]["cost"] == 155.88
    assert e[("walmart_plus", "peacock_premium")]["chosen"] is True
    assert n["paramount_plus_essential"]["held"] is False                  # the pick-one Alex didn't choose
    assert n["netflix_standard"]["kind"] == "subscription"                 # paid directly, nothing else gives it
    # every route duplicates() returns is drawn, edge by edge
    for d in api.call(conn, "duplicates", person="alex")["paid"]:
        for r in [d["keep"], *d["redundant"]]:
            assert all(pair in e for pair in zip(r["route"], r["route"][1:])), r["route"]


def test_jordan_small_graph(conn):
    g, n, e = view(conn, "jordan")
    assert ("spotify_premium_student", "hulu_ads") in e and ("disney_hulu_ads", "hulu_ads") in e
    assert n["first_tech_cell_phone"]["kind"] == "protection" and g["dropped"] == {"not_held": 0, "discounts": 0,
                                                                                   "over_cap": 0}


def test_taylor_roadside_covered_and_dispatch_only(conn):
    g, n, e = view(conn, "taylor")
    assert n["aaa_plus_roadside"]["coverage"] == "covered" and ("aaa_plus", "aaa_plus_roadside") in e
    assert n["amex_plat_roadside"]["coverage"] == "dispatch_only" and ("amex_platinum", "amex_plat_roadside") in e


def test_cap_drops_not_held_then_discounts(conn, monkeypatch):
    monkeypatch.setattr(api, "GRAPH_MAX_NODES", 60)
    g, n, e = view(conn, "alex")
    assert g["dropped"]["not_held"] == 1 and g["dropped"]["discounts"] == 6
    assert not any(x["kind"] == "discount" or not x["held"] for x in g["nodes"])
    monkeypatch.setattr(api, "GRAPH_MAX_NODES", 20)
    g, n, e = view(conn, "alex")
    assert len(n) == 20 and g["dropped"]["over_cap"] > 0 and "chase_sapphire_reserve" in n


def test_export_includes_graph_view():
    import sys
    from server.main import WEB
    sys.path.insert(0, str(WEB.parent / "scripts"))
    import export_web
    assert ("graph_view", {}) in export_web.GETS and "graph_view" not in export_web.LIVE_ONLY | export_web.NO_PERSON
