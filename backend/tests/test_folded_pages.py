"""The old /markets, /index and /stocks pages, folded into the hub's own tabs (22 Dec 2026): the quick screen, the
Stand aside warning on Stage and old links."""
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import snapshot, state, tickets
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.desk import book
from trading_hub.session import check as C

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
    no frontend/dist: nothing raises there."""
    from trading_hub import app as A
    old = ("/markets", "/index", "/index/new", "/stocks", "/stocks/manage", "/")
    monkeypatch.setattr(A, "DIST", tmp_path / "no-dist")
    assert all(client.get(p).status_code in (200, 404) for p in (*old, "/desk"))
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>hub</title>")
    monkeypatch.setattr(A, "DIST", dist)
    assert all(client.get(p).status_code == 200 for p in old)
    assert client.get("/desk", follow_redirects=False).headers["location"] == "/#strategy/how"


def test_the_old_routes_are_gone(client):
    assert client.get("/api/workspaces/markets").status_code == 404
    assert client.get("/api/stocks/desk/AAPL").status_code == 404      # Desk strategies, removed 22 Dec 2026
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
    assert {p["key"] for p in r["plan"]} <= set(OB.NAMES)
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
    # 23 Dec 2026 (second review, brief 5): it reads as early from the first minute; only asking again waits for Yahoo
    assert D.saved_before_close(early, at(16, 5).timestamp(), at(16, 6))
    soon = D.newest_bars([(early, at(16, 5).timestamp())], at(16, 6))
    assert soon.attrs["before_close"] and D.is_current(soon, at(16, 6)) and not D.is_current(soon, at(16, 16))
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


def _day_bars(n=80, bump=0.0, day="2026-12-21"):
    import pandas as pd

    from trading_hub.stocks import demo
    f = demo.random_walk(seed=5, start=80)
    f = f.iloc[-min(n, len(f)):].copy()
    f.index = pd.bdate_range(end=pd.Timestamp(day), periods=len(f))
    f.iloc[-1, f.columns.get_loc("Close")] += bump
    return f


def _at(h, m, day=21):
    from datetime import datetime
    return datetime(2026, 12, day, h, m, tzinfo=clock.ET)


def test_yahoo_sending_the_same_early_bar_again_does_not_make_it_the_close(monkeypatch):
    from trading_hub.stocks import data as D
    from trading_hub.stocks.service import settings_for
    S, bar = settings_for(state.get().settings), _day_bars()
    now = {}
    monkeypatch.setattr(D.time, "time", lambda: now["t"].timestamp())

    def fetch(t, df):
        now["t"] = t
        D.fetch_yfinance(S, ["NVDA"], downloader=lambda ts, period: dict.fromkeys(ts, df))
        got = D.newest_bars([(D.read_cache(S, "yfinance", "NVDA"), D.fetched_at(S, "yfinance", "NVDA"))], t)
        return got.attrs["before_close"], D.is_current(got, t)
    assert fetch(_at(15, 50), bar) == (False, True)           # still trading
    assert fetch(_at(16, 20), bar) == (True, False)           # the same delayed bar: asked for again next time
    assert fetch(_at(16, 40), _day_bars(bump=2)) == (False, True)
    D.mark_fetched(S, "yfinance", ["NVDA"], _at(15, 50).timestamp())
    assert fetch(_at(18, 1), _day_bars(bump=2)) == (False, True)     # two hours on, an unchanged bar is simply the close


def test_a_bar_nobody_can_date_never_beats_a_finished_one():
    from trading_hub.stocks import data as D
    known, unknown, now = (_day_bars(bump=1), _at(17, 0).timestamp()), (_day_bars(bump=9), None), _at(20, 0)
    for order in ([known, unknown], [unknown, known]):
        got = D.newest_bars(order, now)
        assert got["Close"].iloc[-1] == known[0]["Close"].iloc[-1] and D.is_current(got, now)
    # third review, brief 3: it may itself be the early price, so it never takes the "before the close" label off the day
    early = (_day_bars(), _at(15, 50).timestamp())
    for order in ([unknown, early], [early, unknown]):
        got = D.newest_bars(order, now)
        assert got.attrs["before_close"] and got["Close"].iloc[-1] == early[0]["Close"].iloc[-1] and not D.is_current(got, now)
    alone = D.newest_bars([unknown], now)
    assert D.close_kind(alone, now) == "undated" and not D.is_current(alone, now)
    short = (_day_bars(5, day="2026-12-22"), _at(17, 0, 22).timestamp())
    assert len(D.newest_bars([known, short], _at(20, 0, 22))) == 80      # five newer bars can't be judged


def test_an_idea_shows_one_price_with_its_time():
    """BUG-213: XLE stood at 60.66, the chart's bar of 21 Dec, beside a picture drawn at 62.65."""
    from trading_hub.phone import payload
    from trading_hub.stocks import ideas
    row = lambda t, day, **ch: {"cs": {"ticker": t, "close": 60.66, "date": day}, "iv": {}, "chain": ch, "top": []}  # noqa: E731
    out = ideas.build(None, {"rows": [row("XLE", "2026-12-21", spot=62.65, fetched_at="2026-12-30T15:31:00-05:00"), row("NEW", "2026-12-30", spot=62.65, fetched_at="2026-12-30T15:31:00-05:00"),
                                      row("PRE", "2026-12-29", spot=62.65, fetched_at="2026-12-30T08:00:00-05:00"), row("NOCHAIN", "2026-12-21")]})
    got = {r["ticker"]: (r["spot"], r["spot_at"], r["chart_to"]) for r in out["rows"]}
    at = "2026-12-30T15:31:00-05:00"
    assert got == {"XLE": (62.65, at, "2026-12-21"), "NEW": (62.65, at, None), "PRE": (62.65, "2026-12-30T08:00:00-05:00", None), "NOCHAIN": (60.66, None, None)}
    sent = {r["ticker"]: r for r in payload.shape({"stocks/ideas": {**out, "at": "x"}})["stocks"]["ideas"]}
    assert sent["XLE"]["spot"] == 62.65 and sent["XLE"]["chart_to"] == "2026-12-21"


def test_an_idea_says_when_its_price_is_not_the_close():
    """BUG-57 (Meta Muse): Find ideas at 15:50 kept today's price, and after the bell the list and the phone called it the close."""
    from trading_hub.phone import payload
    from trading_hub.stocks import data as D
    from trading_hub.stocks import ideas, service
    row = lambda t, **kw: {"cs": {"ticker": t, "close": 80.0, "date": "2026-12-21", "state": "x"}, "iv": {}, "chain": {"spot": 80.0}, "top": [], **kw}  # noqa: E731
    built = {"rows": [row("EARLY", bars_at=_at(15, 50).timestamp()), row("CLOSE", bars_at=_at(17, 0).timestamp()), row("CACHED", bars_at=0.0),
                      row("NOTIME", bars_at=None), row("OLDSCAN"), row("OLDLOOKUP")]}
    scan = {"analysed": {"OLDSCAN": ()}, "fetched_at": _at(15, 50).timestamp()}      # rows saved before this fix have no time of their own
    kinds = lambda now, out=built: {r["ticker"]: r["close_kind"] for r in ideas.build(scan, out, now=now)["rows"]}  # noqa: E731
    assert kinds(_at(20, 0)) == {"EARLY": "early", "CLOSE": "close", "CACHED": "undated", "NOTIME": "undated", "OLDSCAN": "early", "OLDLOOKUP": "undated"}
    assert set(kinds(_at(15, 55)).values()) == {"forming"}                          # the same rows while the session is open
    assert ideas.build(scan, built, now=_at(20, 0))["not_closes"] == 5
    assert set(kinds(_at(20, 0), {**built, "demo": True}).values()) == {None}
    d = ideas.build(scan, built, now=_at(20, 0))
    sent = payload.shape({"stocks/ideas": {**d, "at": "x"}})["stocks"]["ideas"]
    assert {r["ticker"]: r["close_kind"] for r in sent}["EARLY"] == "early"
    from trading_hub.stocks.service import settings_for
    assert service.structurer_view({"rows": built["rows"][:1]}, settings_for(state.get().settings), scan)["rows"][0]["close_kind"] in ("early", "forming", "close")
    f = _day_bars()
    res = D.FetchResult(frames={"A": f, "B": f.copy(), "C": f.copy()}, source_by_ticker={"A": "Yahoo", "B": "Yahoo cache", "C": "Yahoo"})
    S = settings_for(state.get().settings)
    D.mark_fetched(S, "yfinance", ["A", "B"], 1000)
    assert D.bar_times(S, res) == {"A": 1000, "B": 0.0}


def test_a_run_that_kept_no_download_times_does_not_lend_its_own():
    from trading_hub.stocks import data as D
    assert D.scan_fetched_at({"fetched_at": 5000.0, "bar_marks": {}}, "A") is None
    assert D.scan_fetched_at({"fetched_at": 5000.0}, "A") == 5000.0                    # a run saved before the times were kept


def test_names_the_scan_did_not_have_carry_the_time_of_their_own_download(monkeypatch):
    from trading_hub.stocks import data as D
    from trading_hub.stocks import options_pipeline as OP
    from trading_hub.stocks.service import settings_for
    S, f = settings_for(state.get().settings), _day_bars()
    monkeypatch.setattr(D, "load_universe", lambda S, names, **kw: D.FetchResult(frames={t: f.copy() for t in names}, source_by_ticker=dict.fromkeys(names, "Yahoo")))
    monkeypatch.setattr(OP.time, "time", lambda: 5000.0)
    D.mark_fetched(S, "yfinance", ["NVDA"], 1000)
    frames, _ = OP._quick_bars(["NVDA", "AMD"], S, "auto")
    assert (frames["NVDA"].attrs["bars_at"], frames["AMD"].attrs["bars_at"]) == (1000, None)      # BUG-63: not the time of the call


def test_marks_survive_two_downloads_at_once_and_a_broken_file():
    from concurrent.futures import ThreadPoolExecutor

    from trading_hub.stocks import data as D
    from trading_hub.stocks.service import settings_for
    S = settings_for(state.get().settings)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda i: D.mark_fetched(S, "yfinance", [f"T{i}"], i), range(40)))
    assert D.fetch_marks(S, "yfinance") == {f"T{i}": i for i in range(40)}
    for bad in ("[1, 2]", '"x"', "{"):
        D._fetched_file(S, "yfinance").write_text(bad, encoding="utf-8")
        assert D.fetch_marks(S, "yfinance") == {}


def test_an_exit_judged_on_an_early_price_says_so_and_demo_bars_judge_nothing():
    from trading_hub.stocks import exits
    from trading_hub.stocks import quick_screen as QS
    from trading_hub.stocks.service import settings_for
    S = settings_for(state.get().settings)
    pos = {"status": "ok", "agg": {"NVDA": {"shares": {"MGN": 100}, "accounts": ["MGN"]}}, "rows": [{"symbol": "NVDA", "account": "MGN", "sec": "STK", "qty": 100}]}
    from trading_hub.stocks.data import FetchResult
    scan = {"res": FetchResult(frames={"NVDA": _day_bars()}), "fetched_at": _at(15, 50).timestamp()}
    row = exits.held_plans(pos, scan, S, None, now=_at(20, 0))["rows"][0]
    assert row["close"] and "saved before that day's close" in row["early"]
    assert row["close_kind"] == "early"
    live = exits.held_plans(pos, scan, S, None, now=_at(15, 55))["rows"][0]
    assert "early" not in live and live["close_kind"] == "forming"
    old = {"res": FetchResult(frames={"NVDA": _day_bars()})}                      # a run nobody dated
    row = exits.held_plans(pos, old, S, None, now=_at(20, 0))["rows"][0]
    assert row["close_kind"] == "undated" and "nobody knows" in row["early"]
    demo = {**scan, "demo": True}
    assert exits.held_plans(pos, demo, S, None, now=_at(20, 0))["rows"][0].get("close") is None
    assert QS.saved_bars(_NoStore(), S, ["NVDA"], demo) == {}


# ------------------------------------------------------------------ 23 Dec 2026, third review, brief 3
def _kind(S, src, t):
    from trading_hub.stocks import data as D
    got = D.newest_bars([(D.read_cache(S, src, "NVDA"), D.fetched_at(S, src, "NVDA"))], t)
    return D.close_kind(got, t), D.is_current(got, t)


@pytest.mark.parametrize("path", ["full", "forced", "old file, no mark", "stooq"])
def test_the_same_early_bar_again_is_never_the_close_whatever_brought_it(path, monkeypatch):
    import os

    from trading_hub.sources import stooq
    from trading_hub.stocks import data as D
    from trading_hub.stocks.service import settings_for
    S, bar, now, src = settings_for(state.get().settings), _day_bars(), {}, "stooq" if path == "stooq" else "yfinance"
    monkeypatch.setattr(D.time, "time", lambda: now["t"].timestamp())

    def fetch(t, df, force=False):
        now["t"] = t
        if src == "stooq":
            monkeypatch.setattr(stooq, "daily_csv", lambda *_a, **_k: df)
            D.fetch_stooq(S, ["NVDA"])
        else:
            D.fetch_yfinance(S, ["NVDA"], force=force, downloader=lambda ts, period: dict.fromkeys(ts, df))
        f = D._cache_files(S, src, "NVDA")[0]
        if f.stat().st_mtime > t.timestamp() + 60:           # the file's own clock is the real one: move it into the story
            os.utime(f, (t.timestamp(), t.timestamp()))
        return _kind(S, src, t)
    assert fetch(_at(15, 50), bar) == ("forming", True)
    f = D._cache_files(S, src, "NVDA")[0]
    if path == "full":                                       # the weekly full download falls due just after the close
        os.utime(f, (_at(15, 50, 10).timestamp(),) * 2)
    if path == "old file, no mark":
        D._fetched_file(S, src).unlink()
        os.utime(f, (_at(15, 50).timestamp(),) * 2)
    assert fetch(_at(16, 20), bar, path == "forced") == ("early", False)
    assert fetch(_at(16, 30), bar, path == "forced") == ("early", False)          # and again next time
    assert fetch(_at(16, 40), _day_bars(bump=2), path == "forced") == ("close", True)


def test_a_scan_that_got_the_same_early_bar_does_not_call_it_the_close(monkeypatch):
    """Find ideas at 16:20 on Stooq's delayed bar: the scan has no mark of its own to say so."""
    from trading_hub.sources import stooq
    from trading_hub.stocks import data as D
    from trading_hub.stocks import pipeline
    from trading_hub.stocks.service import settings_for
    S = settings_for(state.get().settings)
    S = {**S, "data": {**S["data"], "stooq_apikey": "k", "free_sources": ["stooq"]}}
    monkeypatch.setattr(stooq, "daily_csv", lambda *_a, **_k: _day_bars(300))
    now = {"t": _at(15, 50)}
    monkeypatch.setattr(D.time, "time", lambda: now["t"].timestamp())
    monkeypatch.setattr(pipeline, "refresh_caps", lambda *a, **k: {})
    monkeypatch.setattr(pipeline, "load_universe", lambda s, names, **k: D.load_universe(s, ["NVDA", "SPY"], mode="free"))
    for t in (_at(15, 50), _at(16, 20)):
        now["t"] = t
        scan = pipeline.run(S, "free", use_defaults=False, pasted=["NVDA"])
    got = D.newest_bars([(D.scan_frames(scan)["NVDA"], D.scan_fetched_at(scan, "NVDA"))], _at(16, 20))
    assert D.close_kind(got, _at(16, 20)) == "early"


def test_the_market_store_knows_when_its_bars_were_fetched():
    from trading_hub.core import db
    from trading_hub.market.store import Store
    from trading_hub.stocks import data as D
    from trading_hub.stocks import exits
    store = Store(db.open_db(":memory:"))

    def put(t, bump=0.0):
        store.put_bars([("NVDA", d.date().isoformat(), *map(float, (r.Open, r.High, r.Low, r.Close, r.Volume))) for d, r in _day_bars(bump=bump).iterrows()], now=t)
        return D.close_kind(exits.bars_for("NVDA", None, None, store, now=t), t)
    assert put(_at(15, 50)) == "forming"
    assert put(_at(16, 20)) == "early" and put(_at(16, 40), 2) == "close"
    store.write("DELETE FROM market_meta")                   # rows from before this was recorded
    assert D.close_kind(exits.bars_for("NVDA", None, None, store, now=_at(17, 0)), _at(17, 0)) == "undated"
    assert put(_at(17, 5), 2) == "undated" and put(_at(18, 5), 2) == "close"      # the same bar proves nothing until two hours on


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


def test_payoff_extremes_are_exact_not_the_edge_of_the_graph():
    """22 Dec 2026 (Meta Muse review): a short 80 / long 70 put spread at spot 100 said "max loss +$200", no breakeven."""
    from trading_hub.core.quotes import terminal
    leg = lambda q, r, k: {"qty": q, "right": r, "strike": k, "expiry": "2027-03-19"}  # noqa: E731
    p = terminal([leg(-1, "P", 80), leg(1, "P", 70)], -200.0)
    assert (p["max_profit"], p["max_loss"], p["breakevens"]) == (200.0, -800.0, [78.0])
    r = terminal([leg(1, "C", 90), leg(-2, "C", 110)], 800.0)
    assert r["max_loss"] is None and r["max_profit"] == 1200.0 and r["breakevens"] == [98.0, 122.0]
    c = terminal([leg(1, "C", 100)], 500.0)
    assert c["max_profit"] is None and c["max_loss"] == -500.0 and c["breakevens"] == [105.0]


# ------------------------------------------------------------------------------------------------ Stage
def _bwb(**kw):
    return {"source": "index", "symbol": "SPX", "account": "MGN", "name": "A14 SPX", "strategy": "a14", "quantity": 1,
            "combos": [{"name": "bwb", "limit": 1.0, "legs": [
                {"qty": 1, "right": "P", "strike": 5000, "expiry": "2027-03-19"},
                {"qty": -2, "right": "P", "strike": 4950, "expiry": "2027-03-19"},
                {"qty": 1, "right": "P", "strike": 4850, "expiry": "2027-03-19"}]}], **kw}


@pytest.fixture
def quoted(monkeypatch):
    """Every leg has a fresh TWS quote: for the tests below that are about something else (test_ticket_prices.py has the rest)."""
    from trading_hub import ticket_prices
    monkeypatch.setattr(ticket_prices, "look_up", lambda st, body: {"source": "tws", "ts": clock.now_et().isoformat(), "text": "TWS chain", "legs": [], "weak": []})


def _families(monkeypatch, **size):
    from types import SimpleNamespace
    fams = [{"family": f, "label": lab, "size": size.get(f, C.FULL), "state": "ok", "why": "curve inverted"} for f, lab in C.FAMILIES]
    for f in fams:
        if f["family"] in C.PER_SYM:
            f["by_sym"] = {"SPX": {k: f[k] for k in ("size", "state", "why")}, "RUT": {"size": C.FULL, "state": "ok", "why": "fine"}}
    snap = SimpleNamespace(families=[f for f in fams if f["family"] != "cal"], paused=[f for f in fams if f["family"] == "cal"], gates={}, vol={})
    monkeypatch.setattr(snapshot, "get", lambda st, now=None: snap)
    _day(monkeypatch, {"state": "go", "tone": "g"})


def _day(monkeypatch, verdict, smsf=None):
    from trading_hub.session import service as SV
    monkeypatch.setattr(SV, "check_core", lambda a, snap, t: {"verdict": smsf if smsf and a == "SMSF" else verdict})


def test_a_manage_only_day_warns_too(client, monkeypatch, quoted):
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


def test_stand_aside_warns_on_the_ticket_and_never_refuses(client, monkeypatch, quoted):
    """His choice on 22 Dec 2026: warn, but let the ticket through."""
    _families(monkeypatch, a14=C.STAND_ASIDE, cal=C.STAND_ASIDE)
    w = client.get("/api/stage/warning?source=index&symbol=SPX&strategy=a14").json()["warning"]
    assert w["level"] == "stand_aside" and "Stand aside" in w["text"] and "curve inverted" in w["text"]
    assert client.get("/api/stage/warning?source=index&symbol=RUT&strategy=a14").json()["warning"] is None   # RUT has its own size
    assert client.get("/api/stage/warning?source=index&symbol=SPX&strategy=put_cal").json()["warning"]["level"] == "stand_aside"   # paused: off the screens, still warned
    assert client.get("/api/stage/warning?source=index&symbol=SPX&strategy=f49").json()["warning"] is None
    r = client.post("/api/stage/tickets", json=_bwb(), headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "new" and r.json()["checks"]["warning"] == w
    assert client.get("/api/stage/tickets").json()["tickets"][0]["checks"]["warning"] == w
    shut = client.post("/api/stage/tickets", json=_bwb(name="Close A14", closing=True), headers=H)
    assert shut.status_code == 200 and "warning" not in shut.json()["checks"]   # closing only takes risk off


def test_a_verdict_that_cannot_be_read_is_said_not_taken_as_fine(client, monkeypatch, quoted):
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
    on = {"staging": {"enabled": True}, "accounts": {"MGN": "DU1234567"}}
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


def test_stock_tickets_refuse_model_prices_and_need_the_token(client, quoted):
    assert client.post("/api/stage/tickets", json=_spread()).status_code == 403
    bad = client.post("/api/stage/tickets", json=_spread(price_source="MODELLED"), headers=H)
    assert bad.status_code == 422 and "MODELLED" in bad.text
    ok = client.post("/api/stage/tickets", json=_spread(), headers=H)
    assert ok.status_code == 200
    assert "limits could not be checked" in ok.json()["checks"]["warning"]["text"]       # nothing read yet: said, not refused


@pytest.mark.parametrize("state_,level", [("ok", None), ("warn", None), ("fail", "stand_aside"), ("missing", "unknown")])
def test_a_stock_trade_is_warned_about_the_accounts_limits_only(monkeypatch, state_, level):
    """23 Dec 2026: the top bar said "no new entries" for an account over its limit and a stock ticket said nothing."""
    from trading_hub import snapshot
    checks = [{"id": "ivts", "state": "fail", "sub": "VIX over VIX3M"}, {"id": "limits", "state": state_, "sub": "MGN is over its stress limit."}]
    monkeypatch.setattr(snapshot, "_check", lambda snap, account: {"checks": checks, "verdict": {"state": "no_entries"}})
    monkeypatch.setattr(snapshot, "get", lambda st: None)
    w = snapshot.entry_warning(state.get(), "stocks", "AVGO", "bull_call", "MGN")
    assert (w or {}).get("level") == level and (level is None or "MGN is over its stress limit" in w["text"])


def test_a_leg_clash_is_still_refused(client, quoted):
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
    src = (REPO / "backend" / "trading_hub" / "staging" / "orders.py").read_text(encoding="utf-8")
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


def test_a_script_of_an_older_version_is_not_there(client, monkeypatch, tmp_path):
    """BUG-220: a page left open over an update must not get the main page in place of its script."""
    from trading_hub import app as A  # noqa: N812
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<p>hub")
    (tmp_path / "assets" / "Find-new.js").write_text("1")
    monkeypatch.setattr(A, "DIST", tmp_path)
    assert client.get("/assets/Find-new.js").status_code == 200
    gone = client.get("/assets/Find-old.js")
    assert gone.status_code == 404 and gone.headers["cache-control"] == "no-store"
    assert client.get("/markets").text == "<p>hub"      # an old address still opens the hub
