from server import core


def test_cancel_ripple(conn):
    a1 = core.cancel_ripple(conn, "apple_one_individual")
    assert {r["id"] for r in a1["lost"]} == {"apple_arcade", "icloud_plus_50gb"}
    assert {r["id"]: r["remaining_routes"] for r in a1["still_covered"]} == {
        "apple_tv": [["alex", "chase_sapphire_reserve", "apple_tv"]],
        "apple_music": [["alex", "chase_sapphire_reserve", "apple_music"]],
    }
    icloud = next(r for r in a1["lost"] if r["id"] == "icloud_plus_50gb")
    assert icloud["you_use"] == "daily"
    assert a1["annual_saving"] == 204.0

    vz = core.cancel_ripple(conn, "verizon_unlimited_plus")   # also drops both add-ons taken through the plan
    assert {r["id"] for r in vz["lost"]} == {"apple_arcade", "icloud_plus_50gb", "disney_plus_ads", "hulu_ads",
                                             "espn_select_ads"}
    assert {r["id"] for r in vz["stops_paying"]} == {"verizon_unlimited_plus", "apple_one_individual",
                                                     "disney_hulu_espn_select_ads"}
    assert vz["annual_saving"] == 348.0 and vz["unknown_costs"] == ["verizon_unlimited_plus"]

    pk = core.cancel_ripple(conn, "peacock_premium")          # direct sub: Walmart+ pick still covers it
    assert [r["id"] for r in pk["still_covered"]] == ["peacock_premium"] and pk["lost"] == []


def test_cancel_a_card_flips_the_duplicate_and_reaches_the_trip(conn):
    """Cancel ripple for a card (Dec 9): Sapphire Reserve gave the free route to Apple Music and Apple TV, so they stay
    only through the paid Apple One (the duplicate flips), and the Hawaii trip loses Sapphire's protections."""
    r = core.cancel_ripple(conn, "chase_sapphire_reserve")
    assert {f["id"] for f in r["flips_to_paid"]} == {"apple_music", "apple_tv"}
    for f in r["flips_to_paid"]:
        assert f["was_free_via"] == "chase_sapphire_reserve"
        assert [(x["item"], x["annual_cost"], x["via_product"]) for x in f["now_paid"]] == [
            ("apple_one_individual", 204.0, "verizon_unlimited_plus")]
    assert r["annual_saving"] == 795
    assert r["trip"]["event"] == "hawaii_trip_2027" and r["trip"]["start"].isoformat() == "2027-03-12"
    assert "csr_rental_car" in {x["id"] for x in r["trip"]["protections_lost"]}
    assert "Annual travel credit" in {x["name"] for x in r["trip"]["credits_lost"]}
    lost = {x["id"] for x in r["lost"]}
    assert all(x["id"] in lost for x in r["trip"]["protections_lost"] + r["trip"]["credits_lost"])


def test_flips_only_when_the_cancelled_item_was_the_free_route(conn):
    assert [f["id"] for f in core.cancel_ripple(conn, "walmart_plus")["flips_to_paid"]] == ["peacock_premium"]
    for item in ("apple_one_individual", "peacock_premium", "amazon_prime"):   # paid routes or no duplicate
        r = core.cancel_ripple(conn, item)
        assert r["flips_to_paid"] == [] and r["trip"]["protections_lost"] == [] and r["trip"]["credits_lost"] == []


def test_holdings_name_each_kind_for_the_ripple_chips(conn):
    from server import api
    kinds = {x["id"]: x["kind"] for x in api.holdings(conn, "alex")["held"]}
    assert {k for k, v in kinds.items() if v in ("credit_card", "membership")} == {
        "chase_sapphire_reserve", "walmart_plus", "costco_gold_star", "amazon_prime"}
