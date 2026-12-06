from datetime import date

from server import core


def test_unused_expiring(conn, monkeypatch):
    e = core.expiring(conn, days=30)
    by_id = {r["id"]: r for r in e["items"]}
    expect = {  # id: (status, remaining)
        "csr_stubhub_credit": ("not_activated", 150), "csr_peloton_credit": ("not_activated", 10),
        "csr_dining_credit": ("unused", 150), "csr_lyft_credit": ("unused", 10),
        "csr_doordash_promos": ("partly_used", 20), "nw_wellness_stipend": ("unused", 50),
        "nw_learning_budget": ("partly_used", 750), "nw_fsa": ("partly_used", 1100),
        "nw_phone_stipend": ("no_usage_logged", 50),
        "nw_commuter": ("no_usage_logged", 325),
    }
    assert {k: (v["status"], v["remaining"]) for k, v in by_id.items()} == expect
    # deadline rule: no use_by -> end of current period; use_by -> that date
    assert by_id["nw_wellness_stipend"]["deadline"] == date(2026, 12, 31)
    assert by_id["csr_dining_credit"]["period_label"] == "2026-H2"
    assert all(r["days_left"] == 26 for r in e["items"])
    assert e["at_stake_total"] == 2240          # no_usage_logged items are not counted
    # anniversary_year: deadline = next anniversary of HAS.renews_on (2027-03-10), usage in that period counts
    tr = next(r for r in core.expiring(conn, days=100)["items"] if r["id"] == "csr_travel_credit")
    assert (tr["period_label"], tr["deadline"], tr["used"], tr["remaining"], tr["status"]) == (
        "2026-03-10..2027-03-10", date(2027, 3, 10), 140, 160, "partly_used")
    # a 10-day window only keeps the credits that still need activation
    assert {r["id"] for r in core.expiring(conn, days=10)["items"]} == {"csr_stubhub_credit", "csr_peloton_credit"}
    # $today override: in January the H2 and December periods are over, new periods have no usage logged
    monkeypatch.setenv("PERKGRAPH_TODAY", "2027-01-10")
    assert core.today() == date(2027, 1, 10)
    jan = {r["id"]: r for r in core.expiring(conn, days=30)["items"]}
    assert jan["csr_lyft_credit"]["period_label"] == "2027-01"
    assert jan["csr_lyft_credit"]["status"] == "no_usage_logged"
    monkeypatch.setenv("PERKGRAPH_TODAY", "2027-04-01")                # rolls to the next anniversary period
    apr = {r["id"]: r for r in core.expiring(conn, days=400)["items"]}
    assert apr["csr_travel_credit"]["period_label"] == "2027-03-10..2028-03-10"
