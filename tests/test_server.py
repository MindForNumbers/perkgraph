"""Server tests. Each runs against its own copy of graph.rl (Intake writes), never the committed file."""
import asyncio
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
import relate

from server import api, core

ROOT = core.ROOT
TOOLS = {"my_perks", "summary", "duplicates", "expiring", "cancel_ripple", "best_setup", "am_i_covered",
         "product_value", "keep_or_cancel", "what_if", "plan_event", "weekly_brief", "run_cypher", "graph_view",
         "propose_perks", "confirm_perks", "log_usage"}
GYM = [{"type": "Service", "name": "Neighborhood gym membership", "from": "northwind_labs",
        "id": "local_gym_membership"},
       {"type": "Stipend", "name": "Home office stipend", "from": "northwind_labs", "amount": 500,
        "period": "annual", "use_by": "2026-12-31", "category": "home_office"}]


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "graph.rl"
    shutil.copy(core.GRAPH, p)
    return p


def test_run_cypher_and_intake(db):
    with relate.connect(str(db)) as conn:
        # run_cypher: labeled nodes only, bounded var-length, one statement, LIMIT 100 added, always rolled back
        for bad in ("MATCH (n) RETURN n", "MATCH (s:Service)-->() RETURN s",
                    "MATCH p = (a:Person)-[*]->(b:Service) RETURN p", "MATCH (s:Service) RETURN s; MATCH (t:Service) RETURN t"):
            with pytest.raises(api.CypherRejected):
                api.run_cypher(conn, bad)
        r = api.run_cypher(conn, "MATCH (me:Person {id: $p}) WITH me MATCH (me)-[:HAS]->(x:Product) RETURN x.id AS id",
                           {"p": "alex"})
        assert r["query"].endswith("LIMIT 100") and r["row_count"] == 7 and r["rolled_back"]
        api.run_cypher(conn, "CREATE (s:Service {id: 'evil'}) RETURN s.id AS id")
        assert conn.execute("MATCH (s:Service {id: 'evil'}) RETURN count(s) AS n").single()["n"] == 0

        # propose: validates, previews, writes nothing
        bad = api.propose_perks(conn, [{"type": "Stipend", "name": "X", "from": "chase_sapphire_reserve",
                                        "amount": 5, "period": "monthly"}])
        assert not bad["ok"] and "employer" in bad["errors"][0]
        n0 = conn.execute("MATCH (n:Stipend) RETURN count(n) AS n").single()["n"]
        p = api.propose_perks(conn, GYM)
        assert p["ok"] and len(p["preview"]) == 2 and p["preview"][0].startswith("link Service")
        assert conn.execute("MATCH (n:Stipend) RETURN count(n) AS n").single()["n"] == n0
        # confirm: writes with source='user', re-runs duplicates/expiring; the employer gym is a new paid duplicate
        c = api.confirm_perks(conn, p["proposal_id"])
        assert c["ok"] and c["new_duplicates"] == ["local_gym_membership"]
        assert c["duplicates"]["annual_waste_total"] == round(359.88 + 540, 2)
        assert "user_stipend_home_office_stipend" in [x["id"] for x in c["expiring"]["items"]]
        row = conn.execute("MATCH (:Provider {id: 'northwind_labs'})-[r:PROVIDES]->(s:Stipend {id: $id}) "
                           "RETURN s.source AS ns, r.source AS rs", {"id": "user_stipend_home_office_stipend"}).single()
        assert (row["ns"], row["rs"]) == ("user", "user")
        assert not api.confirm_perks(conn, p["proposal_id"])["ok"]          # single use


def _text(res) -> dict | list:
    assert not res.is_error, res.content
    return json.loads(res.content[0].text)


def test_mcp_tools_over_stdio(db):
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def session():
        params = StdioServerParameters(command=sys.executable, args=["-m", "server", "--mcp", "--db", str(db)],
                                       cwd=str(ROOT), env=dict(os.environ))
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            assert {t.name for t in (await s.list_tools()).tools} == TOOLS
            assert _text(await s.call_tool("summary", {}))["headline"] == "Save $648/yr · Use $2,230 by Dec 31"
            assert _text(await s.call_tool("duplicates", {}))["annual_waste_total"] == 359.88
            assert _text(await s.call_tool("expiring", {"days": 30}))["at_stake_total"] == 2230
            rip = _text(await s.call_tool("cancel_ripple", {"product": "apple_one_individual"}))
            assert {x["id"] for x in rip["lost"]} == {"apple_arcade", "icloud_plus_50gb"}
            assert _text(await s.call_tool("best_setup", {"goal": "save_most"}))["annual_saving"] == 647.88
            cov = _text(await s.call_tool("am_i_covered", {"kind": "rental_car", "context": "Maui"}))
            assert cov["covered"][0]["name"] == "Auto rental collision damage waiver"
            assert _text(await s.call_tool("product_value", {"product": "chase_sapphire_reserve"}))["net"] == 313.45
            koc = _text(await s.call_tool("keep_or_cancel", {"product": "apple_one_individual", "goal": "keep_favorites"}))
            assert koc["items"][0]["verdict"] == "close call"
            wi = _text(await s.call_tool("what_if", {"add": ["amex_platinum"]}))
            assert wi["net_cost"]["change"] == 739.12
            ev = _text(await s.call_tool("plan_event", {}))
            assert ev["pay_with"]["rental_car"] == "Chase Sapphire Reserve"
            wb = _text(await s.call_tool("weekly_brief", {}))
            assert [r["id"] for r in wb["renewals"]] == ["walmart_plus"]
            assert len(_text(await s.call_tool("my_perks", {}))["by_source"]) >= 10
            assert "unlabeled" in _text(await s.call_tool("run_cypher", {"query": "MATCH (n) RETURN n"}))["rejected"]
            rc = _text(await s.call_tool("run_cypher", {"query": "MATCH (s:Service) RETURN count(s) AS n"}))
            assert rc["rows"][0]["n"] > 50 and rc["rolled_back"]
            p = _text(await s.call_tool("propose_perks", {"items": GYM}))
            assert p["ok"]
            c = _text(await s.call_tool("confirm_perks", {"proposal_id": p["proposal_id"]}))
            assert c["new_duplicates"] == ["local_gym_membership"]
            # the worker's connection saw the write: duplicates now include the employer gym
            assert _text(await s.call_tool("duplicates", {}))["annual_waste_total"] == 899.88
            # writes go through the same worker: log_usage and a new life event are visible to the next call
            lu = _text(await s.call_tool("log_usage", {"item": "csr_dining_credit", "amount": 60}))
            assert lu["period"] == "2026-H2" and lu["remaining"] == 90
            dining = [x for x in _text(await s.call_tool("expiring", {}))["items"] if x["id"] == "csr_dining_credit"]
            assert dining[0]["status"] == "partly_used" and dining[0]["remaining"] == 90
            ev = _text(await s.call_tool("plan_event", {"kind": "trip", "start": "2027-06-01", "end": "2027-06-07",
                                                       "place": "Lisbon", "categories": ["travel", "dining"]}))
            assert ev["created"]["id"] == "user_trip_lisbon_20270601" and ev["event"] == ev["created"]["id"]
            rc = _text(await s.call_tool("run_cypher", {"query": "MATCH (:Person {id: 'alex'})-[:PLANS]->(e:LifeEvent) RETURN e.id AS id ORDER BY id"}))
            assert [r["id"] for r in rc["rows"]] == ["hawaii_trip_2027", "user_trip_lisbon_20270601"]

    asyncio.run(asyncio.wait_for(session(), 120))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_http_json(db):
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "server", "--http", str(port), "--db", str(db)], cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    base = f"http://127.0.0.1:{port}/api"
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(base, timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        get = lambda path: json.load(urllib.request.urlopen(base + path, timeout=30))  # noqa: E731
        assert set(get("")["endpoints"]) == {f"/api/{k}" for k in api.REGISTRY}
        # the page: web/ at / for GET, nothing outside it (raw paths: urllib would normalize them)
        def raw(path):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", path)
            r = c.getresponse()
            out = (r.status, r.getheader("Content-Type"), r.read())
            c.close()
            return out
        status, ctype, body = raw("/")
        assert status == 200 and ctype.startswith("text/html") and b"app.js" in body
        assert raw("/app.js")[:2] == (200, "text/javascript; charset=utf-8")
        for bad in ("/../graph.rl", "/%2e%2e/graph.rl", "/..%2fserver/main.py", "/web/../README.md", "/.gitkeep",
                    "/data/", "/../../etc/passwd"):
            assert raw(bad)[0] == 404, bad
        assert raw("/api/summary")[0] == 200 and raw("/api")[1] == "application/json"
        assert get("/summary")["use_by"] == "2026-12-31"
        assert get("/what_if?remove=apple_one_individual")["used_services_lost"] == ["iCloud+ 50GB"]
        post = lambda path, body: json.load(urllib.request.urlopen(urllib.request.Request(           # noqa: E731
            base + path, data=json.dumps(body).encode(), method="POST"), timeout=30))
        for write in api.WRITES:                      # writes are POST only: a link or a GET can't change graph.rl
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + f"/{write}", timeout=30)
            assert e.value.code == 405, write
        assert post("/log_usage", {"item": "local_gym_membership"})["strength"] == 6
        # Build your setup over HTTP: then 'you' answers every read
        assert post("/setup_person", {"items": ["chase_sapphire_reserve"]})["ok"]
        assert get("/people")["people"][0]["id"] == "you"
        assert get("/duplicates?person=you")["paid"] == [] and "save_per_year" in get("/summary?person=you")
        assert post("/remove_setup", {})["removed"]
        assert get("/plan_event?kind=move&start=2027-02-01&categories=travel")["created"]["categories"] == ["travel"]
        req = urllib.request.Request(base + "/run_cypher", data=json.dumps({"query": "MATCH (n) RETURN n"}).encode(),
                                     method="POST")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=30)
        assert e.value.code == 400
        # a second server on the same store is refused while this one holds it
        second = subprocess.run([sys.executable, "-m", "server", "--http", str(_free_port()), "--db", str(db)],
                                cwd=ROOT, capture_output=True, text=True, timeout=60)
        assert second.returncode == 5 and "cannot open" in second.stderr
    finally:
        proc.terminate()
        proc.wait(timeout=10)
