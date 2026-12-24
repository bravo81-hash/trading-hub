"""BUG-115: an answer from TWS that never ends (the computer slept) must fail the read, say so and let the next one work."""
import asyncio
from types import SimpleNamespace as NS

import pytest
from fastapi import HTTPException

from trading_hub import state
from trading_hub.api import pnl, positions, risk
from trading_hub.core import tws


class Fresh:
    def __init__(self):
        self.bad = {}

    def failed(self, source, why):
        self.bad[source] = why


class DeafIB:
    """Connected, but the end of its answer about positions got lost."""

    def __init__(self):
        self.asked = 0

    def managedAccounts(self):
        return ["U1111111"]

    async def reqPositionsAsync(self):
        self.asked += 1
        await asyncio.Event().wait()


def test_answer_gives_up_with_a_reason_and_passes_the_rest_on():
    async def ok():
        return 5

    async def never():
        await asyncio.Event().wait()

    async def broken():
        raise ValueError("no")

    assert asyncio.run(tws.answer(ok(), "x")) == 5
    with pytest.raises(TimeoutError, match="TWS did not answer within 0.01 s: positions"):
        asyncio.run(tws.answer(never(), "positions", 0.01))
    with pytest.raises(ValueError, match="no"):
        asyncio.run(tws.answer(broken(), "x"))


@pytest.mark.parametrize("api, source", [(positions, "ibkr_positions"), (risk, "ibkr_risk"), (pnl, "ibkr_pnl")])
def test_a_lost_answer_does_not_stop_the_reads_for_good(monkeypatch, api, source):
    ib, fresh = DeafIB(), Fresh()
    renewed = []

    async def renew():
        renewed.append(1)

    st = NS(tws=NS(ib=ib, renew=renew, status=NS(connected=True, last_error=None)), settings={}, con=None, lock=None, fresh=fresh, extras={})
    monkeypatch.setattr(state, "get", lambda: st)
    monkeypatch.setattr(api, "LIMIT_S", 0.05)
    monkeypatch.setattr(positions, "_unanswered", 0)
    if api is pnl:
        monkeypatch.setattr(pnl, "_alias", lambda *a: None)

    async def twice():
        monkeypatch.setattr(api, "_busy", asyncio.Lock())
        for _ in range(2):
            with pytest.raises(HTTPException, match="did not answer"):
                await asyncio.wait_for(api.check_now(), 5)
        assert not api._busy.locked()

    asyncio.run(twice())
    assert ib.asked == 2, "the second read asked TWS again"
    assert "did not answer" in fresh.bad[source]
    assert len(renewed) == (1 if api is positions else 0), "two reads in a row without an answer: hang up and connect again"


def test_ib_async_sends_a_new_request_after_one_was_given_up():
    """What the fix rests on: ib_async lets later callers join the request in flight, and drops it once its last caller has left."""
    from ib_async import IB
    ib, sent = IB(), []
    ib.client.reqPositions = lambda: sent.append(1)

    async def go():
        for _ in range(2):
            with pytest.raises(TimeoutError):
                await tws.answer(ib.reqPositionsAsync(), "positions", 0.01)

    asyncio.run(go())
    assert len(sent) == 2


def test_the_day_is_closed_by_its_own_bell():
    """BUG-117: a half day ends at 13:00, so its closing P&L and volatility record don't wait for the usual hours."""
    from datetime import date, datetime

    from trading_hub.core import clock
    from trading_hub.market import surface
    from trading_hub.pnl import today
    assert today.close_capture("2026-12-24") == "2026-12-24T18:15:00+00:00" and today.close_capture("2026-12-23") == "2026-12-23T21:15:00+00:00"
    assert [f"{t:%H:%M}" for d in (date(2026, 12, 24), date(2026, 12, 23)) for t in surface.record_window(d)] == ["12:40", "13:15", "15:40", "16:15"]

    class Empty:
        def query(self, *a):
            return []
    at = lambda d, h, m: surface.record_due(Empty(), datetime(2026, 12, d, h, m, tzinfo=clock.ET))  # noqa: E731
    assert at(24, 12, 45) and not at(24, 15, 45) and at(23, 15, 45) and not at(23, 12, 45) and not at(25, 12, 45)


def test_another_error_between_two_lost_answers_does_not_hide_them(monkeypatch):
    from trading_hub.positions import service
    renewed, errors = [], iter([TimeoutError("late"), ValueError("odd"), TimeoutError("late")])

    async def renew():
        renewed.append(1)

    async def cycle(*a):
        raise next(errors)
    st = NS(tws=NS(ib=DeafIB(), renew=renew, status=NS(connected=True, last_error=None)), settings={}, con=None, lock=None, fresh=Fresh(), extras={})
    monkeypatch.setattr(state, "get", lambda: st)
    monkeypatch.setattr(service, "run_cycle", cycle)
    monkeypatch.setattr(positions, "_unanswered", 0)

    async def go():
        monkeypatch.setattr(positions, "_busy", asyncio.Lock())
        for want in (0, 0, 1):
            with pytest.raises(HTTPException):
                await positions.check_now()
            assert len(renewed) == want

    asyncio.run(go())


def test_a_sleep_of_the_computer_ends_the_pause_and_spoils_the_read(monkeypatch):
    """The wall clock jumps eight hours while the event loop's own clock stands still."""
    jump = [0.0]
    real = tws.time.time
    monkeypatch.setattr(tws, "time", NS(time=lambda: real() + jump[0]))

    async def go():
        loop = asyncio.get_running_loop()
        loop.call_later(0.03, lambda: jump.__setitem__(0, 8 * 3600))
        a = loop.time()
        await tws.nap(300, step=0.01)
        assert loop.time() - a < 5, "not the rest of the five minutes"

        async def slept_through():
            jump[0] += 8 * 3600
            return "values from before the sleep"
        with pytest.raises(TimeoutError, match="slept during the read"):
            await tws.answer(slept_through(), "positions", 30)

    asyncio.run(asyncio.wait_for(go(), 10))
