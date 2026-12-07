import hashlib

from server import core


def test_what_if(conn):
    digest = hashlib.sha256(core.GRAPH.read_bytes()).hexdigest()
    # no change = today, and today's duplicates match Q1
    same = core.what_if(conn)
    q1 = core.duplicates(conn)
    assert same["waste"] == {"before": q1["annual_waste_total"], "after": q1["annual_waste_total"]}
    assert same["annual_cost"]["change"] == 0 and not same["duplicates_added"] and not same["duplicates_resolved"]
    # remove the Verizon Apple One add-on: resolves Apple TV/Music duplicates, loses iCloud+ (used daily), -$204/yr
    a1 = core.what_if(conn, remove=["apple_one_individual"])
    assert set(a1["duplicates_resolved"]) == {"apple_tv", "apple_music"}
    assert a1["used_services_lost"] == ["iCloud+ 50GB"] and a1["annual_cost"]["change"] == -204.0
    assert a1["waste"] == {"before": 359.88, "after": 155.88}
    # removing the Verizon plan also drops both add-ons taken through it
    vz = core.what_if(conn, remove=["verizon_unlimited_plus"])
    assert vz["used_services_lost"] == ["Disney+ (With Ads)", "Hulu (With Ads)", "iCloud+ 50GB"]
    assert vz["annual_cost"]["change"] == -348.0 and "verizon_unlimited_plus" in vz["annual_cost"]["unpriced"]
    # add a card Alex doesn't hold: new duplicate (Priority Pass), only phone coverage is new (Sapphire Reserve has
    # the rest), +$895 gross
    amex = core.what_if(conn, add=["amex_platinum"])
    assert list(amex["duplicates_added"]) == ["priority_pass_select"]
    assert amex["coverage_gained"] == ["phone"]
    assert amex["services_gained"] == ["Centurion Lounges"] and amex["annual_cost"]["change"] == 895
    # credits toward things Alex already pays for: the streaming credit pays for Peacock (paid directly) and is
    # netted; the Walmart+ credit needs a monthly membership and Alex's is annual, so it is listed, not netted
    cr = {c["credit"]: c for c in amex["credits_toward_what_you_pay"]}
    assert set(cr) == {"amex_plat_digital_entertainment", "amex_plat_walmart_plus"}
    assert cr["amex_plat_digital_entertainment"]["netted"] == 155.88
    assert cr["amex_plat_digital_entertainment"]["pays_for"] == ["Peacock Premium (With Ads)"]
    assert cr["amex_plat_walmart_plus"]["netted"] == 0
    assert cr["amex_plat_walmart_plus"]["status"] == "not counted: requires monthly billing, yours is annual"
    assert cr["amex_plat_walmart_plus"]["conditions"] == "Monthly (not annual) Walmart+ membership only"
    assert amex["net_cost"]["change"] == round(895 - 155.88, 2) == 739.12
    # superset duplicate: Peacock Premium Plus overlaps the Walmart+ Peacock pick; waste is the lower tier's retail
    # price ($155.88), not the Plus price ($239.88)
    plus = core.what_if(conn, add=["peacock_premium_plus"], remove=["peacock_premium"])
    assert plus["waste"] == {"before": 359.88, "after": 359.88}
    assert core.what_if(conn, add=["no_such_thing"])["unknown_ids"] == ["no_such_thing"]
    # what-if never writes to graph.rl
    assert hashlib.sha256(core.GRAPH.read_bytes()).hexdigest() == digest
