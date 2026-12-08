import re

from server import core


def _all(conn, goal):
    return {x["item"]: x for x in core.keep_or_cancel(conn, goal=goal)}


def test_keep_or_cancel(conn):
    save = core.keep_or_cancel(conn, goal="save_most", item="apple_one_individual")[0]
    assert save["owner"] == "verizon_unlimited_plus"
    texts = [r["text"] for r in save["reasons"]]
    assert texts[0] == "−$204/yr fee"
    assert "+$51 iCloud+ 50GB, you use it daily" in texts
    tv = next(r for r in save["reasons"] if "Apple TV" in r["text"])
    assert tv["points"] == 0 and "also via Chase Sapphire Reserve" in tv["text"]
    assert tv["route"] == ["alex", "apple_one_individual", "apple_tv"]

    items = _all(conn, "save_most")
    # phone/health/library products are not keep/cancel items; employer perks neither
    assert not {"verizon_unlimited_plus", "kaiser_health_plan", "sjpl_card", "northwind_labs"} & set(items)
    # a used perk with no value (Costco warehouse access) -> not enough data
    assert items["costco_gold_star"]["verdict"] == "not enough data"
    assert items["amazon_prime"]["verdict"] == "not enough data"          # free shipping: used, no value
    # usage fade: Disney+ last used 112 days ago
    dis = next(r for r in items["disney_hulu_espn_select_ads"]["reasons"] if "Disney+" in r["text"])
    assert "not used in 112 days" in dis["text"]
    # Peacock direct vs Walmart+: each is the other's only other route to Peacock -> "not both" on both
    for k, other in (("peacock_premium", "Walmart+"), ("walmart_plus", "paying for Peacock Premium (With Ads) directly")):
        assert f"Cancel one of these, not both: {other} is your only other route to Peacock Premium (With Ads)" in [
            r["text"] for r in items[k]["reasons"]]


def test_apple_one_verdict_flips_with_goal(conn):
    assert core.keep_or_cancel(conn, goal="save_most", item="apple_one_individual")[0]["verdict"] == "consider cancelling"
    assert core.keep_or_cancel(conn, goal="keep_favorites", item="apple_one_individual")[0]["verdict"] in (
        "close call", "keep")


def test_peacock_direct_is_consider_cancelling_under_every_goal(conn):
    for goal in core.GOALS:
        assert _all(conn, goal)["peacock_premium"]["verdict"] == "consider cancelling", goal


def test_gym_is_never_consider_cancelling(conn):
    for goal in core.GOALS:
        gym = _all(conn, goal)["local_gym_membership"]
        assert gym["verdict"] in ("keep", "close call") and gym["score"] < 2 * 540, (goal, gym["score"])


def test_every_reason_text_states_its_points(conn):
    """A reason that counts points starts with exactly those points, signed ("−$102: $204/yr fee, weighted ½ when
    keeping favorites", "+$51 iCloud+ 50GB, ..."); one that counts nothing either says $0 or names no amount."""
    lead = re.compile(r"^([+−])?\$([\d,]+(?:\.\d+)?)")
    for goal in core.GOALS:
        for it in core.keep_or_cancel(conn, goal=goal):
            for r in it["reasons"]:
                m, pts, where = lead.match(r["text"]), r["points"], (goal, it["item"], r["text"])
                if pts == 0:
                    assert not m or (m.group(2) == "0" and not m.group(1)), where
                    continue
                assert m, where
                assert m.group(1) == ("+" if pts > 0 else "−"), where
                assert "$" + m.group(2) in (core.money(abs(pts)), core.money_exact(abs(pts))), where


def test_keep_favorites_fee_is_weighted_in_its_text(conn):
    fav = core.keep_or_cancel(conn, goal="keep_favorites", item="apple_one_individual")[0]
    fee = fav["reasons"][[r["points"] for r in fav["reasons"]].index(-102)]
    assert fee["text"] == "−$102: $204/yr fee, weighted ½ when keeping favorites"


def test_weighted_fee_text_multiplies_out_to_its_points(conn):
    """"−$77.94: $155.88/yr fee, weighted ½" — the stated fee times the stated weight is the stated points."""
    pat = re.compile(r"^−\$([\d,.]+): \$([\d,.]+)/yr fee, weighted (¼|½|¾|×[\d.]+)")
    frac = {"¼": 0.25, "½": 0.5, "¾": 0.75}
    seen = 0
    for goal in core.GOALS:
        for it in core.keep_or_cancel(conn, goal=goal):
            for r in it["reasons"]:
                m = pat.match(r["text"])
                if not m:
                    continue
                seen += 1
                lead, fee = (float(m.group(i).replace(",", "")) for i in (1, 2))
                w = frac.get(m.group(3)) or float(m.group(3)[1:])
                where = (goal, it["item"], r["text"])
                assert abs(lead - abs(r["points"])) < 0.005, where
                assert abs(fee * w - lead) < 0.005, where
    assert seen


def test_unpriced_perks_only_matter_when_they_could_change_the_verdict(conn):
    """A perk with no value can only add to a score: above the close-call band the verdict is 'keep' (with a reason
    saying so); at or below it, 'not enough data'."""
    amex = core.keep_or_cancel(conn, goal="travel", item="amex_platinum", person="taylor")[0]
    assert amex["verdict"] == "keep" and amex["score"] > 25
    note, = [r for r in amex["reasons"] if "plus perks with no price in the data" in r["text"]]
    assert note["points"] == 0 and "Centurion Lounges" in note["text"] and note["route"] == ["taylor", "amex_platinum"]
    # below the band: still not enough data (fewest_products: -114.05; Alex's Prime under keep_favorites: +12.92 <= $25)
    assert core.keep_or_cancel(conn, goal="fewest_products", item="amex_platinum", person="taylor")[0]["verdict"] \
        == "not enough data"
    prime = core.keep_or_cancel(conn, goal="keep_favorites", item="amazon_prime")[0]
    assert 0 < prime["score"] <= 25 and prime["verdict"] == "not enough data"
    for goal in core.GOALS:
        for it in core.keep_or_cancel(conn, goal=goal, person="taylor") + core.keep_or_cancel(conn, goal=goal):
            if it["verdict"] == "not enough data":
                assert it["score"] <= max(core.CLOSE_CALL_MIN, core.CLOSE_CALL_PCT * (it["fee"] or 0)), (goal, it["item"])
