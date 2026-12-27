"""TwsChain.quotes streams each batch and stops early, and caches contracts and quotes (10 Dec 2026 speed-up)."""
import asyncio
import sys
from types import SimpleNamespace

import pytest

from trading_hub.market import chain as ch


class FakeIB:
    def __init__(self, missing=(), fill_after=2, never=(), ba_after=None, nobid=()):
        self.missing, self.fill_after, self.never = set(missing), fill_after, set(never)
        self.ba_after, self.nobid = ba_after, set(nobid)     # bid/ask later than the greeks; lines that never get a bid
        self.qualified, self.streamed, self.cancelled = 0, [], []
        self.tickers = []

    async def qualifyContractsAsync(self, *cons):
        for c in cons:
            self.qualified += 1
            if c.strike not in self.missing:
                c.conId = int(c.strike * 10) + (1 if c.right == "P" else 2)
        return [c for c in cons if c.conId]

    def reqMktData(self, c, *a):
        t = SimpleNamespace(contract=c, bid=None, ask=None, modelGreeks=None, marketDataType=None, polls=0)
        self.streamed.append(c)
        self.tickers.append(t)
        return t

    def cancelMktData(self, c):
        self.cancelled.append(c)

    def tick(self):
        for t in self.tickers:
            t.polls += 1
            k = t.contract.strike
            if k in self.never:
                continue
            ba_at = self.fill_after if self.ba_after is None else self.ba_after
            if t.polls >= self.fill_after and t.modelGreeks is None:
                t.modelGreeks = SimpleNamespace(impliedVol=0.2, gamma=0.01, vega=0.1, theta=-0.05, delta=-0.3)
            if t.polls >= ba_at and t.bid is None and k not in self.nobid:
                t.bid, t.ask = 1.0, 1.2


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    try:
        import ib_async  # noqa: F401  (CI installs [tws]; the stub is only for a [dev]-only environment)
    except ImportError:
        class Option:
            def __init__(self, symbol="", lastTradeDateOrContractMonth="", strike=0.0, right="", exchange="", tradingClass=""):
                self.symbol, self.lastTradeDateOrContractMonth, self.strike, self.right = symbol, lastTradeDateOrContractMonth, strike, right
                self.tradingClass, self.conId = tradingClass, 0
        monkeypatch.setitem(sys.modules, "ib_async", SimpleNamespace(Option=Option))
    ch._QUAL.clear()
    ch._QUOTES.clear()
    monkeypatch.setattr(ch, "POLL_S", 0.0)
    monkeypatch.setattr(ch, "QUOTE_WAIT_S", 0.3)
    monkeypatch.setattr(ch, "NEARLY_S", 0.1)
    monkeypatch.setattr(ch, "BA_GRACE_S", 0.05)
    real_sleep = asyncio.sleep

    async def sleep(s, *a, **k):
        for ib in FakeIB.live:
            ib.tick()
        await real_sleep(0.01)
    FakeIB.live = []
    monkeypatch.setattr(ch.asyncio, "sleep", sleep)
    yield


def make(**kw):
    ib = FakeIB(**kw)
    FakeIB.live.append(ib)
    tc = object.__new__(ch.TwsChain)
    tc.ib = ib
    return tc, ib


GRID = [("20261218", k, "P", "SPX") for k in (6000, 6050, 6100, 6150)]


def test_batch_ends_when_every_line_has_greeks_and_is_cancelled():
    tc, ib = make(fill_after=2)
    rows = asyncio.run(tc.quotes("SPX", GRID))
    assert [r["strike"] for r in rows] == [6000, 6050, 6100, 6150]
    assert all(r["ib_iv"] == 0.2 and r["mid"] == pytest.approx(1.1) for r in rows)
    assert len(ib.cancelled) == 4
    assert all(t.polls <= 3 for t in ib.tickers)       # stopped as soon as complete, not at the wait cap


def test_a_line_that_never_fills_stops_at_the_cap_and_shows_missing():
    tc, ib = make(never={6100})
    rows = asyncio.run(tc.quotes("SPX", GRID))
    by = {r["strike"]: r for r in rows}
    assert by[6100]["ib_iv"] is None and by[6100]["mid"] is None   # missing, not zero
    assert by[6000]["ib_iv"] == 0.2
    assert len(ib.cancelled) == 4


def test_quotes_and_contracts_are_reused():
    tc, ib = make()
    asyncio.run(tc.quotes("SPX", GRID))
    asyncio.run(tc.quotes("SPX", GRID[:2]))
    assert ib.qualified == 4 and len(ib.streamed) == 4


def test_stale_quote_is_read_again_without_qualifying_again(monkeypatch):
    tc, ib = make()
    asyncio.run(tc.quotes("SPX", GRID))
    monkeypatch.setattr(ch, "QUOTE_TTL_S", -1)
    asyncio.run(tc.quotes("SPX", GRID))
    assert ib.qualified == 4 and len(ib.streamed) == 8


def test_missing_strike_is_remembered_and_not_streamed():
    tc, ib = make(missing={6050})
    rows = asyncio.run(tc.quotes("SPX", GRID))
    assert 6050 not in [r["strike"] for r in rows] and len(rows) == 3
    ch._QUOTES.clear()
    asyncio.run(tc.quotes("SPX", GRID))
    assert ib.qualified == 4


def test_batch_where_nothing_qualifies_is_not_remembered():
    tc, ib = make(missing={6000, 6050, 6100, 6150})
    assert asyncio.run(tc.quotes("SPX", GRID)) == []
    asyncio.run(tc.quotes("SPX", GRID))
    assert ib.qualified == 8                             # asked again: could have been a TWS hiccup


def test_batches_are_split():
    tc, ib = make()
    grid = [("20261218", 5000 + 5 * i, "C", "SPX") for i in range(10)]
    rows = asyncio.run(tc.quotes("SPX", grid, batch=4))
    assert len(rows) == 10 and len(ib.cancelled) == 10


def test_incomplete_line_is_read_again_soon_not_poisoned_for_two_minutes():
    """Gemini (PR 86 follow-up): a timed-out line was cached for QUOTE_TTL_S. Now it gets a short TTL: re-read after
    SHORT_TTL_S, while the complete lines stay cached. (Not at once: a dead line makes its batch wait out the cap.)"""
    tc, ib = make(never={6100})
    asyncio.run(tc.quotes("SPX", GRID))
    assert len(ib.streamed) == 4
    dead = ("SPX", "20261218", 6100.0, "P", "SPX")
    assert ch._QUOTES[dead][2] == ch.SHORT_TTL_S < ch.QUOTE_TTL_S
    assert all(v[2] == ch.QUOTE_TTL_S for k, v in ch._QUOTES.items() if k != dead)
    asyncio.run(tc.quotes("SPX", GRID))                        # inside the short TTL: no new TWS requests
    assert len(ib.streamed) == 4
    ch._QUOTES[dead] = (ch._QUOTES[dead][0] - ch.SHORT_TTL_S - 1, *ch._QUOTES[dead][1:])   # 21 s later
    ib.never.clear()                                            # the quote arrives this time
    rows = asyncio.run(tc.quotes("SPX", GRID))
    assert len(ib.streamed) == 5 and ib.streamed[-1].strike == 6100       # only the incomplete line was asked again
    assert {r["strike"]: r["ib_iv"] for r in rows}[6100] == 0.2


def test_greeks_before_bid_ask_waits_for_the_quote_before_cancelling(monkeypatch):
    """Gemini: model greeks can land before bid/ask; cancelling then left mid None."""
    monkeypatch.setattr(ch, "BA_GRACE_S", 1.0)
    tc, ib = make(fill_after=2, ba_after=6)
    rows = asyncio.run(tc.quotes("SPX", GRID))
    assert all(r["ib_iv"] == 0.2 and r["mid"] == pytest.approx(1.1) for r in rows)
    assert all(t.polls >= 6 for t in ib.tickers)


def test_a_line_with_no_bid_costs_the_grace_not_the_cap():
    """The wait for bid/ask is bounded: a deep-OTM line with no bid ends at BA_GRACE_S, not QUOTE_WAIT_S / NEARLY_S."""
    import time
    tc, ib = make(nobid={6150})
    t0 = time.monotonic()
    rows = asyncio.run(tc.quotes("SPX", GRID))
    by = {r["strike"]: r for r in rows}
    assert by[6150]["ib_iv"] == 0.2 and by[6150]["mid"] is None        # priced as missing, not zero
    assert all(t.polls < 25 for t in ib.tickers)                       # the 0.3 s cap would be ~30 polls


def test_day_rollover_clears_the_cache_before_it_is_read(monkeypatch):
    import datetime
    tc, ib = make()
    asyncio.run(tc.quotes("SPX", GRID))
    assert len(ib.streamed) == 4
    monkeypatch.setattr("trading_hub.core.clock.us_date", lambda: datetime.date(2031, 1, 2))
    asyncio.run(tc.quotes("SPX", GRID))                         # a new US day: yesterday's quotes and contracts are not used
    assert len(ib.streamed) == 8 and ib.qualified == 8
