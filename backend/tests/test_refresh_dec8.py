"""8 Dec 2026 (Bhavik via Grok's spec on PR 75): Refresh scopes, Flex 'waiting on IBKR' as amber, map routing to Stocks,
Ideas staleness and ETA."""
import asyncio
import sqlite3
import threading
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.api import stocks as stocks_api
from trading_hub.core import db, freshness, security
from trading_hub.pnl import flex
from trading_hub.stocks import strategy_map
from trading_hub.system import update

H = {"X-Hub-Token": security.TOKEN}


# ---------------------------------------------------------------- 1. update scopes
def test_scopes_pick_steps_in_order():
    assert update.steps_for("quick") == ["positions", "risk", "pnl", "market", "heads", "flex", "index_chain", "held_chains",
                                          "fly_chains"]
    every = update.steps_for("all")
    assert every[-1] == "find" and {"expected", "macro", "index_chain", "fly_chains"} <= set(every)
    assert update.steps_for(None) == ["positions", "risk", "pnl", "market", "heads", "flex", "expected"]   # the old Update all
    assert update.steps_for("index") == ["index_chain", "fly_chains"]
    assert update.steps_for("risk") == ["risk", "pnl", "flex"]
    assert update.steps_for(None, ["flex", "positions"]) == ["positions", "flex"]                         # STEPS order
    with pytest.raises(ValueError):
        update.steps_for("bogus")
    with pytest.raises(ValueError):
        update.steps_for(None, ["nope"])


def test_quick_runs_web_steps_and_skips_tws_steps_when_tws_is_down():
    calls = []

    async def runner(key):
        calls.append(key)
        await asyncio.sleep(0)
        return {}
    assert asyncio.run(update.run("manual", runner=runner, scope="quick"))
    by = {s["key"]: s for s in update.status["steps"]}
    assert sorted(calls) == ["flex", "heads", "market"]
    assert all(by[k]["state"] == "skipped" for k in ("positions", "risk", "pnl", "index_chain", "fly_chains", "held_chains"))
    p = update.payload(state.get())
    assert {k: p["progress"][k] for k in ("done", "total")} == {"done": 9, "total": 9} and p["progress"]["pct"] == 1.0 and p["scope"] == "quick" and "quick" in p["scopes"]


def test_tws_steps_run_one_at_a_time_while_web_steps_overlap():
    live, peak = {"tws": 0, "all": 0}, {"tws": 0, "all": 0}
    tws_keys = {k for k, *_, t in update.STEPS if t}

    async def runner(key):
        kind = "tws" if key in tws_keys else "web"
        live["all"] += 1
        if kind == "tws":
            live["tws"] += 1
        peak.update(tws=max(peak["tws"], live["tws"]), all=max(peak["all"], live["all"]))
        await asyncio.sleep(0.01)
        live["all"] -= 1
        if kind == "tws":
            live["tws"] -= 1
        return {}
    st = state.get()
    old = st.tws
    try:
        st.tws = NS(status=NS(connected=True), ib=object())
        assert asyncio.run(update.run("manual", runner=runner, scope="quick"))
    finally:
        st.tws = old
    assert peak["tws"] == 1 and peak["all"] > 1
    assert all(s["state"] == "done" for s in update.status["steps"])


def test_update_route_takes_scope_and_steps():
    from trading_hub.app import app
    c = TestClient(app, base_url="http://localhost:8800")
    assert c.post("/api/system/update?scope=bogus", headers=H).status_code == 422
    assert c.post("/api/system/update?steps=nope", headers=H).status_code == 422
    r = c.post("/api/system/update?steps=flex", headers=H).json()
    assert r.get("steps") == ["flex"] or r.get("started") is False


# ---------------------------------------------------------------- 2. Flex pending
@pytest.fixture
def fstore(tmp_path):
    from trading_hub.pnl import history
    con = db.open_db(tmp_path / "t.db")
    return history.Store(con, threading.RLock())


def _xml(responses):
    import xml.etree.ElementTree as ET
    it = iter(responses)
    return lambda path, token, q: ET.fromstring(next(it))


SET = {"pnl": {"flex": {"token": "SECRET123456789", "query_id": "42"}}}


def test_flex_still_building_is_pending_with_ibkr_code_not_an_error(fstore):
    ok = b"<FlexStatementResponse><Status>Success</Status><ReferenceCode>9</ReferenceCode></FlexStatementResponse>"
    later = b"<FlexStatementResponse><ErrorCode>1019</ErrorCode><ErrorMessage>Statement generation in progress</ErrorMessage></FlexStatementResponse>"
    res = flex.run(fstore, SET, _xml([ok] + [later] * flex.TRIES), sleep=lambda s: None)
    assert res.get("pending") and res["code"] == "1019" and "error" not in res
    assert res["detail"].startswith("Flex waiting on IBKR · through")
    info = flex.info(fstore, SET)
    assert info["pending"] == "1019" and info["error"] is None


def test_flex_send_request_later_code_is_pending_too(fstore):
    res = flex.run(fstore, SET, _xml([b"<FlexStatementResponse><Status>Warn</Status><ErrorCode>1018</ErrorCode></FlexStatementResponse>"]),
                   sleep=lambda s: None)
    assert res.get("pending") and res["code"] == "1018"


@pytest.mark.parametrize("code", ["1012", "1013", "1014", "1015"])
def test_flex_real_errors_stay_errors(fstore, code):
    bad = f"<FlexStatementResponse><Status>Fail</Status><ErrorCode>{code}</ErrorCode></FlexStatementResponse>".encode()
    res = flex.run(fstore, SET, _xml([bad]), sleep=lambda s: None)
    assert "error" in res and not res.get("pending") and res["error"] == flex.FIXES[code]


def test_freshness_pending_is_amber_and_clears_on_ok_or_failure():
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    r = freshness.Registry(con)
    t = datetime(2026, 12, 8, 13, 0, tzinfo=UTC)
    r.failed("ibkr_flex", "old failure", now=t)
    r.pending("ibkr_flex", "Flex waiting on IBKR · through 2026-12-04", now=t.replace(hour=14))
    s = r.status("ibkr_flex", now=t.replace(hour=15))
    assert s["state"] == "pending" and s["note"].startswith("Flex waiting") and s["error"] is None
    r.ok("ibkr_flex", now=t.replace(hour=16))
    assert r.status("ibkr_flex", now=t.replace(hour=16, minute=5))["state"] == "ok"
    r.pending("ibkr_flex", "waiting", now=t.replace(hour=17))
    r.failed("ibkr_flex", "1012 expired", now=t.replace(hour=18))
    assert r.status("ibkr_flex", now=t.replace(hour=18, minute=5))["state"] == "failed"


def test_update_flex_step_reports_pending_as_skipped_not_failed(monkeypatch):
    from trading_hub.api import pnl

    async def fake():
        return {"pending": True, "code": "1019", "detail": "Flex waiting on IBKR · through 2026-12-04"}
    monkeypatch.setattr(pnl, "flex_now", fake)
    monkeypatch.setattr(flex, "skip_reason", lambda *a, **k: None)
    r = asyncio.run(update._run_step("flex"))
    assert r == {"skipped": "Flex waiting on IBKR · through 2026-12-04"}


# ---------------------------------------------------------------- 4. map routing
def test_stock_map_leaves_indexes_to_the_index_map():
    rows = [{"cs": {"ticker": t}} for t in ("SPX", "AAPL", "RUT", "XLF")]
    out = strategy_map.build(None, {"rows": rows}, {}, "SPX")
    assert out["status"] == "index" and "Index map" in out["why"]
    assert out["tickers"] == ["AAPL", "XLF"] and out["indexes"] == ["SPX", "RUT"]
    assert strategy_map.is_index("^spx") and not strategy_map.is_index("SPY")


# ---------------------------------------------------------------- 5. Ideas staleness and ETA
def test_ideas_built_before_the_last_session_are_stale():
    now = datetime(2026, 12, 8, 21, 30, tzinfo=UTC)   # Tue 16:30 ET: Tuesday's session has finished
    assert stocks_api.built_freshness("2026-12-08T15:45:00-05:00", now=now)["stale"] is False
    old = stocks_api.built_freshness("2026-12-07T15:45:00-05:00", now=now)
    assert old["stale"] is True and old["last_session"] == "2026-12-08"
    assert stocks_api.built_freshness(None, restored=True, now=now)["stale"] is True
    assert stocks_api.built_freshness(None, restored=False, now=now)["stale"] is False


def test_find_eta_counts_the_rest_of_this_stage_and_the_next():
    typ = {"scan": 600.0, "structures": 400.0}
    assert stocks_api.eta_secs("scan", 0.5, typ) == 700
    assert stocks_api.eta_secs("structures", 0.25, typ) == 300
    assert stocks_api.eta_secs("queued", 0, typ) == 1000
    assert stocks_api.eta_secs("done", 1, typ) is None
