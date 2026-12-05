Relate smoke tests — 2026-12-05 — relate-db 1.5.0; Relate v1.5.0; Python 3.12.7

| Test | Why | Result | Detail |
| --- | --- | --- | --- |
| connect :memory: | client works | PASS | got 1 |
| MERGE on id | re-running a MERGE updates, never duplicates | PASS | got (1, ['second']) |
| date params + duration | expiring(days) math | PASS | got (True, 26) |
| Python date as param | info: can importers pass date objects | INFO | got True |
| var-length *1..4 | reach every service from me | PASS | got 3 |
| SHORTEST 1 (QPP {1,4}) | Cypher 25 shortest path form | PASS | got [2] |
| SHORTEST 1 (*1..4) | var-length shortest form | PASS | got [2] |
| reduce() over rel props | cost of a path | PASS | got [15.0] |
| rel props in WHERE | price and date filters on edges | PASS | got (['apple_one_ind'], ['apple_music', 'apple_tv']) |
| duplicates: collect paths | core duplicates pattern | PASS | got [('apple_arcade', 2), ('apple_music', 2), ('apple_tv', 2)] |
| duplicates: p1,p2 one MATCH | pairs; shared-edge pair excluded | PASS | got ['apple_music', 'apple_tv'] |
| duplicates: two MATCHes | pairs incl. shared-edge pair | PASS | got ['apple_arcade', 'apple_music', 'apple_tv'] |
| COUNT { } subquery | paths per service | PASS | got [('apple_arcade', 2), ('apple_music', 2), ('apple_tv', 2)] |
| unlabeled read, no LIMIT | info: safe-mode behaviour | INFO | got 8 |
| single-file round trip | graph.rl write, close, reopen read-only | PASS | got 1 |
| 2nd open while writer open | info: single-writer rule | INFO | got 'refused: OperationalError: storage locked: /private/var/folders/n7/l_c0n_v529ggfr656mjy08780000gn/T/tmp9_26omyg/graph.rl' |
