from server import core


def test_am_i_covered(conn):
    rc = core.am_i_covered(conn, "rental_car")
    # Alex holds no product with rental car protection in the graph (Sapphire Reserve's guide is not curated yet)
    assert rc["covered"] == []
    assert {r["product"] for r in rc["not_held"]} == {"amex_platinum", "boa_premium_rewards"}
    amex = next(r for r in rc["not_held"] if r["product"] == "amex_platinum")
    assert amex["coverage"] == "secondary" and amex["pay_with"] == "amex_platinum"
    assert amex["requires"].startswith("Reserve and pay for the entire rental with the card")
    assert amex["route"] == ["amex_platinum", "amex_plat_car_rental", "rental_car"] and amex["source_url"]
    phone = core.am_i_covered(conn, "phone")["not_held"]
    assert [(r["product"], r["limit"]) for r in phone] == [
        ("amex_platinum", 800), ("capital_one_venture_x", 800), ("first_tech_choice_rewards", 600)]
    assert core.am_i_covered(conn, "roadside") == {"kind": "roadside", "covered": [], "not_held": []}
