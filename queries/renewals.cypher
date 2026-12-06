// Renewals: products I hold that renew within $days of $today (HAS.renews_on, rolled forward to the next anniversary).
// Params: $person, $today, $days
MATCH (me:Person {id: $person})-[h:HAS]->(pr:Product)
WHERE h.renews_on IS NOT NULL
WITH me, h, pr, date($today) AS t,
     date({year: date($today).year, month: h.renews_on.month, day: h.renews_on.day}) AS ann
WITH me, h, pr, t, CASE WHEN h.renews_on >= t THEN h.renews_on WHEN ann >= t THEN ann
                        ELSE ann + duration({years: 1}) END AS next_renewal
WITH me, h, pr, next_renewal, duration.inDays(t, next_renewal).days AS days_left
WHERE days_left <= $days
RETURN pr.id AS id, pr.name AS name, next_renewal AS renews_on, days_left, h.billing AS billing,
       coalesce(pr.annual_fee, pr.monthly_price * 12) AS annual_fee, [me.id, pr.id] AS route
ORDER BY days_left, id
LIMIT 50
