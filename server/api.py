"""PerkGraph API: every function the server exposes over HTTP JSON and MCP, each taking the worker's connection first.

Reads come from server/core.py. Two things here touch the store:
- run_cypher: agent-written Cypher, checked (labeled node patterns, bounded var-length, one statement), LIMIT 100
  appended when missing, run in a transaction that is ALWAYS rolled back.
- Intake: propose_perks validates agent-extracted perks against the schema and returns a preview + proposal id
  (writes nothing); confirm_perks writes that proposal with source='user' (MERGE on id, $parameters only) and re-runs
  duplicates / expiring. The agent never cancels, buys or sends anything.
Findings are informational, not financial advice.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime

from server import core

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
FIELDS = {"type", "name", "id", "from", "category", "amount", "period", "use_by", "needs_activation", "kind", "limit",
          "coverage", "conditions", "requires", "notes", "source_url"}
# label of the thing a perk hangs off -> relationship from it
ATTACH = {"Provider": "PROVIDES", "Product": "INCLUDES"}
_proposals: dict[str, dict] = {}                        # only touched on the worker thread


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:48]


def _one(conn, q: str, **p):
    rows = [dict(r) for r in conn.execute(q, p)]
    return rows[0] if rows else None


def propose_perks(conn, items: list[dict], person: str | None = None) -> dict:
    """Validate agent-extracted perks; return a preview and a proposal id. Writes nothing."""
    who = person or core.me()
    errors, warnings, ops, lines = [], [], [], []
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
            existing = _one(conn, "MATCH (s:Service) WHERE s.id = $id OR toLower(s.name) = toLower($name) "
                                  "RETURN s.id AS id, s.name AS name, s.source AS source LIMIT 1",
                            id=nid or "", name=name)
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
        ops.append({"op": "rel", "type": ATTACH[host_label], "from": [host_label, src], "to": [label, nid],
                    "props": {k: v for k, v in (("needs_activation", it.get("needs_activation")),) if v is not None}})
        cat = it.get("kind") if t == "Protection" else it.get("category")
        if cat:
            cat = _slug(cat)
            if not _one(conn, "MATCH (c:Category {id: $id}) RETURN c.id AS id", id=cat):
                warnings.append(f"{where}: new category {cat!r}")
                ops.append({"op": "node", "label": "Category", "id": cat, "props": {"name": cat.replace("_", " ")}})
            rel = "IN_CATEGORY" if t in ("Service", "Protection") else "APPLIES_TO"
            ops.append({"op": "rel", "type": rel, "from": [label, nid], "to": ["Category", cat], "props": {}})
        if t == "Protection" and it.get("requires"):
            ops.append({"op": "rel", "type": "REQUIRES", "from": [label, nid], "to": ["Product", src],
                        "props": {"condition": it["requires"]}})
        lines.append(f"{'create' if create else 'link'} {t} {name!r} ({nid}) from {src}"
                     + (f", {it.get('amount')}/{it.get('period')}" if it.get("amount") else "")
                     + (f", use by {use_by}" if use_by else "") + (f", category {cat}" if cat else ""))
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings, "preview": lines}
    pid = uuid.uuid4().hex[:12]
    _proposals[pid] = {"person": who, "ops": ops, "lines": lines}
    return {"ok": True, "proposal_id": pid, "preview": lines, "warnings": warnings, "writes": "nothing yet",
            "next": "show the preview to the user; call confirm_perks(proposal_id) only after they confirm"}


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
    after = core.duplicates(conn, who)
    new_dups = sorted({r["id"] for r in after["paid"] + after["free_overlaps"]}
                      - {r["id"] for r in before["paid"] + before["free_overlaps"]})
    return {"ok": True, "written": prop["lines"], "source": "user",
            "new_duplicates": new_dups, "duplicates": jsonable(after), "expiring": jsonable(core.expiring(conn, person=who))}


# ---------------------------------------------------------------------------------------------------------------------
# Registry: name -> (function(conn, **kwargs), description). HTTP and MCP both dispatch through this.
def _plan_event(conn, event: str | None = None):
    return core.plan_event(conn, event)


REGISTRY = {
    "summary": (lambda conn: core.summary(conn), "Headline: Save $X/yr (best setup) · Use $Y by <date> (at stake)."),
    "my_perks": (lambda conn: core.my_perks(conn), "Everything I'm entitled to, grouped by source, each with its path."),
    "duplicates": (lambda conn: core.duplicates(conn), "Q1: services/protections I get 2+ ways, with waste per year."),
    "expiring": (lambda conn, days=30: core.expiring(conn, days=int(days)), "Q2: unactivated, unused or expiring."),
    "cancel_ripple": (lambda conn, product: core.cancel_ripple(conn, product), "Q3: what cancelling X loses."),
    "best_setup": (lambda conn, goal=None: core.best_setup(conn, goal), "Q4: greedy keep/drop plan for a goal."),
    "am_i_covered": (lambda conn, kind, context=None: core.am_i_covered(conn, kind), "Q5: protections of a kind."),
    "product_value": (lambda conn, product: core.product_value(conn, product), "Q6: worth to me vs fee."),
    "keep_or_cancel": (lambda conn, product=None, goal=None: {"items": core.keep_or_cancel(conn, goal, product)},
                       "Q7: explainable keep/cancel score with reasons and paths."),
    "what_if": (lambda conn, add=(), remove=(): core.what_if(conn, list(add), list(remove)),
                "Q8: hypothetical add/remove, before vs after. Never writes."),
    "plan_event": (_plan_event, "Q9: life event checklist (use before reset, activate, pay with, gaps)."),
    "weekly_brief": (lambda conn: core.weekly_brief(conn), "Watcher: activate, use by, renewals, money found."),
    "run_cypher": (run_cypher, "Read-only Cypher: labeled nodes only, LIMIT 100, always rolled back."),
    "propose_perks": (propose_perks, "Intake step 1: validate extracted perks, preview, proposal id. Writes nothing."),
    "confirm_perks": (confirm_perks, "Intake step 2: write a confirmed proposal (source='user')."),
}


def call(conn, name: str, **kwargs):
    fn, _ = REGISTRY[name]
    return jsonable(fn(conn, **kwargs))
