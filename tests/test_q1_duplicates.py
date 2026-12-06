from server import core


def test_duplicates(conn):
    d = core.duplicates(conn)
    paid = {r["id"]: r for r in d["paid"]}
    assert set(paid) == {"apple_tv", "apple_music", "peacock_premium"}
    # Apple TV: keep the free Sapphire Reserve route, the Verizon Apple One add-on ($15/mo) is redundant
    tv = paid["apple_tv"]
    assert tv["keep"]["route"] == ["alex", "chase_sapphire_reserve", "apple_tv"]
    assert [x["route"] for x in tv["redundant"]] == [["alex", "apple_one_individual", "apple_tv"]]
    assert tv["redundant"][0]["via_product"] == "verizon_unlimited_plus"
    assert tv["annual_waste"] == 180.0
    # Peacock: Walmart+ pick (CHOSE) is kept, the direct $12.99/mo subscription is redundant
    assert paid["peacock_premium"]["keep"]["item"] == "walmart_plus"
    assert paid["peacock_premium"]["annual_waste"] == 155.88
    # Free overlaps come back separately with $0 and are not in the total
    assert {r["id"] for r in d["free_overlaps"]} == {"headspace", "linkedin_learning"}
    assert all(r["annual_waste"] == 0 for r in d["free_overlaps"])
    # Apple One counted once even though it duplicates two services
    assert d["redundant_routes"] == {"apple_one_individual": 180.0, "peacock_premium": 155.88}
    assert d["annual_waste_total"] == 335.88
    # Not duplicates: Paramount+ (Walmart+ pick not chosen), Netflix (Verizon add-on not taken)
    ids = {r["id"] for r in d["paid"] + d["free_overlaps"]}
    assert not ids & {"paramount_plus_essential", "netflix_ads", "netflix_standard"}
