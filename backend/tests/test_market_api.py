"""Market routes: reads are GET and show missing data as missing; refresh / record need the token."""
from fastapi.testclient import TestClient

import market_fixture as mf
from trading_hub import state
from trading_hub.app import app
from trading_hub.core import security
from trading_hub.market.store import Store

client = TestClient(app, base_url="http://localhost:8800")
READS = ["regime", "vix-conditions", "readiness", "warnings", "breadth", "volatility", "sectors", "cross-asset",
         "watchlist", "calendar", "seasonality", "term", "recorder", "skew", "expected"]


def test_reads_empty_db_are_missing_not_errors():
    for r in READS:
        res = client.get(f"/api/market/{r}")
        assert res.status_code == 200, r
    assert client.get("/api/market/vix-conditions").json()["missing"] is True
    assert client.get("/api/market/regime").json()["missing"] is True


def test_reads_with_data():
    st = state.get()
    mf.load_store(Store(st.con, st.lock))
    assert client.get("/api/market/vix-conditions").json()["size"]
    body = client.get("/api/market/regime").json()
    assert body["banner"]["tone"] in ("green", "amber", "red") and body["big_move"]["signals"][0]["validated"]
    assert client.get("/api/market/seasonality?sym=SPX").json()["sym"] == "SPX"
    assert client.get("/api/market/ohlcv?symbol=AMEX:SPY&interval=1W&count=10").json()["success"]
    assert client.get("/api/market/releases-past?expiry=2026-12-31").json()["events"] is None


def test_posts_need_token():
    for p in ("refresh", "record", "expected/refresh"):
        assert client.post(f"/api/market/{p}").status_code == 403
    assert client.get("/api/market/refresh").status_code == 405


def test_record_without_tws_is_503():
    res = client.post("/api/market/record", headers={"X-Hub-Token": security.TOKEN})
    assert res.status_code == 503


def test_partial_manual_record_is_a_failure(monkeypatch):
    from trading_hub.api import market as api

    async def fake(store, chain, now=None, note="", only=None):
        return {"SPX": {"spot": 6000}, "RUT": {"error": "RuntimeError: no RUTW chain"}}
    monkeypatch.setattr(api, "_chain", lambda: object())
    monkeypatch.setattr(api.surface, "record_all", fake)
    res = client.post("/api/market/record", headers={"X-Hub-Token": security.TOKEN})
    assert res.status_code == 502 and "RUT" in res.json()["detail"] and "recorded SPX" in res.json()["detail"]
    assert state.get().fresh.status("recorder")["state"] != "ok"


def test_expected_refresh_includes_held_underlyings(monkeypatch):
    from trading_hub.api import market as api
    seen = {}

    async def fake(store, chain, holdings=None, now=None):
        seen.update(holdings or {})
        return {"symbols": {}}
    monkeypatch.setattr(api, "_chain", lambda: object())
    monkeypatch.setattr(api.surface, "refresh_expected", fake)
    st = state.get()
    st.extras["positions"] = {"legs": [{"underlying": "AAPL", "expiry": "20261218", "right": "P", "qty": -1, "label": "AAPL 200P", "account": "MGN"},
                                       {"underlying": "MSFT", "expiry": None, "right": None, "qty": 100}]}
    try:
        assert client.post("/api/market/expected/refresh", headers={"X-Hub-Token": security.TOKEN}).status_code == 200
    finally:
        st.extras.pop("positions", None)
    assert list(seen) == ["AAPL"] and seen["AAPL"]["20261218"][0]["label"] == "AAPL 200P"
