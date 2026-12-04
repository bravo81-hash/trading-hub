"""Heavy GETs are kept until data changes (blank-screen fix, 4 Dec)."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from trading_hub.core import respcache


def _app(calls):
    app = FastAPI()

    @app.get("/api/market/x")
    def x():
        calls.append(1)
        return {"n": len(calls)}

    @app.get("/api/market/recorder")
    def rec():
        calls.append(1)
        return {"n": len(calls)}

    @app.post("/api/market/refresh")
    def refresh():
        return {"ok": True}

    app.middleware("http")(respcache.middleware)
    return app


def test_a_heavy_get_is_computed_once_until_data_changes():
    respcache.clear()
    calls: list = []
    c = TestClient(_app(calls))
    assert c.get("/api/market/x").json() == {"n": 1}
    r = c.get("/api/market/x")
    assert r.json() == {"n": 1} and r.headers["x-hub-cache"] == "hit"
    assert c.get("/api/market/x?a=1").json() == {"n": 2}  # the query is part of the key
    respcache.bump()  # a data source reported in
    assert c.get("/api/market/x").json() == {"n": 3}
    c.post("/api/market/refresh")  # any successful POST also counts as new data
    assert c.get("/api/market/x").json() == {"n": 4}


def test_status_routes_are_never_kept():
    respcache.clear()
    calls: list = []
    c = TestClient(_app(calls))
    assert c.get("/api/market/recorder").json() == {"n": 1}
    assert c.get("/api/market/recorder").json() == {"n": 2}


def test_a_freshness_report_invalidates_kept_answers():
    from trading_hub import state
    g = respcache.generation()
    state.get().fresh.ok("ibkr_positions")
    assert respcache.generation() > g
    g = respcache.generation()
    state.get().fresh.ok("tws")  # heartbeats don't
    assert respcache.generation() == g
