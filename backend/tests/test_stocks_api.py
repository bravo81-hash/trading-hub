"""C6 Stocks API: demo-mode scan and structurer, GET routes, POST token (BUG-16)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import security

client = TestClient(app, base_url="http://localhost:8800")
H = {"X-Hub-Token": security.TOKEN}


def test_post_scan_needs_the_token():
    assert client.post("/api/stocks/scan", json={"demo": True}).status_code == 403
    assert client.post("/api/stocks/structurer", json={"demo": True}).status_code == 403
    assert client.post("/api/stocks/refresh").status_code == 403
    assert client.post("/api/stocks/iv-sweep", json={}).status_code == 403


def test_get_routes_before_a_scan_are_missing_not_empty():
    assert client.get("/api/stocks/universes").status_code == 200
    scan = client.get("/api/stocks/scan").json()
    assert scan["status"] == "missing"
    assert client.get("/api/stocks/structurer").json()["status"] == "missing"
    assert client.get("/api/stocks/held").json()["status"] == "missing"
    ev = client.get("/api/stocks/evidence").json()
    assert ev["status"] in ("ok", "missing")  # shipped evidence seed may already be present
    assert client.get("/api/stocks/iv").json()["status"] == "ok"


def test_demo_scan_structurer_and_get_routes():
    r = client.post("/api/stocks/scan", headers=H, json={
        "demo": True, "r2000": False, "use_defaults": False,
        "pasted": "NVDA AAPL MSFT AMZN INTC QQQ SPY IWM",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["primary"] in ("DEMO (synthetic)", "DEMO")
    assert body["picks"] and {p["ticker"] for p in body["picks"]} >= {"NVDA", "AAPL", "SPY"}
    assert any(len(p.get("spark") or []) == 60 for p in body["picks"])
    # a second GET returns the same stored scan
    again = client.get("/api/stocks/scan").json()
    assert again["status"] == "ok" and again["n_tickers"] == body["n_tickers"]

    ev = client.get("/api/stocks/evidence").json()
    assert ev["status"] == "ok"

    tick = next(p["ticker"] for p in body["picks"] if p.get("side") and p["side"] != "INDEX")
    rep = client.get(f"/api/stocks/replay/{tick}", params={"back": 0}).json()
    assert rep["status"] == "ok" and rep["ticker"] == tick and rep["bars"]
    assert client.get(f"/api/stocks/replay/{tick}", params={"back": 31}).status_code == 422

    diag = client.get("/api/stocks/diagonal").json()
    assert diag["status"] == "ok" and "rows" in diag

    s = client.post("/api/stocks/structurer", headers=H, json={
        "demo": True, "account": "MGN", "tickers": [tick],
    })
    assert s.status_code == 200, s.text
    st = s.json()
    assert st["status"] == "ok" and st["rows"]
    assert any((card.get("payoff") or {}).get("x") for r in st["rows"] for card in r["top"])
    assert "positions" not in st  # account IDs never leave the service
    assert client.get("/api/stocks/structurer").json()["status"] == "ok"
    assert "rows" in client.get("/api/stocks/hedge").json()
    assert "rows" in client.get("/api/stocks/roll").json()

    q = client.get("/api/stocks/quick", params={"tickers": tick, "demo": True})
    assert q.status_code == 200 and q.json().get("rows")

    iv = client.get("/api/stocks/iv", params={"ticker": tick}).json()
    assert iv["status"] == "ok" and iv["ticker"]["ticker"] == tick


def test_structurer_and_quick_accept_only_mgn_or_smsf():
    """Codex on #18: any other account would skip the SMSF filter."""
    from fastapi.testclient import TestClient

    from trading_hub.app import app
    from trading_hub.core import security
    c = TestClient(app, base_url="http://localhost:8800")
    assert c.get("/api/stocks/quick", params={"tickers": "NVDA", "account": "Other"}).status_code == 422
    r = c.post("/api/stocks/structurer", json={"account": "Other"}, headers={"X-Hub-Token": security.TOKEN})
    assert r.status_code == 422


def test_iv_loop_ticks_the_sweep(monkeypatch):
    import asyncio

    from trading_hub.api import stocks as api
    calls = []
    monkeypatch.setattr(api.IVA, "tick", lambda S, b, **kw: calls.append(b) or {})

    async def stop(_):
        raise asyncio.CancelledError
    monkeypatch.setattr(api.asyncio, "sleep", stop)
    try:
        asyncio.run(api.iv_loop())
    except asyncio.CancelledError:
        pass
    assert calls == [None]


def test_forced_iv_sweep_does_not_start_a_second_worker(monkeypatch):
    import threading

    from fastapi.testclient import TestClient

    from trading_hub.app import app
    from trading_hub.api import stocks as api
    from trading_hub.core import security
    # Inside the ET sweep window the app's own auto-sweep (started by earlier tests' app) can be running: this test gets
    # its own sweep state and no automatic starts, so it only sees the two forced calls below.
    monkeypatch.setattr(api.IVA, "_STATE", {**api.IVA._STATE, "thread": None, "running": False, "finished_at": None})
    monkeypatch.setattr(api.IVA, "in_window", lambda *a, **k: False)
    gate = threading.Event()
    started = []
    monkeypatch.setattr(api.IVA, "universe", lambda S, b: (["NVDA"], {}, {}))
    monkeypatch.setattr(api.IVA, "run_sweep", lambda *a, **k: started.append(1) or gate.wait(5) or {"saved": 0})
    c = TestClient(app, base_url="http://localhost:8800")
    H = {"X-Hub-Token": security.TOKEN}
    try:
        assert c.post("/api/stocks/iv-sweep", json={"force": True}, headers=H).json()["status"] == "started"
        assert c.post("/api/stocks/iv-sweep", json={"force": True}, headers=H).json()["status"] == "already running"
    finally:
        gate.set()
        api.IVA._STATE["thread"].join(5)
    assert started == [1]
