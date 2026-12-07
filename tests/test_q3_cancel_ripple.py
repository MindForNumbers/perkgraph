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
