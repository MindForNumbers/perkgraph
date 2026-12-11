"""Build your setup (server/setup.py): setup_person adds the 'you' person, a rerun replaces it, the demo people never
change, the rebuild replays it, remove_setup deletes it, and make export / make pages never include it. Each test
writes to its own copy of graph.rl, never the committed file."""
import shutil
from datetime import date
import subprocess
import sys

import pytest
import relate
import yaml

from server import api, core, setup

DUP_SETUP = ["chase_sapphire_reserve", {"id": "verizon_unlimited_plus", "add_ons": ["apple_one_individual"]}]


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "graph.rl"
    shutil.copy(core.GRAPH, p)
    with relate.connect(str(p)) as c:
        yield c


def _edges(conn):
    return sorted((r["t"], r["id"], r["src"]) for r in conn.execute(
        "MATCH (:Person {id: 'you'})-[r]->(x:Product|Bundle|Service|Provider|Credit|Stipend|Usage) "
        "RETURN type(r) AS t, x.id AS id, r.source AS src"))


def _demo_numbers(conn):
    out = {}
    for who in ("alex", "jordan", "taylor"):
        s = core.summary(conn, person=who)
        out[who] = (s["save_per_year"], s["use_amount"], core.duplicates(conn, who)["annual_waste_total"],
                    len(core.my_perks(conn, person=who)["by_source"]))
    return out


def test_setup_person_creates_you_with_edges(conn):
    r = setup.setup_person(conn, name="Sam", items=[*DUP_SETUP, "northwind_labs", {"id": "walmart_plus", "choices":
                           {"walmart_streaming": "peacock_premium"}}, "netflix_standard"],
                           uses={"apple_music": "daily", "apple_tv": "weekly", "peacock_premium": "never"},
                           credits={"nw_learning_budget": "some"})
    assert r["ok"], r
    assert r["counts"]["products"] == 4 and r["counts"]["credits"] == 1
    p = conn.execute("MATCH (p:Person {id: 'you'}) RETURN properties(p) AS p").single()["p"]
    assert (p["name"], p["synthetic"], p["source"], p["is_me"]) == ("Sam", False, "user", False)
    e = _edges(conn)
    assert all(src == "user" for *_, src in e)
    types = {(t, i) for t, i, _ in e}
    assert {("HAS", "chase_sapphire_reserve"), ("HAS", "verizon_unlimited_plus"), ("HAS", "walmart_plus"),
            ("WORKS_AT", "northwind_labs"), ("PAYS_FOR", "apple_one_individual"), ("PAYS_FOR", "netflix_standard"),
            ("CHOSE", "peacock_premium"), ("USES", "apple_music"), ("USES", "peacock_premium"),
            ("LOGGED", f"usage:you:nw_learning_budget:{core.today().year}")} <= types
    # the add-on is priced from the plan's ADD_ON, the subscription from the service's retail price
    pf = {r["id"]: dict(r) for r in conn.execute("MATCH (:Person {id: 'you'})-[r:PAYS_FOR]->(x:Bundle|Service) "
                                                  "RETURN x.id AS id, r.monthly AS m, r.via_product AS via")}
    assert pf["apple_one_individual"] == {"id": "apple_one_individual", "m": 17, "via": "verizon_unlimited_plus"}
    assert pf["netflix_standard"]["m"] == 19.99
    # usage scale: daily = strength 8, used yesterday; never = strength 0, no last_used
    u = {r["id"]: dict(r) for r in conn.execute("MATCH (:Person {id: 'you'})-[u:USES]->(s:Service) "
                                                 "RETURN s.id AS id, u.strength AS s, u.last_used AS d")}
    assert u["apple_music"]["s"] == 8 and str(u["apple_music"]["d"]) == "2026-12-04"
    assert u["peacock_premium"] == {"id": "peacock_premium", "s": 0, "d": None}
    # "some" of a $1,000 learning budget: $500 left, partly used, in Use it or lose it
    lb, = [i for i in core.expiring(conn, person="you")["items"] if i["id"] == "nw_learning_budget"]
    assert (lb["status"], lb["remaining"]) == ("partly_used", 500)
    # the page's people list: You first, not synthetic
    assert api.call(conn, "people")["people"][0] == {"id": "you", "name": "Sam", "role": None, "synthetic": False,
                                                     "is_me": False}


def test_duplicates_for_sapphire_and_verizon_apple_one(conn):
    assert setup.setup_person(conn, items=DUP_SETUP)["ok"]
    d = core.duplicates(conn, "you")
    assert sorted(x["name"] for x in d["paid"]) == ["Apple Music", "Apple TV"]
    assert d["annual_waste_total"] == 204
    for x in d["paid"]:
        assert x["keep"]["route"] == ["you", "chase_sapphire_reserve", x["id"]]
        assert x["redundant"][0]["route"] == ["you", "apple_one_individual", x["id"]]
        assert x["redundant"][0]["via_product"] == "verizon_unlimited_plus"


def test_rerun_replaces_and_demo_people_unchanged(conn):
    before = _demo_numbers(conn)
    assert before["alex"][:2] == (647.88, 2230)                  # $648/yr · $2,230
    setup.setup_person(conn, items=[*DUP_SETUP, "northwind_labs"], uses={"apple_music": "daily"},
                       credits={"nw_fsa": "all"})
    assert setup.setup_person(conn, items=["amex_platinum"])["ok"]
    assert _edges(conn) == [("HAS", "amex_platinum", "user")]   # the first setup's edges and usage rows are gone
    assert conn.execute("MATCH (u:Usage) WHERE u.id STARTS WITH 'usage:you:' RETURN count(u) AS n").single()["n"] == 0
    assert core.duplicates(conn, "you")["paid"] == []
    assert _demo_numbers(conn) == before
    assert conn.execute("MATCH (p:Person) WHERE p.source = 'user' RETURN collect(p.id) AS ids").single()["ids"] == ["you"]


def test_bad_input_writes_nothing(conn):
    for kw, msg in [({"items": []}, "pick at least one"),
                    ({"items": ["nope"]}, "unknown item"),
                    ({"items": [{"id": "verizon_unlimited_plus", "add_ons": ["netflix_standard"]}]}, "no add-on"),
                    ({"items": ["verizon_unlimited_plus", "verizon_unlimited_welcome"]}, "one phone plan"),
                    ({"items": ["chase_sapphire_reserve"], "uses": {"hulu_ads": "daily"}}, "nothing you picked"),
                    ({"items": ["chase_sapphire_reserve"], "uses": {"apple_music": "hourly"}}, "how often"),
                    ({"items": [{"id": "walmart_plus", "choices": {"walmart_streaming": "netflix_standard"}}]},
                     "not a choice"),
                    ({"items": ["chase_sapphire_reserve"], "credits": {"nw_fsa": "all"}}, "not a yearly credit"),
                    ({"items": ["chase_sapphire_reserve"], "name": "<script>"}, "the name")]:
        r = setup.setup_person(conn, **kw)
        assert not r["ok"] and msg in r["errors"][0], (kw, r)
    assert not list(conn.execute("MATCH (p:Person {id: 'you'}) RETURN p.id AS id"))
    # through the dispatcher the page uses: `name` is setup_person's own parameter
    assert api.call(conn, "setup_person", name="Sam", items=["amex_platinum"], dry_run=True)["ok"]
    # a dry run previews and writes nothing
    d = setup.setup_person(conn, items=DUP_SETUP, dry_run=True)
    assert d["ok"] and d["preview"].startswith("Doubletake will add you with 2 products, 1 subscription")
    assert not list(conn.execute("MATCH (p:Person {id: 'you'}) RETURN p.id AS id"))


def test_kept_in_user_perks_rebuild_replays_and_remove(conn, tmp_path):
    r = setup.setup_person(conn, items=DUP_SETUP, uses={"apple_tv": "monthly"})
    path = api.user_perks_path()
    assert r["kept_in"] == str(path) and str(tmp_path) in str(path)
    doc = yaml.safe_load(path.read_text())
    assert doc["setup"]["person"] == "you" and doc["setup"]["ops"][0]["label"] == "Person"
    out = tmp_path / "rebuilt.rl"
    p = subprocess.run([sys.executable, "importers/import_all.py", "--out", str(out), "--user-perks", str(path)],
                       cwd=core.ROOT, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    with relate.connect(str(out)) as c2:
        assert _edges(c2) == _edges(conn)
        assert core.duplicates(c2, "you")["annual_waste_total"] == 204
        assert c2.execute("MATCH (p:Person {id: 'you'}) RETURN p.source AS s").single()["s"] == "user"
    rm = setup.remove_setup(conn)
    assert rm["removed"] and not list(conn.execute("MATCH (p:Person {id: 'you'}) RETURN p.id AS id"))
    assert rm["kept_in"] is None and not path.exists()           # nothing else in it: deleted, so make pages works
    assert _demo_numbers(conn)["alex"][:2] == (647.88, 2230)


def test_remove_setup_keeps_intake_perks(conn, tmp_path):
    path = api.user_perks_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"confirmed": [{"proposal_id": "x", "ops": []}], "setup": {"person": "you"}}))
    rm = setup.remove_setup(conn)
    assert rm["kept_in"] == str(path)
    assert yaml.safe_load(path.read_text()) == {"confirmed": [{"proposal_id": "x", "ops": []}]}
    path.write_text(yaml.safe_dump({"confirmed": [], "setup": {"person": "you"}}))   # only empty sections left
    assert setup.remove_setup(conn)["kept_in"] is None and not path.exists()


def test_export_excludes_you_and_pages_check(tmp_path, monkeypatch):
    sys.path.insert(0, str(core.ROOT / "scripts"))
    import export_web
    db = tmp_path / "with_you.rl"
    shutil.copy(core.GRAPH, db)
    with relate.connect(str(db)) as c:                          # closed before the export opens it
        assert setup.setup_person(c, items=DUP_SETUP, uses={"apple_music": "daily"})["ok"]
    web = tmp_path / "web"
    shutil.copytree(core.ROOT / "web", web, ignore=shutil.ignore_patterns("data"))
    monkeypatch.setattr(export_web, "WEB", web)
    monkeypatch.setattr(export_web, "DIST", tmp_path / "dist")
    monkeypatch.setattr(core, "GRAPH", db)
    monkeypatch.setattr(sys, "argv", ["export_web.py", "--check-public"])
    assert export_web.main() == 1                               # make pages refuses: graph.rl holds source='user'
    monkeypatch.setattr(sys, "argv", ["export_web.py"])
    assert export_web.main() == 0
    files = list((web / "data").glob("*.json"))
    assert files and not [f.name for f in files if "person-you" in f.name]
    for f in files:
        text = f.read_text()
        assert '"you"' not in text and "usage:you:" not in text, f.name
    people = yaml.safe_load((web / "data" / "people.json").read_text())["people"]
    assert [p["id"] for p in people] == ["alex", "jordan", "taylor"]
    with relate.connect(str(db), read_only=True) as c:          # the export only changed its own temporary copy
        assert list(c.execute("MATCH (p:Person {id: 'you'}) RETURN p.id AS id"))
    # the committed graph.rl (a copy: a running server may hold the file) holds no user data
    clean = tmp_path / "committed.rl"
    shutil.copy(core.ROOT / "graph.rl", clean)
    monkeypatch.setattr(core, "GRAPH", clean)
    monkeypatch.setattr(sys, "argv", ["export_web.py", "--check-public"])
    assert export_web.main() == 0


def test_one_card_setup_reads_well(conn):
    """A small setup: one card, no subscriptions. Nothing paid twice, nothing to save. The "Use" headline counts only
    what is at stake and lapses in the next 30 days (the lead group of Use it or lose it): the not-activated Apple
    Music, Apple TV and DashPass perks run into 2027 and later, so they're listed under activate, not in the headline."""
    assert setup.setup_person(conn, items=["chase_sapphire_reserve"])["ok"]
    assert core.duplicates(conn, "you")["paid"] == []
    e = core.expiring(conn, days=30, person="you")
    later = {r["id"] for r in e["items"] if r["status"] == "not_activated" and r["deadline"]
             and r["deadline"] > date(2026, 12, 31)}
    assert {"apple_music", "apple_tv"} <= later                           # still listed on Use it or lose it
    assert later.isdisjoint(e["due_ids"]) and e["due_total"] < e["at_stake_total"]
    s = core.summary(conn, person="you")
    assert s["save_per_year"] == 0 and s["use_by"] == date(2026, 12, 31)
    assert s["headline"] == f"Use {core.money(e['due_total'])} by Dec 31" and s["use_amount"] == e["due_total"]
    assert core.summary(conn, person="alex")["headline"] == "Save $648/yr · Use $2,230 by Dec 31"
