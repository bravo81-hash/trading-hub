"""Live prices for the page on screen (C30, 30 Dec 2026). Read-only.

The page asks once a second and says which trades it shows; that is also what keeps their options streaming (`live/feed.py`). When it stops
asking (another screen, a hidden window) they are let go within seconds."""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Query

from trading_hub import state
from trading_hub.core import clock
from trading_hub.live import book
from trading_hub.live import feed as F  # noqa: N812
from trading_hub.risk import inputs

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/live", tags=["live"])
STEP_S = 0.5
IDLE_S = 5.0
BOOK_S = 60.0       # how often the book everything else works from is brought up to date with the live prices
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
    time_ = asyncio.get_running_loop().time
    looking = renewing = None
    renewed, had, groups = time_(), None, {}
    try:
        while True:
            wait = IDLE_S
            try:
                ib = _ib(st)
                if ib is None or clock.session_phase() not in OPEN:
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
                    if (renewing is None or renewing.done()) and time_() - renewed >= BOOK_S:
                        renewed, renewing = time_(), asyncio.create_task(_renew(st, feed))
            except Exception:
                log.exception("live prices: one look failed")
                wait = IDLE_S
            await asyncio.sleep(wait)
    finally:
        for t in (looking, renewing):
            if t:
                t.cancel()
        feed.detach()


async def _renew(st, feed: F.Feed) -> None:
    from trading_hub.api import risk
    try:
        await risk.freshen(st, feed)
    except Exception:  # noqa: BLE001  the book as it was stands, with its own time
        log.exception("the book was not brought up to date with the live prices")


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
    """What streams now: {on, why, quotes: {ticker: {px, chg_pct, at, live}}, trades: {id: {pnl, pct, spot, delta, ..., at, live}}, lines, limited}.
    `ids`: the trades on screen, a comma between them. A trade the feed doesn't have keeps the book's figures and the book's time."""
    st = state.get()
    data, feed, now = inputs.current(st), st.extras.get("live"), datetime.now(UTC)
    why = _off(st, data, feed)
    if feed is None or why and (data or {}).get("demo"):
        return {"on": False, "why": why or "live prices are starting", "now": now.isoformat(), "quotes": {}, "trades": {}, "lines": 0, "limited": None}
    feed.watch(i for i in ids.split(",") if i)
    quotes = {s: {**q, "at": q["at"].isoformat(), "live": why is None and book.is_live(q["at"], now)} for s, q in list(feed.quotes.items())}
    limited = f"IBKR has no room for more live prices now: {feed.cap} instead of {feed.max}. Closing quote windows in TWS frees some." if feed.cap < feed.max else None
    return {"on": why is None, "why": why, "now": now.isoformat(), "quotes": quotes, "lines": feed.lines(), "limited": limited,
            "trades": book.rows(data, feed, now) if data and why is None else {}}
