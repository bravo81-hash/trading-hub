"""F13 "Test TWS connection": the SPX quote streams and stops as soon as a price is in (a snapshot could hang off-hours)."""
import asyncio
import sys
import types

from trading_hub.system import diag


class Tick:
    def __init__(self):
        self.last, self.close, self.marketDataType, self.n = float("nan"), float("nan"), None, 0

    def marketPrice(self):
        self.n += 1
        if self.n >= 3:  # the frozen close arrives after a moment
            self.close, self.marketDataType = 6800.5, 2
        return float("nan")


class IB:
    def __init__(self):
        self.t, self.types, self.cancelled = Tick(), [], False

    async def qualifyContractsAsync(self, c):
        return [c]

    def reqMarketDataType(self, n):
        self.types.append(n)

    def reqMktData(self, *a):
        return self.t

    def cancelMktData(self, c):
        self.cancelled = True


def test_spx_quote_polls_until_a_price_arrives(monkeypatch):
    monkeypatch.setitem(sys.modules, "ib_async", types.SimpleNamespace(Index=lambda *a: object()))
    ib = IB()
    q = asyncio.run(diag._quote(ib, timeout=5))
    assert q == {"price": 6800.5, "market_data_type": "frozen (live after the close)"}
    assert ib.types == [2] and ib.cancelled


def test_spx_quote_none_after_timeout(monkeypatch):
    monkeypatch.setitem(sys.modules, "ib_async", types.SimpleNamespace(Index=lambda *a: object()))
    ib = IB()
    ib.t.marketPrice = lambda: float("nan")
    q = asyncio.run(diag._quote(ib, timeout=0.5))
    assert q["price"] is None and ib.cancelled
