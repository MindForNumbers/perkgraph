// A person's settings: goal, nudge_style and the first life event they plan (earliest start).
// Used by core.person_settings for the defaults of keep_or_cancel / best_setup, weekly_brief and plan_event.
// Params: $person
MATCH (p:Person {id: $person})
OPTIONAL MATCH (p)-[:PLANS]->(e:LifeEvent)
WITH p, e
ORDER BY e.start, e.id
RETURN p.id AS id, p.name AS name, p.goal AS goal, p.nudge_style AS nudge_style, collect(e.id)[0] AS first_event
LIMIT 1
