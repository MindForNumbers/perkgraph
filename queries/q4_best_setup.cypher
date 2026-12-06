// Q4 Best setup (simplified): the services I use and every route to each, cheapest first (same route rules as Q1).
// Params: $person, $today
// server/core.py best_setup() runs a greedy keep/drop over the Q7 scores for a goal: repeatedly drop the lowest-scoring
// "consider cancelling" item and re-score, but never drop the last remaining route to a used service that had 2+
// routes today (the "cancel one of these, not both" pairs, e.g. Peacock direct vs Walmart+). A used service with a
// single route can be dropped; Q7 already weighed losing it, except a favorite (effective strength >= 4): then the
// drop happens only if the service has its own retail price (retail_annual here, the cheaper of monthly x 12 and
// annual), and the plan says "replace with <service> at $X/yr" and counts saving = fee - replacement.
// This query is the constraint table those checks read.
MATCH p = (me:Person {id: $person})-[:HAS|INCLUDES|PAYS_FOR|CONTAINS|WORKS_AT|PROVIDES|SUPERSET_OF*1..4]->(s:Service)
WHERE type(relationships(p)[0]) IN ['HAS', 'PAYS_FOR', 'WORKS_AT']
  AND all(r IN relationships(p) WHERE r.choice_group IS NULL
      OR EXISTS { MATCH (me)-[c:CHOSE]->(x:Service) WHERE c.choice_group = r.choice_group AND x = endNode(r) })
  AND EXISTS { (me)-[:USES]->(s) }
MATCH (me)-[u:USES]->(s)
WITH s, u, p, reduce(c = 0.0, r IN relationships(p) | c + coalesce(r.monthly, 0)) * 12 AS cost
ORDER BY cost, nodes(p)[1].id
WITH s, u, collect({item: nodes(p)[1].id, item_name: nodes(p)[1].name, via_product: relationships(p)[0].via_product,
                     annual_cost: round(cost, 2), route: [n IN nodes(p) | n.id]}) AS routes
WITH s, u, routes,
     CASE WHEN u.last_used IS NULL THEN null ELSE duration.inDays(date(u.last_used), date($today)).days END AS days_since
WHERE u.strength > 0
RETURN s.id AS service, s.name AS name, u.freq AS freq,
       round(u.strength * CASE WHEN days_since IS NULL THEN 1.0 ELSE 0.5 ^ (toFloat(days_since) / 90) END, 2)
         AS effective_strength,
       CASE WHEN s.retail_annual IS NULL OR s.retail_monthly * 12 < s.retail_annual
            THEN round(s.retail_monthly * 12, 2) ELSE s.retail_annual END AS retail_annual,
       size(routes) AS route_count, routes
ORDER BY route_count DESC, service
LIMIT 100
