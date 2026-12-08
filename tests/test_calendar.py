"""Add to calendar: web/ics.js turns the API's deadlines into an .ics (RFC 5545 basics). Runs the browser code in Node
on the same API responses the page fetches; skipped when Node isn't installed (the page itself needs no Node)."""
import json
import re
import shutil
import subprocess

import pytest

from server import api
from server.main import WEB

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node not installed (only needed to test web/ics.js)")
NOW = "2026-12-07T03:15:09.123Z"


def run_ics(conn, tmp_path, person="alex"):
    P = {"person": person}
    n = api.call(conn, "nodes", **P)
    me = n["nodes"][person]
    data = {"person": {"id": me["id"], "name": me["name"]}, "nodes": n["nodes"], "addOns": n["paid_add_ons"],
            "soon": api.call(conn, "expiring", days=30, **P), "later": api.call(conn, "expiring", days=120, **P),
            "renewals": api.call(conn, "renewals", days=365, **P)["items"], "trip": api.call(conn, "plan_event", **P)}
    (tmp_path / "data.json").write_text(json.dumps(data))
    script = (f"const {{deadlineEvents, toICS}} = require({json.dumps(str(WEB / 'ics.js'))});"
              f"const d = JSON.parse(require('fs').readFileSync({json.dumps(str(tmp_path / 'data.json'))}, 'utf8'));"
              f"const ev = deadlineEvents(d);"
              f"process.stdout.write(JSON.stringify({{events: ev, ics: toICS(ev, {{now: new Date({json.dumps(NOW)})}})}}));")
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout
    return data, json.loads(out)


def unfold(ics: str) -> list[str]:
    return ics.replace("\r\n ", "").split("\r\n")


def test_ics_rfc5545_basics(conn, tmp_path):
    _, out = run_ics(conn, tmp_path)
    ics = out["ics"]
    assert ics.endswith("\r\n") and "\n" not in ics.replace("\r\n", "")          # CRLF only
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))           # folded at 75 octets
    lines = unfold(ics)
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-2] == "END:VCALENDAR" and lines[-1] == ""
    assert "VERSION:2.0" in lines and any(x.startswith("PRODID:") for x in lines)
    blocks = re.findall(r"BEGIN:VEVENT\r\n(.*?)\r\nEND:VEVENT", "\r\n".join(lines), re.S)
    assert len(blocks) == len(out["events"]) > 0
    uids = []
    for b in blocks:
        props = dict(x.split(":", 1) for x in b.split("\r\n"))
        uids.append(props["UID"])
        assert props["DTSTAMP"] == "20261207T031509Z"                             # UTC, no fraction
        start, end = props["DTSTART;VALUE=DATE"], props["DTEND;VALUE=DATE"]
        assert re.fullmatch(r"\d{8}", start) and re.fullmatch(r"\d{8}", end) and end > start
        assert "Path: " in props["DESCRIPTION"] and "\\nSource: " in props["DESCRIPTION"]
    assert len(set(uids)) == len(uids)                                           # one UID per event


def test_ics_escapes_and_folds_text(tmp_path):
    ev = [{"uid": "x-1@perkgraph", "start": "2026-12-31", "summary": "A, B; C\\D",
           "description": "line one\nAlex → " + "Chase Sapphire Reserve → " * 6}]
    script = (f"const {{toICS}} = require({json.dumps(str(WEB / 'ics.js'))});"
              f"process.stdout.write(toICS({json.dumps(ev)}, {{now: new Date({json.dumps(NOW)})}}));")
    ics = subprocess.run([NODE, "-e", script], capture_output=True, check=True).stdout.decode()   # bytes: keep CRLF
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    lines = unfold(ics)
    assert "SUMMARY:A\\, B\\; C\\\\D" in lines
    desc = next(x for x in lines if x.startswith("DESCRIPTION:"))
    assert desc.startswith("DESCRIPTION:line one\\nAlex → Chase Sapphire Reserve") and desc.count("→") == 7
    assert "DTSTART;VALUE=DATE:20261231" in lines and "DTEND;VALUE=DATE:20270101" in lines


def test_every_api_deadline_is_an_event(conn, tmp_path):
    """Each lapse (30 days), reset (to 120 days), renewal (a year) and the trip, with its amount, path and source."""
    data, out = run_ics(conn, tmp_path)
    ev = {e["uid"]: e for e in out["events"]}
    counted = lambda e: [i for i in e["items"] if i["status"] != "no_usage_logged"]   # noqa: E731
    soon = {(i["id"], i["deadline"]) for i in counted(data["soon"])}
    for i in counted(data["soon"]) + counted(data["later"]):
        kind = "lapse" if (i["id"], i["deadline"]) in soon else "reset"
        e = ev[f"{kind}-alex-{i['id']}-{i['deadline']}@perkgraph"]
        assert e["start"] == i["deadline"]
        assert f"${i['remaining']:,.0f}" in e["summary"]
    stub = ev["lapse-alex-csr_stubhub_credit-2026-12-31@perkgraph"]
    assert stub["summary"].endswith("(activate it first)")
    assert "Path: Alex → Chase Sapphire Reserve → " in stub["description"]
    assert "Source: https://creditcards.chase.com/" in stub["description"]
    for r in data["renewals"]:
        assert ev[f"renewal-alex-{r['id']}-{r['renews_on']}@perkgraph"]["start"] == r["renews_on"]
    assert ev["renewal-alex-walmart_plus-2026-12-20@perkgraph"]["summary"] == "Walmart+ renews ($98/yr)"
    trip = ev["event-alex-hawaii_trip_2027-2027-03-12@perkgraph"]
    assert trip["summary"] == "Hawaii trip" and trip["end"] > trip["start"]
    assert f"{len(data['trip']['checklist'])} perks from the graph apply" in trip["description"]
    assert "Path: Alex → Hawaii trip\n· Alex → Chase Sapphire Reserve → " in trip["description"]
    assert len(out["events"]) == len(soon | {(i["id"], i["deadline"]) for i in counted(data["later"])}) \
        + len(data["renewals"]) + 1


@pytest.mark.parametrize("person", ["jordan", "taylor"])
def test_every_demo_person_gets_a_calendar(conn, tmp_path, person):
    """Jordan's trip has categories no card covers (pay_with null); Taylor has an activation with no deadline."""
    data, out = run_ics(conn, tmp_path, person)
    trip = [e for e in out["events"] if e["uid"].startswith(f"event-{person}-")]
    assert len(trip) == 1 and trip[0]["start"] == data["trip"]["start"]
    assert all(e["start"] for e in out["events"]) and "BEGIN:VEVENT" in out["ics"]
