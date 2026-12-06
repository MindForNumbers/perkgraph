// Q7 Keep or cancel: the reasons behind each thing I hold or pay for, each with its path. Params: $person, $today
// One row per reason; server/core.py applies the goal weights ($w presets in the spec) and sums them into a score.
// Items: Products I HAS, and Bundles/Services I PAYS_FOR (direct subscriptions and carrier add-ons I took).
// Reasons:
//   fee    annual cost (product annual_fee or monthly_price x 12; PAYS_FOR monthly x 12). Negative.
//   perk   a service this item gives me (routes as in Q1). value_annual = the route's INCLUDES value_annual, else
//          for a bundle route my bundle price split evenly over its services, else the service's retail price.
//          effective_strength = USES.strength x 0.5^(days since last_used / 90) (usage fade).
//          covered_by = the cheaper route's item when this route is the redundant one (Q1), so the value counts once.
//   credit a credit this product includes: amount used in $today's calendar year (Usage periods starting with it).
CALL () {
  MATCH p = (me:Person {id: $person})-[:HAS|INCLUDES|PAYS_FOR|CONTAINS|WORKS_AT|PROVIDES|SUPERSET_OF*1..4]->(s:Service)
  WHERE type(relationships(p)[0]) IN ['HAS', 'PAYS_FOR', 'WORKS_AT']
    AND all(r IN relationships(p) WHERE r.choice_group IS NULL
        OR EXISTS { MATCH (me)-[c:CHOSE]->(x:Service) WHERE c.choice_group = r.choice_group AND x = endNode(r) })
  WITH me, s, p, reduce(c = 0.0, r IN relationships(p) | c + coalesce(r.monthly, 0)) AS monthly
  ORDER BY monthly, nodes(p)[1].id
  WITH me, s, collect(p) AS paths
  UNWIND range(0, size(paths) - 1) AS i
  WITH me, s, paths, i, paths[i] AS p, nodes(paths[i])[1] AS item, relationships(paths[i])[0] AS first
  WHERE NOT item:Provider                       // employer perks are not something you keep or cancel
    AND type(relationships(p)[-1]) <> 'SUPERSET_OF'   // a lower tier comes with the higher one: count it once
  OPTIONAL MATCH (me)-[u:USES]->(s)
  WITH me, s, paths, i, p, item, first, u,
       CASE WHEN u.last_used IS NULL THEN null ELSE duration.inDays(date(u.last_used), date($today)).days END AS days_since,
       [r IN relationships(p) WHERE type(r) = 'INCLUDES' | r.value_annual][0] AS include_value,
       CASE WHEN item:Bundle AND type(first) = 'PAYS_FOR'
            THEN first.monthly * 12 / COUNT { (item)-[:CONTAINS]->(:Service) } END AS bundle_share
  RETURN coalesce(first.via_product, item.id) AS item_owner, item.id AS item, item.name AS item_name,
         'perk' AS reason, s.id AS target, s.name AS target_name,
         round(coalesce(include_value, bundle_share, s.retail_monthly * 12, s.retail_annual,
                        CASE WHEN item = s THEN first.monthly * 12 END), 2) AS amount,
         round(coalesce(u.strength, 0) * CASE WHEN days_since IS NULL THEN 1.0 ELSE 0.5 ^ (toFloat(days_since) / 90) END,
               2) AS effective_strength,
         days_since, u.freq AS freq,
         EXISTS { (s)-[:IN_CATEGORY]->(:Category {id: 'travel'}) } AS travel,
         CASE WHEN i > 0 THEN nodes(paths[0])[1].name END AS covered_by,
         null AS needs_activation, null AS activated,
         [n IN nodes(p) | n.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product)
  RETURN pr.id AS item_owner, pr.id AS item, pr.name AS item_name, 'fee' AS reason, pr.id AS target,
         pr.name AS target_name, coalesce(pr.annual_fee, pr.monthly_price * 12) AS amount,
         null AS effective_strength, null AS days_since, null AS freq, false AS travel, null AS covered_by,
         null AS needs_activation, null AS activated, [me.id, pr.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[r:PAYS_FOR]->(t:Bundle|Service)
  RETURN coalesce(r.via_product, t.id) AS item_owner, t.id AS item, t.name AS item_name, 'fee' AS reason,
         t.id AS target, t.name AS target_name, round(r.monthly * 12, 2) AS amount,
         null AS effective_strength, null AS days_since, null AS freq, false AS travel, null AS covered_by,
         null AS needs_activation, null AS activated, [me.id, t.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product)-[i:INCLUDES]->(c:Credit)
  OPTIONAL MATCH (u:Usage)-[:OF]->(c)
  WHERE u.period STARTS WITH toString(date($today).year) AND u.id STARTS WITH 'usage:' + $person + ':'
  WITH me, pr, i, c, sum(coalesce(u.used_amount, 0)) AS used
  RETURN pr.id AS item_owner, pr.id AS item, pr.name AS item_name, 'credit' AS reason, c.id AS target,
         c.name AS target_name, used AS amount, null AS effective_strength, null AS days_since, null AS freq,
         EXISTS { (c)-[:APPLIES_TO]->(:Category {id: 'travel'}) } AS travel, null AS covered_by,
         coalesce(i.needs_activation, c.needs_activation, false) AS needs_activation,
         EXISTS { (me)-[:ACTIVATED]->(c) } AS activated, [me.id, pr.id, c.id] AS route
}
RETURN item_owner, item, item_name, reason, target, target_name, amount, effective_strength, days_since, freq, travel,
       covered_by, needs_activation, activated, route
ORDER BY item, reason, target
LIMIT 500
