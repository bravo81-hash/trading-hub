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
    store().put_index([(k, "2026-12-08", 25.0) for k in ("VIX", "VIX3M", "VIX9D")])
    st.fresh.ok("cboe", now=datetime(2026, 12, 11, 9, 0, tzinfo=ET))
    r = _row(sources.payload(st, NOW), "cboe")
    assert r["as_of"] == "2026-12-08"
    assert r["status"]["state"] == "behind" and r["status"]["behind"] == 2 and r["status"]["text"] == "2 sessions behind"
    assert r["last"]["et"].endswith("ET") and r["last"]["mel"].endswith("MEL") and "09:00" in r["last"]["et"]
    store().put_index([("SPX", "2026-12-10", 6800.0)])   # Yahoo's SPX close lands first: CBOE is still behind
    assert _row(sources.payload(st, NOW), "cboe")["status"]["state"] == "behind"
    store().put_index([(k, "2026-12-10", 24.0) for k in ("VIX", "VIX3M")])   # VIX9D still a day late: still behind
    assert _row(sources.payload(st, NOW), "cboe")["as_of"] == "2026-12-08"
    store().put_index([("VIX9D", "2026-12-10", 24.0)])
    assert _row(sources.payload(st, NOW), "cboe")["status"]["state"] == "fresh"


def test_a_shared_step_that_ran_does_not_make_a_never_fetched_sub_source_fresh(monkeypatch):
    # review of #90: "market" ran done, but the TradingView calendar never wrote its own freshness record
    last = {"at": "2026-12-11T14:30:00+00:00", "state": "done", "detail": None, "secs": 3}
    monkeypatch.setattr(sources, "_step_last", lambda key: last if key == "market" else None)
    p = sources.payload(state.get(), NOW)
    r = _row(p, "tradingview_cal")
    assert r["status"]["state"] == "never" and r["last"] is None
    # a step-only row (no freshness record of its own) still goes by its step
    monkeypatch.setattr(sources, "_step_last", lambda key: last if key == "macro" else None)
    assert _row(sources.payload(state.get(), NOW), "macro")["status"]["state"] != "never"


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


# ---------------------------------------------------------------- the ticker drawer's latest TWS bar (ASO, 10 Dec)
def test_latest_bar_view_flags_a_stale_scan_and_a_close_beyond_invalidation():
    from trading_hub.stocks import service as SV
    after = datetime(2026, 12, 10, 18, 0, tzinfo=ET)
    bar = {"date": "2026-12-10", "open": 62.5, "high": 62.9, "low": 59.1, "close": 59.40, "volume": 1e6}
    v = SV.latest_bar_view("2026-12-09", bar, {"side": "LONG", "invalidation_level": 59.89}, after)
    assert v["stale"] and v["sessions_behind"] == 1 and v["newer"] and v["beyond"] is True and not v["forming"]
    v = SV.latest_bar_view("2026-12-10", {**bar, "close": 61.0}, {"side": "LONG", "invalidation_level": 59.89}, after)
    assert not v["stale"] and not v["newer"] and v["beyond"] is False
    assert SV.latest_bar_view("2026-12-09", {**bar, "close": 61}, {"side": "SHORT", "invalidation_level": 60}, after)["beyond"] is True


def test_latest_bar_route_reads_tws_keeps_a_newer_bar_and_replay_draws_it(monkeypatch):
    import pandas as pd

    from trading_hub.api import stocks as api
    from trading_hub.stocks import data as D
    from trading_hub.stocks import service as SV
    idx = pd.to_datetime(["2026-12-08", "2026-12-09"])
    f = pd.DataFrame({"Open": [63, 62.6], "High": [64, 63], "Low": [62, 62], "Close": [63.1, 62.76], "Volume": [1e6, 1e6]}, index=idx)
    st = state.get()
    st.extras["stocks"] = {"scan": {"analysed": {"ASO": (f, None)}}}
    st.tws = NS(status=NS(connected=True), ib=object())
    asked = []

    async def fake_bar(ib, t, classes=None, timeout=15.0):
        asked.append(t)
        return {"date": "2026-12-10", "open": 62.5, "high": 62.9, "low": 59.1, "close": 59.40, "volume": 1e6}

    monkeypatch.setattr(D, "tws_latest_daily", fake_bar)
    monkeypatch.setattr(SV.pipeline, "replay_pick", lambda b, S, t, back: {"side": "LONG", "invalidation_level": 59.89})
    from trading_hub.app import app
    c = TestClient(app, base_url="http://localhost:8800")
    j = c.get("/api/stocks/latest-bar/aso").json()
    assert asked == ["ASO"] and j["scan_last_bar"] == "2026-12-09" and j["newer"] and j["beyond"] is True
    assert st.extras["stocks"]["scan"]["live_bars"]["ASO"]["close"] == 59.40
    r = api.SV.replay(st.extras["stocks"]["scan"], {}, "ASO", 0)
    assert r["bars"][-1]["date"] == "2026-12-10" and r["bars"][-1]["live"] is True and r["scan_last_bar"] == "2026-12-09"
    assert "live" not in api.SV.replay(st.extras["stocks"]["scan"], {}, "ASO", 1)["bars"][-1]
    st.tws = NS(status=NS(connected=False), ib=None)
    assert "not connected" in c.get("/api/stocks/latest-bar/ASO").json()["note"]


def test_bounce_live_bar_replaces_a_same_day_partial_yahoo_bar(monkeypatch):
    import pandas as pd

    from trading_hub.api import stocks as api
    from trading_hub.stocks import bounce
    from trading_hub.stocks import data as D
    idx = pd.to_datetime(["2026-12-09", "2026-12-10"])  # the 12-10 row is a partial bar saved by an earlier refresh
    f = pd.DataFrame({"Open": [63, 62.6], "High": [64, 63], "Low": [62, 62], "Close": [63.1, 62.0], "Volume": [1e6, 3e5]}, index=idx)
    monkeypatch.setattr(api, "_macro_getter", lambda S, store: (lambda t: f.copy()))
    seen = {}

    def fake_build(get, iv, **kw):
        seen.update({t: get(t) for t in bounce.TICKERS}, live=kw.get("live"))
        return {}
    monkeypatch.setattr(bounce, "build", fake_build)

    async def fake_bars(ib, t, classes=None, timeout=15.0, days=5, what="TRADES"):
        return [{"date": d, "open": 62.5, "high": 62.9, "low": 59.1, "close": c, "volume": 1e6} for d, c in (("2026-12-09", 63.0), ("2026-12-10", 59.40))]
    monkeypatch.setattr(D, "tws_recent_daily", fake_bars)
    st = state.get()
    st.tws = NS(status=NS(connected=True), ib=object())
    from trading_hub.app import app
    TestClient(app, base_url="http://localhost:8800").get("/api/stocks/bounce")
    spy = seen["SPY"]
    assert len(spy) == 2 and spy["Close"].iloc[-1] == 59.40 and "SPY" in seen["live"]
    st.tws = NS(status=NS(connected=False), ib=None)
