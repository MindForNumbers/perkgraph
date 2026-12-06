// My perks: everything I'm entitled to, grouped by where it comes from (the first hop of its route).
// Params: $person
// Services follow the Q1 route rules (a lower tier reached through SUPERSET_OF is not listed separately); credits,
// discounts and protections come from products I hold; stipends and discounts from my employer.
CALL () {
  MATCH p = (me:Person {id: $person})-[:HAS|INCLUDES|PAYS_FOR|CONTAINS|WORKS_AT|PROVIDES*1..3]->(s:Service)
  WHERE type(relationships(p)[0]) IN ['HAS', 'PAYS_FOR', 'WORKS_AT']
    AND all(r IN relationships(p) WHERE r.choice_group IS NULL
        OR EXISTS { MATCH (me)-[c:CHOSE]->(x:Service) WHERE c.choice_group = r.choice_group AND x = endNode(r) })
  OPTIONAL MATCH (s)-[:IN_CATEGORY]->(cat:Category)
  RETURN 'Service' AS kind, s.id AS id, s.name AS name, nodes(p)[1].id AS from_id, nodes(p)[1].name AS from_name,
         null AS amount, null AS period, cat.id AS category, s.source AS source, [n IN nodes(p) | n.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product)-[:INCLUDES]->(c:Credit|Discount|Protection)
  OPTIONAL MATCH (c)-[:APPLIES_TO|IN_CATEGORY]->(cat:Category)
  WITH me, pr, c, collect(cat.id)[0] AS category
  RETURN labels(c)[0] AS kind, c.id AS id, c.name AS name, pr.id AS from_id, pr.name AS from_name,
         coalesce(c.amount, c.amount_monthly, c.limit) AS amount, c.period AS period, category, c.source AS source,
         [me.id, pr.id, c.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:WORKS_AT]->(e:Provider)-[:PROVIDES]->(c:Stipend|Discount)
  OPTIONAL MATCH (c)-[:APPLIES_TO]->(cat:Category)
  WITH me, e, c, collect(cat.id)[0] AS category
  RETURN labels(c)[0] AS kind, c.id AS id, c.name AS name, e.id AS from_id, e.name AS from_name,
         coalesce(c.amount, c.pct) AS amount, c.period AS period, category, c.source AS source,
         [me.id, e.id, c.id] AS route
}
RETURN kind, id, name, from_id, from_name, amount, period, category, source, route
ORDER BY from_name, kind, name
LIMIT 300
