"""Demo people (data/personas/): synthetic, built from curated products only, each with a real finding; Alex stays
the default and is unchanged by the person parameter."""
import pytest

from server import api


def test_people_lists_alex_first(conn):
    people = api.call(conn, "people")["people"]
    assert [p["id"] for p in people] == ["alex", "jordan", "taylor"]
    assert people[0]["is_me"] and all(p["synthetic"] for p in people)


@pytest.mark.parametrize("name", ["summary", "duplicates", "expiring", "best_setup", "keep_or_cancel", "plan_event",
                                  "weekly_brief", "renewals", "my_perks"])
def test_person_alex_is_the_default(conn, name):
    assert api.call(conn, name, person="alex") == api.call(conn, name)


def test_unknown_person_is_refused(conn):
    with pytest.raises(api.UnknownPerson):
        api.call(conn, "summary", person="nobody")


def test_jordan_pays_twice_for_hulu(conn):
    d = api.call(conn, "duplicates", person="jordan")
    hulu, = d["paid"]
    assert hulu["id"] == "hulu_ads" and hulu["keep"]["item"] == "spotify_premium_student"
    assert [r["item"] for r in hulu["redundant"]] == ["disney_hulu_ads"] and d["annual_waste_total"] == 155.88
    assert api.call(conn, "summary", person="jordan")["headline"] == "Save $156/yr"


def test_taylor_uber_one_credit_lapses_unenrolled(conn):
    e = api.call(conn, "expiring", days=30, person="taylor")
    uber, = [i for i in e["items"] if i["id"] == "amex_plat_uber_one"]
    assert (uber["status"], uber["remaining"], uber["deadline"]) == ("not_activated", 120, "2026-12-31")
    assert uber["route"] == ["taylor", "amex_platinum", "amex_plat_uber_one"]
    assert api.call(conn, "summary", person="taylor")["headline"] == "Save $0/yr · Use $495 by Dec 31"


def test_usage_is_per_person(conn):
    """Usage hangs off the person who logged it: Alex's CSR usage never shows up for anyone else."""
    rows = [dict(r) for r in conn.execute("MATCH (p:Person)-[:LOGGED]->(u:Usage) RETURN p.id AS p, count(u) AS n ORDER BY p")]
    assert rows == [{"p": "alex", "n": 29}, {"p": "taylor", "n": 6}]
    orphans = conn.execute("MATCH (u:Usage) WHERE NOT EXISTS { (:Person)-[:LOGGED]->(u) } RETURN count(u) AS n").single()
    assert orphans["n"] == 0
