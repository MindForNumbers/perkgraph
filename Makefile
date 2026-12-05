PY ?= python3

.PHONY: smoke check graph demo serve test

smoke:  ## Relate feature smoke tests (in-memory)
	$(PY) scripts/smoke_test.py --write

check:  ## validate data/providers/*.yaml (source_url, as_of, references)
	$(PY) scripts/check_data.py

graph: check  ## build graph.rl from data/providers/*.yaml + data/persona.yaml
	$(PY) importers/import_all.py --out graph.rl

demo:   ## print every finding with its path
	@echo "TODO: session 3"; exit 1

serve:  ## page + MCP tools
	@echo "TODO: session 3"; exit 1

test:
	$(PY) -m pytest -q tests
