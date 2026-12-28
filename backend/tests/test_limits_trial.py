"""24 Dec 2026: Bhavik wants to type his own limits, see what they do and keep them when he is happy. The limits for one trade,
a bad day and a crash, per account; trying them changes nothing in force; keeping them follows the tighter-now rule."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import security
from trading_hub.core.clock import ET
from trading_hub.risk import badday, gap, inputs, limits
from trading_hub.risk import model as M

client = TestClient(app, base_url="http://localhost:8800")
TOKEN = {"X-Hub-Token": security.TOKEN}
BOOK = json.loads((Path(__file__).parent / "fixtures" / "c3_book.json").read_text(encoding="utf-8"))
TUE = datetime(2026, 10, 6, 11, 0, tzinfo=ET)
NOW = datetime.fromisoformat(BOOK["now"])


@pytest.fixture
def lm():
    st = state.get()

    def wipe():
        st.con.execute("DELETE FROM risk_limit_changes")
        st.con.execute("DELETE FROM risk_limit_trial")
        st.con.commit()
    wipe()
    yield limits.Limits(st.con, st.lock, {"risk": {"limits": {"stress": 10, "move": 5}}})
    wipe()


def trade(legs, strategy=None, margin=None, underlying="SPX", spot=7000.0, account="MGN", **kw):
    return M.prep({"id": "x", "name": "x", "account": account, "underlying": underlying, "strategy": strategy, "margin": margin, "spot": spot, "one_pnl": 0.0,
                   "legs": [{"qty": q, "strike": k, "right": r, "expiry": "2026-12-18", "open_price": p, "mark": {"mid": p, "iv": 0.2}} for q, k, r, p in legs], **kw}, TUE)


BWB = [(1, 6900, "P", 60.0), (-2, 6850, "P", 50.0), (1, 6750, "P", 38.0)]     # can lose 5,000 less its small credit, plus nothing above


# ---------------------------------------------------------------- what a bad result is
def test_a_bad_a14_loses_a_share_of_its_margin_he_can_set():
    t = trade(BWB, "A14", 10_000.0)
    assert badday.bad_result(t)[0] == pytest.approx(2_800) and badday.bad_result(t, 40.0)[0] == pytest.approx(4_000)
    assert badday.bad_result(trade(BWB, "A14", 1e6)) == (pytest.approx(4_800.0), "all it can lose")    # never more than its worst case


def test_a_card_with_a_stop_counts_the_stop_and_a_bit_and_anything_else_all_it_can_lose():
    assert badday.bad_result(trade(BWB, "Allantis", 10_000.0))[0] == pytest.approx(1_400)
    assert badday.bad_result(trade(BWB, None, 10_000.0)) == (pytest.approx(4_800.0), "all it can lose")


def test_a_bare_short_put_counts_a_stock_20_percent_lower():
    usd, how = badday.bad_result(trade([(-2, 100, "P", 3.0)], underlying="XYZ", spot=104.0))
    assert usd == 2 * 100 * (20 - 3) and "20% under" in how


def test_a_short_put_rolled_at_a_loss_or_below_its_strike_is_not_counted_at_nothing():
    """BUG-162, seen on the real book: a put sold for 41.47 at 165 with the stock at 141.68 and 2,753 already lost showed $0."""
    t = trade([(-1, 165, "P", 41.47)], underlying="XYZ", spot=141.68)
    usd, how = badday.bad_result({**t, "one_pnl": -2_753.0})
    assert usd == pytest.approx(3_772, abs=1) and "20% lower than now" in how
    otm = trade([(-1, 100, "P", 3.0)], underlying="XYZ", spot=104.0)
    assert badday.bad_result({**otm, "one_pnl": 500.0})[0] == 1_200 and badday.bad_result({**otm, "one_pnl": -500.0})[0] == 2_200
    assert badday.bad_result({**otm, "realized_missing": True})[0] is None                             # not known is not nothing


def test_his_10_percent_stop_counts_for_iron_flies_and_f49():
    """Bhavik, 28 Dec 2026: "10% loss as a stop". Counted like the other stops: 40% past it, or what is lost already when that is more."""
    from trading_hub.risk import plans
    fly = [(1, 7100, "C", 40.0), (1, 6900, "P", 40.0), (-1, 7000, "P", 80.0), (-1, 7000, "C", 80.0)]
    for card in ("IF", "F49"):
        usd, how = badday.bad_result(trade(fly, card, 2_000.0))
        assert usd == pytest.approx(280) and "10% stop and 40% more" in how
        down = trade(fly, card, 2_000.0)
        down["legs"][2]["mark"]["mid"] = 84.0                                                              # 400 lost now, 20% of margin
        assert badday.bad_result(down)[0] == pytest.approx(400) and "lost already" in badday.bad_result(down)[1]
        assert plans.plan_of(trade(fly, card, 2_000.0), TUE)["act"] == "hold"
        p = plans.plan_of(M.prep({**trade(fly, card, 2_000.0), "one_pnl": -200.0}, TUE), TUE)
        assert (p["act"], p["label"], p["stop"]) == ("exit", "Exit: hard stop", -10)
    p = plans.plan_of(trade(fly, "IF", 2_000.0), TUE)
    assert p["tp"] is None and p["lv"]["tp"] is None and p["close_at"] is None and "no target" in p["why"] and "your call" in p["adj"]["why"]


def test_a_loss_already_made_is_never_counted_smaller_and_an_unknown_one_is_said():
    """Gemini's and Muse's reviews of PR 186: an A14 down 35% still counted 28%, and one missing price hid a loss already made."""
    t = trade(BWB, "A14", 10_000.0)
    t["legs"][1]["mark"]["mid"] = 67.5                                                                      # 3,500 lost now, 35% of margin
    assert badday.bad_result(t) == (pytest.approx(3_500), "lost already") and badday.bad_result(t, 40.0) == (pytest.approx(4_000), "40% of its margin")
    r = badday.rows([t], TUE, None, 5, None)[0]
    assert (r["bad"], r["lost"], r["by_share"]) == (3_500, 3_500, True)
    t["legs"][2]["mark"] = None
    assert badday.bad_result(t) == (pytest.approx(2_800), "28% of its margin; its loss so far isn't known")
    assert badday.rows([t], TUE, None, 5, None)[0]["lost"] is None
    usd, how = badday.bad_result({**trade(BWB, "Allantis", 10_000.0), "legs": t["legs"]})
    assert usd == pytest.approx(1_400) and "10% stop" in how and "isn't known" in how


def test_a_sold_put_without_a_stock_price_has_no_figure():
    """BUG-162 again: without the price it was taken as above its strike, so the put $23 in the money showed $0."""
    from trading_hub.risk import budget
    t = {**trade([(-1, 165, "P", 41.47)], underlying="XYZ", spot=None), "one_pnl": -2_753.0}
    assert badday.bad_result(t) == (None, "no price for its stock")
    row = budget.rows({"trades": [{**t, "trade_id": 1}]})[0][0]
    assert row["usd"] is None and budget.used([row], "MGN")["unknown"] == 1


def test_a_stop_he_typed_for_one_trade_counts_instead_of_the_cards():
    """Exit plans used it already; the budget and the limit for one trade still counted the card's."""
    from trading_hub.risk import budget
    allantis, a14 = {**trade(BWB, "Allantis", 10_000.0), "trade_id": 7}, {**trade(BWB, "A14", 10_000.0), "trade_id": 8}
    saved = {"MGN#7": {"stop_pct": -30.0}, "MGN#8": {"stop_pct": -10.0}}
    assert badday.bad_result(allantis, None, saved) == (pytest.approx(4_200), "your own 30% stop and 40% more")
    assert badday.bad_result(a14, None, saved)[0] == pytest.approx(1_400)
    assert [r["by_share"] for r in badday.rows([allantis, a14], TUE, None, 5, None, saved)] == [False, False]
    assert sorted(r["usd"] for r in budget.rows({"trades": [allantis, a14]}, None, saved)[0]) == [1_400, 4_200]
    assert badday.bad_result(allantis, None, {"MGN#7": {"stop_pct": None, "notes": "x"}})[0] == pytest.approx(1_400)


def test_his_iron_fly_stop_is_for_the_index_only():
    """On a stock the Trade plan shows the general guide, so the exit plan and the budget must not say 10%."""
    from trading_hub.risk import plans
    fly = [(1, 110, "C", 1.0), (1, 90, "P", 1.0), (-1, 100, "P", 4.0), (-1, 100, "C", 4.0)]
    t = trade(fly, "IF", 1_000.0, underlying="XYZ", spot=100.0)
    assert plans.plan_of(t, TUE) is None and badday.bad_result(t) == (pytest.approx(400), "all it can lose")


def test_an_unknown_entry_price_is_missing_and_a_bare_call_has_no_ceiling():
    assert badday.bad_result(trade([(1, 6900, "P", None)], "A14"))[0] is None
    r = badday.rows([trade([(-1, 7000, "C", 50.0)])], TUE, None, 5, None)[0]
    assert r["bad"] is None and r["open_ended"] is True and r["bad_how"] == "nothing caps its loss"


# ---------------------------------------------------------------- the figures add up to the ones in force
def test_what_each_trade_adds_sums_to_the_accounts_bad_day_and_crash():
    each = badday.rows(BOOK["trades"], NOW, None, 5, None)
    grid = gap.gap_grid(BOOK["trades"], NOW)
    accts = limits.evaluate(BOOK["trades"], BOOK["margins"], grid, {"id:A14": 7.5}, 5, None, each)
    assert accts
    for a in accts:
        mine = [x for x in each if x["account"] == a["label"] and x["moves"]]
        for cell, want in (("day", (a["stress"]["down"], a["stress"]["up"])), ("crash", tuple(a["stress"]["ten"]))):
            for i in (0, 1):
                assert sum(x["moves"][cell][i] for x in mine) == pytest.approx(want[i], abs=1.0)


def test_a_crash_or_a_big_trade_over_its_limit_is_said_and_only_the_crash_stops_new_trades():
    each = badday.rows(BOOK["trades"], NOW, None, 5, None)
    grid = gap.gap_grid(BOOK["trades"], NOW)
    run = lambda v: {a["label"]: a for a in limits.evaluate(BOOK["trades"], BOOK["margins"], grid, {"id:A14": None, **v}, 5, None, each)}  # noqa: E731
    plain, crash, one = run({}), run({"crash": 0.01}), run({"trade": 0.01})
    label = next(k for k, a in plain.items() if a["crash"]["pct"] and not a["stress"]["guessed"])
    assert plain[label]["alerts"] == [] and plain[label]["tightest"] is None
    assert crash[label]["over"] is True and "10% crash" in crash[label]["alerts"][0] and crash[label]["tightest"]["what"] == "10% crash"
    assert one[label]["over"] is False and "for one trade" in one[label]["alerts"][0]


def test_the_limit_for_one_a14_can_be_changed_per_account_and_switched_off():
    rows, navs = [t for t in BOOK["trades"] if t.get("strategy") == "A14"], limits.navs_usd(BOOK["margins"])
    acct = rows[0]["account"]
    assert limits.a14_book(rows, navs)[acct]["lim"] == 7.5
    off = limits.a14_book(rows, navs, vals={"id:A14": {"*": 7.5, acct: None}})[acct]
    assert off["lim"] is None and off["over"] == []
    assert limits.a14_book(rows, navs, vals={"id:A14": 0.01})[acct]["over"]


# ---------------------------------------------------------------- trying and keeping
def test_trying_values_changes_nothing_in_force_and_is_still_there_tomorrow(lm):
    lm.set_trial({"trade": 3, "stress@MGN": 6, "cap:A14": None}, TUE)
    cur = lm.current(TUE)
    assert cur["values"]["stress"] == 10 and cur["values"]["trade"] is None and cur["log"] == []
    assert lm.trial()["values"] == {"trade": 3, "stress@MGN": 6, "cap:A14": None}
    t = lm.trial_values(TUE)
    assert limits.value_for(t, "stress", "MGN") == 6 and limits.value_for(t, "stress", "SMSF") == 10 and t["trade"] == 3
    lm.set_trial({}, TUE)
    assert lm.trial() is None and lm.trial_values(TUE) is None


def test_keeping_puts_every_value_in_force_the_tighter_ones_now_the_looser_ones_next_session(lm):
    lm.set_trial({"trade": 3, "stress@MGN": 6, "stress@SMSF": 14, "id:A14": None}, TUE)
    cur = lm.keep(lm.trial()["values"], TUE)
    assert lm.trial() is None
    assert cur["values"]["trade"] == 3 and limits.value_for(cur["values"], "stress", "MGN") == 6
    assert limits.value_for(cur["values"], "stress", "SMSF") == 10 and cur["values"]["id:A14"] == 7.5
    assert {(p["key"], p["effective"]) for p in cur["pending"]} == {("stress@SMSF", "2026-10-07"), ("id:A14", "2026-10-07")}
    later = lm.current(datetime(2026, 10, 7, 11, 0, tzinfo=ET))["values"]
    assert limits.value_for(later, "stress", "SMSF") == 14 and limits.value_for(later, "stress", "MGN") == 6 and later["id:A14"] is None
    assert limits.value_for(later, "stress", "BORG") == 10


def test_one_bad_value_keeps_none_of_them(lm):
    for bad in ({"trade": 3, "stress": 0}, {"trade": 3, "nope": 4}, {"trade": 3, "bad:A14": None}, {"trade": 3, "ids:A14": 2.5}, {"trade": 3, "ids:A14@MGN": 2}, {}):
        assert "error" in lm.keep(bad, TUE)
    assert lm.current(TUE)["values"]["trade"] is None and lm.current(TUE)["log"] == []


def test_one_number_for_all_replaces_the_ones_per_account(lm):
    lm.save("stress@MGN", 6, TUE)
    lm.save("stress@MGN", 9, TUE)                                    # waits for tomorrow
    cur = lm.save("stress", 5, TUE)
    assert cur["values"]["stress"] == 5 and cur["pending"] == []
    assert lm.on("stress", "2026-10-06") == 5


def test_a_worse_bad_a14_counts_as_tighter(lm):
    assert lm.save("bad:A14", 35, TUE)["values"]["bad:A14"] == 35
    cur = lm.save("bad:A14", 20, TUE)
    assert cur["values"]["bad:A14"] == 35 and cur["pending"][0]["new"] == 20


def test_loosest_is_none_when_one_account_has_no_limit():
    assert limits.loosest({"*": 10, "MGN": 6}) == 10 and limits.loosest({"*": 10, "MGN": None}) is None and limits.loosest(7) == 7 and limits.loosest({}) is None


def test_the_routes_need_the_token_and_refuse_a_bad_value(lm):
    for path in ("/api/risk/limits/trial", "/api/risk/limits/keep"):
        assert client.post(path, json={"values": {"trade": 3}}).status_code == 403
        assert client.post(path, json={"values": {"trade": 0}}, headers=TOKEN).status_code == 400
        assert client.post(path, json={"values": [3]}, headers=TOKEN).status_code == 400
    assert client.post("/api/risk/limits/trial", json={"values": {"trade": 3}}, headers=TOKEN).json()["config"]["trial"]["values"] == {"trade": 3}
    r = client.post("/api/risk/limits/keep", json={"values": {"trade": 3}}, headers=TOKEN).json()["config"]
    assert r["values"]["trade"] == 3 and r["trial"] is None


# ---------------------------------------------------------------- one more trade, beside Send to Stage
def body(**kw):
    return {"symbol": "SPX", "account": "MGN", "strategy": "a14", "quantity": 1, "combos": [{"name": "x", "legs": [
        {"qty": q, "strike": k, "right": r, "expiry": "2026-12-18", "tradingClass": "SPX"} for q, k, r, _ in BWB]}], **kw}


def test_one_more_trade_is_measured_against_the_limits_in_force_and_the_ones_he_tries():
    t = badday.of_ticket(body(), [60.0, 50.0, 38.0], 7000.0, TUE)
    assert t["strategy"] == "A14" and all(lg["iv_src"] == "TWS" for lg in t["legs"])
    held = [trade(BWB, "A14", 10_000.0)]
    got = {x["key"]: x for x in badday.headroom(held, t, 4_800, 100_000, "MGN", {"stress": 10, "trade": None}, {"stress": 5, "trade": 2}, TUE, None, 5)}
    assert set(got) == {"trade", "stress"}                                       # no crash limit set or tried: not shown
    assert got["trade"]["limit"] is None and got["trade"]["trial"] == 2 and got["trade"]["lot"] == [pytest.approx(-1.344)]   # 28% of the 4,800 it can lose
    assert got["stress"]["limit"] == 10 and got["stress"]["trial"] == 5 and got["stress"]["base"] and got["stress"]["why"] is None
    assert got["stress"]["lot"] == pytest.approx([100 * x / 100_000 for x in badday.moves(t, TUE)["day"]], abs=0.001)


def test_what_is_not_known_is_said_never_counted_as_room():
    vals = {"trade": 2, "stress": 10}
    none = badday.headroom([], None, None, 100_000, "MGN", vals, None, TUE, None, 5)
    assert [x["lot"] for x in none] == [None, None] and all(x["why"] for x in none)
    blind = badday.headroom([trade(BWB, spot=None)], badday.of_ticket(body(), [60.0, 50.0, 38.0], 7000.0, TUE), 4_800, 100_000, "MGN", vals, None, TUE, None, 5)
    assert blind[1]["why"] == "1 open trade not priced" and blind[1]["base"] is None
    assert badday.of_ticket(body(), [60.0, None, 38.0], 7000.0, TUE) is None and badday.of_ticket(body(), [60.0, 50.0, 38.0], None, TUE) is None
    assert badday.headroom([], None, 100, 1000, "MGN", {}, None, TUE, None, 5) == []
    assert badday.headroom([], None, 100, None, "MGN", {"trade": 2}, None, TUE, None, 5)[0]["lot"] is None


def test_the_limits_page_gets_each_trades_share(monkeypatch, lm):
    monkeypatch.setattr(inputs, "current", lambda st: {**BOOK, "as_of": datetime.now(timezone.utc).isoformat()})
    d = client.get("/api/risk/limits").json()
    assert len(d["each"]) == len(BOOK["trades"]) and {"bad", "worst", "moves", "bad_how"} <= set(d["each"][0])
