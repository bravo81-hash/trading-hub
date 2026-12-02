"""Settlement prints against a stubbed TWS.

Ported from TWS Matcher tests/test_logic.py SettlementPrintFetchTests. The fetch
is async now and the cache is the settlement_prints table, not a JSON file.
"""
import asyncio
import threading
from datetime import date

import pytest

from trading_hub.core import clock, db
from trading_hub.positions import settlement


class Bar:
    def __init__(self, d, o, c):
        self.date, self.open, self.close = d, o, c
        self.high, self.low = max(o, c), min(o, c)


class StubIB:
    def __init__(self, bars):
        self.bars, self.requests = bars, 0

    async def reqContractDetailsAsync(self, contract):
        return [type("D", (), {"contract": contract})()]

    async def reqHistoricalDataAsync(self, *a, **kw):
        self.requests += 1
        return self.bars


@pytest.fixture
def cache(tmp_path):
    con = db.open_db(tmp_path / "t.db")
    yield settlement.PrintCache(con, threading.RLock())
    con.close()


@pytest.fixture(autouse=True)
def _clear():
    settlement._provisional.clear()


def bars():
    return [Bar(date(2026, 8, 28), 3014.15, 2972.37), Bar(date(2026, 8, 31), 2967.43, 2956.45)]


def run(coro):
    return asyncio.run(coro)


def test_fetches_the_expiry_bar_and_caches_it(cache):
    ib = StubIB(bars())
    got = run(settlement.collect_settlement_closes(ib, [("RUT", "20260831")], cache))
    assert got[("RUT", "20260831")]["close"] == pytest.approx(2956.45)
    assert not got[("RUT", "20260831")]["provisional"]
    # a past session's print never changes: the second call must not hit TWS
    again = run(settlement.collect_settlement_closes(ib, [("RUT", "20260831")], cache))
    assert ib.requests == 1
    assert again[("RUT", "20260831")]["close"] == got[("RUT", "20260831")]["close"]


def test_saturday_osi_date_falls_back_to_the_last_session(cache):
    """An AM-settled monthly encodes the Saturday; the print is Friday's."""
    got = run(settlement.collect_settlement_closes(StubIB(bars()), [("RUT", "20260901")], cache))
    assert got[("RUT", "20260901")]["bar_date"] == "20260831"


def test_todays_print_is_provisional_and_never_cached(cache):
    today = clock.us_date()
    stamp = today.strftime("%Y%m%d")
    ib = StubIB([Bar(today, 100.0, 101.0)])
    got = run(settlement.collect_settlement_closes(ib, [("IWM", stamp)], cache))
    assert got[("IWM", stamp)]["provisional"]
    assert cache.get("IWM", stamp) is None
    run(settlement.collect_settlement_closes(ib, [("IWM", stamp)], cache))
    assert ib.requests == 1  # held in memory inside the window
    settlement._provisional.clear()
    run(settlement.collect_settlement_closes(ib, [("IWM", stamp)], cache))
    assert ib.requests == 2


def test_a_broken_symbol_is_absent_not_fatal(cache):
    class Angry(StubIB):
        async def reqHistoricalDataAsync(self, *a, **kw):
            raise RuntimeError("no market data permissions")

    assert run(settlement.collect_settlement_closes(Angry([]), [("RUT", "20260831")], cache)) == {}


def test_duration_uses_the_us_date():
    assert settlement.duration_for("20260820", today=date(2026, 8, 31)) == "17 D"
    assert settlement.duration_for("20240101", today=date(2026, 8, 31)) == "2 Y"
