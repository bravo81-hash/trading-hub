"""Stage routes (J1, hub side). Tickets only: the staging process (client 77) places them, never this server."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import snapshot, state, ticket_checks, ticket_prices, tickets
from trading_hub.core import security, smsf
from trading_hub.index import service as index_service
from trading_hub.risk import inputs
from trading_hub.stocks import cash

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


def _cash(st, body: dict) -> dict | None:
    """The cash behind a lone short put (stocks/cash.py), or None for any other ticket."""
    k = cash.lone_put(body)
    return None if k is None else cash.behind_put(inputs.current(st), str(body.get("account") or ""), k, tickets.lots_of(body))


def _no_cash(body: dict, c: dict | None) -> str | None:
    return c["text"] if c and c["level"] == "short" and smsf.is_smsf(str(body.get("account") or "")) else None


def _symbol_problem(body: dict) -> str | None:
    try:
        tickets.check_symbol(str(body.get("source") or ""), str(body.get("symbol") or "").strip().upper())
    except tickets.TicketError as e:
        return str(e)
    return None


@router.post("/check", dependencies=[Depends(security.require_token)])
def post_check(body: dict = Body(...)) -> dict:
    """What every Send to Stage button asks before it is pressed, with the same body and the same rules the ticket will meet:
    {block: why it can't go | null, warning, prices, cash: for a lone short put, lines: what was checked (ticket_checks),
    nav: the account's net liquidation in US$, to size the trade against}. Makes nothing."""
    st = state.get()
    prices, money, warning = ticket_prices.look_up(st, body), _cash(st, body), _warning(st, body)
    lines = ticket_checks.rows(st, body, prices, warning, money)
    block = _symbol_problem(body) or (None if body.get("closing") is True else tickets.price_problem(st.settings, prices)) or _no_cash(body, money)
    return {"block": block or ticket_checks.first_stop(lines), "warning": warning, "prices": prices, "cash": money, "lines": lines,
            "nav": _nav(st, str(body.get("account") or ""))}


def _nav(st, account: str) -> float | None:
    """This account's own NAV or nothing: `nav_min` falls back to the smallest of all accounts."""
    return index_service.nav_min(st, account) if account in ((st.extras.get("risk") or {}).get("per_account") or {}) else None


@router.post("/tickets", dependencies=[Depends(security.require_token)])
def post_ticket(body: dict = Body(...)) -> dict:
    """Send to Stage: {source: index | stocks, symbol, account, name, strategy, quantity, combos: [{name, legs, limit}]}.
    A trade the hub marks Stand aside still goes through, with the warning on its ticket (his choice, 22 Dec 2026). One
    without a fresh quote for every leg doesn't: the hub looks the legs up itself, whatever the request says."""
    st = state.get()
    if why := _no_cash(body, _cash(st, body)):
        raise HTTPException(422, why)
    return _run(tickets.create, st.settings, body, positions=st.extras.get("positions"), warning=_warning(st, body), prices=ticket_prices.look_up(st, body))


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
