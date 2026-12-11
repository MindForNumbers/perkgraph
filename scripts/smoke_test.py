#!/usr/bin/env python3
"""Relate smoke tests for Doubletake (build session 1).

Runs the smallest query for each Cypher feature the spec relies on, in a
:memory: store (plus one single-file round trip), and prints a PASS/FAIL table
with the exact error for each failure. It never works around a failure.

    python scripts/smoke_test.py            # prints the table
    python scripts/smoke_test.py --write    # also writes docs/smoke-test-results.md

Seed graph (a miniature of the demo "aha"):

    (me)-HAS->(Sapphire Reserve)-INCLUDES->(Apple TV), (Apple Music)
    (me)-HAS->(Verizon Unlimited Plus)-ADD_ON {$15}->(Apple One)-CONTAINS->(Apple TV),(Apple Music),(Apple Arcade)
    (Verizon Unlimited Plus)-INCLUDES->(Apple Arcade)      # second path that shares the first HAS edge
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import traceback
from datetime import date
from pathlib import Path

try:
    import relate
except ImportError:
    sys.exit("relate-db is not installed: pip install relate-db  (see docs/relate-reference.md)")

PERK_RELS = "HAS|INCLUDES|ADD_ON|CONTAINS|PAYS_FOR"

SEED = [
    ("MERGE (n:Person {id: $id}) SET n.name = $name, n.is_me = true, n.synthetic = true, n.source = 'smoke'",
     {"id": "me", "name": "Alex"}),
    ("MERGE (n:Product {id: $id}) SET n.name = $name, n.annual_fee = $fee, n.source = 'smoke'",
     {"id": "csr", "name": "Sapphire Reserve", "fee": 795}),
    ("MERGE (n:Product {id: $id}) SET n.name = $name, n.monthly_price = $price, n.source = 'smoke'",
     {"id": "vz_plus", "name": "Verizon Unlimited Plus", "price": None}),
    ("MERGE (n:Bundle {id: $id}) SET n.name = $name, n.monthly_price = $price, n.source = 'smoke'",
     {"id": "apple_one_ind", "name": "Apple One Individual", "price": 21.95}),
    ("UNWIND $ids AS sid MERGE (s:Service {id: sid}) SET s.source = 'smoke'",
     {"ids": ["apple_tv", "apple_music", "apple_arcade"]}),
    ("MATCH (me:Person {id: 'me'}), (p:Product) MERGE (me)-[:HAS]->(p)", {}),
    ("MATCH (p:Product {id: 'csr'}), (s:Service) WHERE s.id IN ['apple_tv', 'apple_music'] "
     "MERGE (p)-[r:INCLUDES]->(s) SET r.value = 162, r.activate_by = date($by), r.needs_activation = true",
     {"by": "2027-06-22"}),
    ("MATCH (p:Product {id: 'vz_plus'}), (b:Bundle {id: 'apple_one_ind'}) "
     "MERGE (p)-[r:ADD_ON]->(b) SET r.monthly_price = 15", {}),
    ("MATCH (b:Bundle {id: 'apple_one_ind'}), (s:Service) MERGE (b)-[:CONTAINS]->(s)", {}),
    ("MATCH (p:Product {id: 'vz_plus'}), (s:Service {id: 'apple_arcade'}) MERGE (p)-[:INCLUDES]->(s)", {}),
]


def rows(conn, q, params=None):
    return [dict(r) for r in conn.execute(q, params or {})]


# Each test: (name, what it proves, function(conn) -> actual, expected). expected=None means informational.
def t_connect(conn):
    return rows(conn, "RETURN 1 AS ok")[0]["ok"]


def t_merge(conn):
    q = "MERGE (n:SmokeNode {id: $id}) SET n.name = $name, n.source = 'smoke'"
    conn.execute(q, {"id": "x1", "name": "first"})
    conn.execute(q, {"id": "x1", "name": "second"})
    conn.commit()
    r = rows(conn, "MATCH (n:SmokeNode {id: $id}) RETURN count(n) AS c, collect(n.name) AS names", {"id": "x1"})[0]
    return (r["c"], r["names"])


def t_params_date(conn):
    r = rows(conn, "RETURN date($d) < date($cutoff) AS before, "
                   "duration.inDays(date($today), date($d)).days AS days_left",
             {"d": "2026-12-31", "cutoff": "2027-01-01", "today": "2026-12-05"})[0]
    return (r["before"], r["days_left"])


def t_param_python_date(conn):
    # Informational: can we pass a Python date object directly?
    return rows(conn, "RETURN $d AS d, $d < date('2027-01-01') AS ok", {"d": date(2026, 12, 31)})[0]["ok"]


def t_varlength(conn):
    return rows(conn, f"MATCH (me:Person {{id: 'me'}})-[:{PERK_RELS}*1..4]->(s:Service) "
                      "RETURN count(DISTINCT s) AS n")[0]["n"]


def t_shortest_qpp(conn):
    r = rows(conn, f"MATCH p = SHORTEST 1 (me:Person {{id: 'me'}})-[:{PERK_RELS}]->{{1,4}}(s:Service {{id: 'apple_tv'}}) "
                   "RETURN length(p) AS len")
    return [x["len"] for x in r]


def t_shortest_varlen(conn):
    r = rows(conn, f"MATCH p = SHORTEST 1 (me:Person {{id: 'me'}})-[:{PERK_RELS}*1..4]->(s:Service {{id: 'apple_tv'}}) "
                   "RETURN length(p) AS len")
    return [x["len"] for x in r]


def t_reduce(conn):
    r = rows(conn, "MATCH p = (me:Person {id: 'me'})-[:HAS|ADD_ON|CONTAINS*1..4]->(s:Service {id: 'apple_tv'}) "
                   "RETURN reduce(c = 0.0, r IN relationships(p) | c + coalesce(r.monthly_price, 0)) AS monthly")
    return sorted(x["monthly"] for x in r)


def t_relprop_where(conn):
    a = rows(conn, "MATCH (p:Product)-[r:ADD_ON]->(b:Bundle) WHERE r.monthly_price > $min RETURN b.id AS id",
             {"min": 10})
    d = rows(conn, "MATCH (p:Product)-[r:INCLUDES]->(s:Service) "
                   "WHERE r.needs_activation AND r.activate_by <= date($by) RETURN s.id AS id ORDER BY id",
             {"by": "2027-12-31"})
    return ([x["id"] for x in a], [x["id"] for x in d])


def t_dup_collect(conn):
    r = rows(conn, f"""
        MATCH p = (me:Person {{id: 'me'}})-[:{PERK_RELS}*1..4]->(s:Service)
        WITH s, collect(p) AS paths
        WHERE size(paths) >= 2
        RETURN s.id AS service, size(paths) AS n,
               [x IN paths | [n IN nodes(x) | n.id]] AS routes
        ORDER BY service LIMIT 50""")
    return [(x["service"], x["n"]) for x in r]


PAIR_KEY = "reduce(k = '', n IN nodes({p}) | k + '/' + n.id)"


def t_dup_comma(conn):
    # Two path variables in ONE MATCH. Cypher 25 default: relationships may not repeat across the
    # whole pattern, so the Arcade pair (both paths start with the same HAS edge) should be excluded.
    r = rows(conn, f"""
        MATCH p1 = (me:Person {{id: 'me'}})-[:{PERK_RELS}*1..4]->(s:Service),
              p2 = (me)-[:{PERK_RELS}*1..4]->(s)
        WHERE {PAIR_KEY.format(p='p1')} < {PAIR_KEY.format(p='p2')}
        RETURN s.id AS service ORDER BY service LIMIT 50""")
    return [x["service"] for x in r]


def t_dup_two_match(conn):
    # Same pairs with two MATCH clauses: no uniqueness between clauses, so Arcade should appear.
    r = rows(conn, f"""
        MATCH p1 = (me:Person {{id: 'me'}})-[:{PERK_RELS}*1..4]->(s:Service)
        MATCH p2 = (me)-[:{PERK_RELS}*1..4]->(s)
        WHERE {PAIR_KEY.format(p='p1')} < {PAIR_KEY.format(p='p2')}
        RETURN s.id AS service ORDER BY service LIMIT 50""")
    return [x["service"] for x in r]


def t_count_subquery(conn):
    r = rows(conn, f"MATCH (s:Service) RETURN s.id AS id, "
                   f"COUNT {{ (:Person {{id: 'me'}})-[:{PERK_RELS}*1..4]->(s) }} AS paths ORDER BY id")
    return [(x["id"], x["paths"]) for x in r]


def t_unlabeled_no_limit(conn):
    # Informational: does safe mode refuse an unlabeled read without LIMIT? (matters for run_cypher)
    return len(rows(conn, "MATCH (n) RETURN n.id AS id"))


def t_file_roundtrip(_conn):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "graph.rl")
        with relate.connect(path) as w:
            w.execute("MERGE (n:Service {id: $id}) SET n.source = 'smoke'", {"id": "apple_tv"})
            w.commit()
        with relate.connect(path, read_only=True) as r:
            return r.execute("MATCH (n:Service) RETURN count(n) AS n").single()["n"]


def t_second_open_while_writer(_conn):
    # Informational: the spec relies on "one process owns graph.rl". Same process, second handle:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "graph.rl")
        with relate.connect(path) as w:
            w.execute("MERGE (n:Service {id: 'a'})")
            w.commit()
            try:
                with relate.connect(path, read_only=True) as r:
                    r.execute("RETURN 1 AS ok").single()
                return "second read-only handle opened"
            except Exception as e:  # noqa: BLE001
                return f"refused: {type(e).__name__}: {e}"


TESTS = [
    ("connect :memory:", "client works", t_connect, 1),
    ("MERGE on id", "re-running a MERGE updates, never duplicates", t_merge, (1, ["second"])),
    ("date params + duration", "expiring(days) math", t_params_date, (True, 26)),
    ("Python date as param", "info: can importers pass date objects", t_param_python_date, None),
    ("var-length *1..4", "reach every service from me", t_varlength, 3),
    ("SHORTEST 1 (QPP {1,4})", "Cypher 25 shortest path form", t_shortest_qpp, [2]),
    ("SHORTEST 1 (*1..4)", "var-length shortest form", t_shortest_varlen, [2]),
    ("reduce() over rel props", "cost of a path", t_reduce, [15]),
    ("rel props in WHERE", "price and date filters on edges", t_relprop_where,
     (["apple_one_ind"], ["apple_music", "apple_tv"])),
    ("duplicates: collect paths", "core duplicates pattern", t_dup_collect,
     [("apple_arcade", 2), ("apple_music", 2), ("apple_tv", 2)]),
    ("duplicates: p1,p2 one MATCH", "pairs; shared-edge pair excluded", t_dup_comma, ["apple_music", "apple_tv"]),
    ("duplicates: two MATCHes", "pairs incl. shared-edge pair", t_dup_two_match,
     ["apple_arcade", "apple_music", "apple_tv"]),
    ("COUNT { } subquery", "paths per service", t_count_subquery,
     [("apple_arcade", 2), ("apple_music", 2), ("apple_tv", 2)]),
    ("unlabeled read, no LIMIT", "info: safe-mode behaviour", t_unlabeled_no_limit, None),
    ("single-file round trip", "graph.rl write, close, reopen read-only", t_file_roundtrip, 1),
    ("2nd open while writer open", "info: single-writer rule", t_second_open_while_writer, None),
]


def relate_version() -> str:
    parts = [f"relate-db {getattr(relate, '__version__', '?')}"]
    try:
        out = subprocess.run(["relate", "--version"], capture_output=True, text=True, timeout=10)
        parts.append(((out.stdout or out.stderr).strip() or "CLI: no output").splitlines()[0])
    except FileNotFoundError:
        parts.append("CLI: not on PATH")
    return "; ".join(parts) + f"; Python {sys.version.split()[0]}"


def main() -> int:
    results = []
    with relate.connect(":memory:") as conn:
        try:
            for q, p in SEED:
                conn.execute(q, p)
            conn.commit()
        except Exception as e:  # noqa: BLE001
            print(f"SEED FAILED: {type(e).__name__}: {e}\n{traceback.format_exc()}")
            return 2
        for name, why, fn, expected in TESTS:
            try:
                actual = fn(conn)
                if expected is None:
                    status = "INFO"
                else:
                    status = "PASS" if actual == expected else "FAIL"
                detail = f"got {actual!r}" + ("" if status != "FAIL" else f", expected {expected!r}")
            except Exception as e:  # noqa: BLE001
                status, detail = "FAIL", f"{type(e).__name__}: {e}".replace("\n", " ")
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001
                    pass
            results.append((name, why, status, detail))

    ver = relate_version()
    lines = [f"Relate smoke tests — {date.today().isoformat()} — {ver}", "",
             "| Test | Why | Result | Detail |", "| --- | --- | --- | --- |"]
    lines += [f"| {n} | {w} | {s} | {d.replace('|', '/')} |" for n, w, s, d in results]
    text = "\n".join(lines)
    print(text)
    if "--write" in sys.argv:
        out = Path(__file__).resolve().parent.parent / "docs" / "smoke-test-results.md"
        out.write_text(text + "\n")
        print(f"\nwrote {out}")
    return 1 if any(s == "FAIL" for *_, s, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
