"""Workspace routes (18 Dec 2026): /api/workspaces/* plus the standalone Desk page at /desk.

GET routes only read what the hub already holds. Chain reads happen only on POST /index/scan (SPX/RUT, on demand)
and on a stock profile click (that one ticker). Staging goes through tickets.create, which enforces the leg clash and
SMSF rules on the server; tickets are staged transmit=False by the staging process only.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from trading_hub import state, tickets, workspaces as W
from trading_hub.core import security

router = APIRouter(tags=["workspaces"])
TOKEN = [Depends(security.require_token)]
DESK_FILE = Path(__file__).resolve().parents[1] / "static" / "desk.html"


@router.get("/api/workspaces/markets")
def markets(refresh: bool = False) -> dict:
    return W.markets_payload(state.get(), refresh)


@router.post("/api/workspaces/prewarm", dependencies=TOKEN)
async def prewarm() -> dict:
    """Fast non-TWS warm-up: market data (CBOE / Yahoo closes, breadth) and macro bars. Never touches TWS."""
    from trading_hub.system import update
    keys = ["market", "macro"]
    if update.status["running"]:
        return {"started": False, "detail": "an update is already running", "steps": keys}
    asyncio.get_running_loop().create_task(update.run("prewarm", only=keys, scope="prewarm"))
    W.invalidate()
    return {"started": True, "steps": keys, "tws": False}


@router.post("/api/workspaces/regime-override", dependencies=TOKEN)
def regime_override(body: dict = Body(...)) -> dict:
    try:
        ov = W.set_override(str(body.get("workspace") or "all"), body.get("value"))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return {"override": ov}


@router.get("/api/workspaces/index/manage")
def index_manage(account: str | None = None) -> dict:
    return W.index_manage(state.get(), account)


@router.get("/api/workspaces/index/new")
def index_new(account: str | None = None, sym: str | None = Query(None), scanned: bool = False) -> dict:
    return W.index_new(state.get(), account, sym, scanned)


@router.post("/api/workspaces/index/scan", dependencies=TOKEN)
async def index_scan(body: dict = Body(default={})) -> dict:
    sym = str(body.get("sym") or "SPX").upper()
    if sym not in W.SCAN_MODES:
        raise HTTPException(422, "sym must be SPX, RUT, or FLY")
    return await W.index_scan(state.get(), sym, body.get("account"), bool(body.get("override")))


@router.get("/api/workspaces/index/profile")
def index_profile(id: str, account: str | None = None) -> dict:
    return W.index_profile(state.get(), id, account)


@router.get("/api/workspaces/stocks/screen")
def stocks_screen(lists: str | None = None, account: str | None = None, limit: int = Query(40, ge=1, le=200)) -> dict:
    ls = [x.strip() for x in lists.split(",") if x.strip()] if lists else None
    return W.stocks_screen(state.get(), ls, account, limit)


@router.get("/api/workspaces/stocks/profile/{ticker}")
async def stocks_profile(ticker: str, strategy: str | None = None, account: str | None = None) -> dict:
    if not ticker.replace(".", "").replace("-", "").isalnum() or len(ticker) > 12:
        raise HTTPException(422, "bad ticker")
    loop = asyncio.get_running_loop()   # the TWS loop: the worker thread has none (get_event_loop() raised there)
    return await asyncio.to_thread(W.stock_profile, state.get(), ticker, strategy, account, "auto", loop)


@router.get("/api/workspaces/stocks/manage")
def stocks_manage(account: str | None = None) -> dict:
    return W.stocks_manage(state.get(), account)


@router.post("/api/workspaces/manage/refresh", dependencies=TOKEN)
async def manage_refresh(account: str | None = None) -> dict:
    """Manage Reload: fresh read-only positions + risk marks (no option chains), then drop the PositionsCache."""
    from trading_hub.api import positions as P
    from trading_hub.api import risk as R
    st = state.get()
    if not W.tws_status(st)["connected"]:
        W.invalidate()
        return {"ok": False, "error": "TWS is not connected: showing the last saved marks.", "tws": W.tws_status(st),
                "index": W.index_manage(st, account), "stocks": W.stocks_manage(st, account)}
    errors = []
    for name, fn in (("positions", P.check_now), ("risk", R.check_now)):
        try:
            await fn()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {getattr(e, 'detail', e)}")
    W.invalidate()
    st = state.get()
    return {"ok": not errors, "error": "; ".join(errors) or None, "tws": W.tws_status(st),
            "index": W.index_manage(st, account), "stocks": W.stocks_manage(st, account)}


@router.post("/api/workspaces/positions/refresh", dependencies=TOKEN)
async def positions_refresh() -> dict:
    """PositionsCache refresh: the read-only positions check (no option chains)."""
    from trading_hub.api import positions as P
    err = None
    try:
        await P.check_now()
    except Exception as e:  # noqa: BLE001
        err = str(getattr(e, "detail", e))
    W.positions(state.get(), refresh=True)
    return {"ok": err is None, "error": err, "tws": W.tws_status(state.get())}


@router.post("/api/workspaces/stage", dependencies=TOKEN)
def stage(body: dict = Body(...)) -> dict:
    """Stage a candidate or a close ticket. tickets.create re-checks SMSF and the leg clash (422 on a blocking clash)."""
    st = state.get()
    with st.lock:
        try:
            if str(body.get("price_source") or "").upper() == "MODELLED" or str(body.get("source") or "").upper() == "MODELLED":
                raise tickets.TicketError("MODELLED prices: not staged. Connect TWS and load the live chain first "
                                          "(synthetic strikes may not exist on the live chain).")
            src = str(body.get("source") or "").lower()
            if src in ("index", "stocks") and body.get("closing") is not True:
                eff = W.effective(W.regime(st), src)
                if eff["state"] == "stand_down":   # "Override: inspect anyway" is for looking, never for opening
                    raise tickets.TicketError(f"STAND DOWN ({src}): new trades are not staged. {eff['why']}. "
                                              "Closing tickets are still allowed.")
            if src == "stocks" and body.get("closing") is not True and body.get("strategy") in W.DESK_STRATEGIES:
                for c in body.get("combos") or []:   # degenerate build (duplicate / misordered legs): never staged
                    problem = W.structure_problem(body["strategy"], c.get("legs") or [])
                    if problem:
                        raise tickets.TicketError(f"Unavailable: {problem}")
            guard = W.stage_clash_guard(st, body)
            pos = W.clash_positions(st)[0]
            out = tickets.create(st.con, st.settings, body, positions=pos)
            if isinstance(out, dict):
                out["workspace_clash_check"] = guard
            return out
        except tickets.TicketError as e:
            raise HTTPException(422, str(e)) from e


@router.get("/desk")
def desk_page():
    if not DESK_FILE.exists():
        raise HTTPException(404, "desk page not bundled")
    return FileResponse(DESK_FILE, media_type="text/html", headers={"Cache-Control": "no-cache"})
