"""TradingView alert inbox (read-only view). Alerts arrive through the separate listener (alerts/receiver.py)."""
from __future__ import annotations

from fastapi import APIRouter, Query

from trading_hub import alerts, state

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("/tradingview")
def get_tv_alerts(limit: int = Query(50, ge=1, le=500)) -> dict:
    st = state.get()
    with st.lock:
        rows = alerts.recent(st.con, limit)
    return {"alerts": rows, "note": "Notes from TradingView webhooks. Look-only: nothing here places or stages orders."}
