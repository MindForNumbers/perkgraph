// Q1 Duplicates: which services/protections do I get through 2+ routes, and what does each duplicate cost per year?
// Params: $person
// A route from me to a Service is one of:
//   HAS -> Product -INCLUDES-> Service            (perk of a product I hold)
//   PAYS_FOR -> Service                           (direct subscription)
//   PAYS_FOR -> Bundle -CONTAINS-> Service        (direct bundle, or a carrier add-on I took: via_product on PAYS_FOR)
//   WORKS_AT -> Provider -PROVIDES-> Service      (employer)
// optionally ending in SUPERSET_OF (a bigger tier covers a smaller one). A pick-one INCLUDES (choice_group) counts
// only for the service I CHOSE. Route cost = PAYS_FOR monthly x 12; a perk included with a held product costs $0 extra.
// keep = cheapest route (ties: item id). A redundant route's overlap_cost = its cost, except a route that reaches the
// service through SUPERSET_OF (I pay for a higher tier): min(its cost, the lower tier's retail price, the cheaper of
// retail_monthly x 12 and retail_annual). annual_waste = sum of the redundant routes' overlap_cost. If no route costs
// money, the overlap is 'covered_twice_nothing_to_cancel' with $0 waste.
CALL () {
  MATCH p = (me:Person {id: $person})-[:HAS|INCLUDES|PAYS_FOR|CONTAINS|WORKS_AT|PROVIDES|SUPERSET_OF*1..4]->(s:Service)
  WHERE type(relationships(p)[0]) IN ['HAS', 'PAYS_FOR', 'WORKS_AT']
    AND all(r IN relationships(p) WHERE r.choice_group IS NULL
        OR EXISTS { MATCH (me)-[c:CHOSE]->(x:Service) WHERE c.choice_group = r.choice_group AND x = endNode(r) })
  WITH s, p, reduce(c = 0.0, r IN relationships(p) | c + coalesce(r.monthly, 0)) * 12 AS cost,
       CASE WHEN s.retail_annual IS NULL OR s.retail_monthly * 12 < s.retail_annual
            THEN s.retail_monthly * 12 ELSE s.retail_annual END AS retail
  ORDER BY cost, nodes(p)[1].id
  WITH s, collect({
         item: nodes(p)[1].id, item_name: nodes(p)[1].name, via_product: relationships(p)[0].via_product,
         route: [n IN nodes(p) | n.id], via: [r IN relationships(p) | type(r)], annual_cost: round(cost, 2),
         overlap_cost: round(CASE WHEN type(relationships(p)[-1]) = 'SUPERSET_OF' AND retail IS NOT NULL AND retail < cost
                                  THEN retail ELSE cost END, 2)
       }) AS routes
  WHERE size(routes) >= 2
  WITH s, routes, reduce(w = 0.0, x IN routes[1..] | w + x.overlap_cost) AS waste
  RETURN 'Service' AS kind, s.id AS id, s.name AS name,
         CASE WHEN waste > 0 THEN 'paid_duplicate' ELSE 'covered_twice_nothing_to_cancel' END AS status,
         routes[0] AS keep, routes[1..] AS redundant, round(waste, 2) AS annual_waste
  UNION ALL
  // Protections: two different products I hold that protect the same kind (phone, rental_car, ...). One product with
  // two protections of a kind (trip insurance + trip delay) is not an overlap. Card protections cost nothing extra,
  // so these are always 'covered_twice_nothing_to_cancel'. Each route shows its coverage; a dispatch_only protection
  // (a hotline: you pay the provider) is not real coverage and never makes an overlap.
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product)-[:INCLUDES]->(x:Protection)
  WHERE coalesce(x.coverage, '') <> 'dispatch_only'
  WITH x.kind AS kind_id, pr, collect(x)[0] AS x ORDER BY pr.id
  WITH kind_id, collect({
         item: pr.id, item_name: pr.name, via_product: null, coverage: x.coverage,
         route: [$person, pr.id, x.id], via: ['HAS', 'INCLUDES'], annual_cost: 0.0, overlap_cost: 0.0
       }) AS routes
  WHERE size(routes) >= 2
  RETURN 'Protection' AS kind, kind_id AS id, kind_id AS name, 'covered_twice_nothing_to_cancel' AS status,
         routes[0] AS keep, routes[1..] AS redundant, 0.0 AS annual_waste
}
RETURN kind, id, name, status, keep, redundant, annual_waste
ORDER BY annual_waste DESC, kind DESC, id
LIMIT 100
