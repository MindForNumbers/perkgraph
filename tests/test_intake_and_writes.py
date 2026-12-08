"""Intake rule (provided service vs stipend, same-category question), user perks surviving `make graph`, log_usage and
plan_event creating a LifeEvent. Each test writes to its own copy of graph.rl, never the committed file."""
import os
import shutil
import subprocess
import sys

import pytest
import relate
import yaml

from server import api, core

PARTNER_GYM = {"type": "Service", "name": "Partner gym membership", "from": "northwind_labs", "category": "fitness",
               "quote": "Northwind covers your membership at any partner gym."}


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "graph.rl"
    shutil.copy(core.GRAPH, p)
    with relate.connect(str(p)) as c:
        yield c


def _strength(conn, sid):
    return conn.execute("MATCH (:Person {id: 'alex'})-[u:USES]->(s:Service {id: $id}) "
                        "RETURN u.strength AS s, u.last_used AS d", {"id": sid}).single()


def test_gym_partner_links_to_paid_gym_540_duplicate(conn):
    # covered membership written up as a Stipend: rejected, propose a Service the employer PROVIDES
    bad = api.propose_perks(conn, [{**PARTNER_GYM, "type": "Stipend", "amount": 45, "period": "monthly"}])
    assert not bad["ok"] and "propose it as a Service" in bad["errors"][0]
    # a real cash allowance stays a Stipend
    ok = api.propose_perks(conn, [{"type": "Stipend", "name": "Gym allowance", "from": "northwind_labs", "amount": 45,
                                   "period": "monthly", "quote": "A $45/month allowance toward your gym membership."}])
    assert ok["ok"]

    # Service in a category where I already pay for a service: ask "is your current gym a partner gym?"
    p = api.propose_perks(conn, [PARTNER_GYM])
    assert p["ok"] and p["preview"][0].startswith("create Service")
    q, = p["questions"]
    assert (q["existing_id"], q["you_pay_for_it"]) == ("local_gym_membership", True)
    assert "Neighborhood gym membership" in q["ask"]

    # yes -> link to local_gym_membership: no new node, and a $540/yr paid duplicate (Alex pays $45/mo)
    before = core.duplicates(conn)
    p = api.propose_perks(conn, [{**PARTNER_GYM, "id": "local_gym_membership"}])
    assert p["ok"] and "questions" not in p and p["preview"][0].startswith("link Service")
    c = api.confirm_perks(conn, p["proposal_id"])
    assert c["new_duplicates"] == ["local_gym_membership"]
    assert round(c["duplicates"]["annual_waste_total"] - before["annual_waste_total"], 2) == 540
    gym, = [r for r in c["duplicates"]["paid"] if r["id"] == "local_gym_membership"]
    assert [x["annual_cost"] for x in gym["redundant"]] == [540]
    assert conn.execute("MATCH (s:Service) WHERE s.name = 'Partner gym membership' RETURN count(s) AS n"
                        ).single()["n"] == 0


def test_user_perks_file_survives_rebuild(conn, tmp_path):
    p = api.propose_perks(conn, [{**PARTNER_GYM, "id": "local_gym_membership"},
                                 {"type": "Stipend", "name": "Home office stipend", "from": "northwind_labs",
                                  "amount": 500, "period": "annual", "use_by": "2026-12-31", "category": "home_office"}])
    c = api.confirm_perks(conn, p["proposal_id"])
    path = api.user_perks_path()
    assert c["kept_in"] == str(path) and path.parent.name == "private" and str(tmp_path) in str(path)
    doc = yaml.safe_load(path.read_text())
    assert [e["proposal_id"] for e in doc["confirmed"]] == [p["proposal_id"]]

    out = tmp_path / "rebuilt.rl"
    r = subprocess.run([sys.executable, "importers/import_all.py", "--out", str(out), "--user-perks", str(path)],
                       cwd=core.ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert "user nodes/links" in r.stderr
    with relate.connect(str(out)) as c2:
        row = c2.execute("MATCH (:Provider {id: 'northwind_labs'})-[r:PROVIDES]->(s:Service {id: 'local_gym_membership'}) "
                         "RETURN r.source AS rs, s.source AS ns").single()
        assert (row["rs"], row["ns"]) == ("user", "data/personas/alex.yaml")     # linked, the curated node is untouched
        assert c2.execute("MATCH (s:Stipend {id: 'user_stipend_home_office_stipend'}) RETURN s.source AS s"
                          ).single()["s"] == "user"
        assert core.duplicates(c2)["annual_waste_total"] == round(359.88 + 540, 2)

    # without the file the rebuild is the curated graph only
    r = subprocess.run([sys.executable, "importers/import_all.py", "--out", str(out),
                        "--user-perks", str(tmp_path / "none.yaml")], cwd=core.ROOT, capture_output=True, text=True)
    assert r.returncode == 0 and "user nodes/links" not in r.stderr


def test_log_usage(conn):
    # service: +1 strength, last_used only moves forward
    assert _strength(conn, "local_gym_membership")["s"] == 5
    r = api.log_usage(conn, "local_gym_membership", on="2026-12-05")
    assert (r["strength"], str(r["last_used"])) == (6, "2026-12-05")
    r = api.log_usage(conn, "local_gym_membership", on="2026-11-01")
    assert (r["strength"], str(r["last_used"])) == (7, "2026-12-05")
    # capped at 10
    for _ in range(4):
        r = api.log_usage(conn, "apple_music")
    assert r["strength"] == 10
    # a service I had no USES edge for
    r = api.log_usage(conn, "headspace")
    assert r["strength"] == 1 and conn.execute(
        "MATCH (:Person {id: 'alex'})-[u:USES]->(:Service {id: 'headspace'}) RETURN u.source AS s").single()["s"] == "user"

    # credit: adds to the existing 2026-H2 Usage row; expiring sees it
    r = api.log_usage(conn, "csr_dining_credit", amount=50)
    assert (r["period"], r["used_this_period"], r["remaining"]) == ("2026-H2", 50, 100)
    dining, = [x for x in core.expiring(conn)["items"] if x["id"] == "csr_dining_credit"]
    assert (dining["status"], dining["remaining"]) == ("partly_used", 100)
    # anniversary_year credit: the period runs from the Chase renewal date
    assert api.log_usage(conn, "csr_travel_credit", amount=20, on="2026-12-01")["period"] == "2026-03-10..2027-03-10"
    # a new Usage row (monthly, a month with none logged), source='user'
    r = api.log_usage(conn, "csr_lyft_credit", amount=10, on="2026-08-14")
    assert r["period"] == "2026-08"
    u = conn.execute("MATCH (:Person {id: 'alex'})-[:LOGGED]->(u:Usage {id: 'usage:alex:csr_lyft_credit:2026-08'})"
                     "-[:OF]->(c:Credit) RETURN u.source AS s, u.used_amount AS a, c.id AS c").single()
    assert (u["s"], u["a"], u["c"]) == ("user", 10, "csr_lyft_credit")
    # stipend
    assert api.log_usage(conn, "nw_wellness_stipend", amount=30)["remaining"] == 20

    for bad in (api.log_usage(conn, "csr_dining_credit"), api.log_usage(conn, "nope"),
                api.log_usage(conn, "apple_music", on="2027-01-01"), api.log_usage(conn, "amex_plat_uber_cash", amount=5)):
        assert not bad["ok"]


def test_plan_event_creates_life_event(conn):
    r = api.plan_event(conn, kind="trip", start="2027-06-01", end="2027-06-07", place="Lisbon",
                       categories=["travel", "rental_car", "dining"])
    assert r["created"]["id"] == r["event"] == "user_trip_lisbon_20270601"
    assert r["pay_with"]["rental_car"] == "Chase Sapphire Reserve"
    e = conn.execute("MATCH (:Person {id: 'alex'})-[:PLANS]->(e:LifeEvent {id: $id}) "
                     "RETURN e.source AS s, e.kind AS k, toString(e.start) AS d", {"id": r["event"]}).single()
    assert (e["s"], e["k"], e["d"]) == ("user", "trip", "2027-06-01")
    # the existing id path is unchanged
    assert api.plan_event(conn)["event"] == "hawaii_trip_2027"
    for bad in ({"kind": "party", "start": "2027-01-01", "categories": ["travel"]},
                {"kind": "trip", "start": "2027-01-01", "categories": ["unicorns"]},
                {"kind": "trip", "start": "2027-01-05", "end": "2027-01-01", "categories": ["travel"]}):
        assert not api.plan_event(conn, **bad)["ok"]


def test_persona_synthetic_service_keeps_its_category(conn):
    # importer: a persona synthetic_service gets IN_CATEGORY to its category (gym -> fitness)
    sys.path.insert(0, str(core.ROOT / "importers"))
    import import_all
    g = import_all.Graph()
    files = sorted((core.ROOT / "data" / "providers").glob("*.yaml"))
    import_all.load_persona(g, core.PERSONA, files,
                            import_all.load_providers(g, files))
    assert {"a": "local_gym_membership", "b": "fitness", "props": {"source": "data/personas/alex.yaml"}} \
        in g.rels[("IN_CATEGORY", "Service", "Category")]
    # and in graph.rl (a copy of the committed store)
    cats = [r["c"] for r in conn.execute("MATCH (:Service {id: 'local_gym_membership'})-[:IN_CATEGORY]->(c:Category) "
                                         "RETURN c.id AS c")]
    assert cats == ["fitness"]


def test_intake_maps_to_existing_category(conn):
    # "gym" is not a category: map to fitness, say so, and still ask about the gym I pay for
    p = api.propose_perks(conn, [{**PARTNER_GYM, "category": "Gym memberships"}])
    assert p["ok"] and "category fitness (you said 'Gym memberships')" in p["preview"][0]
    assert any("mapped to existing category 'fitness'" in w for w in p["warnings"])
    assert [q["existing_id"] for q in p["questions"]] == ["local_gym_membership"]
    assert not [op for op in api._proposals[p["proposal_id"]]["ops"] if op.get("label") == "Category"]
    # close spelling and plural
    assert api.map_category(conn, "fitnes") == ("fitness", "mapped")
    assert api.map_category(conn, "Meditation") == ("wellness", "mapped")
    assert api.map_category(conn, "dining") == ("dining", "exact")

    # linking an existing curated service never adds a category to it
    p = api.propose_perks(conn, [{**PARTNER_GYM, "id": "local_gym_membership", "category": "gym"}])
    assert p["ok"] and not [op for op in api._proposals[p["proposal_id"]]["ops"] if op.get("type") == "IN_CATEGORY"]

    # nothing close: a new category, and the preview says so
    p = api.propose_perks(conn, [{"type": "Service", "name": "Pet insurance", "from": "northwind_labs",
                                  "category": "pet insurance", "quote": "Northwind provides pet insurance."}])
    assert p["ok"] and "category pet_insurance (new category: nothing close exists)" in p["preview"][0]
    assert any("creates a new category 'pet_insurance'" in w for w in p["warnings"])
