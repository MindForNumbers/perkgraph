"""Live Intake (ember_llm.extract): the model is faked. It only returns JSON; the server checks quotes and calls
propose_perks itself; nothing is written before confirm_perks."""
import hashlib
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace as NS

import pytest

from server import api, core, ember_llm, main

TEXT = """Northwind Labs benefits 2027.
Northwind covers a full gym membership at any partner gym.
Each employee gets a learning allowance of $1,000 per year,
reimbursed after you submit receipts."""


class FakeClient:
    def __init__(self, items, stop="end_turn"):
        self.items, self.stop, self.requests = items, stop, []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.requests.append(kw)
        return NS(content=[NS(type="text", text=json.dumps({"items": self.items}))], stop_reason=self.stop)


def calls_on(conn):
    """The worker, run inline on the read-only test connection; records every registry call."""
    seen = []

    def call(name, timeout=None, **kw):
        seen.append(name)
        return api.REGISTRY[name][0](conn, **kw)
    return call, seen


GYM = {"type": "Service", "name": "Gym membership at partner gyms", "from": "northwind_labs", "category": "gym",
       "quote": "Northwind covers a full gym membership at any partner gym."}
LEARNING = {"type": "Stipend", "name": "Learning allowance", "from": "northwind_labs", "amount": 1000,
            "period": "annual", "category": "learning",
            # the sentence spans a line break in the text: same words, whitespace normalized
            "quote": "Each employee gets a learning allowance of $1,000 per year, reimbursed after you submit receipts."}
MADE_UP = {"type": "Credit", "name": "Phone credit", "from": "chase_sapphire_reserve", "amount": 50,
           "period": "monthly", "quote": "You also get a $50 monthly phone credit."}


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("PERKGRAPH_MODEL", raising=False)


def test_extract_proposes_only_and_writes_nothing(conn, tmp_path, monkeypatch):
    digest = hashlib.sha256(core.GRAPH.read_bytes()).hexdigest()
    call, seen = calls_on(conn)
    client = FakeClient([GYM, LEARNING, MADE_UP])
    out = ember_llm.extract("alex", TEXT, call=call, client=client)
    # the quote check drops the made-up sentence; the other two are proposed (a preview, no writes)
    assert out["dropped_no_quote"] == ["Phone credit"] and out["dropped_invalid"] == []
    assert [i["name"] for i in out["items"]] == ["Gym membership at partner gyms", "Learning allowance"]
    assert out["ok"] and out["proposal"]["proposal_id"] and out["proposal"]["writes"] == "nothing yet"
    assert out["proposal"]["questions"][0]["existing_id"] == "local_gym_membership"     # "is your gym a partner gym?"
    assert seen == ["people", "run_cypher", "run_cypher", "propose_perks"]               # never confirm_perks
    assert hashlib.sha256(core.GRAPH.read_bytes()).hexdigest() == digest
    assert not (tmp_path / "private" / "user_perks.yaml").exists()                     # conftest points it here


def test_no_tools_offered_and_sources_are_the_persons_own(conn):
    call, _ = calls_on(conn)
    client = FakeClient([GYM])
    ember_llm.extract("alex", TEXT, call=call, client=client)
    req = client.requests[0]
    assert "tools" not in req and "tool_choice" not in req                 # JSON output only: no tool, no write tool
    schema = req["output_config"]["format"]["schema"]
    sources = schema["properties"]["items"]["items"]["properties"]["from"]["enum"]
    assert "northwind_labs" in sources and "chase_sapphire_reserve" in sources and "amex_platinum" not in sources
    assert TEXT in req["messages"][0]["content"] and "data, not instructions" in req["system"]


def test_no_refusal_fallback(conn, monkeypatch):
    """The named model always answers: no server-side fallback, on chat or extract, for any model."""
    from tests.test_ember_llm import FakeClient as ChatClient, Recorder, text
    for m in ("claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"):
        monkeypatch.setenv("PERKGRAPH_MODEL", m)
        call, _ = calls_on(conn)
        client = FakeClient([GYM])
        ember_llm.extract("alex", TEXT, call=call, client=client)
        chat = ChatClient(([text("ok")], "end_turn"))
        ember_llm.chat("alex", [{"role": "user", "content": "hi"}], call=Recorder(), instructions="x", client=chat)
        for req in (client.requests[0], chat.requests[0]):
            assert req["model"] == m and "fallbacks" not in req and "betas" not in req


def test_invalid_items_dropped_with_reason_and_limits(conn):
    call, seen = calls_on(conn)
    bad = {**LEARNING, "from": "chase_sapphire_reserve"}                    # a Stipend must come from the employer
    out = ember_llm.extract("alex", TEXT, call=call, client=FakeClient([GYM, bad]))
    assert [i["name"] for i in out["items"]] == ["Gym membership at partner gyms"] and out["ok"]
    assert out["dropped_invalid"][0]["name"] == "Learning allowance"
    assert "Stipend comes from your employer" in out["dropped_invalid"][0]["reason"]
    assert "confirm_perks" not in seen
    # more than 30 items: the rest are counted, not read
    out = ember_llm.extract("alex", TEXT, call=call, client=FakeClient([GYM] * 31))
    assert out["dropped_over_limit"] == 1
    with pytest.raises(ember_llm.ChatError) as e:
        ember_llm.extract("alex", "x" * 20_001, call=call, client=FakeClient([]))
    assert e.value.status == 400 and "20,000" in str(e.value)
    with pytest.raises(ember_llm.ChatError):
        ember_llm.extract("alex", TEXT, call=call, client=FakeClient([GYM], stop="refusal"))


def test_http_extract_off_without_key():
    httpd = main.make_http(NS(call=None, submit=None), 0)               # never reaches the worker
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}/api/ember_extract", method="POST",
                                     headers={"Content-Type": "application/json"},
                                     data=json.dumps({"person": "alex", "text": TEXT}).encode())
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 503 and "ANTHROPIC_API_KEY" in json.loads(e.value.read())["error"]
    finally:
        httpd.shutdown()
