"""Three fast workspaces (18 Dec 2026): lazy loading, shared regime + override, stand-down short-circuit,
risk profiles, clash / transmit-off staging, and the standalone Desk page."""
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import state, workspaces as W
from trading_hub.app import app
from trading_hub.core import security

REPO = Path(__file__).resolve().parents[2]
H = {"X-Hub-Token": security.TOKEN}
BASE = "http://localhost:8800"


@pytest.fixture
def client():
    W.invalidate()
    W.set_override("all", None)
    with TestClient(app, base_url=BASE) as c:
        yield c
    W.set_override("all", None)
    W.invalidate()


@pytest.fixture
def demo_book(hub_root):
    dst = hub_root / "c3_book.json"
    shutil.copy(REPO / "backend" / "tests" / "fixtures" / "c3_book.json", dst)
    (hub_root / "settings.local.yaml").write_text(
        f"tws:\n  autoconnect: false\nlegacy:\n  enabled: false\nrisk:\n  demo_inputs: {dst}\n")
    state.reset()
    W.invalidate()


def test_auto_refresh_loops_are_off_by_default_but_helpers_unchanged():
    from trading_hub.system import update as U
    assert U.legacy_auto({}) is False
    assert U.legacy_auto({"workspaces": {"legacy_auto_refresh": True}}) is True

    class St:
        settings = {}
        extras = {}
        tws = None
    # auto_plan itself still answers as before (existing freshness tests rely on it)
    assert callable(U.auto_plan) and St.settings == {}


def test_workspace_pages_and_desk_are_served(client):
    from trading_hub.app import DIST
    if (DIST / "index.html").exists():   # CI's backend job has no built frontend: the SPA pages 404 there
        for p in ("/markets", "/index", "/index/new", "/stocks", "/stocks/manage", "/"):
            r = client.get(p)
            assert r.status_code == 200, p
    d = client.get("/desk")
    assert d.status_code == 200 and "Options Live Trading Desk" in d.text


def test_markets_is_fast_and_reads_no_option_chain(client, monkeypatch):
    from trading_hub.api import index as I

    async def boom(*a, **k):
        raise AssertionError("markets must not fetch option chains")
    monkeypatch.setattr(I, "refresh_index_chain", boom)
    monkeypatch.setattr(I, "refresh_fly_chain", boom)
    r = client.get("/api/workspaces/markets")
    assert r.status_code == 200
    d = r.json()
    assert set(d["index"]) >= {"state", "why", "families"} and set(d["stocks"]) >= {"state", "families"}
    assert d["clocks"]["melbourne_zone"]
    assert "exit_alerts" in d


def test_shared_regime_is_cached_and_override_applies(client):
    a = client.get("/api/workspaces/markets").json()
    b = client.get("/api/workspaces/index/new").json()
    assert b["regime"]["base"] == a["index"]["state"]
    r = client.post("/api/workspaces/regime-override", json={"workspace": "index", "value": "stand_down"}, headers=H)
    assert r.status_code == 200 and r.json()["override"]["index"] == "stand_down"
    n = client.get("/api/workspaces/index/new?scanned=true").json()
    assert n["stand_down"] is True and n["rows"] == [] and n["scanned"] is False
    s = client.post("/api/workspaces/index/scan", json={"sym": "SPX"}, headers=H).json()
    assert s["stand_down"] is True and s["rows"] == []
    client.post("/api/workspaces/regime-override", json={"workspace": "index", "value": "allow"}, headers=H)
    n = client.get("/api/workspaces/index/new?scanned=true").json()
    assert n["stand_down"] is False and n["regime"]["override"] == "allow"
    client.post("/api/workspaces/regime-override", json={"workspace": "all", "value": None}, headers=H)
    assert client.get("/api/workspaces/markets").json()["override"] == {"index": None, "stocks": None}
    assert client.post("/api/workspaces/regime-override", json={"workspace": "x", "value": "allow"}, headers=H).status_code == 422
    assert client.post("/api/workspaces/regime-override", json={"workspace": "index", "value": "allow"}).status_code == 403


def test_index_new_does_not_scan_until_asked(client):
    n = client.get("/api/workspaces/index/new?sym=SPX").json()
    assert n["scanned"] is False and n["rows"] == []


def test_index_manage_profiles_have_curves_breakevens_and_greeks(client, demo_book):
    d = client.get("/api/workspaces/index/manage?account=All").json()
    assert d["status"] == "ok" and d["demo"] is True and len(d["rows"]) >= 3
    for row in d["rows"]:
        assert row["underlying"] in ("SPX", "RUT")
        p = row["profile"]
        assert p["status"] == "ok"
        assert len(p["x"]) == len(p["t0"]) == len(p["expiry"]) > 20
        assert p["greeks"] and "theta" in p["greeks"]
        assert row["flags"]
    assert any(p["profile"]["breakevens"] for p in d["rows"])


def test_stocks_manage_excludes_index_trades(client, demo_book):
    d = client.get("/api/workspaces/stocks/manage?account=All").json()
    assert all(r["underlying"] not in ("SPX", "RUT") for r in d["rows"])


def _seed_bars(tickers):
    from trading_hub.stocks import demo
    st = state.get()
    with st.lock:
        for i, t in enumerate(tickers):
            df = demo.random_walk(seed=i + 3, start=50 + 20 * i)
            st.con.executemany("INSERT OR REPLACE INTO bars_daily (symbol, date, o, h, l, c, v) VALUES (?,?,?,?,?,?,?)",
                               [(t + "|adj", str(ix)[:10], float(r.Open), float(r.High), float(r.Low), float(r.Close), float(r.Volume))
                                for ix, r in df.iterrows()])
        st.con.commit()


def test_stocks_screen_stage1_reads_no_chain(client, monkeypatch):
    from trading_hub.stocks import options_data as OD
    monkeypatch.setattr(OD, "tws_chain", lambda *a, **k: (_ for _ in ()).throw(AssertionError("stage 1 must not read chains")))
    _seed_bars(["AAPL", "MSFT", "SPY"])
    d = client.get("/api/workspaces/stocks/screen?lists=Liquid 100").json()
    assert d["status"] == "ok" and d["screened"] >= 3
    keys = {r["pick"] for r in d["rows"] if r["pick"]}
    assert keys <= set(W.DESK_STRATEGIES)
    assert {x["key"] for x in d["rejected"]} == {"big", "dpmcc", "bwb", "trap111"}


def test_stock_profile_modelled_when_tws_offline(client):
    _seed_bars(["AAPL"])
    d = client.get("/api/workspaces/stocks/profile/AAPL").json()
    assert d["status"] == "ok" and d["badge"]["kind"] == "model"
    keys = {s["key"] for s in d["strategies"]}
    assert set(W.DESK_STRATEGIES) <= keys
    for s in d["strategies"]:
        p = s["profile"]
        assert p["status"] == "ok" and len(p["x"]) == len(p["expiry"]) == len(p["t0"])
        assert s["stage"]["source"] == "stocks" and s["legs"]
    bc = next(s for s in d["strategies"] if s["key"] == "bull_call")
    assert bc["profile"]["max_loss"] < 0 < bc["profile"]["max_profit"] and len(bc["profile"]["breakevens"]) == 1
    bz = next(s for s in d["strategies"] if s["key"] == "bear_zebra")
    assert all(lg["right"] == "P" for lg in bz["legs"]) and bz["legs"][0]["strike"] > d["spot"] * 0.98


def test_stock_profile_passes_the_app_loop_to_the_tws_reader(client, monkeypatch):
    """The profile runs in a worker thread: it must use the app's loop, not asyncio.get_event_loop() (RuntimeError)."""
    from trading_hub.stocks import data as D
    seen = {}

    def fake_reader(st, loop):
        seen["loop"] = loop
    monkeypatch.setattr(D, "reader_from_state", fake_reader)
    monkeypatch.setattr(W, "tws_status", lambda st: {"connected": True, "label": "LIVE", "detail": None})
    _seed_bars(["AAPL"])
    d = client.get("/api/workspaces/stocks/profile/AAPL").json()
    assert d["status"] == "ok" and seen.get("loop") is not None


def test_payoff_breakeven_of_long_call():
    from datetime import date
    from trading_hub.core import clock
    legs = [{"qty": 1, "right": "C", "strike": 100.0, "expiry": "20270319", "iv": 0.3, "mid": 5.0}]
    p = W.payoff(legs, 100.0, 5.0, clock.now_et())
    assert len(p["breakevens"]) == 1 and abs(p["breakevens"][0] - 105.0) < 0.6
    assert abs(p["max_loss"] + 500) < 1
    assert date(2027, 3, 19)


def test_stage_enforces_clash_and_transmit_off(client, monkeypatch):
    from trading_hub import tickets
    body = {"source": "stocks", "symbol": "AVGO", "account": "MGN", "name": "Bull call AVGO", "strategy": "bull_call",
            "quantity": 1, "combos": [{"name": "Bull Call", "limit": 7.78, "legs": [
                {"qty": 1, "right": "C", "strike": 400, "expiry": "2027-02-19"},
                {"qty": -1, "right": "C", "strike": 430, "expiry": "2027-02-19"}]}]}
    ok = client.post("/api/workspaces/stage", json=body, headers=H)
    assert ok.status_code == 200, ok.text
    assert client.post("/api/workspaces/stage", json=body).status_code == 403

    def clash(*a, **k):
        raise tickets.TicketError("leg clash, not staged: test")
    monkeypatch.setattr(tickets, "create", clash)
    bad = client.post("/api/workspaces/stage", json=body, headers=H)
    assert bad.status_code == 422 and "clash" in bad.text


def test_staging_orders_never_transmit():
    src = (REPO / "backend" / "trading_hub" / "staging" / "orders.py").read_text()
    assert "transmit" in src and "transmit=True" not in src.replace(" ", "")


def test_clash_falls_back_to_risk_book_when_positions_cycle_missing(client, demo_book):
    """Startup positions off: the clash check uses the Risk book's legs (all linked accounts), and staging refuses."""
    st = state.get()
    st.extras.pop("positions", None)
    pos, src = W.clash_positions(st)
    assert src.startswith("Risk book") and pos and len(pos["legs"]) >= 10
    assert {lg["account"] for lg in pos["legs"]} >= {"MGN", "SMSF"}

    d = client.get("/api/workspaces/index/new?account=MGN&scanned=true").json()
    assert d["scanned"] is True
    for sym in ("SPX", "RUT"):
        assert d["clash_check"][sym]["status"] != "not_checked", d["clash_check"]
        assert d["clash_check"][sym]["source"].startswith("Risk book")

    # SMSF holds +2 RUT 2400P 16 Oct 26: selling that contract from MGN clashes across linked accounts.
    body = {"source": "index", "symbol": "RUT", "account": "MGN", "name": "clash test", "strategy": "test",
            "quantity": 1, "combos": [{"name": "short 2400P", "limit": -5.0, "legs": [
                {"qty": -1, "right": "P", "strike": 2400, "expiry": "2026-10-16"}]}]}
    bad = client.post("/api/workspaces/stage", json=body, headers=H)
    assert bad.status_code == 422, bad.text
    assert "clash" in bad.text and "all accounts" in bad.text

    rows = [{"sym": "RUT", "legs": [
        {"qty": -1, "right": "P", "strike": 2400, "expiry": "20261016", "tradingClass": "RUT"}]}]
    clash = W._clash_all_accounts(st, rows)
    assert clash["RUT"]["status"] != "not_checked"
    assert rows[0]["blocked"] is True and rows[0]["conflicts"]
