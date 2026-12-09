// Q7 Keep or cancel: the reasons behind each thing I hold or pay for, each with its path. Params: $person, $today
// One row per reason; server/core.py applies the goal weights ($w presets in the spec) and sums them into a score.
// Items: Products I HAS, and Bundles/Services I PAYS_FOR (direct subscriptions and carrier add-ons I took).
// Not items: employer perks, and products of kind ['phone_plan', 'health_plan', 'library_card'] (their perks still count as other routes).
// Reasons:
//   fee    annual cost (product annual_fee or monthly_price x 12; PAYS_FOR monthly x 12). Negative.
//   perk   a service this item gives me (routes as in Q1). value_annual = the route's INCLUDES value_annual, else
//          for a bundle route my bundle price split evenly over its services, else the service's retail price
//          (the cheaper of retail_monthly x 12 and retail_annual).
//          effective_strength = USES.strength x 0.5^(days since last_used / 90) (usage fade).
//          covered_by = the cheaper route's item when this route is the redundant one (Q1), so the value counts once.
//          route_items = the first hop of every route to this service (incl. employer and non-item products).
//   credit a credit this product includes: amount used in $today's calendar year (Usage periods starting with it);
//          for anniversary_year credits, in the current anniversary period (as in Q2).
//   protection  a protection a product I hold includes (target = kind; any held product, items or not, since it is
//          a route either way). detail {coverage, product_kind, protection}. core.score_items gives the only product
//          that really covers a kind (coverage not dispatch_only) a $0 reason with no price, like an unvalued perk.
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
    AND NOT (item:Product AND item.kind IN ['phone_plan', 'health_plan', 'library_card'])
  OPTIONAL MATCH (me)-[u:USES]->(s)
  WITH me, s, paths, i, p, item, first, u,
       CASE WHEN u.last_used IS NULL THEN null ELSE duration.inDays(date(u.last_used), date($today)).days END AS days_since,
       [r IN relationships(p) WHERE type(r) = 'INCLUDES' | r.value_annual][0] AS include_value,
       CASE WHEN item:Bundle AND type(first) = 'PAYS_FOR'
            THEN first.monthly * 12 / COUNT { (item)-[:CONTAINS]->(:Service) } END AS bundle_share
  RETURN coalesce(first.via_product, item.id) AS item_owner, item.id AS item, item.name AS item_name,
         'perk' AS reason, s.id AS target, s.name AS target_name,
         round(coalesce(include_value, bundle_share,
                        CASE WHEN s.retail_annual IS NULL OR s.retail_monthly * 12 < s.retail_annual
                             THEN s.retail_monthly * 12 ELSE s.retail_annual END,
                        CASE WHEN item = s THEN first.monthly * 12 END), 2) AS amount,
         round(coalesce(u.strength, 0) * CASE WHEN days_since IS NULL THEN 1.0 ELSE 0.5 ^ (toFloat(days_since) / 90) END,
               2) AS effective_strength,
         days_since, u.freq AS freq,
         EXISTS { (s)-[:IN_CATEGORY]->(:Category {id: 'travel'}) } AS travel,
         CASE WHEN i > 0 THEN nodes(paths[0])[1].name END AS covered_by,
         null AS needs_activation, null AS activated,
         [n IN nodes(p) | n.id] AS route,
         [x IN paths | nodes(x)[1].id] AS route_items, [x IN paths | nodes(x)[1].name] AS route_names, null AS detail
  UNION ALL
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product)
  WHERE NOT pr.kind IN ['phone_plan', 'health_plan', 'library_card']
  RETURN pr.id AS item_owner, pr.id AS item, pr.name AS item_name, 'fee' AS reason, pr.id AS target,
         pr.name AS target_name, coalesce(pr.annual_fee, pr.monthly_price * 12) AS amount,
         null AS effective_strength, null AS days_since, null AS freq, false AS travel, null AS covered_by,
         null AS needs_activation, null AS activated, [me.id, pr.id] AS route, null AS route_items, null AS route_names, null AS detail
  UNION ALL
  MATCH (me:Person {id: $person})-[r:PAYS_FOR]->(t:Bundle|Service)
  RETURN coalesce(r.via_product, t.id) AS item_owner, t.id AS item, t.name AS item_name, 'fee' AS reason,
         t.id AS target, t.name AS target_name, round(r.monthly * 12, 2) AS amount,
         null AS effective_strength, null AS days_since, null AS freq, false AS travel, null AS covered_by,
         null AS needs_activation, null AS activated, [me.id, t.id] AS route, null AS route_items, null AS route_names, null AS detail
  UNION ALL
  MATCH (me:Person {id: $person})-[h:HAS]->(pr:Product)-[i:INCLUDES]->(c:Credit)
  WHERE NOT pr.kind IN ['phone_plan', 'health_plan', 'library_card']
  WITH me, pr, i, c, date($today) AS t,
       CASE WHEN h.renews_on IS NULL THEN null
            ELSE date({year: date($today).year, month: h.renews_on.month, day: h.renews_on.day}) END AS ann
  WITH me, pr, i, c, t, CASE WHEN ann > t THEN ann ELSE ann + duration({years: 1}) END AS next_ann
  OPTIONAL MATCH (me)-[:LOGGED]->(u:Usage)-[:OF]->(c)
  WHERE CASE WHEN c.period = 'anniversary_year'
             THEN u.period = toString(next_ann - duration({years: 1})) + '..' + toString(next_ann)
             ELSE u.period STARTS WITH toString(t.year) END
  WITH me, pr, i, c, sum(coalesce(u.used_amount, 0)) AS used
  RETURN pr.id AS item_owner, pr.id AS item, pr.name AS item_name, 'credit' AS reason, c.id AS target,
         c.name AS target_name, used AS amount, null AS effective_strength, null AS days_since, null AS freq,
         EXISTS { (c)-[:APPLIES_TO]->(:Category {id: 'travel'}) } AS travel, null AS covered_by,
         coalesce(i.needs_activation, c.needs_activation, false) AS needs_activation,
         EXISTS { (me)-[:ACTIVATED]->(c) } AS activated, [me.id, pr.id, c.id] AS route, null AS route_items, null AS route_names, null AS detail
  UNION ALL
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product)-[:INCLUDES]->(x:Protection)
  RETURN pr.id AS item_owner, pr.id AS item, pr.name AS item_name, 'protection' AS reason, x.kind AS target,
         x.name AS target_name, null AS amount, null AS effective_strength, null AS days_since, null AS freq,
         false AS travel, null AS covered_by, null AS needs_activation, null AS activated,
         [me.id, pr.id, x.id, x.kind] AS route, null AS route_items, null AS route_names,
         {coverage: x.coverage, product_kind: pr.kind, protection: x.id} AS detail
}
RETURN item_owner, item, item_name, reason, target, target_name, amount, effective_strength, days_since, freq, travel,
       covered_by, needs_activation, activated, route, route_items, route_names, detail
ORDER BY item, reason, target
LIMIT 500
