// Q6 What's $item really worth to me? Value of the perks I use and credits I used vs its annual fee.
// Params: $person, $item (a Product I hold, or a Bundle/Service I pay for), $today
// One row per perk / credit / fee. server/core.py product_value() sums:
//   worth      = perks I use (value x use, as in Q7, $0 when another route already covers it) + credits used this year
//   available  = full value of every perk + each credit's yearly maximum (what the item offers if fully used)
// Perk values, usage fade and covered_by follow the Q7 rules; credit yearly max = cap_per_year, else amount x periods
// per year (monthly 12, quarterly 4, half_year 2, annual / anniversary_year 1, every_4_years 1/4).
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
  WHERE item.id = $item AND type(relationships(p)[-1]) <> 'SUPERSET_OF'
  OPTIONAL MATCH (me)-[u:USES]->(s)
  WITH s, paths, i, p, item, first, u,
       CASE WHEN u.last_used IS NULL THEN null ELSE duration.inDays(date(u.last_used), date($today)).days END AS days_since,
       [r IN relationships(p) WHERE type(r) = 'INCLUDES' | r.value_annual][0] AS include_value,
       CASE WHEN item:Bundle AND type(first) = 'PAYS_FOR'
            THEN first.monthly * 12 / COUNT { (item)-[:CONTAINS]->(:Service) } END AS bundle_share
  RETURN item.id AS item, item.name AS item_name, 'perk' AS reason, s.id AS target, s.name AS target_name,
         round(coalesce(include_value, bundle_share,
                        CASE WHEN s.retail_annual IS NULL OR s.retail_monthly * 12 < s.retail_annual
                             THEN s.retail_monthly * 12 ELSE s.retail_annual END,
                        CASE WHEN item = s THEN first.monthly * 12 END), 2) AS amount,
         null AS max_per_year,
         round(coalesce(u.strength, 0) * CASE WHEN days_since IS NULL THEN 1.0 ELSE 0.5 ^ (toFloat(days_since) / 90) END,
               2) AS effective_strength,
         days_since, u.freq AS freq, CASE WHEN i > 0 THEN nodes(paths[0])[1].name END AS covered_by,
         null AS needs_activation, null AS activated, [n IN nodes(p) | n.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[h:HAS]->(pr:Product {id: $item})-[i:INCLUDES]->(c:Credit)
  WITH me, pr, i, c, date($today) AS t,
       CASE WHEN h.renews_on IS NULL THEN null
            ELSE date({year: date($today).year, month: h.renews_on.month, day: h.renews_on.day}) END AS ann
  WITH me, pr, i, c, t, CASE WHEN ann > t THEN ann ELSE ann + duration({years: 1}) END AS next_ann
  OPTIONAL MATCH (u:Usage)-[:OF]->(c)
  WHERE u.id STARTS WITH 'usage:' + $person + ':'
    AND CASE WHEN c.period = 'anniversary_year'
             THEN u.period = toString(next_ann - duration({years: 1})) + '..' + toString(next_ann)
             ELSE u.period STARTS WITH toString(t.year) END
  WITH me, pr, i, c, sum(coalesce(u.used_amount, 0)) AS used
  RETURN pr.id AS item, pr.name AS item_name, 'credit' AS reason, c.id AS target, c.name AS target_name,
         used AS amount,
         coalesce(c.cap_per_year, c.amount * CASE c.period WHEN 'monthly' THEN 12 WHEN 'quarterly' THEN 4
                  WHEN 'half_year' THEN 2 WHEN 'annual' THEN 1 WHEN 'anniversary_year' THEN 1
                  WHEN 'every_4_years' THEN 0.25 END) AS max_per_year,
         null AS effective_strength, null AS days_since, null AS freq, null AS covered_by,
         coalesce(i.needs_activation, c.needs_activation, false) AS needs_activation,
         EXISTS { (me)-[:ACTIVATED]->(c) } AS activated, [me.id, pr.id, c.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product {id: $item})
  RETURN pr.id AS item, pr.name AS item_name, 'fee' AS reason, pr.id AS target, pr.name AS target_name,
         coalesce(pr.annual_fee, pr.monthly_price * 12) AS amount, null AS max_per_year, null AS effective_strength,
         null AS days_since, null AS freq, null AS covered_by, null AS needs_activation, null AS activated,
         [me.id, pr.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[r:PAYS_FOR]->(t:Bundle|Service {id: $item})
  RETURN t.id AS item, t.name AS item_name, 'fee' AS reason, t.id AS target, t.name AS target_name,
         round(r.monthly * 12, 2) AS amount, null AS max_per_year, null AS effective_strength, null AS days_since,
         null AS freq, null AS covered_by, null AS needs_activation, null AS activated, [me.id, t.id] AS route
}
RETURN item, item_name, reason, target, target_name, amount, max_per_year, effective_strength, days_since, freq,
       covered_by, needs_activation, activated, route
ORDER BY reason, target
LIMIT 200
