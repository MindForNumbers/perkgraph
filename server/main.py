"""Doubletake server: one process, one worker thread owning the only Relate connection, one queue for every request.

    python -m server --http 8765                 # the page (web/) at / and HTTP JSON at /api (make serve)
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
from urllib.parse import parse_qs, unquote, urlparse

import relate

from server import api, core, ember_llm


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

    def submit(self, name: str, /, **kwargs) -> concurrent.futures.Future:
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self.q.put((name, kwargs, fut))
        return fut

    def call(self, name: str, /, **kwargs):          # positional-only, as api.call
        return self.submit(name, **kwargs).result()

    async def acall(self, name: str, /, **kwargs):
        return await asyncio.wrap_future(self.submit(name, **kwargs))

    def stop(self) -> None:
        self.q.put(None)


# ---------------------------------------------------------------------------------------------------------------------
# HTTP: the page (web/) at / for GET, and JSON at /api/<name>.
WEB = core.ROOT / "web"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8", ".json": "application/json", ".txt": "text/plain; charset=utf-8",
                 ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".webp": "image/webp"}


def static_file(web: Path, url_path: str) -> Path | None:
    """The file under `web` that a URL path names, or None. / is index.html. No directory listing, no dotfiles, and
    nothing outside `web` (.., encoded .., absolute paths, symlinks out)."""
    rel = unquote(url_path).replace("\\", "/").lstrip("/") or "index.html"
    if "\x00" in rel or any(part.startswith(".") for part in rel.split("/")):
        return None
    if rel.split("/")[0] == "data":            # make export's copy for the static site: the live page uses /api
        return None
    root = web.resolve()
    try:
        p = (root / rel).resolve()
    except (OSError, ValueError):
        return None
    if not p.is_relative_to(root) or not p.is_file() or p.suffix not in CONTENT_TYPES:
        return None
    return p


# JSON: GET /api/<name>?k=v (add/remove as comma lists) or POST /api/<name> with a JSON body.
def make_http(worker: Worker, port: int, web: Path = WEB) -> ThreadingHTTPServer:
    LISTS = {"add", "remove", "categories"}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body) -> None:
            data = json.dumps(body, indent=1).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _static(self, url_path: str) -> None:
            f = static_file(web, url_path)
            if f is None:
                return self._send(404, {"error": f"not found: {url_path}"})
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPES[f.suffix])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _dispatch(self, kwargs: dict) -> None:
            path = urlparse(self.path).path.rstrip("/")
            if path == "/api":
                return self._send(200, {"service": "Doubletake", "note": "Informational, not financial advice.",
                                        "endpoints": {f"/api/{k}": d for k, (_, d) in api.REGISTRY.items()}})
            name = path.removeprefix("/api/")
            if name == "ember_status":                    # optional model chat (server/ember_llm.py): never the key
                return self._send(200, ember_llm.status())
            if name in ("ember_chat", "ember_extract"):
                return self._ember(name, kwargs)
            if not path.startswith("/api/") or name not in api.REGISTRY:
                return self._send(404, {"error": f"unknown endpoint {path}"})
            if name in api.WRITES and self.command != "POST":
                return self._send(405, {"error": f"{name} writes: POST a JSON body to /api/{name}"})
            try:
                self._send(200, worker.call(name, **kwargs))
            except (BrokenPipeError, ConnectionResetError):  # the client went away: nothing to answer
                return
            except (api.CypherRejected, api.UnknownPerson) as e:
                self._send(400, {"error": str(e)})
            except TypeError as e:
                self._send(400, {"error": f"bad parameters: {e}"})
            except Exception as e:                        # noqa: BLE001
                sys.stderr.write(f"http: /api/{name} failed: {type(e).__name__}: {e}\n")
                self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def _ember(self, name: str, body: dict) -> None:
            """ember_chat {person, messages}: a follow-up answer. ember_extract {person, text}: live Intake, which
            proposes perks from pasted text and writes nothing (confirm_perks saves, after the person's click)."""
            if self.command != "POST":
                what = "{person, messages}" if name == "ember_chat" else "{person, text}"
                return self._send(405, {"error": f"POST {what} to /api/{name}"})
            if not ember_llm.status()["llm"]:
                return self._send(503, {"error": "Ember chat is off: run make serve with ANTHROPIC_API_KEY set."})
            person = body.get("person") or core.me()
            call = lambda n, timeout, **kw: worker.submit(n, **kw).result(timeout)   # noqa: E731
            try:
                if name == "ember_chat":
                    out = ember_llm.chat(person, body.get("messages"), instructions=INSTRUCTIONS, call=call)
                else:
                    out = ember_llm.extract(person, body.get("text"), call=call)
            except ember_llm.ChatError as e:
                return self._send(e.status, {"error": str(e)})
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as e:                        # noqa: BLE001  never a stack trace to the page
                sys.stderr.write(f"http: /api/{name} failed: {type(e).__name__}\n")
                return self._send(502, {"error": ember_llm.CANT_REACH})
            self._send(200, out)

        def do_GET(self):                                 # noqa: N802
            url_path = urlparse(self.path).path
            if url_path != "/api" and not url_path.startswith("/api/"):
                return self._static(url_path)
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
INSTRUCTIONS = """You are Ember, the agent for Doubletake: one private graph of everything this person is entitled to
(cards, employer, carrier, memberships, streaming, insurer, library). Four jobs: Intake, Watcher, Advisor, What-if.

Facts and paths
- Answer only from these tools' results. If no tool result supports a claim, say you don't know or call a tool;
  never fill in perks, prices, limits or dates from memory.
- For every factual question, call a tool again, even if an earlier tool result in this conversation seems to answer
  it: the graph changes (Intake, log_usage, plan_event, rebuilds). Never answer from an earlier tool result.
- Every finding carries its path (`route`, `path`, `via`). Cite it for each finding you state,
  e.g. "Apple TV via Chase Sapphire Reserve -> Apple TV, and again via Verizon Unlimited Plus -> Apple One".
- Findings are informational, not financial advice: say so whenever you recommend keeping, cancelling or changing
  something.
- You never cancel, buy or send anything, and never say or imply that you did. You can draft a message or a list of
  steps for the person to act on themselves.

Intake (pasted benefits guide, plan page or welcome email)
- Always: extract the perks, call propose_perks, show the person the preview (and any warnings) in plain language, and
  call confirm_perks only after they say yes. Never call confirm_perks on your own.
- When the text says the employer (or a plan) covers or provides a membership or service itself, not a cash allowance
  ("covers your gym membership at partner gyms", "provides Headspace"), propose a Service that the employer PROVIDES
  (type Service, from = the employer id, with a category), not a Stipend. Only money ("$50/month wellness allowance",
  "reimburses up to $500") is a Stipend. Put the sentence you read in `quote`.
- Categories: use an existing category (gym -> fitness, meditation app -> wellness, food delivery -> delivery);
  propose_perks maps close words itself and says so in `warnings`. A new category is created only when nothing close
  exists; the preview then says "new category". Tell the person either way.
- If propose_perks returns `questions` (a service you already use or pay for is in the same category), ask each one
  before anything else, e.g. "Is your current gym a partner gym?". If yes, call propose_perks again with that item's
  `id` set to `existing_id`, so it links to the service you have (that is what shows a paid duplicate). If no, keep
  the proposal as is. Then show the preview and wait for a yes.
- Confirmed perks are stored with source='user' in graph.rl and in the local, gitignored private/user_perks.yaml.

Watcher, Advisor, What-if
- weekly_brief, expiring and summary for the Watcher; keep_or_cancel, product_value, am_i_covered, cancel_ripple and
  duplicates for the Advisor; what_if and best_setup for What-if. what_if never changes the graph.
- log_usage records that the person used a service or a credit (only when they tell you so). plan_event with kind,
  start, end, place and categories creates a life event, then returns its checklist.
- run_cypher is read-only (always rolled back), needs labeled nodes, e.g. MATCH (s:Service) ...; prefer the dedicated
  tools.
- The demo persona (Alex) and the Northwind Labs employer are synthetic; example Stacks are examples, not real users."""


def make_mcp(worker: Worker):
    from mcp.server.mcpserver import MCPServer

    mcp = MCPServer("perkgraph", title="Doubletake",   # id stays "perkgraph" so existing client configs keep working
                    description="Doubletake: take a second look at everything you pay for. Informational, not financial advice.",
                    instructions=INSTRUCTIONS)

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
        conditions and what each requires (e.g. pay with this card). `answer` is one line to start from; dispatch_only
        lists hotlines where you pay the provider (never real coverage). `context` is free text, for your answer only."""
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
    async def plan_event(event: str | None = None, kind: str | None = None, start: str | None = None,
                         end: str | None = None, place: str | None = None,
                         categories: list[str] | None = None) -> dict:
        """Life event checklist: what to use before it resets, what to activate, which card to pay with per category,
        and gaps. Give an existing LifeEvent id as `event`, or (no id) create one: kind (trip | move | new_job | baby |
        big_purchase), start and end (YYYY-MM-DD), place, categories (Category ids, e.g. travel, rental_car, dining).
        With neither, uses the persona's first planned event."""
        return await worker.acall("plan_event", event=event, kind=kind, start=start, end=end, place=place,
                                  categories=categories)

    @mcp.tool()
    async def log_usage(item: str, amount: float | None = None, date: str | None = None) -> dict:
        """Record that the person used something (only when they say so). item = a Service id: USES strength +1
        (max 10) and last_used = date. item = a Credit or Stipend id: adds `amount` (required) to that period's Usage.
        date = YYYY-MM-DD, default today."""
        return await worker.acall("log_usage", item=item, amount=amount, date=date)

    @mcp.tool()
    async def graph_view() -> dict:
        """My own graph as nodes and edges: me, my sources (cards, plans, memberships, employer, library, direct
        subscriptions) and what they include/contain/provide (services, protections, credits, stipends, discounts).
        Edges carry type, cost ($/yr) for what I pay, via_product for add-ons. Max 80 nodes. Read-only."""
        return await worker.acall("graph_view")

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
        conditions?, requires?, needs_activation?, id? (existing service id to link), quote? (the sentence read)}].
        Rule: if the text says the employer covers or provides a membership or service (not a cash allowance), send a
        Service from the employer (it PROVIDES it), not a Stipend; a Stipend whose quote says so is rejected.
        If `questions` come back (a service already used or paid for in the same category), ask the person (e.g. "Is
        your current gym a partner gym?"); on yes, propose again with that item's id = existing_id to link it.
        Validates against the schema and returns a preview + proposal_id. Writes nothing."""
        return await worker.acall("propose_perks", items=items)

    @mcp.tool()
    async def confirm_perks(proposal_id: str) -> dict:
        """Intake step 2, only after the person confirms the preview: writes the proposal (source='user') to the
        graph and to the local private/user_perks.yaml (kept by `make graph`), and returns the re-run duplicates and
        expiring results."""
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
        sys.stderr.write(f"cannot open {a.db}: {e}\n(is another Doubletake server or a relate CLI using it?)\n")
        return 5
    httpd = make_http(worker, a.http) if a.http is not None else None
    if httpd:
        sys.stderr.write(f"Doubletake HTTP on http://127.0.0.1:{httpd.server_port}/api  (db {a.db})\n")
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
