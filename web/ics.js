/* Doubletake "Add to calendar": an iCalendar file (RFC 5545) of every deadline the API returns, made in the browser
   (so it works on the static copy too). Loaded by index.html before app.js; tests/test_calendar.py runs it in Node.
   Each event is all-day and names the path that proves it and the source of its amount. Informational. */
'use strict';

/* deadlineEvents(data): calendar events from API responses.
   data = { person: {id, name}, nodes: /api/nodes .nodes, addOns: /api/nodes .paid_add_ons,
            soon: /api/expiring?days=30, later: /api/expiring?days=120, renewals: /api/renewals .items,
            trip: /api/plan_event (or null) }
   -> [{uid, start: 'YYYY-MM-DD', end?: 'YYYY-MM-DD' (inclusive), summary, description}] */
function deadlineEvents(data) {
  const N = data.nodes || {}, ADD = data.addOns || {};
  const SYN = /\s*\((?:synthetic[^)]*|demo persona)\)\s*$/i;
  const name = (id) => String((N[id] && N[id].name) || id).replace(SYN, '');
  const who = data.person || { id: 'me', name: 'You' };
  const whoName = String(who.name || who.id).replace(SYN, '');
  const money = (v) => '$' + Number(v).toLocaleString('en-US', { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 });
  const path = (route) => [whoName, ...route.slice(1).map(name)].join(' → ');
  function sources(ids) {
    const out = new Map();
    for (const id of ids) {
      const n = N[id] || {}, a = ADD[id];
      const src = a && a.source_url ? { url: a.source_url, as_of: a.as_of } : n.source_url ? { url: n.source_url, as_of: n.as_of } : null;
      if (src && !out.has(src.url)) out.set(src.url, `${src.url}${src.as_of ? ` (as of ${src.as_of})` : ''}`);
      else if (!src && n.synthetic && n.label === 'Provider') out.set(id, `${name(id)} (synthetic)`);
    }
    return [...out.values()];
  }
  const tail = `From Doubletake: ${whoName}'s graph (graph.rl). Informational, not financial advice.`;
  const describe = (lines, ids) => {
    const src = sources(ids);
    return [...lines, src.length ? `Source: ${src.join('; ')}` : 'Source: your own entry', tail].join('\n');
  };
  const uid = (kind, id, d) => `${kind}-${who.id}-${id}-${d}@perkgraph`;
  const events = [];

  // Lapses (the next 30 days) and resets (later, up to 120 days): credits and stipends with money left.
  const counted = (e) => ((e && e.items) || []).filter((i) => i.deadline && i.status !== 'no_usage_logged');
  const soonKeys = new Set(counted(data.soon).map((i) => i.id + i.deadline));
  const seen = new Set();
  for (const i of [...counted(data.soon), ...counted(data.later)]) {
    if (seen.has(i.id + i.deadline)) continue;
    seen.add(i.id + i.deadline);
    const lapse = soonKeys.has(i.id + i.deadline);
    const summary = lapse
      ? `${money(i.remaining)} of ${name(i.id)} lapses${i.status === 'not_activated' ? ' (activate it first)' : ''}`
      : `${name(i.id)} resets: ${money(i.remaining)} left of ${money(i.amount)}`;
    events.push({ uid: uid(lapse ? 'lapse' : 'reset', i.id, i.deadline), start: i.deadline, summary,
      description: describe([`${money(i.used)} used of ${money(i.amount)} from ${name(i.from_id)}; ${money(i.remaining)} left.`,
        `Path: ${path(i.route)}`], [i.id, i.from_id]) });
  }
  // Renewals
  for (const r of data.renewals || []) {
    events.push({ uid: uid('renewal', r.id, r.renews_on), start: r.renews_on,
      summary: `${name(r.id)} renews${r.annual_fee ? ` (${money(r.annual_fee)}/yr)` : ''}`,
      description: describe([`Path: ${path(r.route)}`], [r.id]) });
  }
  // The trip (life event): start to end, with every perk from the graph that applies.
  const t = data.trip;
  if (t && t.start) {
    const ev = N[t.event] || {};
    const label = ev.place ? `${String(ev.place).split(',').pop().trim()} ${ev.kind === 'trip' ? 'trip' : ev.kind || ''}`.trim() : name(t.event);
    const pay = [...new Set(Object.values(t.pay_with || {}).filter(Boolean))];   // null: no card covers it
    events.push({ uid: uid('event', t.event, t.start), start: t.start, end: ev.end || t.start, summary: label,
      description: describe([
        `${(t.checklist || []).length} perks from the graph apply${pay.length ? `; pay with ${pay.map((p) => p.replace(SYN, '')).join(' or ')}` : ''}.`,
        `Path: ${whoName} → ${label}`,
        ...(t.checklist || []).map((c) => `· ${path(c.route.slice(0, 3))}`)],
      (t.checklist || []).flatMap((c) => [c.from_id, c.id])) });
  }
  return events.sort((a, b) => a.start.localeCompare(b.start) || a.uid.localeCompare(b.uid));
}

/* toICS(events, {now, calName}): the .ics text. CRLF line ends, lines folded at 75 octets, TEXT escaped, one UID and
   DTSTAMP (UTC) per event, all-day dates (DTEND is the day after the last day, as RFC 5545 says). */
function toICS(events, { now = new Date(), calName = 'Doubletake deadlines' } = {}) {
  const esc = (s) => String(s).replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n');
  const ymd = (iso) => String(iso).slice(0, 10).replace(/-/g, '');
  const nextDay = (iso) => new Date(Date.parse(String(iso).slice(0, 10) + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
  const stamp = now.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');   // 20261207T031500Z
  const enc = new TextEncoder();
  function fold(line) {                                     // 75 octets a line, never inside a UTF-8 character
    const out = [];
    let cur = '', bytes = 0, limit = 75;
    for (const ch of line) {
      const b = enc.encode(ch).length;
      if (bytes + b > limit) { out.push(cur); cur = ''; bytes = 0; limit = 74; }   // continuation lines start with a space
      cur += ch; bytes += b;
    }
    out.push(cur);
    return out.join('\r\n ');
  }
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Doubletake//Deadlines//EN', 'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH', `X-WR-CALNAME:${esc(calName)}`];
  for (const e of events) {
    lines.push('BEGIN:VEVENT', `UID:${e.uid}`, `DTSTAMP:${stamp}`, `DTSTART;VALUE=DATE:${ymd(e.start)}`,
      `DTEND;VALUE=DATE:${ymd(nextDay(e.end || e.start))}`, `SUMMARY:${esc(e.summary)}`,
      `DESCRIPTION:${esc(e.description)}`, 'TRANSP:TRANSPARENT', 'END:VEVENT');
  }
  lines.push('END:VCALENDAR');
  return lines.map(fold).join('\r\n') + '\r\n';
}

if (typeof module === 'object' && module.exports) module.exports = { deadlineEvents, toICS };
