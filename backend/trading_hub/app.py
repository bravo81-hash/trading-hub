"""FastAPI entry point. Serves the API; the React frontend is built separately."""
from __future__ import annotations

from fastapi import FastAPI

from trading_hub import config
from trading_hub.core import clock

TABS = ["desk", "positions", "risk", "market", "index", "stocks", "review"]

app = FastAPI(title="trading-hub", version="0.1.0")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/shell")
def shell() -> dict:
    """What the top bar needs before any data source is connected."""
    s = config.load_settings()
    t = clock.now_et()
    accounts = s.get("accounts", {}) or {}
    configured = bool(accounts) and all(v and v != "U0000000" for v in accounts.values())
    return {
        "tabs": TABS,
        "landing": clock.landing_tab(t),
        "et": t.strftime("%H:%M"),
        "melbourne": t.astimezone(clock.MELBOURNE).strftime("%H:%M"),
        "session": clock.session_phase(t),
        "minutes_to_last_hour": clock.minutes_to_last_hour(t),
        "account": s.get("app", {}).get("default_account", "MGN"),
        "tws": {"port": s.get("tws", {}).get("port"), "connected": False},
        "staging_enabled": bool(s.get("staging", {}).get("enabled", False)),
        "configured": configured,  # False until settings.local.yaml has real account IDs
    }
