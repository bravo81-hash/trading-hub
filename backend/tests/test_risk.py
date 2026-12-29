"""C2 risk book: Greeks rollups, assignment radar, IV rank, balances, one cycle against a stub TWS."""
import asyncio
import threading
from datetime import UTC, date, datetime
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import db, security
from trading_hub.risk import metrics, service

NOW = datetime(2026, 8, 20, 18, 0, tzinfo=UTC)  # Thu 20 Aug, 14:00 ET
SETTINGS = {"accounts": {"MGN": "U1111111", "SMSF": "U2222222"}}


@pytest.fixture(autouse=True)
def no_waits(monkeypatch):
    for k in ("GREEKS_WAIT_S", "PNL_WAIT_S", "UNDER_WAIT_S"):
        monkeypatch.setattr(metrics, k, 0)


def opt(con_id, sym, strike, right, expiry="20260821", tc=None):
    return NS(conId=con_id, secType="OPT", symbol=sym, tradingClass=tc or sym, lastTradeDateOrContractMonth=expiry,
              strike=strike, right=right, multiplier="100", currency="USD", exchange="SMART")


def pos(acct, contract, qty):
    return NS(account=acct, contract=contract, position=qty, avgCost=0.0)


def mg(delta, und, price, iv=0.3, gamma=0.01, vega=0.1, theta=-0.05):
    return NS(impliedVol=iv, delta=delta, gamma=gamma, vega=vega, theta=theta, optPrice=price, undPrice=und)


def av(acct, tag, value, cur="USD"):
    return NS(account=acct, tag=tag, value=str(value), currency=cur, modelCode="")


class StubIB:
    """Read calls only. No order method exists on it."""

    def __init__(self, positions, quotes, closes=None, iv_bars=None, values=(), pnl=None):
        self._pos, self.quotes, self.closes = positions, quotes, closes or {}
        self.data_type = 1  # TWS's tick 58
        self.iv_bars, self.values, self.pnl = iv_bars or {}, list(values), pnl or {}
        self.open_lines = 0
        self.hist_calls = 0

    def managedAccounts(self):
        return sorted({p.account for p in self._pos})

    async def reqPositionsAsync(self):
        return self._pos

    def reqMktData(self, c, *a):
        self.open_lines += 1
        t = getattr(self, "shared", None) or NS(modelGreeks=None, close=float("nan"), marketDataType=None)
        q = self.quotes.get(getattr(c, "conId", None))
        sym = getattr(c, "symbol", None)

        def fill():  # arrives after the caller has reset the ticker, like a real tick
            t.marketDataType = self.data_type
            if q is not None:
                t.modelGreeks = q
            if getattr(c, "conId", None) in self.closes:
                t.close = self.closes[c.conId]
            elif c.secType in ("STK", "IND") and sym in self.closes:
                t.close = self.closes[sym]
        asyncio.get_running_loop().call_soon(fill)
        return t

    def cancelMktData(self, c):
        self.open_lines -= 1

    async def qualifyContractsAsync(self, c):
        return [c]

    async def reqContractDetailsAsync(self, c):
        return [NS(contract=c)]

    async def reqHistoricalDataAsync(self, c, *a):
        self.hist_calls += 1
        return self.iv_bars.get(c.symbol, [])

    def accountValues(self):
        return self.values

    def reqPnLSingle(self, a, m, con):
        self.open_lines += 1
        return self.pnl.get((a, con), NS(dailyPnL=float("nan"), unrealizedPnL=None, realizedPnL=None,
                                         value=None, position=None))

    def cancelPnLSingle(self, *a):
        self.open_lines -= 1


def bars(vals):
    return [NS(date=date(2026, 8, 1 + i), close=v) for i, v in enumerate(vals)]


def book():
    spx = opt(1, "SPX", 6400.0, "P", tc="SPXW")
    aapl = opt(2, "AAPL", 200.0, "P")
    tsla = opt(3, "TSLA", 300.0, "C", expiry="20260918")
    positions = [pos("U1111111", spx, -2.0), pos("U1111111", aapl, -1.0), pos("U2222222", tsla, 1.0)]
    quotes = {1: mg(-0.4, 6380.0, 25.0), 2: mg(-0.95, 190.0, 10.2)}  # TSLA: no live quote (after hours)
    closes = {3: 12.0, "TSLA": 305.0}
    values = [av("U1111111", "NetLiquidation", 500000), av("U1111111", "ExcessLiquidity", 200000),
              av("U1111111", "FullInitMarginReq", 150000), av("U1111111", "TotalCashValue", 900, "AUD"),
              av("U1111111", "TotalCashValue", 50000),
              av("U2222222", "NetLiquidation", 100000), av("U2222222", "ExcessLiquidity", 90000)]
    pnl = {("U1111111", 1): NS(dailyPnL=-300.0, unrealizedPnL=500.0, realizedPnL=0.0, value=-5000.0, position=-2.0),
           ("U1111111", 2): NS(dailyPnL=50.0, unrealizedPnL=-20.0, realizedPnL=0.0, value=-1020.0, position=-1.0),
           ("U2222222", 3): NS(dailyPnL=40.0, unrealizedPnL=100.0, realizedPnL=0.0, value=1200.0, position=1.0)}
    ivb = {"SPX": bars([0.10, 0.20, 0.15]), "AAPL": bars([0.3, 0.2]), "TSLA": bars([0.5])}
    return StubIB(positions, quotes, closes, ivb, values, pnl)


@pytest.fixture
def cache(tmp_path):
    con = db.open_db(tmp_path / "t.db")
    yield metrics.IvCache(con, threading.RLock())
    con.close()


def run(ib, cache=None):
    return asyncio.run(service.run_cycle(ib, SETTINGS, cache, now=NOW))


def test_cycle_rolls_up_per_account_without_ids(cache):
    ib = book()
    res = run(ib, cache)
    assert ib.open_lines == 0  # every market-data and P&L line was cancelled
    assert "U1111111" not in repr(res) and "U2222222" not in repr(res)
    mgn = res["per_account"]["MGN"]
    spx = next(t for t in mgn["by_ticker"] if t["underlying"] == "SPX")
    assert spx["delta"] == pytest.approx(-0.4 * -2 * 100)
    assert spx["delta_dollars"] == pytest.approx(80 * 6380.0)
    assert spx["theta"] == pytest.approx(-0.05 * -200)
    assert spx["daily_pnl"] == -300.0
    assert mgn["nav"] == 500000.0
    assert mgn["balances"]["TotalCashValue"] == 50000.0  # the AUD row didn't overwrite the USD total
    assert mgn["balances"]["headroom_pct"] == pytest.approx(40.0)
    assert res["worst_headroom_pct"] == pytest.approx(40.0)
    assert res["book"]["nav"] == 600000.0


def test_short_itm_stock_put_flagged_for_assignment_not_spx(cache):
    res = run(book(), cache)
    risk = res["per_account"]["MGN"]["radar"]["assignment_risk"]
    assert [r["underlying"] for r in risk] == ["AAPL"]  # SPX is cash-settled
    assert risk[0]["extrinsic"] == pytest.approx(0.2)
    assert risk[0]["account"] == "MGN"
    expiring = res["per_account"]["MGN"]["radar"]["expiring"]
    assert {r["underlying"] for r in expiring} == {"SPX", "AAPL"} and expiring[0]["dte"] == 1


def test_after_hours_leg_gets_labelled_estimate(cache):
    res = run(book(), cache)
    tsla = res["per_account"]["SMSF"]["by_ticker"][0]
    assert tsla["estimated_greeks"] == 1 and tsla["greeks_missing"] == 0
    assert tsla["delta"] > 0
    assert res["per_account"]["SMSF"]["totals"]["estimated"] == ["TSLA"]


def test_missing_greeks_make_totals_missing_not_zero(cache):
    ib = book()
    ib.closes = {}  # TSLA: no live model, no prior close either
    res = run(ib, cache)
    smsf = res["per_account"]["SMSF"]
    assert smsf["by_ticker"][0]["delta"] is None and smsf["by_ticker"][0]["greeks_missing"] == 1
    assert smsf["totals"]["theta"] is None and smsf["totals"]["missing_greeks"] == ["TSLA"]
    assert res["book"]["totals"]["delta_dollars"] is None


def test_missing_daily_pnl_is_none(cache):
    ib = book()
    ib.pnl.pop(("U1111111", 2))
    spx_aapl = run(ib, cache)["per_account"]["MGN"]
    assert next(t for t in spx_aapl["by_ticker"] if t["underlying"] == "AAPL")["daily_pnl"] is None
    assert spx_aapl["totals"]["daily_pnl"] is None


def test_iv_rank_and_percentile_cached_per_us_day(cache):
    ib = book()
    res = run(ib, cache)
    spx = res["iv"]["SPX"]
    assert spx["iv_rank"] == pytest.approx(50.0) and spx["iv_percentile"] == pytest.approx(100 / 3)
    assert res["iv"]["TSLA"] == {"error": "no IV history"}
    calls = ib.hist_calls
    run(ib, cache)
    assert ib.hist_calls == calls + 1  # SPX, AAPL from cache; TSLA (failed) asked again


def test_account_with_no_balances_is_flagged():
    ib = book()
    ib.values = [v for v in ib.values if v.account != "U2222222"]
    res = run(ib)
    assert res["missing_accounts"] == ["SMSF"] and res["book"]["nav"] is None
    assert res["per_account"]["SMSF"]["balances_missing"] is True


def test_api_missing_then_check_needs_token(tmp_path, monkeypatch):
    st = state.get()
    monkeypatch.setitem(st.extras, "risk", None)
    with TestClient(app, base_url="http://localhost:8800") as c:
        assert c.get("/api/risk").json()["status"] == "missing"
        assert c.post("/api/risk/check").status_code in (401, 403)
        r = c.post("/api/risk/check", headers={"X-Hub-Token": security.TOKEN})
        assert r.status_code == 503


def test_mixed_currency_book_has_no_totals(cache):
    ib = book()
    ib._pos[2].contract.currency = "EUR"  # TSLA in another currency
    res = run(ib, cache)
    t = res["book"]["totals"]
    assert t["currency"] is None and t["currencies"] == ["EUR", "USD"]
    assert t["theta"] is None and t["daily_pnl"] is None and t["move_up_1pct"] is None
    assert res["per_account"]["MGN"]["totals"]["currency"] == "USD"
    assert res["per_account"]["MGN"]["totals"]["theta"] is not None


def test_prior_close_waits_for_a_late_underlying_close(monkeypatch):
    """Seen live pre-market: the stock's close tick came after 3 s and 13 trades were dropped. Wait until it is in."""
    import asyncio
    monkeypatch.setattr(metrics, "UNDER_WAIT_S", 5)
    sleeps = []

    class Tick:
        _close = float("nan")

        @property
        def close(self):
            return 180.0 if len(sleeps) >= 4 else self._close  # arrives after 1 s

        @close.setter
        def close(self, v):
            self._close = v

    class IB:
        async def qualifyContractsAsync(self, c):
            return [c]

        def reqMktData(self, *a):
            return Tick()

        def cancelMktData(self, c):
            pass

    async def fake_sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(metrics.asyncio, "sleep", fake_sleep)
    c = opt(9, "NVDA", 180.0, "P", expiry="20270115")
    out = asyncio.run(metrics.prior_close_greeks(IB(), [(c, 9.5)], date(2026, 12, 3)))
    assert out[9]["und_price"] == 180.0 and out[9]["greeks_source"] == "prior_close_estimate"
    assert sleeps == [0, 0.25, 0.25, 0.25]  # stopped as soon as the close was in, not after the full wait


def test_greeks_ask_for_frozen_marks_outside_hours(cache):
    """Seen live: with no market-data type set, TWS sent stock options nothing off-hours. The risk step asks for 2."""
    ib = book()
    types = []
    ib.reqMarketDataType = types.append
    asyncio.run(metrics.greeks(ib, ib._pos))
    assert types == [2]


def test_stock_option_marks_never_live_outside_us_hours(monkeypatch):
    """Seen live at 03:16 ET: frozen stock-option marks came through as type 1. Only index options trade overnight."""
    stock, index = opt(1, "NVDA", 180.0, "P"), opt(2, "SPX", 6000.0, "P")
    monkeypatch.setattr(metrics.clock, "session_phase", lambda now=None: "pre")
    assert metrics._data_type(stock, 1) == 2 and metrics._data_type(index, 1) == 1 and metrics._data_type(stock, 3) == 3
    monkeypatch.setattr(metrics.clock, "session_phase", lambda now=None: "open")
    assert metrics._data_type(stock, 1) == 1


def test_a_ticker_another_stream_keeps_live_is_not_blanked():
    """27 Dec 2026: the resets wiped the quote and the type of a contract the chain reader had open, and TWS says a type only once."""
    c = opt(1, "SPX", 6000.0, "P")
    ib = StubIB([], {})
    ib.shared = NS(modelGreeks=NS(impliedVol=.2, delta=-.5, gamma=.001, vega=5.0, theta=-1.0, optPrice=50.0, undPrice=6000.0), close=48.0, bid=49.0, ask=51.0, marketDataType=1)
    g = asyncio.run(metrics.greeks(ib, [NS(contract=c, position=1)]))[1]
    assert (g["bid"], g["ask"], g["market_data_type"], ib.shared.bid) == (49.0, 51.0, 1, 49.0)


def test_no_word_about_the_data_type_is_not_live(cache):
    ib = book()
    ib.data_type = None  # TWS sent no market-data-type tick
    g = asyncio.run(metrics.greeks(ib, ib._pos))
    assert g and all(v["market_data_type"] is None for v in g.values() if v["greeks_source"] == "ib")
