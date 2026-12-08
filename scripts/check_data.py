#!/usr/bin/env python3
"""Validate data/providers/*.yaml without Relate.

Checks:
- every product, bundle, perk edge, credit, discount, protection and add-on has source_url and as_of,
  except items in a provider file marked `synthetic: true` (those must say synthetic instead);
- every id referenced anywhere is defined in some provider file;
- a service defined in several files never gets two different retail prices;
- a credit's or stipend's use_by / expires_on is a date when present (deadline rule in the spec);
- each data/personas/*.yaml has the shared date demo_today, a synthetic person with a unique id, and refers only
  to curated ids (or its own synthetic services); exactly one person is_me (the default, Alex).

    python scripts/check_data.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PERIODS = {"monthly", "quarterly", "half_year", "annual", "anniversary_year", "every_4_years", "per_booking", "once"}
SOURCED = ["products", "bundles", "includes", "credits", "discounts", "add_ons", "protections"]


def main() -> int:
    errors: list[str] = []
    defined = {"product": set(), "bundle": set(), "service": set(), "provider": set(), "category": set()}
    prices: dict[str, tuple[float, str]] = {}
    refs: list[tuple[str, str, str]] = []
    counts = {k: 0 for k in SOURCED + ["stipends"]}

    files = sorted((ROOT / "data" / "providers").glob("*.yaml"))
    docs = []
    for f in files:
        doc = yaml.safe_load(f.read_text()) or {}
        docs.append((f, doc))
        prov = doc.get("provider") or {}
        if "id" not in prov:
            errors.append(f"{f.name}: missing provider.id")
        defined["provider"].add(prov.get("id"))
        for extra in doc.get("providers", []):
            defined["provider"].add(extra["id"])
        for p in doc.get("products", []):
            defined["product"].add(p["id"])
        for b in doc.get("bundles", []):
            defined["bundle"].add(b["id"])
        for s in doc.get("services", []):
            defined["service"].add(s["id"])
            if s.get("retail_monthly") is not None:
                prev = prices.get(s["id"])
                if prev and prev[0] != s["retail_monthly"]:
                    errors.append(f"{f.name}: service {s['id']} price {s['retail_monthly']} != {prev[0]} in {prev[1]}")
                prices[s["id"]] = (s["retail_monthly"], f.name)

    for f, doc in docs:
        synthetic = bool((doc.get("provider") or {}).get("synthetic"))
        for p in doc.get("products", []):
            if p.get("provider"):
                refs.append((f.name, "provider", p["provider"]))
        for b in doc.get("bundles", []):
            refs += [(f.name, "service", s) for s in b.get("contains", [])]
        for pair in doc.get("superset_of", []):
            refs += [(f.name, "service", s) for s in pair]

        for section in SOURCED + ["stipends"]:
            for i, item in enumerate(doc.get(section, [])):
                counts[section] += 1
                label = item.get("id") or item.get("service") or item.get("target") or i
                if section in ("credits", "stipends") and item.get("period") not in PERIODS:
                    errors.append(f"{f.name}: {section}[{label}] period {item.get('period')!r} not in {sorted(PERIODS)}")
                if section == "protections" and not item.get("name"):
                    errors.append(f"{f.name}: protections[{label}] needs a short name")
                if item.get("requires_billing") not in (None, "monthly", "annual"):
                    errors.append(f"{f.name}: {section}[{label}] requires_billing must be monthly or annual")
                for key in ("use_by", "expires_on"):
                    if key in item and not isinstance(item[key], date):
                        errors.append(f"{f.name}: {section}[{label}] {key} must be a date (or absent), got {item[key]!r}")
                if synthetic:
                    if item.get("synthetic") is not True:
                        errors.append(f"{f.name}: {section}[{label}] in a synthetic file must have synthetic: true")
                    continue
                if section == "stipends":
                    continue
                if section == "products" and item.get("monthly_price", 0) is None and "source_url" not in item:
                    continue  # placeholder plan with TODO price; nothing claimed yet
                if not item.get("source_url"):
                    errors.append(f"{f.name}: {section}[{label}] missing source_url")
                if not isinstance(item.get("as_of"), date):
                    errors.append(f"{f.name}: {section}[{label}] missing or non-date as_of")

        for inc in doc.get("includes", []):
            refs += [(f.name, "product", inc["product"]), (f.name, "service", inc["service"])]
        for item in doc.get("provides_services", []):
            refs.append((f.name, "service", item["service"]))
        for c in doc.get("credits", []) + doc.get("discounts", []) + doc.get("protections", []):
            if "product" in c:
                refs.append((f.name, "product", c["product"]))
            elif not synthetic:
                errors.append(f"{f.name}: {c.get('id')} has no product")
            for kind, rid in (c.get("applies_to") or {}).items():
                if kind in ("product", "bundle", "service"):
                    refs.append((f.name, kind, rid))
            refs += [(f.name, "service", s) for s in c.get("applies_to_services", [])]
        for a in doc.get("add_ons", []):
            refs += [(f.name, "product", p) for p in a["eligible_products"]]
            for kind, rid in a["target"].items():
                refs.append((f.name, kind, rid))

    credit_ids = {c["id"] for _, d in docs for c in d.get("credits", []) + d.get("stipends", [])}
    people, mes, todays, own_ids = {}, [], set(), {}
    for persona_path in sorted((ROOT / "data" / "personas").glob("*.yaml")):
        pd = yaml.safe_load(persona_path.read_text())
        pn = f"personas/{persona_path.name}"
        pid = pd["person"]["id"]
        if pid in people:
            errors.append(f"{pn}: person id '{pid}' also in {people[pid]}")
        people[pid] = pn
        if pd["person"].get("is_me"):
            mes.append(pid)
        if not isinstance(pd.get("demo_today"), date):
            errors.append(f"{pn}: demo_today must be a date (YYYY-MM-DD)")
        todays.add(pd.get("demo_today"))
        if pd["person"].get("synthetic") is not True:
            errors.append(f"{pn}: person must be marked synthetic: true")
        for s in pd.get("synthetic_services", []):
            defined["service"].add(s["id"])
        for oid in [s["id"] for s in pd.get("synthetic_services", [])] + [e["id"] for e in pd.get("life_events", [])]:
            if own_ids.setdefault(oid, pn) != pn:
                errors.append(f"{pn}: id '{oid}' also defined in {own_ids[oid]}")
        refs += [(pn, "product", h["product"]) for h in pd.get("holds", [])]
        refs += [(pn, "bundle", a["bundle"]) for a in pd.get("chosen_add_ons", [])]
        refs += [(pn, "service", c["picked"]) for c in pd.get("choices", [])]
        refs += [(pn, "bundle", p["bundle"]) if "bundle" in p else (pn, "service", p["service"])
                 for p in pd.get("pays_for", [])]
        refs += [(pn, "service", u["service"]) for u in pd.get("uses", [])]
        if pd.get("works_at"):
            refs.append((pn, "provider", pd["works_at"]))
        refs += [(pn, "provider", m) for m in pd.get("member_of", [])]
        for u in pd.get("usage", []):
            if u["of"] not in credit_ids:
                errors.append(f"{pn}: usage refers to undefined credit/stipend '{u['of']}'")
        for a in pd.get("activated", []):
            if a["perk"] not in credit_ids and a["perk"] not in defined["service"]:
                errors.append(f"{pn}: activated refers to undefined perk '{a['perk']}'")
    if people and mes != ["alex"]:
        errors.append(f"personas: exactly one person is_me (alex), found {mes}")
    if len(todays) > 1:
        errors.append(f"personas: demo_today differs between files: {sorted(map(str, todays))}")

    for fname, kind, rid in refs:
        if rid not in defined[kind]:
            errors.append(f"{fname}: references undefined {kind} '{rid}'")

    print(f"{len(files)} provider files | providers {len(defined['provider'])} | products {len(defined['product'])} | "
          f"bundles {len(defined['bundle'])} | services {len(defined['service'])}")
    print("items: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    for e in errors:
        print("ERROR", e)
    print("OK" if not errors else f"{len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
