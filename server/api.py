"""Doubletake API: every function the server exposes over HTTP JSON and MCP, each taking the worker's connection first.

Reads come from server/core.py. Two things here touch the store:
- run_cypher: agent-written Cypher, checked (labeled node patterns, bounded var-length, one statement), LIMIT 100
  appended when missing, run in a transaction that is ALWAYS rolled back.
- Intake: propose_perks validates agent-extracted perks against the schema and returns a preview + proposal id
  (writes nothing); confirm_perks writes that proposal with source='user' (MERGE on id, $parameters only), appends it
  to the gitignored private/user_perks.yaml (so `make graph` keeps it), and re-runs duplicates / expiring.
- log_usage: strengthens USES for a service, or adds to this period's Usage for a credit/stipend.
- plan_event: with kind/start/categories and no event id, creates a LifeEvent first.
All writes run on the worker thread (server/main.py), like every other call. The agent never cancels, buys or sends
anything.
Findings are informational, not financial advice.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import uuid
from datetime import date, datetime
from pathlib import Path

import yaml

from server import core, setup

# ---------------------------------------------------------------------------------------------------------------------
# JSON
def jsonable(x):
    """Dates -> ISO strings, sets/tuples -> lists, everything else as is (for HTTP and MCP responses)."""
    return json.loads(json.dumps(x, default=lambda o: o.isoformat() if isinstance(o, (date, datetime))
                                 else sorted(o) if isinstance(o, set) else str(o)))


# ---------------------------------------------------------------------------------------------------------------------
# run_cypher
MAX_ROWS = 100
_STRINGS = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|//[^\n]*|/\*.*?\*/", re.S)
_NODE = re.compile(r"(?<![\w.`$])\(\s*([A-Za-z_]\w*)?\s*(:[^(){}]*?)?\s*(\{[^{}]*\})?\s*\)")
_VARLEN = re.compile(r"\[[^\]]*\*\s*(\d*)\s*(\.\.\s*(\d*))?\s*\]")


class CypherRejected(ValueError):
    pass


def check_cypher(query: str) -> str:
    """Return the query with LIMIT 100 appended if it has none; raise CypherRejected if it breaks a rule."""
    code = _STRINGS.sub("''", query).strip().rstrip(";").strip()
    if ";" in code:
        raise CypherRejected("one statement only")
    labeled: set[str] = set()
    for m in _NODE.finditer(code):
        before = code[:m.start()].rstrip()
        if re.search(r"\bCALL$", before, re.I):          # CALL () { ... } / CALL (x) { ... } import lists
            continue
        var, label = m.group(1), m.group(2)
        if label and label.strip(": "):
            if var:
                labeled.add(var)
        elif not var or var not in labeled:
            raise CypherRejected(f"unlabeled node pattern {m.group(0)!r}: label every node "
                                 "(or bind the variable with a label earlier in the query)")
    for m in _VARLEN.finditer(code):
        if m.group(2) is None and not m.group(1) or m.group(2) is not None and not m.group(3):
            raise CypherRejected(f"unbounded variable-length relationship {m.group(0)!r}: bound it, e.g. *1..4")
    if not re.search(r"\bLIMIT\b", code, re.I):
        query = query.strip().rstrip(";") + f"\nLIMIT {MAX_ROWS}"
    return query


def run_cypher(conn, query: str, params: dict | None = None) -> dict:
    q = check_cypher(query)
    conn.autocommit = False
    try:
        cur = conn.execute(q, params or {})
        rows = []
        for r in cur:
            if len(rows) >= MAX_ROWS:
                break
            rows.append(dict(r))
    finally:
        conn.rollback()                                   # always: nothing an agent runs here is ever kept
        conn.autocommit = True
    return {"query": q, "rows": jsonable(rows), "row_count": len(rows), "rolled_back": True}


# ---------------------------------------------------------------------------------------------------------------------
# Intake: propose_perks / confirm_perks
TYPES = {"Service", "Stipend", "Credit", "Discount", "Protection"}
PERIODS = {"monthly", "quarterly", "half_year", "annual", "anniversary_year", "every_4_years", "per_booking", "once"}
PROTECTION_KINDS = {"rental_car", "phone", "travel", "purchase", "extended_warranty", "roadside"}
FIELDS = {"type", "name", "id", "from", "category", "categories", "amount", "period", "use_by", "needs_activation",
          "kind", "limit", "coverage", "conditions", "requires", "notes", "source_url", "quote"}
# Same-category questions ("Is your current gym the same as …?") only when plausibly the same thing: see same_thing().
STOP_WORDS = {"membership", "memberships", "plan", "plans", "service", "services", "plus", "perk", "perks", "premium",
              "member", "members", "program", "benefit", "benefits", "subscription", "access", "free", "the", "and",
              "for", "with", "your", "you", "from", "off", "all"}
NARROW_CATEGORIES = {"fitness", "wellness"}    # a gym is a gym: the only service there is worth asking about
MAX_QUESTIONS = 3


def _words(name: str) -> set[str]:
    """Distinctive words of a name: lowercased, plural 's' dropped, stop words and short words out."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", str(name).lower()):
        w = w[:-1] if len(w) > 4 and w.endswith("s") else w
        if len(w) >= 3 and w not in STOP_WORDS:
            out.add(w)
    return out


def same_thing(a: str, b: str) -> float:
    """How plausibly two names mean the same thing: 0 when not at all, else a score (higher = closer).
    Plausible: difflib ratio >= 0.6 on lowercased names, or a shared distinctive word."""
    ratio = difflib.SequenceMatcher(None, str(a).lower(), str(b).lower()).ratio()
    shared = _words(a) & _words(b)
    return (1.0 + ratio if shared else ratio) if (shared or ratio >= 0.6) else 0.0


def split_categories(raw) -> list[str]:
    """'dining, entertainment, travel, and shopping' -> four names; a single name stays one."""
    if not isinstance(raw, str) or not raw.strip():
        return []
    parts = raw.split(",") if "," in raw else [raw]
    return [re.sub(r"^(and|or)\s+", "", x.strip(), flags=re.I) for x in parts if x.strip()]
# Intake rule: benefit text saying the employer covers/provides a membership or service (no cash allowance) is a
# Service the employer PROVIDES, not a Stipend.
_PROVIDED = re.compile(r"\b(covers?|covered|provides?|provided|includes?|included|free|complimentary|paid for)\b", re.I)
_THING = re.compile(r"\b(membership|subscription|access|service|plan|app|program)s?\b", re.I)
_CASH = re.compile(r"\$|\b(allowance|stipend|reimburs\w*|budget|up to|per (month|year)|cash|credit|spend)\b", re.I)


def user_perks_path() -> Path:
    """Where confirmed Intake proposals are kept (gitignored). PERKGRAPH_USER_PERKS overrides it (tests)."""
    return Path(os.environ.get("PERKGRAPH_USER_PERKS") or core.ROOT / "private" / "user_perks.yaml")
# label of the thing a perk hangs off -> relationship from it
ATTACH = {"Provider": "PROVIDES", "Product": "INCLUDES"}
_proposals: dict[str, dict] = {}                        # only touched on the worker thread


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:48]


# Words people (or the agent) use for a category -> the existing Category id it means. Intake maps to these before it
# would create a category; anything not here is matched by name (plural, prefix, close spelling), and only a word with
# nothing close becomes a new Category.
CATEGORY_ALIASES = {
    "gym": "fitness", "gyms": "fitness", "gym_membership": "fitness", "health_club": "fitness", "workout": "fitness",
    "exercise": "fitness", "yoga": "fitness", "fitness_class": "fitness", "sport": "sports",
    "mental_health": "wellness", "meditation": "wellness", "therapy": "wellness", "wellbeing": "wellness",
    "medical": "health", "healthcare": "health", "dental": "health", "vision": "health",
    "food_delivery": "delivery", "grocery_delivery": "delivery", "restaurant": "dining", "restaurants": "dining",
    "food": "dining", "video": "streaming", "tv": "streaming", "video_streaming": "streaming",
    "books": "reading", "ebooks": "reading", "audiobooks": "reading", "library": "reading",
    "storage": "cloud_storage", "cloud": "cloud_storage", "education": "learning", "courses": "learning",
    "training": "learning", "transit": "commute", "parking": "commute", "car": "auto", "car_rental": "rental_car",
    "uber": "rideshare", "lyft": "rideshare", "gas": "fuel", "flights": "travel", "airline": "travel",
    "hotel": "travel", "hotels": "travel", "lounge": "travel", "games": "gaming", "401k": "retirement",
    "mobile": "phone", "cell_phone": "phone", "groceries": "shopping", "retail": "shopping",
}


def map_category(conn, raw: str) -> tuple[str, str]:
    """(category id, how): 'exact' | 'mapped' (an existing category it means) | 'new' (nothing close exists)."""
    want = _slug(raw)
    known = {r["id"]: (r["name"] or "") for r in conn.execute("MATCH (c:Category) RETURN c.id AS id, c.name AS name")}
    if want in known:
        return want, "exact"
    alias = CATEGORY_ALIASES.get(want) or CATEGORY_ALIASES.get(want.rstrip("s"))
    if alias in known:
        return alias, "mapped"
    for k, name in known.items():                         # gyms -> gym, fitness_classes -> fitness, "Rental car"
        if want.rstrip("s") == k.rstrip("s") or _slug(name) == want or want.startswith(k + "_"):
            return k, "mapped"
    close = difflib.get_close_matches(want, list(known), n=1, cutoff=0.8)   # spelling: "fitnes", "stremaing"
    return (close[0], "mapped") if close else (want, "new")


def _one(conn, q: str, **p):
    rows = [dict(r) for r in conn.execute(q, p)]
    return rows[0] if rows else None


def propose_perks(conn, items: list[dict], person: str | None = None) -> dict:
    """Validate agent-extracted perks; return a preview and a proposal id. Writes nothing."""
    who = person or core.me()
    errors, warnings, ops, lines, questions, new_cats = [], [], [], [], [], []
    if not isinstance(items, list) or not items:
        return {"ok": False, "errors": ["items must be a non-empty list"], "preview": []}
    for n, it in enumerate(items):
        where = f"item {n + 1}"
        if not isinstance(it, dict):
            errors.append(f"{where}: must be an object"); continue
        unknown = set(it) - FIELDS
        if unknown:
            warnings.append(f"{where}: ignoring unknown fields {sorted(unknown)}")
        t, name = it.get("type"), (it.get("name") or "").strip()
        if t not in TYPES:
            errors.append(f"{where}: type must be one of {sorted(TYPES)}"); continue
        if not name:
            errors.append(f"{where}: name is required"); continue
        where = f"{where} ({t} {name!r})"
        src = it.get("from")
        host = _one(conn, "MATCH (me:Person {id: $me}) "
                          "OPTIONAL MATCH (me)-[:HAS]->(p:Product {id: $src}) "
                          "OPTIONAL MATCH (me)-[:WORKS_AT|MEMBER_OF]->(v:Provider {id: $src}) "
                          "RETURN p.id AS product, v.id AS provider, v.kind AS provider_kind", me=who, src=src or "")
        if not src or not host or not (host["product"] or host["provider"]):
            errors.append(f"{where}: 'from' must be a product you hold or your employer/membership provider id")
            continue
        host_label = "Product" if host["product"] else "Provider"
        quote = str(it.get("quote") or "")
        if t == "Stipend" and _PROVIDED.search(quote) and _THING.search(quote) and not _CASH.search(quote):
            errors.append(f"{where}: the text says the membership/service itself is covered or provided, not a cash "
                          "allowance: propose it as a Service (type Service, from = the employer, with a category)")
            continue
        if t == "Stipend" and host_label != "Provider":
            errors.append(f"{where}: a Stipend comes from your employer ('from' = provider id)"); continue
        if t in ("Credit", "Protection") and host_label != "Product":
            errors.append(f"{where}: a {t} comes from a product you hold ('from' = product id)"); continue
        if t in ("Stipend", "Credit"):
            if not isinstance(it.get("amount"), (int, float)) or it["amount"] <= 0:
                errors.append(f"{where}: amount must be a positive number"); continue
            if it.get("period") not in PERIODS:
                errors.append(f"{where}: period must be one of {sorted(PERIODS)}"); continue
        if t == "Protection" and it.get("kind") not in PROTECTION_KINDS:
            errors.append(f"{where}: kind must be one of {sorted(PROTECTION_KINDS)}"); continue
        use_by = None
        if it.get("use_by") is not None:
            try:
                use_by = date.fromisoformat(str(it["use_by"]))
            except ValueError:
                errors.append(f"{where}: use_by must be YYYY-MM-DD"); continue
        label = t
        props = {k: it[k] for k in ("name", "amount", "period", "needs_activation", "kind", "limit", "coverage",
                                     "conditions", "notes", "source_url") if it.get(k) is not None}
        if use_by:
            props["use_by"] = use_by
        props["synthetic"] = False
        nid = it.get("id")
        existing = None
        if t == "Service":
            existing = (_one(conn, "MATCH (s:Service {id: $id}) RETURN s.id AS id, s.name AS name, s.source AS source",
                             id=nid) if nid else None) \
                or _one(conn, "MATCH (s:Service) WHERE toLower(s.name) = toLower($name) "
                              "RETURN s.id AS id, s.name AS name, s.source AS source LIMIT 1", name=name)
            if existing and existing["source"] != "user":
                nid = existing["id"]
                warnings.append(f"{where}: matches existing service {nid!r}; will link it, not create a new node")
            elif not it.get("category") and not existing:
                errors.append(f"{where}: a new Service needs a category"); continue
        nid = nid or f"user_{_slug(t)}_{_slug(name)}"
        clash = _one(conn, "MATCH (n:Service|Stipend|Credit|Discount|Protection|Product|Provider|Bundle|Category|Person) "
                          "WHERE n.id = $id AND n.source <> 'user' RETURN labels(n)[0] AS label LIMIT 1",
                     id=nid)
        create = not (existing and existing["source"] != "user")
        if create and clash:
            errors.append(f"{where}: id {nid!r} already belongs to a curated {clash['label']}"); continue
        if create:
            ops.append({"op": "node", "label": label, "id": nid, "props": props})
        # Categories. A Protection's is its kind; a Service has one (the first named); a Credit, Discount or Stipend
        # APPLIES_TO each category it names ("dining, entertainment, travel, and shopping"). With several names,
        # only existing categories are linked; a single new name creates its category, as before.
        if t == "Protection":
            raws = [it.get("kind")]
        else:
            raws = split_categories(it.get("category"))
            raws += [c for c in (it.get("categories") or []) if isinstance(c, str) and c.strip()]
            raws = list(dict.fromkeys(raws))[:1 if t == "Service" else None]
        cats: list[tuple[str, str]] = []                # (category id, the word given)
        for cat_raw in raws:
            if t == "Protection":
                c, how = _slug(cat_raw), "exact"        # kind is validated against PROTECTION_KINDS above
            else:
                c, how = map_category(conn, cat_raw)
            if how == "new" and len(raws) > 1:
                warnings.append(f"{where}: no existing category for {cat_raw!r}; not linked")
                continue
            if how == "mapped":
                warnings.append(f"{where}: category {cat_raw!r} mapped to existing category {c!r}")
            if c not in [x for x, _ in cats]:
                cats.append((c, cat_raw))
        cat = cats[0][0] if cats else None
        if t == "Service" and create and cat and len(questions) < MAX_QUESTIONS:
            # A service I already use or pay for in the same category may be the same one ("Is your current gym a
            # partner gym?"): ask before creating a second node; linking it is what exposes a paid duplicate. Only
            # when plausibly the same (same_thing), or in a narrow category where it is the only one I use; at most
            # one question per item (the best match).
            cands = [dict(r) for r in conn.execute(
                "MATCH (me:Person {id: $me}), (s:Service)-[:IN_CATEGORY]->(c:Category {id: $cat}) "
                "WHERE s.id <> $id AND (EXISTS { (me)-[:USES]->(s) } OR EXISTS { (me)-[:PAYS_FOR]->(s) }) "
                "RETURN s.id AS id, s.name AS name, EXISTS { (me)-[:PAYS_FOR]->(s) } AS paid ORDER BY s.id LIMIT 20",
                {"me": who, "cat": cat, "id": nid})]
            scored = sorted(((same_thing(name, c["name"]), c["id"], c) for c in cands), key=lambda x: (-x[0], x[1]))
            best = [c for score, _, c in scored if score > 0][:1]
            if not best and cat in NARROW_CATEGORIES and len(cands) == 1:
                best = cands
            for s in best:
                questions.append({
                    "item": n + 1, "name": name, "existing_id": s["id"], "existing_name": s["name"],
                    "you_pay_for_it": s["paid"],
                    "ask": f"Is your current {s['name']} the same as the {name} from {src}?",
                    "if_yes": f"call propose_perks again with this item's id set to {s['id']!r} (links it, no new node)",
                    "if_no": "confirm this proposal as is"})
        ops.append({"op": "rel", "type": ATTACH[host_label], "from": [host_label, src], "to": [label, nid],
                    "props": {k: v for k, v in (("needs_activation", it.get("needs_activation")),) if v is not None}})
        if cat and not create and _one(conn, "MATCH (s:Service {id: $id})-[:IN_CATEGORY]->(c:Category) "
                                             "RETURN c.id AS id LIMIT 1", id=nid):
            cat = None                                  # linking a curated service: its category stays as curated
        if not cat:
            cats = []
        notes = []
        for c, cat_raw in cats:
            if not _one(conn, "MATCH (c:Category {id: $id}) RETURN c.id AS id", id=c) \
                    and not any(o["op"] == "node" and o["label"] == "Category" and o["id"] == c for o in ops):
                warnings.append(f"{where}: creates a new category {c!r} (no existing category is close)")
                ops.append({"op": "node", "label": "Category", "id": c, "props": {"name": c.replace("_", " ")}})
                new_cats.append(c.replace("_", " "))
                notes.append(f"{c} (new category: nothing close exists)")
            else:
                notes.append(c + (f" (you said {cat_raw!r})" if _slug(cat_raw) != c else ""))
            rel = "IN_CATEGORY" if t in ("Service", "Protection") else "APPLIES_TO"
            ops.append({"op": "rel", "type": rel, "from": [label, nid], "to": ["Category", c], "props": {}})
        if t == "Protection" and it.get("requires"):
            ops.append({"op": "rel", "type": "REQUIRES", "from": [label, nid], "to": ["Product", src],
                        "props": {"condition": it["requires"]}})
        lines.append(f"{'create' if create else 'link'} {t} {name!r} ({nid}) from {src}"
                     + (f", {it.get('amount')}/{it.get('period')}" if it.get("amount") else "")
                     + (f", use by {use_by}" if use_by else "")
                     + (f", categor{'ies' if len(notes) > 1 else 'y'} {', '.join(notes)}" if notes else ""))
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings, "preview": lines}
    pid = uuid.uuid4().hex[:12]
    _proposals[pid] = {"person": who, "ops": ops, "lines": lines}
    out = {"ok": True, "proposal_id": pid, "preview": lines, "warnings": warnings, "new_categories": new_cats,
           "writes": "nothing yet",
           "next": "show the preview to the user; call confirm_perks(proposal_id) only after they confirm"}
    if questions:
        out["questions"] = questions
        out["next"] = ("ask the user each question first. Yes: call propose_perks again with that item's id set to "
                       "existing_id and show the new preview. No: show this preview and confirm it after they say yes.")
    return out


_NODE_LABELS = {"Service", "Stipend", "Credit", "Discount", "Protection", "Category"}
_MATCH_LABELS = _NODE_LABELS | {"Product", "Provider"}
_REL_TYPES = {"PROVIDES", "INCLUDES", "IN_CATEGORY", "APPLIES_TO", "REQUIRES"}


def confirm_perks(conn, proposal_id: str) -> dict:
    """Write a confirmed proposal (source='user'), then re-run duplicates and expiring."""
    prop = _proposals.pop(proposal_id, None)
    if not prop:
        return {"ok": False, "errors": [f"unknown or already used proposal_id {proposal_id!r}"]}
    who = prop["person"]
    before = core.duplicates(conn, who)
    conn.autocommit = False
    try:
        for op in prop["ops"]:
            if op["op"] == "node":
                assert op["label"] in _NODE_LABELS                    # labels come from a whitelist, never from input
                conn.execute(f"MERGE (n:{op['label']} {{id: $id}}) SET n += $props, n.source = 'user'",
                             {"id": op["id"], "props": op["props"]})
            else:
                (la, a), (lb, b), t = op["from"], op["to"], op["type"]
                assert la in _MATCH_LABELS and lb in _MATCH_LABELS and t in _REL_TYPES
                n = conn.execute(f"MATCH (a:{la} {{id: $a}}), (b:{lb} {{id: $b}}) MERGE (a)-[r:{t}]->(b) "
                                 "SET r += $props, r.source = 'user' RETURN count(r) AS n",
                                 {"a": a, "b": b, "props": op["props"]}).single()["n"]
                if n != 1:
                    raise RuntimeError(f"could not link {la} {a} -[{t}]-> {lb} {b}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    saved, note = _keep_user_perks(prop, proposal_id)
    after = core.duplicates(conn, who)
    new_dups = sorted({r["id"] for r in after["paid"] + after["free_overlaps"]}
                      - {r["id"] for r in before["paid"] + before["free_overlaps"]})
    return {"ok": True, "written": prop["lines"], "source": "user", "kept_in": saved, **note,
            "new_duplicates": new_dups, "duplicates": jsonable(after), "expiring": jsonable(core.expiring(conn, person=who))}


def _keep_user_perks(prop: dict, proposal_id: str) -> tuple[str | None, dict]:
    """Append a confirmed proposal to private/user_perks.yaml; importers/import_all.py replays it on `make graph`."""
    path = user_perks_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
        doc.setdefault("confirmed", []).append({"proposal_id": proposal_id, "confirmed_on": core.today(),
                                                "person": prop["person"], "lines": prop["lines"], "ops": prop["ops"]})
        tmp = path.with_suffix(".tmp")
        tmp.write_text("# Perks you confirmed through Ember Intake. Local only (gitignored); `make graph` loads them\n"
                       "# with source='user'. Delete an entry to drop it on the next rebuild.\n"
                       + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
        os.replace(tmp, path)
        return str(path), {}
    except Exception as e:                                # noqa: BLE001  (graph.rl already has it; say so)
        return None, {"warning": f"written to graph.rl but not saved to {path}: {e}; `make graph` would drop it"}


# ---------------------------------------------------------------------------------------------------------------------
# log_usage: (me)-[:USES]->(Service) strength +1 (cap 10) and last_used, or a Usage row for a Credit/Stipend.
MAX_STRENGTH = 10


def _period_label(period: str | None, d: date, renews_on: date | None) -> str:
    """The Usage period label Q2/Q7 look for (spec: Usage)."""
    if period == "monthly":
        return f"{d:%Y-%m}"
    if period == "half_year":
        return f"{d.year}-H{1 if d.month <= 6 else 2}"
    if period == "quarterly":
        return f"{d.year}-Q{(d.month - 1) // 3 + 1}"
    if period == "anniversary_year" and renews_on:
        def ann(y):
            try:
                return renews_on.replace(year=y)
            except ValueError:                            # Feb 29
                return renews_on.replace(year=y, day=28)
        nxt = ann(d.year) if ann(d.year) > d else ann(d.year + 1)
        return f"{ann(nxt.year - 1)}..{nxt}"
    return str(d.year)                                    # annual and the rest: the calendar year


def log_usage(conn, item: str, amount=None, on=None, person: str | None = None) -> dict:
    who = person or core.me()
    try:
        d = date.fromisoformat(str(on)) if on else core.today()
    except ValueError:
        return {"ok": False, "errors": ["date must be YYYY-MM-DD"]}
    if d > core.today():
        return {"ok": False, "errors": [f"date {d} is in the future (today is {core.today()})"]}
    n = _one(conn, "MATCH (n:Service|Credit|Stipend) WHERE n.id = $id "
                   "RETURN labels(n)[0] AS label, n.name AS name, n.period AS period, n.amount AS amount", id=item)
    if not n:
        return {"ok": False, "errors": [f"no Service, Credit or Stipend with id {item!r}"]}
    conn.autocommit = False
    try:
        if n["label"] == "Service":
            r = conn.execute(
                "MATCH (me:Person {id: $me}), (s:Service {id: $id}) MERGE (me)-[u:USES]->(s) "
                "ON CREATE SET u.source = 'user', u.strength = 0 "
                "SET u.strength = CASE WHEN coalesce(u.strength, 0) + 1 > $cap THEN $cap "
                "                      ELSE coalesce(u.strength, 0) + 1 END, "
                "    u.last_used = CASE WHEN u.last_used IS NULL OR u.last_used < $d THEN $d ELSE u.last_used END "
                "RETURN u.strength AS strength, u.last_used AS last_used",
                {"me": who, "id": item, "cap": MAX_STRENGTH, "d": d}).single()
            out = {"ok": True, "kind": "Service", "id": item, "name": n["name"], "strength": r["strength"],
                   "last_used": r["last_used"], "route": [who, "USES", item]}
            if amount is not None:
                out["warning"] = "amount is only recorded for credits and stipends; ignored"
        else:
            try:
                amt = float(amount)
            except (TypeError, ValueError):
                amt = 0
            if amt <= 0:
                conn.rollback()
                return {"ok": False, "errors": [f"{n['label']} {item!r}: give the amount used (a positive number)"]}
            via = _one(conn, "MATCH (me:Person {id: $me}) "
                             "OPTIONAL MATCH (me)-[h:HAS]->(p:Product)-[:INCLUDES]->(c:Credit {id: $id}) "
                             "OPTIONAL MATCH (me)-[:WORKS_AT]->(e:Provider)-[:PROVIDES]->(st:Stipend {id: $id}) "
                             "RETURN coalesce(p.id, e.id) AS via, h.renews_on AS renews_on", me=who, id=item)
            if not via or not via["via"]:
                conn.rollback()
                return {"ok": False, "errors": [f"{item!r} is not a credit of a product you hold or a stipend from "
                                                "your employer"]}
            label = _period_label(n["period"], d, via["renews_on"])
            uid = f"usage:{who}:{item}:{label}"
            r = conn.execute(
                f"MATCH (c:{n['label']} {{id: $id}}) MERGE (u:Usage {{id: $uid}}) "
                "ON CREATE SET u.source = 'user', u.synthetic = false, u.used_amount = 0 "
                "SET u.period = $label, u.used_amount = coalesce(u.used_amount, 0) + $amt, u.last_logged = $d "
                "MERGE (u)-[o:OF]->(c) ON CREATE SET o.source = 'user' "
                "WITH u MATCH (me:Person {id: $me}) MERGE (me)-[l:LOGGED]->(u) ON CREATE SET l.source = 'user' "
                "RETURN u.used_amount AS used",
                {"id": item, "uid": uid, "label": label, "amt": amt, "d": d, "me": who}).single()
            out = {"ok": True, "kind": n["label"], "id": item, "name": n["name"], "period": label,
                   "logged": amt, "used_this_period": r["used"],
                   "remaining": None if n["amount"] is None else round(n["amount"] - r["used"], 2),
                   "route": [who, via["via"], item, uid]}
            if n["amount"] is not None and r["used"] > n["amount"]:
                out["warning"] = f"logged more than the {n['amount']} this {n['period']} credit allows"
        conn.commit()
        return out
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True


# ---------------------------------------------------------------------------------------------------------------------
# plan_event: an existing LifeEvent id, or create one from kind/start/end/place/categories.
EVENT_KINDS = {"trip", "move", "new_job", "baby", "big_purchase"}


def plan_event(conn, event: str | None = None, kind: str | None = None, start=None, end=None,
               place: str | None = None, categories=None, person: str | None = None) -> dict:
    who = person or core.me()
    if event or not (kind or start or categories):
        return core.plan_event(conn, event, person=who)
    if isinstance(categories, str):
        categories = [c for c in categories.split(",") if c]
    errors = []
    if kind not in EVENT_KINDS:
        errors.append(f"kind must be one of {sorted(EVENT_KINDS)}")
    try:
        s = date.fromisoformat(str(start))
        e = date.fromisoformat(str(end)) if end else s
        if e < s:
            errors.append("end is before start")
    except ValueError:
        errors.append("start (and end) must be YYYY-MM-DD")
    known = {r["id"] for r in conn.execute("MATCH (c:Category) RETURN c.id AS id")}
    cats = [_slug(c) for c in categories or []]
    if not cats:
        errors.append("categories: give at least one")
    elif set(cats) - known:
        errors.append(f"unknown categories {sorted(set(cats) - known)}; known: {sorted(known)}")
    if errors:
        return {"ok": False, "errors": errors}
    eid = "_".join(x for x in ("user", kind, _slug(place or ""), s.isoformat().replace("-", "")) if x)
    conn.autocommit = False
    try:
        conn.execute("MATCH (me:Person {id: $me}) MERGE (e:LifeEvent {id: $id}) "
                     "SET e.kind = $kind, e.start = $s, e.end = $e, e.place = $place, e.source = 'user', "
                     "    e.synthetic = false "
                     "MERGE (me)-[r:PLANS]->(e) SET r.source = 'user'",
                     {"me": who, "id": eid, "kind": kind, "s": s, "e": e, "place": place})
        n = conn.execute("MATCH (e:LifeEvent {id: $id}) UNWIND $cats AS cid MATCH (c:Category {id: cid}) "
                         "MERGE (e)-[r:IN_CATEGORY]->(c) SET r.source = 'user' RETURN count(r) AS n",
                         {"id": eid, "cats": cats}).single()["n"]
        if n != len(cats):
            raise RuntimeError(f"linked {n} of {len(cats)} categories")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    return {"created": {"id": eid, "kind": kind, "start": s, "end": e, "place": place, "categories": cats,
                        "source": "user"}, **core.plan_event(conn, eid, person=who)}


# ---------------------------------------------------------------------------------------------------------------------
# Thin read-only adapters for the web page (web/). They add no findings: they let the page show names, sources and
# dates for the node ids that every route/path in the core results is made of. core.py and queries/ are unchanged.
def nodes(conn, person: str | None = None) -> dict:
    """{nodes: {id: {label, name, source_url, as_of, synthetic, ...}}} for every named node (no Usage rows), and
    paid_add_ons: {target id: the ADD_ON edge's properties + product, target} for each add-on the person pays for
    through a product (PAYS_FOR via_product). Its price is the add-on's, so the page cites the add-on's
    source_url/as_of for it, not the bundle's own page."""
    out = {}
    for r in conn.execute("MATCH (n:Person|Provider|Product|Bundle|Service|Credit|Stipend|Protection|Discount|"
                          "LifeEvent|Category) RETURN labels(n)[0] AS label, properties(n) AS p"):
        out[r["p"]["id"]] = {**r["p"], "label": r["label"]}
    add_ons = {}
    for r in conn.execute("MATCH (me:Person {id: $person})-[pf:PAYS_FOR]->(t:Bundle|Service) "
                          "WHERE pf.via_product IS NOT NULL "
                          "MATCH (p:Product {id: pf.via_product})-[a:ADD_ON]->(t) "
                          "RETURN p.id AS product, t.id AS target, properties(a) AS a", {"person": person or core.me()}):
        add_ons[r["target"]] = {**r["a"], "product": r["product"], "target": r["target"]}
    return {"nodes": out, "paid_add_ons": add_ons}


# ---------------------------------------------------------------------------------------------------------------------
# What-if, for the page: core.what_if (rules unchanged) plus the usage level of each service you'd lose.
WHATIF_EXAMPLES = [                                            # Home's "What if…" (make export: whatif_examples.json)
    {"id": "alex_drop_verizon", "person": "alex", "add": [], "remove": ["verizon_unlimited_plus"]},
    {"id": "alex_add_amex", "person": "alex", "add": ["amex_platinum"], "remove": []},
    {"id": "jordan_drop_disney", "person": "jordan", "add": [], "remove": ["disney_hulu_ads"]},
]


def _short(name: str | None) -> str:
    return re.sub(r"\s*\((?:demo persona|synthetic[^)]*)\)\s*$", "", name or "")


def what_if_summary(conn, add=(), remove=(), person: str | None = None) -> dict:
    """core.what_if for add/remove (Product, Bundle or Service ids), condensed for the page's three tiles:
    cost_per_year {change (net of credits you'd use), gross_change, credits, unpriced (of the items changed)},
    lose [{name, freq, last_used, used}] (every service you'd lose, with how often you use it), new_overlaps
    [{id, name, keep, redundant, annual_waste}]. what_if is the full core output. Never writes."""
    who = person or core.me()
    add, remove = [x for x in add if x], [x for x in remove if x]
    w = core.what_if(conn, add, remove, person=who)
    uses = {r["name"]: dict(r) for r in conn.execute(
        "MATCH (:Person {id: $p})-[u:USES]->(s:Service) RETURN s.name AS name, u.freq AS freq, u.last_used AS last_used "
        "LIMIT 200", {"p": who})}
    names = {r["id"]: r["name"] for r in conn.execute(
        "MATCH (n:Person|Product|Bundle|Service) WHERE n.id IN $ids RETURN n.id AS id, n.name AS name LIMIT 50",
        {"ids": [who, *add, *remove]})}
    verb = " and ".join(([f"adds {_short(names.get(x, x))}" for x in add]) + [f"drops {_short(names.get(x, x))}" for x in remove])
    return {
        "person": who, "add": add, "remove": remove, "label": f"{_short(names.get(who, who))} {verb}".strip(),
        "unknown_ids": w["unknown_ids"],
        "cost_per_year": {"change": w["net_cost"]["change"], "gross_change": w["annual_cost"]["change"],
                          "credits": [{"name": c["name"], "netted": c["netted"], "route": c["route"]}
                                      for c in w["credits_toward_what_you_pay"] if c["netted"]],
                          "unpriced": [x for x in add + remove if x in w["annual_cost"]["unpriced"]
                                       or x in w["unknown_ids"]]},
        "lose": [{"name": n, "freq": (uses.get(n) or {}).get("freq"), "last_used": (uses.get(n) or {}).get("last_used"),
                  "used": n in w["used_services_lost"]} for n in w["services_lost"]],
        "new_overlaps": [{"id": k, "name": v["name"], "keep": v["keep"], "redundant": v["redundant"],
                          "annual_waste": v["annual_waste"]} for k, v in w["duplicates_added"].items()],
        "what_if": w,
    }


def whatif_examples(conn) -> dict:
    """The three fixed what-if cases on Home, each computed by what_if_summary (so by core.what_if)."""
    return {"examples": [{"id": e["id"], **what_if_summary(conn, e["add"], e["remove"], e["person"])}
                         for e in WHATIF_EXAMPLES]}


def holdings(conn, person: str | None = None) -> dict:
    """For "Try your own" and Cancel ripple's chips: what the person holds or pays for (removable; `kind` is the
    product's kind: credit_card, membership, phone_plan, ...) and the products they don't hold (addable)."""
    who = person or core.me()
    held = [dict(r) for r in conn.execute(
        "MATCH (:Person {id: $p})-[:HAS|PAYS_FOR]->(x:Product|Bundle|Service) "
        "RETURN DISTINCT x.id AS id, x.name AS name, labels(x)[0] AS label, x.kind AS kind ORDER BY name LIMIT 100",
        {"p": who})]
    ids = {x["id"] for x in held}
    addable = [dict(r) for r in conn.execute(
        "MATCH (x:Product) WHERE x.synthetic IS NULL OR x.synthetic = false "
        "RETURN x.id AS id, x.name AS name ORDER BY name LIMIT 100") if r["id"] not in ids]
    return {"held": held, "addable": addable}


GRAPH_MAX_NODES = 80
SOURCE_KIND = {"credit_card": "card", "phone_plan": "plan", "health_plan": "plan", "library_card": "library",
               "employer": "employer", "library": "library"}
GIVES_KIND = {"Service": "service", "Protection": "protection", "Credit": "credit", "Stipend": "stipend",
              "Discount": "discount"}


def graph_view(conn, person: str | None = None) -> dict:
    """The person's own graph, for "Your graph" (#/graph): {person, nodes: [{id, label, name, kind, held, coverage?}],
    edges: [{from, to, type, cost? ($/yr), via_product?, choice_group?, chosen?}], dropped: {not_held, discounts,
    over_cap}}. Sources: what they HAS / PAYS_FOR / WORKS_AT / MEMBER_OF; then what those INCLUDES / CONTAINS /
    PROVIDES. A pick-one INCLUDES counts only for the CHOSE pick (others held: false). A service paid directly that a
    source also gives is drawn with what sources give, reached by the PAYS_FOR edge. At most GRAPH_MAX_NODES nodes:
    not-held items are dropped first, then discounts, then the rest. No findings here: the page highlights from
    duplicates / expiring. Read-only."""
    who = person or core.me()
    me = next(iter(conn.execute("MATCH (p:Person {id: $p}) RETURN p.id AS id, p.name AS name LIMIT 1", {"p": who})))
    src = [dict(r) for r in conn.execute(
        "MATCH (:Person {id: $p})-[r:HAS|PAYS_FOR|WORKS_AT|MEMBER_OF]->(x:Product|Bundle|Service|Provider) "
        "RETURN type(r) AS type, x.id AS id, labels(x)[0] AS label, x.name AS name, x.kind AS kind, "
        "r.monthly AS monthly, r.via_product AS via_product ORDER BY id LIMIT 200", {"p": who})]
    gives = [dict(r) for r in conn.execute(
        "MATCH (me:Person {id: $p})-[:HAS|PAYS_FOR|WORKS_AT|MEMBER_OF]->(x:Product|Bundle|Provider)"
        "-[i:INCLUDES|CONTAINS|PROVIDES]->(y:Service|Protection|Credit|Stipend|Discount) "
        "RETURN DISTINCT x.id AS src, type(i) AS type, i.choice_group AS choice_group, y.id AS id, "
        "labels(y)[0] AS label, y.name AS name, y.coverage AS coverage, "
        "i.choice_group IS NULL OR EXISTS { MATCH (me)-[c:CHOSE]->(z:Service) "
        "WHERE c.choice_group = i.choice_group AND z.id = y.id } AS chosen "
        "ORDER BY id, src LIMIT 500", {"p": who})]
    given = {g["id"] for g in gives}
    nodes: dict[str, dict] = {who: {"id": who, "label": "Person", "name": me["name"], "kind": "person", "held": True}}
    edges = []
    for s in src:
        if s["label"] == "Service" and s["id"] in given:
            kind = "service"                                   # paid directly and given by a source: drawn as given
        elif s["label"] in ("Bundle", "Service"):
            kind = "subscription"
        else:
            kind = SOURCE_KIND.get(s["kind"], "membership")
        nodes.setdefault(s["id"], {"id": s["id"], "label": s["label"], "name": s["name"], "kind": kind, "held": True})
        e = {"from": who, "to": s["id"], "type": s["type"]}
        if s["monthly"] is not None:
            e["cost"] = round(s["monthly"] * 12, 2)
        if s["via_product"]:
            e["via_product"] = s["via_product"]
        edges.append(e)
    for g in gives:
        n = nodes.setdefault(g["id"], {"id": g["id"], "label": g["label"], "name": g["name"],
                                       "kind": GIVES_KIND[g["label"]], "held": False})
        n["held"] = n["held"] or g["chosen"]
        if g["coverage"]:
            n["coverage"] = g["coverage"]
        e = {"from": g["src"], "to": g["id"], "type": g["type"]}
        if g["choice_group"]:
            e.update(choice_group=g["choice_group"], chosen=g["chosen"])
        edges.append(e)
    dropped = {"not_held": 0, "discounts": 0, "over_cap": 0}
    for why, test in (("not_held", lambda n: not n["held"]), ("discounts", lambda n: n["kind"] == "discount")):
        if len(nodes) > GRAPH_MAX_NODES:
            out = [k for k, n in nodes.items() if test(n)]
            dropped[why] = len(out)
            for k in out:
                del nodes[k]
    if len(nodes) > GRAPH_MAX_NODES:                           # what sources give goes last, sources stay
        order = sorted(nodes, key=lambda k: nodes[k]["kind"] in GIVES_KIND.values())
        for k in order[GRAPH_MAX_NODES:]:
            del nodes[k]
            dropped["over_cap"] += 1
    edges = [e for e in edges if e["from"] in nodes and e["to"] in nodes]
    return {"person": who, "nodes": list(nodes.values()), "edges": edges, "dropped": dropped}


class UnknownPerson(ValueError):
    pass


def people(conn) -> dict:
    """{people: [{id, name, role, synthetic, is_me}]}: your own setup ('you') first when there is one, then the
    default person (is_me), then by name."""
    rows = conn.execute("MATCH (p:Person) RETURN p.id AS id, p.name AS name, p.role AS role, "
                        "coalesce(p.synthetic, true) AS synthetic, coalesce(p.is_me, false) AS is_me "
                        "ORDER BY p.id = 'you' DESC, is_me DESC, name LIMIT 50")
    return {"people": [dict(r) for r in rows]}


def query_text(conn, file: str) -> dict:
    """The Cypher file behind a finding (queries/<file>.cypher), for "See the graph behind this". (Not `name`: the
    worker's call(name, **kwargs) takes that one.)"""
    if not re.fullmatch(r"[a-z0-9_]+", file or "") or not (core.QUERIES / f"{file}.cypher").is_file():
        return {"file": file, "found": False}
    return {"file": f"queries/{file}.cypher", "found": True, "cypher": (core.QUERIES / f"{file}.cypher").read_text()}


SAMPLE_GUIDE = core.ROOT / "data" / "demo" / "northwind-benefits.txt"


def sample_guide(conn) -> dict:
    """The demo benefits text the Intake screen starts with (synthetic employer). Reads a file; no graph access."""
    return {"file": "data/demo/northwind-benefits.txt", "synthetic": True, "text": SAMPLE_GUIDE.read_text().strip()}


# ---------------------------------------------------------------------------------------------------------------------
# Registry: name -> (function(conn, **kwargs), description). HTTP and MCP both dispatch through this.
REGISTRY = {
    "summary": (lambda conn, person=None: core.summary(conn, person=person),
                "Headline: Save $X/yr (best setup) · Use $Y by <date> (at stake)."),
    "my_perks": (lambda conn, person=None: core.my_perks(conn, person=person),
                 "Everything I'm entitled to, grouped by source, each with its path."),
    "duplicates": (lambda conn, person=None: core.duplicates(conn, person=person),
                   "Q1: services/protections I get 2+ ways, with waste per year."),
    "expiring": (lambda conn, days=30, person=None: core.expiring(conn, days=int(days), person=person),
                 "Q2: unactivated, unused or expiring."),
    "cancel_ripple": (lambda conn, product, person=None: core.cancel_ripple(conn, product, person=person),
                      "Q3: what cancelling X loses."),
    "best_setup": (lambda conn, goal=None, person=None: core.best_setup(conn, goal, person=person),
                   "Q4: greedy keep/drop plan for a goal."),
    "am_i_covered": (lambda conn, kind, context=None, person=None: core.am_i_covered(conn, kind, person=person),
                     "Q5: protections of a kind."),
    "product_value": (lambda conn, product, person=None: core.product_value(conn, product, person=person),
                      "Q6: worth to me vs fee."),
    "keep_or_cancel": (lambda conn, product=None, goal=None, person=None:
                       {"items": core.keep_or_cancel(conn, goal, product, person=person)},
                       "Q7: explainable keep/cancel score with reasons and paths."),
    "what_if": (lambda conn, add=(), remove=(), person=None: core.what_if(conn, list(add), list(remove), person=person),
                "Q8: hypothetical add/remove, before vs after. Never writes."),
    "plan_event": (plan_event, "Q9: life event checklist; creates the LifeEvent from kind/start/end/place/categories "
                               "when no event id is given (default: the person's earliest planned event)."),
    "log_usage": (lambda conn, item, amount=None, date=None: log_usage(conn, item, amount, date),
                  "Log a use: service -> USES strength +1 (max 10), last_used; credit/stipend -> Usage this period."),
    "weekly_brief": (lambda conn, person=None: core.weekly_brief(conn, person=person),
                     "Watcher: activate, use by, renewals, money found."),
    "renewals": (lambda conn, days=365, person=None: {"items": core.renewals(conn, days=int(days), person=person)},
                 "Products I hold that renew within `days` (default a year), each with its path."),
    "run_cypher": (run_cypher, "Read-only Cypher: labeled nodes only, LIMIT 100, always rolled back."),
    "propose_perks": (propose_perks, "Intake step 1: validate extracted perks, preview, proposal id. Writes nothing."),
    "confirm_perks": (confirm_perks, "Intake step 2: write a confirmed proposal (source='user')."),
    "what_if_summary": (lambda conn, add=(), remove=(), person=None: what_if_summary(conn, add, remove, person),
                        "Page adapter: what_if condensed (cost per year, what you'd lose with usage, new overlaps)."),
    "whatif_examples": (whatif_examples, "Page adapter: Home's three what-if examples, computed by what_if."),
    "holdings": (holdings, "Page adapter: what the person holds or pays for, and the products they could add."),
    "people": (people, "Page adapter: the people in the graph: your own setup ('you', synthetic: false) when you've "
                       "saved one, then the synthetic demo personas, the default first."),
    "nodes": (nodes, "Page adapter: name, label, source_url, as_of of every node id that routes refer to, and the "
                     "ADD_ON edge (price, source_url, as_of) of each add-on the person pays for through a product."),
    "graph_view": (graph_view, "The person's own graph (Your graph, #/graph): nodes {id, label, name, kind, held, "
                               "coverage?} and edges {from, to, type, cost?, via_product?, choice_group?, chosen?}; "
                               "sources, then what they include/contain/provide; max 80 nodes. Read-only."),
    "sample_guide": (sample_guide, "Page adapter: the demo benefits guide text (data/demo/northwind-benefits.txt)."),
    "query_text": (query_text, "Page adapter: the Cypher file behind a finding (queries/<file>.cypher)."),
    "setup_catalog": (lambda conn: setup.setup_catalog(conn),
                      "Build your setup: what can be picked (cards, phone plan + add-ons, memberships + pick-one "
                      "perks, streaming and subscriptions with prices, the synthetic employer), from graph.rl."),
    "setup_person": (lambda conn, name=None, items=None, uses=None, credits=None, dry_run=False:
                     setup.setup_person(conn, name, items, uses, credits, dry_run),
                     "Build your setup (POST): add or replace the 'you' person (source='user'); dry_run previews."),
    "remove_setup": (lambda conn: setup.remove_setup(conn), "Build your setup (POST): delete the 'you' person."),
}
# Endpoints that write: the HTTP server takes them by POST only, and they are page tools, never MCP tools.
WRITES = {"confirm_perks", "log_usage", "setup_person", "remove_setup"}   # plan_event too creates, but its read form is a GET


def call(conn, name: str, /, **kwargs):          # positional-only: `name` is free as a parameter (setup_person)
    fn, _ = REGISTRY[name]
    if kwargs.get("person") is not None:          # every read takes an optional person (default: core.me())
        if not list(conn.execute("MATCH (p:Person {id: $id}) RETURN p.id AS id LIMIT 1", {"id": kwargs["person"]})):
            raise UnknownPerson(f"unknown person {kwargs['person']!r}")
    return jsonable(fn(conn, **kwargs))
