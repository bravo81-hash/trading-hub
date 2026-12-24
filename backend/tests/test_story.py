"""What happened to a trade (I7, I8): its steps, the split into time, price and volatility, the replay, the kept prices, and the routes."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import calendar, clock
from trading_hub.review.store import Db
from trading_hub.story import demo, events, extremes, marks, replay, service
from trading_hub.story import split as SP  # noqa: N812
from trading_hub.story.events import Contract, Fill

client = TestClient(app, base_url="http://localhost:8800")
ET = clock.ET
NOW = datetime(2026, 12, 1, 15, 5, tzinfo=ET)
JAN, FEB = "2027-01-15", "2027-02-19"
P100, P95, P90 = Contract("XYZ", JAN, 100.0, "P"), Contract("XYZ", JAN, 95.0, "P"), Contract("XYZ", JAN, 90.0, "P")


def at(d, h=15, m=45):
    return datetime(2026, *d, h, m, tzinfo=ET)


def closes(start=100.0, step=0.2, n=60):
    days = calendar.trading_days(at((9, 15)).date(), NOW.date())
    return {d.isoformat(): start + step * i for i, d in enumerate(days)}


# ------------------------------------------------------------------ the steps
def test_fills_close_together_are_one_step_and_a_moved_strike_is_named():
    f = [Fill(at((10, 1)), P100, -2, 4.0), Fill(at((10, 1), 15, 50), P90, 2, 1.0), Fill(at((10, 20)), P100, 2, 3.0), Fill(at((10, 20), 15, 47), P95, -2, 2.0),
         Fill(at((11, 5)), P95, 1, 1.0), Fill(at((11, 5)), P90, -1, 0.5), Fill(at((11, 20)), P95, 1, .5), Fill(at((11, 20)), P90, -1, .2)]
    s = events.steps(f, NOW)
    assert [x["kind"] for x in s] == ["open", "roll", "trim", "close"] and s[1]["title"] == "Moved 100 to 95"
    assert s[0]["cash"] == pytest.approx(600) and sum(x["cash"] for x in s) == pytest.approx(600 - 200 - 50 - 30)
    assert s[-1]["after"] == {} and s[1]["after"] == {P95: -2, P90: 2}


def test_a_later_month_is_a_roll_and_an_expiry_is_a_step_of_its_own():
    old, new = Contract("XYZ", "2026-10-16", 100.0, "C"), Contract("XYZ", "2026-11-20", 105.0, "C")
    s = events.steps([Fill(at((9, 20)), old, -1, 2.0), Fill(at((10, 15)), old, 1, 1.0), Fill(at((10, 15)), new, -1, 2.0)], NOW)
    assert [x["kind"] for x in s] == ["open", "roll", "expire"] and s[1]["title"] == "Rolled to 20 Nov, 100 to 105" and s[2]["date"] == "2026-11-20"


def test_pieces_are_first_in_first_out():
    p = events.pieces([Fill(at((10, 1)), P100, -1, 4.0), Fill(at((10, 5)), P100, -1, 5.0), Fill(at((10, 9)), P100, 1, 2.0)])
    assert [(x["qty"], x["px0"], x["px1"]) for x in p] == [(-1, 4.0, 2.0), (-1, 5.0, None)]


# ------------------------------------------------------------------ why
def priced(c, spot, when, vol):
    return SP.worth(c, spot, SP.years(c, when), vol)


def test_the_parts_add_up_to_the_real_result():
    cl = closes()
    a, b = at((10, 1), 16, 0), at((11, 12), 16, 0)
    s0, s1 = cl["2026-10-01"], cl["2026-11-12"]
    f = [Fill(a, P100, -1, priced(P100, s0, a, .30), .65), Fill(b, P100, 1, priced(P100, s1, b, .40), .65)]
    r = SP.split(f, cl, NOW)
    assert r["ok"] and r["pnl"] == pytest.approx(100 * (f[0].px - f[1].px) - 1.3)
    assert sum(r[k] for k in SP.PARTS) == pytest.approx(r["pnl"]) and r["other"] == pytest.approx(0, abs=.01)
    assert r["time"] > 0 and r["price"] > 0 and r["vol"] < 0 and r["costs"] == pytest.approx(-1.3)      # a short put: days and a rise help, volatility up hurts


@pytest.mark.parametrize(("spot1", "vol1", "days", "only"), [(None, .30, 0, "none"), (None, .45, 0, "vol"), (108.0, .30, 0, "price")])
def test_what_did_not_change_gets_nothing(spot1, vol1, days, only):
    a = at((10, 1), 16, 0)
    f = lambda t, s, v: SP.worth(P100, s, t, v)  # noqa: E731
    t = SP.years(P100, a)
    got = dict(zip(("time", "price", "vol"), SP.share(f, (t, 100.0, .30), (t, spot1 or 100.0, vol1)), strict=True))
    assert all((abs(v) > .01) == (k == only) for k, v in got.items())


def test_a_day_without_a_price_or_a_price_of_another_stock_is_said_not_guessed():
    cl = closes()
    f = [Fill(at((10, 1)), P100, -1, 4.0), Fill(at((11, 12)), P100, 1, 2.0)]
    assert "no daily price of the stock for 1 Oct 2026" in SP.split(f, {k: v for k, v in cl.items() if k > "2026-11-01"}, NOW)["why"]
    split_stock = {k: v / 10 for k, v in cl.items()}
    assert "a stock split?" in SP.split(f, split_stock, NOW)["why"]


def test_since_the_last_close_only_that_stretch_and_its_costs_count():
    cl, a = closes(), at((10, 1), 16, 0)
    f = [Fill(a, P100, -1, priced(P100, cl["2026-10-01"], a, .3), .65)]
    start = at((11, 30), 15, 58)
    base = {"at": start, "spot": 110.0, "mids": {P100: priced(P100, 110.0, start, .32)}}
    now_mid = priced(P100, 111.0, NOW, .30)
    r = SP.split(f, cl, NOW, live=111.0, marks={P100: now_mid}, since=base)
    assert r["ok"] and r["costs"] == 0 and r["pnl"] == pytest.approx(-100 * (now_mid - base["mids"][P100]))
    assert SP.split(f, cl, NOW, live=111.0, marks={P100: now_mid}, since={**base, "mids": {}})["ok"] is False


def test_a_fill_in_the_day_uses_a_price_between_the_two_closes():
    cl = {"2026-10-01": 100.0, "2026-10-02": 104.0}
    d = lambda h, m=0: SP.spot_at(cl, at((10, 2), h, m))  # noqa: E731
    assert d(16) == 104 and 100 < d(9, 45) < d(12) < d(15) < 104


# ------------------------------------------------------------------ the replay
def test_the_replay_starts_near_nothing_shows_kept_days_and_ends_on_the_real_result():
    cl, a = closes(), at((10, 1), 16, 0)
    f = [Fill(a, P100, -1, priced(P100, cl["2026-10-01"], a, .3))]
    v = SP.learn(f, cl, NOW, live=112.0, marks={P100: 1.0})
    r = replay.frames(f, cl, v, NOW, NOW, live=112.0, final=123.0, kept={"2026-10-15": 55.5})
    days = {d["d"]: d for d in r["days"]}
    assert abs(days["2026-10-01"]["pnl"]) < 1 and days["2026-10-15"]["src"] == "kept" and days["2026-10-15"]["pnl"] == 55.5
    last = r["days"][-1]
    assert (last["d"], last["src"], last["pnl"], last["s"]) == ("2026-12-01", "real", 123.0, 112.0) and len(last["now"]) == len(r["xs"])


def test_a_long_trade_keeps_every_day_something_was_done():
    cl = {d.isoformat(): 100.0 for d in calendar.trading_days(datetime(2026, 1, 5).date(), NOW.date())}
    f = [Fill(datetime(2026, 1, 6, 15, 45, tzinfo=ET), P100, -1, 8.0), Fill(datetime(2026, 6, 10, 15, 45, tzinfo=ET), P100, -1, 7.0)]
    r = replay.frames(f, cl, SP.learn(f, cl, NOW), NOW, NOW, step_days={"2026-01-06", "2026-06-10"})
    assert len(r["days"]) <= replay.MAX_FRAMES + 2 and "2026-06-10" in {d["d"] for d in r["days"]}


# ------------------------------------------------------------------ the prices the hub keeps
def held(mid=2.0, quote="live", spot=111.0):
    return {"id": "MGN#1", "one_key": "1.Margin#1", "underlying": "XYZ", "spot": spot, "legs": [{"qty": -1, "strike": 100, "right": "P", "expiry": JAN, "root": "XYZ", "mark": {"mid": mid, "quote": quote}}]}


@pytest.fixture
def con():
    return Db.memory()


def test_only_a_fully_live_reading_is_kept_and_the_last_of_the_day_stays(con):
    assert marks.save(con, [held(mid=None), held(quote="prior close"), held(spot=None)], NOW) == 0
    assert marks.save(con, [held(2.0)], NOW - timedelta(hours=1)) == 1 and marks.save(con, [held(1.5)], NOW) == 1
    got = marks.load(con)
    (key, (row,)), = got.items()
    assert row["mids"] == {P100: 1.5} and row["at"] == NOW and key == "Margin#1"


# ------------------------------------------------------------------ the routes, on the made-up report
def test_every_demo_trade_adds_up_and_tells_its_story():
    r = client.get("/api/story", params={"demo": "true"}).json()
    assert r["status"] == "ok" and r["demo"] is True and len(r["trades"]) > 15 and sum(t["open"] for t in r["trades"]) >= 1
    for t in r["trades"]:
        assert t["ok"], (t["name"], t["why"])
        assert sum(t[k] for k in SP.PARTS) == pytest.approx(t["pnl"], abs=.01)
    three = next(t for t in r["trades"] if t["steps"] == 3)
    s = client.get("/api/story/one", params={"key": three["key"], "demo": "true"}).json()
    assert [x["kind"] for x in s["steps"]] == ["open", "roll", "close"] and s["off"] is None and s["replay"]["days"][-1]["pnl"] == pytest.approx(three["pnl"], abs=.01)


def test_open_trades_are_split_since_the_last_close_too():
    r = client.get("/api/story", params={"demo": "true", "since": "close"}).json()["trades"]
    assert r and all(t["open"] and t["ok"] and t["since"] == "2026-11-30" for t in r)


def test_the_route_refuses_what_it_does_not_know():
    assert client.get("/api/story", params={"since": "ever"}).status_code == 422
    assert client.get("/api/story/one", params={"key": "GONE", "demo": "true"}).status_code == 404
    assert client.post("/api/story").status_code == 405


def test_a_trade_the_report_lacks_starts_from_the_legs_that_are_on():
    t = {**held(2.0), "opened": "2026-10-01T15:45:00-04:00", "name": "x", "strategy": None}
    t["legs"][0]["open_price"] = 4.0
    f = service._from_legs(t)
    assert [(x.c, x.qty, x.px) for x in f] == [(P100, -1, 4.0)]
    t["legs"][0]["open_price"] = None
    assert service._from_legs(t) == []


def test_the_demo_report_is_the_shape_one_exports():
    from trading_hub.review import one_report
    rows = one_report.read(demo.path())[0]
    assert rows and all(events.fills_of(x, demo.TZ) for x in rows)


def test_a_price_far_above_the_strike_is_named_too_not_explained_away():
    f, cl = [Fill(at((10, 1)), P100, -1, 4.0)], {d: v * 10 for d, v in closes().items()}
    r = SP.split(f, cl, NOW, live=1110.0, marks={P100: 1.0})
    assert r["ok"] is False and "stock split" in r["why"]


def test_an_overnight_price_is_nobodys_close_and_one_kept_before_is_not_used(con):
    night, late = at((11, 30), 23, 1), at((11, 30), 16, 10)
    assert marks.save(con, [held(2.0)], night) == 0 and marks.save(con, [held(2.0)], at((11, 30), 8, 0)) == 0 and marks.save(con, [held(2.0)], at((11, 28), 12, 0)) == 0
    con.write("INSERT INTO trade_marks VALUES (?,?,?,?,?)", ("2026-11-30", "Margin#1", night.isoformat(), 111.0, "[]"))
    assert marks.load(con) == {}
    assert marks.save(con, [held(2.0)], late) == 1 and marks.load(con)["Margin#1"][0]["at"] == late


def test_a_split_walks_through_the_days_and_still_adds_up():
    cl = {d.isoformat(): 100.0 + (8 if i % 2 else -8) for i, d in enumerate(calendar.trading_days(at((10, 1)).date(), at((11, 12)).date()))}
    a, b = at((10, 1), 16, 0), at((11, 12), 16, 0)
    s0, s1 = cl["2026-10-01"], cl["2026-11-12"]
    f = [Fill(a, P95, -1, priced(P95, s0, a, .30)), Fill(b, P95, 1, priced(P95, s1, b, .30))]
    r = SP.split(f, cl, NOW)
    assert r["ok"] and sum(r[k] for k in SP.PARTS) == pytest.approx(r["pnl"]) and r["vol"] == pytest.approx(0, abs=.5)
    x = SP.walk(P95, (a, s0, .3), (b, s1, .4), {}, SP.Vols())                # no closes on the way: one step, as before
    assert sum(x) == pytest.approx(SP.worth(P95, s1, SP.years(P95, b), .4) - SP.worth(P95, s0, SP.years(P95, a), .3), abs=1e-4)


def test_a_price_an_hour_before_expiry_sets_no_volatility():
    ends = datetime(2026, 10, 16, 16, 0, tzinfo=ET)
    old = Contract("XYZ", "2026-10-16", 101.2, "P")
    assert old.ends == ends
    assert SP.solve(old, 1.57, 100.0, ends - timedelta(minutes=55)) is None            # 0.37 over what it is in the money by, on the wrong minute's price
    for days, strike in ((14, 100.0), (4, 99.4), (77, 96.4), (300, 85.0)):              # the ordinary ones still do
        c, when = Contract("XYZ", "2026-10-16", strike, "P"), ends - timedelta(days=days)
        assert SP.solve(c, SP.worth(c, 100.0, SP.years(c, when), .2), 100.0, when) == pytest.approx(.2, abs=1e-3)
    cl = {d.isoformat(): 100.0 for d in calendar.trading_days(at((10, 1)).date(), ends.date())}
    a, b = at((10, 12), 16, 0), ends - timedelta(minutes=55)
    r = SP.split([Fill(a, old, 2, priced(old, 100.0, a, .13)), Fill(b, old, -2, 1.57)], cl, NOW)
    assert r["ok"] and max(abs(r[k]) for k in ("time", "price", "vol")) < 100 and r["other"] > 50


# ------------------------------------------------------------------ best and worst so far (I9)
def priced_trade(mid, quote="live"):
    return {**held(mid, quote), "margin": 1000.0, "one_pnl": 0.0, "opened": "2026-11-02T10:00:00-05:00", "name": "XYZ put", "account": "MGN",
            "legs": [{**held(mid, quote)["legs"][0], "open_price": 3.0, "mark": {"mid": mid, "iv": .3, "quote": quote, "src": "bid/ask mid"}}]}


def test_the_days_best_and_worst_widen_and_keep_their_own_time(con):
    day = NOW.replace(hour=10, minute=0)
    assert extremes.save(con, [priced_trade(2.0)], NOW.replace(hour=9, minute=35)) == 0           # the first quotes are too wide
    assert extremes.save(con, [priced_trade(2.0, "prior close"), held(None)], day) == 0 and extremes.save(con, [priced_trade(2.0)], NOW.replace(hour=20)) == 0
    for h, mid in ((10, 2.0), (11, 1.0), (12, 4.0), (13, 2.0)):
        assert extremes.save(con, [priced_trade(mid)], NOW.replace(hour=h, minute=0)) == 1
    (row,), = extremes.load(con).values()
    assert (row["hi"], row["lo"]) == (200.0, -100.0) and row["hi_at"][11:13] == "11" and row["lo_at"][11:13] == "12"


def test_best_and_worst_say_where_they_come_from():
    days = [{"d": "2026-11-02", "pnl": -5, "src": "model"}, {"d": "2026-11-10", "pnl": 180.0, "src": "model"}, {"d": "2026-11-20", "pnl": None, "src": "model"}, {"d": "2026-12-01", "pnl": 90.0, "src": "real"}]
    seen = [{"date": "2026-10-01", "hi": 999, "hi_at": "x", "lo": -999, "lo_at": "x"}, {"date": "2026-11-30", "hi": 150.0, "hi_at": "2026-11-30T11:00:00-05:00", "lo": -40.0, "lo_at": "2026-11-30T14:00:00-05:00"}]
    v = extremes.view(days, seen, 90.0, NOW, "2026-11-02")
    assert (v["best"]["usd"], v["best"]["src"]) == (180.0, "model") and (v["worst"]["usd"], v["worst"]["src"], v["worst"]["date"]) == (-40.0, "seen", "2026-11-30")
    assert (v["up"], v["days"]) == (2, 3) and extremes.view([], [], None, NOW) is None
    assert extremes.view(days, seen, 250.0, NOW, "2026-11-02")["best"]["src"] == "now"
    for h, m in ((3, 0), (9, 35), (20, 0)):                 # overnight, and in the first minutes of a session: shown, never counted
        assert extremes.view(days, seen, 250.0, NOW.replace(hour=h, minute=m), "2026-11-02")["best"]["usd"] == 180.0
    assert extremes.view([], [], 250.0, NOW.replace(hour=20), None)["best"]["src"] == "now"      # nothing else to say


def test_every_open_demo_trade_has_a_range_that_holds_its_result():
    x = client.get("/api/story/open?demo=true").json()["trades"]
    assert x
    for t in x.values():
        if t["pnl"] is not None:
            assert t["range"]["worst"]["usd"] <= t["pnl"] + .01 and t["range"]["best"]["usd"] >= t["pnl"] - .01
