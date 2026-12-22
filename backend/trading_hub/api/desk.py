"""Desk tab routes (C8): heads-up (D5), rule book (H2 + H5), TWS order/alert text (J2) and tab badges (I5).

Reads are GET; the heads-up refresh is POST with the token. The Desk screen itself composes the other tabs' routes
(risk plans, limits, market regime, index pick, positions) on the client, as OD's Now/Actions pages did.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from trading_hub import state
from trading_hub.api.market import _clean, store
from trading_hub.core import security
from trading_hub.desk import heads, plan_check, playbooks, rulebook, tws_text

router = APIRouter(prefix="/api/desk", tags=["desk"])
page = APIRouter(tags=["desk"])   # the standalone Desk page (no /api prefix)
DESK_FILE = Path(__file__).resolve().parents[1] / "static" / "desk.html"
log = logging.getLogger(__name__)


def _refresh_bg() -> None:
    def run():
        try:
            heads.refresh(store())
        except Exception:  # noqa: BLE001 - each source records its own failure; this only guards the thread
            log.exception("heads-up refresh failed")
    if not heads.running():
        threading.Thread(target=run, daemon=True).start()


@page.get("/desk")
def desk_page():
    if not DESK_FILE.exists():
        raise HTTPException(404, "desk page not bundled")
    return FileResponse(DESK_FILE, media_type="text/html", headers={"Cache-Control": "no-cache"})


@router.get("/playbooks")
def get_playbooks() -> dict:
    """Strategy playbooks next to the hub's own rules: reference text only (desk/playbooks.yaml). Paused ones are left out."""
    from trading_hub.session.check import paused
    off = paused(state.get().settings)
    return {"status": "ok", "rows": [r for r in playbooks.load() if r.get("family") not in off]}


@router.post("/plan-check", dependencies=[Depends(security.require_token)])
def post_plan_check(body: dict) -> dict:
    """Check a plan pasted from the desk page against the hub's own rules (desk/plan_check.py). Read-only: stores nothing."""
    from trading_hub import snapshot
    from trading_hub.core import clock
    from trading_hub.stocks import held_checks
    st = state.get()
    gates = verdict = None
    try:
        snap = snapshot.get(st)
        gates = snap.gates
        verdict = snapshot.for_account(st, body.get("account"), snap=snap).get("verdict")
    except Exception:  # noqa: BLE001 - shown as missing, never as a pass
        log.exception("plan check: decision snapshot unavailable")
    events = held_checks.events_from_structurer((st.extras.get("stocks") or {}).get("structurer"))
    return _clean(plan_check.check(body.get("plan"), gates=gates, verdict=verdict, settings=st.settings,
                                   events=events, today=clock.now_et().date()))


@router.get("/heads")  # D5
def get_heads() -> dict:
    """Cached copies only. When the futures copy is over 10 minutes old a background refresh starts."""
    st = store()
    if heads.stale(st):
        _refresh_bg()
    return _clean(heads.payload(st))


@router.post("/heads/refresh", dependencies=[Depends(security.require_token)])
async def post_heads_refresh() -> dict:
    return await run_in_threadpool(lambda: heads.refresh(store(), force=True))


@router.get("/rules")  # H2 + H5
def get_rules() -> dict:
    from trading_hub.risk.limits import Limits
    from trading_hub.stocks import settings as stock_settings
    st = state.get()
    lim = Limits(st.con, st.lock, st.settings).current()
    try:
        pv = rulebook.stocks(stock_settings.load(st.settings))
    except Exception as e:  # noqa: BLE001 - the Stocks settings are optional; say why the section is missing
        pv = {"error": f"Stocks rules unavailable: {type(e).__name__}"}
    return {**rulebook.book(lim), "limits": lim, "stocks": pv}


@router.get("/tws-text")  # J2
def get_tws_text() -> dict:
    from trading_hub.api import risk_trades
    p = risk_trades.get_plans()
    if p.get("status") != "ok":
        return {"status": p.get("status"), "why": p.get("why"), "rows": []}
    return {"status": "ok", **tws_text.payload(p["plans"], p.get("unpriced") or [], datetime.now(timezone.utc)),
            "demo": p.get("demo", False)}


@router.get("/badges")  # I5
def get_badges() -> dict:
    """Counts for the tab bar. A count that can't be worked out is None (no badge), never 0 by default."""
    from trading_hub.api import review, risk_trades
    out: dict[str, int | None] = {}
    try:
        p = risk_trades.get_plans()
        out["session"] = sum(1 for r in p.get("plans") or [] if r["plan"].get("pri", 9) <= 2) if p.get("status") == "ok" else None
    except Exception:  # noqa: BLE001
        out["session"] = None
    try:
        d = review.get_due()
        out["review"] = len(d.get("due") or []) if d.get("status") == "ok" else None
    except Exception:  # noqa: BLE001
        out["review"] = None
    try:
        h = heads.payload(store())
        out["market"] = len(h["alerts"]) + (1 if h["score"]["level"] == "red" else 0)
    except Exception:  # noqa: BLE001
        out["market"] = None
    try:
        from trading_hub import tickets
        st = state.get()
        tickets.expire(st.con, st.settings)
        out["stage"] = sum(1 for t in tickets.listing(st.con) if t["status"] in ("new", "confirmed"))
    except Exception:  # noqa: BLE001
        out["stage"] = None
    return out


@router.get("/live-positions")
def get_live_positions() -> dict:
    """Visual Lab bridge (19 Dec 2026): the hub's cached open trades (Risk inputs + Manage plans) in the
    Desk Visual Lab's shape. Read-only: reads the cache only, never TWS, never staging. Empty, never 500."""
    from trading_hub.desk import live_positions
    try:
        return _clean(live_positions.live_positions(state.get()))
    except Exception:  # noqa: BLE001 - the Desk page must never see a 500 here
        log.exception("desk live-positions failed")
        return {"status": "empty", "as_of": None, "spot_live": False, "demo": False, "trades": [],
                "why": "Live positions unavailable right now."}
