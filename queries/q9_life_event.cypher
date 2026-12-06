// Q9 Life event checklist: every perk, credit and protection I have that applies to $event, reached from the event's
// categories in <= 3 hops (Category <- Service/Credit/Protection/Stipend <- Product/Bundle/Employer <- me; a credit may
// reach the category through a Service it applies to). Params: $person, $event, $today
// Credits are evaluated twice with the Q2 deadline rule: as of $today ('now': what is left before it resets) and as of
// the event start ('at_event': what the period covering the trip offers). server/core.py plan_event() turns the rows
// into: use-before-reset, activate first, which card to pay with (per category), and categories nothing covers.
CALL () {
  MATCH (me:Person {id: $person})-[:PLANS]->(e:LifeEvent {id: $event})-[:IN_CATEGORY]->(cat:Category)
  RETURN 'Category' AS kind, cat.id AS id, cat.name AS name, cat.id AS category, null AS from_id, null AS from_name,
         null AS from_kind, null AS amount, null AS now, null AS at_event, null AS needs_activation, null AS activated,
         null AS requires, e.start AS event_start, [e.id, cat.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:PLANS]->(e:LifeEvent {id: $event})-[:IN_CATEGORY]->(cat:Category)
  MATCH p = (me)-[:HAS|INCLUDES|PAYS_FOR|CONTAINS|WORKS_AT|PROVIDES|SUPERSET_OF*1..4]->(s:Service)
  WHERE type(relationships(p)[0]) IN ['HAS', 'PAYS_FOR', 'WORKS_AT']
    AND all(r IN relationships(p) WHERE r.choice_group IS NULL
        OR EXISTS { MATCH (me)-[c:CHOSE]->(x:Service) WHERE c.choice_group = r.choice_group AND x = endNode(r) })
    AND EXISTS { (s)-[:IN_CATEGORY]->(cat) }
  WITH me, e, cat, s, p, [r IN relationships(p) WHERE type(r) = 'INCLUDES'][0] AS inc
  RETURN 'Service' AS kind, s.id AS id, s.name AS name, cat.id AS category, nodes(p)[1].id AS from_id,
         nodes(p)[1].name AS from_name, nodes(p)[1].kind AS from_kind,
         coalesce(inc.value_annual, s.retail_annual, s.retail_monthly * 12) AS amount, null AS now, null AS at_event,
         coalesce(inc.needs_activation, false) AS needs_activation, EXISTS { (me)-[:ACTIVATED]->(s) } AS activated,
         null AS requires, e.start AS event_start, [n IN nodes(p) | n.id] + [cat.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:PLANS]->(e:LifeEvent {id: $event})-[:IN_CATEGORY]->(cat:Category)
  MATCH (me)-[h:HAS]->(pr:Product)-[i:INCLUDES]->(c:Credit)
  WHERE EXISTS { (c)-[:APPLIES_TO]->(cat) } OR EXISTS { (c)-[:APPLIES_TO]->(:Service)-[:IN_CATEGORY]->(cat) }
  UNWIND [{k: 'now', d: date($today)}, {k: 'event', d: e.start}] AS a
  WITH me, e, cat, h, pr, i, c, a.k AS anchor, a.d AS t,
       CASE WHEN h.renews_on IS NULL THEN null
            ELSE date({year: a.d.year, month: h.renews_on.month, day: h.renews_on.day}) END AS ann
  WITH me, e, cat, pr, i, c, anchor, t, CASE WHEN ann > t THEN ann ELSE ann + duration({years: 1}) END AS next_ann
  WITH me, e, cat, pr, i, c, anchor, t,
       CASE c.period
         WHEN 'monthly'   THEN toString(t.year) + '-' + right('0' + toString(t.month), 2)
         WHEN 'half_year' THEN toString(t.year) + CASE WHEN t.month <= 6 THEN '-H1' ELSE '-H2' END
         WHEN 'quarterly' THEN toString(t.year) + '-Q' + toString((t.month - 1) / 3 + 1)
         WHEN 'annual'    THEN toString(t.year)
         WHEN 'anniversary_year' THEN toString(next_ann - duration({years: 1})) + '..' + toString(next_ann)
       END AS label,
       CASE c.period
         WHEN 'monthly'   THEN date({year: t.year, month: t.month, day: 1}) + duration({months: 1}) - duration({days: 1})
         WHEN 'half_year' THEN CASE WHEN t.month <= 6 THEN date({year: t.year, month: 6, day: 30})
                                    ELSE date({year: t.year, month: 12, day: 31}) END
         WHEN 'quarterly' THEN date({year: t.year, month: ((t.month - 1) / 3 + 1) * 3, day: 1})
                               + duration({months: 1}) - duration({days: 1})
         WHEN 'annual'    THEN date({year: t.year, month: 12, day: 31})
         WHEN 'anniversary_year' THEN next_ann
       END AS pend
  WITH me, e, cat, pr, i, c, anchor, t, label,
       CASE WHEN c.expires_on IS NOT NULL AND (pend IS NULL OR c.expires_on < pend) THEN c.expires_on ELSE pend END
         AS deadline
  OPTIONAL MATCH (u:Usage)-[:OF]->(c)
  WHERE u.period = label AND u.id STARTS WITH 'usage:' + $person + ':'
  WITH me, e, cat, pr, i, c, anchor, t, label, deadline, sum(coalesce(u.used_amount, 0)) AS used
  WITH me, e, cat, pr, i, c,
       collect({anchor: anchor, period: label, deadline: deadline, used: used,
                remaining: CASE WHEN c.expires_on IS NOT NULL AND c.expires_on < t THEN 0 ELSE c.amount - used END})
         AS periods
  RETURN 'Credit' AS kind, c.id AS id, c.name AS name, cat.id AS category, pr.id AS from_id, pr.name AS from_name,
         pr.kind AS from_kind, c.amount AS amount,
         [x IN periods WHERE x.anchor = 'now'][0] AS now, [x IN periods WHERE x.anchor = 'event'][0] AS at_event,
         coalesce(i.needs_activation, c.needs_activation, false) AS needs_activation,
         EXISTS { (me)-[:ACTIVATED]->(c) } AS activated, null AS requires, e.start AS event_start,
         [me.id, pr.id, c.id, cat.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:PLANS]->(e:LifeEvent {id: $event})-[:IN_CATEGORY]->(cat:Category)
  MATCH (me)-[:HAS]->(pr:Product)-[:INCLUDES]->(x:Protection)-[:IN_CATEGORY]->(cat)
  OPTIONAL MATCH (x)-[req:REQUIRES]->(:Product)
  RETURN 'Protection' AS kind, x.id AS id, x.kind AS name, cat.id AS category, pr.id AS from_id, pr.name AS from_name,
         pr.kind AS from_kind, x.limit AS amount, null AS now, null AS at_event, false AS needs_activation,
         true AS activated, req.condition AS requires, e.start AS event_start, [me.id, pr.id, x.id, cat.id] AS route
  UNION ALL
  MATCH (me:Person {id: $person})-[:PLANS]->(e:LifeEvent {id: $event})-[:IN_CATEGORY]->(cat:Category)
  MATCH (me)-[:WORKS_AT]->(emp:Provider)-[:PROVIDES]->(st:Stipend)-[:APPLIES_TO]->(cat)
  RETURN 'Stipend' AS kind, st.id AS id, st.name AS name, cat.id AS category, emp.id AS from_id, emp.name AS from_name,
         emp.kind AS from_kind, st.amount AS amount, null AS now, null AS at_event, false AS needs_activation,
         true AS activated, null AS requires, e.start AS event_start, [me.id, emp.id, st.id, cat.id] AS route
}
RETURN kind, id, name, category, from_id, from_name, from_kind, amount, now, at_event, needs_activation, activated,
       requires, event_start, route
ORDER BY category, kind, id
LIMIT 200
