"""The daily closes of what he holds, fetched without being asked (BUG-116, 25 Dec 2026).

A rule such as "close at or below the long strike" can only be judged on a finished close. The bars came with Refresh or Find
ideas alone, so the day after a quiet evening the rule read "not checked" on every stock whose bar had been saved before the
bell. Free daily bars (Yahoo), one short request, no TWS lines. Read-only."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from trading_hub import state
from trading_hub.core import calendar, clock, respcache

from . import data as D
from . import exits

log = logging.getLogger(__name__)
EVERY_S = 60
RETRY_S = 30 * 60      # after a try, whether or not every close came
LIMIT_S = 180          # past this Yahoo hangs: said in the log, and no second request while the first one lives


def behind(pos: dict | None, scan: dict | None, S: dict, store, now: datetime | None = None) -> list[str]:
    """Held stocks and ETFs without the last finished session's close, once the free source has it."""
    if (pos or {}).get("status") not in ("ok", "manual"):
        return []
    last = calendar.last_completed_session(clock.now_et(now))
    if D._since(last, now) < D.BAR_SETTLE:
        return []
    out = []
    for t in sorted(pos.get("agg") or {}):
        if not t or t.upper() in exits.INDEX_OPT:
            continue
        c = exits.last_close(exits.bars_for(t, scan, S, store, now), now)
        if c is None or c["kind"] != "close" or clock.sessions_behind(c["date"], now):
            out.append(t)
    return out


def refresh(st, now: datetime | None = None, fetch=None) -> dict:
    """Fetch what `behind` names. {asked, still: those the source didn't bring}."""
    from trading_hub.index.service import store_of

    from . import service as SV  # noqa: N812
    S, scan = SV.settings_for(st.settings), (st.extras.get("stocks") or {}).get("scan")
    if (scan or {}).get("demo"):
        scan = None
    pos, store = SV.held_positions(S, st.extras.get("positions")), store_of(st)
    names = behind(pos, scan, S, store, now)
    if not names:
        return {"asked": [], "still": []}
    (fetch or D.fetch_yfinance)(S, names)
    still = behind(pos, scan, S, store, now)
    if still != names:
        respcache.bump()   # answers judged on the older bars are out of date
    if still:
        log.warning("no daily close yet for %s", ", ".join(still))
    return {"asked": names, "still": still}


async def loop() -> None:
    clock_ = asyncio.get_running_loop().time
    after, job = 0.0, None
    while True:
        await asyncio.sleep(EVERY_S)
        if job is None:
            if clock_() < after:
                continue
            job = asyncio.create_task(asyncio.to_thread(refresh, state.get()))
            if not (await asyncio.wait({job}, timeout=LIMIT_S))[0]:
                log.warning("held closes: Yahoo has not answered for %s s; no new request until it does", LIMIT_S)
        if not job.done():         # a thread can't be stopped, so it is waited for, never doubled
            continue
        try:
            asked = job.result()["asked"]
        except Exception:  # noqa: BLE001  logged; tried again later
            log.exception("held closes not fetched")
            asked = True
        job = None
        if asked:
            after = clock_() + RETRY_S
