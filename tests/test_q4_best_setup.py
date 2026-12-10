from server import core


def test_best_setup(conn):
    b = core.best_setup(conn, goal="save_most")
    assert [x["item"] for x in b["drop"]] == ["peacock_premium", "apple_one_individual",
                                              "disney_hulu_espn_select_ads", "spotify_premium"]
    # "not both": Walmart+ is kept because dropping it too would lose Peacock, which Alex uses
    assert [k["item"] for k in b["kept_to_avoid_losing"]] == ["walmart_plus"]
    assert b["kept_to_avoid_losing"][0]["why"] == ("last remaining route to Peacock Premium (With Ads), "
                                                   "which you use monthly")
    # drops report what they lose; dropping Peacock direct loses nothing (still via Walmart+)
    loses = {x["item"]: x["loses"] for x in b["drop"]}
    assert loses["peacock_premium"] == [] and loses["apple_one_individual"] == []
    # iCloud+ is a favorite (daily) with its own price: drop Apple One, replace iCloud+ at $0.99/mo
    a1 = next(x for x in b["drop"] if x["item"] == "apple_one_individual")
    assert [r["text"] for r in a1["replace"]] == ["replace with iCloud+ 50GB at $11.88/yr"]
    assert a1["saving"] == 192.12
    assert loses["disney_hulu_espn_select_ads"] == ["Disney+ (With Ads) (rarely)", "Hulu (With Ads) (rarely)"]
    assert b["annual_saving"] == round(155.88 + 192.12 + 144 + 155.88, 2) == 647.88
    assert b["annual_cost_after"] == round(b["annual_cost_today"] - 647.88, 2)
    # never drops "not enough data" items (Costco, Prime) or keepers
    assert not {"costco_gold_star", "amazon_prime", "chase_sapphire_reserve", "local_gym_membership"} & set(loses)
    # goal changes the plan: keep_favorites keeps Apple One (close call) and saves less
    fav = core.best_setup(conn, goal="keep_favorites")
    assert "apple_one_individual" not in [x["item"] for x in fav["drop"]] and fav["annual_saving"] == 455.76


def test_save_breakdown_reconciles_the_headline(conn):
    """Home's line under the headline (Dec 9): $648 = $360 paid twice + $300 barely used - $12 to keep iCloud+."""
    s = core.summary(conn)
    b = s["save_breakdown"]
    assert b["totals"] == {"paid_twice": 359.88, "barely_used": 299.88, "replacements": 11.88}
    assert round(b["totals"]["paid_twice"] + b["totals"]["barely_used"] - b["totals"]["replacements"], 2) \
        == s["save_per_year"] == 647.88
    assert {x["item"] for x in b["paid_twice"]} == {"peacock_premium", "apple_one_individual"}
    assert {x["item"] for x in b["barely_used"]} == {"disney_hulu_espn_select_ads", "spotify_premium"}
    assert b["replacements"] == [{"for": "apple_one_individual", "service": "iCloud+ 50GB", "annual": 11.88}]
    jordan = core.summary(conn, person="jordan")["save_breakdown"]
    assert jordan["totals"] == {"paid_twice": 155.88, "barely_used": 0, "replacements": 0}
    assert core.summary(conn, person="taylor")["save_breakdown"]["totals"] == {
        "paid_twice": 0, "barely_used": 0, "replacements": 0}
