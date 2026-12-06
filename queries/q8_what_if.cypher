// Q8 What-if: the raw material to compare my setup before vs after a hypothetical change. Read-only; never writes.
// Params: $person, $add (list of Product, Bundle or Service ids to add hypothetically), $today
// server/core.py what_if(add, remove) drops removed items (and add-ons taken via them) in Python and diffs
// duplicates (Q1 rules), coverage (protections by kind), used services and annual cost.
// Rows:
//   route       a route to a Service: today's routes (Q1 rules, hypothetical = false) and the routes an added item
//               would give (hypothetical = true): a Product's INCLUDES (pick-one choice_group perks only if I already
//               CHOSE that service), a Bundle's CONTAINS or a Service itself, each optionally ending in SUPERSET_OF.
//               An added Bundle/Service is a direct subscription at its listed price.
//   protection  a protection from a product I hold or would add (by kind)
//   fee         the annual cost of each item I hold or pay for, and of each added item
//   uses        services I use, with effective strength (usage fade as in Q7)
CALL () {
  MATCH p = (me:Person {id: $person})-[:HAS|INCLUDES|PAYS_FOR|CONTAINS|WORKS_AT|PROVIDES|SUPERSET_OF*1..4]->(s:Service)
  WHERE type(relationships(p)[0]) IN ['HAS', 'PAYS_FOR', 'WORKS_AT']
    AND all(r IN relationships(p) WHERE r.choice_group IS NULL
        OR EXISTS { MATCH (me)-[c:CHOSE]->(x:Service) WHERE c.choice_group = r.choice_group AND x = endNode(r) })
  RETURN 'route' AS row, nodes(p)[1].id AS item, nodes(p)[1].name AS item_name,
         coalesce(relationships(p)[0].via_product, nodes(p)[1].id) AS owner, s.id AS target, s.name AS target_name,
         round(reduce(c = 0.0, r IN relationships(p) | c + coalesce(r.monthly, 0)) * 12, 2) AS annual_cost,
         null AS detail, false AS hypothetical, [n IN nodes(p) | n.id] AS route
  UNION ALL
  MATCH p = (pr:Product)-[i:INCLUDES]->(:Service)-[:SUPERSET_OF*0..2]->(s:Service)
  WHERE pr.id IN $add
    AND (i.choice_group IS NULL
         OR EXISTS { MATCH (:Person {id: $person})-[c:CHOSE]->(x:Service)
                     WHERE c.choice_group = i.choice_group AND x = endNode(i) })
  RETURN 'route' AS row, pr.id AS item, pr.name AS item_name, pr.id AS owner, s.id AS target, s.name AS target_name,
         0.0 AS annual_cost, null AS detail, true AS hypothetical, [$person] + [n IN nodes(p) | n.id] AS route
  UNION ALL
  MATCH p = (b:Bundle)-[:CONTAINS]->(:Service)-[:SUPERSET_OF*0..2]->(s:Service)
  WHERE b.id IN $add
  RETURN 'route' AS row, b.id AS item, b.name AS item_name, b.id AS owner, s.id AS target, s.name AS target_name,
         round(b.monthly_price * 12, 2) AS annual_cost, null AS detail, true AS hypothetical,
         [$person] + [n IN nodes(p) | n.id] AS route
  UNION ALL
  MATCH p = (s0:Service)-[:SUPERSET_OF*0..2]->(s:Service)
  WHERE s0.id IN $add
  RETURN 'route' AS row, s0.id AS item, s0.name AS item_name, s0.id AS owner, s.id AS target, s.name AS target_name,
         round(s0.retail_monthly * 12, 2) AS annual_cost, null AS detail, true AS hypothetical,
         [$person] + [n IN nodes(p) | n.id] AS route
  UNION ALL
  MATCH (pr:Product)-[:INCLUDES]->(x:Protection)
  WHERE pr.id IN $add OR EXISTS { (:Person {id: $person})-[:HAS]->(pr) }
  RETURN 'protection' AS row, pr.id AS item, pr.name AS item_name, pr.id AS owner, x.kind AS target,
         x.id AS target_name, null AS annual_cost, x.limit AS detail, pr.id IN $add AS hypothetical,
         [$person, pr.id, x.id] AS route
  UNION ALL
  MATCH (pr:Product)
  WHERE pr.id IN $add OR EXISTS { (:Person {id: $person})-[:HAS]->(pr) }
  RETURN 'fee' AS row, pr.id AS item, pr.name AS item_name, pr.id AS owner, pr.id AS target, pr.name AS target_name,
         coalesce(pr.annual_fee, pr.monthly_price * 12) AS annual_cost, pr.kind AS detail, pr.id IN $add AS hypothetical,
         [$person, pr.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[r:PAYS_FOR]->(t:Bundle|Service)
  RETURN 'fee' AS row, t.id AS item, t.name AS item_name, coalesce(r.via_product, t.id) AS owner, t.id AS target,
         t.name AS target_name, round(r.monthly * 12, 2) AS annual_cost, null AS detail, false AS hypothetical,
         [me.id, t.id] AS route
  UNION ALL
  MATCH (b:Bundle) WHERE b.id IN $add
  RETURN 'fee' AS row, b.id AS item, b.name AS item_name, b.id AS owner, b.id AS target, b.name AS target_name,
         round(b.monthly_price * 12, 2) AS annual_cost, null AS detail, true AS hypothetical, [$person, b.id] AS route
  UNION ALL
  MATCH (s:Service) WHERE s.id IN $add
  RETURN 'fee' AS row, s.id AS item, s.name AS item_name, s.id AS owner, s.id AS target, s.name AS target_name,
         round(s.retail_monthly * 12, 2) AS annual_cost, null AS detail, true AS hypothetical, [$person, s.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[u:USES]->(s:Service)
  WHERE u.strength > 0
  WITH s, u, CASE WHEN u.last_used IS NULL THEN null
                  ELSE duration.inDays(date(u.last_used), date($today)).days END AS days_since
  RETURN 'uses' AS row, null AS item, null AS item_name, null AS owner, s.id AS target, s.name AS target_name,
         null AS annual_cost,
         round(u.strength * CASE WHEN days_since IS NULL THEN 1.0 ELSE 0.5 ^ (toFloat(days_since) / 90) END, 2)
           AS detail,
         false AS hypothetical, [$person, s.id] AS route
}
RETURN row, item, item_name, owner, target, target_name, annual_cost, detail, hypothetical, route
ORDER BY row, target, annual_cost, item
LIMIT 1000
