"""Stage routes (J1, hub side). Tickets only: the staging process (client 77) places them, never this server."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import snapshot, state, tickets
from trading_hub.core import security
from trading_hub.stocks import desk_study

router = APIRouter(prefix="/api/stage", tags=["stage"])


def _run(fn, *a, **kw):
    st = state.get()
    with st.lock:
        try:
            return fn(st.con, *a, **kw)
        except tickets.TicketError as e:
            raise HTTPException(422, str(e)) from e
        except KeyError as e:
            raise HTTPException(404, "no such ticket") from e


@router.get("/status")
def get_status() -> dict:
    return _run(tickets.status, state.get().settings)


@router.get("/tickets")
def get_tickets() -> dict:
    _run(tickets.expire, state.get().settings)
    return {"tickets": _run(tickets.listing), **_run(tickets.status, state.get().settings)}


def _warning(st, t: dict) -> dict | None:
    """The shared verdict on a new trade, or None for a close. Read before the ticket lock is taken: it can build a snapshot."""
    if t.get("closing") is True:
        return None
    return snapshot.entry_warning(st, str(t.get("source") or ""), str(t.get("symbol") or "").strip().upper(), t.get("strategy"), t.get("account"))


@router.get("/warning")
def get_warning(source: str, symbol: str, strategy: str | None = None, account: str | None = None) -> dict:
    """What the screen shows beside Send to Stage: {warning: {level, text} | null}."""
    return {"warning": _warning(state.get(), {"source": source, "symbol": symbol, "strategy": strategy, "account": account})}


@router.post("/tickets", dependencies=[Depends(security.require_token)])
def post_ticket(body: dict = Body(...)) -> dict:
    """Send to Stage: {source: index | stocks, symbol, account, name, strategy, quantity, combos: [{name, legs, limit}]}.
    A trade the hub marks Stand aside still goes through, with the warning on its ticket (his choice, 22 Dec 2026)."""
    st = state.get()
    if body.get("source") == "stocks" and body.get("closing") is not True and body.get("strategy") in desk_study.STRATEGIES:
        for c in body.get("combos") or []:   # legs that cancel or sit the wrong way round are not the trade on the card
            why = desk_study.structure_problem(body["strategy"], c.get("legs") or [])
            if why:
                raise HTTPException(422, f"not staged: {why}")
    return _run(tickets.create, st.settings, body, positions=st.extras.get("positions"), warning=_warning(st, body))


@router.post("/tickets/{tid}/confirm", dependencies=[Depends(security.require_token)])
def post_confirm(tid: int, body: dict = Body(...)) -> dict:
    st = state.get()
    _run(tickets.require_process, st.settings)
    return _run(tickets.confirm, st.settings, tid, str(body.get("symbol") or ""), body.get("ticked") is True,
                positions=st.extras.get("positions"), warning=_warning(st, _run(tickets.get, tid)))


@router.post("/tickets/{tid}/retry", dependencies=[Depends(security.require_token)])
def post_retry(tid: int) -> dict:
    """The combos of a failed ticket that never reached TWS, as a new ticket to confirm."""
    st = state.get()
    return _run(tickets.retry, st.settings, tid, positions=st.extras.get("positions"), warning=_warning(st, _run(tickets.get, tid)))


@router.post("/tickets/{tid}/cancel", dependencies=[Depends(security.require_token)])
def post_cancel(tid: int) -> dict:
    return _run(tickets.cancel, tid)
