"""BUG-116: the finished daily closes of held stocks come without a Refresh, so rules about the close are judged."""
import asyncio
from datetime import datetime
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from trading_hub import state
from trading_hub.api import pnl
from trading_hub.core import clock
from trading_hub.stocks import exits
from trading_hub.stocks import held_closes as HC

POS = {"status": "ok", "agg": {"SLV": {}, "SPX": {}, "NFLX": {}}}


def et(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=clock.ET)


@pytest.fixture
def saved(monkeypatch):
    """What the hub has per ticker: (date, saved before the close?)."""
    have = {}

    def bars_for(t, scan, S, store, now=None):
        if t not in have:
            return None
        day, early = have[t]
        df = pd.DataFrame({"Close": 10.0}, index=pd.bdate_range(end=day, periods=70))
        df.attrs.update(before_close=early, dated=True)
        return df
    monkeypatch.setattr(exits, "bars_for", bars_for)
    return have


def test_a_price_saved_before_the_bell_an_old_close_and_no_bars_are_all_behind(saved):
    saved.update(SLV=("2026-12-23", True), NFLX=("2026-12-23", False))
    assert HC.behind(POS, None, {}, None, et(24, 10)) == ["SLV"], "index options need no stock close"
    saved["NFLX"] = ("2026-12-22", False)
    assert HC.behind(POS, None, {}, None, et(24, 10)) == ["NFLX", "SLV"]
    del saved["SLV"]
    assert "SLV" in HC.behind(POS, None, {}, None, et(24, 10))
    assert HC.behind({"status": "missing"}, None, {}, None, et(24, 10)) == [], "nothing known to be held, nothing asked"


def test_it_waits_until_the_free_source_has_the_close(saved):
    saved.update(SLV=("2026-12-24", True), NFLX=("2026-12-24", True))      # a half day: the bell is at 13:00
    assert HC.behind(POS, None, {}, None, et(24, 13, 5)) == []
    assert HC.behind(POS, None, {}, None, et(24, 13, 20)) == ["NFLX", "SLV"]


def test_only_the_missing_ones_are_asked_and_what_stays_missing_is_named(saved, monkeypatch):
    from trading_hub.index import service as IS
    from trading_hub.stocks import service as SV
    monkeypatch.setattr(IS, "store_of", lambda st: None)
    monkeypatch.setattr(SV, "settings_for", lambda s: {})
    monkeypatch.setattr(SV, "held_positions", lambda S, p: POS)
    asked = []

    def fetch(S, names):
        asked.append(names)
        saved["SLV"] = ("2026-12-23", False)
    st = NS(settings={}, extras={})
    assert HC.refresh(st, et(24, 10), fetch) == {"asked": ["NFLX", "SLV"], "still": ["NFLX"]}
    saved["NFLX"] = ("2026-12-23", False)
    assert HC.refresh(st, et(24, 10), fetch) == {"asked": [], "still": []} and len(asked) == 1


def test_pnl_is_read_as_soon_as_tws_connects_after_a_start(monkeypatch):
    status = NS(connected=False)
    monkeypatch.setattr(state, "get", lambda: NS(tws=NS(status=status)))
    monkeypatch.setattr(pnl, "CYCLE_S", 0.6)

    async def waited():
        t = asyncio.get_running_loop().time
        a = t()
        await pnl._pause(0.02)
        return t() - a

    async def go():
        asyncio.get_running_loop().call_later(0.05, lambda: setattr(status, "connected", True))
        first = await waited()
        return first, await waited()

    first, second = asyncio.run(go())
    assert first < 0.4 and second >= 0.55, "connected all along: the usual five minutes"
