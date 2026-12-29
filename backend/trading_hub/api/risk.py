"""Risk & P&L tab API, risk book part (C2). Read-only: nothing here talks to an order path."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException

from trading_hub import kept_readings, state
from trading_hub.core import clock, security
from trading_hub.core.tws import answer, nap
from trading_hub.review import journal
from trading_hub.review import store as review_store
from trading_hub.risk import feed, inputs, live_book, metrics, service
from trading_hub.story import extremes, marks

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/risk", tags=["risk"])
CYCLE_S = 300  # TM collected Greeks every 5 minutes (they need market-data lines)
LIMIT_S = 300  # one whole read (25 s as a rule, 158 s once after a restart): past this it has failed (BUG-115)
KEEP_MIN = 15     # a reading with most prices missing doesn't replace one younger than this
AGAIN_S = 60      # and is tried again this soon
_busy = asyncio.Lock()
_building = asyncio.Lock()      # one book at a time: an older one must never land on a newer


class Thin(HTTPException):
    """A reading TWS sent most underlying prices of missing."""


def _priced(res: dict | None) -> tuple[int, int]:
    """(options whose underlying has a price, all of them) of one reading."""
    rows = ((res or {}).get("_feed") or {}).get("marks") or []
    return sum(1 for m in rows if m["spot"] is not None), len(rows)


def _few(res: dict) -> str | None:
    """Why a reading counts as failed though it is the one shown, or None: the first after a start, or nothing better came for a quarter of an hour (BUG-190)."""
    have, n = _priced(res)
    return f"TWS sent the price behind only {have} of {n} options" if n and have < 0.5 * n else None


def _bare(res: dict) -> bool:
    """Most options came without a price of their own: the same half as `inputs.sparse`, asked of the reading itself, so it also counts with no ONE report."""
    marks = ((res or {}).get("_feed") or {}).get("marks") or []
    return sum(m.get("mid") is None for m in marks) * 2 > len(marks)


def _best(old: dict | None, new: dict) -> dict:
    """{share, at} of the fullest reading in use over the last KEEP_MIN minutes: what the next one is held against. Against the last one alone, a feed that
    dies bit by bit (30 prices, 16, 8, 4) passed every time (BUG-190)."""
    have, n = _priced(new)
    mine, was = {"share": have / n if n else 0.0, "at": new["captured_at"]}, (old or {}).get("_best")
    return was if was and was["share"] > mine["share"] and not _past(was["at"], new) else mine


def _past(at: str, new: dict) -> bool:
    return datetime.fromisoformat(new["captured_at"]) - datetime.fromisoformat(at) > timedelta(minutes=KEEP_MIN)


def _thin(old: dict | None, new: dict) -> str | None:
    """Why this reading must not replace the last one, or None (BUG-169). TWS lost its link to IBKR in the middle of one on 28 Dec 2026: a price came
    for 1 of 29 trades, and for five minutes every page and the phone showed that one as the whole book."""
    have, n = _priced(new)
    was, all_ = _priced(old)
    if not all_ or not n:
        return None
    best = [b for b in (old.get("_best"), {"share": was / all_, "at": old["captured_at"]}) if b and not _past(b["at"], new)]
    if not best or have / n >= 0.5 * max(b["share"] for b in best):
        return None
    return f"TWS sent the price behind only {have} of {n} options: the reading before it is kept"


def _ib(st):
    if not st.tws or not st.tws.status.connected or st.tws.ib is None:
        return None
    return st.tws.ib


def _options(rows: list[dict] | None) -> dict[tuple, float]:
    return {live_book.contract(r["account"], r["tradingClass"], r["right"], r["strike"], r["expiry"]): float(r["qty"])
            for r in rows or [] if r.get("right") in ("C", "P") and r.get("expiry") and abs(float(r["qty"])) > 1e-9}


_seen: dict[tuple, float] | None = None      # the holdings that last ended a pause early: once is enough, also when the book can't take one of them in


def moved(st) -> bool:
    """He bought or sold an option since the last reading of the book: the positions read sees it within half a minute, the book only every five
    minutes, and until then it judged room and exits on trades he no longer has (C28)."""
    pos, risk = st.extras.get("positions") or {}, st.extras.get("risk") or {}
    marks = (risk.get("_feed") or {}).get("marks")
    try:
        if marks is None or not pos.get("legs") or datetime.fromisoformat(pos["captured_at"]) <= datetime.fromisoformat(risk["captured_at"]):
            return False
        return _options(pos["legs"]) != _options(marks)
    except (KeyError, TypeError, ValueError):
        return False


_with: frozenset | None = None      # the fills the book was last built with; None while it is being built


async def _fills(st, res: dict) -> None:
    """The fills behind a contract that changed since the ONE report: read again when the last positions read is older than this one."""
    global _with
    from trading_hub.api import positions
    pos, _with = st.extras.get("positions") or {}, None      # the book is built right after this: nothing to tell it until then
    try:
        if not pos or datetime.fromisoformat(pos["captured_at"]) >= datetime.fromisoformat(res["captured_at"]) or _options(pos.get("legs")) == _options(res["_feed"]["marks"]):
            return
        await positions.check_now()
    except Exception as exc:  # noqa: BLE001  the last fills stand
        log.warning("fills not read again: %s", exc)


def _deals(st) -> frozenset:
    return frozenset(Counter((f.get("account"), f.get("tradingClass"), f.get("expiry"), f.get("strike"), f.get("right"), f.get("side"), f.get("shares"), f.get("price"), f.get("commission"), str(f.get("time")))
                             for f in feed.fills_of(st) if f.get("right") in ("C", "P")).items())       # counted: one order can fill twice alike in one second


def late_fills(st) -> bool:
    """The book has the right holdings but was built before TWS had sent the fills behind them (or a fill's commission): without them a trade he
    opened stands as one ONE never had, with no cost (BUG-180)."""
    pos, res = st.extras.get("positions") or {}, st.extras.get("risk") or {}
    marks = (res.get("_feed") or {}).get("marks")
    return _with is not None and bool(marks) and _options(pos.get("legs")) == _options(marks) and _deals(st) != _with


async def _book(st, res: dict, at: datetime) -> dict | None:
    """ONE's trades priced with these marks. It reads the ONE report and index history: off the event loop, so the page keeps answering meanwhile."""
    global _with
    async with _building:
        _with = _deals(st)
        return await asyncio.to_thread(feed.feed, st, res, at)


async def freshen(st, live) -> bool:
    """Between two whole reads: the book again on what the live prices have read since (C30), about once a minute, so plans, limits, alerts and the
    phone work from it too. The decision snapshot keeps its own pace: it is built again at the next whole read. False: nothing to renew."""
    from trading_hub.live import book
    res, data = st.extras.get("risk") or {}, st.extras.get("risk_inputs")
    old = (res.get("_feed") or {}).get("marks")
    if not old or not data or data.get("demo") or _busy.locked() or _building.locked() or _few(res) or res.get("_kept"):
        return False
    if _options((st.extras.get("positions") or {}).get("legs")) != _options(old):
        return False        # he traded: the whole read comes first
    marks, at = book.marks(data, old, live, datetime.now(UTC))
    if all(a is b for a, b in zip(marks, old)):
        return False
    # its time is that of the oldest price in it
    got = await _book(st, {**res, "_feed": {**res["_feed"], "marks": marks}}, clock.now_et(at or datetime.fromisoformat(res["captured_at"])))
    if st.extras.get("risk") is not res:        # a whole read ended meanwhile, and its book waited for this one
        return False
    if got and not inputs.sparse(got):
        st.fresh.ok("risk_marks", got.get("source"), now=clock.now_et(datetime.fromisoformat(got["as_of"])))
    return bool(got)


async def retell(st) -> bool:
    """A new ONE report, or fills that came late: the book again from it and the last IBKR reading, whose time it keeps. After the close there is no other reading until
    the next session, and Limits and the after-close list would stay on the old report (C28). False when it failed: the book stands as it was."""
    res = st.extras.get("risk")
    if not (res or {}).get("_feed"):
        return True      # nothing read yet: the first reading takes it in
    at = clock.now_et(datetime.fromisoformat(res["captured_at"]))
    try:
        data = await _book(st, res, at)
        if data and (few := _few(res)):         # building it said ok
            st.fresh.failed("risk_marks", few)
        elif data and not inputs.sparse(data):
            st.fresh.ok("risk_marks", data.get("source"), now=at)
    except Exception:  # noqa: BLE001  the book as it was stands
        log.exception("the book was not built again")
        return False
    from trading_hub import snapshot
    snapshot.bump_input(st, "risk")
    return True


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
    res["_best"], few = _best(st.extras.get("risk"), res), _few(res)
    st.extras["risk"] = res
    from trading_hub import snapshot
    snapshot.bump_input(st, "risk")
    if few:         # shown, because there is nothing better, but never as fresh
        log.warning("risk reading is thin: %s", few)
        st.fresh.failed("ibkr_risk", few)
    else:
        st.fresh.ok("ibkr_risk")
        if not _bare(res):
            await kept_readings.keep(st, "risk", res)       # a thin one never takes the place of the last good one
    await _fills(st, res)
    try:  # C3 views: ONE's trades priced with these marks
        data = await _book(st, res, clock.now_et())
        if data is None:
            st.fresh.failed("risk_marks", "no ONE report found: trades can't be grouped")
        elif few:
            st.fresh.failed("risk_marks", few)
    except Exception as exc:
        data = None
        log.exception("risk inputs feed failed")
        st.fresh.failed("risk_marks", f"{type(exc).__name__}: {exc}")
    if data:
        # one he opened since the report has no ONE trade to save under yet, and a guess between two trades is no history of either
        kept = [t for t in data.get("trades") or [] if not t.get("new") and not t.get("shared")]
        try:  # daily mark of each open trade, for the Review journal's MFE/MAE and give-back (LIFECYCLE.md)
            await asyncio.to_thread(journal.snapshot_open, review_store.from_state(st), kept, clock.now_et())
        except Exception:
            log.exception("daily trade marks not saved")
        try:  # the same trades leg by leg: what "since the last close" is split from
            await asyncio.to_thread(marks.save, review_store.from_state(st), kept, clock.now_et())
        except Exception:
            log.exception("daily leg prices not saved")
        try:  # how high and how low each trade has been today
            await asyncio.to_thread(extremes.save, review_store.from_state(st), kept, clock.now_et())
        except Exception:
            log.exception("the day's best and worst not saved")
    return service.public(res)


def _early(st) -> bool:
    return moved(st) and _options(st.extras["positions"]["legs"]) != _seen


def _wake():
    """Ends the pause early once he has traded, but not before AGAIN_S: an order that fills in parts is read once, not at every part."""
    start = time.monotonic()
    return lambda: time.monotonic() - start >= AGAIN_S and _early(state.get())


async def loop() -> None:
    """Refresh every CYCLE_S while TWS is connected and the US session is open, and soon after he traded."""
    global _seen
    while True:
        wait = CYCLE_S
        try:
            if _ib(state.get()) is not None and (clock.session_phase() in ("open", "last_hour") or _early(state.get())):
                holds = _options(((state.get().extras.get("positions") or {}).get("legs")))
                await check_now()
                _seen = holds       # only once it was read: a read that failed is tried again in a minute, not in five (BUG-179)
                if _few(state.get().extras.get("risk") or {}):
                    wait = AGAIN_S
        except Thin:
            wait = AGAIN_S
        except HTTPException:
            pass
        except Exception:
            log.exception("risk cycle failed")
        await nap(wait, wake=_wake())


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
