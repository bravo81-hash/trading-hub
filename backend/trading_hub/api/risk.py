"""Risk & P&L tab API, risk book part (C2). Read-only: nothing here talks to an order path."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException

from trading_hub import state
from trading_hub.core import clock, security
from trading_hub.core.tws import answer, nap
from trading_hub.review import journal
from trading_hub.review import store as review_store
from trading_hub.risk import feed, metrics, service
from trading_hub.story import extremes, marks

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/risk", tags=["risk"])
CYCLE_S = 300  # TM collected Greeks every 5 minutes (they need market-data lines)
LIMIT_S = 300  # one whole read (25 s as a rule, 158 s once after a restart): past this it has failed (BUG-115)
KEEP_MIN = 15     # a reading with most prices missing doesn't replace one younger than this
AGAIN_S = 60      # and is tried again this soon
_busy = asyncio.Lock()


class Thin(HTTPException):
    """A reading TWS sent most underlying prices of missing."""


def _thin(old: dict | None, new: dict) -> str | None:
    """Why this reading must not replace the last one, or None (BUG-169). TWS lost its link to IBKR in the middle of one on 28 Dec 2026: a price came
    for 1 of 29 trades, and for five minutes every page and the phone showed that one as the whole book."""
    marks = lambda r: ((r or {}).get("_feed") or {}).get("marks") or []  # noqa: E731
    was, now = marks(old), marks(new)
    have = lambda rows: sum(1 for m in rows if m["spot"] is not None)  # noqa: E731
    if not was or not now or datetime.fromisoformat(new["captured_at"]) - datetime.fromisoformat(old["captured_at"]) > timedelta(minutes=KEEP_MIN):
        return None
    if have(now) / len(now) >= 0.5 * have(was) / len(was):
        return None
    return f"TWS sent the price behind only {have(now)} of {len(now)} options: the reading before it is kept"


def _ib(st):
    if not st.tws or not st.tws.status.connected or st.tws.ib is None:
        return None
    return st.tws.ib


async def check_now() -> dict:
    """Run one cycle. 503 when TWS isn't connected."""
    st = state.get()
    ib = _ib(st)
    if ib is None:
        raise HTTPException(503, (st.tws.status.last_error if st.tws else None) or "TWS is not connected")
    async with _busy:
        try:
            res = await answer(service.run_cycle(ib, st.settings, metrics.IvCache(st.con, st.lock)), "the whole read", LIMIT_S)
        except Exception as exc:
            st.fresh.failed("ibkr_risk", str(exc))
            raise HTTPException(502, f"IBKR risk collection failed: {exc}") from exc
    if why := _thin(st.extras.get("risk"), res):
        log.warning("risk reading not used: %s", why)
        for source in ("ibkr_risk", "risk_marks"):
            st.fresh.failed(source, why)
        raise Thin(502, why)
    st.extras["risk"] = res
    from trading_hub import snapshot
    snapshot.bump_input(st, "risk")
    st.fresh.ok("ibkr_risk")
    try:  # C3 views: ONE's trades priced with these marks
        # reads the ONE report and index history: off the event loop, so the page keeps answering meanwhile
        data = await asyncio.to_thread(feed.feed, st, res, clock.now_et())
        if data is None:
            st.fresh.failed("risk_marks", "no ONE report found: trades can't be grouped")
    except Exception as exc:
        data = None
        log.exception("risk inputs feed failed")
        st.fresh.failed("risk_marks", f"{type(exc).__name__}: {exc}")
    if data:
        try:  # daily mark of each open trade, for the Review journal's MFE/MAE and give-back (LIFECYCLE.md)
            await asyncio.to_thread(journal.snapshot_open, review_store.from_state(st), data.get("trades"), clock.now_et())
        except Exception:
            log.exception("daily trade marks not saved")
        try:  # the same trades leg by leg: what "since the last close" is split from
            await asyncio.to_thread(marks.save, review_store.from_state(st), data.get("trades"), clock.now_et())
        except Exception:
            log.exception("daily leg prices not saved")
        try:  # how high and how low each trade has been today
            await asyncio.to_thread(extremes.save, review_store.from_state(st), data.get("trades"), clock.now_et())
        except Exception:
            log.exception("the day's best and worst not saved")
    return service.public(res)


async def loop() -> None:
    """Refresh every CYCLE_S while TWS is connected and the US session is open."""
    while True:
        wait = CYCLE_S
        try:
            if _ib(state.get()) is not None and clock.session_phase() in ("open", "last_hour"):
                await check_now()
        except Thin:
            wait = AGAIN_S
        except HTTPException:
            pass
        except Exception:
            log.exception("risk cycle failed")
        await nap(wait)


@router.get("")
def get_risk() -> dict:
    """The last cycle's result. Missing until the first cycle runs; never an empty book."""
    st = state.get()
    return {"status": "ok" if st.extras.get("risk") else "missing",
            "freshness": {s["source"]: s for s in st.fresh.all() if s["source"] in ("ibkr_risk", "tws")},
            "result": service.public(st.extras.get("risk"))}


@router.post("/check", dependencies=[Depends(security.require_token)])
async def post_check() -> dict:
    """Refresh risk data now (POST with token)."""
    return {"status": "ok", "result": await check_now()}
