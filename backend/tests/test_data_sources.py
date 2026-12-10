"""11 Dec 2026 (Bhavik): Settings → System → Data sources. Every source listed with provider, last refresh (ET and
Melbourne), the data's as-of date, a status and its refresh step; progress from the update runner; one-source refresh."""
import asyncio
from datetime import datetime
from types import SimpleNamespace as NS

from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.core import security
from trading_hub.core.clock import ET
from trading_hub.system import sources, update

H = {"X-Hub-Token": security.TOKEN}
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=ET)   # Fri 11 Dec, in the session: last finished session = Thu 10 Dec


def _row(p, rid):
    return next(r for r in p["sources"] if r["id"] == rid)


def test_every_source_is_listed_with_a_provider_and_never_reads_fresh_when_unfetched():
    p = sources.payload(state.get(), NOW)
    ids = [r["id"] for r in p["sources"]]
    assert {rid for rid, *_ in sources.ROWS} <= set(ids)
    assert all(r["provider"] in sources.PROVIDERS for r in p["sources"])
    assert _row(p, "cboe")["status"]["state"] == "never" and _row(p, "cboe")["step"] == "market"
    assert _row(p, "review_backtest")["status"]["state"] == "optional"
    assert _row(p, "iv_sweep")["step"] is None
    assert p["last_session"] == "2026-12-10"


def test_a_fresh_fetch_of_day_old_closes_reads_sessions_behind_with_et_and_melbourne_times():
    from trading_hub.api.market import store
    st = state.get()
    store().put_index([("^VIX", "2026-12-08", 25.0)])
    st.fresh.ok("cboe", now=datetime(2026, 12, 11, 9, 0, tzinfo=ET))
    r = _row(sources.payload(st, NOW), "cboe")
    assert r["as_of"] == "2026-12-08"
    assert r["status"]["state"] == "behind" and r["status"]["behind"] == 2 and r["status"]["text"] == "2 sessions behind"
    assert r["last"]["et"].endswith("ET") and r["last"]["mel"].endswith("MEL") and "09:00" in r["last"]["et"]
    store().put_index([("^VIX", "2026-12-10", 24.0)])
    assert _row(sources.payload(st, NOW), "cboe")["status"]["state"] == "fresh"


def test_progress_comes_from_the_running_update():
    seen = {}
    gate = asyncio.Event()

    async def runner(key):
        if key == "index_chain":
            p = sources.payload(state.get(), NOW)
            seen["prog"] = p["progress"]
            seen["row"] = _row(p, "index_chain")
            seen["upd"] = update.payload(state.get())["progress"]
        gate.set()
        return {}

    st = state.get()
    old = st.tws
    try:
        st.tws = NS(status=NS(connected=True), ib=object())
        assert asyncio.run(update.run("manual", runner=runner, only=["positions", "index_chain"]))
    finally:
        st.tws = old
    pr = seen["prog"]
    assert pr["running"] and pr["total"] == 2 and pr["done"] == 1 and pr["current"] == "index_chain"
    assert 0.5 <= pr["pct"] < 1.0 and pr["steps"]["positions"] == 1.0
    assert seen["row"]["refreshing"] is True and seen["row"]["step_state"] == "running"
    assert seen["upd"]["current"] == "index_chain" and seen["upd"]["total"] == 2
    # the step's last run is kept: the next run's bar estimates from it
    assert sources._step_last("index_chain")["state"] == "done"


def test_step_progress_estimates_from_the_last_run_and_caps_until_done():
    s = {"key": "macro", "state": "running", "t0": 100.0, "typical": 10.0}
    assert sources.step_progress(s, now_mono=105.0) == 0.5
    assert sources.step_progress(s, now_mono=200.0) == 0.95
    assert sources.step_progress({"key": "macro", "state": "running"}) is None
    assert sources.step_progress({"key": "macro", "state": "done"}) == 1.0


def test_routes_list_and_refresh_one_source(monkeypatch):
    from trading_hub.app import app
    calls = []

    async def fake_run(source="manual", only=None, runner=None, scope=None, account=None):
        calls.append(only)
        return True

    monkeypatch.setattr(update, "run", fake_run)
    c = TestClient(app, base_url="http://localhost:8800")
    j = c.get("/api/system/sources").json()
    assert j["sources"] and "progress" in j and "counts" in j
    assert c.post("/api/system/sources/nope/refresh", headers=H).status_code == 404
    assert c.post("/api/system/sources/iv_sweep/refresh", headers=H).status_code == 422
    r = c.post("/api/system/sources/cboe/refresh", headers=H).json()
    assert r["started"] is True and r["steps"] == ["market"] and r["source"] == "cboe"
