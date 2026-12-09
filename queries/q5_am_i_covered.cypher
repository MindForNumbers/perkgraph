// Q5 Am I covered for $kind? Protections whose Category is $kind (rental_car, phone, travel, purchase,
// extended_warranty, roadside), with limits, conditions and what each REQUIRES (e.g. "pay the rental with this card").
// Params: $person, $kind
// held = true: a product I HAS covers it (route me -> product -> protection -> category).
// held = false: listed for information only (a product in the graph I don't hold); not a recommendation, no referral.
// coverage: rental_car primary|secondary; roadside covered|dispatch_only (dispatch_only = a hotline, you pay the
// provider: never real coverage; core.am_i_covered lists those apart). Roadside adds tow_miles, calls_per_year,
// locksmith_limit, fuel_included.
MATCH (cat:Category {id: $kind})<-[:IN_CATEGORY]-(x:Protection)<-[i:INCLUDES]-(pr:Product)
OPTIONAL MATCH (x)-[req:REQUIRES]->(rp:Product)
WITH cat, x, i, pr, req, rp, EXISTS { (:Person {id: $person})-[:HAS]->(pr) } AS held
RETURN held, pr.id AS product, pr.name AS product_name, pr.kind AS product_kind, x.id AS protection, x.name AS name,
       x.kind AS kind,
       x.limit AS limit, x.deductible AS deductible, x.max_claims_per_year AS max_claims_per_year,
       x.coverage AS coverage, x.tow_miles AS tow_miles, x.calls_per_year AS calls_per_year,
       x.locksmith_limit AS locksmith_limit, x.fuel_included AS fuel_included,
       x.conditions AS conditions, x.notes AS notes,
       req.condition AS requires, rp.id AS pay_with,
       CASE WHEN held THEN [$person, pr.id, x.id, cat.id] ELSE [pr.id, x.id, cat.id] END AS route,
       i.source_url AS source_url, i.as_of AS as_of
ORDER BY held DESC, coalesce(x.coverage, '') = 'dispatch_only', coalesce(x.tow_miles, 0) DESC, coalesce(x.limit, 0) DESC,
         product
LIMIT 100
