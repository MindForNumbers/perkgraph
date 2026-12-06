"""PerkGraph server: one process, one worker thread owning the only Relate connection, one queue for every request.

    python -m server --http 8765                 # HTTP JSON only (make serve)
    python -m server --mcp --http 8765           # MCP over stdio (for Claude Desktop) + the same HTTP JSON
    python -m server --mcp                       # MCP over stdio only

Only one process may open graph.rl for writing, and while it is open nothing else can read it (not even the relate
CLI). So run either `make serve` or Claude Desktop's MCP server, not both: if Claude Desktop launched it with --http,
the page/JSON is already being served by that process.
HTTP binds to 127.0.0.1 only. Findings are informational, not financial advice.
"""
from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import json
import queue
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import relate

from server import api, core


class Worker:
    """The only thread that touches graph.rl. Everything else submits work and waits for the result."""

    def __init__(self, db: Path):
        self.q: queue.Queue = queue.Queue()
        self.ready = concurrent.futures.Future()
        self.thread = threading.Thread(target=self._loop, args=(db,), name="relate-worker", daemon=True)
        self.thread.start()
        self.ready.result()                               # raise here if graph.rl cannot be opened (e.g. locked)

    def _loop(self, db: Path) -> None:
        try:
            conn = relate.connect(str(db))
        except Exception as e:                            # noqa: BLE001
            self.ready.set_exception(e)
            return
        self.ready.set_result(True)
        with conn:
            while True:
                job = self.q.get()
                if job is None:
                    break
                name, kwargs, fut = job
                if not fut.set_running_or_notify_cancel():
                    continue
                try:
                    fut.set_result(api.call(conn, name, **kwargs))
                except Exception as e:                    # noqa: BLE001
                    try:
                        conn.rollback()
                    except Exception:                     # noqa: BLE001
                        pass
                    conn.autocommit = True
                    fut.set_exception(e)

    def submit(self, name: str, **kwargs) -> concurrent.futures.Future:
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self.q.put((name, kwargs, fut))
        return fut

    def call(self, name: str, **kwargs):
        return self.submit(name, **kwargs).result()

    async def acall(self, name: str, **kwargs):
        return await asyncio.wrap_future(self.submit(name, **kwargs))

    def stop(self) -> None:
        self.q.put(None)


# ---------------------------------------------------------------------------------------------------------------------
# HTTP JSON: GET /api/<name>?k=v (add/remove as comma lists) or POST /api/<name> with a JSON body.
def make_http(worker: Worker, port: int) -> ThreadingHTTPServer:
    LISTS = {"add", "remove"}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body) -> None:
            data = json.dumps(body, indent=1).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _dispatch(self, kwargs: dict) -> None:
            path = urlparse(self.path).path.rstrip("/")
            if path in ("", "/api"):
                return self._send(200, {"service": "PerkGraph", "note": "Informational, not financial advice.",
                                        "endpoints": {f"/api/{k}": d for k, (_, d) in api.REGISTRY.items()}})
            name = path.removeprefix("/api/")
            if not path.startswith("/api/") or name not in api.REGISTRY:
                return self._send(404, {"error": f"unknown endpoint {path}"})
            try:
                self._send(200, worker.call(name, **kwargs))
            except api.CypherRejected as e:
                self._send(400, {"error": str(e)})
            except TypeError as e:
                self._send(400, {"error": f"bad parameters: {e}"})
            except Exception as e:                        # noqa: BLE001
                self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def do_GET(self):                                 # noqa: N802
            qs = parse_qs(urlparse(self.path).query)
            kwargs = {k: ([x for x in v[0].split(",") if x] if k in LISTS else v[0]) for k, v in qs.items()}
            self._dispatch(kwargs)

        def do_POST(self):                                # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, {"error": "body must be JSON"})
            self._dispatch(body if isinstance(body, dict) else {})

        def log_message(self, fmt, *args):                # stderr only: stdout belongs to MCP
            sys.stderr.write("http: " + fmt % args + "\n")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


# ---------------------------------------------------------------------------------------------------------------------
# MCP (stdio)
INSTRUCTIONS = """PerkGraph: one private graph of everything this person is entitled to (cards, employer, carrier,
memberships, streaming, insurer, library). You are Ember: Intake, Watcher, Advisor, What-if.
- Every finding carries a `route` / path: cite it when you explain ("via Chase Sapphire Reserve -> Apple TV").
- Findings are informational, not financial advice. Never cancel, buy or send anything; you only draft.
- Intake: extract perks from pasted text, call propose_perks, show the preview, and call confirm_perks only after the
  person says yes. what_if never changes the graph. run_cypher is read-only (always rolled back) and needs labeled
  nodes, e.g. MATCH (s:Service) ...; prefer the dedicated tools.
- The demo persona (Alex) is synthetic."""


def make_mcp(worker: Worker):
    from mcp.server.mcpserver import MCPServer

    mcp = MCPServer("perkgraph", instructions=INSTRUCTIONS)

    @mcp.tool()
    async def my_perks() -> dict:
        """Everything I'm entitled to, grouped by source (product, subscription, employer), each with its path."""
        return await worker.acall("my_perks")

    @mcp.tool()
    async def summary() -> dict:
        """Headline numbers: Save $X/yr (best setup) and Use $Y by <date> (perks about to lapse). Never summed."""
        return await worker.acall("summary")

    @mcp.tool()
    async def duplicates() -> dict:
        """Services/protections I get through 2+ routes; paid duplicates with annual waste and the route to keep."""
        return await worker.acall("duplicates")

    @mcp.tool()
    async def expiring(days: int = 30) -> dict:
        """Credits, stipends and perks that are unactivated, unused, or lapse within `days`."""
        return await worker.acall("expiring", days=days)

    @mcp.tool()
    async def cancel_ripple(product: str) -> dict:
        """If I cancel `product` (a product id, or a bundle/service I pay for): what is lost vs still covered."""
        return await worker.acall("cancel_ripple", product=product)

    @mcp.tool()
    async def best_setup(goal: str | None = None) -> dict:
        """Greedy keep/drop plan. goal: save_most | keep_favorites | travel | fewest_products (default: persona's)."""
        return await worker.acall("best_setup", goal=goal)

    @mcp.tool()
    async def am_i_covered(kind: str, context: str | None = None) -> dict:
        """Protections of `kind` (rental_car, phone, travel, purchase, extended_warranty, roadside): limits,
        conditions and what each requires (e.g. pay with this card). `context` is free text, for your answer only."""
        return await worker.acall("am_i_covered", kind=kind, context=context)

    @mcp.tool()
    async def product_value(product: str) -> dict:
        """What `product` is worth to me (perks used + credits used) vs its fee, and what it offers if fully used."""
        return await worker.acall("product_value", product=product)

    @mcp.tool()
    async def keep_or_cancel(product: str | None = None, goal: str | None = None) -> dict:
        """Explainable keep/cancel score per item: reasons with amounts and paths; verdict keep / close call /
        consider cancelling / not enough data. goal as in best_setup. Returns {items: [...]}."""
        return await worker.acall("keep_or_cancel", product=product, goal=goal)

    @mcp.tool()
    async def what_if(add: list[str] | None = None, remove: list[str] | None = None) -> dict:
        """Hypothetical: add product/bundle/service ids and/or remove items; diff duplicates, coverage, used
        services and annual cost (gross, then credits toward things I already pay for). Never writes."""
        return await worker.acall("what_if", add=add or [], remove=remove or [])

    @mcp.tool()
    async def plan_event(event: str | None = None) -> dict:
        """Life event checklist (default: the persona's first planned event): what to use before it resets, what to
        activate, which card to pay with per category, and gaps."""
        return await worker.acall("plan_event", event=event)

    @mcp.tool()
    async def weekly_brief() -> dict:
        """Watcher brief: activate, use by, renewals, money found; window set by the person's nudge_style."""
        return await worker.acall("weekly_brief")

    @mcp.tool()
    async def run_cypher(query: str, params: dict | None = None) -> dict:
        """Read-only Cypher against the graph. Every node pattern needs a label (or a variable bound with a label
        earlier); variable-length paths must be bounded; LIMIT 100 is added if missing; always rolled back."""
        try:
            return await worker.acall("run_cypher", query=query, params=params)
        except api.CypherRejected as e:
            return {"rejected": str(e)}

    @mcp.tool()
    async def propose_perks(items: list[dict]) -> dict:
        """Intake step 1. items: [{type: Service|Stipend|Credit|Discount|Protection, name, from: product id or
        employer/provider id, category?, amount?, period?, use_by? (YYYY-MM-DD), kind? (Protection), limit?,
        conditions?, requires?, needs_activation?, id? (existing service id to link)}]. Validates against the schema
        and returns a preview + proposal_id. Writes nothing."""
        return await worker.acall("propose_perks", items=items)

    @mcp.tool()
    async def confirm_perks(proposal_id: str) -> dict:
        """Intake step 2, only after the person confirms the preview: writes the proposal (source='user') and
        returns the re-run duplicates and expiring results."""
        return await worker.acall("confirm_perks", proposal_id=proposal_id)

    return mcp


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m server")
    ap.add_argument("--db", default=str(core.GRAPH))
    ap.add_argument("--http", type=int, default=None, help="serve HTTP JSON on 127.0.0.1:PORT")
    ap.add_argument("--mcp", action="store_true", help="serve MCP over stdio")
    a = ap.parse_args(argv)
    if not a.mcp and a.http is None:
        ap.error("give --http PORT and/or --mcp")
    try:
        worker = Worker(Path(a.db))
    except Exception as e:                                # noqa: BLE001
        sys.stderr.write(f"cannot open {a.db}: {e}\n(is another PerkGraph server or a relate CLI using it?)\n")
        return 5
    httpd = make_http(worker, a.http) if a.http is not None else None
    if httpd:
        sys.stderr.write(f"PerkGraph HTTP on http://127.0.0.1:{httpd.server_port}/api  (db {a.db})\n")
    try:
        if a.mcp:
            if httpd:
                threading.Thread(target=httpd.serve_forever, name="http", daemon=True).start()
            make_mcp(worker).run("stdio")
        else:
            httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if httpd:
            httpd.shutdown() if a.mcp else None
        worker.stop()
    return 0
