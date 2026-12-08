// Q2 Unused & expiring: credits, stipends and perks that are unactivated, unused, or lapse within $days.
// Params: $person, $today (YYYY-MM-DD), $days
// Deadline rule (spec): use_by if set, else the end of the current calendar period for $today
// (monthly / half_year / quarterly / annual); anniversary_year ends on the next anniversary of HAS.renews_on.
// A Credit's expires_on (program end) caps it.
// Usage in the current period = Usage nodes whose period label matches ('2026-12', '2026-H2', '2026-Q4', '2026',
// anniversary_year: '2026-03-10..2027-03-10').
// status: not_activated | unused | partly_used | no_usage_logged (no Usage record for this period).
// needs: the products/bundles/services a credit applies to when I hold none of them (core lists it apart).
CALL () {
  MATCH (me:Person {id: $person})
  CALL (me) {
    MATCH (me)-[h:HAS]->(pr:Product)-[i:INCLUDES]->(c:Credit)
    RETURN c, 'Credit' AS kind, pr.id AS from_id, pr.name AS from_name, h.renews_on AS renews_on,
           coalesce(i.needs_activation, c.needs_activation, false) AS needs_activation,
           EXISTS { (me)-[:ACTIVATED]->(c) } AS activated
    UNION
    MATCH (me)-[:WORKS_AT]->(e:Provider)-[:PROVIDES]->(c:Stipend)
    RETURN c, 'Stipend' AS kind, e.id AS from_id, e.name AS from_name, null AS renews_on,
           false AS needs_activation, true AS activated
  }
  // A credit whose only targets are products, bundles or services I don't hold is usable only if I subscribe:
  // needs = those targets (else []). A category target, or one I hold, pay for, chose or get included, clears it.
  OPTIONAL MATCH (c)-[:APPLIES_TO]->(tg:Category|Product|Bundle|Service)
  WITH me, c, kind, from_id, from_name, renews_on, needs_activation, activated, collect(tg) AS targets
  WITH me, c, kind, from_id, from_name, renews_on, needs_activation, activated, targets,
       [x IN targets WHERE NOT x:Category AND NOT EXISTS { (me)-[:HAS|PAYS_FOR|CHOSE]->(x) }
                       AND NOT EXISTS { (me)-[:HAS|PAYS_FOR]->(:Product|Bundle)-[:INCLUDES|CONTAINS]->(x) }] AS unheld
  WITH me, c, kind, from_id, from_name, renews_on, needs_activation, activated,
       CASE WHEN size(targets) > 0 AND size(unheld) = size(targets) THEN [x IN unheld | x.id] ELSE [] END AS needs
  WITH me, c, kind, from_id, from_name, needs_activation, activated, needs, date($today) AS t,
       CASE WHEN renews_on IS NULL THEN null
            ELSE date({year: date($today).year, month: renews_on.month, day: renews_on.day}) END AS ann
  WHERE c.amount IS NOT NULL
  WITH me, c, kind, from_id, from_name, needs_activation, activated, needs, t,
       CASE WHEN ann > t THEN ann ELSE ann + duration({years: 1}) END AS next_ann
  WITH me, c, kind, from_id, from_name, needs_activation, activated, needs, t,
       CASE c.period
         WHEN 'monthly'   THEN toString(t.year) + '-' + right('0' + toString(t.month), 2)
         WHEN 'half_year' THEN toString(t.year) + CASE WHEN t.month <= 6 THEN '-H1' ELSE '-H2' END
         WHEN 'quarterly' THEN toString(t.year) + '-Q' + toString((t.month - 1) / 3 + 1)
         WHEN 'annual'    THEN toString(t.year)
         WHEN 'anniversary_year' THEN toString(next_ann - duration({years: 1})) + '..' + toString(next_ann)
       END AS period_label,
       CASE c.period
         WHEN 'monthly'   THEN date({year: t.year, month: t.month, day: 1}) + duration({months: 1}) - duration({days: 1})
         WHEN 'half_year' THEN CASE WHEN t.month <= 6 THEN date({year: t.year, month: 6, day: 30})
                                    ELSE date({year: t.year, month: 12, day: 31}) END
         WHEN 'quarterly' THEN date({year: t.year, month: ((t.month - 1) / 3 + 1) * 3, day: 1})
                               + duration({months: 1}) - duration({days: 1})
         WHEN 'annual'    THEN date({year: t.year, month: 12, day: 31})
         WHEN 'anniversary_year' THEN next_ann
       END AS period_end
  WITH me, c, kind, from_id, from_name, needs_activation, activated, needs, t, period_label,
       coalesce(c.use_by, period_end) AS d0
  WITH me, c, kind, from_id, from_name, needs_activation, activated, needs, t, period_label,
       CASE WHEN c.expires_on IS NOT NULL AND (d0 IS NULL OR c.expires_on < d0) THEN c.expires_on ELSE d0 END AS deadline
  OPTIONAL MATCH (me)-[:LOGGED]->(u:Usage)-[:OF]->(c)
  WHERE u.period = period_label
  WITH c, kind, from_id, from_name, needs_activation, activated, needs, t, period_label, deadline,
       sum(coalesce(u.used_amount, 0)) AS used, count(u) AS records
  WITH c, kind, from_id, from_name, needs_activation, activated, needs, period_label, deadline, used,
       c.amount - used AS remaining,
       CASE WHEN deadline IS NULL THEN null ELSE duration.inDays(t, deadline).days END AS days_left,
       CASE WHEN needs_activation AND NOT activated THEN 'not_activated'
            WHEN records = 0 THEN 'no_usage_logged'
            WHEN used = 0 THEN 'unused'
            WHEN used < c.amount THEN 'partly_used'
            ELSE 'used' END AS status
  WHERE status = 'not_activated'
     OR (status IN ['unused', 'partly_used', 'no_usage_logged'] AND days_left >= 0 AND days_left <= $days)
  RETURN kind, c.id AS id, c.name AS name, from_id, from_name, c.period AS period, period_label,
         c.amount AS amount, used, remaining, deadline, days_left, status,
         [$person, from_id, c.id] AS route, needs
  UNION ALL
  // Included services that need activation and are not activated yet (deadline = activate_by).
  MATCH (me:Person {id: $person})-[:HAS]->(pr:Product)-[i:INCLUDES]->(s:Service)
  WHERE i.needs_activation = true AND i.choice_group IS NULL AND NOT EXISTS { (me)-[:ACTIVATED]->(s) }
  RETURN 'Service' AS kind, s.id AS id, s.name AS name, pr.id AS from_id, pr.name AS from_name, null AS period,
         null AS period_label, i.value_annual AS amount, 0 AS used, i.value_annual AS remaining,
         i.activate_by AS deadline,
         CASE WHEN i.activate_by IS NULL THEN null ELSE duration.inDays(date($today), i.activate_by).days END AS days_left,
         'not_activated' AS status, [$person, pr.id, s.id] AS route, [] AS needs
}
RETURN kind, id, name, from_id, from_name, period, period_label, amount, used, remaining, deadline, days_left, status, route,
       needs
ORDER BY days_left, id
LIMIT 100
