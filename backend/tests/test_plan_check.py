"""Desk-page plan check (13 Dec 2026): a plan copied from the study page is checked against the hub's own rules."""
from __future__ import annotations

import json
from datetime import date

from trading_hub.desk import plan_check as PC

TODAY = date(2026, 12, 14)
GATES_OK = {"ts": {"name": "VIX/VIX3M", "value": 0.85, "ok": True, "rule": "< 0.90"},
            "front": {"name": "VIX9D/VIX", "value": 0.92, "ok": True, "rule": "< 0.96"}}
GATES_BAD = {"ts": {"name": "VIX/VIX3M", "value": 0.95, "ok": False, "rule": "< 0.90"},
             "front": {"name": "VIX9D/VIX", "value": 0.92, "ok": True, "rule": "< 0.96"}}
GO = {"state": "go", "label": "GO · A14", "why": "Passes: A14."}


def _plan(strat="jade", sym="AAPL", acct="MGN", legs=None, **kw):
    legs = legs if legs is not None else [
        {"qty": -1, "right": "P", "strike": 332.5, "expiry": "2027-01-29"},
        {"qty": -1, "right": "C", "strike": 367.5, "expiry": "2027-01-29"},
        {"qty": 1, "right": "C", "strike": 377.5, "expiry": "2027-01-29"}]
    return {"kind": "desk-plan", "v": 1, "sym": sym, "strat": strat, "acct": acct, "legs": legs,
            "gates": {"vix": 15.0, "vix3m": 17.5, "vix9d": 14.0}, **kw}


def _run(plan, gates=GATES_OK, verdict=GO, events=None):
    ev = events if events is not None else {"AAPL": {"earnings": "2027-02-03", "earnings_unknown": False}}
    return PC.check(plan, gates=gates, verdict=verdict, settings={}, events=ev, today=TODAY)


def _row(out, name):
    return next(r for r in out["rows"] if r["check"] == name)


def test_jade_on_a_stock_passes_when_gates_pass():
    out = _run(_plan())
    assert out["status"] == "pass", out
    assert _row(out, "hub rule")["status"] == "pass"
    assert "VIX/VIX3M 0.857" in _row(out, "gates")["text"]      # the page's typed values are shown next to the hub's


def test_jade_fails_when_a_hub_gate_fails():
    out = _run(_plan(), gates=GATES_BAD)
    assert out["status"] == "fail" and _row(out, "gates")["status"] == "fail"


def test_missing_gates_are_missing_never_pass():
    out = _run(_plan(), gates=None)
    assert _row(out, "gates")["status"] == "missing" and out["status"] == "missing"


def test_rejected_strategies_fail():
    for k in ("big", "dpmcc", "bwb", "trap111"):
        out = _run(_plan(strat=k))
        assert out["status"] == "fail" and "REJECTED" in _row(out, "hub rule")["text"]


def test_jade_on_an_index_is_not_a_hub_rule():
    out = _run(_plan(sym="SPX"))
    assert _row(out, "hub rule")["status"] == "fail"


def test_untested_strategy_warns_study_only():
    legs = [{"qty": -1, "right": "C", "strike": 345, "expiry": "2027-02-12"}, {"qty": 1, "right": "C", "strike": 345, "expiry": "2027-03-19"}]
    out = _run(_plan(strat="fri6090_cal", legs=legs))
    assert out["status"] == "warn" and "Not a hub rule" in _row(out, "hub rule")["text"]
    # an ungated strategy is not failed by a failing gate
    out2 = _run(_plan(strat="fri6090_cal", legs=legs), gates=GATES_BAD)
    assert _row(out2, "gates")["status"] == "warn"


def test_smsf_blocks_index_call_calendar_and_checks_jade():
    legs = [{"qty": -1, "right": "C", "strike": 6900, "expiry": "2027-02-12"}, {"qty": 1, "right": "C", "strike": 6900, "expiry": "2027-03-19"}]
    out = _run(_plan(strat="fri6090_cal", sym="SPX", acct="SMSF", legs=legs))
    assert _row(out, "smsf")["status"] == "fail" and out["status"] == "fail"
    out2 = _run(_plan(acct="SMSF"))
    assert _row(out2, "smsf")["status"] == "warn"                 # IBKR order preview is the final word
    assert not any(r["check"] == "smsf" for r in _run(_plan())["rows"])   # MGN: no SMSF row


def test_earnings_before_short_expiry_warns_and_unknown_is_missing():
    out = _run(_plan(), events={"AAPL": {"earnings": "2027-01-20", "earnings_unknown": False}})
    assert _row(out, "earnings")["status"] == "warn"
    out2 = _run(_plan(), events={})
    assert _row(out2, "earnings")["status"] == "missing"


def test_day_verdict_is_context_and_a_stop_warns():
    assert _row(_run(_plan()), "day")["status"] == "info"
    stop = _run(_plan(), verdict={"state": "stop", "label": "STOP · TWS disconnected"})
    assert _row(stop, "day")["status"] == "warn"
    assert _row(_run(_plan(), verdict=None), "day")["status"] == "missing"


def test_pasted_text_with_extra_words_parses_and_bad_input_is_an_error():
    txt = "Copied from the desk page:\n" + json.dumps(_plan()) + "\n"
    assert _run(txt)["status"] == "pass"
    for bad in ("", "hello", "{not json}", json.dumps({"kind": "other"}), json.dumps(_plan(legs=[{"qty": 1, "right": "X"}]))):
        out = _run(bad)
        assert out["status"] == "error" and out["rows"][0]["status"] == "fail"


def test_expired_leg_fails():
    legs = [{"qty": -1, "right": "P", "strike": 330, "expiry": "2026-12-11"}]
    assert _row(_run(_plan(strat="wheel", legs=legs)), "legs")["status"] == "fail"


def test_route_requires_token_and_checks():
    from fastapi.testclient import TestClient
    from trading_hub.app import app
    from trading_hub.core import security
    c = TestClient(app, base_url="http://localhost:8800")
    assert c.post("/api/desk/plan-check", json={"plan": _plan()}).status_code == 403
    r = c.post("/api/desk/plan-check", json={"plan": json.dumps(_plan())}, headers={"X-Hub-Token": security.TOKEN})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in ("pass", "fail", "warn", "missing") and body["rows"][0]["check"] == "format"


def test_no_trade_plan_is_info_and_zero_lots_warns():
    out = _run(_plan(strat="standdown", legs=[]))
    assert out["status"] == "info"
    z = _run(_plan(est={"zero_lots": True}))
    assert _row(z, "size")["status"] == "warn" and z["status"] == "warn"


def test_desk_page_cors_only_for_file_pages_and_market_gets(hub_root):
    """The desk page (file://, Origin: null) may read a few market GETs; websites and the token route never."""
    from fastapi.testclient import TestClient
    from trading_hub.app import app
    with TestClient(app, base_url="http://localhost:8800") as c:
        null = {"Origin": "null"}
        for path in ("/api/health", "/api/market/vix-conditions", "/api/stocks/iv?ticker=AAPL"):
            assert c.get(path, headers=null).headers.get("access-control-allow-origin") == "null", path
        assert "access-control-allow-origin" not in c.get("/api/health", headers={"Origin": "https://evil.example"}).headers
        assert "access-control-allow-origin" not in c.get("/api/health").headers
        # a kept (cached) answer must not carry the header to the next caller
        assert "access-control-allow-origin" not in c.get("/api/market/vix-conditions", headers={"Origin": "https://evil.example"}).headers
        for path in ("/api/shell", "/api/positions", "/api/market/watchlist"):
            assert "access-control-allow-origin" not in c.get(path, headers=null).headers, path


def test_stale_spot_warns_with_the_hubs_own_session_count():
    from datetime import datetime
    from trading_hub.core.clock import ET
    now = datetime(2026, 12, 14, 10, 0, tzinfo=ET)        # Mon before the close: last completed session = Fri 11 Dec
    def run(p):
        return PC.check(p, gates=GATES_OK, verdict=GO, settings={}, events={"AAPL": {"earnings": "2027-02-03",
                        "earnings_unknown": False}}, today=TODAY, now=now)
    out = run(_plan(spot_bar="2026-12-09", stale_sessions=7))     # the page's count is ignored when a bar date is sent
    assert out["status"] == "warn"
    row = _row(out, "spot")
    assert row["status"] == "warn" and "2026-12-09" in row["text"] and "2 session(s) behind" in row["text"]
    fresh = run(_plan(spot_bar="2026-12-11", stale_sessions=0))
    assert fresh["status"] == "pass" and not any(r["check"] == "spot" for r in fresh["rows"])
    no_bar = run(_plan(stale_sessions=3))                         # old page copy without a bar date: use its count
    assert "3 session(s) behind" in _row(no_bar, "spot")["text"]
    assert not any(r["check"] == "spot" for r in run(_plan())["rows"])
