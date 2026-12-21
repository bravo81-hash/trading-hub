"""Stage routes (J1, hub side). Tickets only: the staging process (client 77) places them, never this server."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import state, tickets
from trading_hub.core import security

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


@router.post("/tickets", dependencies=[Depends(security.require_token)])
def post_ticket(body: dict = Body(...)) -> dict:
    """Index's "Send to Stage": {source: index, symbol, account, name, strategy, quantity, combos: [{name, legs, limit}]}."""
    st = state.get()
    return _run(tickets.create, st.settings, body, positions=st.extras.get("positions"))


@router.post("/tickets/{tid}/confirm", dependencies=[Depends(security.require_token)])
def post_confirm(tid: int, body: dict = Body(...)) -> dict:
    st = state.get()
    _run(tickets.require_process, st.settings)
    return _run(tickets.confirm, st.settings, tid, str(body.get("symbol") or ""), body.get("ticked") is True,
                positions=st.extras.get("positions"))


@router.post("/tickets/{tid}/retry", dependencies=[Depends(security.require_token)])
def post_retry(tid: int) -> dict:
    """The combos of a failed ticket that never reached TWS, as a new ticket to confirm."""
    st = state.get()
    return _run(tickets.retry, st.settings, tid, positions=st.extras.get("positions"))


@router.post("/tickets/{tid}/cancel", dependencies=[Depends(security.require_token)])
def post_cancel(tid: int) -> dict:
    return _run(tickets.cancel, tid)
