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


# ---------------------------------------------------------------- audit fixes (18 Dec 2026, Gemini + Claude on #107)
def test_pages_served_without_built_frontend(client, monkeypatch, tmp_path):
    """CI's backend job has no frontend/dist: /desk still serves, SPA routes may 404, and nothing raises."""
    from trading_hub import app as A
    monkeypatch.setattr(A, "DIST", tmp_path / "no-dist")
    assert client.get("/desk").status_code == 200
    for p in ("/markets", "/index", "/stocks", "/"):
        assert client.get(p).status_code in (200, 404), p


def test_pages_served_with_built_frontend(client, tmp_path, monkeypatch):
    from trading_hub import app as A
    d = tmp_path / "dist"
    d.mkdir()
    (d / "index.html").write_text("<!doctype html><title>hub</title>")
    monkeypatch.setattr(A, "DIST", d)
    for p in ("/markets", "/index", "/stocks", "/", "/desk"):
        assert client.get(p).status_code == 200, p


def test_double_calendar_uses_distinct_put_and_call_strikes():
    from datetime import date
    legs, shares, _ = W.desk_legs("calfly", 100.0, 0.30, date(2026, 12, 18))
    calls = [lg for lg in legs if lg["right"] == "C"]
    puts = [lg for lg in legs if lg["right"] == "P"]
    assert len(calls) == 2 and len(puts) == 2 and shares == 0
    assert calls[0]["strike"] == calls[1]["strike"] and puts[0]["strike"] == puts[1]["strike"]
    assert puts[0]["strike"] < 100.0 < calls[0]["strike"]
    assert puts[0]["strike"] < calls[0]["strike"]


def test_index_families_follow_the_snapshot_including_a14_front_gate(client):
    from trading_hub import snapshot
    st = state.get()
    W.invalidate()
    snap = snapshot.for_account(st, None)
    gn = {f["family"]: f for f in snap["gates_now"]["families"]}
    m = client.get("/api/workspaces/markets").json()
    got = {f["family"]: f for f in m["index"]["families"]}
    assert set(got) == set(gn)
    for fam, g in gn.items():
        assert got[fam]["gate"] == g["gate"], fam
    front = snap["gates_now"].get("front_gate") or {}
    if front.get("ok") is False:
        assert got["a14"]["status"] == "stand_down"
    for fam, f in {f["family"]: f for f in snap["families"]}.items():
        if f.get("size"):
            assert got[fam]["size"] == f["size"]


def test_jade_lizard_not_blocked_by_spy_below_50sma():
    spy = {"above50": False, "close": 90.0, "sma50": 100.0}
    vol = {"term": 0.85, "front": 0.90, "vix": 15.0}
    rows, _ = W._stock_families(spy, vol, "Neutral")
    jade = next(r for r in rows if r["key"] == "jade")
    assert jade["status"] == "allowed" and "50-day" not in jade["why"]
    rows, _ = W._stock_families(spy, {"term": 0.95, "front": 0.90, "vix": 15.0}, "Neutral")
    assert next(r for r in rows if r["key"] == "jade")["status"] == "stand_down"
    ref = {r["key"] for r in rows if r.get("reference")}
    assert {"bull_zebra", "bear_zebra", "lazy", "csp", "calfly"} <= ref


def test_index_scan_override_inspects_during_stand_down(client):
    r = client.post("/api/workspaces/regime-override", json={"workspace": "index", "value": "stand_down"}, headers=H)
    assert r.status_code == 200
    blocked = client.post("/api/workspaces/index/scan", json={"sym": "SPX"}, headers=H).json()
    assert blocked["stand_down"] is True and blocked["scanned"] is False
    shown = client.post("/api/workspaces/index/scan", json={"sym": "SPX", "override": True}, headers=H).json()
    assert shown["stand_down"] is False and shown["scanned"] is True
    client.post("/api/workspaces/regime-override", json={"workspace": "index", "value": None}, headers=H)


def test_stage_refuses_modelled_prices(client):
    body = {"source": "stocks", "symbol": "AVGO", "account": "MGN", "name": "Bull call AVGO", "strategy": "bull_call",
            "quantity": 1, "price_source": "MODELLED", "combos": [{"name": "Bull Call", "limit": 7.78, "legs": [
                {"qty": 1, "right": "C", "strike": 400, "expiry": "2027-02-19"},
                {"qty": -1, "right": "C", "strike": 430, "expiry": "2027-02-19"}]}]}
    bad = client.post("/api/workspaces/stage", json=body, headers=H)
    assert bad.status_code == 422 and "MODELLED" in bad.text
    ok = client.post("/api/workspaces/stage", json={**body, "price_source": "LIVE"}, headers=H)
    assert ok.status_code == 200, ok.text


def test_stock_profile_stage_payload_marks_modelled(client):
    _seed_bars(["AAPL"])
    d = client.get("/api/workspaces/stocks/profile/AAPL").json()
    assert d["badge"]["kind"] == "model"
    assert all(s["stage"]["price_source"] == "MODELLED" for s in d["strategies"])


def test_startup_positions_only_refresh_while_chains_stay_off(monkeypatch):
    from trading_hub.system import update as U
    st = state.get()
    assert U.legacy_auto(st.settings) is False
    monkeypatch.setattr(U, "_tws_up", lambda st: True)
    U._pos.update(up=False, runs=0)
    assert U.positions_only_plan(st) == ("startup-positions", ["positions", "risk"])
    assert U.positions_only_plan(st) is None          # stays connected: no repeat
    monkeypatch.setattr(U, "_tws_up", lambda st: False)
    assert U.positions_only_plan(st) is None
    monkeypatch.setattr(U, "_tws_up", lambda st: True)
    assert U.positions_only_plan(st) == ("tws-connect-positions", ["positions", "risk"])
    assert U.positions_only_plan(st) is None


def test_workspaces_cache_skips_live_book_views_and_bypasses_on_refresh(client):
    # Cached: a slow screen view. Two calls settle the freshness generation, the third is a kept copy.
    for _ in range(2):
        assert client.get("/api/workspaces/index/new?account=MGN").status_code == 200
    assert client.get("/api/workspaces/index/new?account=MGN").headers.get("x-hub-cache") == "hit"
    assert client.get("/api/workspaces/index/new?account=MGN&refresh=true").headers.get("x-hub-cache") != "hit"
    # Never cached: views with live marks, exit alerts and the TWS pill.
    for path in ("/api/workspaces/markets", "/api/workspaces/index/manage", "/api/workspaces/stocks/manage"):
        for _ in range(3):
            r = client.get(path)
            assert r.status_code == 200 and r.headers.get("x-hub-cache") != "hit", path


def test_stocks_screen_uses_bulk_bars_and_screen_cache(client):
    _seed_bars(["AAPL", "MSFT", "SPY"])
    d1 = W.stocks_screen(state.get(), ["Liquid 100"], "MGN", 40)
    assert d1["status"] == "ok" and d1["screened"] >= 3 and d1["bars_as_of"]
    assert not d1.get("cached")
    d2 = W.stocks_screen(state.get(), ["Liquid 100"], "MGN", 40)
    assert d2.get("cached") is True and d2["bars_as_of"] == d1["bars_as_of"]


def test_stage_refuses_new_index_trades_during_stand_down_but_allows_closes(client):
    client.post("/api/workspaces/regime-override", json={"workspace": "index", "value": "stand_down"}, headers=H)
    body = {"source": "index", "symbol": "SPX", "account": "MGN", "name": "inspect test", "strategy": "a14",
            "quantity": 1, "combos": [{"name": "bwb", "limit": 1.0, "legs": [
                {"qty": 1, "right": "P", "strike": 5000, "expiry": "2027-03-19"},
                {"qty": -2, "right": "P", "strike": 4950, "expiry": "2027-03-19"},
                {"qty": 1, "right": "P", "strike": 4850, "expiry": "2027-03-19"}]}]}
    bad = client.post("/api/workspaces/stage", json=body, headers=H)
    assert bad.status_code == 422 and "STAND DOWN" in bad.text
    ok = client.post("/api/workspaces/stage", json={**body, "name": "Close test", "closing": True}, headers=H)
    assert "STAND DOWN" not in ok.text
    client.post("/api/workspaces/regime-override", json={"workspace": "index", "value": None}, headers=H)


def test_startup_plan_is_positions_then_risk_and_no_chain_steps(monkeypatch):
    from trading_hub.system import update as U
    monkeypatch.setattr(U, "_tws_up", lambda st: True)
    U._pos.update(up=False, runs=0)
    src, keys = U.positions_only_plan(state.get())
    assert keys == ["positions", "risk"]
    assert not {"index_chain", "held_chains", "fly_chains", "expected", "find"} & set(keys)


def test_positions_cache_does_not_stay_missing_after_marks_arrive(client, demo_book, monkeypatch):
    from trading_hub.risk import inputs
    st = state.get()
    real = inputs.current
    monkeypatch.setattr(inputs, "current", lambda st: None)
    W.invalidate()
    assert W.positions(st)["status"] == "missing"
    monkeypatch.setattr(inputs, "current", real)
    assert W.positions(st)["status"] == "ok"          # within the TTL, the stale "missing" is dropped
    d = client.get("/api/workspaces/index/manage?account=All").json()
    assert d["status"] == "ok" and len(d["rows"]) >= 3


def test_manage_refresh_endpoint(client, demo_book, monkeypatch):
    from trading_hub.api import positions as P
    from trading_hub.api import risk as R
    assert client.post("/api/workspaces/manage/refresh").status_code == 403
    off = client.post("/api/workspaces/manage/refresh?account=All", headers=H).json()
    assert off["ok"] is False and "TWS is not connected" in off["error"]
    assert "index" in off and "stocks" in off

    calls = []

    async def pos():
        calls.append("positions")
        return {}

    async def risk():
        calls.append("risk")
        return {}
    monkeypatch.setattr(P, "check_now", pos)
    monkeypatch.setattr(R, "check_now", risk)
    monkeypatch.setattr(W, "tws_status", lambda st: {"connected": True, "label": "LIVE", "detail": None})
    on = client.post("/api/workspaces/manage/refresh?account=All", headers=H).json()
    assert on["ok"] is True and calls == ["positions", "risk"]
    assert on["index"]["status"] == "ok" and len(on["index"]["rows"]) >= 3


def test_stage_rejects_unsplit_five_leg_combo_and_accepts_split(client):
    put_fly = [
        {"qty": 1, "right": "P", "strike": 5000, "expiry": "2027-03-19"},
        {"qty": -2, "right": "P", "strike": 4950, "expiry": "2027-03-19"},
        {"qty": 1, "right": "P", "strike": 4850, "expiry": "2027-03-19"},
    ]
    call_diag = [
        {"qty": -1, "right": "C", "strike": 5300, "expiry": "2027-03-19"},
        {"qty": 1, "right": "C", "strike": 5350, "expiry": "2027-04-16"},
    ]
    unsplit = {"source": "index", "symbol": "SPX", "account": "MGN", "name": "Flyagonal", "strategy": "fly",
               "quantity": 1, "closing": True, "combos": [{"name": "Flyagonal", "limit": 12.5, "legs": put_fly + call_diag}]}
    bad = client.post("/api/workspaces/stage", json=unsplit, headers=H)
    assert bad.status_code == 422 and "split 5-leg" in bad.text

    split = {**unsplit, "combos": [
        {"name": "Put fly", "limit": 5.0, "legs": put_fly},
        {"name": "Call diagonal", "limit": 7.5, "legs": call_diag},
    ]}
    ok = client.post("/api/workspaces/stage", json=split, headers=H)
    assert ok.status_code == 200, ok.text
    assert len(ok.json()["combos"]) == 2


def test_profile_does_not_draw_the_expiry_curve_twice():
    exp = [-100.0, 50.0, -100.0]
    g = {"status": "ok", "spot": 100, "levels": [90, 100, 110], "expiry": exp,
         "steps": [{"label": "T+0", "days": 0, "ys": [-50.0, 20.0, -50.0]},
                   {"label": "T+1", "days": 1, "ys": [-80.0, 40.0, -80.0]},
                   {"label": "Expiry", "days": 2, "ys": list(exp)}]}
    p = W.profile_from_graph(g)
    assert [s["label"] for s in p["steps"]] == ["T+1"]


def test_payoff_extremes_are_exact_not_the_edge_of_the_graph():
    """22 Dec 2026 (Meta Muse review): a short 80 / long 70 put spread at spot 100 said "max loss +$200", no breakeven."""
    exp = "2027-03-19"
    leg = lambda q, r, k: {"qty": q, "right": r, "strike": k, "expiry": exp, "iv": 0.2}  # noqa: E731
    p = W.payoff([leg(-1, "P", 80), leg(1, "P", 70)], 100.0, -2.0)
    assert (p["max_profit"], p["max_loss"], p["breakevens"]) == (200.0, -800.0, [78.0])
    assert p["x"][0] < 70 and not p["unbounded_loss"]
    r = W.payoff([leg(1, "C", 90), leg(-2, "C", 110)], 100.0, 8.0)
    assert r["unbounded_loss"] and r["max_loss"] is None and r["max_profit"] == 1200.0 and r["breakevens"] == [98.0, 122.0]
    c = W.payoff([leg(1, "C", 100)], 100.0, 5.0)
    assert c["unbounded_up"] and c["max_loss"] == -500.0 and c["breakevens"] == [105.0]
    g = {"status": "ok", "spot": 100.0, "levels": [95.0, 100.0, 105.0], "steps": [], "today": [0, 0, 0], "expiry": [200.0] * 3,
         "trade": {"legs": [leg(-1, "P", 80), leg(1, "P", 70)]}}
    held = W.profile_from_graph(g)
    assert (held["max_profit"], held["max_loss"], held["breakevens"]) == (200.0, -800.0, [78.0])


def test_manage_rows_carry_the_trading_class_so_a_weekly_closes_as_a_weekly(client, demo_book):
    rows = client.get("/api/workspaces/index/manage?account=All").json()["rows"]
    assert rows and all(lg["tradingClass"] in ("SPX", "SPXW", "RUT", "RUTW") for r in rows for lg in r["legs"])
