"""Live prices for the page on screen (C30, 30 Dec 2026). Read-only.

The page asks once a second and says which trades it shows; that is also what keeps their options streaming (`live/feed.py`). When it stops
asking (another screen, a hidden window) they are let go within seconds.

These figures are for the page only. The book that verdicts, limits, alerts and the phone work from changes with the whole reading, every five
minutes (his choice, 30 Dec 2026)."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Query

from trading_hub import state
from trading_hub.core import clock
from trading_hub.live import book
from trading_hub.live import feed as F  # noqa: N812
from trading_hub.live import last
from trading_hub.risk import inputs

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/live", tags=["live"])
STEP_S = 0.5
IDLE_S = 5.0
LAST_S = 15.0
OPEN = ("open", "last_hour")


def _cap(st) -> int:
    v = (st.settings.get("tws") or {}).get("live_lines", F.CAP)
    return max(0, min(80, v)) if isinstance(v, int) and not isinstance(v, bool) else F.CAP


def _ib(st):
    return st.tws.ib if st.tws and st.tws.status.connected else None


async def _learn(feed: F.Feed, names) -> None:
    try:
        await feed.learn(names)
    except Exception:  # noqa: BLE001  asked again later
        log.exception("tickers for the live prices not looked up")


async def loop() -> None:
    """Twice a second while the US session is open and TWS is connected."""
    st = state.get()
    if not _cap(st):
        return
    feed = st.extras["live"] = F.Feed(_cap(st))
    looking, had, groups = None, None, {}
    try:
        while True:
            wait = IDLE_S
            try:
                ib = _ib(st)
                if ib is None or clock.session_phase() not in OPEN or (st.extras.get("risk_inputs") or {}).get("demo"):
                    feed.detach()
                else:
                    wait = STEP_S
                    feed.attach(ib)
                    held, data = ib.positions(), st.extras.get("risk_inputs")
                    if data is not had:
                        had, groups = data, F.groups(data)
                    names = feed.tickers(held)
                    if (looking is None or looking.done()) and feed.unknown(names):
                        looking = asyncio.create_task(_learn(feed, names))
                    feed.step(held, groups)
            except Exception:
                log.exception("live prices: one look failed")
                wait = IDLE_S
            await asyncio.sleep(wait)
    finally:
        if looking:
            looking.cancel()
        feed.detach()


def _last(st) -> dict:
    """SPX, RUT and VIX as last read, for when they don't stream. Worked out again every 15 seconds at most: the index quotes are a large record."""
    at, got = st.extras.get("live_last") or (None, None)
    if at is None or not 0 <= time.monotonic() - at < LAST_S:
        try:
            got = last.all_of(st)
        except Exception:  # noqa: BLE001  the page says it has no price; the live figures never wait for this
            log.exception("last index prices not read")
            got = {}
        st.extras["live_last"] = (time.monotonic(), got)
    return got


def _off(st, data: dict | None, feed: F.Feed | None) -> str | None:
    """Why nothing streams now, in his words, or None."""
    if data and data.get("demo"):
        return "made-up prices: nothing streams"
    if not _cap(st):
        return "live prices are switched off in System > Settings"
    if clock.session_phase() not in OPEN:
        return "prices stream while the US market is open, from 9:30 New York time"
    return "live prices are starting" if feed is None else feed.why()


@router.get("")
def get_live(ids: str = Query("", max_length=4000)) -> dict:
    """What streams now: {on, why, quotes: {ticker: {px, chg_pct, at, live}}, trades: {id: {pnl, pct, spot, delta, ..., at, live}}, lines, limited,
    last: {SPX, RUT, VIX: {px, chg_pct, at, close, source}} as last read}.
    `ids`: the trades on screen, a comma between them. A trade the feed doesn't have keeps the book's figures and the book's time."""
    st = state.get()
    data, feed, now = inputs.current(st), st.extras.get("live"), datetime.now(UTC)
    why = _off(st, data, feed)
    if feed is None or why and (data or {}).get("demo"):
        return {"on": False, "why": why or "live prices are starting", "now": now.isoformat(), "quotes": {}, "trades": {}, "lines": 0, "limited": None, "last": _last(st)}
    feed.watch(i for i in ids.split(",") if i)
    quotes = {s: {**q, "at": q["at"].isoformat(), "live": why is None and book.is_live(q["at"], now)} for s, q in list(feed.quotes.items())}
    limited = f"IBKR has no room for more live prices now: {feed.cap} instead of {feed.max}. Closing quote windows in TWS frees some." if feed.cap < feed.max else None
    return {"on": why is None, "why": why, "now": now.isoformat(), "quotes": quotes, "lines": feed.lines(), "limited": limited, "on_screen": feed.streaming(), "last": {} if why is None and all(s in quotes for s in last.SYMS) else _last(st),
            "trades": book.rows(data, feed, now) if data and why is None else {}}
