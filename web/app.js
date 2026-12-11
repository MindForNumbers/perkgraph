/* Doubletake page: plain JS, no build step. Every figure, path, date and source comes from the Doubletake API
   (/api/<name>, server/api.py REGISTRY). Informational, not financial advice. */
'use strict';

// ---------------------------------------------------------------------------------------------------------------------
// DOM helpers: text is always set as text, never parsed as HTML.
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  for (const k of kids.flat(Infinity)) if (k != null && k !== false) e.append(k instanceof Node ? k : String(k));
  return e;
}
const $ = (sel) => document.querySelector(sel);

// ---------------------------------------------------------------------------------------------------------------------
// Formatting
function money(v, { round = false } = {}) {
  if (v == null || isNaN(v)) return '—';
  const n = Math.abs(Number(v));
  const cents = !round && Math.round(n * 100) % 100 !== 0;
  return (v < 0 ? '−' : '') + '$' + n.toLocaleString('en-US', { minimumFractionDigits: cents ? 2 : 0, maximumFractionDigits: cents ? 2 : 0 });
}
const signed = (v) => (v > 0 ? '+' : '') + money(v);
function day(iso, { year = false } = {}) {
  if (!iso) return '';
  const d = new Date(String(iso).slice(0, 10) + 'T00:00:00Z');
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(year ? { year: 'numeric' } : {}), timeZone: 'UTC' });
}
const daysBetween = (a, b) => Math.round((Date.parse(b + 'T00:00:00Z') - Date.parse(a + 'T00:00:00Z')) / 86400000);
const PERIOD_WORD = { monthly: 'month', quarterly: 'quarter', half_year: 'half-year', annual: 'year',
  anniversary_year: 'card year', every_4_years: '4 years', per_booking: 'booking', once: 'one-time' };
const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + 's'}`;
const cap = (s) => s ? s[0].toUpperCase() + s.slice(1) : s;
function listText(xs) {
  if (xs.length <= 1) return xs.join('');
  return xs.slice(0, -1).join(', ') + ' and ' + xs[xs.length - 1];
}
function host(url) {
  try { return new URL(url).hostname.replace(/^(www|espanol|en)\./, ''); } catch { return url; }
}

// ---------------------------------------------------------------------------------------------------------------------
// API. One fetch per name+params per screen render; `nodes` turns route ids into names, sources and dates.
/* The person whose graph the page shows. Default: your own setup ('you', Build your setup) when there is one, else
   the graph's is_me person (Alex). Pick another with the sidebar switcher or ?person=<id> in the URL; the choice is
   kept for the browser session (sessionStorage, in try/catch). Every API call except the page adapters below carries
   ?person=<id> unless the person is the server's default (API_DEFAULT, is_me), so the default person's calls (and
   exported files) are exactly what they were before personas. */
const PERSON_KEY = 'perkgraph.person';
const NO_PERSON = new Set(['people', 'query_text', 'sample_guide', 'setup_catalog', 'whatif_examples']);
let PEOPLE = [], DEFAULT_PERSON = 'alex', API_DEFAULT = 'alex', PERSON = 'alex', personHere = null;
const YOU = 'you';                            // Build your setup's person (live only; never exported)
const isYou = () => PERSON === YOU;
function savedPerson() {
  try { return personHere || sessionStorage.getItem(PERSON_KEY); } catch { return personHere; }
}
function savePerson(id) {
  personHere = id;
  try { sessionStorage.setItem(PERSON_KEY, id); } catch { /* remembered for this page load only */ }
}
async function loadPeople() {
  if (PEOPLE.length) return;
  // make export marks dist/index.html with <meta name="perkgraph-static">: skip the API (the /api fallback stays)
  if (!STATIC && document.querySelector('meta[name="perkgraph-static"]')) goStatic();
  PEOPLE = (await api('people')).people;
  API_DEFAULT = (PEOPLE.find((p) => p.is_me) || PEOPLE[0] || { id: 'alex' }).id;
  DEFAULT_PERSON = PEOPLE.some((p) => p.id === YOU) ? YOU : API_DEFAULT;
  const ids = PEOPLE.map((p) => p.id);
  const fromUrl = new URLSearchParams(location.search).get('person');
  PERSON = [fromUrl, savedPerson()].find((x) => x && ids.includes(x)) || DEFAULT_PERSON;
}
function setPerson(id, { force = false } = {}) {
  if (!force && (id === PERSON || !PEOPLE.some((p) => p.id === id))) return;
  PERSON = id; savePerson(id);
  const u = new URL(location.href);
  if (id === DEFAULT_PERSON) u.searchParams.delete('person'); else u.searchParams.set('person', id);
  history.replaceState(null, '', u);
  render();
}
let STATIC = false;
let best_goal = 'save_most';                  // goal of the best setup the Summary moves come from                          // true when served without the API (make export, step 9)
const cache = new Map();
function apiKey(name, params) {
  const p = Object.entries(params || {}).filter(([, v]) => v != null);
  return name + (p.length ? '__' + p.map(([k, v]) => `${k}-${v}`).join('_') : '');
}
/* Live: GET api/<name>. Static (make export, e.g. GitHub Pages): when the API isn't there, read data/<key>.json, the
   same responses written by scripts/export_web.py. Relative URLs, so both work under any base path. */
function isMissingApi(r) {
  return r.status === 404 || !(r.headers.get('Content-Type') || '').includes('application/json');
}
async function fromStatic(key) {
  const r = await fetch(`data/${key}.json`);
  if (!r.ok) throw new Error(`no API and no exported data/${key}.json (run make serve, or make export)`);
  return r.json();
}
async function fetchApi(name, params, key) {
  if (STATIC) return fromStatic(key);
  const qs = new URLSearchParams(Object.entries(params || {}).filter(([, v]) => v != null)).toString();
  let r;
  try { r = await fetch(`api/${name}${qs ? '?' + qs : ''}`, { headers: { Accept: 'application/json' } }); }
  catch { r = null; }                                     // network error: no server
  if (!r || isMissingApi(r)) { goStatic(); return fromStatic(key); }
  const body = await r.json();
  if (!r.ok) throw new Error(body.error || r.statusText);
  return body;
}
function goStatic() {
  if (STATIC) return;
  STATIC = true;
  document.body.classList.add('static');
  fetch('data/meta.json').then((r) => r.json()).then((m) => {
    $('#static-note').textContent = `Static copy for the demo date ${day(m.today, { year: true })}: every figure was read from graph.rl through the Doubletake API. Saving is off; run make serve for the live app.`;
  }).catch(() => {});
}
async function api(name, params) {
  if (!NO_PERSON.has(name) && PERSON !== API_DEFAULT) params = { ...params, person: PERSON };   // person last
  const key = apiKey(name, params);
  if (!cache.has(key)) cache.set(key, fetchApi(name, params, key).catch((e) => { cache.delete(key); throw e; }));
  return cache.get(key);
}
async function post(name, body) {
  if (STATIC) {
    if (name === 'propose_perks') return fromStatic(body.items.some((i) => i.id) ? 'propose_perks__sample_linked' : 'propose_perks__sample');
    throw new Error('this static copy cannot save: run make serve for the live app');
  }
  const r = await fetch(`api/${name}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const out = await r.json();
  if (!r.ok) throw new Error(out.error || r.statusText);
  return out;
}

let N = {};                                   // id -> node properties (from /api/nodes)
let ADD = {};                                 // target id -> the ADD_ON edge of an add-on you pay for through a product
let NAMES = [];                               // [full name, display name] for names with a trailing parenthetical
async function loadNodes() {
  const r = await api('nodes'); N = r.nodes; ADD = r.paid_add_ons || {};
  NAMES = Object.values(N).map((n) => [fullName(n.id), shortName(n.name)]).filter(([f, d]) => f && f !== d)
    .sort((a, b) => b[0].length - a[0].length);
}
const node = (id) => N[id] || { id, name: id };
/* Names: titles, route chips and sentences drop a trailing parenthetical ("Peacock Premium", not "Peacock Premium
   (With Ads)"); source lines and Ember's "path behind this" keep the full name (minus our own "(synthetic ...)" tags). */
const SYNTHETIC_TAG = /\s*\((?:synthetic[^)]*|demo persona)\)\s*$/i;
const shortName = (name) => String(name || '').replace(SYNTHETIC_TAG, '').replace(/\s*\([^()]*\)\s*$/, '');
/* "Alex's graph", but "your graph" for your own setup (whose name may be just "You"). */
const whose = (name) => (isYou() ? 'your' : `${shortName(name)}'s`);
const nm = (id) => shortName(node(id).name || id);
const fullName = (id) => String(node(id).name || id).replace(SYNTHETIC_TAG, '');
/* A sentence written by core (a reason, a "why") names things in full: show them by their display names. */
const plain = (text) => NAMES.reduce((t, [f, d]) => t.split(f).join(d), String(text ?? ''));
/* Ember's path list: a display name (or a list of them) back to the full names. */
function fullText(x) {
  return String(x).split(/(, | and )/).map((part) => {
    const hits = NAMES.filter(([, d]) => d === part);
    return hits.length === 1 ? hits[0][0] : part;
  }).join('');
}
const me = () => (N[PERSON] && N[PERSON].label === 'Person' ? N[PERSON] : { id: PERSON, name: PERSON });

const THIRD_PARTY = ' (third-party source)';   // data marks third_party: true where the page isn't the provider's own
/* Source line for the nodes on a route: each distinct source_url with its as_of; synthetic nodes without a URL say so.
   Something you pay for as an add-on through a product (Apple One via Verizon) is priced by that ADD_ON edge, so it
   cites the add-on's source_url/as_of instead of its own page. */
function sources(ids) {
  const seen = new Map(), notes = new Set();
  for (const id of ids) {
    const n = node(id), a = ADD[id];
    if (a && a.source_url) {
      if (!seen.has(a.source_url)) seen.set(a.source_url, { url: a.source_url, as_of: a.as_of, name: `${fullName(id)} add-on via ${fullName(a.product)}` });
    } else if (n.source_url) {
      if (!seen.has(n.source_url)) seen.set(n.source_url, { url: n.source_url, as_of: n.as_of, name: fullName(id), third_party: !!n.third_party });
    } else if (n.synthetic && n.label === 'Provider') notes.add(`${nm(id)} plan (synthetic)`);
    else if (String(n.source || '').startsWith('data/personas/') && n.label !== 'Person' && n.label !== 'LifeEvent') notes.add('your own entry (demo persona)');
    else if (n.source === 'user' && n.label !== 'Person') notes.add('your own entry');
  }
  return { links: [...seen.values()], notes: [...notes] };
}
function sourceLine(ids, { prefix = 'Source: ', extra } = {}) {
  const { links, notes } = sources(ids);
  const parts = [];
  for (const l of links) {
    parts.push(h('a', { href: l.url, rel: 'noopener', target: '_blank' }, host(l.url)));
    if (l.third_party) parts.push(THIRD_PARTY);
    parts.push(` (${l.name}${l.as_of ? ', as of ' + day(l.as_of, { year: true }) : ''})`, ' · ');
  }
  for (const t of notes) parts.push(t, ' · ');
  if (extra) parts.push(extra, ' · ');
  parts.pop();
  return parts.length ? h('p', { class: 'fine src' }, prefix, parts) : null;
}
function asOfSpan(dates) {                     // "Oct 27 – Dec 8, 2026"; the first year only when the years differ
  const ds = [...new Set(dates.filter(Boolean).map((d) => String(d).slice(0, 10)))].sort();
  if (!ds.length) return '';
  const a = ds[0], b = ds[ds.length - 1];
  if (a === b) return day(a, { year: true });
  return `${day(a, { year: a.slice(0, 4) !== b.slice(0, 4) })} – ${day(b, { year: true })}`;
}
/* The one price-date phrase (Full plan lede, sidebar): every as_of in the graph, earliest to latest. */
function pricesRead() {
  const span = asOfSpan([...Object.values(N).map((n) => n.as_of), ...Object.values(ADD).map((a) => a.as_of)]);
  return span ? `Prices read ${span}` : '';
}

// ---------------------------------------------------------------------------------------------------------------------
// Routes. A route is {kind, label?, via: [names], target?, ids: [node ids]} built from an API route (list of ids).
// kind: keep | paid | cut | due | new | plain. Step 2 draws them as a graph; for now, a text path.
function routeOf(ids, kind, label, opts = {}) {
  const inner = ids.slice(1, opts.keepLast ? ids.length : -1);
  if (opts.insertBefore) inner.splice(Math.max(0, inner.length - 1), 0, opts.insertBefore);
  return { kind, label, via: inner.map(nm), target: opts.target, ids: [...ids, ...(opts.insertBefore ? [opts.insertBefore] : [])] };
}
/* renderRoute(routes, target, {compact, from}): docs/design/Route.dc.html. `from` (the person) on the left, each route
   branching through its `via` chips and joining at `target` on the right. Lines: keep = green solid, paid = brick solid,
   cut = brick dashed, due = amber, new = coral dashed (Ember's proposal), plain = gray. Screen readers get a text list. */
const ROUTE_LINE = {
  keep: { stroke: '#17704A', width: 3 }, paid: { stroke: '#A12D1E', width: 3 }, cut: { stroke: '#A12D1E', width: 2.5, dash: '7 6' },
  due: { stroke: '#B87A1A', width: 3 }, new: { stroke: '#EA5A2E', width: 3, dash: '7 6' }, plain: { stroke: '#B8AFA4', width: 2 },
};
const SVGNS = 'http://www.w3.org/2000/svg';
function svg(tag, attrs) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, String(v));
  return e;
}
function renderRoute(routes, target, { compact = false, from } = {}) {
  from = from || shortName(me().name);
  routes = routes && routes.length ? routes : [{ kind: 'plain', via: [] }];
  const rowH = compact ? 48 : 80, n = routes.length, H = 16 + n * rowH, yc = H / 2, X0 = 3, XT = 97, B0 = 16, B1 = 84;
  const colsFor = (k) => k <= 1 ? [47] : k === 2 ? [33, 61] : Array.from({ length: k }, (_, j) => 26 + j * (42 / (k - 1)));
  // wide enough that chips in one column never collide: rough text width per column
  const m = Math.max(0, ...routes.map((r) => r.via.length));
  const colChars = Array.from({ length: Math.max(m, 1) }, (_, j) => Math.max(0, ...routes.map((r) => (r.via[j] || '').length)));
  const minW = Math.max(440, Math.round((from.length + (target || '').length + colChars.reduce((a, b) => a + b, 0)) * (compact ? 7 : 7.6) + 60 + 40 * m));
  const seg = (a, b) => a[1] === b[1] ? ` L ${b[0] * 10} ${b[1]}`
    : ` C ${(a[0] + b[0]) * 5} ${a[1]}, ${(a[0] + b[0]) * 5} ${b[1]}, ${b[0] * 10} ${b[1]}`;
  const lines = svg('svg', { viewBox: `0 0 1000 ${H}`, preserveAspectRatio: 'none', class: 'route-lines', 'aria-hidden': 'true', focusable: 'false' });
  const chips = [], tags = [], sr = [];
  const order = (r) => r.kind === 'keep' || r.kind === 'new' ? 1 : 0;
  routes.map((r, i) => ({ r, i })).sort((a, b) => order(a.r) - order(b.r)).forEach(({ r, i }) => {
    const k = ROUTE_LINE[r.kind] ? r.kind : 'plain', st = ROUTE_LINE[k];
    const yi = n === 1 ? yc : 8 + i * rowH + (compact ? rowH / 2 : 48);
    const xs = colsFor(r.via.length);
    // Every route bends over the same x-span (start → its row by B0, its row → the target from B1) and runs level
    // through its chips in between: curves nest by distance from the middle, so no two cross and none turns back.
    const pts = [[X0, yc], [B0, yi], ...r.via.map((v, j) => [xs[j], yi]), [B1, yi], [XT, yc]];
    let d = `M ${pts[0][0] * 10} ${pts[0][1]}`;
    for (let j = 1; j < pts.length; j++) d += seg(pts[j - 1], pts[j]);
    lines.append(svg('path', { d, fill: 'none', stroke: st.stroke, 'stroke-width': st.width, 'stroke-dasharray': st.dash,
      'stroke-linecap': 'round', 'vector-effect': 'non-scaling-stroke' }));
    r.via.forEach((v, j) => chips.push(h('span', { class: `rchip rchip-${k}`, style: `left:${xs[j]}%;top:${yi}px` }, v)));
    if (!compact && r.label) tags.push(h('span', { class: `rtag rtag-${k}`, style: `left:${r.via.length ? xs[0] : 47}%;top:${yi - 30}px` }, r.label));
    sr[i] = [from, ...r.via, r.target || target].join(' → ') + (r.label ? `: ${r.label.toLowerCase()}` : '') + (ROUTE_WORD[k] ? ` (${ROUTE_WORD[k]})` : '');
  });
  const canvas = h('div', { class: 'route-canvas' + (compact ? ' compact' : ''), 'aria-hidden': 'true', style: `height:${H}px;min-width:${minW}px` },
    lines, tags, chips,
    h('span', { class: 'rchip rchip-from', style: `top:${yc}px` }, from),
    h('span', { class: 'rchip rchip-target', style: `top:${yc}px` }, target));
  // Narrow screens: the same routes as vertical trails (CSS shows one or the other)
  const trail = h('div', { class: 'route-trail', 'aria-hidden': 'true' }, routes.map((r) => {
    const k = ROUTE_LINE[r.kind] ? r.kind : 'plain';
    return h('div', { class: `trail trail-${k}` },
      r.label ? h('span', { class: `rtag-inline rtag-${k}` }, r.label) : null,
      h('div', { class: 'trail-nodes' }, [from, ...r.via, r.target || target].map((x, i, a) => {
        const chip = h('span', { class: 'tchip' + (i === a.length - 1 ? ' tchip-target' : '') }, x);
        return i ? h('span', { class: 'tstep' }, h('span', { class: 'tarrow' }, '→'), chip) : chip;   // an arrow wraps with its chip
      })));
  }));
  const el = h('div', { class: 'route' + (compact ? ' compact' : ''), 'data-min': minW },
    h('div', { class: 'route-scroll' }, canvas), trail,
    h('ul', { class: 'sr-only' }, sr.map((t) => h('li', null, t))));
  routeFit.observe(el);
  return el;
}
// Draw the graph where its chips fit; otherwise show the same routes as vertical trails.
const routeFit = new ResizeObserver((entries) => {
  for (const e of entries) e.target.classList.toggle('as-trail', e.contentRect.width < Number(e.target.dataset.min));
});
const ROUTE_WORD = { keep: 'keep', paid: 'paid', cut: 'would be cut', due: 'deadline', new: "proposed by Ember, not saved yet" };

// ---------------------------------------------------------------------------------------------------------------------
// Nav
const SCREENS = [                              // q: the one question each screen answers (its header and the tour map)
  { hash: '#/', key: 'home', label: 'Home', title: 'Home', q: 'What should I do first?' },
  { hash: '#/plan', key: 'summary', label: 'Full plan', title: 'Full plan', q: 'What should I do, and by when?' },
  { hash: '#/graph', key: 'graph', label: 'Your graph', title: 'Your graph', q: 'How does everything I have connect?' },
  { hash: '#/duplicates', key: 'duplicates', label: 'Paid twice', title: 'Paid twice', q: 'What am I paying for twice?' },
  { hash: '#/use-it', key: 'useit', label: 'Use it or lose it', title: 'Use it or lose it', q: 'What will I lose if I don\'t use it soon?' },
  { hash: '#/keep-or-cancel', key: 'keep', label: 'Keep or cancel', title: 'Keep or cancel', q: 'Is each thing worth what I pay for it?' },
  { hash: '#/cancel-ripple', key: 'ripple', label: 'Cancel ripple', title: 'Cancel ripple', q: 'What would I lose if I cancelled something?' },
  { hash: '#/trip', key: 'trip', label: 'Trip', title: 'Trip', q: 'What do I already have for this trip?' },
  { hash: '#/add-guide', key: 'intake', label: 'Add a benefits guide', title: 'Add a benefits guide', q: 'What would a new benefits guide add, or repeat?' },
  { hash: '#/setup', key: 'setup', label: 'Build your setup', title: 'Build your setup', q: 'What would Doubletake find in my own setup?' },
];
const badges = {};
function eventLabel(ev) {
  const place = ev && ev.place ? String(ev.place).split(',').pop().trim() : '';
  return place ? `${place} ${ev.kind === 'trip' ? 'trip' : (ev.kind || '').replace('_', ' ')}`.trim() : 'Trip';
}
function renderNav(active) {
  const list = $('#nav-list');
  list.replaceChildren(...SCREENS.filter((s) => !s.hidden).map((s) => h('li', null,
    h('a', { href: s.hash, 'aria-current': s.key === active ? 'page' : null },
      h('span', null, s.label), badges[s.key] ? h('span', { class: 'nav-badge' }, badges[s.key]) : null))));
}
async function loadNav() {
  const [dup, e30, ev] = await Promise.all([api('duplicates'), api('expiring', { days: 30 }), api('plan_event')]);
  badges.duplicates = dup.annual_waste_total ? money(dup.annual_waste_total, { round: true }) + '/yr' : '';
  badges.useit = e30.due_total ? money(e30.due_total, { round: true }) : '';     // the headline's Use number
  badges.trip = ev.start ? day(ev.start) : '';
  const trip = SCREENS.find((s) => s.key === 'trip');
  trip.label = trip.title = ev.start ? eventLabel(N[ev.event]) : 'Trip';
  trip.hidden = !ev.start;
  const who = me();
  $('#persona-name').textContent = shortName(who.name);
  $('#persona-initial').textContent = shortName(who.name).slice(0, 1);
  $('#persona-foot').textContent = isYou() ? 'This is your own setup: it stays in graph.rl on this computer.' : `${shortName(who.name)} is a synthetic demo persona.`;
  const sel = $('#person-select');
  sel.replaceChildren(...PEOPLE.map((p) => h('option', { value: p.id, selected: p.id === PERSON }, p.id === YOU ? `${shortName(p.name)} (your setup)` : shortName(p.name))));
  $('#persona-role').textContent = isYou() ? 'Your own setup · on this computer' : `${who.role ? who.role + ' · ' : ''}synthetic demo persona`;
  $('#persona-switch-label').textContent = PEOPLE.some((p) => p.id === YOU) ? 'Whose graph' : 'Demo person';
  sel.onchange = () => setPerson(sel.value);
  const read = pricesRead();
  $('#persona-note').textContent = `${read ? read + '. ' : ''}One private file: graph.rl. Informational, not financial advice.`;
}

// ---------------------------------------------------------------------------------------------------------------------
// Ember panel (docs/design/EmberPanel.dc.html). No model in the browser: each answer is written from the same API
// result the screen shows, with the path behind it and the tool that produced it. ask = {q, a: [text], tool,
// target, routes: [{kind, label, via, target?}], follow: [{label, ask}]}.
let emberTrigger = null;
let EMBER = null;                             // {llm, model} from /api/ember_status; {llm: false} on the static copy
async function loadEmberStatus() {
  if (EMBER) return;
  if (STATIC) { EMBER = { llm: false }; return; }
  try {
    const r = await fetch('api/ember_status', { headers: { Accept: 'application/json' } });
    EMBER = r.ok && !isMissingApi(r) ? await r.json() : { llm: false };
  } catch { EMBER = { llm: false }; }
}
/* The conversation a typed follow-up continues: the instant answer on screen (question, answer, path), as text. */
function emberHistory(ask, who) {
  const out = [];
  if (ask.q) out.push({ role: 'user', content: ask.q });
  const paths = (ask.routes || []).map((r) => `Path${r.label ? ' (' + r.label + ')' : ''}: ${[who, ...r.via, r.target || ask.target].map(fullText).join(' -> ')}`);
  const a = [...ask.a.filter(Boolean), ...paths, ask.tool ? `(from ${ask.tool} on graph.rl)` : ''].filter(Boolean).join('\n');
  if (a) out.push({ role: 'assistant', content: a });
  return out;
}
/* A model's answer as DOM nodes, never innerHTML. Only three things are read as markdown: blank-line paragraphs,
   **bold**, and lines starting with "- " (a bullet list). Everything else, links and headings included, stays text. */
function inlineBold(t) {
  const parts = String(t).split(/\*\*(?=\S)([^*]+?)\*\*/);   // odd parts were inside **…**
  return parts.map((x, i) => (i % 2 ? h('strong', null, x) : x)).filter((x) => x !== '');
}
function mdLite(text) {
  const out = [];
  for (const block of String(text ?? '').split(/\n\s*\n/)) {
    let lines = [], items = [];
    const flush = () => {
      if (lines.length) out.push(h('p', null, inlineBold(lines.join(' '))));
      if (items.length) out.push(h('ul', { class: 'md-list' }, items.map((x) => h('li', null, inlineBold(x)))));
      lines = []; items = [];
    };
    for (const raw of block.split('\n')) {
      const line = raw.trim();
      if (!line) continue;
      if (line.startsWith('- ')) { if (lines.length) flush(); items.push(line.slice(2).trim()); }
      else { if (items.length) flush(); lines.push(line); }
    }
    flush();
  }
  return out;
}
/* Sources under a chat answer: one entry per domain, labeled by the first thing cited there, with its date span;
   the first 4, then "and N more", which shows the rest. */
function chatSources(ids) {
  const { links, notes } = sources(ids);
  const byHost = new Map();
  for (const l of links) {
    const k = host(l.url), e = byHost.get(k) || byHost.set(k, { url: l.url, label: shortName(l.name), dates: [] }).get(k);
    e.dates.push(l.as_of);
    e.third_party = e.third_party || l.third_party;
  }
  const entry = ([k, e]) => [h('a', { href: e.url, rel: 'noopener', target: '_blank' }, k), e.third_party ? THIRD_PARTY : '',
    ` (${e.label}${asOfSpan(e.dates) ? ', ' + asOfSpan(e.dates) : ''})`];
  const all = [...[...byHost].map(entry), ...notes];
  if (!all.length) return null;
  const join = (xs) => xs.flatMap((x, i) => (i ? [' · ', x] : [x])).flat();      // nodes and strings, one level
  const line = h('p', { class: 'fine src' }, 'Sources: ', join(all.slice(0, 4)));
  if (all.length > 4) {
    const more = h('button', { type: 'button', class: 'more-btn' }, `and ${all.length - 4} more`);
    more.onclick = () => more.replaceWith(...join(['', ...all.slice(4)]));
    line.append(' ', more);
  }
  return line;
}
function emberChat(ask, who, input) {
  const history = emberHistory(ask, who);
  const thread = h('div', { class: 'stack-md ember-thread', 'aria-live': 'polite' });
  const send = h('button', { type: 'button', class: 'btn' }, 'Send');
  let busy = false;
  const scrollDown = () => { const sc = thread.closest('.ember-scroll'); if (sc) sc.scrollTop = sc.scrollHeight; };
  async function go() {
    if (busy) return;
    const text = (input.value.trim() || input.placeholder).slice(0, 2000);
    busy = true; send.disabled = true; input.value = '';
    const turn = { role: 'user', content: text };
    history.push(turn);
    const wait = h('div', { class: 'ember-say' }, h('span', { class: 'orb-xs', 'aria-hidden': 'true' }),
      h('div', { class: 'bubble-ember loading-bubble' }, h('p', null, 'Ember is checking your graph…')));
    thread.append(h('div', { class: 'you-say' }, text), wait);
    scrollDown();
    try {
      const out = await post('ember_chat', { person: PERSON, messages: history.slice(-10) });
      history.push({ role: 'assistant', content: out.answer });
      const names = [...new Set(out.tools_called.map((t) => t.name))];
      wait.replaceWith(h('div', { class: 'stack-xs' },
        h('div', { class: 'ember-say' }, h('span', { class: 'orb-xs', 'aria-hidden': 'true' }),
          h('div', { class: 'bubble-ember stack-sm md' }, mdLite(out.answer))),
        h('div', { class: 'indent stack-xs' },
          h('p', { class: 'mono fine' }, names.length ? `Called ${names.map((n) => n + '()').join(', ')} on graph.rl` : 'No tool called: nothing new read from graph.rl'),
          out.ids && out.ids.length ? chatSources(out.ids) : null)));
    } catch (e) {
      history.splice(history.indexOf(turn), 1);
      wait.replaceWith(h('div', { class: 'ember-say' }, h('span', { class: 'orb-xs', 'aria-hidden': 'true' }),
        h('div', { class: 'bubble-ember' }, h('p', null, e.message || "Ember couldn't reach the model."))));
    }
    busy = false; send.disabled = false; input.focus();
    scrollDown();
  }
  send.onclick = go;
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); go(); } });
  return { thread, send };
}
function askBtn(label, makeAsk) {
  return h('button', { type: 'button', class: 'ask', onclick: (ev) => openEmber(makeAsk(), ev.currentTarget) },
    h('span', { class: 'dot', 'aria-hidden': 'true' }), label);
}
function openEmber(ask, trigger) {
  if (trigger) emberTrigger = trigger;
  const slot = $('#ember-slot');
  const who = shortName(me().name);
  const input = h('input', { id: 'ember-ask', type: 'text', class: 'ember-input', placeholder: PERSON === 'alex' ? 'What if I cancel Walmart+ too?' : 'What should I cancel first?' });
  const copied = h('p', { class: 'fine', 'aria-live': 'polite' });
  const live = EMBER && EMBER.llm ? emberChat(ask, who, input) : null;
  slot.replaceChildren(h('aside', { class: 'ember', 'aria-labelledby': 'ember-title' },
    h('div', { class: 'ember-head' }, h('span', { class: 'orb-sm', 'aria-hidden': 'true' }),
      h('div', { class: 'ember-titles' }, h('h2', { id: 'ember-title', class: 'ember-name', tabindex: '-1' }, 'Ember, in Doubletake'), h('span', { class: 'fine' }, 'Answers only from your graph')),
      h('button', { type: 'button', class: 'icon-btn', 'aria-label': 'Close Ember', onclick: closeEmber }, '✕')),
    h('div', { class: 'ember-scroll' },
    ask.q ? h('div', { class: 'you-say' }, ask.q) : null,
    h('div', { class: 'ember-say' }, h('span', { class: 'orb-xs', 'aria-hidden': 'true' }),
      h('div', { class: 'bubble-ember stack-sm' }, ask.a.filter(Boolean).map((p) => h('p', null, p)))),
    ask.routes && ask.routes.length ? h('section', { class: 'ember-path', 'aria-labelledby': 'ember-path' },
      h('h3', { id: 'ember-path', class: 'label sm' }, 'The path behind this'),
      ask.routes.map((r) => {
        const k = ROUTE_LINE[r.kind] ? r.kind : 'plain';
        return h('div', { class: 'stack-xs' }, r.label ? h('span', { class: `rtag-inline rtag-${k}` }, r.label) : null,
          h('ol', { class: `path-list trail-${k}` }, [who, ...r.via, r.target || ask.target].map((x) => h('li', null, fullText(x)))));
      }),
      sourceLine(ask.ids || ask.routes.flatMap((r) => r.ids || [])),
      h('p', { class: 'mono fine' }, `Called ${ask.tool} on graph.rl`)) : null,
    ask.follow && ask.follow.length ? h('div', { class: 'stack-sm' }, h('span', { class: 'label sm' }, 'Ask next'),
      ask.follow.map((f) => h('button', { type: 'button', class: 'follow', onclick: () => openEmber(f.ask()) }, f.label))) : null,
    live ? live.thread : null),
    h('div', { class: 'ember-foot' },
      h('label', { for: 'ember-ask', class: 'strong-sm' }, 'Ask a follow-up'),
      live ? [
        h('p', { class: 'fine' }, `Ember answers with ${EMBER.model} (Anthropic), using only read-only tools on graph.rl. Your question and the tool results are sent to Anthropic.`),
        h('div', { class: 'ember-row' }, input, live.send),
      ] : [
        h('p', { class: 'fine' }, "This page doesn't call a model. Ask Ember in Claude Code (the Doubletake MCP server): it answers from the same tools on graph.rl."),
        h('div', { class: 'ember-row' }, input, h('button', { type: 'button', class: 'btn', onclick: async () => {
          const text = input.value.trim() || input.placeholder;
          try { await navigator.clipboard.writeText(text); copied.textContent = 'Copied. Paste it to Ember in Claude Code.'; }
          catch { copied.textContent = `Copy this into Claude Code: ${text}`; }
        } }, 'Copy for Claude Code')), copied,
        h('p', { class: 'fine' }, 'Run make serve with ANTHROPIC_API_KEY set to chat with Ember here.'),
      ],
      h('p', { class: 'fine' }, 'Ember reads your graph and never changes it without asking. Informational, not financial advice.'))));
  slot.hidden = false;
  document.body.classList.add('ember-open');
  $('#ember-title').focus();
}
function closeEmber() {
  const slot = $('#ember-slot');
  if (slot.hidden) return;
  slot.hidden = true; slot.replaceChildren();
  document.body.classList.remove('ember-open');
  if (emberTrigger && document.contains(emberTrigger)) emberTrigger.focus();
  emberTrigger = null;
}
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeEmber(); });

// ---------------------------------------------------------------------------------------------------------------------
// Shared bits
/* A screen's header: the eyebrow (screen name, maybe a date), then the question the screen answers, then its h1. */
function head(eyebrow, title, ...rest) {
  const s = SCREENS.find((x) => x.hash === hashPath());
  return h('header', { class: 'screen-head' }, h('div', { class: 'eyebrow' }, eyebrow),
    s && s.q ? h('p', { class: 'question' }, s.q) : null, title, ...rest);
}
/* A one-line "how to read this" on the first visit to a screen (Your graph, Cancel ripple); ✕ hides it for good
   (localStorage pg_hints_done, a JSON set; blocked storage means for this page load). */
const HINTS_KEY = 'pg_hints_done';
const hintsHere = {};
function hintSeen(key) {
  try { return hintsHere[key] || !!JSON.parse(localStorage.getItem(HINTS_KEY) || '{}')[key]; } catch { return !!hintsHere[key]; }
}
function firstHint(key, ...text) {
  if (hintSeen(key)) return null;
  const el = h('p', { class: 'hint', role: 'note' }, h('strong', null, 'How to read it: '), ...text,
    h('button', { type: 'button', class: 'hint-close', 'aria-label': 'Hide this tip', onclick: () => {
      hintsHere[key] = true;
      try { localStorage.setItem(HINTS_KEY, JSON.stringify({ ...JSON.parse(localStorage.getItem(HINTS_KEY) || '{}'), [key]: 1 })); } catch { /* this page load only */ }
      const h1 = $('#main h1'); el.remove(); if (h1) { h1.setAttribute('tabindex', '-1'); h1.focus(); }
    } }, '✕'));
  return el;
}
const big = (v, unit) => h('span', { class: 'big-num' }, v, unit ? h('span', { class: 'unit' }, unit) : null);

/* The paid route in a duplicate answer: an add-on billed through a product, or a direct subscription (PAYS_FOR with
   no via_product), named only when it isn't the service itself ("as a direct subscription at $155.88/yr"). */
function paidRouteText(g, { round = false } = {}) {
  const r = g.redundant, cost = `${money(r.annual_cost, { round })}/yr`;
  if (r.via_product) return `through ${nm(g.item)} at ${cost}, billed through ${nm(r.via_product)}${ADD[g.item] ? ` as a ${money(ADD[g.item].monthly_price)}/mo add-on` : ''}`;
  const isService = (N[g.item] || {}).label === 'Service' || g.services.some((d) => d.id === g.item);
  return `as a direct subscription${isService ? '' : ` to ${nm(g.item)}`} at ${cost}`;
}
/* best_setup's "why" for a route it keeps, as a clause: "it's the last remaining route to …" or "you use … and …". */
const keepWhy = (why) => (/^last remaining route/.test(why) ? `it's the ${plain(why)}` : plain(why));
/* "Keep Walmart+: it's the last remaining route to …" / "Keep AAA Plus. It's your only roadside coverage that pays; …" */
const keepLine = (name, why, tail = '') => (/^your only /.test(why) ? `Keep ${name}. It's ${plain(why)}${tail}.` : `Keep ${name}: ${keepWhy(why)}${tail}.`);

/* Group duplicates by the paid route you'd drop: one entry per redundant item. */
function dupGroups(dup) {
  const groups = new Map();
  for (const d of dup.paid) {
    for (const r of d.redundant) {
      const g = groups.get(r.item) || { item: r.item, item_name: r.item_name, waste: 0, services: [], keep: [], redundant: r };
      g.services.push(d);
      g.waste = Math.max(g.waste, r.overlap_cost);                 // a route's cost is counted once, however many overlaps
      g.keep.push(d.keep);
      groups.set(r.item, g);
    }
  }
  return [...groups.values()];
}
function dupRoutes(g, { cutLabel, keepLabel } = {}) {
  const target = g.services.map((d) => shortName(d.name)).join(', ');
  const keeps = [...new Map(g.keep.map((k) => [k.item, k])).values()];
  const r = g.redundant;
  const paidVia = r.route.length > 2 ? r.route.slice(1, -1) : [];
  if (r.via_product && !paidVia.includes(r.via_product)) paidVia.unshift(r.via_product);
  return {
    target,
    routes: [
      ...keeps.map((k) => ({ kind: 'keep', label: keepLabel ? keepLabel(k) : null, via: k.route.slice(1, -1).map(nm), ids: k.route })),
      { kind: cutLabel ? 'cut' : 'paid', label: cutLabel ? cutLabel(r) : null, via: paidVia.map(nm), ids: [...r.route, ...(r.via_product ? [r.via_product] : [])] },
    ],
  };
}

/* The headline's two numbers (summary), never summed. With nothing to save it is only "Use $495 by Dec 31": no green
   $0. Home ends each part with a full stop; Full plan joins them with a dot. */
/* summary.use_by with its year when it isn't the demo year: a perk you haven't activated can run for years. */
const useBy = (sum) => day(sum.use_by, { year: !!sum.today && String(sum.use_by).slice(0, 4) !== String(sum.today).slice(0, 4) });
function headlineParts(sum, { home = false } = {}) {
  const save = sum.save_per_year > 0 || !sum.use_amount
    ? ['Save ', h('span', { class: 'save' }, money(sum.save_per_year, { round: true }) + '/yr'), home ? '.' : ''] : null;
  const use = sum.use_amount
    ? [save ? (home ? ' Use ' : ' · Use ') : 'Use ', h('span', { class: 'due' }, money(sum.use_amount, { round: true })),
       ` by ${useBy(sum)}${home ? '.' : ''}`] : null;
  return [save, use];
}
/* How the "Save" number splits (summary.save_breakdown, from best_setup's drops): "$648 = $360 you pay twice + $300
   for things you barely use (…) − $12 to keep iCloud+ 50GB on its own." Links (Home only) go to Paid twice and
   Keep or cancel. Rounded parts are shown only when they add up to the rounded total; otherwise to the cent. */
function saveSplit(sum, { links = false, tag = 'p' } = {}) {
  const b = sum.save_breakdown;
  if (!b || !(sum.save_per_year > 0)) return null;
  const t = b.totals;
  const r = (v) => Math.round(v);
  const round = r(t.paid_twice) + r(t.barely_used) - r(t.replacements) === r(sum.save_per_year);
  const m = (v) => money(v, { round });
  const link = (href, text) => (links ? h('a', { href }, text) : text);
  const names = (xs) => listText(xs.map((x) => shortName(x.name)));
  const parts = [                                                // each part: [link, plain tail]
    t.paid_twice ? [link('#/duplicates', `${m(t.paid_twice)} you pay twice`), ''] : null,
    t.barely_used ? [link('#/keep-or-cancel', `${m(t.barely_used)} for things you barely use`), ` (${names(b.barely_used)})`] : null,
  ].filter(Boolean);
  if (parts.length === 1 && !t.replacements) {                    // one part: say what it is, not "$156 = $156"
    return h(tag, { class: 'split' }, `All ${m(sum.save_per_year)} is `, t.paid_twice
      ? [link('#/duplicates', 'something you pay for twice'), ` (${names(b.paid_twice)}).`]
      : [link('#/keep-or-cancel', 'things you barely use'), ` (${names(b.barely_used)}).`]);
  }
  const kids = [`${m(sum.save_per_year)} = `];
  parts.forEach((x, k) => kids.push(k ? ' + ' : '', ...x));
  if (t.replacements) kids.push(` − ${m(t.replacements)} to keep ${listText(b.replacements.map((x) => shortName(x.service)))} on its own`);
  kids.push('.');
  return h(tag, { class: 'split' }, kids);
}
/* Home's idea with nothing paid twice: a card credit that pays for something the person already pays for
   (summary.credits_toward_what_you_pay, at-stake first): Taylor → Amex Platinum → Uber One credit → Uber One, next to
   Taylor → Uber One (paid directly). */
function creditIdea(sum) {
  const c = (sum.credits_toward_what_you_pay || []).find((x) => x.at_stake && x.pays_for_ids.length);
  if (!c) return null;
  const target = c.pays_for_ids.map(nm).join(', ');
  const name = shortName(me().name);
  const state = c.status_now === 'not_activated' ? (c.needs_activation ? "isn't enrolled yet" : "hasn't been used yet") : `has ${money(c.remaining)} left`;
  const routes = [
    { kind: 'due', label: `${c.status_now === 'not_activated' ? 'NOT ENROLLED · ' : ''}${money(c.per_year)}/YR CREDIT`, via: [nm(c.from_id), shortName(c.name)], ids: c.route },
    { kind: 'paid', label: `YOU PAY · ${money(c.paid_per_year)}/YR`, via: [], ids: [me().id, c.pays_for_ids[0]] },
  ];
  const ids = [c.credit, c.from_id, ...c.pays_for_ids];
  const sub = `Your ${nm(c.from_id)}'s ${shortName(c.name)} (${money(c.per_year)}/yr) covers the ${target} you pay ${money(c.paid_per_year)}/yr for. It ${state}.`;
  return { ids, el: ideaCard('Your card already pays for this', sub, renderRoute(routes, target), sourceLine(ids),
    askBtn('Ask Ember why', () => ({ q: `Does my ${nm(c.from_id)} pay for ${target}?`, tool: 'summary()', target, routes,
      a: [`Yes: ${nm(c.from_id)} includes the ${shortName(c.name)}, ${money(c.per_year)}/yr, and it applies to ${target}, which ${name} pays for directly at ${money(c.paid_per_year)}/yr.`,
        `It ${state}${c.deadline ? `, and this period's ${money(c.remaining)} lapses ${day(c.deadline)}` : ''}.${c.conditions ? ' ' + plain(c.conditions) : ''}`,
        'Enrolling is something you do with the card issuer: Doubletake never enrolls, cancels or buys anything.'] })),
    cypherBox({ file: 'q8_what_if', params: { add: [] } }, { file: 'q2_unused_expiring', params: { days: 30 } })) };
}

// ---------------------------------------------------------------------------------------------------------------------
// Screens
const screens = {};

/* Home (#/): the headline, one idea, three doors, What if…, and a way into the full plan (#/plan). */
screens.home = async () => {
  const [sum, dup, e30, ev, wb, ex] = await Promise.all([api('summary'), api('duplicates'), api('expiring', { days: 30 }),
    api('plan_event'), api('weekly_brief'), api('whatif_examples')]);
  const name = shortName(me().name);
  const lapsing = e30.items.filter((i) => e30.due_ids.includes(i.id));   // at stake, lapsing in 30 days
  const ids = [];
  // The idea: the top paid-twice item (keep vs paid route); with none, the largest credit about to reset.
  let idea = null, credit = null;
  const g = dupGroups(dup).sort((a, b) => b.waste - a.waste)[0];
  if (g) {
    const r = g.redundant;
    const d = dupAsk(g);
    ids.push(...d.ids);
    idea = ideaCard('The same thing, two ways', `That second route costs ${money(r.annual_cost, { round: true })}/yr`,
      renderRoute(d.routes, d.target), sourceLine(d.ids), askBtn('Ask Ember why', d.ask), cypherBox({ file: 'q1_duplicates' }));
  } else if ((credit = creditIdea(sum))) {
    ids.push(...credit.ids);
    idea = credit.el;
  } else if (lapsing.length) {
    const i = [...lapsing].sort((a, b) => b.remaining - a.remaining)[0];
    ids.push(i.id, i.from_id);
    idea = ideaCard('Use it before it resets', `${money(i.remaining)} of your ${shortName(i.name)} resets ${day(i.deadline)}`,
      renderRoute([{ kind: 'due', label: `${i.status === 'not_activated' ? 'NOT ACTIVATED · ' : ''}RESETS ${day(i.deadline).toUpperCase()} · ${money(i.remaining)}`, via: [nm(i.from_id)], ids: i.route }], shortName(i.name)),
      sourceLine([i.id, i.from_id]), askBtn('Ask Ember why', expiringMove(i).ask), cypherBox({ file: 'q2_unused_expiring', params: { days: 30 } }));
  }
  ids.push(...lapsing.flatMap((i) => [i.id, i.from_id]), ...dup.paid.flatMap((d) => [d.keep.item, ...d.redundant.map((x) => x.item)]));
  const door = (href, label, big, text) => h('a', { class: 'door', href },
    h('span', { class: 'label' }, label), h('span', { class: 'door-big' }, big), h('span', { class: 'body' }, text),
    h('span', { class: 'door-go', 'aria-hidden': 'true' }, '→'));
  return h('div', { class: 'home' },
    head(`${isYou() ? 'Your setup' : `${name} · Synthetic demo person`} · ${day(wb.today, { year: true })}`,
      h('h1', { class: 'h1 home-h1' }, headlineParts(sum, { home: true })),
      saveSplit(sum, { links: true }),
      h('p', { class: 'lede' }, `Everything you're entitled to, in one private graph. Every number has a path that proves it.${isYou() ? '' : ` You're seeing ${name}, a synthetic demo person.`}`),
      h('div', { class: 'actions home-actions' }, tourLink(), setupLink())),
    idea,
    h('nav', { class: 'doors', 'aria-label': 'Findings' },
      door('#/duplicates', 'Paid twice', dup.annual_waste_total ? `${money(dup.annual_waste_total, { round: true })}/yr` : 'None',
        dup.paid.length ? `${plural(dup.paid.length, 'service')} you pay for twice.` : 'Nothing you pay for twice.'),
      door('#/use-it', 'Use it or lose it', e30.due_total ? money(e30.due_total, { round: true }) : 'None',
        lapsing.length ? `${plural(lapsing.length, 'credit or stipend', 'credits and stipends')} lapse by ${useBy(sum)}.` : 'Nothing lapses in the next 30 days.'),
      ev.start ? door('#/trip', 'Plan a trip', eventLabel(N[ev.event]), `${ev.checklist.length ? `${plural(ev.checklist.length, 'perk')} from your graph apply` : 'No perk in your graph covers it yet'}. Leaves ${day(ev.start)}.`) : null),
    whatIfSection(ex),
    h('div', { class: 'actions' }, h('a', { class: 'btn', href: '#/plan' }, 'See your full plan')),
    h('p', { class: 'fine' }, shortSources([...new Set(ids)])),
    emberFab());
};
function ideaCard(title, sub, route, src, ask, cy) {
  return h('section', { class: 'card lg idea', 'aria-labelledby': 'idea-title' },
    h('div', null, h('h2', { id: 'idea-title', class: 'h2 card-title' }, title), h('p', { class: 'body' }, sub)),
    route, src, h('div', { class: 'idea-foot' }, ask, h('a', { class: 'fine graph-link', href: '#/graph' }, 'See the whole graph →')), cy);
}
/* A paid-twice group (dupGroups) as Home's idea and Ember's answer: keep vs paid routes, the ids they cite, and the
   ask (Home's idea card and Your graph give the same answer). */
function dupAsk(g) {
  const r = g.redundant;
  const { routes, target } = dupRoutes(g, {
    keepLabel: (k) => k.annual_cost ? `KEEP · ${money(k.annual_cost)}/YR` : `KEEP · INCLUDED WITH ${nm(k.item).toUpperCase()}`,
    cutLabel: () => `PAID · ${money(r.annual_cost / 12)}/MO` });
  routes[routes.length - 1].kind = 'paid';
  const keeps = [...new Map(g.keep.map((k) => [k.item, k])).values()];
  const svc = listText(g.services.map((d) => shortName(d.name)));
  const ids = [g.item, ...keeps.map((k) => k.item), ...(r.via_product ? [r.via_product] : [])];
  return { routes, target, ids, ask: () => ({ q: `Why do I get ${svc} two ways?`, tool: 'duplicates()', target, routes,
    a: [`You get ${svc} ${numberWord(keeps.length + 1)} ways: ${listText(keeps.map((k) => k.annual_cost ? `via ${nm(k.item)} (${money(k.annual_cost)}/yr)` : `included with ${nm(k.item)}`))}, and again ${paidRouteText(g)}. That's ${money(g.waste)}/yr paid twice.`,
      'Paid twice shows every overlap; Cancel ripple shows what dropping it would lose.'] }) };
}

/* What if…: Home's three examples (whatif_examples: each computed by what_if(), exported for the static copy) and, live
   only, "Try your own" for the person on screen (what_if_summary over their holdings). Never writes. */
function whatIfAction(e) {
  return [...e.add.map((x) => 'adds ' + nm(x)), ...e.remove.map((x) => 'drops ' + nm(x))].join(' and ');
}
function whatIfLabel(e) {
  return `${nm(e.person)} ${whatIfAction(e)}`;
}
function whatIfTiles(e) {
  const c = e.cost_per_year;
  const credit = c.credits.reduce((t, x) => t + x.netted, 0);
  const cost = [
    c.change === 0 ? '$0/yr' : `${c.change > 0 ? '+' : '−'}${money(Math.abs(c.change), { round: true })}/yr`,
    [credit ? `${money(c.gross_change, { round: true })} in fees, less ${money(credit, { round: true })} of ${listText(c.credits.map((x) => shortName(x.name)))} toward what you pay.` : null,
     c.unpriced.length ? `Not counting ${listText(c.unpriced.map(nm))}: its price isn't in the data.` : null].filter(Boolean).join(' ')];
  const tile = (label, big, items, empty, tone = '') => h('div', { class: 'wi-tile' }, h('span', { class: 'label' }, label),
    big ? h('span', { class: `wi-big ${tone}` }, big) : null,
    items.length ? h('ul', { class: 'wi-list' }, items.map((x) => h('li', null, x))) : h('span', { class: 'body' }, empty));
  return [
    tile('Cost per year', cost[0], cost[1] ? [cost[1]] : [], '', c.change < 0 ? 'save' : c.change > 0 ? 'worse' : ''),
    tile("You'd lose", null, e.lose.map((l) => [h('strong', null, shortName(l.name)), l.freq && l.freq !== 'never' ? ` · you use it ${l.freq}` : ' · not used']), 'Nothing you have now.'),
    tile('New overlaps', null, e.new_overlaps.map((o) => [h('strong', null, shortName(o.name)), ` · via ${listText([o.keep, ...o.redundant].map(nm))}${o.annual_waste ? `, ${money(o.annual_waste)}/yr paid twice` : ', both included'}`]), 'None.'),
  ];
}
function whatIfSection(ex) {
  // The examples for the person on screen, labelled by the change alone ("Drops Verizon Unlimited Plus"); with none
  // for them (Taylor), all three, each naming its person.
  const mine = ex.examples.filter((e) => e.person === PERSON);
  const list = mine.length ? mine : ex.examples;
  const exampleOwner = !mine.length && list.length;
  const label = (e) => (mine.length ? whatIfAction(e).replace(/^./, (c) => c.toUpperCase()) : whatIfLabel(e));
  const tiles = h('div', { class: 'wi-tiles', 'aria-live': 'polite' });
  const buttons = list.map((e, k) => h('button', { type: 'button', class: 'toggle', 'aria-pressed': String(k === 0),
    onclick: () => { buttons.forEach((b, j) => b.setAttribute('aria-pressed', String(j === k))); tiles.replaceChildren(...whatIfTiles(e)); } },
    label(e)));
  if (list.length) tiles.replaceChildren(...whatIfTiles(list[0]));
  const section = h('section', { id: 'whatif', class: 'stack whatif', 'aria-labelledby': 'whatif-h' },
    h('h2', { id: 'whatif-h', class: 'h2' }, 'What if…'),
    exampleOwner ? h('p', { class: 'body' }, `Examples from ${listText([...new Set(list.map((e) => nm(e.person)))])}. ${isYou() ? 'Try your own below.' : `${shortName(me().name)} has none yet.`}`) : null,
    h('div', { class: 'toggles', role: 'group', 'aria-label': 'What-if examples' }, buttons),
    tiles, h('p', { class: 'fine' }, `Computed from ${exampleOwner ? 'their' : 'your'} graph. Nothing is saved.`),
    STATIC ? h('p', { class: 'notice' }, 'Run locally to try your own (', h('code', null, 'make serve'), ').') : tryOwn());
  if (scrollToWhatIf) { scrollToWhatIf = false; setTimeout(() => section.scrollIntoView({ block: 'start' }), 0); }
  return section;
}
function tryOwn() {
  const name = shortName(me().name);
  const addSel = h('select', { id: 'wi-add', class: 'person-select' }, h('option', { value: '' }, '—'));
  const remSel = h('select', { id: 'wi-remove', class: 'person-select' }, h('option', { value: '' }, '—'));
  const tiles = h('div', { class: 'wi-tiles', 'aria-live': 'polite' });
  const note = h('p', { class: 'fine', 'aria-live': 'polite' }, 'Pick one or both.');
  api('holdings').then((hd) => {
    addSel.append(...hd.addable.map((x) => h('option', { value: x.id }, shortName(x.name))));
    remSel.append(...hd.held.map((x) => h('option', { value: x.id }, shortName(x.name))));
  }).catch((e) => { note.textContent = `The API refused: ${e.message}`; });
  async function run() {
    const add = addSel.value || null, remove = remSel.value || null;
    if (!add && !remove) { tiles.replaceChildren(); note.textContent = 'Pick one or both.'; return; }
    note.textContent = 'Checking your graph…';
    try {
      const e = await api('what_if_summary', { add, remove });
      tiles.replaceChildren(...whatIfTiles(e));
      note.textContent = `${whatIfLabel(e)}: computed from the graph. Nothing is saved.`;
    } catch (err) { note.textContent = `The API refused: ${err.message}`; }
  }
  addSel.addEventListener('change', run); remSel.addEventListener('change', run);
  return h('section', { class: 'card lg stack-sm', 'aria-labelledby': 'own-h' },
    h('h3', { id: 'own-h', class: 'strong-lg' }, `Try your own, on ${whose(name)} graph`),
    h('div', { class: 'wi-selects' },
      h('div', { class: 'stack-xs' }, h('label', { for: 'wi-add', class: 'strong-sm' }, 'Add a product'), addSel),
      h('div', { class: 'stack-xs' }, h('label', { for: 'wi-remove', class: 'strong-sm' }, 'Remove one you hold'), remSel)),
    tiles, note);
}

screens.summary = async () => {
  const [sum, dup, e30, e120, wb, ev, perks] = await Promise.all([api('summary'), api('duplicates'),
    api('expiring', { days: 30 }), api('expiring', { days: 120 }), api('weekly_brief'), api('plan_event'), api('my_perks')]);
  const best = await api('best_setup', { goal: sum.goal });
  best_goal = best.goal;
  const lapsing = e30.items.filter((i) => e30.due_ids.includes(i.id));   // at stake, lapsing in 30 days
  const needAct = lapsing.filter((i) => i.status === 'not_activated');
  const groups = dupGroups(dup);
  const evNode = N[ev.event] || {};

  // Findings cards
  const dupText = groups.map((g) => {
    const svc = listText(g.services.map((d) => shortName(d.name)));
    const keeps = listText([...new Set(g.keep.map((k) => nm(k.item)))]);
    return g.item === g.services[0].id && g.services.length === 1 ? `${svc} also comes with ${keeps}.` : `${nm(g.item)} repeats ${svc} from ${keeps}.`;
  }).join(' ');
  const dupIds = groups.flatMap((g) => [g.item, ...g.keep.map((k) => k.item)]);
  const lapseIds = lapsing.map((i) => i.id).concat(lapsing.map((i) => i.from_id));
  const kept = best.kept_to_avoid_losing[0];
  const findings = h('section', { 'aria-label': 'Findings', class: 'findings' },
    h('a', { class: 'finding', href: '#/duplicates' },
      h('span', { class: 'label' }, 'Paid twice'), dup.annual_waste_total ? big(money(dup.annual_waste_total, { round: true }), '/yr') : big('None'),
      h('span', { class: 'body' }, dupText || 'Nothing you pay for twice.'),
      dupIds.length ? h('span', { class: 'fine' }, shortSources(dupIds)) : null),
    h('a', { class: 'finding', href: '#/use-it' },
      h('span', { class: 'label' }, 'Use it or lose it'), e30.due_total ? big(money(e30.due_total, { round: true })) : big('None'),
      h('span', { class: 'body' }, (lapsing.length ? `${plural(lapsing.length, 'credit or stipend', 'credits and stipends')} lapse by ${useBy(sum)}. `
        + `${plural(daysBetween(wb.today, sum.use_by), 'day')} left.` : 'Nothing lapses in the next 30 days.')
        + (needAct.length ? ` ${needAct.length === 1 ? 'One still needs' : cap(numberWord(needAct.length)) + ' still need'} activating.` : '')),
      lapseIds.length ? h('span', { class: 'fine' }, shortSources(lapseIds)) : null),
    h('a', { class: 'finding', href: '#/keep-or-cancel' },
      h('span', { class: 'label' }, 'Best setup'), best.annual_saving ? big(money(best.annual_saving, { round: true }), '/yr') : big('Keep all'),
      h('span', { class: 'body' }, best.drop.length
        ? `Drop ${plural(best.drop.length, 'thing')}.` + (kept ? ' ' + keepLine(nm(kept.item), kept.why) : '')
        : ['Nothing to drop.', ...best.kept_to_avoid_losing.map((k) => ' ' + keepLine(nm(k.item), k.why))].join('')),
      best.goal === sum.goal ? saveSplit(sum, { tag: 'span' }) : null,
      h('span', { class: 'fine' }, `Goal: ${GOALS[best.goal] || best.goal}.${best.drop.length ? ' The sum of the drops.' : ''}`)));

  // Top moves: the two biggest drops of the best setup, the biggest activation and the biggest balance left.
  const drops = [...best.drop].sort((a, b) => b.saving - a.saving).slice(0, 2);
  const act = [...needAct].sort((a, b) => b.remaining - a.remaining)[0];
  const left = [...lapsing].filter((i) => i !== act).sort((a, b) => b.remaining - a.remaining)[0];
  const moves = [drops[1] && { drop: drops[1] }, act && { exp: act }, left && { exp: left }, drops[0] && { drop: drops[0] }]
    .filter(Boolean).map((m) => m.drop ? dropMove(m.drop, groups) : expiringMove(m.exp));
  moves.forEach((m, k) => { m.follow.push(...[moves[(k + 1) % moves.length], moves[(k + 2) % moves.length]].filter((x) => x && x !== m).map((x) => ({ label: x.ask().q, ask: x.ask }))); });

  // Coming up: renewals, the lapse date, later resets, the trip.
  const later = e120.items.filter((i) => i.deadline && i.deadline > sum.use_by && i.status !== 'no_usage_logged');
  const soon = [
    ...wb.renewals.map((r) => ({ date: r.renews_on, text: [`${nm(r.id)} renews (${money(r.annual_fee)}/yr).`, r.note ? ' ' + cap(plain(r.note).replace(/^keep: /, 'keep it: ')) + '.' : ''] })),
    sum.use_by && { date: sum.use_by, due: true, text: [h('strong', null, money(sum.use_amount, { round: true })), ` in ${plural(lapsing.length, 'credit or stipend', 'credits and stipends')} lapses.`] },
    ...later.map((i) => ({ date: i.deadline, text: `${shortName(i.name)} resets: ${money(i.remaining)} left of ${money(i.amount)}.` })),
    ev.start && { date: ev.start, text: [h('a', { href: '#/trip', class: 'strong' }, eventLabel(evNode)), `: ${plural(ev.checklist.length, 'perk')} from your graph apply.`] },
  ].filter(Boolean).sort((a, b) => a.date.localeCompare(b.date));

  return [
    head(`Full plan · ${day(wb.today, { year: true })}`,
      h('h1', { class: 'h1 big' }, headlineParts(sum)),
      h('p', { class: 'lede' }, `From ${plural(perks.by_source.length, 'source')} of perks in your graph. Every number below has a path in your graph that proves it.`),
      h('p', { class: 'fine' }, `${pricesRead()}, from each provider's public page. ${isYou() ? 'Usage is what you told Build your setup.' : "Balances and usage are a synthetic demo persona's."}${sum.save_per_year > 0 && sum.use_amount ? ' The two headline numbers are never added together.' : ''}`)),
    findings,
    h('div', { class: 'cols' },
      h('section', { 'aria-labelledby': 'moves', class: 'main-col' }, h('h2', { id: 'moves', class: 'h2' }, 'Top moves'),
        moves.length ? moves.map((m) => m.el) : h('p', { class: 'notice' }, 'Nothing to drop or spend right now: the best setup keeps everything and nothing lapses in the next 30 days.')),
      h('aside', { 'aria-labelledby': 'soon', class: 'side-col' },
        h('h2', { id: 'soon', class: 'h2' }, 'Coming up'),
        h('ol', { class: 'timeline' }, soon.map((s) => h('li', null,
          h('span', { class: 'when' + (s.due ? ' due' : '') }, day(s.date)), h('span', { class: 'what' }, s.text)))))),
    emberFab(),
  ];
};

screens.duplicates = async () => {
  const [dup, best, wb] = await Promise.all([api('duplicates'), api('best_setup'), api('weekly_brief')]);
  const groups = dupGroups(dup);
  const ripples = await Promise.all(groups.map((g) => api('cancel_ripple', { product: g.item })));
  const guarded = new Map(best.kept_to_avoid_losing.map((k) => [k.item, k]));
  const routeCount = new Set(dup.paid.map((d) => 1 + d.redundant.length));
  const cards = groups.map((g, gi) => {
    const keeps = [...new Map(g.keep.map((k) => [k.item, k])).values()];
    const r = g.redundant;
    const { routes, target } = dupRoutes(g, {
      keepLabel: (k) => k.annual_cost ? `KEEP · ${money(k.annual_cost)}/YR` : `KEEP · INCLUDED WITH ${nm(k.item).toUpperCase()}`,
      cutLabel: () => `PAID · ${money(r.annual_cost / 12)}/MO`,
    });
    routes[routes.length - 1].kind = 'paid';
    const svcNames = g.services.map((d) => shortName(d.name));
    const ids = [g.item, ...keeps.map((k) => k.item), ...(r.via_product ? [r.via_product] : [])];
    const used = ripples[gi].lost.filter((x) => x.you_use);
    const guard = keeps.map((k) => guarded.get(k.item)).find(Boolean);
    const renews = guard && wb.renewals.find((x) => x.id === guard.item);
    return h('article', { class: 'card lg' },
      h('div', { class: 'card-row' }, h('h2', { class: 'h2 card-title' }, listText(svcNames)),
        h('span', { class: 'amount big-amount worse' }, `${money(g.waste)}/yr wasted`)),
      renderRoute(routes, target),
      h('div', { class: 'two-notes' },
        h('span', { class: 'note-keep' }, keeps.map((k) => k.annual_cost ? `Via ${nm(k.item)} (${money(k.annual_cost)}/yr).` : `Included with ${nm(k.item)}.`).join(' ')),
        h('span', { class: 'note-paid' }, (r.via_product ? `Billed through ${nm(r.via_product)}.` : 'A direct subscription.')
          + (g.services.length > 1 ? ` Counted once, though it overlaps on ${plural(g.services.length, 'service')}.` : ''))),
      sourceLine(ids),
      h('div', { class: 'actions' },
        h('a', { class: 'btn', href: `#/cancel-ripple?product=${encodeURIComponent(g.item)}` }, 'Check what cancelling loses'),
        used.length ? h('span', { class: 'fine' }, `${nm(g.item)} also includes ${listText(used.map((x) => `${shortName(x.name)}, which you use ${x.you_use}`))}.`) : null),
      askBtn('Ask Ember why', () => ({ q: `Why drop ${nm(g.item)}?`, tool: 'duplicates()', target, routes,
        a: [`You get ${listText(svcNames)} ${numberWord(keeps.length + 1)} ways: ${listText(keeps.map((k) => k.annual_cost ? `via ${nm(k.item)} (${money(k.annual_cost)}/yr)` : `included with ${nm(k.item)}`))}, and again ${paidRouteText(g)}. That's ${money(g.waste)}/yr paid twice.`,
          used.length ? `It also gives you ${listText(used.map((x) => `${shortName(x.name)} (you use it ${x.you_use})`))}, which nothing else covers: Cancel ripple shows what you'd lose.` : 'Nothing you use goes away if you drop it.',
          guard ? keepLine(nm(guard.item), guard.why, renews ? `, and it renews ${day(renews.renews_on)}` : '') : null] })),
      guard ? h('p', { class: 'notice warn' }, h('strong', null, 'Cancel one of these, not both.'),
        ` ${nm(guard.item)} is your only other route to ${listText(svcNames)}${renews ? `, and it renews ${day(renews.renews_on)}` : ''}.`) : null,
      cypherBox({ file: 'q1_duplicates' }));
  });
  const free = dup.free_overlaps.map((d) => h('div', { class: 'card' },
    h('strong', null, shortName(d.name)),
    h('span', { class: 'body' }, `${listText([d.keep, ...d.redundant].map((x) => nm(x.item)))}. ${d.redundant.every((x) => !x.annual_cost) && !d.keep.annual_cost ? (d.redundant.length > 1 ? 'All free.' : 'Both free.') : ''}`),
    renderRoute([d.keep, ...d.redundant].map((x) => ({ kind: 'plain', via: x.route.slice(1, -1).map(nm), ids: x.route })), shortName(d.name), { compact: true })));
  return [
    head('Paid twice',
      dup.paid.length ? h('h1', { class: 'h1' }, `You pay twice for ${plural(dup.paid.length, 'service')}: `, h('span', { class: 'worse' }, `${money(dup.annual_waste_total, { round: true })}/yr`))
        : h('h1', { class: 'h1' }, 'Nothing you pay for twice'),
      dup.paid.length ? null : h('p', { class: 'lede' }, 'No service reaches you by two routes when one of them costs money.'),
      dup.paid.length === 0 ? null : h('p', { class: 'lede' }, `Each one reaches you by ${routeCount.size === 1 && routeCount.has(2) ? 'two routes' : 'more than one route'}. Keep the free one, drop the paid one.`),
      h('p', { class: 'fine' }, `Prices from each provider's public page, linked on each card. ${isYou() ? 'Usage is what you told Build your setup.' : "Usage is the demo persona's."}`)),
    cards,
    dup.free_overlaps.length ? h('section', { 'aria-labelledby': 'free', class: 'stack' },
      h('h2', { id: 'free', class: 'h2' }, 'Covered twice, nothing to cancel'), h('div', { class: 'grid2' }, free),
      cypherBox({ file: 'q1_duplicates' })) : null,
  ];
};

const STATUS = { not_activated: 'Not activated', unused: 'Unused', partly_used: 'Partly used', no_usage_logged: 'No use logged' };
function usageBar(used, total) {
  const pct = total ? Math.max(0, Math.min(100, Math.round(used / total * 100))) : 0;
  return h('span', { class: 'usage' },
    h('span', { class: 'bar', role: 'img', 'aria-label': `${money(used)} used of ${money(total)}` },
      h('span', { class: 'bar-used', style: `width:${pct}%` }), h('span', { class: 'bar-left', style: `width:${100 - pct}%` })),
    h('span', { class: 'usage-text' }, `${money(used)} used of ${money(total)}`));
}
function expiringRow(i) {
  const per = PERIOD_WORD[i.period] || i.period;
  const n = node(i.id);
  const note = i.status === 'not_activated' ? `Activate it in your ${nm(i.from_id)} account first.`
    : i.status === 'partly_used' ? `${money(i.used)} of ${money(i.amount)} used this ${per}.${n.notes ? ' ' + n.notes : ''}`
    : `This ${per}'s ${money(i.amount)} lapses ${day(i.deadline)}.${n.notes ? ' ' + n.notes : ''}`;
  return h('li', { class: 'xrow' },
    h('span', { class: `chip chip-${i.status}` }, STATUS[i.status] || i.status),
    h('div', { class: 'xmain' },
      h('span', { class: 'xname' }, shortName(i.name)),
      h('span', { class: 'fine' }, [shortName(me().name), ...i.route.slice(1).map(nm)].join(' → ')),
      usageBar(i.used, i.amount),
      sourceLine([i.id, i.from_id])),
    h('span', { class: 'xnote' }, note),
    h('span', { class: 'xamount' }, money(i.remaining)));
}
function expiringGroups(items) {
  const counted = items.filter((i) => i.status !== 'no_usage_logged' && i.deadline);
  const byDate = new Map();
  for (const i of counted) (byDate.get(i.deadline) || byDate.set(i.deadline, []).get(i.deadline)).push(i);
  const rank = { not_activated: 0, partly_used: 1, unused: 2 };
  return [...byDate.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([date, xs]) => ({
    date, items: xs.sort((a, b) => (rank[a.status] ?? 3) - (rank[b.status] ?? 3) || b.remaining - a.remaining),
    total: xs.reduce((t, x) => t + x.remaining, 0) }));
}
screens.useit = async () => {
  const WINDOWS = [{ days: 30, label: 'Next 30 days' }, { days: 120, label: 'Next 4 months' }];
  let win = Number(hashParams().get('days')) === 120 ? 120 : 30;
  const first = await api('expiring', { days: 30 });
  const g0 = expiringGroups(first.items)[0];
  const list = h('div', { class: 'stack-lg' });
  const buttons = WINDOWS.map((w) => h('button', { type: 'button', class: 'toggle', 'aria-pressed': String(w.days === win),
    onclick: () => { win = w.days; history.replaceState(null, '', `#/use-it?days=${w.days}`); fill(); } }, w.label));
  async function fill() {
    buttons.forEach((b, k) => b.setAttribute('aria-pressed', String(WINDOWS[k].days === win)));
    const e = await api('expiring', { days: win });
    const groups = expiringGroups(e.items);
    list.replaceChildren(...[
      ...groups.map((g, k) => h('section', { 'aria-labelledby': `g${k}`, class: 'stack' },
        h('div', { class: 'group-head' }, h('h2', { id: `g${k}`, class: 'h2' }, k === 0 ? `By ${day(g.date)}` : `By ${day(g.date, { year: true })}`),
          h('span', { class: 'fine big-fine' }, `${plural(g.items.length, 'item')} · ${money(g.total)}`)),
        h('ul', { class: 'xlist' }, g.items.map(expiringRow)),
        cypherBox({ file: 'q2_unused_expiring', params: { days: win } }))),
      groups.length ? null : h('p', { class: 'notice' }, 'Nothing lapses in this window.'),
      e.items.some((i) => !i.deadline) ? h('p', { class: 'notice' }, h('strong', null, 'Not activated, no deadline: '),
        `${listText(e.items.filter((i) => !i.deadline).map((i) => `${shortName(i.name)} from ${nm(i.from_id)}`))}. Activate it to start using it.`) : null,
      (e.available_if_you_subscribe || []).length ? h('section', { 'aria-labelledby': 'subscribe', class: 'stack' },
        h('h2', { id: 'subscribe', class: 'h2' }, 'Available if you subscribe'),
        h('p', { class: 'fine' }, "Not counted above: each applies only to something you don't have."),
        h('ul', { class: 'xlist' }, e.available_if_you_subscribe.map((i) => h('li', { class: 'xrow' },
          h('span', { class: 'chip chip-plain' }, 'If you subscribe'),
          h('div', { class: 'xmain' },
            h('span', { class: 'xname' }, shortName(i.name)),
            i.needs_routes.map((r) => h('span', { class: 'fine' }, [shortName(me().name), ...r.slice(1).map(nm)].join(' → '))),
            sourceLine([i.id, i.from_id])),
          h('span', { class: 'xnote' }, `${money(i.amount)} a ${PERIOD_WORD[i.period] || i.period} toward ${listText(i.needs.map(nm))}, if you have it${i.status === 'not_activated' ? ` and activate it with ${nm(i.from_id)}` : ''}.`),
          h('span', { class: 'xamount' }, money(i.remaining)))))) : null,
      e.no_usage_logged.length ? h('p', { class: 'notice' }, h('strong', null, 'No use logged yet'),
        ` for ${listText(e.no_usage_logged.map((x) => `${shortName(x.name)} (${money(x.amount)}/${PERIOD_WORD[x.period] || x.period})`))}, so ${e.no_usage_logged.length > 1 ? "they aren't" : "it isn't"} counted. Used ${e.no_usage_logged.length > 1 ? 'them' : 'it'}? Tell Ember in Claude Code and it'll log it.`) : null,
      h('p', { class: 'fine' }, `In this window: ${money(e.at_stake_total)} at stake.`)].filter(Boolean));
    $('#status').textContent = `Showing the ${WINDOWS.find((w) => w.days === win).label.toLowerCase()}`;
  }
  await fill();
  const srcIds = first.items.flatMap((i) => [i.id, i.from_id]);
  return [
    head('Use it or lose it',
      g0 ? h('h1', { class: 'h1' }, h('span', { class: 'due' }, money(g0.total)), ` lapses ${day(g0.date)}`)
        : h('h1', { class: 'h1' }, 'Nothing lapses in the next 30 days'),
      h('p', { class: 'lede' }, `${g0 ? plural(g0.items[0].days_left, 'day') + ' left. ' : ''}Activate first, then spend what's left. Each item shows where it comes from.`),
      h('p', { class: 'fine' }, (srcIds.length ? shortSources(srcIds).replace(/^Source: /, 'Amounts from: ') + '. ' : '') + (isYou() ? 'What you used is what you told Build your setup.' : "Balances are the demo persona's.")),
      await calendarButton()),
    g0 && askBtn('Ask Ember why', () => {
      const xs = g0 ? g0.items : [];
      const act = xs.filter((i) => i.status === 'not_activated');
      const byFrom = new Map();
      for (const i of xs) (byFrom.get(i.from_id) || byFrom.set(i.from_id, []).get(i.from_id)).push(i);
      const biggest = [...xs].sort((a, b) => b.remaining - a.remaining)[0];
      return { q: `Why does ${money(g0.total)} lapse ${day(g0.date)}?`, tool: 'expiring(days=30)',
        a: [`${cap(plural(xs.length, 'credit or stipend', 'credits and stipends'))} reset by ${day(g0.date)}: ${listText([...xs].sort((a, b) => b.remaining - a.remaining).slice(0, 4).map((i) => `${money(i.remaining)} of ${shortName(i.name)}`))}${xs.length > 4 ? ' and a few smaller ones' : ''}.`,
          act.length ? `${cap(numberWord(act.length))} need${act.length === 1 ? 's' : ''} activating first: ${listText(act.map((i) => shortName(i.name)))}. Then the biggest: ${shortName(biggest.name)}.` : `Start with the biggest: ${shortName(biggest.name)}.`],
        routes: [...byFrom.entries()].map(([from, is]) => ({ kind: 'due', label: `FROM ${nm(from).toUpperCase()} · ${money(is.reduce((t, i) => t + i.remaining, 0))}`, via: [nm(from)],
          target: listText(is.map((i) => shortName(i.name))) })), target: 'credits and stipends', ids: xs.flatMap((i) => [i.id, i.from_id]) };
    }),
    h('div', { class: 'legend', 'aria-hidden': 'true' }, h('span', null, h('span', { class: 'sw sw-used' }), 'Used'), h('span', null, h('span', { class: 'sw sw-left' }), 'Left to use')),
    h('div', { class: 'toggles', role: 'group', 'aria-label': 'Window' }, buttons),
    list,
  ];
};

/* Cost vs worth from the API's reasons: cost = the negative points (fee, penalties), worth = the positive ones. */
function costWorth(it) {
  const cost = -it.reasons.filter((r) => r.points < 0).reduce((t, r) => t + r.points, 0);
  const worth = it.reasons.filter((r) => r.points > 0).reduce((t, r) => t + r.points, 0);
  return { cost, worth };
}
function cwBars(it, big) {
  const { cost, worth } = costWorth(it);
  const top = Math.max(cost, worth, 1);                         // each row scaled to its own max
  const row = (label, v, cls) => h('span', { class: 'cw-row' }, h('span', { class: 'cw-label' }, label),
    h('span', { class: 'cw-track' }, h('span', { class: `cw-fill ${cls}`, style: `width:${Math.max(2, Math.round(v / top * 100))}%` })),
    h('span', { class: 'cw-val' }, money(v, { round: !big })));
  return h('span', { class: 'cw' + (big ? ' big' : ''), role: 'img', 'aria-label': `Costs ${money(cost)}, worth ${money(worth)} to you` },
    row('Costs', cost, 'cw-cost'), row('Worth', worth, 'cw-worth'));
}
/* What "not enough data" is missing: the perks you use with no value in the data ("value not listed" reasons) and
   protections only this item really covers ("no price in the data"). Each can only raise the score. */
function missingPrices(it) {
  const perks = it.reasons.filter((r) => r.points === 0 && /value not listed/.test(r.text))
    .map((r) => plain(r.text).replace(/^\$0 /, '').split(':')[0]);
  const cover = it.reasons.map((r) => /^Your only (.+?) coverage that pays/.exec(r.text)).filter(Boolean).map((m) => `your only ${m[1]} coverage that pays`);
  return [...perks, ...cover];
}
function missingText(it) {
  const xs = missingPrices(it);
  return xs.length ? `Not enough data: there's no price in the data for ${listText(xs)}, so the score can only go up.` : null;
}
const verdictPill = (v) => h('span', { class: `verdict v-${v.replace(/ /g, '-')}` }, v);
screens.keep = async () => {
  const goalIds = Object.keys(GOALS);
  const sum = await api('summary');
  let goal = goalIds.includes(hashParams().get('goal')) ? hashParams().get('goal') : sum.goal;
  let sel = hashParams().get('item');
  const rows = h('section', { 'aria-label': 'Items', class: 'koc-rows' });
  const why = h('aside', { 'aria-labelledby': 'why', class: 'card lg why' });
  const buttons = goalIds.map((g) => h('button', { type: 'button', class: 'toggle', 'aria-pressed': String(g === goal),
    onclick: () => { goal = g; fill(); } }, GOALS[g]));
  let items = [];
  const cols = h('div', { class: 'cols' }, rows, why);
  const sync = () => history.replaceState(null, '', `#/keep-or-cancel?goal=${goal}${sel ? '&item=' + encodeURIComponent(sel) : ''}`);
  async function fill() {
    buttons.forEach((b, k) => b.setAttribute('aria-pressed', String(goalIds[k] === goal)));
    items = (await api('keep_or_cancel', { goal })).items;
    if (!items.find((i) => i.item === sel)) sel = (items.find((i) => i.item === 'apple_one_individual') || items[0] || {}).item;
    rows.replaceChildren(...items.map((it) => h('button', { type: 'button', class: 'koc-row', 'aria-pressed': String(it.item === sel),
      'data-item': it.item,
      onclick: (ev) => { sel = it.item; rows.querySelectorAll('.koc-row').forEach((b) => b.setAttribute('aria-pressed', String(b === ev.currentTarget))); showWhy(); sync();
        if (narrowKoc()) { const t = why.querySelector('h2'); t.setAttribute('tabindex', '-1'); t.focus({ preventScroll: true }); ev.currentTarget.scrollIntoView({ block: 'start' }); } } },
      h('span', { class: 'koc-main' }, h('span', { class: 'koc-name' }, shortName(it.name)),
        h('span', { class: 'fine' }, `${money(it.fee)}/yr` + (it.owner && it.owner !== it.item ? ` · via ${nm(it.owner)}` : '')),
        cwBars(it),
        it.verdict === 'not enough data' && missingPrices(it).length ? h('span', { class: 'fine' }, `No price for ${listText(missingPrices(it))}`) : null),
      h('span', { class: 'koc-score' }, signed(it.score)), verdictPill(it.verdict))));
    showWhy(); sync();
    $('#status').textContent = `Scores for ${GOALS[goal]}`;
  }
  // Phones: the Why panel opens inline, right under the row you tapped; wider screens keep it in the side column.
  const narrowKoc = () => matchMedia('(max-width: 760px)').matches;
  function placeWhy() {
    const row = narrowKoc() && rows.querySelector(`.koc-row[data-item="${CSS.escape(sel || '')}"]`);
    if (row) row.after(why);
    else if (why.parentNode !== cols) cols.append(why);
  }
  function showWhy() {
    const it = items.find((i) => i.item === sel);
    placeWhy();
    if (!it) return why.replaceChildren();
    const ids = [...new Set(it.reasons.flatMap((r) => r.route))];
    why.replaceChildren(...[                                   // replaceChildren writes null as the text "null"
      h('div', { class: 'label' }, `Why · ${GOALS[goal]}`),
      h('h2', { id: 'why', class: 'h2 card-title' }, shortName(it.name)),
      h('div', { class: 'why-score' }, h('span', { class: 'score-big' }, signed(it.score)), verdictPill(it.verdict)),
      cwBars(it, true),
      it.verdict === 'not enough data' && missingText(it) ? h('p', { class: 'body' }, missingText(it)) : null,
      sourceLine(ids, { extra: 'usage from your graph' }),
      askBtn('Ask Ember why', () => {
        const { cost, worth } = costWorth(it);
        const plus = it.reasons.filter((r) => r.points > 0), zero = it.reasons.filter((r) => r.points === 0);
        return { q: `Why is ${shortName(it.name)} "${it.verdict}"?`, tool: `keep_or_cancel(goal="${goal}")`, target: shortName(it.name),
          a: [`With the goal ${GOALS[goal]}, it scores ${signed(it.score)}: ${money(cost)} it costs against ${money(worth)} it's worth to you.`,
            plus.length ? `What counts: ${plus.map((r) => plain(r.text)).join('; ')}.` : 'Nothing it gives you adds value here.',
            zero.length ? `Adds nothing: ${zero.map((r) => plain(r.text).replace(/^\$0 /, '')).join('; ')}.` : null,
            it.verdict === 'not enough data' ? missingText(it) : null].filter(Boolean),
          routes: it.reasons.filter((r) => r.route.length > 1).slice(0, 4).map((r) => ({ kind: r.points > 0 ? 'keep' : r.points < 0 ? 'paid' : 'plain',
            label: r.points ? `${signed(r.points)}` : '$0', via: r.route.slice(1, -1).map(nm), target: nm(r.route[r.route.length - 1]) })),
          ids: ids };
      }),
      h('ul', { class: 'reasons' }, it.reasons.map((r) => h('li', null, h('span', { class: 'reason' }, plain(r.text)),
        h('span', { class: 'fine' }, [shortName(me().name), ...r.route.slice(1).map(nm)].join(' → '))))),
      h('p', { class: 'fine' }, "Close call = within $25 or 5% of the fee: you pay about what it's worth to you. Informational, not financial advice."),
      cypherBox({ file: 'q7_keep_or_cancel' })].filter(Boolean));
  }
  await fill();
  return [
    head('Keep or cancel', h('h1', { class: 'h1' }, "What's each thing worth to you?"),
      h('p', { class: 'lede' }, "A score is what it's worth to you minus what it costs: perks you use and credits you spent, against the fee. Change your goal and the weights change.")),
    h('div', { class: 'toggles', role: 'group', 'aria-label': 'Your goal' }, buttons),
    cols,
  ];
};

/* Cancel ripple's choices: things the person pays for (scripts/export_web.py RIPPLE_ITEMS has the same lists). */
const RIPPLE = {
  alex: ['apple_one_individual', 'verizon_unlimited_plus', 'peacock_premium', 'walmart_plus'],
  jordan: ['disney_hulu_ads', 'spotify_premium_student'],
  taylor: ['amex_platinum', 'capital_one_venture_x', 'uber_one', 'clear_plus'],
};
/* Plus every card and membership the person holds (holdings: kind), after the items above. scripts/export_web.py
   RIPPLE_KINDS mirrors this. */
const RIPPLE_KINDS = ['credit_card', 'membership'];
function rippleItems(hd) {
  const base = RIPPLE[PERSON] || hd.held.map((x) => x.id);     // your setup: everything you hold or pay for
  return [...base, ...hd.held.filter((x) => RIPPLE_KINDS.includes(x.kind) && !base.includes(x.id)).map((x) => x.id)];
}
/* "Apple Music and Apple TV stay, but now only through Apple One Individual, which you pay $204/yr for." */
function flipText(rip) {
  const groups = new Map();                                        // services with the same paid routes: one sentence
  for (const f of rip.flips_to_paid || []) {
    const paid = listText(f.now_paid.map((x) => `${nm(x.item)}${x.via_product ? ` (billed through ${nm(x.via_product)})` : ''}, which you pay ${money(x.annual_cost)}/yr for`));
    (groups.get(paid) || groups.set(paid, []).get(paid)).push(f);
  }
  return [...groups].map(([paid, fs]) => ({ ids: fs.map((f) => f.id),
    text: `${listText(fs.map((f) => shortName(f.name)))} ${fs.length > 1 ? 'stay' : 'stays'}, but now only through ${paid}` }));
}
function rippleRoutes(rip) {
  // still-covered services that share the same routes (minus the service itself) are drawn as one graph
  const sig = (x) => JSON.stringify([x.remaining_routes.map((r) => r.slice(0, -1)), x.lost_routes.map((r) => r.slice(0, -1))]);
  const groups = new Map();
  for (const x of rip.still_covered) (groups.get(sig(x)) || groups.set(sig(x), []).get(sig(x))).push(x);
  const fee = rip.stops_paying.find((x) => x.id === rip.item);
  const yearly = (N[rip.item] || {}).annual_fee != null;           // a card's or membership's fee is yearly
  const cutLabel = fee && fee.annual_amount ? `CANCELLED · ${yearly ? money(fee.annual_amount) + '/YR' : money(fee.annual_amount / 12) + '/MO'}` : 'CANCELLED';
  const out = [...groups.values()].map((xs) => {
    const x = xs[0];
    const flip = (rip.flips_to_paid || []).find((f) => f.id === x.id);
    const paidVia = (r) => flip && flip.now_paid.find((p) => p.item === r[1]);
    return { target: xs.map((y) => shortName(y.name)).join(', '), routes: [
      ...x.remaining_routes.map((r) => paidVia(r)
        ? { kind: 'paid', label: `STAYS · NOW ONLY THIS PAID ROUTE · ${money(paidVia(r).annual_cost)}/YR`,
            via: [...(paidVia(r).via_product ? [paidVia(r).via_product] : []), ...r.slice(1, -1)].map(nm),
            ids: [...r, ...(paidVia(r).via_product ? [paidVia(r).via_product] : [])] }
        : r.length === 2
        ? { kind: 'paid', label: 'STAYS · YOU PAY FOR IT DIRECTLY', via: [], ids: r }
        : { kind: 'keep', label: `STAYS · VIA ${r.slice(1, -1).map(nm).join(' → ').toUpperCase()}`, via: r.slice(1, -1).map(nm), ids: r }),
      ...x.lost_routes.map((r) => ({ kind: 'cut', label: r.length === 2 || r[1] === rip.item ? cutLabel : `CANCELLED WITH ${nm(rip.item).toUpperCase()}`,
        via: (r.length > 2 && r[1] !== rip.item && !r.includes(rip.item) ? [rip.item] : []).concat(r.slice(1, -1)).map(nm), ids: r })),
    ] };
  });
  if (!out.length && rip.lost.length) {
    const used = rip.lost.filter((x) => x.you_use);
    const xs = used.length ? used : rip.lost;
    out.push({ target: xs.map((y) => shortName(y.name)).join(', '),
      routes: [{ kind: 'cut', label: 'GOES WITH IT', via: xs[0].lost_routes[0].slice(1, -1).map(nm), ids: xs[0].lost_routes[0] }] });
  }
  return out;
}
screens.ripple = async () => {
  const [best, hd] = await Promise.all([api('best_setup'), api('holdings')]);
  const RIPPLE_ITEMS = rippleItems(hd);
  let item = RIPPLE_ITEMS.includes(hashParams().get('product')) ? hashParams().get('product') : RIPPLE_ITEMS[0];
  const title = h('h1', { class: 'h1' });
  const body = h('div', { class: 'stack-lg' });
  const buttons = RIPPLE_ITEMS.map((id) => h('button', { type: 'button', class: 'toggle', 'aria-pressed': String(id === item),
    onclick: () => { item = id; fill(); } }, nm(id)));
  async function fill() {
    buttons.forEach((b, k) => b.setAttribute('aria-pressed', String(RIPPLE_ITEMS[k] === item)));
    history.replaceState(null, '', `#/cancel-ripple?product=${item}`);
    const rip = await api('cancel_ripple', { product: item });
    title.textContent = `If you cancel ${nm(item)}…`;
    const drop = best.drop.find((d) => d.item === item);
    const kept = best.kept_to_avoid_losing.find((k) => k.item === item);
    const guards = rip.still_covered.flatMap((x) => x.remaining_routes.flatMap((r) => r.slice(1, -1)))
      .map((id) => best.kept_to_avoid_losing.find((k) => k.item === id)).filter(Boolean);
    const usedLost = rip.lost.filter((x) => x.you_use);
    const flips = flipText(rip);
    const trip = rip.trip && (rip.trip.protections_lost.length || rip.trip.credits_lost.length) ? rip.trip : null;
    const tripName = trip ? eventLabel(N[trip.event]) : '';
    const tripText = trip ? [
      trip.protections_lost.length ? `loses ${listText(trip.protections_lost.map((x) => shortName(x.name)))}` : null,
      trip.credits_lost.length ? `${trip.protections_lost.length ? 'and ' : 'loses '}${plural(trip.credits_lost.length, 'credit')} that apply to it (${listText(trip.credits_lost.map((x) => shortName(x.name)))})` : null,
    ].filter(Boolean).join(', ') : '';
    const tips = [
      kept && (/^your only /.test(kept.why) ? `Best setup keeps ${nm(item)}. It's ${plain(kept.why)}.` : `Best setup keeps ${nm(item)}: ${keepWhy(kept.why)}.`),
      usedLost.length && `You use ${listText(usedLost.map((x) => `${shortName(x.name)} ${x.you_use}`))}, and ${usedLost.length > 1 ? 'they go' : 'it goes'} with ${nm(item)}.`,
      drop && drop.replace.length && `${cap(drop.replace.map((r) => plain(r.text)).join('; '))}, so ${nm(item)} saves ${money(drop.saving)}/yr.`,
      ...[...new Map(guards.map((g) => [g.item, g])).values()].map((g) => keepLine(nm(g.item), g.why)),
      !drop && !kept && best.drop.length && `Best setup (${GOALS[best.goal]}) drops ${listText(best.drop.map((d) => shortName(d.name)))} instead.`,
    ].filter(Boolean);
    const lostCard = (x) => h('div', { class: 'tile tile-lost' }, h('span', { class: 'tile-name' }, shortName(x.name)),
      h('span', { class: 'body' }, x.kind === 'Service'
        ? (x.you_use ? `You use it ${x.you_use}${x.last_used ? `, last on ${day(x.last_used)}` : ''}.` : 'Not used.') + ` Via ${x.lost_routes[0].slice(1, -1).map(nm).join(' → ')}.`
        : `A ${x.kind.toLowerCase()} from ${x.lost_routes[0].slice(1, -1).map(nm).join(' → ')}.`));
    const keptCard = (x) => {
      const f = (rip.flips_to_paid || []).find((y) => y.id === x.id);
      return h('div', { class: 'tile tile-kept' }, h('span', { class: 'tile-name' }, shortName(x.name)),
        h('span', { class: 'body' }, x.remaining_routes.map((r) => [shortName(me().name), ...r.slice(1).map(nm)].join(' → ')).join('; ')),
        f ? h('span', { class: 'body worse' }, `Now only the paid route: ${listText(f.now_paid.map((p) => `${nm(p.item)} ${money(p.annual_cost)}/yr`))}. The free route went with ${nm(item)}.`) : null);
    };
    const unknown = rip.unknown_costs.map(nm);
    body.replaceChildren(...[
      ...rippleRoutes(rip).map((g, k) => h('section', { 'aria-labelledby': `rt${k}`, class: 'card lg' },
        h('h2', { id: `rt${k}`, class: 'label' }, `Routes to ${g.target}`), renderRoute(g.routes, g.target))),
      flips.length ? h('p', { class: 'notice warn' }, h('strong', null, 'The duplicate flips. '),
        `${flips.map((f) => f.text).join('. ')}. Cancelling ${nm(item)} keeps the paid route and drops the free one.`) : null,
      trip ? h('p', { class: 'notice warn' }, h('strong', null, `Your ${tripName} (${day(trip.start)}) `), tripText, '. ',
        h('a', { href: '#/trip' }, `See the ${tripName}`)) : null,
      h('div', { class: 'ripple-cols' },
        h('section', { 'aria-labelledby': 'lost', class: 'card lg' }, h('h2', { id: 'lost', class: 'label lbl-lost' }, "You'd lose"),
          rip.lost.length ? rip.lost.map(lostCard) : h('p', { class: 'body' }, 'Nothing. Everything stays covered another way.')),
        h('section', { 'aria-labelledby': 'kept', class: 'card lg' }, h('h2', { id: 'kept', class: 'label lbl-kept' }, 'Still covered'),
          rip.still_covered.length ? rip.still_covered.map(keptCard) : h('p', { class: 'body' }, 'Nothing else covers what this gives you.')),
        h('section', { 'aria-labelledby': 'stop', class: 'card lg' }, h('h2', { id: 'stop', class: 'label' }, 'You stop paying'),
          h('span', { class: 'saving' }, `${money(rip.annual_saving)}/yr`),
          h('span', { class: 'body' }, rip.stops_paying.filter((x) => x.annual_amount).map((x) => `${shortName(x.name)} ${money(x.annual_amount)}/yr`).join(' + ')
            + (unknown.length ? `. Not in the data yet: the price of ${listText(unknown)}.` : '.')),
          sourceLine(rip.stops_paying.map((x) => x.id)))),
      tips.length ? h('p', { class: 'notice' }, h('strong', null, "Ember's tip: "), tips.join(' ')) : null,
      askBtn('Ask Ember about this', () => {
        const g = rippleRoutes(rip)[0] || { routes: [], target: nm(item) };
        return { q: `What happens if I cancel ${nm(item)}?`, tool: `cancel_ripple(product="${item}")`, target: g.target, routes: g.routes,
          a: [`You stop paying ${money(rip.annual_saving)}/yr${unknown.length ? ` (plus ${listText(unknown)}, whose price isn't in the data)` : ''}.`
              + (rip.still_covered.length ? ` ${listText(rip.still_covered.map((x) => shortName(x.name)))} stay${rip.still_covered.length === 1 ? 's' : ''} covered another way.` : ''),
            rip.lost.length ? `You'd lose ${listText(rip.lost.map((x) => shortName(x.name) + (x.you_use ? ` (you use it ${x.you_use})` : '')))}.` : 'Nothing you use goes away.',
            ...flips.map((f) => `${f.text}: the duplicate flips to the paid route.`),
            trip ? `Your ${tripName} ${tripText}.` : null,
            ...tips].filter(Boolean) };
      }),
      cypherBox({ file: 'q3_cancel_ripple', params: { item } }, flips.length ? { file: 'q1_duplicates' } : null,
        trip ? { file: 'q9_life_event', params: { event: trip.event } } : null),
    ].filter(Boolean));
    $('#status').textContent = `Showing what cancelling ${nm(item)} would change`;
  }
  await fill();
  return [
    head('Cancel ripple', title,
      h('p', { class: 'lede' }, 'Pick something you pay for or hold, cards and memberships included. Doubletake follows every route through it and shows what goes, what stays covered another way, and what you stop paying. Nothing is cancelled here.')),
    firstHint('ripple', 'each card draws the routes to what you\'d be affected by. A ', h('span', { class: 'lg-paid' }, 'dashed brick'), ' line goes with what you cancel, a ',
      h('span', { class: 'lg-keep' }, 'green'), ' one still covers you for free, and a ', h('span', { class: 'lg-paid' }, 'solid brick'), ' one is what you\'d still pay for. Pick another chip to try it.'),
    h('div', { class: 'toggles', role: 'group', 'aria-label': 'What to cancel' }, buttons),
    body,
  ];
};

const PROTECTION_KINDS = ['rental_car', 'phone', 'travel', 'purchase', 'extended_warranty', 'roadside'];
function dateRange(a, b) {
  if (!b || a === b) return day(a, { year: true });
  const [ya, yb] = [a.slice(0, 4), b.slice(0, 4)];
  if (ya === yb && a.slice(5, 7) === b.slice(5, 7)) return `${day(a)}–${Number(b.slice(8, 10))}, ${yb}`;
  return ya === yb ? `${day(a)} – ${day(b)}, ${yb}` : `${day(a, { year: true })} – ${day(b, { year: true })}`;
}
const the = (name) => /^the /i.test(name) ? name : 'the ' + name;
const catName = (id) => (N[id] && N[id].name) || String(id).replace(/_/g, ' ');
screens.trip = async () => {
  const [ev, wb] = await Promise.all([api('plan_event'), api('weekly_brief')]);
  if (!ev.start) {                            // no planned trip (e.g. your own setup): the nav hides Trip, a URL can still land here
    return [head('Plan a trip', h('h1', { class: 'h1' }, 'No trip planned in your graph yet.')),
      h('p', { class: 'notice' }, h('a', { href: '#/' }, 'Back to Home'))];
  }
  const E = N[ev.event] || { start: ev.start };
  const covered = await Promise.all(ev.categories.filter((c) => PROTECTION_KINDS.includes(c)).map((kind) => api('am_i_covered', { kind })));
  const prot = new Map(covered.flatMap((c) => c.covered).map((p) => [p.protection, p]));
  const away = daysBetween(wb.today, ev.start);
  const where = E.place || eventLabel(E);
  const ids = ev.checklist.flatMap((c) => [c.id, c.from_id]);

  const todoAsks = ev.use_before_it_resets.map((u) => ({ label: `Should I use the ${money(u.remaining)} ${shortName(u.name)} before ${day(u.by)}?`, ask: () => ({
    q: `Should I use the ${money(u.remaining)} left on my ${shortName(u.name)} before ${day(u.by)}?`, tool: `plan_event(event="${ev.event}")`, target: shortName(u.name),
    a: [`It resets ${day(u.by)}${u.by < ev.start ? `, ${plural(daysBetween(u.by, ev.start), 'day')} before you go` : ''}. ${money(u.remaining)} is left now; whatever you don't use by then is gone.`,
      `A fresh ${money(u.fresh_at_event)} is there for the trip, so using this one first doesn't cost you anything on the trip.`],
    routes: [{ kind: 'due', label: `RESETS ${day(u.by).toUpperCase()} · ${money(u.remaining)} LEFT`, via: [shortName(u.from)] }] }) }));
  // Pay with: one card per set of categories it covers
  const byCard = new Map();
  for (const [cat, card] of Object.entries(ev.pay_with).filter(([, c]) => c)) (byCard.get(card) || byCard.set(card, []).get(card)).push(cat);
  const paySections = [...byCard.entries()].map(([cardName, cats], k) => {
    const items = ev.checklist.filter((c) => c.from_name === cardName);
    const cardId = items[0] && items[0].from_id;
    const needPay = items.filter((c) => c.kind === 'Protection');
    const first = needPay.find((c) => (prot.get(c.id) || {}).requires) || needPay[0] || items[0];
    return h('section', { 'aria-labelledby': `pay${k}`, class: 'card lg' },
      h('div', { class: 'card-row' }, h('h2', { id: `pay${k}`, class: 'h2' }, `Pay with ${shortName(cardName)}`),
        h('span', { class: 'amount save' }, cats.length === ev.categories.length ? `Covers all ${ev.categories.length} trip categories` : `For ${listText(cats.map(catName))}`)),
      needPay.length ? h('p', { class: 'body' }, `Its ${listText(needPay.map((c) => shortName(c.name).toLowerCase()))} cover what you pay for with it.`
        + [...new Set(needPay.map((c) => (prot.get(c.id) || {}).requires).filter(Boolean))].map((r) => ` ${r}.`).join('')) : null,
      first ? renderRoute([
        { kind: 'plain', label: 'YOUR TRIP NEEDS', via: [eventLabel(E), cap(catName(first.category))], ids: [ev.event, first.category] },
        { kind: 'keep', label: 'YOUR CARD PROVIDES', via: [nm(cardId)], ids: first.route },
      ], shortName(first.name)) : null,
      sourceLine([cardId, ...needPay.map((c) => c.id)]),
      ...needPay.filter((c) => prot.get(c.id)).slice(0, 1).map((c) => {
        const p = prot.get(c.id);
        return askBtn(`Ask Ember: am I covered for ${catName(c.category)}?`, () => ({
          q: `Am I covered for ${catName(c.category)} in ${where}?`, tool: `am_i_covered(kind="${p.kind}")`, target: shortName(p.name),
          a: [`Yes. Your ${nm(p.product)} has ${shortName(p.name).toLowerCase()}${p.coverage ? `, ${p.coverage} coverage` : ''}${p.limit ? `, up to ${money(p.limit)}` : ''}.`,
            p.requires ? `It applies when you ${p.requires.replace(/^./, (x) => x.toLowerCase())}.` : null, p.conditions, p.notes],
          routes: [{ kind: 'keep', label: 'YOUR CARD PROVIDES', via: [nm(p.product)] }], ids: [c.id, p.product],
          follow: todoAsks.slice(0, 1) }));
      }),
      cypherBox({ file: 'q9_life_event', params: { event: ev.event } },
        ...[...new Set(needPay.map((c) => (prot.get(c.id) || {}).kind).filter(Boolean))].map((kind) => ({ file: 'q5_am_i_covered', params: { kind } }))));
  });

  // Do these first: use before it resets, activate, credits to use when booking, conditions to meet when paying
  const todo = [
    ...ev.use_before_it_resets.map((u) => {
      const c = ev.checklist.find((x) => x.name === u.name && x.from_name === u.from) || {};
      return { ask: todoAsks.find((t) => t.label.includes(shortName(u.name))), when: `By ${day(u.by)}`, due: true, sort: u.by, title: `Use the ${money(u.remaining)} left on your ${shortName(u.name)}`,
        body: `It resets ${day(u.by)}${u.by < ev.start ? `, ${plural(daysBetween(u.by, ev.start), 'day')} before you go` : ''}. A fresh ${money(u.fresh_at_event)} is there for the trip.`,
        bar: c.now ? [c.now.used, c.amount] : null };
    }),
    ...ev.activate_first.map((a) => ({ when: 'First', sort: '0', title: `Activate ${the(shortName(a.name))}`, body: `From ${shortName(a.from || a.from_name || '')}.` })),
    ...ev.checklist.filter((c) => c.kind === 'Credit' && c.now && !c.now.deadline).map((c) => ({ when: 'When booking', sort: '9',
      title: `Use ${the(shortName(c.name))}`, body: `${money(c.now.remaining)} ${PERIOD_WORD[c.at_event?.period] || PERIOD_WORD[node(c.id).period] ? 'per ' + (PERIOD_WORD[node(c.id).period] || '') : ''} from ${shortName(c.from_name)}${node(c.id).cap_per_year ? `, up to ${money(node(c.id).cap_per_year)} a year` : ''}.`, amount: money(c.now.remaining) })),
    ...ev.checklist.filter((c) => c.kind === 'Protection' && (prot.get(c.id) || {}).requires).map((c) => ({ when: 'When you pay', sort: '9z',
      title: prot.get(c.id).requires, body: `${shortName(c.name)}${prot.get(c.id).coverage ? `, ${prot.get(c.id).coverage}` : ''}.`, amount: `Up to ${money(c.amount)}` })),
  ].sort((a, b) => a.sort.localeCompare(b.sort));

  // Covered on this trip: protections and services, then credits as they'll stand at the trip
  const tile = (top, title, text, cls = '') => h('div', { class: 'card trip-tile ' + cls }, h('span', { class: 'label' }, top), h('span', { class: 'tile-name' }, title), text ? h('span', { class: 'body' }, text) : null);
  const coveredTiles = [
    ...ev.checklist.filter((c) => c.kind === 'Protection').map((c) => {
      const p = prot.get(c.id) || node(c.id);
      return tile(catName(c.category), `${p.coverage ? cap(p.coverage) + ', up' : 'Up'} to ${money(p.limit ?? c.amount)}`,
        [shortName(c.name) + '.', p.conditions ? cap(p.conditions) + '.' : '', p.notes || ''].filter(Boolean).join(' '));
    }),
    ...ev.checklist.filter((c) => c.kind === 'Service').map((c) => tile(catName(c.category), shortName(c.name), `Included with ${shortName(c.from_name)}.`)),
    ...ev.checklist.filter((c) => c.kind === 'Credit' && c.at_event && c.at_event.deadline).map((c) =>
      tile(catName(c.category), shortName(c.name), `${money(c.at_event.remaining)} available on the trip, use by ${day(c.at_event.deadline, { year: true })}.`)),
    ...ev.nothing_covers.map((cat) => tile('Not in your graph', cap(catName(cat)), 'Nothing you hold covers this trip category.', 'tile-gap')),
    ...ev.no_protection_for.filter((cat) => !ev.nothing_covers.includes(cat)).map((cat) => tile('No protection in your graph', cap(catName(cat)), `Perks apply to ${catName(cat)}, but nothing you hold protects it.`, 'tile-gap')),
  ];
  return [
    head(`Plan a ${E.kind || 'trip'} · ${plural(away, 'day')} away`,
      h('h1', { class: 'h1' }, `${where}, ${dateRange(ev.start, E.end)}`),
      h('p', { class: 'lede' }, `Doubletake followed your trip's categories (${listText(ev.categories.map(catName))}) through everything you hold. Here's what applies, what to do first, and which card to pay with.`),
      sourceLine(ids, { extra: 'confirm limits in the card\'s Guide to Benefits before you travel' }),
      await calendarButton()),
    paySections,
    todo.length ? h('section', { 'aria-labelledby': 'first', class: 'stack' }, h('h2', { id: 'first', class: 'h2' }, 'Do these first'),
      h('ol', { class: 'xlist' }, todo.map((t) => h('li', { class: 'xrow' },
        h('span', { class: 'todo-when' + (t.due ? ' due' : '') }, t.when),
        h('div', { class: 'xmain' }, h('span', { class: 'xname' }, t.title), h('span', { class: 'body' }, t.body), t.bar ? usageBar(...t.bar) : null),
        t.amount ? h('span', { class: 'xamount' }, t.amount) : null, t.ask ? askBtn('Ask Ember why', t.ask.ask) : null)))) : null,
    h('section', { 'aria-labelledby': 'covered', class: 'stack' }, h('h2', { id: 'covered', class: 'h2' }, 'Covered on this trip'),
      h('div', { class: 'tiles' }, coveredTiles)),
  ];
};

/* Intake. Without a model the browser can't read arbitrary text: for the sample guide only, the extraction below is
   fixed (what Ember extracts from that sentence). With a model (ember_status.llm, live server only), "Paste your own"
   sends the text to POST ember_extract, which returns propose_perks' answer. Either way propose_perks validates and
   asks, and confirm_perks writes only after "Save to my graph". */
const MAX_PASTE = 20000;
const SAMPLE_EXTRACTION = (text) => [{ type: 'Service', name: 'Gym membership at partner gyms', from: 'northwind_labs', category: 'gym', quote: text }];
const emberBubble = (...kids) => h('div', { class: 'ember-say' }, h('span', { class: 'orb-sm', 'aria-hidden': 'true' }), h('div', { class: 'bubble-ember' }, kids));
screens.intake = async () => {
  await loadEmberStatus();
  const live = !STATIC && EMBER && EMBER.llm;
  if (PERSON !== 'alex' && !live) {
    return [head('Add a benefits guide', h('h1', { class: 'h1' }, 'Paste it. Ember finds the overlaps.'),
      h('p', { class: 'lede' }, `The web demo's sample guide is from Northwind Labs, Alex's synthetic employer, so this screen runs on Alex's graph. ${isYou() ? 'With a model key (make serve with ANTHROPIC_API_KEY), paste your own guide here.' : `${shortName(me().name)} has no employer in the demo.`}`)),
      h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn', onclick: () => setPerson('alex') }, 'Switch to Alex'))];
  }
  const [sample, before, stakeBefore] = await Promise.all([api('sample_guide'), api('duplicates'), api('expiring', { days: 30 })]);
  const area = h('textarea', { id: 'guide', rows: '7', class: 'guide' });
  area.value = sample.text;
  const own = h('textarea', { id: 'own-guide', rows: '9', class: 'guide', maxlength: String(MAX_PASTE),
    placeholder: 'Paste a benefits guide, plan page or welcome email.' });
  const count = h('span', { class: 'fine', 'aria-live': 'polite' }, `0 / ${MAX_PASTE.toLocaleString('en-US')} characters`);
  own.addEventListener('input', () => { count.textContent = `${own.value.length.toLocaleString('en-US')} / ${MAX_PASTE.toLocaleString('en-US')} characters`; });
  const ownBtn = h('button', { type: 'button', class: 'btn', onclick: readOwn }, 'Ask Ember to read it');
  const flow = h('section', { 'aria-label': 'Ember', class: 'intake-flow', 'aria-live': 'polite' },
    h('div', { class: 'notice' }, "Ember's questions and the preview appear here."));
  let items = null, first = null;
  const readBtn = h('button', { type: 'button', class: 'btn', onclick: read }, 'Read it with Ember');
  function say(...els) { flow.replaceChildren(...els.flat().filter(Boolean)); }
  function fail(e) { say(h('p', { class: 'notice warn' }, `The API refused: ${e.message}`)); }
  async function read() {
    if (area.value.trim() !== sample.text.trim()) {
      return say(emberBubble("In the web demo I can only read the sample text. Paste this guide into Ember in Claude Code: it reads any guide, then asks before saving anything."));
    }
    items = SAMPLE_EXTRACTION(sample.text);
    try { first = await post('propose_perks', { items }); } catch (e) { return fail(e); }
    if (!first.ok) return say(h('p', { class: 'notice warn' }, first.errors.join(' ')));
    const it = items[0];
    const mapped = first.warnings.find((w) => /mapped to existing category/.test(w));
    const cat = mapped ? mapped.match(/existing category '([^']+)'/)[1] : it.category;
    const q = (first.questions || [])[0];
    if (!q) return preview(first, it, null);
    say(emberBubble(`I found a ${it.name.toLowerCase()} that ${nm(it.from)} covers (category: ${catName(cat)}). `,
        q.you_pay_for_it ? `You already pay for ${shortName(q.existing_name)}. ` : `You already use ${shortName(q.existing_name)}. `,
        h('strong', null, `Is your current ${shortName(q.existing_name).toLowerCase()} one of their partner gyms?`)),
      h('div', { class: 'actions indent' },
        h('button', { type: 'button', class: 'btn', onclick: () => yes(q) }, "Yes, it's a partner gym"),
        h('button', { type: 'button', class: 'btn ghost', onclick: () => preview(first, it, null) }, 'No')));
  }
  /* Live Intake: the model lists perks with the sentence each came from; the server drops any whose sentence isn't in
     the text, then proposes the rest (nothing is saved). Questions first, one at a time, then the preview. */
  async function readOwn() {
    const text = own.value.trim();
    if (!text) return say(emberBubble('Paste some text first.'));
    ownBtn.disabled = true;
    say(h('div', { class: 'ember-say' }, h('span', { class: 'orb-sm', 'aria-hidden': 'true' }),
      h('div', { class: 'bubble-ember loading-bubble' }, h('p', null, 'Ember is reading it…'))));
    let out;
    try { out = await post('ember_extract', { person: PERSON, text }); } catch (e) { ownBtn.disabled = false; return fail(e); }
    ownBtn.disabled = false;
    const notes = droppedNotes(out);
    if (!out.items.length) {
      if (out.already_in_graph.length) {
        return say(emberBubble(out.about ? `These are ${out.about.name} perks, which ${shortName(me().name)} already has. ` : '',
          `Everything I found is already in your graph: ${out.already_in_graph.map((x) => x.name).join(', ')}.`), notes);
      }
      return say(emberBubble("I didn't find any perks from your cards, plans or employer in that text."), notes);
    }
    if (!out.ok) return say(h('p', { class: 'notice warn' }, (out.proposal && out.proposal.errors || ['Ember could not propose these.']).join(' ')), notes);
    const pending = [...(out.proposal.questions || [])];
    const items = out.items.map((it) => ({ ...it }));
    let linked = false;
    const next = async () => {
      const q = pending.shift();
      if (!q) {
        if (!linked) return previewMany(out.proposal, items, notes, out);
        let p;
        try { p = await post('propose_perks', { items, person: PERSON }); } catch (e) { return fail(e); }
        if (!p.ok) return say(h('p', { class: 'notice warn' }, p.errors.join(' ')), notes);
        return previewMany(p, items, notes, out);
      }
      const it = items[q.item - 1];
      say(emberBubble(`I found ${it.name} from ${nm(it.from)}. `,
          q.you_pay_for_it ? `You already pay for ${shortName(q.existing_name)}. ` : `You already use ${shortName(q.existing_name)}. `,
          h('strong', null, `Is your current ${shortName(q.existing_name)} the same as this ${it.name.toLowerCase()}?`)),
        h('div', { class: 'actions indent' },
          h('button', { type: 'button', class: 'btn', onclick: () => { it.id = q.existing_id; linked = true; next(); } }, "Yes, it's the same"),
          h('button', { type: 'button', class: 'btn ghost', onclick: next }, 'No')));
    };
    next();
  }
  function droppedNotes(out) {
    const lines = [];
    const n = out.dropped_no_quote.length;
    if (n) lines.push(`${plural(n, 'item')} dropped: no matching sentence in your text.`);
    for (const d of out.dropped_invalid) lines.push(`Dropped ${d.name}: ${d.reason}`);
    if (out.dropped_over_limit) lines.push(`${plural(out.dropped_over_limit, 'more item')} not read: Ember lists at most 30 at a time.`);
    return lines.length ? h('ul', { class: 'fine warn-list' }, lines.map((l) => h('li', null, l))) : null;
  }
  /* "10 perks from AAA Plus: 2 protections, 4 discounts, 4 services. New categories: auto, insurance." No ids. */
  const TYPE_ORDER = ['Protection', 'Credit', 'Stipend', 'Discount', 'Service'];
  function plainSummary(p, items) {
    const froms = [...new Set(items.map((it) => it.from))];
    const counts = TYPE_ORDER.map((t) => [t, items.filter((it) => it.type === t).length]).filter(([, n]) => n)
      .map(([t, n]) => plural(n, t.toLowerCase()));
    const from = froms.length === 1 ? ` from ${nm(froms[0])}` : '';
    const cats = p.new_categories || [];
    return `${plural(items.length, 'perk')}${from}: ${counts.join(', ')}.`
      + (cats.length ? ` New ${cats.length === 1 ? 'category' : 'categories'}: ${cats.join(', ')}.` : '');
  }
  function previewMany(p, items, notes, out = {}) {
    const have = out.already_in_graph || [];
    say(h('div', { class: 'card lg proposal' },
      h('div', { class: 'label with-dot' }, h('span', { class: 'dot', 'aria-hidden': 'true' }), 'Proposed by Ember · not saved yet'),
      out.about ? h('p', { class: 'body about-held' },
        `These are ${out.about.name} perks, which ${shortName(me().name)} already has. Saving adds the ones missing from the graph.`) : null,
      h('div', { class: 'name strong-lg' }, 'From the text you pasted'),
      h('ul', { class: 'proposed-items' }, items.map((it) => h('li', null,
        h('strong', null, it.name), ` · ${it.type.toLowerCase()} from ${nm(it.from)}`,
        it.amount ? ` · ${money(it.amount)}${it.period ? ' ' + (PERIOD_WORD[it.period] ? 'per ' + PERIOD_WORD[it.period] : it.period) : ''}` : '',
        it.coverage ? ` · ${it.coverage === 'dispatch_only' ? 'dispatch only, you pay whoever comes' : it.coverage}` : '',
        h('p', { class: 'fine quote' }, `"${it.quote}"`)))),
      h('p', { class: 'body' }, plainSummary(p, items)),
      have.length ? h('p', { class: 'fine' }, `Already in your graph, not added again: ${have.map((x) => x.name).join(', ')}.`) : null,
      notes,
      h('details', { class: 'behind tech' }, h('summary', null, 'Technical details'),
        h('ul', { class: 'preview' }, p.preview.map((l) => h('li', null, l))),
        p.warnings.length ? h('ul', { class: 'fine warn-list' }, p.warnings.map((w) => h('li', null, w))) : null),
      h('p', { class: 'fine' }, 'Saving writes these perks to graph.rl with source=user and to private/user_perks.yaml on this computer. make reset removes them.'),
      h('div', { class: 'actions' },
        h('button', { type: 'button', class: 'btn', onclick: () => save(p) }, 'Save to my graph'),
        h('button', { type: 'button', class: 'btn ghost', onclick: () => say(h('div', { class: 'notice' }, 'Not saved. Nothing changed in your graph.')) }, 'Not now'))));
  }
  async function yes(q) {
    const it = { ...items[0], id: q.existing_id };
    let p;
    try { p = await post('propose_perks', { items: [it] }); } catch (e) { return fail(e); }
    if (!p.ok) return say(h('p', { class: 'notice warn' }, p.errors.join(' ')));
    preview(p, it, q);
  }
  function preview(p, it, linked) {
    const target = linked ? shortName(linked.existing_name) : it.name;
    const routes = [{ kind: 'new', label: 'PROPOSED BY EMBER · COVERED', via: [nm(it.from)], ids: [me().id, it.from] }];
    if (linked && linked.you_pay_for_it) routes.push({ kind: 'paid', label: 'YOU PAY FOR IT', via: [], ids: [me().id, linked.existing_id] });
    say(h('div', { class: 'card lg proposal' },
      h('div', { class: 'label with-dot' }, h('span', { class: 'dot', 'aria-hidden': 'true' }), 'Proposed by Ember · not saved yet'),
      h('div', { class: 'name strong-lg' }, linked ? `${nm(it.from)} covers your ${target}` : `${nm(it.from)} provides ${target}`),
      renderRoute(routes, target),
      h('ul', { class: 'preview' }, p.preview.map((l) => h('li', null, l))),
      p.warnings.length ? h('ul', { class: 'fine warn-list' }, p.warnings.map((w) => h('li', null, w))) : null,
      h('p', { class: 'fine' }, `Source: the guide you pasted, "${it.quote}"`),
      h('p', { class: 'fine' }, 'Saving writes these perks to graph.rl with source=user and to private/user_perks.yaml on this computer. make reset removes them.'),
      STATIC ? h('p', { class: 'notice' }, 'This is a static copy: it shows the flow but cannot save. Run make serve to try it for real.')
        : h('div', { class: 'actions' },
          h('button', { type: 'button', class: 'btn', onclick: () => save(p) }, 'Save to my graph'),
          h('button', { type: 'button', class: 'btn ghost', onclick: () => say(h('div', { class: 'notice' }, 'Not saved. Nothing changed in your graph.')) }, 'Not now'))));
  }
  /* "$360 → $900/yr": the new number in brick when it went up (more waste, more at stake), green when it went down. */
  function change(was, now, unit = '') {
    const cls = now > was ? 'worse' : now < was ? 'save' : null;
    return [money(was, { round: true }), ' → ', h('span', { class: cls }, `${money(now, { round: true })}${unit}`)];
  }
  async function save(p) {
    let c;
    try { c = await post('confirm_perks', { proposal_id: p.proposal_id }); } catch (e) { return fail(e); }
    if (!c.ok) return say(h('p', { class: 'notice warn' }, c.errors.join(' ')));
    cache.clear();
    await loadNodes();
    await loadNav(); renderNav('intake');
    const fresh = c.duplicates.paid.filter((d) => c.new_duplicates.includes(d.id));
    say(h('div', { class: 'card lg saved' },
      h('div', { class: 'label lbl-lost' }, fresh.length ? 'Saved · new duplicate found' : 'Saved'),
      h('div', { class: 'strong-xl' }, 'Paid twice: ', change(before.annual_waste_total, c.duplicates.annual_waste_total, '/yr')),
      c.expiring.at_stake_total !== stakeBefore.at_stake_total
        ? h('div', { class: 'strong-lg' }, 'Use it or lose it: ', change(stakeBefore.at_stake_total, c.expiring.at_stake_total)) : null,
      fresh.map((d) => h('p', { class: 'body' }, `You pay ${money(d.annual_waste)}/yr for ${shortName(d.name)}, which ${nm(d.keep.item)} covers. Enroll through ${nm(d.keep.item)} first, then cancel your own, so you're never without one.`)),
      c.warning ? h('p', { class: 'notice warn' }, c.warning) : null,
      h('a', { class: 'link-btn', href: '#/duplicates' }, 'See all duplicates')));
  }
  const ownCard = live ? h('section', { 'aria-labelledby': 'own-label', class: 'card lg intake-card' },
    h('label', { id: 'own-label', for: 'own-guide', class: 'name' }, 'Paste your own'), own,
    h('div', { class: 'actions' }, ownBtn, count),
    h('p', { class: 'fine' }, `Ember sends the text you paste to Anthropic (${EMBER.model}) to read it, with the ids of ${whose(me().name)} products and employer. Nothing is saved until you click Save to my graph.`)) : null;
  const sampleCard = PERSON === 'alex' ? h('section', { 'aria-labelledby': 'paste-label', class: 'card lg intake-card' },
    h('label', { id: 'paste-label', for: 'guide', class: 'name' }, 'Your benefits guide'), area, readBtn,
    h('p', { class: 'fine' }, `Demo text from ${sample.file}: Northwind Labs is a synthetic employer.`)) : null;
  return [
    head('Add a benefits guide', h('h1', { class: 'h1' }, 'Paste it. Ember finds the overlaps.'),
      h('p', { class: 'lede' }, 'Ember reads the text and proposes perks for your graph. Nothing is saved until you say yes, and it stays in a private file on this computer.'),
      h('p', { class: 'notice' }, live ? 'Try the sample, or paste your own: Ember reads it with the model.'
        : 'In the web demo, the sample text is pre-read. Ember in Claude Code reads any guide.')),
    h('div', { class: 'cols' },
      h('div', { class: 'main-col stack-md' }, sampleCard, ownCard),
      flow),
  ];
};

/* Build your setup (#/setup; docs/perkgraph-spec.md "Build your setup"). Live only: the static copy shows the screen
   with "Run locally to build your own". Four parts, each shown once the one before has an answer: 1 pick what you
   have (setup_catalog: searchable, grouped; a phone plan's add-ons and a pick-one perk asked under the item),
   2 how often you use each service your picks give you, 3 (optional) how much of each yearly credit you used,
   4 a preview (setup_person dry_run) and "Save my setup". Saving makes You the person on screen. */
const FREQ_WORDS = [['daily', 'Daily'], ['weekly', 'Weekly'], ['monthly', 'Monthly'], ['rarely', 'Rarely'], ['never', 'Never']];
const CREDIT_WORDS = [['none', 'None'], ['some', 'Some'], ['all', 'All']];
const priceText = (pr) => (!pr ? '' : pr.annual != null ? `${money(pr.annual)}/yr` : pr.monthly != null ? `${money(pr.monthly)}/mo` : '');
const PRIVACY = ['Your setup stays in graph.rl on this computer (and in private/user_perks.yaml, so make graph keeps it). ',
  'Nothing is sent anywhere. Ember\'s model chat is separate: it runs only if you start make serve with a key, and only when you ask it something. ',
  'Doubletake keeps only which products you have and how often you use them: no account numbers, balances or personal details.'];
function setupLink() {
  const has = PEOPLE.some((p) => p.id === YOU);
  if (has && !isYou()) return h('button', { type: 'button', class: 'btn ghost', onclick: () => setPerson(YOU) }, 'Switch to your setup');
  return h('a', { class: 'btn ghost', href: '#/setup' }, isYou() ? 'Edit your setup' : 'Use your own setup');
}
/* One row of pill-shaped radio buttons (real radios: arrow keys move, a label makes the whole pill a 44px target). */
function radioRow(name, options, value, onchange, label) {
  return h('div', { class: 'seg', role: 'radiogroup', 'aria-label': label }, options.map(([v, text]) => {
    const input = h('input', { type: 'radio', name, value: v, checked: v === value, onchange: () => onchange(v) });
    return h('label', { class: 'seg-opt' }, input, h('span', null, text));
  }));
}
screens.setup = async () => {
  const has = PEOPLE.some((p) => p.id === YOU);
  const header = head('Build your setup', h('h1', { class: 'h1' }, has ? 'Your setup' : 'See every screen for your own setup'),
    h('p', { class: 'lede' }, 'Pick the cards, phone plan, memberships and subscriptions you have, say how often you use what they give you, and Doubletake adds you to the graph. Then Home, Paid twice, Use it or lose it, Keep or cancel, Cancel ripple and Your graph are about you.'),
    h('p', { class: 'notice' }, h('strong', null, 'Private by design. '), ...PRIVACY));
  if (STATIC) {
    return [header, h('p', { class: 'notice warn' }, 'Run locally to build your own: clone the repo, run ', h('code', null, 'make serve'),
      ' and open this screen. This published copy only shows the synthetic demo people.')];
  }
  const cat = await api('setup_catalog');
  const items = new Map(cat.groups.flatMap((g) => g.items.map((i) => [i.id, { ...i, group: g.key }])));
  const cur = cat.current || {};
  const picked = new Map();                                    // id -> {add_ons: Set, choices: {}}
  for (const raw of cur.items || []) {
    const it = typeof raw === 'string' ? { id: raw } : raw;
    if (items.has(it.id)) picked.set(it.id, { add_ons: new Set(it.add_ons || []), choices: { ...(it.choices || {}) } });
  }
  const uses = { ...(cur.uses || {}) }, credits = { ...(cur.credits || {}) };
  const nameIn = h('input', { id: 'setup-name', type: 'text', class: 'ember-input setup-input', maxlength: '30', value: cur.name || '', placeholder: 'You',
    autocomplete: 'off', oninput: () => schedule() });

  // 1. Pick what you have
  const search = h('input', { id: 'setup-search', type: 'search', class: 'ember-input setup-input setup-search', placeholder: 'Search, e.g. Sapphire, Verizon, Netflix',
    autocomplete: 'off', oninput: () => filter() });
  const count = h('p', { class: 'fine', 'aria-live': 'polite' });
  const groupEls = cat.groups.filter((g) => g.items.length).map((g) => {
    const rows = g.items.map((it) => {
      const extra = h('div', { class: 'setup-extra' });
      const box = h('input', { type: 'checkbox', id: `pick-${it.id}`, checked: picked.has(it.id), onchange: () => {
        if (box.checked) {
          if (g.key === 'phone' || g.key === 'employer') {             // one phone plan, one employer
            for (const other of g.items) if (other.id !== it.id && picked.has(other.id)) {
              picked.delete(other.id); const b = $(`#pick-${CSS.escape(other.id)}`); if (b) b.checked = false;
            }
          }
          picked.set(it.id, { add_ons: new Set(), choices: {} });
        } else picked.delete(it.id);
        drawExtras(); refresh();
      } });
      const label = h('label', { for: `pick-${it.id}`, class: 'setup-pick' }, box,
        h('span', { class: 'setup-pick-name' }, shortName(it.name), it.synthetic ? h('span', { class: 'fine' }, ' · synthetic demo employer') : null),
        priceText(it.price) ? h('span', { class: 'fine setup-price' }, priceText(it.price)) : null);
      return { it, el: h('li', { class: 'setup-row', 'data-name': `${it.name} ${it.id}`.toLowerCase() }, label, extra), extra };
    });
    return { g, rows, el: h('fieldset', { class: 'setup-group' }, h('legend', { class: 'label' }, g.label), h('ul', { class: 'setup-list' }, rows.map((r) => r.el))) };
  });
  function drawExtras() {                                        // add-ons and pick-one choices under a picked item
    for (const { rows } of groupEls) for (const { it, extra } of rows) {
      const p = picked.get(it.id);
      if (!p || (!it.add_ons.length && !it.choices.length)) { extra.replaceChildren(); continue; }
      extra.replaceChildren(
        it.add_ons.length ? h('fieldset', { class: 'setup-sub' }, h('legend', { class: 'strong-sm' }, 'Which add-ons did you take?'),
          it.add_ons.map((a) => {
            const b = h('input', { type: 'checkbox', id: `addon-${it.id}-${a.id}`, checked: p.add_ons.has(a.id),
              onchange: () => { if (b.checked) p.add_ons.add(a.id); else p.add_ons.delete(a.id); refresh(); } });
            return h('label', { for: b.id, class: 'setup-pick sub' }, b, h('span', { class: 'setup-pick-name' }, shortName(a.name)),
              h('span', { class: 'fine setup-price' }, `${money(a.monthly)}/mo`));
          })) : null,
        ...it.choices.map((c) => h('fieldset', { class: 'setup-sub' }, h('legend', { class: 'strong-sm' }, 'Which did you choose?'),
          radioRow(`choice-${it.id}-${c.group}`, c.options.map((o) => [o, shortName(cat.services[o] || o)]), p.choices[c.group],
            (v) => { p.choices[c.group] = v; refresh(); }, `${shortName(it.name)}: which did you choose?`))));
    }
  }
  function filter() {
    const q = search.value.trim().toLowerCase();
    for (const { rows, el } of groupEls) {
      let shown = 0;
      for (const r of rows) { const on = !q || r.el.dataset.name.includes(q) || picked.has(r.it.id); r.el.hidden = !on; shown += on; }
      el.hidden = !shown;
    }
  }

  // 2 and 3: built from the picks
  const usesBox = h('div', { class: 'stack-sm' }), creditsBox = h('div', { class: 'stack-sm' });
  const part2 = h('section', { class: 'card lg stack-sm', 'aria-labelledby': 'setup-2' },
    h('h2', { id: 'setup-2', class: 'h2' }, '2 · How often do you use these?'),
    h('p', { class: 'body' }, "One row for each service your picks give you. Leave one blank if you're not sure: it counts as not used."), usesBox);
  const part3 = h('section', { class: 'card lg stack-sm', 'aria-labelledby': 'setup-3' },
    h('h2', { id: 'setup-3', class: 'h2' }, '3 · Used any of it this year?'),
    h('p', { class: 'body' }, 'Optional. Yearly credits and stipends only: "Some" counts as about half. Monthly and half-year credits show as "no use logged".'), creditsBox);
  function givenServices() {
    const out = new Map();                                       // service id -> the names of what gives it
    for (const [id, p] of picked) {
      const it = items.get(id);
      const add = (s, via) => (out.get(s) || out.set(s, []).get(s)).push(via);
      it.gives.forEach((s) => add(s, shortName(it.name)));
      for (const a of p.add_ons) { const t = items.get(a); (t ? t.gives : [a]).forEach((s) => add(s, shortName(it.name))); }
      Object.values(p.choices).forEach((s) => add(s, shortName(it.name)));
    }
    return out;
  }
  function yearlyCredits() { return [...picked.keys()].flatMap((id) => items.get(id).credits); }

  // 4. Preview and save
  const preview = h('div', { class: 'stack-sm', 'aria-live': 'polite' });
  const save = h('button', { type: 'button', class: 'btn', disabled: true }, has ? 'Save changes' : 'Save my setup');
  const msg = h('p', { class: 'fine', 'aria-live': 'polite' });
  const part4 = h('section', { class: 'card lg stack-sm', 'aria-labelledby': 'setup-4' },
    h('h2', { id: 'setup-4', class: 'h2' }, '4 · Preview, then save'),
    h('div', { class: 'stack-xs setup-name' }, h('label', { for: 'setup-name', class: 'strong-sm' }, 'A nickname for the person switcher (optional)'), nameIn),
    preview, h('div', { class: 'actions' }, save, has ? h('button', { type: 'button', class: 'btn ghost', onclick: removeIt }, 'Remove my setup') : null), msg);
  const body = () => ({ name: nameIn.value.trim() || null,
    items: [...picked].map(([id, p]) => (p.add_ons.size || Object.keys(p.choices).length ? { id, add_ons: [...p.add_ons], choices: p.choices } : id)),
    uses: Object.fromEntries(Object.entries(uses).filter(([k, v]) => v && givenServices().has(k))),
    credits: Object.fromEntries(Object.entries(credits).filter(([k, v]) => v && yearlyCredits().includes(k))) });
  let timer = null, seq = 0;
  function schedule() { clearTimeout(timer); timer = setTimeout(runPreview, 250); }
  async function runPreview() {
    const n = ++seq;
    if (!picked.size) { preview.replaceChildren(h('p', { class: 'body' }, 'Pick at least one thing you have.')); save.disabled = true; return; }
    try {
      const r = await post('setup_person', { ...body(), dry_run: true });
      if (n !== seq) return;
      if (!r.ok) { preview.replaceChildren(h('p', { class: 'notice warn' }, r.errors.join(' '))); save.disabled = true; return; }
      preview.replaceChildren(h('p', { class: 'strong-lg' }, r.preview),
        h('ul', { class: 'setup-lines body' }, r.lines.map((l) => h('li', null, cap(plain(l))))));
      save.disabled = false;
    } catch (e) { if (n === seq) { preview.replaceChildren(h('p', { class: 'notice warn' }, e.message)); save.disabled = true; } }
  }
  save.onclick = async () => {
    save.disabled = true; msg.textContent = 'Saving to graph.rl…';
    try {
      const r = await post('setup_person', body());
      if (!r.ok) { msg.textContent = r.errors.join(' '); save.disabled = false; return; }
      msg.textContent = r.warning || 'Saved. Opening your Home…';
      PEOPLE = []; savePerson(YOU);
      const u = new URL(location.href); u.searchParams.delete('person'); u.hash = '#/'; history.replaceState(null, '', u);
      render();
    } catch (e) { msg.textContent = e.message; save.disabled = false; }
  };
  async function removeIt() {
    if (!confirm('Remove your setup from graph.rl? The demo people stay. You can build it again any time.')) return;
    try {
      await post('remove_setup', {});
      PEOPLE = []; savePerson(API_DEFAULT);
      const u = new URL(location.href); u.searchParams.delete('person'); history.replaceState(null, '', u);
      render();
    } catch (e) { msg.textContent = e.message; }
  }

  function refresh() {
    const svc = givenServices(), cr = yearlyCredits();
    count.textContent = picked.size ? `${plural(picked.size, 'thing')} picked.` : 'Nothing picked yet.';
    part2.hidden = !svc.size;
    usesBox.replaceChildren(...[...svc].sort((a, b) => (cat.services[a[0]] || a[0]).localeCompare(cat.services[b[0]] || b[0])).map(([sid, via]) =>
      h('div', { class: 'setup-use' }, h('div', { class: 'setup-use-name' }, h('span', { class: 'strong-sm' }, shortName(cat.services[sid] || sid)),
        h('span', { class: 'fine' }, ` · from ${listText([...new Set(via)])}`)),
      radioRow(`use-${sid}`, FREQ_WORDS, uses[sid], (v) => { uses[sid] = v; schedule(); }, `How often do you use ${shortName(cat.services[sid] || sid)}?`))));
    part3.hidden = !cr.length || !svc.size && !cr.length;
    creditsBox.replaceChildren(...cr.map((cid) => {
      const c = cat.credits[cid];
      const opts = c.needs_activation ? [['not_activated', 'Not activated yet'], ...CREDIT_WORDS] : CREDIT_WORDS;
      return h('div', { class: 'setup-use' }, h('div', { class: 'setup-use-name' }, h('span', { class: 'strong-sm' }, shortName(c.name)),
        h('span', { class: 'fine' }, ` · ${money(c.amount)} a year from ${shortName((items.get(c.from) || {}).name || c.from)}`)),
        radioRow(`credit-${cid}`, opts, credits[cid], (v) => { credits[cid] = v; schedule(); }, `How much of ${shortName(c.name)} did you use this year?`));
    }));
    part4.hidden = !picked.size;
    schedule();
  }
  drawExtras(); refresh();
  return [header,
    h('section', { class: 'card lg stack-sm', 'aria-labelledby': 'setup-1' },
      h('h2', { id: 'setup-1', class: 'h2' }, '1 · Pick what you have'),
      h('label', { for: 'setup-search', class: 'strong-sm' }, 'Search'), search, count,
      h('div', { class: 'setup-groups' }, groupEls.map((x) => x.el))),
    part2, part3, part4];
};

const GOALS = { save_most: 'Save the most', keep_favorites: 'Keep my favorites', travel: 'Travel-heavy', fewest_products: 'Fewest products' };
const numberWord = (n) => ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'][n] || String(n);
function shortSources(ids) {
  const { links, notes } = sources(ids);
  const hosts = [...new Set(links.map((l) => host(l.url) + (l.third_party ? THIRD_PARTY : '')))];
  const range = asOfSpan(links.map((l) => l.as_of));
  return 'Source: ' + [...hosts, ...notes].join(', ') + (range ? ' · ' + range : '');
}
/* The Cypher behind a finding card: a closed "Cypher" toggle that, when opened, loads each query file (query_text,
   exported for every file), shows the parameters this card used, the query with its MATCH lines highlighted, and the
   relate CLI line that runs it on graph.rl. CYPHER_PARAMS lists each file's $parameters in order;
   tests/test_web.py checks it against queries/*.cypher. person and today are filled in here. */
const CYPHER_PARAMS = {
  q1_duplicates: ['person'],
  q2_unused_expiring: ['person', 'today', 'days'],
  q3_cancel_ripple: ['person', 'item'],
  q4_best_setup: ['person', 'today'],
  q5_am_i_covered: ['person', 'kind'],
  q6_product_value: ['person', 'item', 'today'],
  q7_keep_or_cancel: ['person', 'today'],
  q8_what_if: ['person', 'add', 'today'],
  q9_life_event: ['person', 'event', 'today'],
};
const CYPHER_WHAT = {
  q1_duplicates: 'every route from you to each service, two or more of them = paid twice',
  q2_unused_expiring: 'each credit and stipend, its period, deadline and what you used',
  q3_cancel_ripple: 'every route through the item: what goes, what another route still covers',
  q4_best_setup: 'the services you use and every route to each, so a drop never cuts the last one',
  q5_am_i_covered: 'protections of one kind, their limits and what they require',
  q6_product_value: 'what one product gives you that you use, against its fee',
  q7_keep_or_cancel: 'one row per reason (fee, perk, credit), each with its route',
  q8_what_if: 'today\'s routes plus what a change would add, for the before/after',
  q9_life_event: 'from the trip\'s categories, up to 3 hops to the perks that apply',
};
let TODAY = null;                                                  // demo today, from weekly_brief (per person)
async function demoToday() {
  if (!TODAY || TODAY.person !== PERSON) TODAY = { person: PERSON, day: (await api('weekly_brief')).today };
  return TODAY.day;
}
function cliArg(k, v) {
  const bare = typeof v === 'number' || (typeof v === 'string' && /^[a-z_][a-z0-9_]*$/.test(v));
  return `--param ${bare ? `${k}=${v}` : `'${k}=${JSON.stringify(v)}'`}`;
}
function cypherBox(...specs) {
  specs = specs.filter(Boolean);
  if (!specs.length) return null;
  const body = h('div', { class: 'stack-sm' }, h('p', { class: 'fine' }, 'Loading the query…'));
  let loaded = false;
  async function load() {
    if (loaded) return;
    loaded = true;
    const today = await demoToday();
    const parts = await Promise.all(specs.map(async ({ file, params = {} }) => {
      const q = await api('query_text', { file });
      if (!q.found) return h('p', { class: 'fine' }, `queries/${file}.cypher is missing.`);
      const all = { person: PERSON, today, ...params };
      const names = CYPHER_PARAMS[file] || [];
      const values = names.map((k) => [k, all[k]]);
      const cli = ['relate --database ./graph.rl --read-only --mode table', ...values.map(([k, v]) => cliArg(k, v)),
        `"$(cat ${q.file})"`].join(' ');
      const copy = h('button', { type: 'button', class: 'btn ghost sm', onclick: async () => {
        try { await navigator.clipboard.writeText(cli); copy.textContent = 'Copied'; }
        catch { const r = document.createRange(); r.selectNodeContents(line); getSelection().removeAllRanges(); getSelection().addRange(r); copy.textContent = 'Selected: press Ctrl/⌘ C'; }
        setTimeout(() => { copy.textContent = 'Copy'; }, 2000);
      } }, 'Copy');
      const line = h('code', { class: 'cli-line' }, cli);
      const isMatch = (l) => /^\s*(OPTIONAL\s+)?MATCH\b/.test(l);
      return h('div', { class: 'stack-xs' },
        h('p', { class: 'strong-sm' }, q.file, h('span', { class: 'fine' }, ` · ${CYPHER_WHAT[file] || ''}`)),
        h('p', { class: 'fine mono' }, values.map(([k, v]) => `$${k} = ${JSON.stringify(v)}`).join(' · ')),
        h('pre', { class: 'cypher-text', tabindex: '0', 'aria-label': `${q.file}; MATCH lines highlighted` },
          q.cypher.trim().split('\n').map((l) => [isMatch(l) ? h('mark', null, l) : /^\s*\/\//.test(l) ? h('span', { class: 'cm' }, l) : l, '\n'])),
        h('p', { class: 'fine' }, 'Run it yourself from a clone of the repo (Relate 1.5.0 CLI):'),
        h('div', { class: 'cli' }, line, copy));
    }));
    body.replaceChildren(...parts, h('p', { class: 'fine' }, 'The page, the MCP tools and Ember run these same files on graph.rl through the Doubletake API; Python then sorts, sums and words the rows.'));
    for (const pre of body.querySelectorAll('pre.cypher-text')) {     // open at the first MATCH, past the comments
      const m = pre.querySelector('mark');
      // pre is position: relative, so the mark's offsetTop is measured inside it
      if (m) requestAnimationFrame(() => { pre.scrollTop = Math.max(0, m.offsetTop - 28); });
    }
  }
  const n = new Set(specs.map((x) => x.file)).size;         // the file names are inside; the toggle says what it is
  const box = h('details', { class: 'behind cypher' }, h('summary', null, 'Cypher',
    h('span', { class: 'fine' }, ` · the ${n > 1 ? `${numberWord(n)} graph queries` : 'graph query'} behind this`)), body);
  box.addEventListener('toggle', () => { if (box.open) load().catch((e) => { body.textContent = `Couldn't load the query: ${e.message}`; }); });
  return box;
}
/* "Add to calendar" (web/ics.js): every deadline the API returns (lapses in the next 30 days, resets up to 120 days,
   renewals within a year, the trip) as one .ics, made in the browser, so it works on the static copy too. */
async function calendarData() {
  const [soon, later, ren, trip] = await Promise.all([api('expiring', { days: 30 }), api('expiring', { days: 120 }),
    api('renewals', { days: 365 }), api('plan_event')]);
  const who = me();
  return deadlineEvents({ person: { id: who.id, name: who.name }, nodes: N, addOns: ADD, soon, later, renewals: ren.items, trip });
}
async function calendarButton() {
  const events = await calendarData();
  const who = me();
  const kinds = ['lapse', 'reset', 'renewal', 'event'].filter((k) => events.some((e) => e.uid.startsWith(k + '-')));
  const words = { lapse: 'lapses', reset: 'resets', renewal: 'renewals', event: 'the trip' };
  const btn = h('button', { type: 'button', class: 'btn ghost', onclick: () => {
    const text = toICS(events, { calName: `Doubletake: ${shortName(who.name)}'s deadlines` });
    const url = URL.createObjectURL(new Blob([text], { type: 'text/calendar;charset=utf-8' }));
    const a = h('a', { href: url, download: `perkgraph-${who.id}-deadlines.ics` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    $('#status').textContent = `Downloaded ${plural(events.length, 'deadline')} as a calendar file`;
  } }, 'Add to calendar');
  return h('div', { class: 'cal' }, btn,
    h('span', { class: 'fine' }, `${plural(events.length, 'deadline')} (${listText(kinds.map((k) => words[k] || k))}) as an .ics file. Each names its path and source.`));
}
/* Ember's launcher on the Summary: a 44px orb ("Ask Ember") that opens the Ember panel with an intro. On the first
   Summary of a browser session (wide screens only) the orb also carries a nudge bubble. A fixed bubble covers whatever
   scrolls under it, so it collapses to the orb after 8 s, on the first scroll or on close, whichever comes first, and
   is never shown again that session. sessionStorage can throw (blocked storage, some private modes): then it's
   remembered for this page load only. */
const NUDGE_KEY = 'perkgraph.ember-nudge';
const NUDGE_MS = 8000;
let nudgeSeenHere = false;
function nudgeSeen() {
  try { return nudgeSeenHere || sessionStorage.getItem(NUDGE_KEY) != null; } catch { return nudgeSeenHere; }
}
function markNudge(value) {
  nudgeSeenHere = true;
  try { sessionStorage.setItem(NUDGE_KEY, value); } catch { /* remembered in memory only */ }
}
const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const EMBER_INTRO = {
  a: ["I'm Ember. I answer only from your graph, and every finding I give you comes with the path that proves it.",
      ['Got a benefits guide from work? ', h('a', { href: '#/add-guide' }, 'Add a benefits guide'),
       " and I'll check it for overlaps with what you already have."]],
};
function emberFab() {
  const show = !nudgeSeen() && !matchMedia('(max-width: 760px)').matches;     // narrow screens: the orb only
  if (show) markNudge('shown');
  let up = show, timer = null, y0 = 0;                     // up: the bubble is showing
  const orb = h('button', { type: 'button', class: 'orb', 'aria-label': 'Ask Ember',
    onclick: (ev) => { collapse(); openEmber(EMBER_INTRO, ev.currentTarget); } },
    h('span', { class: 'core' }), h('span', { class: 's1' }), h('span', { class: 's2' }), h('span', { class: 's3' }));
  if (!show) return h('div', { class: 'ember-fab' }, orb);

  const onScroll = () => { if (Math.abs(window.scrollY - y0) > 8) collapse('scrolled'); };   // not a reset to the top
  const bubble = h('div', { class: 'bubble', role: 'note' },
    h('a', { href: '#/add-guide' }, "Got a benefits guide from work? Paste it and I'll check for overlaps."),
    h('button', { type: 'button', class: 'bubble-close', 'aria-label': "Dismiss Ember's tip",
      onclick: () => { collapse('dismissed'); orb.focus(); } }, '✕'));
  function collapse(why) {
    if (!up) return;                                        // already collapsed
    up = false;
    clearTimeout(timer); timer = null;
    window.removeEventListener('scroll', onScroll);
    if (why) markNudge(why);
    const hadFocus = bubble.contains(document.activeElement);
    if (reducedMotion() || !bubble.isConnected) bubble.remove();
    else {
      bubble.classList.add('leaving');
      bubble.addEventListener('transitionend', () => bubble.remove(), { once: true });
      setTimeout(() => bubble.remove(), 400);               // in case transitionend never fires
    }
    if (hadFocus && orb.isConnected) orb.focus();
  }
  // The bubble, its 8 s and the scroll baseline wait for the tour (open, or about to open on first load) to close.
  bubble.style.display = 'none';
  afterTour(() => {
    if (!up) return;
    bubble.style.display = '';
    y0 = window.scrollY;                                    // the page (window) is what scrolls under the bubble
    timer = setTimeout(() => collapse('timed out'), NUDGE_MS);
    window.addEventListener('scroll', onScroll, { passive: true });
  });
  return h('div', { class: 'ember-fab' }, bubble, orb);
}

/* Onboarding tour: four steps, once per browser (localStorage pg_tour_done, in try/catch: blocked storage means once
   per page load): '1' when finished, 'skipped' when closed early. Until it's finished, Home shows "New here? Take the
   1-minute tour" (tourLink). "How it works" in the sidebar reopens it. A modal <dialog>: the page behind is inert, Tab cycles
   inside the card, Esc skips, and focus returns to where it was (the page heading, or "How it works"). The Ember
   nudge waits for it to close (afterTour). */
const TOUR_KEY = 'pg_tour_done';
let tourDoneHere = false, tourDialog = null, scrollToWhatIf = false;
let tourDue = null;                                         // first load, before showTour decides: null = not yet
const tourWaiters = [];
let tourFinishedHere = false;
function tourDone() {
  try { return tourDoneHere || localStorage.getItem(TOUR_KEY) != null; } catch { return tourDoneHere; }
}
function tourFinished() {
  try { return tourFinishedHere || localStorage.getItem(TOUR_KEY) === '1'; } catch { return tourFinishedHere; }
}
function markTour(finished) {
  tourDoneHere = true;
  if (finished) tourFinishedHere = true;
  try { if (finished || localStorage.getItem(TOUR_KEY) !== '1') localStorage.setItem(TOUR_KEY, finished ? '1' : 'skipped'); }
  catch { /* remembered for this page load only */ }
  if (finished) document.querySelectorAll('.tour-link').forEach((x) => x.remove());
}
/* Home's "New here? Take the 1-minute tour", until the tour has been finished once. */
function tourLink() {
  if (tourFinished()) return null;
  return h('p', { class: 'tour-link' }, h('button', { type: 'button', class: 'link-btn how-btn',
    onclick: (e) => showTour({ force: true, returnTo: e.currentTarget }) }, 'New here? Take the 1-minute tour'));
}
/* The tour's last step: the sidebar grouped by the question each screen answers, one line each. */
const TOUR_MAP = [
  ['What do I do now?', [['home', 'Your top finding, and where to look first.'], ['summary', 'Every move and deadline, in date order.']]],
  ['Where am I wasting money?', [['duplicates', 'Things you get two ways, one of them paid.'], ['keep', 'What each thing costs, against what it\'s worth to you.'],
    ['ripple', 'What goes, and what stays, if you cancel one thing.']]],
  ["What's about to lapse?", [['useit', 'Credits and stipends that reset soon.'], ['trip', 'Which card to pay with, and what to use before you go.']]],
  ['See the connections', [['graph', 'Every source and what it gives you, drawn as lines.']]],
  ['Add my own', [['setup', 'Pick your own cards, plan and subscriptions, and see every screen for you.'],
    ['intake', 'Paste a benefits guide. Ember proposes perks; nothing is saved until you say yes.']]],
];
function afterTour(fn) {
  if (tourDialog || (tourDue ?? !tourDone())) tourWaiters.push(fn); else fn();
}
function showTour({ force = false, returnTo = null } = {}) {
  if (tourDialog) return;
  tourDue = false;
  if (!force && tourDone()) { tourWaiters.splice(0).forEach((fn) => fn()); return; }
  const name = shortName(me().name);
  let step = 0, done = false;
  const example = h('div', { class: 'tour-example' });
  const emberLine = h('p', null, "Ask me why any number is what it is. I answer only from your graph, with the path behind it.");
  const finish = (then, finished = step === STEPS.length - 1) => {   // once, however it closes
    if (done) return;
    done = true; markTour(finished);
    if (dlg.open) dlg.close();
    dlg.remove(); tourDialog = null;
    tourWaiters.splice(0).forEach((fn) => fn());
    const h1 = $('#main h1');
    if (returnTo && document.contains(returnTo)) returnTo.focus();
    else if (h1) { h1.setAttribute('tabindex', '-1'); h1.focus(); }
    if (then) then();
  };
  const whatIf = () => finish(() => {
    if (hashPath() === '#/') { const w = $('#whatif'); if (w) w.scrollIntoView({ block: 'start' }); }
    else { scrollToWhatIf = true; location.hash = '#/'; }
  }, true);
  const STEPS = [
    { title: 'Every number has a path', body: [h('p', null, `Each finding traces back through ${whose(name)} graph: who holds what, what it includes, and where it costs money. Green is the route you keep; red is the one you pay for twice.`), example] },
    { title: 'Ask Ember why', body: [h('p', null, 'Ember is the agent behind Doubletake. "Ask Ember why" on any finding opens the answer with the path and the tool that produced it.'),
      h('div', { class: 'tour-ember' }, h('span', { class: 'orb-xs', 'aria-hidden': 'true' }), h('div', { class: 'bubble-ember' }, emberLine))] },
    { title: 'Try another person, or a what-if', body: [h('p', null, 'Three synthetic demo people, built from real, cited prices. Or see what changes if you add or drop something.'),
      h('div', { class: 'tour-chips' }, PEOPLE.map((p) => h('button', { type: 'button', class: 'chip-btn', 'aria-pressed': String(p.id === PERSON),
        onclick: () => finish(() => setPerson(p.id), true) }, shortName(p.name))),
        h('button', { type: 'button', class: 'chip-btn chip-whatif', onclick: whatIf }, 'What if…'))] },
    { title: 'Find your way', body: [h('p', null, 'The sidebar, by the question each screen answers.'),
      h('div', { class: 'tour-map' }, TOUR_MAP.map(([q, items]) => {
        const rows = items.map(([key, line]) => [SCREENS.find((x) => x.key === key), line]).filter(([sc]) => sc && !sc.hidden);
        return rows.length ? h('section', { class: 'tour-map-group' }, h('h3', { class: 'label sm' }, q),
          h('ul', null, rows.map(([sc, line]) => h('li', null, h('a', { href: sc.hash, class: 'tour-map-link',
            onclick: (e) => { e.preventDefault(); finish(() => { location.hash = sc.hash; }, true); } },
            h('span', { class: 'strong-sm' }, sc.label), h('span', { class: 'fine' }, line)))))) : null;
      }))] },
  ];
  const count = h('span', { class: 'eyebrow' });
  const title = h('h2', { id: 'tour-title', class: 'h2 tour-title' });
  const body = h('div', { id: 'tour-body', class: 'tour-body' });
  const dots = h('div', { class: 'tour-dots', 'aria-hidden': 'true' }, STEPS.map(() => h('span')));
  const back = h('button', { type: 'button', class: 'btn ghost', onclick: () => go(step - 1) }, 'Back');
  const next = h('button', { type: 'button', class: 'btn', onclick: () => (step === STEPS.length - 1 ? finish() : go(step + 1)) });
  function go(k) {
    step = Math.max(0, Math.min(STEPS.length - 1, k));
    count.textContent = `Step ${step + 1} of ${STEPS.length}`;
    title.textContent = STEPS[step].title;
    body.replaceChildren(...STEPS[step].body);
    [...dots.children].forEach((d, i) => d.classList.toggle('on', i === step));
    back.hidden = step === 0;
    next.textContent = step === STEPS.length - 1 ? 'Start exploring' : 'Next';
    title.setAttribute('tabindex', '-1'); title.focus();
  }
  const dlg = h('dialog', { class: 'tour', 'aria-labelledby': 'tour-title', 'aria-describedby': 'tour-body' },
    h('div', { class: 'tour-head' }, count, h('button', { type: 'button', class: 'link-btn tour-skip', onclick: () => finish() }, 'Skip tour')),
    title, body,
    h('div', { class: 'tour-foot' }, dots, h('div', { class: 'actions' }, back, next)));
  dlg.addEventListener('cancel', (e) => { e.preventDefault(); finish(); });   // Esc = skip
  dlg.addEventListener('keydown', (e) => {                    // keep Tab inside the card
    if (e.key !== 'Tab') return;
    const f = [...dlg.querySelectorAll('button, a[href], select, [tabindex="0"]')].filter((x) => !x.hidden && x.offsetParent !== null);
    if (!f.length) return;
    const [first, last] = [f[0], f[f.length - 1]];
    if (e.shiftKey && (document.activeElement === first || !dlg.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
  dlg.addEventListener('close', () => finish());
  tourDialog = dlg;
  document.body.append(dlg);
  dlg.showModal();
  go(0);
  // Step 1's example and Step 2's sample answer: the person's own top paid-twice item, from the API.
  api('duplicates').then((dup) => {
    const g = dupGroups(dup).sort((a, b) => b.waste - a.waste)[0];
    if (!g) return;
    const { routes, target } = dupRoutes(g, { cutLabel: () => null });
    routes[routes.length - 1].kind = 'paid';
    example.replaceChildren(renderRoute(routes, target, { compact: true }));
    const keeps = [...new Set(g.keep.map((k) => nm(k.item)))];
    emberLine.textContent = `You get ${listText(g.services.map((d) => shortName(d.name)))} two ways: with ${listText(keeps)}, and again ${paidRouteText(g, { round: true })}.`;
  }).catch(() => {});
}
function moveCard({ title, amount, amountClass, body, routes, target, src, ask, cy }) {
  return h('div', { class: 'card' },
    h('div', { class: 'card-row' }, h('span', { class: 'name' }, title), h('span', { class: 'amount ' + amountClass }, amount)),
    body ? h('div', { class: 'body' }, body) : null,
    renderRoute(routes, target, { compact: true }), src, ask ? askBtn('Ask Ember why', ask) : null, cy);
}
function dropMove(d, groups) {
  const g = groups.find((x) => x.item === d.item);
  const rep = d.replace[0];
  let body, routes, target, ids = [d.item];
  if (g) {
    const r = dupRoutes(g, { cutLabel: () => null });
    routes = r.routes; target = r.target;
    ids.push(...g.keep.map((k) => k.item));
    const keeps = listText([...new Set(g.keep.map((k) => nm(k.item)))]);
    body = `${keeps} already ${g.keep.length > 1 && new Set(g.keep.map((k) => k.item)).size > 1 ? 'include' : 'includes'} ${listText(g.services.map((s) => shortName(s.name)))}.`;
  } else {
    routes = [{ kind: 'cut', via: [], ids: [me().id, d.item] }]; target = shortName(d.name);
  }
  if (rep) body = (body ? body + ' ' : '') + cap(plain(rep.text)) + '.';
  if (d.loses.length) body = (body ? body + ' ' : '') + `You'd lose ${listText(d.loses.map(plain))}.`;
  const title = g && g.item === g.services[0].id ? `Cancel your ${shortName(d.name)} subscription` : `Drop ${shortName(d.name)}`;
  const out = { ids, follow: [] };
  const ask = out.ask = () => ({ follow: out.follow, q: `Why ${title.replace(/^./, (c) => c.toLowerCase())}?`, tool: g ? 'best_setup() + duplicates()' : 'best_setup()', target,
    a: [body, `In the best setup for "${GOALS[best_goal] || best_goal}" it scores ${money(d.score)} against a ${money(d.annual_fee)}/yr fee, so dropping it saves ${money(d.saving)}/yr.`],
    routes: routes.map((r, k) => ({ ...r, label: r.kind === 'keep' ? `KEEP · INCLUDED WITH ${r.via.join(' → ').toUpperCase()}` : `PAID · ${money(d.annual_fee / 12)}/MO` })) });
  out.el = moveCard({ title, amount: `Save ${money(d.saving, { round: true })}/yr`, amountClass: 'save', body, routes, target, src: sourceLine(ids), ask,
    cy: cypherBox({ file: 'q7_keep_or_cancel' }, { file: 'q4_best_setup' }) });
  return out;
}
function expiringMove(i) {
  const per = PERIOD_WORD[i.period] || i.period;
  const n = node(i.id);
  const title = i.status === 'not_activated' ? `Activate the ${shortName(i.name)}`
    : i.status === 'partly_used' ? `Spend the rest of your ${shortName(i.name)}` : `Use your ${shortName(i.name)}`;
  const body = i.status === 'not_activated' ? `It resets every ${per} and hasn't been activated, so this ${per}'s ${money(i.amount)} is unused.`
    : i.status === 'partly_used' ? `You've used ${money(i.used)} of ${money(i.amount)} this ${per}.${n.notes ? ' ' + n.notes : ''}`
    : `Unused this ${per}.`;
  const ids = [i.id, i.from_id];
  const routes = [{ kind: 'due', via: [nm(i.from_id)], ids: i.route }];
  const out = { ids, follow: [] };
  const ask = out.ask = () => ({ follow: out.follow, q: `Why ${title.replace(/^./, (c) => c.toLowerCase())} now?`, tool: 'expiring(days=30)', target: shortName(i.name),
    a: [`Your ${nm(i.from_id)} gives you ${money(i.amount)} each ${per} as the ${shortName(i.name)}. ${body}`,
      `${money(i.remaining)} lapses ${day(i.deadline)}, ${plural(i.days_left, 'day')} from now.${i.status === 'not_activated' ? ` Activate it with ${nm(i.from_id)} first.` : ''}`],
    routes: routes.map((r) => ({ ...r, label: `LAPSES ${day(i.deadline).toUpperCase()} · ${money(i.remaining)}` })) });
  out.el = moveCard({ title, amount: `${money(i.remaining)} by ${day(i.deadline)}`, amountClass: 'due', body,
    routes, target: shortName(i.name), src: sourceLine(ids), ask, cy: cypherBox({ file: 'q2_unused_expiring', params: { days: 30 } }) });
  return out;
}

// ---------------------------------------------------------------------------------------------------------------------
/* Your graph (#/graph): graph_view (the person's own nodes and edges) in fixed columns, left to right: the person →
   sources → what they give, grouped by kind. Highlights come from duplicates and expiring(days=30), the same results
   Paid twice and Use it or lose it show: nothing is recomputed here. Vanilla SVG; works on the static copy. */
const G_SOURCES = ['card', 'plan', 'membership', 'employer', 'library', 'subscription'];
const G_GROUPS = [
  { label: 'Services', kinds: ['service'] }, { label: 'Protections', kinds: ['protection'] },
  { label: 'Credits & stipends', kinds: ['credit', 'stipend'] }, { label: 'Discounts', kinds: ['discount'] },
];
const G_AT_STAKE = new Set(['not_activated', 'unused', 'partly_used']);      // core.AT_STAKE: what at_stake_total sums
const G_FILTERS = [['all', 'Show everything'], ['paid', 'Paid twice'], ['useit', 'Use it or lose it'], ['protection', 'Protections']];
const G_ROW = 34, G_HEAD = 40, G_SRC_GAP = 42, G_X1 = 104, G_X2 = 450;
const ekey = (a, b) => `${a}>${b}`;
const G_VERB = { HAS: 'you have it', PAYS_FOR: 'you pay for it', WORKS_AT: 'your employer', MEMBER_OF: 'you are a member',
  INCLUDES: 'includes', CONTAINS: 'contains', PROVIDES: 'provides' };

/* Two layers to order: the left one (sources, plus one pass-through slot "v:<id>" for each thing the person pays for
   directly, so that line runs between two sources) and the right one (what they give, in fixed groups). Barycenter
   sweeps both ways, at least 6 and until the order stops changing, then adjacent swaps; the order with the fewest
   crossings wins. Items within a group with the same sources stay together (stable sort from name order). */
function graphOrder(left, groups, links) {
  const ups = new Map(), downs = new Map();
  for (const [l, r] of links) {
    (downs.get(l) || downs.set(l, []).get(l)).push(r);
    (ups.get(r) || ups.set(r, []).get(r)).push(l);
  }
  const index = (xs) => new Map(xs.map((x, i) => [x, i]));
  const crossings = (L, R) => {
    const li = index(L), ri = index(R.flat());
    const ls = links.map(([l, r]) => [li.get(l), ri.get(r)]);
    let c = 0;
    for (let i = 0; i < ls.length; i++) for (let j = i + 1; j < ls.length; j++)
      if ((ls[i][0] - ls[j][0]) * (ls[i][1] - ls[j][1]) < 0) c++;
    return c;
  };
  const mean = (xs, idx) => (xs && xs.length ? xs.reduce((t, x) => t + idx.get(x), 0) / xs.length : Infinity);
  const stableBy = (xs, key) => xs.map((x, i) => [x, key(x), i]).sort((a, b) => (a[1] - b[1]) || (a[2] - b[2])).map((a) => a[0]);
  let L = [...left], R = groups.map((g) => [...g]);
  let best = { L, R, c: crossings(L, R) };
  for (let pass = 0, prev = ''; pass < 40; pass++) {
    const li = index(L);
    R = R.map((g) => stableBy(g, (r) => mean(ups.get(r), li)));
    const ri = index(R.flat());
    L = stableBy(L, (l) => mean(downs.get(l), ri));
    const c = crossings(L, R);
    if (c < best.c) best = { L, R, c };
    const sig = L.join() + '|' + R.flat().join();
    if (pass >= 5 && sig === prev) break;
    prev = sig;
  }
  ({ L, R } = best);
  for (let round = 0, better = true; better && round < 8; round++) {   // adjacent swaps while they help
    better = false;
    const trySwap = (xs, i, rebuild) => {
      [xs[i], xs[i + 1]] = [xs[i + 1], xs[i]];
      const c = crossings(...rebuild());
      if (c < best.c) { best.c = c; better = true; } else [xs[i], xs[i + 1]] = [xs[i + 1], xs[i]];
    };
    for (let i = 0; i + 1 < L.length; i++) trySwap(L, i, () => [L, R]);
    for (const g of R) for (let i = 0; i + 1 < g.length; i++) trySwap(g, i, () => [L, R]);
  }
  return { left: L, right: R, crossings: best.c };
}
function graphLayout(gv) {
  const byId = new Map(gv.nodes.map((n) => [n.id, n]));
  const isSrc = (n) => G_SOURCES.includes(n.kind);
  const byName = (a, b) => shortName(a.name).localeCompare(shortName(b.name));
  const person = gv.nodes.find((n) => n.kind === 'person');
  const srcs = gv.nodes.filter(isSrc).sort((a, b) => G_SOURCES.indexOf(a.kind) - G_SOURCES.indexOf(b.kind) || byName(a, b));
  const srcIds = new Set(srcs.map((s) => s.id));
  let groups = G_GROUPS.map((g) => ({ ...g, nodes: gv.nodes.filter((n) => g.kinds.includes(n.kind)).sort(byName) })).filter((g) => g.nodes.length);
  const right = new Set(groups.flatMap((g) => g.nodes.map((n) => n.id)));
  const direct = gv.edges.filter((e) => e.from === person.id && right.has(e.to)).map((e) => e.to);
  const links = [...gv.edges.filter((e) => srcIds.has(e.from) && right.has(e.to)).map((e) => [e.from, e.to]),
    ...direct.map((id) => ['v:' + id, id])];
  // The groups keep their headings but not a fixed order: every order of them is tried (4! = 24 at most) and the one
  // with the fewest crossings is drawn; ties keep Services, Protections, Credits, Discounts.
  const perms = (xs) => (xs.length <= 1 ? [xs] : xs.flatMap((x, i) => perms([...xs.slice(0, i), ...xs.slice(i + 1)]).map((p) => [x, ...p])));
  let ord = null;
  for (const p of perms(groups.map((_, k) => k))) {
    const o = graphOrder([...srcs.map((s) => s.id), ...direct.map((id) => 'v:' + id)], p.map((k) => groups[k].nodes.map((n) => n.id)), links);
    if (!ord || o.crossings < ord.crossings) ord = { ...o, perm: p };
  }
  groups = ord.perm.map((k, j) => ({ ...groups[k], nodes: ord.right[j].map((id) => byId.get(id)) }));
  const pos = {};
  let y = 0;
  for (const g of groups) {
    g.y = y; y += G_HEAD;
    for (const n of g.nodes) { pos[n.id] = { col: 2, y: y + G_ROW / 2 }; y += G_ROW; }
    y += 10;
  }
  let bottom = y;
  // Left layer at the mean height of what each gives, in order, never closer than a pill's gap (a pass-through line
  // keeps 24px from a pill's centre, so it clears the pill); sources that give nothing on screen go last.
  const want = (l) => {
    const ys = links.filter(([a]) => a === l).map(([, r]) => pos[r].y);
    return ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : Infinity;
  };
  const gap = (a, b) => (a.startsWith('v:') && b.startsWith('v:') ? 12 : a.startsWith('v:') || b.startsWith('v:') ? 24 : G_SRC_GAP);
  let prev = null, py = -Infinity;
  for (const l of ord.left) {
    const w = want(l), floor = prev ? py + gap(prev, l) : G_ROW;
    py = Number.isFinite(w) ? Math.max(w, floor) : floor;
    pos[l] = { col: 1, y: py, pass: l.startsWith('v:') };
    prev = l;
  }
  bottom = Math.max(bottom, py + G_ROW);
  const ys = ord.left.filter((l) => !l.startsWith('v:')).map((l) => pos[l].y);
  pos[person.id] = { col: 0, y: ys.length ? (ys[0] + ys[ys.length - 1]) / 2 : G_ROW };
  return { pos, groups, height: Math.max(bottom, G_ROW * 2), person: person.id, byId, crossings: ord.crossings };
}

/* What each highlight marks, read off the API results: edge kinds (keep | paid | due | dispatch | notchosen), text
   badges per node (colour is never the only label), the amber ring, and the nodes each filter keeps. */
function graphHighlights(gv, dup, e30) {
  const byId = new Map(gv.nodes.map((n) => [n.id, n]));
  const person = gv.person;
  const edge = new Map(), badges = new Map(), ring = new Set(), asks = new Map(), due = new Map();
  const sets = { paid: new Set(), useit: new Set([person]), protection: new Set([person]) };
  const badge = (id, text, cls) => {
    const xs = badges.get(id) || badges.set(id, []).get(id);
    if (!xs.some((b) => b.text === text)) xs.push({ text, cls });
  };
  const mark = (route, kind) => route.forEach((id, i) => {
    if (i && (kind === 'paid' || !edge.has(ekey(route[i - 1], id)))) edge.set(ekey(route[i - 1], id), kind);
  });
  for (const g of dupGroups(dup)) {
    const d = dupAsk(g);
    for (const s of g.services) {
      badge(s.id, 'paid twice', 'bad');
      asks.set(s.id, d.ask);
      for (const k of [s.keep]) { mark(k.route, 'keep'); k.route.forEach((x) => sets.paid.add(x)); if (k.item !== s.id) badge(k.item, 'keep', 'save'); }
      for (const r of s.redundant) { mark(r.route, 'paid'); r.route.forEach((x) => sets.paid.add(x)); }
    }
    if (!g.services.some((s) => s.id === g.item)) badge(g.item, `paid twice · ${money(g.waste, { round: true })}/yr`, 'bad');
    asks.set(g.item, d.ask);
  }
  for (const i of e30.items) {
    if (!G_AT_STAKE.has(i.status) || !byId.has(i.id)) continue;
    ring.add(i.id); due.set(i.id, i);
    mark(i.route, 'due');
    i.route.forEach((x) => sets.useit.add(x));
    badge(i.id, i.status === 'not_activated' ? (i.remaining ? `activate · ${money(i.remaining, { round: true })}` : 'activate') : `${money(i.remaining, { round: true })} by ${day(i.deadline)}`, 'due');
    asks.set(i.id, expiringMove(i).ask);
  }
  for (const n of gv.nodes) {
    if (n.kind === 'protection') {
      sets.protection.add(n.id);
      gv.edges.filter((e) => e.to === n.id).forEach((e) => sets.protection.add(e.from));
    }
    if (n.coverage === 'dispatch_only') {
      badge(n.id, 'dispatch only · you pay', 'muted');
      gv.edges.filter((e) => e.to === n.id).forEach((e) => edge.set(ekey(e.from, e.to), 'dispatch'));
    }
    if (!n.held) badge(n.id, 'not chosen', 'muted');
  }
  for (const e of gv.edges) if (e.chosen === false) edge.set(ekey(e.from, e.to), 'notchosen');
  return { edge, badges, ring, asks, due, sets, person };
}

/* Every route from the person to a node in graph_view, as lists of edges (1 or 2 hops). */
function graphRoutes(gv, id) {
  const person = gv.person;
  if (id === person) return [];
  return gv.edges.filter((e) => e.to === id).flatMap((e) => e.from === person ? [[e]]
    : gv.edges.filter((p) => p.to === e.from && p.from === person).map((p) => [p, e]));
}
function graphRouteLabel(edges, hl) {
  // The edge into the node says what the route is (a first hop is shared by everything its source gives).
  const last = edges[edges.length - 1], k = hl.edge.get(ekey(last.from, last.to));
  const cost = edges.reduce((t, e) => t + (e.cost || 0), 0);
  const via = edges.find((e) => e.via_product);
  const billed = via ? ` · BILLED THROUGH ${nm(via.via_product).toUpperCase()}` : '';
  if (k === 'paid') return { kind: 'paid', label: `PAID TWICE · ${money(cost)}/YR${billed}` };
  if (k === 'keep') return { kind: 'keep', label: `KEEP · ${cost ? money(cost) + '/YR' : 'INCLUDED'}${billed}` };
  if (k === 'due') {
    const i = hl.due.get(last.to);
    if (!i) return { kind: 'plain', label: cost ? `${money(cost)}/YR${billed}` : null };   // a source's first hop
    return { kind: 'due', label: i.status === 'not_activated' ? `NOT ACTIVATED${i.deadline ? ' · BY ' + day(i.deadline).toUpperCase() : ''}`
      : `LAPSES ${day(i.deadline).toUpperCase()} · ${money(i.remaining)}` };
  }
  if (k === 'dispatch') return { kind: 'cut', label: 'DISPATCH ONLY · YOU PAY WHOEVER COMES' };
  if (k === 'notchosen') return { kind: 'plain', label: 'NOT CHOSEN · YOU GET ONE OF THESE' };
  return { kind: 'plain', label: cost ? `${money(cost)}/YR${billed}` : null };
}

function graphCanvas(gv, L, hl, pick) {
  const lines = svg('svg', { class: 'g-lines', 'aria-hidden': 'true', focusable: 'false' });
  const pills = new Map();
  const X = [0, G_X1, G_X2];
  for (const n of gv.nodes) {
    const p = L.pos[n.id];
    if (!p) continue;
    const bs = hl.badges.get(n.id) || [];
    pills.set(n.id, h('button', { type: 'button', 'data-id': n.id, 'aria-pressed': 'false', title: fullName(n.id),
      class: `gnode gnode-${n.kind}${hl.ring.has(n.id) ? ' ring' : ''}${n.held ? '' : ' not-held'}`,
      style: `left:${X[p.col]}px;top:${p.y}px`, onclick: () => pick(n.id) },
      h('span', { class: 'gname' }, n.kind === 'person' ? shortName(n.name) : nm(n.id)),
      bs.map((b) => h('span', { class: `gbadge gbadge-${b.cls}` }, b.text)),
      h('span', { class: 'sr-only' }, `, ${n.kind === 'person' ? 'you' : n.kind}`)));
  }
  const heads = L.groups.map((g) => h('span', { class: 'g-head label sm', style: `left:${G_X2}px;top:${g.y + 14}px` }, g.label));
  const canvas = h('div', { class: 'g-canvas', style: `height:${L.height}px` }, lines, heads, [...pills.values()]);
  const paths = [];
  // Edges need the pills' widths, so they are drawn once the canvas is laid out (and again when fonts load).
  function draw() {
    if (!canvas.isConnected || !canvas.offsetWidth) return;
    lines.replaceChildren();
    paths.length = 0;
    // The right column starts a fixed run after the widest source pill, so every curve into it has room to bend.
    let srcRight0 = G_X1;
    for (const [id, b] of pills) if (L.pos[id] && L.pos[id].col === 1) srcRight0 = Math.max(srcRight0, b.offsetLeft + b.offsetWidth);
    const x2col = Math.max(G_X2, srcRight0 + 150);
    for (const [id, b] of pills) if (L.pos[id] && L.pos[id].col === 2) b.style.left = `${x2col}px`;
    for (const hd of heads) hd.style.left = `${x2col}px`;
    let right = 0;
    for (const b of pills.values()) right = Math.max(right, b.offsetLeft + b.offsetWidth);
    canvas.style.width = `${right + 8}px`;
    lines.setAttribute('width', right + 8); lines.setAttribute('height', L.height);
    const order = { undefined: 0, notchosen: 0, dispatch: 1, due: 2, keep: 3, paid: 4 };
    let srcRight = G_X1;
    for (const [id, b] of pills) if (L.pos[id] && L.pos[id].col === 1) srcRight = Math.max(srcRight, b.offsetLeft + b.offsetWidth);
    const xb = srcRight + 14;              // every line into the right column leaves from here, never from under a pill
    [...gv.edges].sort((a, b) => order[hl.edge.get(ekey(a.from, a.to))] - order[hl.edge.get(ekey(b.from, b.to))]).forEach((e) => {
      const a = pills.get(e.from), b = pills.get(e.to);
      if (!a || !b) return;
      const x1 = a.offsetLeft + a.offsetWidth, y1 = L.pos[e.from].y, x2 = b.offsetLeft, y2 = L.pos[e.to].y, mx = (x1 + x2) / 2;
      const kind = hl.edge.get(ekey(e.from, e.to)) || 'plain';
      const g = svg('g', { class: `ge ge-${kind}`, 'data-from': e.from, 'data-to': e.to });
      const into = (x, y) => ` C ${(x + x2) / 2} ${y}, ${(x + x2) / 2} ${y2}, ${x2} ${y2}`;
      let d = `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
      if (L.pos[e.from].col === 1 && L.pos[e.to].col === 2) d = `M ${x1} ${y1} L ${xb} ${y1}` + into(xb, y1);
      const slot = L.pos['v:' + e.to];
      if (L.pos[e.from].col === 0 && L.pos[e.to].col === 2 && slot) {
        // you → a service you pay for directly: through its own slot between the source pills, then on like the rest
        const gy = slot.y, xa = G_X1 - 30;
        d = `M ${x1} ${y1} C ${(x1 + xa) / 2} ${y1}, ${(x1 + xa) / 2} ${gy}, ${xa} ${gy} L ${xb} ${gy}` + into(xb, gy);
      }
      if (kind === 'dispatch') {
        const t = svg('title', {}); t.textContent = `Dispatch only: ${nm(e.from)} sends help, and you pay whoever comes`;
        g.append(t, svg('path', { d, class: 'ge-hit' }));
      }
      g.append(svg('path', { d, class: 'ge-line' }));
      lines.append(g); paths.push(g);
    });
    if (out.after) out.after();
  }
  const out = { el: canvas, pills, paths, draw, after: null };
  new ResizeObserver(() => draw()).observe(canvas);
  if (document.fonts) document.fonts.ready.then(draw);
  return out;
}

function graphList(gv, L, hl, pick) {
  const person = gv.person;
  const out = (from) => gv.edges.filter((e) => e.from === from);
  const item = (e, kids) => {
    const n = L.byId.get(e.to);
    const bs = hl.badges.get(e.to) || [];
    // badges carry paid twice / use by / dispatch only / not chosen; the route label adds only what you pay
    const r = graphRouteLabel(e.from === person ? [e] : graphRoutes(gv, e.to).find((x) => x[x.length - 1] === e) || [e], hl);
    const label = r.kind === 'plain' && !(n.held === false) ? r.label : null;
    return h('li', { 'data-id': e.to },
      h('button', { type: 'button', class: 'link-btn g-list-name', onclick: () => pick(e.to) }, n.kind === 'person' ? shortName(n.name) : nm(e.to)),
      h('span', { class: 'fine' }, ` · ${n.kind}${e.from === person ? `, ${G_VERB[e.type]}` : ''}${label ? ' · ' + label.toLowerCase() : ''}${bs.length ? ' · ' + bs.map((b) => b.text).join(' · ') : ''}`),
      kids && kids.length ? h('ul', null, kids) : null);
  };
  return h('ul', { class: 'g-list' }, h('li', { 'data-id': person },
    h('button', { type: 'button', class: 'link-btn g-list-name', onclick: () => pick(person) }, shortName(L.byId.get(person).name)),
    h('ul', null, out(person).map((e) => item(e, out(e.to).map((c) => item(c)))))));
}

function graphNote(gv, L, hl, id) {
  const n = L.byId.get(id);
  const who = shortName(L.byId.get(gv.person).name);
  const routes = graphRoutes(gv, id);
  const ids = [id, ...routes.flat().flatMap((e) => [e.from, e.to, e.via_product]).filter(Boolean)];
  const gives = gv.edges.filter((e) => e.from === id);
  const bs = hl.badges.get(id) || [];
  const ask = hl.asks.get(id);
  return [
    h('span', { class: 'label sm' }, n.kind === 'person' ? 'You' : n.kind),
    h('h2', { class: 'h2', id: 'g-note-title', tabindex: '-1' }, n.kind === 'person' ? who : fullName(id)),
    bs.length ? h('p', { class: 'g-note-badges' }, bs.map((b) => h('span', { class: `gbadge gbadge-${b.cls}` }, b.text))) : null,
    routes.length ? h('section', { class: 'ember-path', 'aria-label': 'What reaches it' },
      h('h3', { class: 'label sm' }, routes.length > 1 ? `${plural(routes.length, 'route')} reach it` : 'What reaches it'),
      routes.map((r) => {
        const { kind, label } = graphRouteLabel(r, hl);
        return h('div', { class: 'stack-xs' }, label ? h('span', { class: `rtag-inline rtag-${kind}` }, label) : null,
          h('ol', { class: `path-list trail-${kind}` }, [who, ...r.map((e) => fullName(e.to))].map((x) => h('li', null, x))));
      })) : null,
    gives.length ? h('p', { class: 'body' }, h('strong', null, `Gives ${plural(gives.length, 'thing')}: `),
      listText(gives.map((e) => nm(e.to)))) : null,
    sourceLine(ids),
    ask ? askBtn('Ask Ember why', ask) : null,
  ];
}

screens.graph = async () => {
  const [gv, dup, e30] = await Promise.all([api('graph_view'), api('duplicates'), api('expiring', { days: 30 })]);
  const L = graphLayout(gv);
  const hl = graphHighlights(gv, dup, e30);
  const name = shortName(me().name);
  const note = h('aside', { class: 'card g-note', 'aria-live': 'polite', 'aria-label': 'Selected item' },
    h('p', { class: 'body' }, 'Pick anything in the graph (or the list) to see every route that reaches it and where the data comes from.'));
  // Opens on a Paid-twice focus: only the routes of what's paid twice, drawn on their own (a second, smaller
  // graph); "Show everything" is the whole graph. With nothing paid twice it opens on everything.
  const focusSet = dup.paid.length ? hl.sets.paid : null;
  const fgv = focusSet && { ...gv, nodes: gv.nodes.filter((n) => focusSet.has(n.id)),
    edges: gv.edges.filter((e) => focusSet.has(e.from) && focusSet.has(e.to)) };
  const narrow = matchMedia('(max-width: 760px)').matches;     // phones open on the List view
  let selected = null, filter = focusSet ? 'focus' : 'all', listOn = narrow;
  const pick = (id) => {
    selected = id;
    for (const c of [canvas, focus].filter(Boolean)) for (const [k, b] of c.pills) b.setAttribute('aria-pressed', String(k === id));
    note.replaceChildren(...[graphNote(gv, L, hl, id)].flat(Infinity).filter(Boolean));
    if (note.getBoundingClientRect().top < 0 || note.getBoundingClientRect().top > innerHeight) note.scrollIntoView({ block: 'nearest' });
  };
  const canvas = graphCanvas(gv, L, hl, pick);
  const focus = fgv ? graphCanvas(fgv, graphLayout(fgv), hl, pick) : null;
  const list = graphList(gv, L, hl, pick);
  const status = h('p', { class: 'fine', 'aria-live': 'polite' });
  const STATUS_TEXT = {
    all: `${plural(gv.nodes.length - 1, 'thing')} in your graph.`,
    paid: dup.paid.length ? `${plural(dup.paid.length, 'service')} you pay for twice: the green route is the one to keep, the brick one costs ${money(dup.annual_waste_total, { round: true })}/yr.` : 'Nothing you pay for twice.',
    focus: dup.paid.length ? `Only what you pay for twice: ${plural(dup.paid.length, 'service')}, each reached by two routes. Green is the one to keep; the brick one costs ${money(dup.annual_waste_total, { round: true })}/yr. Show everything for the other ${gv.nodes.length - 1 - (fgv ? fgv.nodes.length - 1 : 0)} things.` : '',
    useit: hl.ring.size ? `${plural(hl.ring.size, 'item')} to use or activate in the next 30 days: ${money(e30.at_stake_total, { round: true })} at stake.` : 'Nothing lapses in the next 30 days.',
    protection: `${plural(gv.nodes.filter((n) => n.kind === 'protection').length, 'protection')}. Dashed: dispatch only, so you pay whoever comes.`,
  };
  const setOf = (f) => (f === 'all' ? null : hl.sets[f === 'focus' ? 'paid' : f]);
  function fadeEdges() {
    const keep = filter === 'focus' ? null : setOf(filter);
    for (const g of canvas.paths) g.classList.toggle('faded', !!keep && !(keep.has(g.dataset.from) && keep.has(g.dataset.to)));
  }
  canvas.after = fadeEdges;
  function apply() {
    const keep = setOf(filter);
    const on = (id) => !keep || keep.has(id);
    for (const [k, b] of canvas.pills) b.classList.toggle('faded', filter !== 'focus' && !on(k));
    fadeEdges();
    for (const li of list.querySelectorAll('li[data-id]')) li.hidden = !on(li.dataset.id);
    showCanvas();
    status.textContent = STATUS_TEXT[filter];
    chips.forEach((c) => c.setAttribute('aria-pressed', String(c.dataset.f === filter)));
  }
  const filters = focusSet ? [['focus', 'Paid twice'], ['all', 'Show everything'], ...G_FILTERS.filter(([f]) => f !== 'all' && f !== 'paid')]
    : G_FILTERS.filter(([f]) => f !== 'paid');
  const chips = filters.map(([f, label]) => h('button', { type: 'button', class: 'toggle', 'data-f': f, 'aria-pressed': String(f === filter),
    onclick: () => { filter = f; apply(); } }, label));
  const scroll = h('div', { class: 'g-scroll', tabindex: '0', role: 'group', 'aria-label': `${cap(whose(name))} graph, drawn. Each item is a button; the list view has the same routes as text.` }, canvas.el);
  const fscroll = focus ? h('div', { class: 'g-scroll', tabindex: '0', role: 'group', 'aria-label': `What ${name} pays for twice, drawn. Each item is a button; the list view has the same routes as text.` }, focus.el) : null;
  const listWrap = h('div', { class: 'g-listwrap', hidden: !listOn }, list);
  function showCanvas() {
    const f = filter === 'focus' && focus;
    scroll.hidden = listOn || f; if (fscroll) fscroll.hidden = listOn || !f;
    listWrap.hidden = !listOn;
    if (!listOn) (f ? focus : canvas).draw();
  }
  const listBtn = h('button', { type: 'button', class: 'toggle', 'aria-pressed': String(listOn), onclick: () => {
    listOn = !listOn; listBtn.setAttribute('aria-pressed', String(listOn));
    showCanvas();
  } }, 'List view');
  setTimeout(apply, 0);
  const dropped = Object.entries(gv.dropped || {}).filter(([, v]) => v);
  return [
    head('Your graph',
      h('h1', { class: 'h1' }, 'Everything you get, and where it comes from'),
      h('p', { class: 'lede' }, `Your ${plural(gv.nodes.filter((n) => G_SOURCES.includes(n.kind)).length, 'source')} on the left, what they give you on the right. Every line is a link stored in your graph.`)),
    firstHint('graph', h('span', { class: 'lg-keep' }, 'green'), ' is the route to keep, ', h('span', { class: 'lg-paid' }, 'brick'),
      ' is the one you pay twice for, an ', h('span', { class: 'lg-due' }, 'amber ring'), ' means use it soon, and a dashed line means the provider only sends help: you pay for it. Tap anything to see every route to it.'),
    h('div', { class: 'g-bar' },
      h('div', { class: 'toggles', role: 'group', 'aria-label': 'Show' }, chips),
      h('div', { class: 'toggles' }, listBtn)),
    status,
    h('div', { class: 'g-layout' },
      h('section', { class: 'card lg g-card', 'aria-label': `${cap(whose(name))} graph` },
        h('p', { class: 'fine g-legend' }, h('span', { class: 'lg-keep' }, 'Green: the route to keep'), ' · ', h('span', { class: 'lg-paid' }, 'Brick: the route paid twice'),
          ' · ', h('span', { class: 'lg-due' }, 'Amber ring: use it or lose it'), ' · Dashed: dispatch only, you pay · Dotted: not chosen (you get one of these)'),
        fscroll, scroll, listWrap,
        dropped.length ? h('p', { class: 'fine' }, `Not drawn, to keep it readable: ${listText(dropped.map(([k, v]) => `${v} ${{ not_held: 'not-chosen items', discounts: 'discounts', over_cap: 'more items' }[k]}`))}.`) : null,
        h('p', { class: 'fine' }, 'Drawn from your graph. The highlights are the same results as Paid twice and Use it or lose it.')),
      note),
  ];
};

// ---------------------------------------------------------------------------------------------------------------------
// Router
const ROUTES = Object.fromEntries(SCREENS.map((s) => [s.hash, s]));
const hashPath = () => location.hash.split('?')[0] || '#/';
const hashParams = () => new URLSearchParams(location.hash.split('?')[1] || '');
let renderSeq = 0, firstRender = true;
async function render() {
  if (hashPath() === '#/summary') history.replaceState(null, '', '#/plan');   // old link
  const screen = ROUTES[hashPath()] || ROUTES['#/'];
  if (!ROUTES[hashPath()]) history.replaceState(null, '', '#/');
  const seq = ++renderSeq;
  cache.clear();
  closeEmber();
  const main = $('#main');
  main.setAttribute('aria-busy', 'true');
  main.replaceChildren(h('p', { class: 'loading' }, 'Loading from your graph…'));
  try {
    await loadPeople();
    await loadNodes();
    await loadEmberStatus();
    await loadNav().catch(() => {});
    renderNav(screen.key);
    const fn = screens[screen.key];
    if (firstRender) showTour();
    const content = fn ? await fn() : [head(screen.label, h('h1', { class: 'h1' }, screen.label), h('p', { class: 'lede' }, 'Coming soon.'))];
    if (seq !== renderSeq) return;
    main.replaceChildren(...[].concat(content).flat(Infinity).filter(Boolean));
  } catch (e) {
    if (seq !== renderSeq) return;
    renderNav(screen.key);
    main.replaceChildren(head(screen.label, h('h1', { class: 'h1' }, "Can't reach your graph")),
      h('p', { class: 'notice warn' }, `The Doubletake API didn't answer (${e.message}). Start it with `, h('code', null, 'make serve'), ' and reload.'));
  }
  main.removeAttribute('aria-busy');
  document.title = `${screen.title} · Doubletake`;
  $('#status').textContent = `${screen.title} loaded`;
  if (!firstRender) { const h1 = main.querySelector('h1'); (h1 || main).setAttribute('tabindex', '-1'); (h1 || main).focus(); }
  firstRender = false;
}
window.addEventListener('hashchange', render);
$('#how-it-works').addEventListener('click', (e) => showTour({ force: true, returnTo: e.currentTarget }));
render();
