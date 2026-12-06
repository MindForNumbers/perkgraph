from server import core


def test_keep_or_cancel(conn):
    save = core.keep_or_cancel(conn, goal="save_most", item="apple_one_individual")[0]
    assert save["owner"] == "verizon_unlimited_plus"
    assert save["score"] == -135.0 and save["verdict"] == "consider cancelling"
    texts = [r["text"] for r in save["reasons"]]
    assert texts[0] == "−$180/yr fee"
    assert "+$45 iCloud+ 50GB, you use it (daily)" in texts
    tv = next(r for r in save["reasons"] if "Apple TV" in r["text"])
    assert tv["points"] == 0 and "also via Chase Sapphire Reserve" in tv["text"]
    assert tv["route"] == ["alex", "apple_one_individual", "apple_tv"]

    # switching the goal changes the verdict: iCloud+ is a favorite (used daily), fee weighs half
    fav = core.keep_or_cancel(conn, goal="keep_favorites", item="apple_one_individual")[0]
    assert fav["score"] == 45.0 and fav["verdict"] == "keep"

    allx = {x["item"]: x for x in core.keep_or_cancel(conn, goal="save_most")}
    assert allx["peacock_premium"]["verdict"] == "consider cancelling"      # covered by the Walmart+ pick
    assert allx["verizon_unlimited_plus"]["verdict"] == "price not listed"
    assert not any("northwind" in k for k in allx)                         # employer is not keep/cancel
    # usage fade: Disney+ last used 112 days ago counts at 0.5^(112/90) of its strength
    dis = next(r for r in allx["disney_hulu_espn_select_ads"]["reasons"] if "Disney+" in r["text"])
    assert "not used in 112 days" in dis["text"]
