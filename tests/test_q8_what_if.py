import hashlib

from server import core


def test_what_if(conn):
    digest = hashlib.sha256(core.GRAPH.read_bytes()).hexdigest()
    # no change = today, and today's duplicates match Q1
    same = core.what_if(conn)
    q1 = core.duplicates(conn)
    assert same["waste"] == {"before": q1["annual_waste_total"], "after": q1["annual_waste_total"]}
    assert same["annual_cost"]["change"] == 0 and not same["duplicates_added"] and not same["duplicates_resolved"]
    # remove the Verizon Apple One add-on: resolves Apple TV/Music duplicates, loses iCloud+ (used daily), -$180/yr
    a1 = core.what_if(conn, remove=["apple_one_individual"])
    assert set(a1["duplicates_resolved"]) == {"apple_tv", "apple_music"}
    assert a1["used_services_lost"] == ["iCloud+ 50GB"] and a1["annual_cost"]["change"] == -180.0
    assert a1["waste"] == {"before": 335.88, "after": 155.88}
    # removing the Verizon plan also drops both add-ons taken through it
    vz = core.what_if(conn, remove=["verizon_unlimited_plus"])
    assert vz["used_services_lost"] == ["Disney+ (With Ads)", "Hulu (With Ads)", "iCloud+ 50GB"]
    assert vz["annual_cost"]["change"] == -324.0 and "verizon_unlimited_plus" in vz["annual_cost"]["unpriced"]
    # add a card Alex doesn't hold: new duplicate (Priority Pass), new coverage, +$895
    amex = core.what_if(conn, add=["amex_platinum"])
    assert list(amex["duplicates_added"]) == ["priority_pass_select"]
    assert amex["coverage_gained"] == ["extended_warranty", "phone", "purchase", "rental_car"]
    assert amex["services_gained"] == ["Centurion Lounges"] and amex["annual_cost"]["change"] == 895
    assert core.what_if(conn, add=["no_such_thing"])["unknown_ids"] == ["no_such_thing"]
    # what-if never writes to graph.rl
    assert hashlib.sha256(core.GRAPH.read_bytes()).hexdigest() == digest
