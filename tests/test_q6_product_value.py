from server import core


def test_product_value(conn):
    csr = core.product_value(conn, "chase_sapphire_reserve")
    assert csr["annual_fee"] == 795 and csr["worth_to_you"] == 1108.45 and csr["net"] == 313.45
    lines = {x["name"]: x for x in csr["lines"]}
    assert lines["DoorDash promos"]["worth"] == 285 and lines["DoorDash promos"]["available"] == 420
    assert lines["StubHub / viagogo credit"]["note"] == "not activated"
    assert lines["Apple TV"]["route"] == ["alex", "chase_sapphire_reserve", "apple_tv"]
    # net equals the Q7 save_most score (same rules, unweighted)
    q7 = core.keep_or_cancel(conn, goal="save_most", item="chase_sapphire_reserve")[0]
    assert csr["net"] == q7["score"]
    a1 = core.product_value(conn, "apple_one_individual")
    assert (a1["annual_fee"], a1["worth_to_you"], a1["net"]) == (180.0, 45.0, -135.0)
    assert {x["name"]: x["note"] for x in a1["lines"]}["Apple TV"] == "also via Chase Sapphire Reserve"
    prime = core.product_value(conn, "amazon_prime")
    assert prime["used_without_value"] == ["Amazon Prime free shipping"]
    assert core.product_value(conn, "verizon_unlimited_plus")["net"] is None     # plan price not listed
