"""C30: which prices stream, who gives way, and what a trade is priced with."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from trading_hub.core.lines import Lines
from trading_hub.live import book
from trading_hub.live import feed as F  # noqa: N812

EXP = "20270219"


class Event(list):
    def __iadd__(self, f):
        self.append(f)
        return self

    def __isub__(self, f):
        self.remove(f)
        return self


class IB:
    """TWS that answers at once with whatever `says` holds, and can't be asked to order anything."""

    def __init__(self):
        self.errorEvent, self.open, self.most, self.says, self.mute = Event(), {}, 0, {}, set()

    def reqMarketDataType(self, n):
        pass

    async def qualifyContractsAsync(self, c):
        c.conId = {"SPX": 1, "RUT": 2, "VIX": 3}.get(c.symbol, 500 + sum(map(ord, c.symbol)))
        return [c]

    def reqMktData(self, c, *a, **k):
        if c.conId in self.open:
            return self.open[c.conId]
        t = NS(bid=None, ask=None, last=None, close=None, modelGreeks=None, marketDataType=None, time=datetime.now(UTC))
        self.open[c.conId] = t
        self.most = max(self.most, len(self.open))
        if c.conId not in self.mute:
            self.answer(c, t)
        return t

    def answer(self, c, t, **say):
        t.marketDataType = 1
        if c.secType == "OPT":
            t.bid, t.ask = 10.0, 12.0
            t.modelGreeks = NS(impliedVol=0.2, delta=0.5, gamma=0.01, vega=1.0, theta=-0.5, optPrice=10.9, undPrice=6000.0)
        else:
            t.last, t.close = 6000.0, 5940.0
        for k, v in {**self.says.get(c.conId, {}), **say}.items():
            setattr(t, k, v)

    def cancelMktData(self, c):
        del self.open[c.conId]


def opt(con, strike, right="P", qty=1.0, sym="SPX", account="U1"):
    return NS(account=account, position=qty, contract=NS(secType="OPT", conId=con, symbol=sym, tradingClass="SPXW" if sym == "SPX" else sym, right=right, strike=float(strike),
                                                         lastTradeDateOrContractMonth=EXP, exchange="", currency="USD", multiplier="100"))


def key(p):
    c = p.contract
    return F.option_key(c.tradingClass, c.right, c.strike, EXP)


def book_of(n, legs=4):
    """n trades of `legs` options each: (positions, {trade: contracts})."""
    pos = [opt(1000 + 10 * i + j, 5000 + 50 * i + 5 * j) for i in range(n) for j in range(legs)]
    return pos, {f"MGN:{i}": [key(p) for p in pos[i * legs:(i + 1) * legs]] for i in range(n)}


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def up():
    ib, clock = IB(), Clock()
    f = F.Feed(clock=clock)
    f.attach(ib)
    asyncio.run(f.learn(F.ALWAYS))
    return ib, clock, f


def go(f, clock, pos, trades, s=0.5, times=1):
    for _ in range(times):
        clock.now += s
        f.step(pos, trades)


def names(f):
    return list(f._open)


def test_the_indexes_and_the_trade_on_screen_stay_open_while_the_rest_goes_round(up):
    ib, clock, f = up
    pos, trades = book_of(10)
    seen = set()
    for _ in range(30):
        f.watch(["MGN:7"])
        go(f, clock, pos, trades)
        assert {("px", s) for s in F.ALWAYS} | {("opt", k) for k in trades["MGN:7"]} <= set(names(f)) and len(ib.open) <= F.CAP
        seen |= set(f.options)
    assert seen == {k for ks in trades.values() for k in ks}      # the whole book in 15 s when TWS answers at once
    assert f.quotes["SPX"]["px"] == 6000 and round(f.quotes["SPX"]["chg_pct"], 2) == 1.01
    f.detach()
    assert not ib.open and not ib._hub_readers and not ib.errorEvent


def test_a_trade_is_read_whole_or_not_at_all_in_a_round(up):
    ib, clock, f = up
    pos, trades = book_of(7, legs=5)      # two of five fit the 12 kept for the rounds
    for _ in range(12):
        go(f, clock, pos, trades)
        got = set(f._turn)
        assert got and all(set(ks) <= got or not set(ks) & got for ks in trades.values())
    assert {k for ks in list(trades.values())[:4] for k in ks} <= set(f.options)


def test_a_trade_larger_than_the_room_is_read_in_parts(up):
    ib, clock, f = up
    pos, trades = book_of(1, legs=30)
    go(f, clock, pos, trades, times=8)
    assert set(f.options) == set(trades["MGN:0"])


def test_an_option_that_never_answers_does_not_stop_the_round(up):
    ib, clock, f = up
    pos, trades = book_of(8)
    ib.mute = {1000}
    go(f, clock, pos, trades, times=60)
    assert set(f.options) == {k for ks in trades.values() for k in ks} - {key(pos[0])}


@pytest.mark.parametrize("late", [0.0, 1.0, 3.0])
def test_the_rounds_never_crowd_out_the_rest_of_the_hub(up, late):
    """BUG-203: with his 29 trades and quick answers the rounds sent 144 messages a second. IBKR takes 50, and ib_async makes everything else wait."""
    ib, clock, f = up
    pos, trades = book_of(29)
    ib.mute, sent, born, kept = {p.contract.conId for p in pos}, [], {}, (ib.reqMktData, ib.cancelMktData)

    def ask(c, *a, **k):
        if c.conId not in ib.open:
            sent.append(clock.now)
            born[c.conId] = (clock.now, c)
        return kept[0](c, *a, **k)

    def stop(c):
        sent.append(clock.now)
        kept[1](c)
    ib.reqMktData, ib.cancelMktData = ask, stop
    for _ in range(240):
        for i, t in ib.open.items():
            if t.marketDataType is None and clock.now - born[i][0] >= late:
                ib.answer(born[i][1], t)
        go(f, clock, pos, trades)
    assert len(sent) / 120 < F.RATE + 1
    assert all(clock.now - f.read_at.get(key(p), 0) < 40 for p in pos if ("opt", key(p)) not in f._open)      # and every trade still has its turn


def test_all_trades_on_screen_leave_room_for_the_ones_that_do_not_fit(up):
    ib, clock, f = up
    pos, trades = book_of(29)
    for _ in range(100):
        f.watch(trades)
        go(f, clock, pos, trades)
    whole, shown = f.streaming()
    assert shown == 29 and 5 <= whole <= 9
    assert all(clock.now - f.read_at.get(key(p), 0) < 40 for p in pos if ("opt", key(p)) not in f._open)


def test_the_trade_is_let_go_when_the_page_stops_asking(up):
    ib, clock, f = up
    pos, trades = book_of(2, legs=2)
    f.watch(["MGN:0"])
    go(f, clock, pos, trades)
    assert f.on_screen() == ["MGN:0"]
    go(f, clock, pos, trades, s=F.WATCH_S)
    assert f.on_screen() == []


def test_the_live_prices_give_way_to_another_reader_and_the_least_wanted_go_first(up):
    ib, clock, f = up
    pos, trades = book_of(12)
    f.watch(["MGN:3", "MGN:4"])
    go(f, clock, pos, trades, times=4)
    had = len(ib.open)
    with Lines(ib) as lines:         # the chain reader's batch
        for i in range(45):
            lines.stream(NS(secType="OPT", conId=9000 + i, symbol="RUT"))
        assert ib.most <= F.TOTAL and had > 15
        assert set(names(f)[:3]) == {("px", s) for s in F.ALWAYS} and len(f._open) == 15
        assert {("opt", k) for k in trades["MGN:3"]} <= set(names(f))
        for _ in range(10):
            f.watch(["MGN:3", "MGN:4"])
            go(f, clock, pos, trades)
            assert len(ib.open) <= F.TOTAL
    f.watch(["MGN:3"])
    go(f, clock, pos, trades, times=4)
    assert len(ib.open) == len(f._open) > 15


def test_one_option_read_by_two_is_counted_once_and_outlives_the_feed(up):
    ib, clock, f = up
    pos, trades = book_of(1)
    go(f, clock, pos, trades)
    with Lines(ib) as lines:
        lines.stream(pos[0].contract)
        assert f._others() == 1
        f.detach()
        assert list(ib.open) == [1000]
    assert not ib.open


def test_no_room_at_ibkr_makes_the_feed_smaller_and_it_grows_back(up):
    ib, clock, f = up
    pos, trades = book_of(10)
    f.watch([f"MGN:{i}" for i in range(6)])
    go(f, clock, pos, trades, times=5)
    n = len(ib.open)
    for _ in range(3):         # TWS refuses several at once
        ib.errorEvent[0](7, 101, "Max number of tickers has been reached", None)
    assert f.refused == 1 and len(ib.open) <= f.cap == int(n * 0.6)
    small, before = f.cap, set(ib.open)
    go(f, clock, pos, trades)
    assert set(ib.open) <= before          # nothing new for a while
    go(f, clock, pos, trades, s=F.GROW_S / 2, times=3)
    assert small < f.cap < f.max
    go(f, clock, pos, trades, s=F.GROW_S + 1, times=10)
    assert f.cap == f.max


def test_nothing_is_live_once_ibkr_is_lost_and_old_readings_keep_their_time(up):
    ib, clock, f = up
    pos, trades = book_of(1)
    go(f, clock, pos, trades, times=2)
    was = {k: r["at"] for k, r in f.options.items()}
    ib.errorEvent[0](-1, 1100, "Connectivity lost", None)
    go(f, clock, pos, trades, times=3)
    assert "lost its connection" in f.why() and {k: r["at"] for k, r in f.options.items()} == was
    ib.errorEvent[0](-1, 1101, "Restored, data lost", None)
    assert f.why() is None and not ib.open
    go(f, clock, pos, trades, times=2)
    assert ib.open and f.options[key(pos[0])]["at"] > was[key(pos[0])]


def test_only_a_us_price_server_counts_and_its_return_too(up):
    ib, clock, f = up
    tell = ib.errorEvent[0]
    tell(-1, 2103, "Market data farm connection is broken:hfarm")
    assert f.why() is None
    tell(-1, 2103, "Market data farm connection is broken:usopt")
    assert f.why()
    tell(-1, 2104, "Market data farm connection is OK:usfarm")
    assert f.why()
    tell(-1, 2104, "Market data farm connection is OK:usopt")
    assert f.why() is None


def test_prices_that_stopped_moving_are_not_called_live(up):
    ib, clock, f = up
    pos, trades = book_of(1)
    go(f, clock, pos, trades)
    for t in ib.open.values():
        t.time = datetime.now(UTC) - timedelta(seconds=F.QUIET_S + 5)
    clock.now += F.QUIET_S + 1
    assert "no price has moved" in f.why()


def test_a_delayed_or_frozen_price_is_never_written_down(up):
    ib, clock, f = up
    ib.says = {1: {"marketDataType": 3}, 1000: {"marketDataType": 2}}
    pos, trades = book_of(1)
    go(f, clock, pos, trades, times=20)
    assert "SPX" not in f.quotes and key(pos[0]) not in f.options and "RUT" in f.quotes


def test_another_connection_starts_with_nothing_open(up):
    ib, clock, f = up
    pos, trades = book_of(1)
    go(f, clock, pos, trades)
    new = IB()
    f.attach(new)
    assert not ib.open and ib._hub_room is None and not ib.errorEvent
    asyncio.run(f.learn(F.ALWAYS))
    go(f, clock, pos, trades)
    assert len(new.open) == 7


def test_a_ticker_tws_does_not_know_is_not_asked_for_all_the_time(up):
    ib, clock, f = up
    asked = []

    async def none(c):
        asked.append(c.symbol)
        return [None]
    ib.qualifyContractsAsync = none
    for _ in range(3):
        asyncio.run(f.learn(["ZZZ"]))
    assert asked == ["ZZZ"] and "ZZZ" not in f._contracts


def test_a_dead_link_cannot_keep_the_feed_from_letting_go(up):
    ib, clock, f = up
    pos, trades = book_of(1)
    go(f, clock, pos, trades)

    def broken(_c):
        raise ConnectionError("not connected")
    ib.cancelMktData = broken
    f.detach()
    assert not ib._hub_readers and f.why() == "TWS is not connected"


# ---------------------------------------------------------------- his trades on those prices
def trade(tid="MGN:0", mids=(20.0, 8.0), root="SPXW"):
    from trading_hub.risk.model import normalise
    return normalise({"id": tid, "name": "A14", "account": "MGN", "underlying": "SPX", "strategy": "A14", "spot": 5900.0, "margin": 5000.0, "one_pnl": -10.0,
                      "opened": "2026-12-01T10:00:00-05:00",
                      "legs": [{"qty": q, "strike": k, "right": "P", "expiry": "2027-02-19", "root": root, "open_price": 15.0, "mark": {"mid": m, "iv": 0.3, "quote": "live", "src": "bid/ask mid"}}
                               for q, k, m in zip((1, -1), (5000.0, 5005.0), mids)]})


NOW = datetime(2026, 12, 30, 18, 0, tzinfo=UTC)
AS_OF = (NOW - timedelta(minutes=4)).isoformat()


def said(age=0.0, bid=10.0, ask=12.0, iv=0.2, und=6000.0, model=10.9):
    return {"iv": iv, "delta": 0.5, "gamma": 0.01, "vega": 1.0, "theta": -0.5, "greeks_source": "ib", "market_data_type": 1, "opt_price": model, "und_price": und, "bid": bid, "ask": ask,
            "at": NOW - timedelta(seconds=age)}


def with_(a, b, spx=None):
    f = F.Feed()
    f.options = {F.option_key("SPXW", "P", k, EXP): r for k, r in ((5000.0, a), (5005.0, b)) if r}
    if spx:
        f.quotes = {"SPX": {"px": spx, "chg_pct": 1.0, "at": NOW}}
    return f


def test_a_trade_on_live_prices():
    t, at = book.priced(trade(), with_(said(bid=30, ask=32), said(1), spx=6001.5), AS_OF, NOW)
    assert [lg["mark"]["mid"] for lg in t["legs"]] == [31, 11] and t["spot"] == 6001.5 and book.is_live(at, NOW)
    row = book.row(trade(), with_(said(bid=30, ask=32), said(1)), AS_OF, NOW)
    assert row["pnl"] == -10 + 100 * (31 - 15) - 100 * (11 - 15) and row["live"] and row["spot"] == 6000
    assert row["pct"] == pytest.approx(100 * row["pnl"] / 5000)


@pytest.mark.parametrize("a,b", [(said(), None), (said(), said(book.OLD_S + 1)), (said(), said(book.APART_S + 1)), (said(250), said(250)), (said(), said(bid=None, model=None))])
def test_half_a_trade_is_never_new(a, b):
    t = trade()
    got, at = book.priced(t, with_(a, b), AS_OF, NOW)
    assert got is t and at is None
    row = book.row(t, with_(a, b), AS_OF, NOW)
    assert not row["live"] and row["at"] == AS_OF


def test_a_price_from_the_last_round_is_new_but_not_live():
    row = book.row(trade(), with_(said(40), said(38)), AS_OF, NOW)
    assert not row["live"] and row["at"] == (NOW - timedelta(seconds=40)).isoformat()


def test_an_option_nobody_bids_for_is_priced_by_the_model_and_says_so():
    t, _ = book.priced(trade(), with_(said(bid=-1), said(iv=None)), AS_OF, NOW)
    assert t["legs"][0]["mark"] == {"mid": 10.9, "iv": 0.2, "quote": "live", "src": "IB model"}
    assert t["legs"][1]["mark"]["iv"] == 0.3          # the last volatility TWS gave it


def test_a_ticker_price_far_from_the_one_behind_the_options_is_not_used():
    t, _ = book.priced(trade(), with_(said(), said(), spx=6200.0), AS_OF, NOW)
    assert t["spot"] == 6000


# ---------------------------------------------------------------- the routes
@pytest.fixture
def page(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from trading_hub import state
    from trading_hub.api import live as api
    from trading_hub.app import app
    monkeypatch.setenv("TRADING_HUB_ROOT", str(tmp_path))
    state.reset()
    st = state.get()
    at = (datetime.now(UTC) - timedelta(minutes=4)).isoformat()
    st.extras["risk_inputs"] = {"as_of": at, "source": "test", "trades": [trade()], "margins": {}}
    monkeypatch.setattr(api.clock, "session_phase", lambda *a: "open")
    ib = IB()
    st.tws = NS(ib=ib, status=NS(connected=True))
    yield NS(st=st, ib=ib, api=api, web=TestClient(app, base_url="http://localhost"), as_of=at)
    state.reset()


def test_the_page_gets_live_figures_and_the_graph_the_same_ones(page):
    f = page.st.extras["live"] = F.Feed()
    f.attach(page.ib)
    asyncio.run(f.learn(F.ALWAYS))
    pos = [opt(1000, 5000.0), opt(1001, 5005.0, qty=-1.0)]
    page.web.get("/api/live", params={"ids": "MGN:0"})
    assert f.on_screen() == ["MGN:0"]
    for _ in range(2):
        f.step(pos, F.groups(page.st.extras["risk_inputs"]))
    d = page.web.get("/api/live", params={"ids": "MGN:0"}).json()
    row = d["trades"]["MGN:0"]
    assert d["on"] and d["quotes"]["SPX"]["live"] and row["live"] and row["pnl"] == -10 and row["spot"] == 6000 and d["lines"] == 5 and d["limited"] is None
    g = page.web.get("/api/risk/trades/MGN:0", params={"live": True}).json()
    assert g["live"] and g["trade"]["pnl_now"] == row["pnl"] and g["spot"] == 6000
    assert page.web.get("/api/risk/trades/MGN:0").json()["trade"]["pnl_now"] != row["pnl"]       # the book's own, untouched
    both = page.web.get("/api/risk/together", params={"ids": "MGN:0", "live": True}).json()
    assert both["live"] and both["trade"]["pnl_now"] == row["pnl"]
    f._down["ibkr"] = "TWS lost its connection to IBKR"        # the tables show the book now, and so does the graph
    assert page.web.get("/api/live", params={"ids": "MGN:0"}).json()["trades"] == {}
    down = page.web.get("/api/risk/trades/MGN:0", params={"live": True}).json()
    assert not down["live"] and down["trade"]["pnl_now"] == page.web.get("/api/risk/trades/MGN:0").json()["trade"]["pnl_now"]
    f._down.clear()
    board = page.web.get("/api/manage/MGN:0", params={"live": True}).json()
    assert board["pnl"] == row["pnl"] and page.web.get("/api/manage/MGN:0").json()["pnl"] != row["pnl"]
    before = page.web.get("/api/manage/MGN:0/graph", params={"live": True}).json()["before"]
    assert before["trade"]["pnl_now"] == row["pnl"]


def test_the_page_is_told_why_nothing_streams(page, monkeypatch):
    say = lambda: page.web.get("/api/live").json()  # noqa: E731
    assert say()["why"] == "live prices are starting"
    page.st.extras["live"] = F.Feed()
    assert say()["why"] == "TWS is not connected" and not say()["on"] and say()["trades"] == {}
    monkeypatch.setattr(page.api.clock, "session_phase", lambda *a: "post")
    assert "9:30" in say()["why"]
    page.st.settings["tws"] = {"live_lines": 0}
    assert "switched off" in say()["why"]
    page.st.extras["risk_inputs"]["demo"] = True
    assert "made-up" in say()["why"]


def test_the_loop_streams_in_the_session_and_lets_go_after_it(page, monkeypatch):
    page.ib.positions = lambda: [opt(1000, 5000.0), opt(1001, 5005.0, qty=-1.0)]
    monkeypatch.setattr(page.api, "STEP_S", 0.01)
    monkeypatch.setattr(page.api, "IDLE_S", 0.01)

    async def run():
        task = asyncio.create_task(page.api.loop())
        await asyncio.sleep(0.2)
        n = len(page.ib.open)
        monkeypatch.setattr(page.api.clock, "session_phase", lambda *a: "post")
        await asyncio.sleep(0.1)
        after = len(page.ib.open)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return n, after
    assert asyncio.run(run()) == (5, 0)


def test_a_verdict_waits_for_the_whole_reading(page, monkeypatch):
    """His choice, 30 Dec 2026: live prices move the profit on the page, never the book that Hold, Close and Roll, limits and the phone work from."""
    page.ib.positions = lambda: [opt(1000, 5000.0), opt(1001, 5005.0, qty=-1.0)]
    page.ib.says = {1000: {"bid": 90.0, "ask": 92.0}}
    monkeypatch.setattr(page.api, "STEP_S", 0.01)
    data, before = page.st.extras["risk_inputs"], page.web.get("/api/manage").json()

    async def run():
        task = asyncio.create_task(page.api.loop())
        await asyncio.sleep(0.2)
        row = page.api.get_live("MGN:0")["trades"]["MGN:0"]
        after = page.web.get("/api/manage").json()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return row, after
    row, after = asyncio.run(run())
    assert row["live"] and row["pnl"] > 5000
    assert after == before and page.st.extras["risk_inputs"] is data


# ---------------------------------------------------------------- the newest price when nothing streams (BUG-212)
def et(d, h, m=0):
    from trading_hub.core import clock
    return datetime(2026, 12, d, h, m, tzinfo=clock.ET)


def test_the_top_line_shows_the_newest_price_and_when_it_is_from():
    import pandas as pd

    from trading_hub.live.last import newest
    days = pd.Series([7415.0, 7393.0], index=["2026-12-28", "2026-12-29"])
    seen = {"SPX": {"px": 7331.5, "chg_pct": None, "at": et(30, 15, 59)}}
    book = lambda px, at: {"as_of": at.isoformat(), "trades": [{"underlying": "SPX", "spot": px}]}  # noqa: E731
    # Wednesday 17:17: the daily series still ends on Tuesday, TWS was read after the bell
    x = newest("SPX", days, seen, None, book(7331.0, et(30, 16, 5)), et(30, 17, 17))
    assert (x["px"], x["close"], round(x["chg_pct"], 2), x["source"]) == (7331.0, "2026-12-30", -0.84, "your options' own prices")
    # only a price from just before the bell: its time, not "close"
    x = newest("SPX", days, seen, None, None, et(30, 17, 17))
    assert x["px"] == 7331.5 and x["close"] is None and x["at"].startswith("2026-12-30T15:59")
    # the day's own close is the better one for that moment
    full = pd.Series([7415.0, 7393.0, 7331.6], index=["2026-12-28", "2026-12-29", "2026-12-30"])
    x = newest("SPX", full, seen, None, book(7331.0, et(30, 16, 5)), et(31, 8))
    assert x["px"] == 7331.6 and x["close"] == "2026-12-30" and x["source"] == "daily close"
    # nothing newer: Tuesday's close, and it says Tuesday
    assert newest("SPX", days, {}, None, None, et(30, 17))["close"] == "2026-12-29"
    # the day before is missing from the series: no change rather than one over two days
    assert newest("SPX", days[:1], seen, None, None, et(30, 17))["chg_pct"] is None
    # made-up books and prices without a time never count
    assert newest("SPX", days[:0], {}, None, {**book(1.0, et(30, 16)), "demo": True}, et(30, 17)) is None
    assert newest("RUT", days[:0], {}, {"symbols": {"RUT": {"spot": 2500.0}}}, None, et(30, 17)) is None


def test_a_vix_that_is_yesterdays_does_not_pass_for_todays():
    import pandas as pd

    from trading_hub.live.last import newest
    days, ts = pd.Series([15.0], index=["2026-12-29"]), et(30, 15).isoformat()
    assert newest("VIX", days, {}, {"ts": ts, "vol": {"VIX": 15.0}, "vol_kind": {"VIX": "close"}}, None, et(30, 17))["close"] == "2026-12-29"
    assert newest("VIX", days, {}, {"ts": ts, "vol": {"VIX": 16.5}, "vol_kind": {"VIX": "live"}}, None, et(30, 17))["px"] == 16.5


def test_a_vix_read_before_the_open_keeps_its_time():
    """BUG-227: Cboe works the VIX out from 3:15 AM, so a reading of 8 AM is not last night's close."""
    import pandas as pd

    from trading_hub.live.last import newest
    days, read = pd.Series([15.0, 16.0], index=["2026-12-29", "2026-12-30"]), {"VIX": {"px": 19.0, "chg_pct": None, "at": et(31, 8)}}
    x = newest("VIX", days, read, None, None, et(31, 8, 5))
    assert x["px"] == 19.0 and x["close"] is None and round(x["chg_pct"], 2) == 18.75
    assert newest("VIX", days, {"VIX": {**read["VIX"], "at": et(31, 2)}}, None, None, et(31, 2, 5))["source"] == "daily close"
    assert newest("SPX", days, {"SPX": read["VIX"]}, None, None, et(31, 8, 5))["close"] == "2026-12-30"        # the S&P itself is not worked out then


def test_the_page_gets_the_last_prices_also_when_nothing_streams(page):
    d = page.web.get("/api/live").json()
    assert not d["on"] and set(d["last"]) == {"SPX", "RUT", "VIX"} and d["last"]["VIX"] is None       # nothing read yet: missing, not nought
    assert d["last"]["SPX"]["px"] == page.st.extras["risk_inputs"]["trades"][0]["spot"]
