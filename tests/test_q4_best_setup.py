from server import core


def test_best_setup(conn):
    b = core.best_setup(conn, goal="save_most")
    assert [x["item"] for x in b["drop"]] == ["peacock_premium", "apple_one_individual",
                                              "disney_hulu_espn_select_ads", "spotify_premium"]
    # "not both": Walmart+ is kept because dropping it too would lose Peacock, which Alex uses
    assert [k["item"] for k in b["kept_to_avoid_losing"]] == ["walmart_plus"]
    assert "Peacock Premium (With Ads)" in b["kept_to_avoid_losing"][0]["why"]
    # drops report what they lose; dropping Peacock direct loses nothing (still via Walmart+)
    loses = {x["item"]: x["loses"] for x in b["drop"]}
    assert loses["peacock_premium"] == [] and loses["apple_one_individual"] == ["iCloud+ 50GB (daily)"]
    assert b["annual_saving"] == 635.76
    assert b["annual_cost_after"] == round(b["annual_cost_today"] - 635.76, 2)
    # never drops "not enough data" items (Costco, Prime) or keepers
    assert not {"costco_gold_star", "amazon_prime", "chase_sapphire_reserve", "local_gym_membership"} & set(loses)
    # goal changes the plan: keep_favorites keeps Apple One (close call) and saves less
    fav = core.best_setup(conn, goal="keep_favorites")
    assert "apple_one_individual" not in [x["item"] for x in fav["drop"]] and fav["annual_saving"] == 455.76
