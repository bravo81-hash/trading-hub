"""TwsChain.quotes streams each batch and stops early, and caches contracts and quotes (10 Dec 2026 speed-up)."""
import asyncio
from types import SimpleNamespace

import pytest

from trading_hub.market import chain as ch


class FakeIB:
    def __init__(self, missing=(), fill_after=2, never=()):
        self.missing, self.fill_after, self.never = set(missing), fill_after, set(never)
        self.qualified, self.streamed, self.cancelled = 0, [], []
        self.tickers = []

    async def qualifyContractsAsync(self, *cons):
        for c in cons:
            self.qualified += 1
            if c.strike not in self.missing:
                c.conId = int(c.strike * 10) + (1 if c.right == "P" else 2)
        return [c for c in cons if c.conId]

    def reqMktData(self, c, *a):
        t = SimpleNamespace(contract=c, bid=None, ask=None, modelGreeks=None, marketDataType=1, polls=0)
        self.streamed.append(c)
        self.tickers.append(t)
        return t

    def cancelMktData(self, c):
        self.cancelled.append(c)

    def tick(self):
        for t in self.tickers:
            t.polls += 1
            if t.polls >= self.fill_after and t.contract.strike not in self.never and t.modelGreeks is None:
                t.bid, t.ask = 1.0, 1.2
                t.modelGreeks = SimpleNamespace(impliedVol=0.2, gamma=0.01, vega=0.1, theta=-0.05, delta=-0.3)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    ch._QUAL.clear()
    ch._QUOTES.clear()
    monkeypatch.setattr(ch, "POLL_S", 0.0)
    monkeypatch.setattr(ch, "QUOTE_WAIT_S", 0.3)
    monkeypatch.setattr(ch, "NEARLY_S", 0.1)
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
