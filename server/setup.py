"""Build your setup (docs/perkgraph-spec.md, "Build your setup"): a real person enters what they hold, how often they
use it, and what they've used of their yearly credits; Doubletake adds them as (:Person {id: 'you'}) so every screen
works for them. Live only: page tools (POST), never MCP tools.

setup_catalog   what can be picked, from graph.rl (read-only)
setup_person    validate, resolve to ops, write in one transaction (replacing any earlier setup), keep the ops in
                private/user_perks.yaml under `setup:`; dry_run=True only previews
remove_setup    delete 'you' and its Usage nodes, drop `setup:` from the file

Every write is source='user' and starts at 'you' (or a usage:you:* Usage node): curated data and the demo people are
never touched. Only WHICH products, how often you use them, and a rough share of yearly credits: no account numbers,
balances or identifiers.
"""
from __future__ import annotations

import os
import re
from datetime import timedelta

import yaml

from server import core

YOU = "you"
FREQS = {"daily": (8, 1), "weekly": (5, 4), "monthly": (3, 20), "rarely": (1, 100), "never": (0, None)}
CREDIT_ANSWERS = {"none", "some", "all", "not_activated"}
MAX_ITEMS = 60
GROUPS = [                                     # (key, label, how an item of it is found)
    ("cards", "Cards"),
    ("phone", "Phone plan"),
    ("memberships", "Memberships & plans"),
    ("subscriptions", "Streaming & subscriptions"),
    ("employer", "Employer"),
]
PRODUCT_GROUP = {"credit_card": "cards", "phone_plan": "phone", "membership": "memberships",
                 "health_plan": "memberships", "library_card": "memberships"}
# labels and relationship types a setup op may use (never from input)
NODE_LABELS = {"Person", "Usage"}
END_LABELS = {"Product", "Bundle", "Service", "Provider", "Credit", "Stipend", "Usage"}
REL_TYPES = {"HAS", "PAYS_FOR", "CHOSE", "WORKS_AT", "USES", "ACTIVATED", "LOGGED", "OF"}


class SetupError(ValueError):
    pass


def user_perks_path():
    from server import api                    # one place decides where private/user_perks.yaml is
    return api.user_perks_path()


# ---------------------------------------------------------------------------------------------------------------------
def setup_catalog(conn) -> dict:
    """{groups: [{key, label, items: [{id, label, name, kind, price, synthetic, add_ons, choices, gives, credits}]}],
    services: {id: name}, credits: {id: {name, label, amount, period, needs_activation, from}}}. `gives` = the
    services the item itself gives (a pick-one perk only once picked: see `choices`); `credits` = its yearly credits
    and stipends with an amount (step 3). Read-only."""
    gives: dict[str, list[str]] = {}
    for r in conn.execute(
            "MATCH (x:Product|Bundle|Provider)-[i:INCLUDES|CONTAINS|PROVIDES]->(s:Service) "
            "WHERE i.choice_group IS NULL RETURN x.id AS x, s.id AS s ORDER BY s LIMIT 2000"):
        gives.setdefault(r["x"], []).append(r["s"])
    choices: dict[str, dict[str, list[str]]] = {}
    for r in conn.execute(
            "MATCH (x:Product)-[i:INCLUDES]->(s:Service) WHERE i.choice_group IS NOT NULL "
            "RETURN x.id AS x, i.choice_group AS g, s.id AS s ORDER BY s LIMIT 200"):
        choices.setdefault(r["x"], {}).setdefault(r["g"], []).append(r["s"])
    add_ons: dict[str, list[dict]] = {}
    for r in conn.execute(
            "MATCH (p:Product)-[a:ADD_ON]->(t:Bundle|Service) RETURN p.id AS p, t.id AS id, t.name AS name, "
            "labels(t)[0] AS label, a.monthly_price AS monthly ORDER BY t.name LIMIT 200"):
        add_ons.setdefault(r["p"], []).append({"id": r["id"], "name": r["name"], "label": r["label"],
                                               "monthly": r["monthly"]})
    credits_of: dict[str, list[str]] = {}
    credits: dict[str, dict] = {}
    for r in conn.execute(
            "MATCH (x:Product|Provider)-[i:INCLUDES|PROVIDES]->(c:Credit|Stipend) "
            "WHERE c.period = 'annual' AND c.amount IS NOT NULL "
            "RETURN x.id AS x, c.id AS id, c.name AS name, labels(c)[0] AS label, c.amount AS amount, "
            "coalesce(i.needs_activation, c.needs_activation, false) AS needs_activation ORDER BY c.name LIMIT 300"):
        credits_of.setdefault(r["x"], []).append(r["id"])
        credits[r["id"]] = {"name": r["name"], "label": r["label"], "amount": r["amount"], "period": "annual",
                            "needs_activation": r["needs_activation"], "from": r["x"]}
    items: dict[str, list[dict]] = {k: [] for k, _ in GROUPS}

    def item(row, group, price=None):
        i = row["id"]
        items[group].append({
            "id": i, "label": row["label"], "name": row["name"], "kind": row.get("kind"), "price": price,
            "synthetic": bool(row.get("synthetic")), "add_ons": add_ons.get(i, []),
            "choices": [{"group": g, "options": opts} for g, opts in sorted(choices.get(i, {}).items())],
            "gives": gives.get(i, [i] if row["label"] == "Service" else []), "credits": credits_of.get(i, [])})

    for r in conn.execute("MATCH (p:Product) WHERE coalesce(p.synthetic, false) = false "
                          "RETURN p.id AS id, 'Product' AS label, p.name AS name, p.kind AS kind, "
                          "p.annual_fee AS annual_fee, p.monthly_price AS monthly ORDER BY p.name LIMIT 200"):
        r = dict(r)
        g = PRODUCT_GROUP.get(r["kind"])
        if g:
            item(r, g, {"annual": r["annual_fee"]} if r["annual_fee"] is not None
                 else {"monthly": r["monthly"]} if r["monthly"] is not None else None)
    for r in conn.execute("MATCH (b:Bundle) WHERE b.monthly_price IS NOT NULL AND coalesce(b.synthetic, false) = false "
                          "RETURN b.id AS id, 'Bundle' AS label, b.name AS name, b.monthly_price AS monthly "
                          "ORDER BY b.name LIMIT 200"):
        item(dict(r), "subscriptions", {"monthly": r["monthly"]})
    for r in conn.execute("MATCH (s:Service) WHERE (s.retail_monthly IS NOT NULL OR s.retail_annual IS NOT NULL) "
                          "AND coalesce(s.synthetic, false) = false "
                          "RETURN s.id AS id, 'Service' AS label, s.name AS name, s.retail_monthly AS monthly, "
                          "s.retail_annual AS annual ORDER BY s.name LIMIT 200"):
        item(dict(r), "subscriptions", {"monthly": r["monthly"]} if r["monthly"] is not None else {"annual": r["annual"]})
    for r in conn.execute("MATCH (p:Provider) WHERE p.kind = 'employer' RETURN p.id AS id, 'Provider' AS label, "
                          "p.name AS name, p.kind AS kind, p.synthetic AS synthetic ORDER BY p.name LIMIT 20"):
        item(dict(r), "employer")
    items["subscriptions"].sort(key=lambda x: x["name"].lower())
    names = {r["id"]: r["name"] for r in conn.execute("MATCH (s:Service) RETURN s.id AS id, s.name AS name LIMIT 500")}
    return {"groups": [{"key": k, "label": label, "items": items[k]} for k, label in GROUPS],
            "services": names, "credits": credits, "current": _current(conn)}


def _current(conn) -> dict | None:
    """Your saved answers (private/user_perks.yaml setup.input) while 'you' is in the graph: the screen starts from
    them, so editing your setup doesn't mean entering it again."""
    if not list(conn.execute("MATCH (p:Person {id: $you}) RETURN p.id AS id LIMIT 1", {"you": YOU})):
        return None
    try:
        path = user_perks_path()
        doc = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
        return (doc.get("setup") or {}).get("input")
    except Exception:                            # noqa: BLE001  a broken file only means starting from blank
        return None


# ---------------------------------------------------------------------------------------------------------------------
def _resolve(conn, name, items, uses, credits) -> tuple[dict, list[dict], list[str]]:
    """Check every input against the catalog and turn it into ops ({op: node|rel, ...}) and preview lines."""
    cat = setup_catalog(conn)
    by_id = {i["id"]: (g["key"], i) for g in cat["groups"] for i in g["items"]}
    errors = []
    if not isinstance(items, list) or not items:
        raise SetupError("pick at least one thing you have")
    if len(items) > MAX_ITEMS:
        raise SetupError(f"at most {MAX_ITEMS} items")
    picks = []
    for raw in items:
        it = {"id": raw} if isinstance(raw, str) else dict(raw or {})
        if it.get("id") not in by_id:
            errors.append(f"unknown item {it.get('id')!r}")
            continue
        picks.append(it)
    if errors:
        raise SetupError("; ".join(errors))
    if len({p["id"] for p in picks}) != len(picks):
        raise SetupError("an item is picked twice")
    if sum(1 for p in picks if by_id[p["id"]][0] == "phone") > 1:
        raise SetupError("pick one phone plan")
    if sum(1 for p in picks if by_id[p["id"]][0] == "employer") > 1:
        raise SetupError("pick one employer")

    t = core.today()
    nm = (name or "").strip()
    if nm and (len(nm) > 30 or not re.fullmatch(r"[\w .'\-]+", nm)):
        raise SetupError("the name: up to 30 letters, spaces, dots, apostrophes or hyphens")
    person = {"name": nm or "You", "synthetic": False, "is_me": False, "goal": "save_most",
              "nudge_style": "monthly_checkin"}
    ops: list[dict] = [{"op": "node", "label": "Person", "id": YOU, "props": person}]
    lines: list[str] = []
    rel = lambda t_, lb, b, props=None, la="Person", a=YOU: ops.append(   # noqa: E731
        {"op": "rel", "type": t_, "from": [la, a], "to": [lb, b], "props": props or {}})
    gives: dict[str, str | None] = {}            # service id -> the product it needs activating with (or None)
    yearly: set[str] = set()
    needs_act = {r["s"]: r["p"] for r in conn.execute(
        "MATCH (p:Product)-[i:INCLUDES]->(s:Service) WHERE i.needs_activation = true AND p.id IN $ids "
        "RETURN p.id AS p, s.id AS s LIMIT 200", {"ids": [p["id"] for p in picks]})}
    for p in picks:
        g, it = by_id[p["id"]]
        i = it["id"]
        if g == "employer":
            rel("WORKS_AT", "Provider", i)
            lines.append(f"you work at {it['name']}")
        elif it["label"] == "Product":
            rel("HAS", "Product", i)
            lines.append(f"you have {it['name']}")
        else:                                    # a direct subscription: price from the data
            pr = it["price"] or {}
            monthly = pr.get("monthly") if pr.get("monthly") is not None else round(pr["annual"] / 12, 2)
            rel("PAYS_FOR", it["label"], i, {"monthly": monthly})
            lines.append(f"you pay for {it['name']} (${monthly:,.2f}/mo)")
        for s in it["gives"]:
            gives.setdefault(s, needs_act.get(s))
        yearly.update(it["credits"])
        offered = {a["id"]: a for a in it["add_ons"]}
        for a in p.get("add_ons") or []:
            if a not in offered:
                raise SetupError(f"{it['name']} has no add-on {a!r}")
            rel("PAYS_FOR", offered[a]["label"], a, {"monthly": offered[a]["monthly"], "via_product": i, "via": "add_on"})
            lines.append(f"you pay for {offered[a]['name']} through {it['name']} (${offered[a]['monthly']:,.2f}/mo)")
            listed = by_id.get(a, (None, None))[1]
            for s in (listed["gives"] if listed else [a] if offered[a]["label"] == "Service" else _contains(conn, a)):
                gives.setdefault(s, None)
        groups = {c["group"]: c["options"] for c in it["choices"]}
        for grp, picked in (p.get("choices") or {}).items():
            if picked not in groups.get(grp, []):
                raise SetupError(f"{it['name']}: {picked!r} is not a choice in {grp!r}")
            rel("CHOSE", "Service", picked, {"choice_group": grp, "via_product": i, "since": t})
            lines.append(f"you chose {cat['services'].get(picked, picked)} with {it['name']}")
            gives.setdefault(picked, None)

    for s, freq in (uses or {}).items():
        if s not in gives:
            raise SetupError(f"usage for {s!r}, which nothing you picked gives you")
        if freq in (None, ""):
            continue
        if freq not in FREQS:
            raise SetupError(f"{s}: how often must be one of {', '.join(FREQS)}")
        strength, ago = FREQS[freq]
        props = {"freq": freq, "strength": strength}
        if ago is not None:
            props["last_used"] = t - timedelta(days=ago)
        rel("USES", "Service", s, props)
        if gives[s] and freq != "never":         # you use it, so it's activated
            rel("ACTIVATED", "Service", s, {"on": t, "via_product": gives[s]})
    n_uses = sum(1 for o in ops if o.get("type") == "USES")
    if n_uses:
        lines.append(f"how often you use {n_uses} of them")

    for c, ans in (credits or {}).items():
        if c not in yearly:
            raise SetupError(f"credit {c!r} is not a yearly credit of something you picked")
        if ans in (None, ""):
            continue
        if ans not in CREDIT_ANSWERS:
            raise SetupError(f"{c}: answer one of {', '.join(sorted(CREDIT_ANSWERS))}")
        info = cat["credits"][c]
        if ans == "not_activated":
            continue                             # Q2 shows it as not activated
        if info["needs_activation"]:
            rel("ACTIVATED", info["label"], c, {"on": t})
        used = {"none": 0, "some": round(info["amount"] / 2, 2), "all": info["amount"]}[ans]
        uid = f"usage:{YOU}:{c}:{t.year}"
        ops.append({"op": "node", "label": "Usage", "id": uid,
                    "props": {"period": str(t.year), "used_amount": used, "synthetic": False}})
        rel("OF", info["label"], c, la="Usage", a=uid)
        rel("LOGGED", "Usage", uid)
        lines.append(f"you used {'none' if not used else 'all' if ans == 'all' else 'about half'} of "
                     f"{info['name']} this year")
    counts = {"products": sum(1 for o in ops if o.get("type") in ("HAS", "WORKS_AT")),
              "subscriptions": sum(1 for o in ops if o.get("type") == "PAYS_FOR"),
              "services": len(gives), "uses": n_uses,
              "credits": sum(1 for o in ops if o.get("op") == "node" and o["label"] == "Usage")}
    return counts, ops, lines


def _contains(conn, bundle: str) -> list[str]:
    return [r["s"] for r in conn.execute("MATCH (b:Bundle {id: $b})-[:CONTAINS]->(s:Service) RETURN s.id AS s LIMIT 50",
                                         {"b": bundle})]


def _clear(conn) -> None:
    """Delete the earlier setup: its usage rows, then every source='user' edge from 'you'."""
    conn.execute("MATCH (:Person {id: $you})-[:LOGGED]->(u:Usage) WHERE u.source = 'user' DETACH DELETE u",
                 {"you": YOU})
    conn.execute("MATCH (:Person {id: $you})-[r]->(t:Product|Bundle|Service|Provider|Credit|Stipend|Usage) "
                 "WHERE r.source = 'user' DELETE r", {"you": YOU})


def apply_ops(conn, ops: list[dict]) -> None:
    """MERGE the ops (labels and types from fixed sets, values as $parameters), source='user'. Caller commits."""
    for op in ops:
        if op["op"] == "node":
            assert op["label"] in NODE_LABELS
            conn.execute(f"MERGE (n:{op['label']} {{id: $id}}) SET n += $props, n.source = 'user'",
                         {"id": op["id"], "props": op["props"]})
        else:
            (la, a), (lb, b), t = op["from"], op["to"], op["type"]
            assert la in NODE_LABELS and lb in END_LABELS and t in REL_TYPES
            n = conn.execute(f"MATCH (a:{la} {{id: $a}}), (b:{lb} {{id: $b}}) MERGE (a)-[r:{t}]->(b) "
                             "SET r = $props, r.source = 'user' RETURN count(r) AS n",
                             {"a": a, "b": b, "props": op["props"]}).single()["n"]
            if n != 1:
                raise RuntimeError(f"could not link {la} {a} -[{t}]-> {lb} {b}")


def setup_person(conn, name=None, items=None, uses=None, credits=None, dry_run=False) -> dict:
    try:
        counts, ops, lines = _resolve(conn, name, items, uses or {}, credits or {})
    except SetupError as e:
        return {"ok": False, "errors": [str(e)]}
    c = counts
    preview = (f"Doubletake will add you with {c['products']} product{'s' * (c['products'] != 1)}, "
               f"{c['subscriptions']} subscription{'s' * (c['subscriptions'] != 1)} and "
               f"{c['services']} service{'s' * (c['services'] != 1)} they give you"
               + (f", how often you use {c['uses']}" if c["uses"] else "")
               + (f", and {c['credits']} yearly credit answer{'s' * (c['credits'] != 1)}" if c["credits"] else "") + ".")
    if dry_run is True or str(dry_run).lower() in ("true", "1"):
        return {"ok": True, "dry_run": True, "person": YOU, "preview": preview, "lines": lines, "counts": counts}
    replaced = bool(list(conn.execute("MATCH (p:Person {id: $you}) RETURN p.id AS id LIMIT 1", {"you": YOU})))
    conn.autocommit = False
    try:
        _clear(conn)
        apply_ops(conn, ops)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    kept, note = _keep(ops, {"name": (name or "").strip() or None, "items": items, "uses": uses or {},
                             "credits": credits or {}})
    return {"ok": True, "person": YOU, "replaced": replaced, "preview": preview, "lines": lines, "counts": counts,
            "source": "user", "kept_in": kept, **note}


def remove_setup(conn) -> dict:
    existed = bool(list(conn.execute("MATCH (p:Person {id: $you}) RETURN p.id AS id LIMIT 1", {"you": YOU})))
    conn.autocommit = False
    try:
        conn.execute("MATCH (:Person {id: $you})-[:LOGGED]->(u:Usage) DETACH DELETE u", {"you": YOU})
        conn.execute("MATCH (p:Person {id: $you}) DETACH DELETE p", {"you": YOU})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    kept, note = _keep(None)
    return {"ok": True, "removed": existed, "kept_in": kept, **note}


def _keep(ops: list[dict] | None, given: dict | None = None) -> tuple[str | None, dict]:
    """Replace (or, with None, drop) the `setup:` entry of private/user_perks.yaml; Intake's `confirmed:` stays.
    Dropping it deletes the file when nothing but empty sections would be left."""
    path = user_perks_path()
    try:
        doc = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
        if ops is None:
            doc.pop("setup", None)
            if not any(doc.values()):                # nothing left but empty sections: no file, so make pages works
                path.unlink(missing_ok=True)
                return None, {}
            if not path.exists():
                return None, {}
        else:
            doc["setup"] = {"person": YOU, "saved_on": core.today(), "input": given, "ops": ops}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text("# Your own data, local only (gitignored). `confirmed:` = perks you confirmed through Ember Intake;\n"
                       "# `setup:` = Build your setup (the 'you' person). `make graph` loads both with source='user';\n"
                       "# `make reset` deletes this file.\n" + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
        os.replace(tmp, path)
        return str(path), {}
    except Exception as e:                       # noqa: BLE001  graph.rl already has it: say so
        return None, {"warning": f"saved in graph.rl but not in {path}: {e}; `make graph` would drop it"}
