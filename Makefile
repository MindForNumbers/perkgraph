# the project venv when there is one (it has the relate client), else python3 on PATH; override with PY=...
PY ?= $(if $(wildcard .venv/bin/python3),.venv/bin/python3,python3)

.PHONY: smoke check graph reset demo serve test export pages

# Refuse while another process has graph.rl open. Needs the relate CLI; without it (a judge who only pip-installed the
# client) the check is skipped rather than misreporting the store as open.
LOCK_CHECK = [ ! -e graph.rl ] || ! command -v relate >/dev/null 2>&1 || \
	relate --database graph.rl --read-only --mode table "RETURN 1" >/dev/null 2>&1 || \
	{ echo "graph.rl is open in another process (the MCP server or make serve): stop it first" >&2; exit 1; }

smoke:  ## Relate feature smoke tests (in-memory)
	$(PY) scripts/smoke_test.py --write

check:  ## validate data/providers/*.yaml (source_url, as_of, references)
	$(PY) scripts/check_data.py

graph: check  ## build graph.rl from data/providers/*.yaml + data/personas/*.yaml
	$(PY) importers/import_all.py --out graph.rl

reset:  ## demo starts clean: delete private/user_perks.yaml (your Intake perks and your setup) and rebuild graph.rl
	@$(LOCK_CHECK)
	rm -f private/user_perks.yaml
	$(MAKE) graph

demo:   ## print every finding with its path (reads graph.rl; stop the server first)
	$(PY) -m server.demo

PORT ?= 8765
serve:  ## HTTP JSON on 127.0.0.1:$(PORT) (Claude Desktop runs MCP itself: see README)
	$(PY) -m server --http $(PORT)

export:  ## write every API response the page uses to web/data/, copy web/ to dist/ (static site; stop the server first)
	@$(LOCK_CHECK)
	$(PY) scripts/export_web.py

test:
	$(PY) -m pytest -q tests

PAGES_DIR ?= .gh-pages
pages:  ## make export, then commit dist/ (+ .nojekyll) to the gh-pages branch via a git worktree. Does not push.
	@[ ! -e private/user_perks.yaml ] || { echo "private/user_perks.yaml exists: graph.rl may hold your own perks." \
	  "Run make reset (or move the file away and make graph) before publishing." >&2; exit 1; }
	@$(LOCK_CHECK)
	@$(PY) scripts/export_web.py --check-public
	@[ -z "$$(git status --porcelain)" ] || echo "note: uncommitted changes; publishing the working tree as it is"
	$(MAKE) export
	@[ ! -e $(PAGES_DIR) ] || git worktree remove --force $(PAGES_DIR)
	@if git show-ref --verify --quiet refs/heads/gh-pages; then \
	  git worktree add $(PAGES_DIR) gh-pages; \
	else \
	  git worktree add --orphan -b gh-pages $(PAGES_DIR); \
	fi
	find $(PAGES_DIR) -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
	cp -R dist/. $(PAGES_DIR)/
	touch $(PAGES_DIR)/.nojekyll
	git -C $(PAGES_DIR) add -A
	@if git -C $(PAGES_DIR) diff --cached --quiet; then echo "gh-pages: no changes"; \
	else git -C $(PAGES_DIR) commit -q -m "Publish dist/ from $$(git rev-parse --short HEAD)" && \
	  echo "gh-pages: committed $$(git -C $(PAGES_DIR) rev-parse --short HEAD) (not pushed)"; fi
	git worktree remove $(PAGES_DIR)
	@echo "To publish: git push origin gh-pages"
