"""18 Dec 2026 (MU degenerate builds): legs must never collapse onto the same contract or expiry."""
from datetime import date, timedelta

import pandas as pd
import pytest

from fastapi.testclient import TestClient

from trading_hub import state, tickets, workspaces as W
from trading_hub.app import app
from trading_hub.core import db, security


@pytest.fixture(autouse=True)
def no_background_heads_refresh(monkeypatch):
    """stock_profile reads the decision snapshot, which reads /api/desk/heads and starts a background heads.refresh
    thread holding heads._lock; left running it makes test_desk_heads (next alphabetically) see {"running": True}."""
    from trading_hub.api import desk
    monkeypatch.setattr(desk, "_refresh_bg", lambda: None)
    yield
    from trading_hub.desk import heads
    import time
    t0 = time.time()
    while heads.running() and time.time() - t0 < 10:
        time.sleep(0.05)


@pytest.fixture
def client():
    W.invalidate()
    with TestClient(app, base_url="http://localhost:8800") as c:
        yield c
    W.invalidate()


@pytest.fixture
def con():
    c = db.open_db(":memory:")
    yield c
    c.close()
from trading_hub.core import clock
from trading_hub.staging import orders


def _friday_after(d: date, days: int) -> date:
    x = d + timedelta(days=days)
    while x.weekday() != 4:
        x += timedelta(days=1)
    return x


def _chain(spot, strikes, dtes, today):
    exps = {}
    for dte in dtes:
        e = (today + timedelta(days=dte)).isoformat()   # distinct dates, not snapped to one Friday
        rows = lambda: [{"strike": float(k), "mid": max(0.5, abs(spot - k) * 0.1 + 5), "bid": 1.0, "ask": 2.0,
                         "iv": 0.6, "delta": 0.3} for k in strikes]
        exps[e] = {"dte": dte, "calls": rows(), "puts": rows()}
    return {"ticker": "MU", "spot": spot, "source": "TWS (test)", "expiries": exps, "notes": []}


def _seed(ticker, scale=1.0):
    from trading_hub.stocks import demo
    st = state.get()
    with st.lock:
        df = demo.random_walk(seed=5, start=100)
        for c in ("Open", "High", "Low", "Close"):
            df[c] = df[c] * scale / float(df["Close"].iloc[-1])
        st.con.executemany("INSERT OR REPLACE INTO bars_daily (symbol, date, o, h, l, c, v) VALUES (?,?,?,?,?,?,?)",
                           [(ticker + "|adj", str(ix)[:10], float(r.Open), float(r.High), float(r.Low), float(r.Close), float(r.Volume))
                            for ix, r in df.iterrows()])


def _live(monkeypatch, chain_factory, seen):
    from trading_hub.stocks import data as D
    from trading_hub.stocks import options_data as OD

    def fake_chain(ticker, settings, reader, spot, classes=None, stats=None, hv=None):
        seen.update(settings=settings, hv=hv)
        return chain_factory(spot)
    monkeypatch.setattr(D, "reader_from_state", lambda st, loop: object())
    monkeypatch.setattr(OD, "tws_chain", fake_chain)
    monkeypatch.setattr(W, "tws_status", lambda st: {"connected": True, "label": "LIVE", "detail": None})


def _dupes(legs):
    keys = [(str(l["expiry"]).replace("-", "")[:8], float(l["strike"]), l["right"]) for l in legs]
    return len(keys) != len(set(keys))


def test_mu_narrow_chain_never_emits_collapsed_legs(client, monkeypatch):
    _seed("MU", 859.81)
    today = clock.us_date()
    seen = {}
    # the MU screenshot chain: strikes only 730..900, expiries ~30 and ~60 DTE (no ~14 DTE)
    _live(monkeypatch, lambda spot: _chain(spot, [730, 770, 790, 810, 830, 850, 860, 880, 900], [30, 60], today), seen)
    d = W.stock_profile(state.get(), "MU", None, "MGN", "auto", object())
    assert d["badge"]["kind"] == "live"
    assert seen["hv"], "stock_profile must pass hv so the TWS chain uses delta-target strikes"
    buckets = (seen["settings"].get("options") or {}).get("expiry_buckets") or {}
    assert "itm_leaps" in buckets and "itm_short" in buckets and "desk_short" in buckets
    by = {s["key"]: s for s in d["strategies"]}
    for s in d["strategies"]:
        if not s["unavailable"]:
            assert not _dupes(s["legs"]), s["key"]
            assert W.structure_problem(s["key"], s["legs"]) is None, s["key"]
    # strategies whose legs would have collapsed are marked unavailable, never shown as a real trade
    assert any(s["unavailable"] for s in d["strategies"])
    cf = by["calfly"]
    if not cf["unavailable"]:
        exps = sorted({l["expiry"] for l in cf["legs"]})
        assert len(exps) == 2


def test_mu_full_chain_builds_real_structures(client, monkeypatch):
    _seed("MU", 859.81)
    today = clock.us_date()
    seen = {}
    strikes = list(range(500, 1400, 10))
    _live(monkeypatch, lambda spot: _chain(spot, strikes, [15, 18, 32, 60, 130, 320], today), seen)
    d = W.stock_profile(state.get(), "MU", None, "MGN", "auto", object())
    for s in d["strategies"]:
        assert not s["unavailable"], (s["key"], s["unavailable_why"], s["legs"])
        assert not _dupes(s["legs"]), (s["key"], s["legs"])
    cf = next(s for s in d["strategies"] if s["key"] == "calfly")
    if not cf["unavailable"]:
        assert len({l["expiry"] for l in cf["legs"]}) == 2


def test_structure_problem_catches_screenshot_builds():
    L = lambda q, r, k, e: {"qty": q, "right": r, "strike": k, "expiry": e}
    assert W.structure_problem("back_ratio", [L(-1, "C", 900, "20270122"), L(2, "C", 900, "20270122")])
    assert W.structure_problem("jade", [L(-1, "P", 730, "20270219"), L(-1, "C", 900, "20270219"), L(1, "C", 900, "20270219")])
    assert W.structure_problem("bear_zebra", [L(2, "P", 900, "20270122"), L(-1, "P", 900, "20270122")])
    assert W.structure_problem("calfly", [L(-1, "C", 900, "20270122"), L(1, "C", 900, "20270122"),
                                          L(-1, "P", 790, "20270122"), L(1, "P", 790, "20270122")])
    assert W.structure_problem("calfly", [L(-1, "C", 900, "20270108"), L(1, "C", 900, "20270122"),
                                          L(-1, "P", 790, "20270108"), L(1, "P", 790, "20270122")]) is None
    assert W.structure_problem("back_ratio", [L(-1, "C", 880, "20270122"), L(2, "C", 950, "20270122")]) is None
    assert W.structure_problem("bull_zebra", [L(2, "C", 800, "20270122"), L(-1, "C", 860, "20270122")]) is None


def test_stage_refuses_degenerate_stock_build(client):
    body = {"source": "stocks", "symbol": "MU", "account": "MGN", "strategy": "back_ratio", "quantity": 1,
            "price_source": "LIVE", "name": "Call Back-Ratio Hedge MU",
            "combos": [{"name": "Call Back-Ratio Hedge", "limit": 1.0, "legs": [
                {"qty": -1, "right": "C", "strike": 900, "expiry": "2027-01-22"},
                {"qty": 2, "right": "C", "strike": 900, "expiry": "2027-01-22"}]}]}
    r = client.post("/api/workspaces/stage", json=body, headers={"X-Hub-Token": security.TOKEN})
    assert r.status_code == 422 and ("same contract" in r.text or "Unavailable" in r.text)


def test_tickets_reject_duplicate_contract_legs(con):
    from datetime import datetime
    from trading_hub.core import clock as C
    now = datetime(2026, 12, 2, 15, 0, tzinfo=C.ET)
    on = {"staging": {"enabled": True}}
    b = {"source": "stocks", "symbol": "MU", "account": "MGN", "name": "x", "strategy": "back_ratio", "quantity": 1,
         "combos": [{"name": "br", "limit": 1.0, "legs": [
             {"qty": -1, "right": "C", "strike": 900, "expiry": "20270122"},
             {"qty": 2, "right": "C", "strike": 900, "expiry": "2027-01-22"}]}]}
    with pytest.raises(tickets.TicketError, match="same contract"):
        tickets.create(con, on, b, now)


def test_bag_spec_rejects_duplicate_conid():
    legs = [orders.ComboLegSpec(conId=111, ratio=1, action="SELL", exchange="SMART", tradingClass="MU"),
            orders.ComboLegSpec(conId=111, ratio=2, action="BUY", exchange="SMART", tradingClass="MU")]
    with pytest.raises(ValueError, match="duplicate conId"):
        orders.BagOrderSpec(name="br", symbol="MU", legs=legs, quantity=1, limit_price=1.0, account="DU1", exchange="SMART")
    ok = [orders.ComboLegSpec(conId=111, ratio=1, action="SELL", exchange="SMART", tradingClass="MU"),
          orders.ComboLegSpec(conId=112, ratio=2, action="BUY", exchange="SMART", tradingClass="MU")]
    assert orders.BagOrderSpec(name="br", symbol="MU", legs=ok, quantity=1, limit_price=1.0, account="DU1", exchange="SMART")


def test_board_impossible_rejects_duplicate_legs():
    from trading_hub.index import board
    legs = [{"qty": -1, "right": "C", "strike": 6000, "expiry": "20270115"},
            {"qty": 2, "right": "C", "strike": 6000, "expiry": "20270115"}]
    assert "same contract" in board.impossible("a14", legs, {"max_loss": 900.0, "pop": 0.6})


def test_a14_next_id_rejects_non_monotonic_strikes(monkeypatch):
    from trading_hub.index import a14
    monkeypatch.setattr(a14, "rule_strikes", lambda *a, **k: (5000.0, 5000.0, 4900.0))
    import inspect
    assert "K[2] < K[1] < K[0]" in inspect.getsource(a14.next_id)


def test_smsf_put_calendar_avoids_every_fly_put_strike():
    import inspect
    from trading_hub.index.fly import structures as FS
    src = inspect.getsource(FS.build_one)
    assert 'fly_strikes=(float(upper["strike"]), float(short_p["strike"]), float(low["strike"]))' in src
    src2 = inspect.getsource(FS._smsf_put_calendar_best)
    assert "fly_strikes" in src2
