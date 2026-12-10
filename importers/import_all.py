#!/usr/bin/env python3
"""Build graph.rl from data/providers/*.yaml, data/personas/*.yaml and (when present) private/user_perks.yaml.

    python importers/import_all.py --out graph.rl [--user-perks private/user_perks.yaml]

private/user_perks.yaml is gitignored: the perks the person confirmed through Ember Intake (confirm_perks appends
each proposal's nodes and links) and, under `setup:`, their own setup from Build your setup (the 'you' person). They are replayed with source='user', so a rebuild keeps them. A user node whose id
now belongs to curated data, or a link whose endpoint no longer exists, is skipped with a warning.

Follows the Graph model in docs/perkgraph-spec.md. Every node is written with MERGE on `id` and gets a
`source` (the YAML file it came from); every value is a $parameter; rows are written in batches of
BATCH with a commit after each. The store is built in a temp file next to --out and moved into place
only when the import succeeds, so a failed run never leaves a half-built graph.rl.

A service defined in several files (e.g. hbo_max_ads) becomes one node: fields from the definition that
carries a source_url win, the rest fill in. Relate refuses map-valued properties, so nested maps are
flattened (upgrade: {bundle, extra_monthly} -> upgrade_bundle, upgrade_extra_monthly).
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict
from pathlib import Path

import relate
import yaml

ROOT = Path(__file__).resolve().parent.parent
BATCH = 2000
PERSONAS = ROOT / "data" / "personas"         # one synthetic demo person per file
USER_PERKS = Path(os.environ.get("PERKGRAPH_USER_PERKS") or ROOT / "private" / "user_perks.yaml")
USER_LABELS = {"Service", "Stipend", "Credit", "Discount", "Protection", "Category"}
USER_RELS = {"PROVIDES", "INCLUDES", "IN_CATEGORY", "APPLIES_TO", "REQUIRES"}
# Build your setup (server/setup.py): the 'you' person and its usage rows, and the edges from them
SETUP_LABELS = {"Person", "Usage"}
SETUP_RELS = {"HAS", "PAYS_FOR", "CHOSE", "WORKS_AT", "USES", "ACTIVATED", "LOGGED", "OF"}


def clean(d: dict, drop: tuple[str, ...] = ()) -> dict:
    """Props for Relate: drop structural keys and None values, flatten nested maps one level."""
    out = {}
    for k, v in d.items():
        if k in drop or v is None:
            continue
        if isinstance(v, dict):
            out.update({f"{k}_{k2}": v2 for k2, v2 in v.items() if v2 is not None})
        else:
            out[k] = v
    return out


class Graph:
    def __init__(self) -> None:
        self.defs: dict[tuple[str, str], list[tuple[bool, str, dict]]] = defaultdict(list)
        self.rels: dict[tuple[str, str, str], list[dict]] = defaultdict(list)

    def node(self, label: str, nid: str, props: dict, source: str) -> None:
        self.defs[(label, nid)].append((bool(props.get("source_url")), source, props))

    def rel(self, rtype: str, la: str, a: str, lb: str, b: str, props: dict, source: str) -> None:
        self.rels[(rtype, la, lb)].append({"a": a, "b": b, "props": {**props, "source": source}})

    def category(self, cid: str, source: str) -> None:
        self.node("Category", cid, {"name": cid.replace("_", " ")}, source)

    def merged_nodes(self) -> dict[str, list[dict]]:
        by_label: dict[str, list[dict]] = defaultdict(list)
        for (label, nid), defs in self.defs.items():
            defs = sorted(defs, key=lambda d: not d[0])  # sourced definition first (stable sort keeps file order)
            props: dict = {}
            for _, _, p in defs:
                for k, v in p.items():
                    props.setdefault(k, v)
            props["source"] = defs[0][1]
            by_label[label].append({"id": nid, "props": props})
        return by_label


def load_providers(g: Graph, files: list[Path]) -> dict[str, str]:
    """Returns perk id -> label for credits/stipends/discounts/protections (used by the persona)."""
    perk_label: dict[str, str] = {}
    for f in files:
        src = f"data/providers/{f.name}"
        doc = yaml.safe_load(f.read_text()) or {}
        top = doc["provider"]
        grouping = bool(doc.get("providers"))      # top-level provider only groups the file's real providers
        synthetic = bool(top.get("synthetic"))
        syn = {"synthetic": True} if synthetic else {}
        for p in ([] if grouping else [top]) + doc.get("providers", []):
            g.node("Provider", p["id"], clean(p, ("id",)), src)

        for p in doc.get("products", []):
            prov = p.get("provider") or (None if grouping else top["id"])
            if prov is None:
                sys.exit(f"{src}: product {p['id']} needs a provider (file groups several providers)")
            g.node("Product", p["id"], clean(p, ("id", "provider")), src)
            g.rel("OFFERS", "Provider", prov, "Product", p["id"], {}, src)

        for s in doc.get("services", []):
            props = clean(s, ("id", "category", "provider"))
            if s.get("provider"):
                props["provider_id"] = s["provider"]
            g.node("Service", s["id"], props, src)
            if s.get("category"):
                g.category(s["category"], src)
                g.rel("IN_CATEGORY", "Service", s["id"], "Category", s["category"], {}, src)

        for a, b in doc.get("superset_of", []):
            g.rel("SUPERSET_OF", "Service", a, "Service", b, {}, src)

        for b in doc.get("bundles", []):
            g.node("Bundle", b["id"], clean(b, ("id", "contains")), src)
            for s in b.get("contains", []):
                g.rel("CONTAINS", "Bundle", b["id"], "Service", s, {}, src)

        for inc in doc.get("includes", []):
            g.rel("INCLUDES", "Product", inc["product"], "Service", inc["service"],
                  clean(inc, ("product", "service")), src)

        for item in doc.get("provides_services", []):
            g.rel("PROVIDES", "Provider", top["id"], "Service", item["service"], clean(item, ("service",)), src)

        for a in doc.get("add_ons", []):
            (tlabel, tid), = a["target"].items()
            props = clean(a, ("target", "eligible_products"))
            for p in a["eligible_products"]:
                g.rel("ADD_ON", "Product", p, tlabel.capitalize(), tid, props, src)

        for section, label in (("credits", "Credit"), ("discounts", "Discount"),
                               ("protections", "Protection"), ("stipends", "Stipend")):
            for c in doc.get(section, []):
                perk_label[c["id"]] = label
                props = clean(c, ("id", "product", "applies_to", "applies_to_services", "requires"))
                g.node(label, c["id"], {**props, **syn}, src)
                edge = clean(c, tuple(k for k in c if k not in ("source_url", "as_of", "third_party", "needs_activation")))
                if c.get("product"):
                    g.rel("INCLUDES", "Product", c["product"], label, c["id"], edge, src)
                else:                                   # employer stipends/discounts
                    g.rel("PROVIDES", "Provider", top["id"], label, c["id"], {**edge, **syn}, src)
                for kind, rid in (c.get("applies_to") or {}).items():
                    if kind == "category":
                        g.category(rid, src)
                    g.rel("APPLIES_TO", label, c["id"], kind.capitalize(), rid, {}, src)
                for sid in c.get("applies_to_services", []):
                    g.rel("APPLIES_TO", label, c["id"], "Service", sid, {}, src)
                if label == "Protection":            # question 9 reaches protections through categories
                    g.category(c["kind"], src)
                    g.rel("IN_CATEGORY", "Protection", c["id"], "Category", c["kind"], {}, src)
                if c.get("requires"):
                    g.rel("REQUIRES", label, c["id"], "Product", c["product"], {"condition": c["requires"]}, src)
    return perk_label


def load_persona(g: Graph, path: Path, files: list[Path], perk_label: dict[str, str]) -> None:
    src = path.relative_to(ROOT).as_posix()
    d = yaml.safe_load(path.read_text())
    person = d["person"]
    me = person["id"]
    g.node("Person", me, {**clean(person, ("id",)), "demo_today": d["demo_today"]}, src)

    for h in d.get("holds", []):
        g.rel("HAS", "Person", me, "Product", h["product"], clean(h, ("product",)), src)

    # carrier perks the persona took: a paid PAYS_FOR edge to the bundle, priced from the product's ADD_ON
    add_on_price = {}
    choice_groups = {}
    for f in files:
        doc = yaml.safe_load(f.read_text()) or {}
        for a in doc.get("add_ons", []):
            for p in a["eligible_products"]:
                add_on_price[(p, *a["target"].values())] = a["monthly_price"]
        for inc in doc.get("includes", []):
            if inc.get("choice_group"):
                choice_groups[(inc["product"], inc["service"])] = inc["choice_group"]
    for a in d.get("chosen_add_ons", []):
        key = (a["product"], a["bundle"])
        if key not in add_on_price:
            sys.exit(f"{src}: chosen add-on {key} has no ADD_ON in provider data")
        g.rel("PAYS_FOR", "Person", me, "Bundle", a["bundle"],
              {"monthly": add_on_price[key], "via_product": a["product"], "via": "add_on"}, src)

    for c in d.get("choices", []):
        if choice_groups.get((c["product"], c["picked"])) != c["choice_group"]:
            sys.exit(f"{src}: choice {c} does not match an INCLUDES with that choice_group")
        g.rel("CHOSE", "Person", me, "Service", c["picked"],
              {"since": c["since"], "choice_group": c["choice_group"], "via_product": c["product"]}, src)

    for s in d.get("synthetic_services", []):
        g.node("Service", s["id"], clean(s, ("id", "category")), src)
        g.category(s["category"], src)
        g.rel("IN_CATEGORY", "Service", s["id"], "Category", s["category"], {}, src)

    for p in d.get("pays_for", []):                # a direct subscription to a service or a whole bundle
        if "bundle" in p:
            g.rel("PAYS_FOR", "Person", me, "Bundle", p["bundle"], clean(p, ("bundle",)), src)
        else:
            g.rel("PAYS_FOR", "Person", me, "Service", p["service"], clean(p, ("service",)), src)

    if d.get("works_at"):
        g.rel("WORKS_AT", "Person", me, "Provider", d["works_at"], {}, src)
    for m in d.get("member_of", []):
        g.rel("MEMBER_OF", "Person", me, "Provider", m, {}, src)

    for u in d.get("uses", []):
        g.rel("USES", "Person", me, "Service", u["service"], clean(u, ("service",)), src)

    for a in d.get("activated", []):
        if a["perk"] in perk_label:
            g.rel("ACTIVATED", "Person", me, perk_label[a["perk"]], a["perk"], {"on": a["on"]}, src)
        else:                                    # an included service that needs activation
            g.rel("ACTIVATED", "Person", me, "Service", a["perk"],
                  {"on": a["on"], "via_product": a["product"]}, src)

    for u in d.get("usage", []):
        period = str(u["period"])                # YAML reads `2026` as an int
        uid = f"usage:{me}:{u['of']}:{period}"
        g.node("Usage", uid, {"period": period, "used_amount": u["used_amount"], "synthetic": True}, src)
        g.rel("OF", "Usage", uid, perk_label[u["of"]], u["of"], {}, src)
        g.rel("LOGGED", "Person", me, "Usage", uid, {}, src)

    for e in d.get("life_events", []):
        g.node("LifeEvent", e["id"], {**clean(e, ("id", "categories")), "synthetic": True}, src)
        g.rel("PLANS", "Person", me, "LifeEvent", e["id"], {}, src)
        for c in e.get("categories", []):
            g.category(c, src)
            g.rel("IN_CATEGORY", "LifeEvent", e["id"], "Category", c, {}, src)


def load_user_perks(g: Graph, path: Path) -> int:
    """Replay confirmed Intake proposals (server/api.py confirm_perks) with source='user'. Returns ops applied."""
    doc = yaml.safe_load(path.read_text()) or {}
    curated = {k for k, defs in g.defs.items() if any(src != "user" for _, src, _ in defs)}
    applied = 0
    for entry in doc.get("confirmed") or []:
        nodes = [op for op in entry.get("ops", []) if op.get("op") == "node"]
        rels = [op for op in entry.get("ops", []) if op.get("op") == "rel"]
        for op in nodes:
            key = (op["label"], op["id"])
            if op["label"] not in USER_LABELS:
                print(f"  user perks: skipping {key}: label not allowed", file=sys.stderr)
            elif key in curated:
                if op["label"] != "Category":
                    print(f"  user perks: skipping {key}: id now belongs to curated data", file=sys.stderr)
            else:
                g.node(op["label"], op["id"], dict(op.get("props") or {}), "user")
                applied += 1
        for op in rels:
            (la, a), (lb, b) = op["from"], op["to"]
            if op["type"] not in USER_RELS or (la, a) not in g.defs or (lb, b) not in g.defs:
                print(f"  user perks: skipping {la} {a} -[{op['type']}]-> {lb} {b}: unknown endpoint or type",
                      file=sys.stderr)
                continue
            g.rel(op["type"], la, a, lb, b, dict(op.get("props") or {}), "user")
            applied += 1
    setup = doc.get("setup") or {}
    curated_people = {nid for (label, nid) in curated if label == "Person"}
    for op in setup.get("ops") or []:                  # nodes come first in the saved ops
        if op.get("op") == "node":
            if op["label"] not in SETUP_LABELS or (op["label"] == "Person" and op["id"] in curated_people):
                print(f"  your setup: skipping {op['label']} {op['id']}", file=sys.stderr)
                continue
            g.node(op["label"], op["id"], dict(op.get("props") or {}), "user")
        else:
            (la, a), (lb, b) = op["from"], op["to"]
            if op["type"] not in SETUP_RELS or (la, a) not in g.defs or (lb, b) not in g.defs:
                print(f"  your setup: skipping {la} {a} -[{op['type']}]-> {lb} {b}: unknown endpoint or type",
                      file=sys.stderr)
                continue
            g.rel(op["type"], la, a, lb, b, dict(op.get("props") or {}), "user")
        applied += 1
    return applied


def write(conn, g: Graph) -> None:
    def batched(rows):
        for i in range(0, len(rows), BATCH):
            yield rows[i:i + BATCH]

    for label, rows in sorted(g.merged_nodes().items()):
        q = f"UNWIND $rows AS row MERGE (n:{label} {{id: row.id}}) SET n += row.props"
        for chunk in batched(rows):
            conn.execute(q, {"rows": chunk})
            conn.commit()
        print(f"  {label:<11} {len(rows):>4} nodes")

    for (rtype, la, lb), rows in sorted(g.rels.items()):
        q = (f"UNWIND $rows AS row MATCH (a:{la} {{id: row.a}}), (b:{lb} {{id: row.b}}) "
             f"MERGE (a)-[r:{rtype}]->(b) SET r += row.props RETURN count(r) AS n")
        for chunk in batched(rows):
            n = conn.execute(q, {"rows": chunk}).single()["n"]
            if n != len(chunk):                  # a MATCH with a missing endpoint drops the row silently
                conn.rollback()
                sys.exit(f"{rtype} {la}->{lb}: wrote {n} of {len(chunk)} rows (an endpoint id is missing)")
            conn.commit()
        print(f"  {la}-[:{rtype}]->{lb}: {len(rows)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "graph.rl"))
    ap.add_argument("--user-perks", default=str(USER_PERKS), help="confirmed Intake perks (loaded when present)")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.suffix != ".rl":
        sys.exit("--out must end in .rl (Relate picks single-file storage from the extension)")
    tmp = out.with_name(out.stem + ".building.rl")   # must end in .rl too, or Relate makes a directory store
    if tmp.exists():
        tmp.unlink()

    files = sorted((ROOT / "data" / "providers").glob("*.yaml"))
    g = Graph()
    perk_label = load_providers(g, files)
    people = sorted(PERSONAS.glob("*.yaml"))
    for path in people:
        load_persona(g, path, files, perk_label)
    user = Path(args.user_perks)
    if user.exists():
        n = load_user_perks(g, user)
        print(f"loaded {n} user nodes/links from {user} (source='user'). This graph.rl now holds your own perks:"
              " don't commit it.", file=sys.stderr)

    print(f"building {tmp.name} from {len(files)} provider files + {len(people)} persona(s)")
    with relate.connect(str(tmp)) as conn:
        write(conn, g)
    os.replace(tmp, out)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
