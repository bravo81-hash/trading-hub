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


def test_a_hung_download_is_said_and_never_doubled(monkeypatch, caplog):
    import threading
    let_go, calls = threading.Event(), []

    def hung(st):
        calls.append(1)
        let_go.wait(5)
        return {"asked": ["SLV"], "still": []}
    monkeypatch.setattr(HC, "refresh", hung)
    monkeypatch.setattr(state, "get", lambda: None)
    for k, v in (("EVERY_S", 0.01), ("LIMIT_S", 0.03), ("RETRY_S", 0.05)):
        monkeypatch.setattr(HC, k, v)

    async def go():
        t = asyncio.create_task(HC.loop())
        await asyncio.sleep(0.2)
        during = len(calls)
        let_go.set()
        await asyncio.sleep(0.3)
        t.cancel()
        return during

    assert asyncio.run(go()) == 1 and len(calls) > 1, "one request while it hangs, new ones once it has ended"
    assert "has not answered" in caplog.text


def test_pnl_is_read_as_soon_as_tws_connects(monkeypatch):
    status = NS(connected=False, connected_at=None)
    monkeypatch.setattr(state, "get", lambda: NS(tws=NS(status=status)))
    monkeypatch.setattr(pnl, "CYCLE_S", 0.6)

    async def waited(**change):
        loop = asyncio.get_running_loop()
        a = loop.time()
        if change:
            loop.call_later(0.05, lambda: status.__dict__.update(change))
        await pnl._pause(0.02)
        return loop.time() - a

    async def go():
        return [await waited(connected=True, connected_at="a"), await waited(), await waited(connected_at="b"), await waited(connected=False)]

    start, steady, slept, lost = asyncio.run(go())
    assert start < 0.4, "a hub that has just started"
    assert steady >= 0.55, "connected all along: the usual five minutes"
    assert slept < 0.4, "lost and made again between two looks"
    assert lost >= 0.55, "a lost link alone is nothing to read"
