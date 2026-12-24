"""Ideas worked out ahead for the phone (24 Dec 2026): the phone can't read a chain, so the hub does it for the stock trades that need a
decision, once an hour in the session, and keeps the answer with its own time.

The same ideas and the same figures as Modeler > Ideas for a trade (`modeler/repairs.py`); nothing here is new advice. Read-only.
It never runs in the last hour: TWS then belongs to what he is reading himself. The last round starts just before it.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends

from trading_hub import state
from trading_hub.api import manage as MG  # noqa: N812
from trading_hub.api import modeler as MD  # noqa: N812
from trading_hub.core import calendar, clock, security
from trading_hub.modeler import repairs as R  # noqa: N812
from trading_hub.risk.graph import thin
from trading_hub.stocks import service as SV  # noqa: N812

router = APIRouter(prefix="/api/ahead", tags=["modeler"])
log = logging.getLogger(__name__)
SETTLE, LAST = timedelta(minutes=20), timedelta(minutes=60)     # quotes need a while after the open; the last hour is his
EVERY, FINAL, GAP = timedelta(minutes=55), timedelta(minutes=12), timedelta(minutes=15)
MOST, POINTS, NEEDS_RANK = 8, 41, 1        # trades a round; points of a curve; manage.DO: 0 close, 1 roll
WAITING = "worked out once an hour in the US session, for stock trades that need a decision"


def due(now: datetime, last: datetime | None) -> bool:
    """Work them out now? Hourly from 20 minutes after the open, and once more just before the last hour."""
    day = clock.us_date(now)
    start, end = calendar.session_open(day), calendar.session_close(day)
    if not start or not end or not start + SETTLE <= now <= end - LAST:
        return False
    if last is None or now - last >= EVERY:
        return True
    return now >= end - LAST - FINAL and now - last >= GAP


def wanted(rows: list[dict], flags: set[str]) -> list[dict]:
    """The stock trades whose own rules say close or roll, and the ones he flagged on the phone (by trade or by ticker), most urgent first."""
    return [r for r in rows if r["kind"] in R.NEEDS and (r["do"]["rank"] <= NEEDS_RANK or str(r["id"]) in flags or str(r["underlying"]) in flags)]


def _sig(t: dict) -> list:
    return [str(t.get("account")), str(t.get("underlying"))] + sorted([str(x.get("root") or ""), x["expiry"], float(x["strike"]), x["right"], float(x["qty"])] for x in t.get("legs") or [])


def _keep(fig: dict) -> list[int]:
    """The points of a curve worth sending: the opening view, a few beyond it, and every strike, the same ones for the trade and each idea."""
    g = [fig["base"]["graph"], *(s["combined"]["graph"] for s in fig["scenarios"] if s.get("combined"))]
    return thin(g[0]["levels"], g[0]["view"], {x["strike"] for one_ in g for x in one_["trade"]["legs"]}, POINTS)


def _facts(f: dict) -> dict:
    return {k: f.get(k) for k in ("max_gain", "max_loss", "breakevens", "end", "pop", "estimated")}


async def one(st, book: dict, t: dict, now: datetime) -> dict:
    """One trade's ideas, each with the trade as it would be after it, beside the trade as it is."""
    chain, ideas, why = await MD.repairs_of(st, book, t, now)
    out = {"id": str(t["id"]), "at": now.isoformat(timespec="seconds"), "legs": _sig(t), "why": why, "ideas": []}
    if not ideas:
        return out
    sc = [{"id": i["key"], "name": i["name"], "shape": None, "lots": 1, "legs": i["legs"]} for i in ideas]
    fig = await asyncio.to_thread(MD._figures, st, book, chain, t, sc, {}, now)
    base = fig["base"]
    if not base or base["status"] != "ok":
        return {**out, "why": f"the trade itself has no price: {(base or {}).get('why')}"}
    at = _keep(fig)
    cut = lambda ys: [ys[i] for i in at]  # noqa: E731
    by = {s["id"]: s for s in fig["scenarios"]}
    for i in ideas:
        c = by[i["key"]].get("combined")
        out["ideas"].append({**i, "after": {**_facts(c["figures"]), "ys": cut(c["graph"]["expiry"])} if c else None, "why": None if c else by[i["key"]].get("why")})
    return {**out, "spot": chain["spot"], "source": chain["source"], "levels": cut(base["graph"]["levels"]), "view": base["graph"]["view"], "now": {**_facts(base["figures"]), "ys": cut(base["graph"]["expiry"])}}


def _flags() -> set[str]:
    from trading_hub.phone import service as phone
    try:
        return {str(n["ref"]) for n in phone.inbox(200, open_only=True) if n["kind"] == "flag" and n["ref"]}
    except Exception:  # noqa: BLE001 - the trades that need a decision are still worked out
        log.warning("ahead: the phone's flags could not be read", exc_info=True)
        return set()


async def run(st) -> dict:
    """One round. A trade that fails says why and never stops the others."""
    book = MG._data(st)
    if not book:
        return {"status": "missing", "why": "no option prices yet: connect TWS and refresh"}
    day = clock.us_date(clock.now_et())
    end = calendar.session_close(day)
    if not book.get("demo") and end and end - LAST < clock.now_et() < end:
        return {**view(st), "why": "not in the last hour: TWS is yours then"}
    now, rows = MG._now(book), await asyncio.to_thread(MG.rows_of, st, book)
    pick, out = wanted(rows, _flags()), {}
    for n, r in enumerate(pick):
        tid = str(r["id"])
        if n >= MOST:
            out[tid] = {"id": tid, "at": now.isoformat(timespec="seconds"), "ideas": [], "why": f"only the {MOST} most urgent trades are worked out ahead: open it in the Modeler"}
            continue
        t = MG._find(book, tid)
        try:
            out[tid] = await one(st, book, t, clock.now_et() if not book.get("demo") else now)
        except Exception as exc:  # noqa: BLE001
            log.warning("ahead: %s", tid, exc_info=True)
            out[tid] = {"id": tid, "at": now.isoformat(timespec="seconds"), "legs": _sig(t), "ideas": [], "why": f"its options could not be read: {getattr(exc, 'detail', None) or type(exc).__name__}"[:160]}
    st.extras["ahead"] = {"at": now, "trades": out, "demo": bool(book.get("demo"))}
    return view(st)


def view(st) -> dict:
    """What the last round found, less any trade that has changed or gone since."""
    kept = st.extras.get("ahead")
    if not kept:
        return {"status": "missing", "why": WAITING, "trades": {}}
    book = MG._data(st) or {}
    if kept["demo"] != bool(book.get("demo")):
        return {"status": "missing", "why": WAITING, "trades": {}}
    legs = {str(t["id"]): _sig(t) for t in book.get("trades") or []}
    same = {k: v for k, v in kept["trades"].items() if k in legs and v.get("legs") in (None, legs[k])}      # an empty book has no trade to repair
    return {"status": "ok", "as_of": kept["at"].isoformat(timespec="seconds"), "demo": kept["demo"], "trades": same}


@router.get("")
def get_ahead() -> dict:
    """The ideas worked out ahead, with their times. Reads nothing from TWS."""
    return SV.jsonable(view(state.get()))


@router.post("/run", dependencies=[Depends(security.require_token)])
async def post_run() -> dict:
    """Work them out now."""
    return SV.jsonable(await run(state.get()))


async def loop() -> None:
    from trading_hub.phone import service as phone
    from trading_hub.stocks import data as D  # noqa: N812
    while True:
        await asyncio.sleep(60)
        try:
            st = state.get()
            last, book = (st.extras.get("ahead") or {}).get("at"), MG._data(st) or {}
            if not phone.cfg()["enabled"] or not book or book.get("demo") or not due(clock.now_et(), last) or D.reader_from_state(st, asyncio.get_running_loop()) is None:
                continue
            await run(st)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the loop must keep going
            log.exception("ahead: round failed")
