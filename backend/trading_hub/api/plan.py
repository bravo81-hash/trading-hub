"""Trade plans (24 Dec 2026): the plan of a trade before it is sent, and of every open one with what to do today and next.

Read-only towards TWS. Saving changes only his own target, stop, date and note in the hub's database.
"""
from __future__ import annotations

import json
import threading

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import state
from trading_hub.api import manage as MG  # noqa: N812
from trading_hub.core import calendar, clock, respcache, security
from trading_hub.risk import plans
from trading_hub.stocks import service as SV  # noqa: N812
from trading_hub.tradeplan import service, store

router = APIRouter(prefix="/api/plan", tags=["plan"])
SLIM = ("id", "kind", "title", "do", "hard", "usd", "price", "date", "start", "ratio", "state", "now", "near", "event", "basis")


@router.get("")
def get_all() -> dict:
    """Every open trade on one calendar: what to do today, the next date, and where its P&L stands between its stop and its target."""
    st = state.get()
    data = MG._data(st)
    if not data:
        return {"status": "missing", "why": "no option prices yet: connect TWS and refresh", "trades": []}
    reads, by, out = service._Reads(st, data), {str(t.get("id")): t for t in data["trades"]}, []
    for r in MG.rows_of(st, data):
        try:
            p = service.of_trade(reads, by[str(r["id"])], False)
        except (KeyError, TypeError, ValueError) as exc:     # one odd trade must not hide the others
            out.append({**r, "plan": None, "why_no_plan": f"its plan can't be worked out: {exc}"[:160]})
            continue
        out.append({**r, "plan": {"basis": p["basis"], "name": p["name"], "marks": p["marks"], "next": p["next"], "entered": p["entered"], "first": p["first"], "last": p["last"], "saved": p["saved"] is not None,
                                  "max_loss": p["max_loss"], "rules": [{k: x.get(k) for k in SLIM} for x in [*p["exits"], *p["manage"]]]}})
    today = clock.us_date(reads.now)
    return SV.jsonable({"status": "ok", "today": today.isoformat(), "days": [d.isoformat() for d in calendar.trading_days(today, calendar.add_trading_days(today, 45))], "macro": reads.macro, "trades": out,
                        "as_of": data.get("as_of"), "demo": bool(data.get("demo"))})


@router.post("/draft", dependencies=[Depends(security.require_token)])
def post_draft(body: dict = Body(...)) -> dict:
    """The plan of a trade before it is sent. The body Send to Stage uses, with `own`: {target_usd, stop_usd, time_dte}. Saves nothing."""
    try:
        return SV.jsonable({"status": "ok", "plan": service.draft(state.get(), body, store.clean(body.get("own")))})
    except store.BadValue as exc:
        raise HTTPException(422, str(exc)) from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, f"no plan for these legs: {exc}"[:200]) from exc


@router.get("/ticket/{tid}")
def get_ticket(tid: int) -> dict:
    """The plan a ticket was sent with."""
    st = state.get()
    row = store.Store(st.con, st.lock).of_ticket(tid)
    if row is None:
        raise HTTPException(404, "no plan was saved with this ticket")
    return SV.jsonable({"status": "ok", "plan": row["plan"], "own": row["own"], "why": row["why"], "created": row["created"]})


def _one(st, tid: str) -> dict:
    data = MG._data(st)
    t = MG._find(data, tid)
    rows = MG.rows_of(st, data, tid)
    if not rows:
        raise HTTPException(409, "this trade has no legs left to plan")
    return SV.jsonable({"status": "ok", "trade": rows[0], "plan": service.of_trade(service._Reads(st, data), t, True), "demo": bool(data.get("demo")), "as_of": data.get("as_of")})


_ODDS = threading.Lock()


@router.get("/odds")
def get_odds() -> dict:
    """How each open trade is likely to end, target or stop first, beside every one of them. A simulation, kept until the prices change."""
    st = state.get()
    data = MG._data(st)
    if not data:
        return {"status": "missing", "why": "no option prices yet: connect TWS and refresh", "trades": {}}
    reads = service._Reads(st, data)
    stamp = (data.get("as_of"), clock.us_date(reads.now), calendar.is_rth(reads.now), [(t.get("id"), t.get("spot")) for t in data["trades"]], len(data["trades"]), json.dumps([reads.cards, [reads.saved.of_trade(plans.trade_key(t)) for t in data["trades"]]], sort_keys=True, default=str))
    with _ODDS:                                     # pages asking together wait for the one simulation
        kept = st.extras.get("plan_odds")
        if not kept or kept[0] != stamp:
            kept = st.extras["plan_odds"] = (stamp, {str(t["id"]): _odds(reads, t) for t in data["trades"] if t.get("legs")})
    return SV.jsonable({"status": "ok", "as_of": data.get("as_of"), "demo": bool(data.get("demo")), "trades": kept[1]})


def _odds(reads, t: dict) -> dict:
    """{odds, why, target, stop}: `why` says what stands instead of the odds."""
    try:
        p = service.of_trade(reads, t, True)
    except (KeyError, TypeError, ValueError) as exc:
        return {"odds": None, "why": f"its plan can't be worked out: {exc}"[:160]}
    rules = {x["id"]: x for x in p["exits"]}
    line = lambda k: {"usd": (rules.get(k) or {}).get("usd"), "at": (rules.get(k) or {}).get("at")}  # noqa: E731
    fired = next((x["title"] for x in p["exits"] if x["state"] == "fired"), None)
    why = None if p["odds"] else f"{fired}: already reached, so act on it" if fired else p.get("why_no_prices") or "not enough prices to simulate it"
    return {"odds": p["odds"], "why": why, "fired": fired, "target": line("target"), "stop": line("stop")}


@router.get("/{tid}")
def get_one(tid: str) -> dict:
    """One open trade's whole plan, each rule with where it stands now."""
    return _one(state.get(), tid)


@router.post("/{tid}", dependencies=[Depends(security.require_token)])
def post_one(tid: str, body: dict = Body(...)) -> dict:
    """Keep his own numbers and note for an open trade: {own: {target_usd, stop_usd, time_dte}, why}. A value left out goes back to the hub's."""
    st = state.get()
    data = MG._data(st)
    t = MG._find(data, tid)
    if data.get("demo"):
        raise HTTPException(409, "this is the demo book: nothing is saved")
    try:
        own = store.clean(body.get("own"))
    except store.BadValue as exc:
        raise HTTPException(422, str(exc)) from exc
    s, key, why = store.Store(st.con, st.lock), plans.trade_key(t), body.get("why") if isinstance(body.get("why"), str) else None
    if store.is_index(t):
        vals = store.to_card(own, t.get("margin"))
        if (own.get("target_usd") or own.get("stop_usd")) and "target_pct" not in vals and "stop_pct" not in vals:
            raise HTTPException(422, "ONE has no margin for this trade, so a dollar target or stop can't be set: set percentages on Exit plans")
        res = plans.PlanStore(st.con, st.lock).save(key, {k: vals.get(k) for k in ("target_pct", "stop_pct", "time_dte")})
        if res.get("error"):
            raise HTTPException(422, res["error"])
    if (row := s.of_trade(key)) is None:
        plan = service.of_trade(service._Reads(st, data), t, False)
        s.add(account=t["account"], symbol=t["underlying"], name=str(t.get("name") or key), strategy=t.get("strategy"), trade_key=key, plan=plan, legs=t["legs"], own=own, why=why)
    else:
        s.update(row["id"], own, why)
    store.attach(st, data)
    respcache.bump()
    st.extras.pop("manage_held", None)
    return _one(st, tid)

