"""The old /markets, /index and /stocks pages, folded into the hub's own tabs (22 Dec 2026): the quick screen, one ticker's
Desk strategies, the Stand aside warning on Stage, old links, and the standalone Desk page."""
import re
import shutil
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import snapshot, state, tickets
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.desk import book
from trading_hub.session import check as C
from trading_hub.stocks import desk_study as DS

REPO = Path(__file__).resolve().parents[2]
H = {"X-Hub-Token": security.TOKEN}
BASE = "http://localhost:8800"


@pytest.fixture(autouse=True)
def _no_background(monkeypatch):
    from trading_hub.api import desk
    monkeypatch.setattr(desk, "_refresh_bg", lambda: None)
    monkeypatch.setattr(snapshot, "BACKGROUND", False)


@pytest.fixture
def client():
    book.invalidate()
    with TestClient(app, base_url=BASE) as c:
        yield c
    book.invalidate()


@pytest.fixture
def demo_book(hub_root):
    dst = hub_root / "c3_book.json"
    shutil.copy(REPO / "backend" / "tests" / "fixtures" / "c3_book.json", dst)
    (hub_root / "settings.local.yaml").write_text(
        f"tws:\n  autoconnect: false\nlegacy:\n  enabled: false\nrisk:\n  demo_inputs: {dst}\n")
    state.reset()
    book.invalidate()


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


# ------------------------------------------------------------------------------------------------ pages and old links
def test_pages_served_with_and_without_built_frontend(client, tmp_path, monkeypatch):
    """Old bookmarks (/index/manage ...) still get the hub's page, which sends them to the right tab. CI's backend job has
    no frontend/dist: /desk still serves there and nothing raises."""
    from trading_hub import app as A
    old = ("/markets", "/index", "/index/new", "/stocks", "/stocks/manage", "/")
    monkeypatch.setattr(A, "DIST", tmp_path / "no-dist")
    d = client.get("/desk")
    assert d.status_code == 200 and "Options Live Trading Desk" in d.text
    assert all(client.get(p).status_code in (200, 404) for p in old)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>hub</title>")
    monkeypatch.setattr(A, "DIST", dist)
    assert all(client.get(p).status_code == 200 for p in (*old, "/desk"))


def test_the_old_routes_are_gone(client):
    assert client.get("/api/workspaces/markets").status_code == 404
    assert not (REPO / "frontend" / "src" / "workspaces").exists()


def test_startup_reads_positions_only_and_leaves_chains_off(monkeypatch):
    from trading_hub.system import update as U
    assert U.legacy_auto({}) is False
    assert U.legacy_auto({"workspaces": {"legacy_auto_refresh": True}}) is True   # the settings name is kept
    st = state.get()
    monkeypatch.setattr(U, "_tws_up", lambda st: True)
    U._pos.update(up=False, runs=0)
    assert U.positions_only_plan(st) == ("startup-positions", ["positions", "risk"])
    assert U.positions_only_plan(st) is None          # stays connected: no repeat
    monkeypatch.setattr(U, "_tws_up", lambda st: False)
    assert U.positions_only_plan(st) is None
    monkeypatch.setattr(U, "_tws_up", lambda st: True)
    assert U.positions_only_plan(st) == ("tws-connect-positions", ["positions", "risk"])


# ------------------------------------------------------------------------------------------------ quick screen
def test_quick_screen_reads_saved_bars_only(client, monkeypatch):
    from trading_hub.stocks import data as D
    from trading_hub.stocks import options_data as OD
    from trading_hub.stocks import options_structures as OB

    def boom(*a, **k):
        raise AssertionError("the quick screen must not read a chain or TWS")
    monkeypatch.setattr(OD, "tws_chain", boom)
    monkeypatch.setattr(D, "reader_from_state", boom)
    _seed_bars(["AAPL", "MSFT", "SPY"])
    d = client.get("/api/stocks/screen?lists=Liquid 100").json()
    assert d["status"] == "ok" and d["screened"] >= 2 and d["bars_as_of"] and d["lists"] == ["Liquid 100"]
    assert "Liquid 100" in d["available"] and d["no_bars"]            # names with no bars are counted, not hidden
    r = next(x for x in d["rows"] if x["ticker"] == "AAPL")
    assert {p["key"] for p in r["plan"]} <= set(OB.NAMES) - {"big_lizard"}
    assert r["held"] is None                                          # positions never read: unknown, not "no"
    assert r["iv"] is None and r["idea"] is None and len(r["spark"]) > 20


def test_quick_screen_uses_the_bars_find_ideas_saved(client):
    """22 Dec 2026: the market store holds only a few dozen names; the scan's bar cache holds the rest of the watchlists."""
    from types import SimpleNamespace

    from trading_hub.index.service import store_of
    from trading_hub.stocks import data as D
    from trading_hub.stocks import demo
    from trading_hub.stocks import quick_screen as QS
    from trading_hub.stocks.service import settings_for
    st = state.get()
    S, store = settings_for(st.settings), store_of(st)
    old, new = demo.random_walk(seed=5, start=80), demo.random_walk(seed=6, start=120)
    _seed_bars(["AAPL"])
    D.write_cache(S, "tws", "NVDA", new)
    D.write_cache(S, "yfinance", "BRK-B", old)
    D.write_cache(S, "tws", "AAPL", old.iloc[:-30])                    # older than the store's copy: the newer one wins
    got = QS.saved_bars(store, S, ["AAPL", "NVDA", "BRK.B", "XOM"])
    assert set(got) == {"AAPL", "NVDA", "BRK.B"}
    assert got["AAPL"].index[-1] == QS.bars_bulk(store, ["AAPL"])["AAPL"].index[-1]
    scan = {"res": SimpleNamespace(frames={"XOM": old})}
    assert "XOM" in QS.saved_bars(store, S, ["XOM"], scan)
    d = client.get("/api/stocks/screen?lists=Liquid 100").json()
    assert "NVDA" in {r["ticker"] for r in d["rows"]} and "XOM" in d["no_bars"]
    assert client.get("/api/stocks/desk/NVDA").json()["status"] == "ok"


def test_update_bars_asks_only_for_the_names_that_are_behind(client, monkeypatch):
    import pandas as pd

    from trading_hub.core import calendar as nyse
    from trading_hub.stocks import data as D
    from trading_hub.stocks import demo
    from trading_hub.stocks import quick_screen as QS
    from trading_hub.stocks.service import settings_for
    S = settings_for(state.get().settings)
    monkeypatch.setattr(QS, "watchlists", lambda: {"Mine": ["NVDA", "PFE", "BRK.B"]})
    monkeypatch.setattr(clock, "latest_bar_date", lambda now=None: (nyse.last_completed_session(), False))
    now = demo.random_walk(seed=5, start=80)
    now.index = pd.bdate_range(end=pd.Timestamp(nyse.last_completed_session()), periods=len(now))
    for t in ("SPY", "NVDA"):
        D.write_cache(S, "tws", t, now)
    D.write_cache(S, "tws", "PFE", now.iloc[:-9])
    asked = []

    def fake(_S, tickers, mode=None):
        asked.append((tickers, mode))
        D.write_cache(S, "yfinance", "PFE", now)                      # Yahoo has nothing for BRK-B this time
    monkeypatch.setattr(D, "load_universe", fake)
    assert client.post("/api/stocks/screen/update", json={"lists": ["Mine"]}).status_code in (401, 403)
    d = client.post("/api/stocks/screen/update", json={"lists": ["Mine"]}, headers=H).json()
    assert asked == [(["PFE", "BRK-B"], "free")]
    assert (d["asked"], d["updated"], d["late"]) == (2, 1, ["BRK.B"])


def test_a_bar_saved_before_the_close_is_not_the_close(client, monkeypatch):
    """BUG-30: Find ideas at 15:50 ET saves the day's bar as it stands. After the close it must read as early, lose to a
    finished bar of the same day, and be asked for again by Update bars."""
    from datetime import datetime
    from types import SimpleNamespace

    import pandas as pd

    from trading_hub.stocks import data as D
    from trading_hub.stocks import demo, exits
    from trading_hub.stocks import quick_screen as QS
    from trading_hub.stocks.service import settings_for
    S = settings_for(state.get().settings)
    monkeypatch.setattr(QS, "watchlists", lambda: {"Mine": ["NVDA"]})
    day, et = pd.Timestamp("2026-12-21"), clock.now_et().tzinfo

    def at(h, m):
        return datetime(2026, 12, 21, h, m, tzinfo=et)
    early = demo.random_walk(seed=5, start=80)
    early.index = pd.bdate_range(end=day, periods=len(early))
    final = early.copy()
    final.iloc[-1, final.columns.get_loc("Close")] += 5
    scan = {"res": SimpleNamespace(frames={"NVDA": early, "SPY": early}, source_by_ticker={}), "fetched_at": at(15, 50).timestamp()}
    assert not D.saved_before_close(early, scan["fetched_at"], at(15, 55))        # still forming: that is all there is
    assert D.saved_before_close(early, scan["fetched_at"], at(16, 1))
    assert not D.saved_before_close(early, at(16, 5).timestamp(), at(16, 6))      # nothing better to ask for yet
    assert D.saved_before_close(early, at(16, 5).timestamp(), at(16, 20))         # Yahoo runs 15 minutes late
    assert D.scan_fetched_at({"projected": True}, "NVDA") == 0.0                  # a run saved before this fix
    assert D.scan_fetched_at({"projected": False}, "NVDA") is None

    monkeypatch.setattr(clock, "now_et", lambda now=None: now or at(20, 0))
    got = QS.saved_bars(_NoStore(), S, ["NVDA"], scan)
    assert got["NVDA"].attrs["before_close"] and "before_close" not in early.attrs
    d = QS.screen(_NoStore(), S, ["Mine"], scan=scan)
    assert d["before_close"] == ["NVDA"] and d["rows"][0]["before_close"] and d["sessions_behind"] == 0

    def load(_S, tickers, mode=None):
        for t in tickers:
            D.write_cache(S, "yfinance", t, final)
        D.mark_fetched(S, "yfinance", tickers, at(19, 59).timestamp())
    assert QS.update(_NoStore(), S, ["Mine"], scan, load) == {"status": "ok", "asked": 2, "updated": 2, "late": []}
    d = QS.screen(_NoStore(), S, ["Mine"], scan=scan)
    assert d["before_close"] == [] and d["rows"][0]["close"] == round(float(final["Close"].iloc[-1]), 2)
    assert exits.bars_for("NVDA", scan, S, None)["Close"].iloc[-1] == final["Close"].iloc[-1]


class _NoStore:
    def query(self, *_a):
        return []


def test_a_held_stock_is_judged_on_the_newest_bars_not_the_last_scan(client):
    from types import SimpleNamespace

    from trading_hub.stocks import data as D
    from trading_hub.stocks import demo, exits
    from trading_hub.stocks.service import settings_for
    S = settings_for(state.get().settings)
    new = demo.random_walk(seed=5, start=80)
    scan = {"res": SimpleNamespace(frames={"NVDA": new.iloc[:-4]}, source_by_ticker={}), "fetched_at": 1.0}
    assert len(exits.bars_for("NVDA", scan, S, None)) == len(new) - 4
    D.write_cache(S, "tws", "NVDA", new)
    assert exits.bars_for("NVDA", scan, S, None).index[-1] == new.index[-1]


def test_quick_screen_follows_the_shared_jade_gate_and_the_last_ideas():
    from trading_hub.stocks import quick_screen as QS

    class CS:
        state, tier = "Bullish — holding support", 1
    ts = {"name": "VIX/VIX3M", "ok": False, "value": 0.97, "rule": "under 0.90"}
    front = {"name": "VIX9D/VIX", "ok": True, "value": 0.9, "rule": "under 0.96"}
    from trading_hub.stocks import regime_gate
    from trading_hub.stocks import options_structures as OB
    real = OB.plan
    try:
        OB.plan = lambda *a: ["jade", "bull_put", "big_lizard"]
        keep, out = QS._plan(CS, "High", regime_gate.verdict({"ts": ts, "front": front}))
        assert [k["key"] for k in keep] == ["bull_put"] and "Regime gate fails" in out[0]
        keep, out = QS._plan(CS, "High", regime_gate.verdict(None))
        assert keep[0] == {"key": "jade", "name": OB.NAMES["jade"], "gate": "missing"} and not out   # missing is never a pass
    finally:
        OB.plan = real


# ------------------------------------------------------------------------------------------------ one ticker's Desk strategies
def test_desk_strategies_are_modelled_when_tws_is_offline(client):
    _seed_bars(["AAPL"])
    d = client.get("/api/stocks/desk/AAPL").json()
    assert d["status"] == "ok" and d["badge"]["kind"] == "model" and "Can't be staged" in d["badge"]["text"]
    assert {s["key"] for s in d["strategies"]} == set(DS.STRATEGIES)
    for s in d["strategies"]:
        p = s["profile"]
        assert p["status"] == "ok" and len(p["x"]) == len(p["expiry"]) == len(p["t0"]) and s["legs"]
        assert s["price_source"] == "MODELLED"
    bc = next(s for s in d["strategies"] if s["key"] == "bull_call")
    assert bc["profile"]["max_loss"] < 0 < bc["profile"]["max_profit"] and len(bc["profile"]["breakevens"]) == 1
    assert bc["basis"] == "hub rule" and next(s for s in d["strategies"] if s["key"] == "csp")["basis"] == "reference"
    bz = next(s for s in d["strategies"] if s["key"] == "bear_zebra")
    assert all(lg["right"] == "P" for lg in bz["legs"]) and bz["legs"][0]["strike"] > d["spot"] * 0.98
    assert client.get("/api/stocks/desk/NOPE").json()["status"] == "missing"
    assert client.get("/api/stocks/desk/bad ticker!").status_code == 422


def test_desk_strategies_pass_the_app_loop_to_the_tws_reader(client, monkeypatch):
    """It runs in a worker thread: it must use the app's loop, not asyncio.get_event_loop() (RuntimeError)."""
    from trading_hub.stocks import data as D
    seen = {}
    monkeypatch.setattr(D, "reader_from_state", lambda st, loop: seen.update(loop=loop))
    monkeypatch.setattr(book, "tws_connected", lambda st: True)
    _seed_bars(["AAPL"])
    d = client.get("/api/stocks/desk/AAPL").json()
    assert d["status"] == "ok" and seen.get("loop") is not None and d["badge"]["kind"] == "model"


def test_a_live_chain_moves_the_leg_and_its_days_and_delta():
    """The leg kept the target's 45 days and delta after it had moved to the chain's own expiry and strike."""
    today = date(2026, 12, 22)
    lg = {"qty": 1, "right": "C", "strike": 101.0, "expiry": "20270219", "dte": 59, "iv": 0.3, "mid": 4.0, "delta": 0.5}
    chain = {"expiries": {"2027-01-15": {"calls": [{"strike": 105.0, "mid": 2.5, "bid": 2.4, "ask": 2.6, "iv": 0.25, "delta": 0.41}], "puts": []}}}
    assert DS._on_chain(lg, chain, today)
    assert (lg["expiry"], lg["strike"], lg["dte"], lg["delta"], lg["mid"], lg["src"]) == ("20270115", 105.0, 24, 0.41, 2.5, "TWS")
    put = {"qty": 1, "right": "P", "strike": 95.0, "expiry": "20270219", "dte": 59, "iv": 0.3, "mid": 4.0, "delta": -0.4}
    assert not DS._on_chain(put, chain, today) and put["mid"] == 4.0   # no quote: still the model leg


def test_double_calendar_uses_distinct_put_and_call_strikes():
    legs, shares, _ = DS.legs_for("calfly", 100.0, 0.30, date(2026, 12, 18))
    calls, puts = [lg for lg in legs if lg["right"] == "C"], [lg for lg in legs if lg["right"] == "P"]
    assert len(calls) == 2 and len(puts) == 2 and shares == 0
    assert calls[0]["strike"] == calls[1]["strike"] and puts[0]["strike"] == puts[1]["strike"]
    assert puts[0]["strike"] < 100.0 < calls[0]["strike"]


def test_payoff_extremes_are_exact_not_the_edge_of_the_graph():
    """22 Dec 2026 (Meta Muse review): a short 80 / long 70 put spread at spot 100 said "max loss +$200", no breakeven."""
    leg = lambda q, r, k: {"qty": q, "right": r, "strike": k, "expiry": "2027-03-19", "iv": 0.2}  # noqa: E731
    p = DS.payoff([leg(-1, "P", 80), leg(1, "P", 70)], 100.0, -2.0)
    assert (p["max_profit"], p["max_loss"], p["breakevens"]) == (200.0, -800.0, [78.0])
    assert p["x"][0] < 70 and not p["unbounded_loss"]
    r = DS.payoff([leg(1, "C", 90), leg(-2, "C", 110)], 100.0, 8.0)
    assert r["unbounded_loss"] and r["max_loss"] is None and r["max_profit"] == 1200.0 and r["breakevens"] == [98.0, 122.0]
    c = DS.payoff([leg(1, "C", 100)], 100.0, 5.0, clock.now_et())
    assert c["unbounded_up"] and c["max_loss"] == -500.0 and c["breakevens"] == [105.0]


def test_vix_gates_come_from_the_snapshot_and_missing_is_never_a_pass():
    g = {"ts": {"name": "VIX/VIX3M", "ok": True, "value": 0.85}, "front": {"name": "VIX9D/VIX", "ok": True, "value": 0.9}}
    assert DS.gate("jade", g, {})["status"] == "pass"
    assert DS.gate("jade", {**g, "ts": {**g["ts"], "ok": False}}, {})["status"] == "block"
    assert DS.gate("jade", None, {})["status"] == "missing"
    assert DS.gate("calfly", None, {"vix": 15.0, "term": 0.85})["status"] == "pass"
    assert DS.gate("calfly", None, {"vix": 19.0, "term": 0.85})["status"] == "block"
    assert DS.gate("calfly", None, {"vix": 15.0})["status"] == "missing"
    assert DS.gate("bull_call", None, {}) is None


# ------------------------------------------------------------------------------------------------ Stage
def _bwb(**kw):
    return {"source": "index", "symbol": "SPX", "account": "MGN", "name": "A14 SPX", "strategy": "a14", "quantity": 1,
            "combos": [{"name": "bwb", "limit": 1.0, "legs": [
                {"qty": 1, "right": "P", "strike": 5000, "expiry": "2027-03-19"},
                {"qty": -2, "right": "P", "strike": 4950, "expiry": "2027-03-19"},
                {"qty": 1, "right": "P", "strike": 4850, "expiry": "2027-03-19"}]}], **kw}


def _families(monkeypatch, **size):
    from types import SimpleNamespace
    fams = [{"family": f, "label": lab, "size": size.get(f, C.FULL), "state": "ok", "why": "curve inverted"} for f, lab in C.FAMILIES]
    for f in fams:
        if f["family"] in C.PER_SYM:
            f["by_sym"] = {"SPX": {k: f[k] for k in ("size", "state", "why")}, "RUT": {"size": C.FULL, "state": "ok", "why": "fine"}}
    snap = SimpleNamespace(families=fams, gates={}, vol={})
    monkeypatch.setattr(snapshot, "get", lambda st, now=None: snap)
    _day(monkeypatch, {"state": "go", "tone": "g"})


def _day(monkeypatch, verdict, smsf=None):
    from trading_hub.session import service as SV
    monkeypatch.setattr(SV, "check_core", lambda a, snap, t: {"verdict": smsf if smsf and a == "SMSF" else verdict})


def test_a_manage_only_day_warns_too(client, monkeypatch):
    """The top bar says no new entries, so the ticket must say so even when the structure's own size is fine."""
    _families(monkeypatch)
    stop = {"state": "no_entries", "tone": "r", "label": "Manage only · no new entries", "why": "Limits room: over"}
    _day(monkeypatch, {"state": "closed", "tone": "n"}, smsf=stop)
    ask = "/api/stage/warning?source=index&symbol=SPX&strategy=f49&account="
    assert client.get(ask + "MGN").json()["warning"] is None                      # another account's limit is not this one's
    w = client.get(ask + "SMSF").json()["warning"]
    assert w == {"level": "stand_aside", "text": "Today reads Manage only · no new entries. Limits room: over."}
    r = client.post("/api/stage/tickets", json=_bwb(strategy="f49", account="SMSF"), headers=H)
    assert r.status_code == 200 and r.json()["checks"]["warning"] == w            # warned, not refused
    _day(monkeypatch, {**stop, "tone": "a", "label": "Manage only · data missing"})
    assert client.get(ask + "MGN").json()["warning"]["level"] == "unknown"


def test_stand_aside_warns_on_the_ticket_and_never_refuses(client, monkeypatch):
    """His choice on 22 Dec 2026: warn, but let the ticket through."""
    _families(monkeypatch, a14=C.STAND_ASIDE, cal=C.STAND_ASIDE)
    w = client.get("/api/stage/warning?source=index&symbol=SPX&strategy=a14").json()["warning"]
    assert w["level"] == "stand_aside" and "Stand aside" in w["text"] and "curve inverted" in w["text"]
    assert client.get("/api/stage/warning?source=index&symbol=RUT&strategy=a14").json()["warning"] is None   # RUT has its own size
    assert client.get("/api/stage/warning?source=index&symbol=SPX&strategy=put_cal").json()["warning"]["level"] == "stand_aside"
    assert client.get("/api/stage/warning?source=index&symbol=SPX&strategy=f49").json()["warning"] is None
    r = client.post("/api/stage/tickets", json=_bwb(), headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "new" and r.json()["checks"]["warning"] == w
    assert client.get("/api/stage/tickets").json()["tickets"][0]["checks"]["warning"] == w
    shut = client.post("/api/stage/tickets", json=_bwb(name="Close A14", closing=True), headers=H)
    assert shut.status_code == 200 and "warning" not in shut.json()["checks"]   # closing only takes risk off


def test_a_verdict_that_cannot_be_read_is_said_not_taken_as_fine(client, monkeypatch):
    def broken(st, now=None):
        raise RuntimeError("no data")
    monkeypatch.setattr(snapshot, "get", broken)
    r = client.post("/api/stage/tickets", json=_bwb(), headers=H)
    assert r.status_code == 200 and r.json()["checks"]["warning"]["level"] == "unknown"
    _families(monkeypatch, a14=None)
    assert client.get("/api/stage/warning?source=index&symbol=SPX&strategy=a14").json()["warning"]["level"] == "unknown"
    assert client.get("/api/stage/warning?source=index&symbol=SPX&strategy=mystery").json()["warning"]["level"] == "unknown"


def test_the_warning_is_read_again_on_confirm():
    from datetime import datetime

    from trading_hub.core import db
    con, now = db.open_db(":memory:"), datetime(2026, 12, 22, 15, 0, tzinfo=clock.ET)
    on = {"staging": {"enabled": True}, "index": {"check_live": False}, "conflicts": {"check_live": False}}
    t = tickets.create(con, on, _bwb(), now, warning={"level": "stand_aside", "text": "x"})
    assert t["checks"]["warning"]["text"] == "x"
    pos = {"legs": [], "accounts": ["MGN"], "captured_at": now.isoformat()}
    done = tickets.confirm(con, on, t["id"], "SPX", True, now, pos)
    assert done["status"] == "confirmed" and "warning" not in done["checks"]     # the verdict had cleared by then
    con.close()


def _spread(**kw):
    return {"source": "stocks", "symbol": "AVGO", "account": "MGN", "name": "Bull call AVGO", "strategy": "bull_call", "quantity": 1,
            "price_source": "LIVE", "combos": [{"name": "Bull Call", "limit": 7.78, "legs": [
                {"qty": 1, "right": "C", "strike": 400, "expiry": "2027-02-19"},
                {"qty": -1, "right": "C", "strike": 430, "expiry": "2027-02-19"}]}], **kw}


def test_stock_tickets_refuse_model_prices_and_need_the_token(client):
    assert client.post("/api/stage/tickets", json=_spread()).status_code == 403
    bad = client.post("/api/stage/tickets", json=_spread(price_source="MODELLED"), headers=H)
    assert bad.status_code == 422 and "MODELLED" in bad.text
    ok = client.post("/api/stage/tickets", json=_spread(), headers=H)
    assert ok.status_code == 200 and "warning" not in ok.json()["checks"]


def test_a_leg_clash_is_still_refused(client):
    st = state.get()
    st.extras["positions"] = {"accounts": ["MGN"], "captured_at": clock.now_et().isoformat(), "legs": [
        {"account": "MGN", "underlying": "AVGO", "tradingClass": "AVGO", "expiry": "20270219", "strike": 430.0, "right": "C", "qty": 1}]}
    r = client.post("/api/stage/tickets", json=_spread(), headers=H)
    assert r.status_code == 422 and "clash" in r.text


def test_five_leg_combo_is_refused_and_its_split_accepted(client):
    fly = _bwb()["combos"][0]["legs"]
    diag = [{"qty": -1, "right": "C", "strike": 5300, "expiry": "2027-03-19"}, {"qty": 1, "right": "C", "strike": 5350, "expiry": "2027-04-16"}]
    one = _bwb(name="Close Flyagonal", closing=True, combos=[{"name": "Flyagonal", "limit": 12.5, "legs": fly + diag}])
    bad = client.post("/api/stage/tickets", json=one, headers=H)
    assert bad.status_code == 422 and "split 5-leg" in bad.text
    ok = client.post("/api/stage/tickets", headers=H, json={**one, "combos": [
        {"name": "Put fly", "limit": 5.0, "legs": fly}, {"name": "Call diagonal", "limit": 7.5, "legs": diag}]})
    assert ok.status_code == 200 and len(ok.json()["combos"]) == 2


def test_staging_orders_never_transmit():
    src = (REPO / "backend" / "trading_hub" / "staging" / "orders.py").read_text()
    assert "transmit" in src and "transmit=True" not in src.replace(" ", "")


# ------------------------------------------------------------------------------------------------ the open book
def test_open_book_does_not_stay_missing_after_marks_arrive(client, demo_book, monkeypatch):
    from trading_hub.risk import inputs
    st = state.get()
    real = inputs.current
    monkeypatch.setattr(inputs, "current", lambda st: None)
    book.invalidate()
    assert book.positions(st)["status"] == "missing"
    monkeypatch.setattr(inputs, "current", real)
    assert book.positions(st)["status"] == "ok"          # within the TTL, the stale "missing" is dropped


def test_a_trade_graph_carries_the_class_a_close_needs(client, demo_book):
    """A weekly (SPXW) must close as a weekly: Close on Stage sends each leg's own class."""
    rows = client.get("/api/risk/trades").json()["trades"]
    assert rows and all(re.fullmatch(r"SPXW?|RUTW?", lg["root"]) for r in rows for lg in r["trade"]["legs"])
