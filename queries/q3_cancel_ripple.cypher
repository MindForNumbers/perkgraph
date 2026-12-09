// Q3 Cancel ripple: if I cancel $item (a Product I hold, or a Bundle/Service I pay for), what disappears and what is
// still covered by another route? Params: $person, $item
// Routes are the same as Q1. A route depends on $item if its first hop is $item or it was taken via $item
// (PAYS_FOR.via_product, e.g. a carrier add-on). Rows:
//   Service    lost | still_covered   (with the routes that go and the routes that remain)
//   Credit / Discount / Protection    lost | still_covered (protections: another held product covers the same kind;
//                                     a dispatch_only protection, a hotline where you pay, never keeps it covered)
//   Cost       stops_paying           (the product's fee, and any add-on paid through it)
CALL () {
  MATCH p = (me:Person {id: $person})-[:HAS|INCLUDES|PAYS_FOR|CONTAINS|WORKS_AT|PROVIDES|SUPERSET_OF*1..4]->(s:Service)
  WHERE type(relationships(p)[0]) IN ['HAS', 'PAYS_FOR', 'WORKS_AT']
    AND all(r IN relationships(p) WHERE r.choice_group IS NULL
        OR EXISTS { MATCH (me)-[c:CHOSE]->(x:Service) WHERE c.choice_group = r.choice_group AND x = endNode(r) })
  WITH me, s, collect(p) AS paths
  WITH me, s,
       [x IN paths WHERE nodes(x)[1].id = $item OR relationships(x)[0].via_product = $item] AS gone,
       [x IN paths WHERE NOT (nodes(x)[1].id = $item OR coalesce(relationships(x)[0].via_product = $item, false))] AS kept
  WHERE size(gone) > 0
  OPTIONAL MATCH (me)-[u:USES]->(s)
  RETURN 'Service' AS kind, s.id AS id, s.name AS name,
         CASE WHEN size(kept) = 0 THEN 'lost' ELSE 'still_covered' END AS status,
         [x IN gone | [n IN nodes(x) | n.id]] AS lost_routes, [x IN kept | [n IN nodes(x) | n.id]] AS remaining_routes,
         u.freq AS you_use, u.last_used AS last_used, null AS annual_amount
  UNION ALL
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product {id: $item})-[:INCLUDES]->(c:Credit|Discount|Protection)
  OPTIONAL MATCH (me)-[:HAS]->(o:Product)-[:INCLUDES]->(c2:Protection)
  WHERE c:Protection AND o.id <> $item AND c2.kind = c.kind AND coalesce(c2.coverage, '') <> 'dispatch_only'
  WITH me, pr, c, collect(CASE WHEN o IS NULL THEN null ELSE [me.id, o.id, c2.id] END) AS others
  RETURN labels(c)[0] AS kind, c.id AS id, coalesce(c.name, c.kind) AS name,
         CASE WHEN size(others) = 0 THEN 'lost' ELSE 'still_covered' END AS status,
         [[me.id, pr.id, c.id]] AS lost_routes, others AS remaining_routes,
         null AS you_use, null AS last_used, c.amount AS annual_amount
  UNION ALL
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product {id: $item})
  RETURN 'Cost' AS kind, pr.id AS id, pr.name AS name, 'stops_paying' AS status,
         [[me.id, pr.id]] AS lost_routes, [] AS remaining_routes, null AS you_use, null AS last_used,
         coalesce(pr.annual_fee, pr.monthly_price * 12) AS annual_amount
  UNION ALL
  MATCH (me:Person {id: $person})-[r:PAYS_FOR]->(t:Bundle|Service)
  WHERE t.id = $item OR r.via_product = $item
  RETURN 'Cost' AS kind, t.id AS id, t.name AS name, 'stops_paying' AS status,
         [[me.id, t.id]] AS lost_routes, [] AS remaining_routes, null AS you_use, null AS last_used,
         round(r.monthly * 12, 2) AS annual_amount
}
RETURN kind, id, name, status, lost_routes, remaining_routes, you_use, last_used, annual_amount
ORDER BY kind, status, id
LIMIT 100
