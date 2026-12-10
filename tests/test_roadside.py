"""AAA (curated from mwg.aaa.com) and roadside coverage: covered vs dispatch_only (a hotline, you pay the provider)."""
from server import core


def q(conn, cypher: str) -> list[dict]:
    return [dict(r) for r in conn.execute(cypher, {})]


def test_aaa_import(conn):
    rows = q(conn, """MATCH (:Provider {id: 'aaa'})-[:OFFERS]->(p:Product)-[i:INCLUDES]->(x:Protection)
                           RETURN p.id AS id, p.annual_fee AS fee, x.coverage AS coverage, x.tow_miles AS tow,
                                  x.calls_per_year AS calls, x.locksmith_limit AS locksmith,
                                  x.fuel_included AS fuel, i.source_url AS url, i.as_of AS as_of
                           ORDER BY fee LIMIT 10""")
    assert [(r["id"], r["fee"], r["coverage"], r["tow"], r["calls"], r["locksmith"], r["fuel"]) for r in rows] == [
        ("aaa_classic", 64.99, "covered", 5, 4, 50, False),
        ("aaa_plus", 99.99, "covered", 100, 4, 100, True),
        ("aaa_premier", 124.99, "covered", 200, 4, 150, True)]
    assert all(r["url"].startswith("https://mwg.aaa.com/") and r["as_of"] for r in rows)
    # hotel and Hertz discounts, on each level, from mwg.aaa.com/membership
    disc = q(conn, """MATCH (:Product {id: 'aaa_plus'})-[:INCLUDES]->(d:Discount)-[:APPLIES_TO]->(c:Category)
                           RETURN d.id AS id, d.pct AS pct, c.id AS cat ORDER BY id LIMIT 10""")
    assert [(r["id"], r["pct"], r["cat"]) for r in disc] == [("aaa_plus_hertz", 20, "rental_car"),
                                                              ("aaa_plus_hotels", 10, "travel")]


def test_roadside_coverage_values(conn):
    rows = q(conn, """MATCH (p:Product)-[:INCLUDES]->(x:Protection {kind: 'roadside'})
                           RETURN p.id AS product, x.coverage AS coverage ORDER BY product LIMIT 20""")
    assert {r["product"]: r["coverage"] for r in rows} == {
        "aaa_classic": "covered", "aaa_plus": "covered", "aaa_premier": "covered",
        "chase_sapphire_reserve": "covered",                       # up to $50 per incident, 4 times a year
        "amex_platinum": "dispatch_only", "boa_premium_rewards": "dispatch_only"}


def test_taylor_roadside_aaa_covered_amex_dispatch_only(conn):
    rs = core.am_i_covered(conn, "roadside", person="taylor")
    assert rs["answer"] == "covered by AAA Plus (100-mile tow); your cards only dispatch, you pay"
    assert [(r["product"], r["coverage"], r["tow_miles"]) for r in rs["covered"]] == [("aaa_plus", "covered", 100)]
    assert rs["covered"][0]["route"] == ["taylor", "aaa_plus", "aaa_plus_roadside", "roadside"]
    assert [(r["product"], r["coverage"]) for r in rs["dispatch_only"]] == [("amex_platinum", "dispatch_only")]
    assert "Roadside-Assistance-Hotline" in rs["dispatch_only"][0]["source_url"]


def test_dispatch_only_is_not_covered_twice(conn):
    # AAA Plus (covered) + Amex hotline (dispatch only): no roadside overlap in Q1
    d = core.duplicates(conn, person="taylor")
    assert not [x for x in d["free_overlaps"] if x["id"] == "roadside"]
    # protection routes in Q1 show coverage
    assert all("coverage" in r for x in d["free_overlaps"] if x["kind"] == "Protection"
               for r in [x["keep"], *x["redundant"]])
    # cancelling AAA Plus loses roadside: the hotline does not keep it covered
    rip = core.cancel_ripple(conn, "aaa_plus", person="taylor")
    assert [x["id"] for x in rip["lost"] if x["kind"] == "Protection"] == ["aaa_plus_roadside"]


def test_only_dispatch_answer(conn):
    # Taylor without AAA: what-if coverage has no roadside, since a hotline where you pay is not coverage
    w = core.what_if(conn, remove=["aaa_plus"], person="taylor")
    assert "roadside" in w["coverage_lost"] and "roadside" not in w["coverage_after"]


def test_alex_figures_unchanged(conn):
    assert core.summary(conn)["headline"] == "Save $648/yr · Use $2,230 by Dec 31"
    assert core.am_i_covered(conn, "roadside")["answer"] == "covered by Chase Sapphire Reserve (up to $50)"


def test_q7_only_real_coverage_is_not_enough_data(conn):
    # Taylor: AAA Plus is the only roadside coverage that pays (Amex only dispatches): an unvalued reason that can only
    # add, so "not enough data" (score -99.99 is within reach of an unknown value), not "consider cancelling"
    aaa, = core.keep_or_cancel(conn, item="aaa_plus", person="taylor")
    assert (aaa["score"], aaa["verdict"], aaa["only_coverage"]) == (-99.99, "not enough data", ["roadside"])
    assert {"points": 0.0, "route": ["taylor", "aaa_plus", "aaa_plus_roadside", "roadside"],
            "text": "Your only roadside coverage that pays (American Express Platinum Card only dispatches); "
                    "no price in the data, so this can only add"} in aaa["reasons"]
    # a dispatch-only hotline is never "only coverage"
    amex, = core.keep_or_cancel(conn, item="amex_platinum", person="taylor")
    assert "roadside" not in amex["only_coverage"]


def test_q4_keeps_only_real_coverage(conn):
    b = core.best_setup(conn, person="taylor")
    assert b["drop"] == [] and b["annual_saving"] == 0
    assert {"item": "aaa_plus", "name": "AAA Plus", "score": -99.99,
            "why": "your only roadside coverage that pays; your cards only dispatch"} in b["kept_to_avoid_losing"]
    assert core.summary(conn, person="taylor")["headline"] == "Use $495 by Dec 31"   # no "Save $0/yr" (Dec 9)


def test_headlines_unchanged_for_alex_and_jordan(conn):
    assert core.summary(conn, person="alex")["headline"] == "Save $648/yr · Use $2,230 by Dec 31"
    assert core.summary(conn, person="jordan")["headline"] == "Save $156/yr"
    csr, = core.keep_or_cancel(conn, item="chase_sapphire_reserve", person="alex")
    assert csr["verdict"] == "keep"
    assert [r["text"] for r in csr["reasons"] if r["text"].startswith("Your only")] == [
        "Your only extended warranty, purchase, rental car, roadside and travel coverage that pays; "
        "no price in the data, so this can only add"]
