# the project venv when there is one (it has the relate client), else python3 on PATH; override with PY=...
PY ?= $(if $(wildcard .venv/bin/python3),.venv/bin/python3,python3)

.PHONY: smoke check graph reset demo serve test export

smoke:  ## Relate feature smoke tests (in-memory)
	$(PY) scripts/smoke_test.py --write

check:  ## validate data/providers/*.yaml (source_url, as_of, references)
	$(PY) scripts/check_data.py

graph: check  ## build graph.rl from data/providers/*.yaml + data/persona.yaml
	$(PY) importers/import_all.py --out graph.rl

reset:  ## demo starts clean: delete private/user_perks.yaml (your confirmed Intake perks) and rebuild graph.rl
	@[ ! -e graph.rl ] || relate --database graph.rl --read-only --mode table "RETURN 1" >/dev/null 2>&1 || \
	  { echo "graph.rl is open in another process (the MCP server or make serve): stop it first" >&2; exit 1; }
	rm -f private/user_perks.yaml
	$(MAKE) graph

demo:   ## print every finding with its path (reads graph.rl; stop the server first)
	$(PY) -m server.demo

PORT ?= 8765
serve:  ## HTTP JSON on 127.0.0.1:$(PORT) (Claude Desktop runs MCP itself: see README)
	$(PY) -m server --http $(PORT)

export:  ## write every API response the page uses to web/data/, copy web/ to dist/ (static site; stop the server first)
	@[ ! -e graph.rl ] || relate --database graph.rl --read-only --mode table "RETURN 1" >/dev/null 2>&1 || \
	  { echo "graph.rl is open in another process (the MCP server or make serve): stop it first" >&2; exit 1; }
	$(PY) scripts/export_web.py

test:
	$(PY) -m pytest -q tests
