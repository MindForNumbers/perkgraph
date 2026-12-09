"""Optional Ember chat in the page (spec: Agent → Layers (2)): a Claude model answers follow-ups by calling PerkGraph's
read-only tools on graph.rl.

- Off unless ANTHROPIC_API_KEY is set. The key is read from the environment only: never logged, never sent to the
  browser, never written to disk. Model from PERKGRAPH_MODEL (default claude-sonnet-5-5).
- Tools: READ_TOOLS below and nothing else. Intake (propose_perks, confirm_perks), log_usage and plan_event creation are
  never offered, and a call to any other name is refused. Every call runs for the request's person, through the
  server's worker queue (the only thread that touches graph.rl).
- Limits: MAX_ROUNDS tool rounds, MAX_TOKENS per reply, the last MAX_MESSAGES messages of at most MAX_CHARS each,
  DEADLINE_S for the whole request.
- Errors come back as one plain sentence, never a stack trace.
Findings are informational, not financial advice. Ember never cancels, buys or sends anything.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Callable

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_ROUNDS = 6
MAX_TOKENS = 1024
MAX_MESSAGES = 10
MAX_CHARS = 2000
DEADLINE_S = 60.0
MAX_RESULT_CHARS = 24_000            # one tool result, as sent to the model
CANT_REACH = "Ember couldn't reach the model. Try again in a moment."
# Models that take the server-side refusal fallback ("default" routes by refusal category).
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}

PAGE_NOTE = """

In this page chat (where these differ from the rules above, these win: the panel already shows paths and the
not-financial-advice line)
- The person is a synthetic demo persona (id {person!r}); every tool already runs for them. In run_cypher, $person
  is bound to their id, e.g. MATCH (me:Person {{id: $person}})-[:HAS]->(p:Product) RETURN p.name.
- Only read tools are available here. For Intake (a pasted benefits guide), logging a use or creating a life event,
  tell the person to ask Ember in Claude Code (the PerkGraph MCP server).
- Earlier assistant turns may be answers the page wrote from the same tools; call a tool again before relying on them.
- Answer in at most ~120 words: one direct sentence first, then up to 4 short bullets. Use the person's name or 'you'.
  Don't repeat the informational/not-financial-advice line; the panel shows it. Don't write paths as text; the page
  shows them.
- Format: plain sentences, **bold** for a key figure, and "- " bullets. No headings, tables, links or code."""


class ChatError(Exception):
    """A plain message for the person (HTTP status in .status)."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def model() -> str:
    return os.environ.get("PERKGRAPH_MODEL") or DEFAULT_MODEL


def status() -> dict:
    return {"llm": bool(os.environ.get("ANTHROPIC_API_KEY")), "model": model()}


# ---------------------------------------------------------------------------------------------------------------------
# Tools: name -> (description, properties, required, kwargs for the registry call). Read-only, all of them.
def _s(desc: str) -> dict:
    return {"type": "string", "description": desc}


def _ids(desc: str) -> dict:
    return {"type": "array", "items": {"type": "string"}, "description": desc}


GOAL = _s("save_most | keep_favorites | travel | fewest_products (default: the person's own goal)")
PRODUCT = _s("a product id, or a bundle/service id the person pays for (ids appear in my_perks and other results)")

READ_TOOLS: dict[str, tuple[str, dict, list[str], Callable[[dict], dict]]] = {
    "summary": ("Headline numbers: Save $X/yr (best setup) and Use $Y by <date> (perks about to lapse). Never summed.",
                {}, [], lambda a: {}),
    "my_perks": ("Everything the person is entitled to, grouped by source, each with its path.", {}, [], lambda a: {}),
    "duplicates": ("Services/protections the person gets through 2+ routes; paid duplicates with annual waste and the "
                   "route to keep.", {}, [], lambda a: {}),
    "expiring": ("Credits, stipends and perks that are unactivated, unused, or lapse within `days` (default 30).",
                 {"days": {"type": "integer", "minimum": 1, "maximum": 400}}, [],
                 lambda a: {"days": int(a.get("days") or 30)}),
    "cancel_ripple": ("If the person cancels `product`: what is lost vs still covered, with paths.",
                      {"product": PRODUCT}, ["product"], lambda a: {"product": str(a["product"])}),
    "best_setup": ("Greedy keep/drop plan for a goal.", {"goal": GOAL}, [], lambda a: {"goal": a.get("goal")}),
    "am_i_covered": ("Protections of `kind`: limits, conditions and what each requires (e.g. pay with this card).",
                     {"kind": _s("rental_car | phone | travel | purchase | extended_warranty | roadside")}, ["kind"],
                     lambda a: {"kind": str(a["kind"])}),
    "product_value": ("What `product` is worth to the person (perks + credits used) vs its fee.",
                      {"product": PRODUCT}, ["product"], lambda a: {"product": str(a["product"])}),
    "keep_or_cancel": ("Explainable keep/cancel score per item: reasons with amounts and paths; verdict keep / close "
                       "call / consider cancelling / not enough data. Omit product for every item.",
                       {"product": PRODUCT, "goal": GOAL}, [],
                       lambda a: {"product": a.get("product"), "goal": a.get("goal")}),
    "what_if": ("Hypothetical: add and/or remove product/bundle/service ids; diff of duplicates, coverage, used "
                "services and annual cost. Never writes.",
                {"add": _ids("ids to add"), "remove": _ids("ids to remove")}, [],
                lambda a: {"add": [str(x) for x in a.get("add") or []], "remove": [str(x) for x in a.get("remove") or []]}),
    "what_if_summary": ("what_if condensed: cost per year, what would be lost (with usage), new overlaps. Never writes.",
                        {"add": _ids("ids to add"), "remove": _ids("ids to remove")}, [],
                        lambda a: {"add": [str(x) for x in a.get("add") or []],
                                   "remove": [str(x) for x in a.get("remove") or []]}),
    "plan_event": ("Checklist for an existing life event (trip, move, ...): what to use before it resets, what to "
                   "activate, which card per category, gaps. `event` = a LifeEvent id; omit for the person's first "
                   "planned event. Cannot create events here.",
                   {"event": _s("an existing LifeEvent id")}, [], lambda a: {"event": a.get("event")}),
    "weekly_brief": ("Watcher brief: activate, use by, renewals, money found.", {}, [], lambda a: {}),
    "run_cypher": ("Read-only Cypher against the graph (always rolled back). Label every node pattern, bound "
                   "variable-length paths (e.g. *1..4); LIMIT 100 is added if missing. $person is the person's id. "
                   "Prefer the dedicated tools.",
                   {"query": _s("one Cypher statement")}, ["query"], lambda a: {"query": str(a["query"])}),
}


def tool_defs() -> list[dict]:
    return [{"name": n, "description": d,
             "input_schema": {"type": "object", "properties": props, "required": req, "additionalProperties": False}}
            for n, (d, props, req, _) in READ_TOOLS.items()]


def run_tool(name: str, args: Any, person: str, call: Callable[..., Any]) -> Any:
    """Run one allowed tool for `person` through `call(name, **kwargs)`; raise PermissionError for any other name."""
    if name not in READ_TOOLS:
        raise PermissionError(f"tool {name!r} is not available in the page chat (read-only tools only)")
    args = args if isinstance(args, dict) else {}
    kwargs = READ_TOOLS[name][3](args)
    if name == "run_cypher":                   # run_cypher has no person argument: bind it as $person instead
        return call("run_cypher", query=kwargs["query"], params={"person": person})
    return call(name, **kwargs, person=person)


# ---------------------------------------------------------------------------------------------------------------------
# Paths and ids in tool results, for the page's source line.
PATH_KEYS = {"route", "path"}
ID_KEYS = PATH_KEYS | {"via", "route_items"}


def collect_paths(result: Any, paths: list, ids: list, max_paths: int = 8, max_ids: int = 30) -> None:
    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ID_KEYS and isinstance(v, list) and v and all(isinstance(i, str) for i in v):
                    if k in PATH_KEYS and v not in paths and len(paths) < max_paths:
                        paths.append(v)
                    for i in v:                 # node ids only: `via` also names edge types (PAYS_FOR, ...)
                        if not i.isupper() and i not in ids and len(ids) < max_ids:
                            ids.append(i)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(result)


# ---------------------------------------------------------------------------------------------------------------------
def clean_messages(messages: Any) -> list[dict]:
    """The last MAX_MESSAGES {role, content} turns, each at most MAX_CHARS, starting with a user turn and ending with
    one. Raises ChatError(400) when there is nothing to answer."""
    if not isinstance(messages, list):
        raise ChatError("messages must be a list of {role, content}", 400)
    out = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ChatError("each message needs role user or assistant", 400)
        text = m.get("content")
        if not isinstance(text, str) or not text.strip():
            continue
        out.append({"role": m["role"], "content": text.strip()[:MAX_CHARS]})
    out = out[-MAX_MESSAGES:]
    if not out or out[-1]["role"] != "user":
        raise ChatError("the last message must be the person's question", 400)
    if out[0]["role"] != "user":               # the page opened with Ember's own answer
        out.insert(0, {"role": "user", "content": "(I opened Ember on this screen.)"})
    return out


def make_client():
    import anthropic                            # only when chatting: the core app runs without the SDK

    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise ChatError("Ember chat is off: run make serve with ANTHROPIC_API_KEY set.", 503)
    return anthropic.Anthropic(api_key=key, timeout=DEADLINE_S, max_retries=1)


def chat(person: str, messages: Any, *, call: Callable[..., Any], instructions: str, client=None,
         deadline_s: float = DEADLINE_S) -> dict:
    """Answer the last user message for `person`. `call(name, timeout=..., **kwargs)` runs a registry entry on the
    worker. Returns {answer, tools_called, paths, ids, model}; raises ChatError with a plain message."""
    msgs = clean_messages(messages)
    end = time.monotonic() + deadline_s

    def left() -> float:
        t = end - time.monotonic()
        if t <= 0:
            raise ChatError("Ember ran out of time checking your graph. Try a narrower question.", 504)
        return t

    def wcall(name, **kw):
        return call(name, timeout=left(), **kw)

    people = {p["id"] for p in wcall("people")["people"]}
    if person not in people:
        raise ChatError(f"unknown person {person!r}", 400)
    client = client or make_client()
    m = model()
    extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if m in FALLBACK_MODELS else {}
    system = instructions + PAGE_NOTE.format(person=person)
    tools = tool_defs()
    called: list[dict] = []
    paths: list = []
    ids: list = []

    try:
        import anthropic
        api_error: tuple = (anthropic.APIError,)
    except ImportError:                         # tests with a fake client and no SDK
        api_error = ()

    def ask(last: bool):
        try:
            return client.beta.messages.create(
                model=m, max_tokens=MAX_TOKENS, system=system, messages=msgs, tools=tools,
                tool_choice={"type": "none"} if last else {"type": "auto"},
                output_config={"effort": "low"}, timeout=left(), **extra)
        except ChatError:
            raise
        except api_error as e:
            sys.stderr.write(f"ember_chat: model call failed: {type(e).__name__}\n")
            if type(e).__name__ == "AuthenticationError":
                raise ChatError("Ember couldn't reach the model: the API key was refused.") from None
            raise ChatError(CANT_REACH) from None

    for rnd in range(MAX_ROUNDS + 1):
        resp = ask(last=rnd == MAX_ROUNDS)      # after MAX_ROUNDS tool rounds the model must answer
        if resp.stop_reason == "refusal":
            return _out("Ember can't help with that one. Ask about your perks, cards or subscriptions.",
                        called, paths, ids, m)
        uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
        if resp.stop_reason != "tool_use" or not uses:
            text = "\n\n".join(b.text for b in resp.content if getattr(b, "type", None) == "text").strip()
            if resp.stop_reason == "max_tokens":
                text = (text + " …" if text else "That answer ran long and was cut off. Try a narrower question.")
            return _out(text or "Ember had nothing to add from your graph.", called, paths, ids, m)
        if rnd == MAX_ROUNDS:
            break
        msgs.append({"role": "assistant", "content": resp.content})
        results = []
        for b in uses:
            called.append({"name": b.name, "input": b.input if isinstance(b.input, dict) else {}})
            try:
                res = run_tool(b.name, b.input, person, wcall)
                collect_paths(res, paths, ids)
                text = json.dumps(res, default=str)
                if len(text) > MAX_RESULT_CHARS:
                    text = text[:MAX_RESULT_CHARS] + f' … [truncated: {len(text)} chars; ask a narrower question]'
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": text})
            except ChatError:
                raise
            except PermissionError as e:
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": str(e), "is_error": True})
            except TimeoutError:
                raise ChatError("Ember ran out of time checking your graph. Try a narrower question.", 504) from None
            except Exception as e:              # noqa: BLE001  (CypherRejected, bad ids, ...): tell the model
                msg = str(e) if type(e).__name__ in ("CypherRejected", "UnknownPerson", "KeyError", "ValueError",
                                                       "TypeError") else "the tool failed"
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": f"error: {msg}",
                                "is_error": True})
        msgs.append({"role": "user", "content": results})
    return _out(f"Ember stopped after {MAX_ROUNDS} rounds of graph lookups. Try a narrower question.",
                called, paths, ids, m)


def _out(answer: str, called: list, paths: list, ids: list, m: str) -> dict:
    return {"answer": answer, "tools_called": called, "paths": paths, "ids": ids, "model": m,
            "note": "Informational, not financial advice."}
