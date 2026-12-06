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
