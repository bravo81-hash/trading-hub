"""BUG-241: quotes read while the market is closed are not the last session's, and never replace them."""
from datetime import datetime

import pytest

from trading_hub.api import index
from trading_hub.core import clock

THU, SAT = "2026-12-31T15:46:00-05:00", "2027-01-02T07:12:00-05:00"
WEEKEND, MON = datetime(2027, 1, 2, 7, 15, tzinfo=clock.ET), datetime(2027, 1, 4, 10, 0, tzinfo=clock.ET)


def test_a_reading_from_the_session_stands_out_of_hours_and_a_closed_one_never_does():
    assert not clock.quote_age(THU, WEEKEND)["stale"]
    got = clock.quote_age(SAT, WEEKEND)
    assert got["stale"] and "market closed" in got["why"] and "07:12" in got["why"]
    assert not clock.quote_age("2026-12-31T16:10:00-05:00", WEEKEND)["stale"]      # index options trade to 16:15
    assert clock.quote_age("2027-01-04T08:00:00-05:00", datetime(2027, 1, 4, 8, 5, tzinfo=clock.ET))["stale"]


@pytest.mark.parametrize("times,now,keeps", [([THU, THU], WEEKEND, True), ([THU, SAT], WEEKEND, False), ([THU, None], WEEKEND, False), ([], WEEKEND, False), ([THU, THU], MON, False)])
def test_the_last_sessions_quotes_are_kept_only_while_closed_and_whole(times, now, keeps):
    assert bool(index.kept(times, now)) is keeps


def test_refresh_skips_the_quotes_it_keeps(monkeypatch):
    import asyncio

    from trading_hub.system import update

    async def read(*a, **k):
        raise AssertionError("read anyway")
    monkeypatch.setattr(index, "kept_index", lambda *a: "kept")
    monkeypatch.setattr(index, "kept_fly", lambda *a: "kept")
    monkeypatch.setattr(index, "refresh_index_chain", read)
    monkeypatch.setattr(index, "refresh_fly_chain", read)
    monkeypatch.setattr(update.state, "get", lambda: type("S", (), {"settings": {}})())
    assert asyncio.run(update._run_step("index_chain")) == asyncio.run(update._run_step("fly_chains")) == {"skipped": "kept"}


def test_kept_quotes_do_not_start_the_next_update_at_once(monkeypatch):
    from trading_hub.system import update
    st = type("S", (), {"settings": {}, "extras": {}})()
    monkeypatch.setattr(update, "cfg", lambda s: {"enabled": True, "open_min": 60, "closed_min": 60})
    monkeypatch.setattr(update, "_tws_up", lambda s: True)
    monkeypatch.setitem(update.status, "finished", "2027-01-02T12:00:00+00:00")
    now = datetime.fromisoformat("2027-01-02T12:05:00+00:00")
    for detail, at_once in (("TWS is not connected: start TWS, then update again", True), ("the market is closed", False)):
        monkeypatch.setitem(update.status, "steps", [{"key": "index_chain", "state": "skipped", "detail": detail}])
        assert (update.next_auto(st, now) == now) is at_once
