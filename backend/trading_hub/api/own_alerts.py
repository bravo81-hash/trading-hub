"""His own alerts (24 Dec 2026, N17): "if SPX is below 6,500 for 2 minutes, tell me", with the change he planned ready to open.

Read-only towards TWS: an alert tells him, it never sends or stages an order. Saving changes only the hub's own database."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import state
from trading_hub.api import modeler as MD  # noqa: N812
from trading_hub.core import clock, security
from trading_hub.own_alerts import rules, service
from trading_hub.phone import alerts as PA  # noqa: N812
from trading_hub.risk import plans
from trading_hub.risk import model as M  # noqa: N812
from trading_hub.stocks import service as SV  # noqa: N812

router = APIRouter(prefix="/api/own-alerts", tags=["alerts"])
MOST_ON = 60


@router.get("")
def get_all() -> dict:
    """Every alert with where each condition stands now, the ones that came true first."""
    return SV.jsonable(service.view(state.get()))


@router.get("/values")
def get_values(ticker: str, base: str | None = None) -> dict:
    """What an alert on this ticker or trade could follow, with today's figures: for the form."""
    st = state.get()
    data, sym = service._book(st), MD._ticker(ticker)
    now, t = service.book_now(data), _trade(data, base)
    if t and MD._ticker(t["underlying"]) != sym:
        raise HTTPException(422, "that trade is on another ticker")
    a = {"symbol": sym, "trade_key": plans.trade_key(t) if t else None}
    vals = service.values(st, a, data, now, live=False)
    kept = ((st.extras.get("stocks") or {}).get("models") or {}).get(sym) or {}
    held = next((x for x in (data or {}).get("trades") or [] if MD.C.norm(x.get("underlying")) == sym and M.ok(x.get("spot"))), None)
    if vals["price"]["v"] is None:      # the Modeler has just read it, or another trade on the same name has
        vals["price"] = {"v": kept["spot"], "at": kept["fetched_at"]} if kept.get("spot") else {"v": held["spot"], "at": data.get("as_of")} if held else vals["price"]
    legs = [{"expiry": x["expiry"], "strike": x["strike"], "right": x["right"], "qty": x["qty"], "delta": vals.get(rules.key_of({"kind": "leg", "leg": x}), {}).get("v")} for x in t["legs"]] if t else []
    return SV.jsonable({"status": "ok", "symbol": sym, "values": {k: vals.get(k) for k in ("price", "pnl", "delta", "dte")}, "legs": legs, "marks": service.marks(t, now) if t and M.ok(t.get("spot")) else [],
                        "iv": service._iv(t) if t else kept.get("iv"), "last": min(x["expiry"] for x in t["legs"]) if t else None, "today": clock.us_date(now).isoformat(), "demo": bool((data or {}).get("demo"))})


def _trade(data: dict | None, base) -> dict | None:
    if not base:
        return None
    from trading_hub.api import manage as MG  # noqa: N812
    t = MG._find(data, str(base))
    if not t.get("legs"):
        raise HTTPException(409, "this trade has no legs left")
    return t


def _plan(raw, t: dict | None) -> dict | None:
    """The change he modeled, kept with the legs the trade had then."""
    if not raw or not raw.get("legs"):
        return None
    lots = raw.get("lots")
    if isinstance(lots, bool) or not isinstance(lots, int) or not 1 <= lots <= 500:
        raise HTTPException(422, "lots is a whole number from 1")
    return {"name": str(raw.get("name") or "Adjustment")[:80], "shape": str(raw["shape"])[:60] if raw.get("shape") else None, "lots": lots, "legs": MD._legs(raw["legs"]), "base": service.legs_of(t) if t else None}


@router.post("", dependencies=[Depends(security.require_token)])
def post_save(body: dict = Body(...)) -> dict:
    """A new alert, or a changed one with its `id`: {ticker, base, clauses, hold, any_time, note, plan}. It watches from now."""
    st = state.get()
    data, s = service._book(st), service.store_of(st)
    demo, aid, old = bool((data or {}).get("demo")), body.get("id"), None
    if aid is not None and ((old := s.get(aid) if isinstance(aid, int) else None) is None or old["demo"] != demo):
        raise HTTPException(404, "this alert is gone")
    t = _trade(data, body.get("base"))
    try:
        clauses = rules.clean(body.get("clauses"), t is not None)
    except rules.BadAlert as exc:
        raise HTTPException(422, str(exc)) from exc
    held = {rules.key_of({"kind": "leg", "leg": x}) for x in (t or {}).get("legs") or []}
    if any(c["kind"] == "leg" and rules.key_of(c) not in held for c in clauses):
        raise HTTPException(422, "that option is not in this trade")
    hold = body.get("hold", 2)
    if isinstance(hold, bool) or not isinstance(hold, int) or not 0 <= hold <= rules.HOLD_MOST:
        raise HTTPException(422, f"minutes run from 0 to {rules.HOLD_MOST}")
    if old is None and len(s.all(demo, "on")) >= MOST_ON:
        raise HTTPException(409, f"{MOST_ON} alerts are on already: take one away first")
    if aid is not None:
        PA.own_drop(aid)
    aid = s.save({"demo": demo, "symbol": MD._ticker(t["underlying"] if t else body.get("ticker")), "account": t.get("account") if t else None, "trade_key": plans.trade_key(t) if t else None,
                  "trade_name": str(t.get("name") or "")[:120] or None if t else None, "clauses": clauses, "hold": hold, "any_time": body.get("any_time") is True,
                  "note": str(body.get("note") or "").strip()[:300] or None, "plan": _plan(body.get("plan"), t)}, aid)
    return {**get_all(), "saved": aid}


@router.post("/{aid}/set", dependencies=[Depends(security.require_token)])
def post_set(aid: int, body: dict = Body(...)) -> dict:
    """{status}: on (watch it, or watch it again), off (pause) or done (put away)."""
    try:
        ok = service.store_of(state.get()).set(aid, str(body.get("status")))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not ok:
        raise HTTPException(404, "this alert is gone")
    PA.own_drop(aid)
    return get_all()


@router.post("/{aid}/delete", dependencies=[Depends(security.require_token)])
def post_delete(aid: int) -> dict:
    if not service.store_of(state.get()).delete(aid):
        raise HTTPException(404, "this alert is gone")
    PA.own_drop(aid)
    return get_all()
