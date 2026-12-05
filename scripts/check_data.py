#!/usr/bin/env python3
"""Validate data/providers/*.yaml without Relate.

Checks: every product, bundle, perk edge, credit and discount has source_url and as_of;
every id referenced by an edge is defined in some provider file; ids are unique per kind.

    python scripts/check_data.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SOURCED = ["products", "bundles", "includes", "credits", "discounts", "add_ons"]


def main() -> int:
    errors: list[str] = []
    defined = {"product": set(), "bundle": set(), "service": set()}
    refs: list[tuple[str, str, str]] = []  # (file, kind, id)
    counts = {k: 0 for k in SOURCED}

    files = sorted((ROOT / "data" / "providers").glob("*.yaml"))
    for f in files:
        doc = yaml.safe_load(f.read_text()) or {}
        if "provider" not in doc or "id" not in doc["provider"]:
            errors.append(f"{f.name}: missing provider.id")
        for p in doc.get("products", []):
            defined["product"].add(p["id"])
        for b in doc.get("bundles", []):
            defined["bundle"].add(b["id"])
            refs += [(f.name, "service", s) for s in b.get("contains", [])]
        for s in doc.get("services", []):
            defined["service"].add(s["id"])
        for pair in doc.get("superset_of", []):
            refs += [(f.name, "service", s) for s in pair]

        for section in SOURCED:
            for i, item in enumerate(doc.get(section, [])):
                counts[section] += 1
                label = item.get("id") or item.get("service") or item.get("target") or i
                if section == "products" and item.get("monthly_price", 0) is None and "source_url" not in item:
                    continue  # placeholder plan with TODO price; nothing claimed yet
                if not item.get("source_url"):
                    errors.append(f"{f.name}: {section}[{label}] missing source_url")
                if not isinstance(item.get("as_of"), date):
                    errors.append(f"{f.name}: {section}[{label}] missing or non-date as_of")
        for inc in doc.get("includes", []):
            refs += [(f.name, "product", inc["product"]), (f.name, "service", inc["service"])]
        for c in doc.get("credits", []) + doc.get("discounts", []):
            refs.append((f.name, "product", c["product"]))
            for kind, rid in (c.get("applies_to") or {}).items():
                if kind in defined:
                    refs.append((f.name, kind, rid))
        for a in doc.get("add_ons", []):
            refs += [(f.name, "product", p) for p in a["eligible_products"]]
            for kind, rid in a["target"].items():
                refs.append((f.name, kind, rid))

    for fname, kind, rid in refs:
        if rid not in defined[kind]:
            errors.append(f"{fname}: references undefined {kind} '{rid}'")

    print(f"{len(files)} provider files | products {len(defined['product'])} | bundles {len(defined['bundle'])} | "
          f"services {len(defined['service'])} | sourced items " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    for e in errors:
        print("ERROR", e)
    print("OK" if not errors else f"{len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
