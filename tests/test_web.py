"""The page is served from web/ at / and nothing outside web/ can be reached through it."""
import os

from server.main import WEB, static_file


def test_static_file_stays_inside_web(tmp_path):
    web = tmp_path / "web"
    (web / "sub").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html>")
    (web / "app.js").write_text("// js")
    (web / "sub" / "a.css").write_text("a{}")
    (web / ".secret.json").write_text("{}")
    (web / "notes.py").write_text("x = 1")                       # not a page asset type
    (tmp_path / "graph.json").write_text("{}")                    # outside web/
    os.symlink(tmp_path / "graph.json", web / "link.json")        # a symlink that points out of web/

    assert static_file(web, "/") == (web / "index.html").resolve()
    assert static_file(web, "/app.js") == (web / "app.js").resolve()
    assert static_file(web, "/sub/a.css") == (web / "sub" / "a.css").resolve()
    for bad in ["/../graph.json", "/sub/../../graph.json", "/%2e%2e/graph.json", "/..%2fgraph.json",
                "/%2e%2e%2fgraph.json", "/..\\graph.json", "/sub/..%5c..%5cgraph.json", "//etc/passwd",
                "/" + str(tmp_path / "graph.json"), "/link.json", "/.secret.json", "/sub/", "/sub", "/notes.py",
                "/missing.html", "/app.js%00.html"]:
        assert static_file(web, bad) is None, bad


def test_real_web_dir_has_the_page():
    assert static_file(WEB, "/").name == "index.html"
    assert static_file(WEB, "/app.js") and static_file(WEB, "/app.css")
    assert static_file(WEB, "/data/meta.json") is None
    assert "perkgraph-static" not in (WEB / "index.html").read_text()   # live: the page must not take the static path
    assert static_file(WEB, "/../graph.rl") is None and static_file(WEB, "/../server/main.py") is None


def test_intake_sample_guide_flow(conn):
    """The web demo's fixed extraction for data/demo/northwind-benefits.txt (web/app.js SAMPLE_EXTRACTION) is valid
    and leads to the partner-gym question; linking it previews a link to the paid gym. Writes nothing."""
    from server import api
    text = api.sample_guide(conn)["text"]
    assert "covers a full gym membership at any partner gym" in text
    item = {"type": "Service", "name": "Gym membership at partner gyms", "from": "northwind_labs", "category": "gym",
            "quote": text}
    p = api.propose_perks(conn, [item])
    assert p["ok"] and p["questions"][0]["existing_id"] == "local_gym_membership" and p["questions"][0]["you_pay_for_it"]
    p2 = api.propose_perks(conn, [{**item, "id": "local_gym_membership"}])
    assert p2["ok"] and p2["preview"][0].startswith("link Service") and "questions" not in p2


def test_export_covers_every_api_call_in_the_page():
    """make export writes a response for every endpoint web/app.js GETs, so dist/ works without the API."""
    import json
    import re
    import sys
    from server.main import WEB as web
    sys.path.insert(0, str(web.parent / "scripts"))
    import export_web
    js = (web / "app.js").read_text()
    called = set(re.findall(r"\bapi\('([a-z_]+)'", js))
    exported = {name for name, _ in export_web.GETS} | {"am_i_covered", "cancel_ripple"}
    assert called and called - export_web.LIVE_ONLY <= exported, called - exported
    assert "STATIC ? h('p', { class: 'notice' }, 'Run locally to try your own" in js     # live-only calls are hidden there
    assert export_web.key("expiring", {"days": 30}) == "expiring__days-30"          # same as apiKey() in app.js
    assert "name + (p.length ? '__' + p.map(([k, v]) => `${k}-${v}`).join('_') : '')" in js
    js_list = lambda xs: json.dumps(list(xs)).replace('"', "'")                       # noqa: E731
    assert all(f"{who}: {js_list(items)}" in js for who, items in export_web.RIPPLE_ITEMS.items())
    assert f"const NO_PERSON = new Set({js_list(sorted(export_web.NO_PERSON))})" in js


def test_cypher_toggles_match_the_query_files():
    """Each finding card's Cypher toggle (web/app.js cypherBox, Dec 9) names a real queries/<file>.cypher, lists that
    file's $parameters exactly (CYPHER_PARAMS, used for the params line and the relate CLI line), and make export
    writes query_text for every query file so the static copy has them all."""
    import re
    import sys
    from server import core
    from server.main import WEB as web
    sys.path.insert(0, str(web.parent / "scripts"))
    import export_web
    js = (web / "app.js").read_text()
    block = re.search(r"const CYPHER_PARAMS = \{(.*?)\n\};", js, re.S).group(1)
    declared = {f: re.findall(r"'(\w+)'", ps) for f, ps in re.findall(r"(\w+): \[([^\]]*)\]", block)}
    for f, names in declared.items():
        text = (core.QUERIES / f"{f}.cypher").read_text()
        code = "\n".join(line.split("//")[0] for line in text.splitlines())        # params named in comments don't count
        assert sorted(names) == sorted(set(re.findall(r"\$(\w+)", code))), f
    used = set(re.findall(r"file: '(\w+)'", js))
    assert used and used <= set(declared), used - set(declared)
    assert {"q1_duplicates", "q2_unused_expiring", "q3_cancel_ripple", "q7_keep_or_cancel", "q9_life_event"} <= used
    exported = {p["file"] for n, p in export_web.GETS if n == "query_text"}
    assert exported == {f.stem for f in core.QUERIES.glob("*.cypher")}
    assert "behind(" not in js                                   # the old page-level Q1 dump is gone


def test_export_marks_dist_index_static():
    """make export puts <meta name="perkgraph-static"> in dist/index.html (web/app.js goes static on it), once."""
    import sys
    from server.core import ROOT
    sys.path.insert(0, str(ROOT / "scripts"))
    import export_web
    html = (WEB / "index.html").read_text()
    marked = export_web.mark_static(html)
    assert marked.count(export_web.STATIC_META) == 1 and export_web.mark_static(marked) == marked
    assert marked.index("<meta charset") < marked.index(export_web.STATIC_META) < marked.index("</head>")
    assert 'meta[name="perkgraph-static"]' in (WEB / "app.js").read_text()
