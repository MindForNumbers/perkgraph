PY ?= python3

.PHONY: smoke check graph demo serve test

smoke:  ## Relate feature smoke tests (in-memory)
	$(PY) scripts/smoke_test.py --write

check:  ## validate data/providers/*.yaml (source_url, as_of, references)
	$(PY) scripts/check_data.py

graph: check  ## build graph.rl from data/providers/*.yaml + data/persona.yaml
	$(PY) importers/import_all.py --out graph.rl

demo:   ## print every finding with its path (reads graph.rl; stop the server first)
	$(PY) -m server.demo

PORT ?= 8765
serve:  ## HTTP JSON on 127.0.0.1:$(PORT) (Claude Desktop runs MCP itself: see README)
	$(PY) -m server --http $(PORT)

test:
	$(PY) -m pytest -q tests
