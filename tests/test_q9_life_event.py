from datetime import date

from server import core


def test_life_event(conn):
    e = core.plan_event(conn, "hawaii_trip_2027")
    assert e["start"] == date(2027, 3, 12) and sorted(e["categories"]) == ["dining", "rental_car", "travel"]
    by_id = {r["id"]: r for r in e["checklist"]}
    assert set(by_id) == {"csr_travel_credit", "csr_the_edit_credit", "csr_global_entry_credit", "csr_dining_credit",
                          "priority_pass_select", "csr_rental_car", "csr_trip_insurance", "csr_trip_delay"}
    rc = by_id["csr_rental_car"]
    assert rc["category"] == "rental_car" and rc["amount"] == 75000 and rc["requires"].startswith("Decline")
    # travel credit: $160 left now, resets Mar 10 (anniversary) -> a fresh $300 covers the trip
    tr = by_id["csr_travel_credit"]
    assert (tr["now"]["remaining"], tr["now"]["deadline"]) == (160, date(2027, 3, 10))
    assert (tr["at_event"]["remaining"], tr["at_event"]["period"]) == (300, "2027-03-10..2028-03-10")
    assert {u["name"]: (u["remaining"], u["by"]) for u in e["use_before_it_resets"]} == {
        "Annual travel credit": (160, date(2027, 3, 10)), "Exclusive Tables dining credit": (150, date(2026, 12, 31))}
    assert tr["route"] == ["alex", "chase_sapphire_reserve", "csr_travel_credit", "travel"]
    assert e["pay_with"] == {"dining": "Chase Sapphire Reserve", "travel": "Chase Sapphire Reserve",
                             "rental_car": "Chase Sapphire Reserve"}
    assert e["nothing_covers"] == [] and e["activate_first"] == []
    # $today override moves "now" but not the trip's period
    later = core.plan_event(conn, "hawaii_trip_2027", on=date(2027, 3, 11))
    assert {r["id"]: r for r in later["checklist"]}["csr_travel_credit"]["now"]["remaining"] == 300
