from server import core


def test_am_i_covered(conn):
    rc = core.am_i_covered(conn, "rental_car")
    # Sapphire Reserve covers rental cars (primary, $75,000) if Alex declines the CDW and pays with the card
    assert [(r["product"], r["coverage"], r["limit"], r["pay_with"]) for r in rc["covered"]] == [
        ("chase_sapphire_reserve", "primary", 75000, "chase_sapphire_reserve")]
    assert rc["covered"][0]["requires"].startswith("Decline the rental company's collision insurance")
    assert rc["covered"][0]["route"] == ["alex", "chase_sapphire_reserve", "csr_rental_car", "rental_car"]
    assert {r["product"] for r in rc["not_held"]} == {"amex_platinum", "boa_premium_rewards"}
    amex = next(r for r in rc["not_held"] if r["product"] == "amex_platinum")
    assert amex["coverage"] == "secondary" and amex["pay_with"] == "amex_platinum"
    assert amex["requires"].startswith("Reserve and pay for the entire rental with the card")
    assert amex["route"] == ["amex_platinum", "amex_plat_car_rental", "rental_car"] and amex["source_url"]
    assert core.am_i_covered(conn, "phone")["covered"] == []          # Sapphire Reserve has no phone protection
    travel = core.am_i_covered(conn, "travel")["covered"]
    assert {r["protection"] for r in travel} == {"csr_trip_insurance", "csr_trip_delay"}
    assert "Third-party" in next(r for r in travel if r["protection"] == "csr_trip_delay")["notes"]
    phone = core.am_i_covered(conn, "phone")["not_held"]
    assert [(r["product"], r["limit"]) for r in phone] == [
        ("amex_platinum", 800), ("capital_one_venture_x", 800), ("first_tech_choice_rewards", 600)]
    # Sapphire Reserve's roadside pays up to $50 per incident: real coverage (test_roadside.py has the AAA cases)
    rs = core.am_i_covered(conn, "roadside")
    assert [(r["product"], r["coverage"], r["limit"]) for r in rs["covered"]] == [("chase_sapphire_reserve", "covered", 50)]
    assert rs["dispatch_only"] == [] and rs["answer"] == "covered by Chase Sapphire Reserve (up to $50)"
