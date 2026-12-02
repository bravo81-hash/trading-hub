"""Sources (K4-K6, K8) run offline with injected transports, report freshness, and fail cleanly."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import market_fixture as mf
from trading_hub.core import db, freshness
from trading_hub.market import analytics, econ, service
from trading_hub.market.store import Store
from trading_hub.sources import SourceError, cboe, memberships, yfinance_src

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=ZoneInfo("America/New_York"))


class R:
    def __init__(self, text, code=200):
        self.text, self.status_code = text, code


def offline(*_a, **_k):
    raise ConnectionError("no network")


CBOE_CSV = "DATE,OPEN,HIGH,LOW,CLOSE\n11/27/2026,15,16,14,15.5\n11/30/2026,15.5,17,15,16.25\n"
FF = json.dumps([{"title": "CPI m/m", "country": "USD", "date": "2026-12-10T08:30:00-05:00", "impact": "High", "forecast": "0.2%"},
                 {"title": "German ZEW", "country": "EUR", "date": "2026-12-10T05:00:00-05:00", "impact": "High"}])
TV = json.dumps({"result": [{"title": "Non Farm Payrolls", "date": "2026-12-04T13:30:00.000Z", "importance": 1},
                            {"title": "Fed Interest Rate Decision", "date": "2026-12-16T19:00:00.000Z", "importance": 1}]})
FED = '<h4>2026 FOMC Meetings</h4><div class="fomc-meeting__month"><strong>December</strong></div><div class="fomc-meeting__date">15-16</div>'


def router(url, params=None, headers=None, timeout=None):
    if "cboe" in url:
        return R(CBOE_CSV)
    if "faireconomy" in url:
        return R(FF)
    if "tradingview" in url:
        return R(TV)
    if "federalreserve" in url:
        return R(FED)
    return R("", 404)


@pytest.fixture
def st():
    con = db.open_db(":memory:")
    return Store(con), freshness.Registry(con)


def test_cboe_parse_and_refresh(st):
    store, fresh = st
    assert cboe.parse_csv("VIX", CBOE_CSV)[-1] == ("VIX", "2026-11-30", 16.25)
    service.refresh_cboe(store, fresh, router, NOW)
    assert store.series("VIX").iloc[-1] == 16.25 and fresh.status("cboe", NOW)["last_ok"]


def test_cboe_offline_is_failed_not_zero(st):
    store, fresh = st
    with pytest.raises(SourceError):
        service.refresh_cboe(store, fresh, offline, NOW)
    assert store.series("VIX").empty and fresh.status("cboe", NOW)["error"]


def test_bad_cboe_format():
    with pytest.raises(SourceError):
        cboe.parse_csv("VIX", "<html>blocked</html>")


def test_calendar_refresh_and_merge(st):
    store, fresh = st
    assert econ.refresh(store, fresh, router, NOW) == []
    c = econ.calendar(store, "2026-12-01", "2026-12-20", now=NOW)
    titles = [r["title"] for r in c["result"]]
    assert "CPI m/m" in titles and "German ZEW" not in titles
    assert all("ET ·" in r["zones"] and "Melb" in r["zones"] for r in c["result"])
    assert json.loads(store.get_meta("fed:fomc")) == ["2026-12-16"]
    rel = econ.releases(store, NOW)
    assert rel["ok"] and {r["kind"] for r in rel["rows"]} >= {"Payrolls", "FOMC"}


def test_calendar_offline_falls_back_to_schedule(st):
    store, fresh = st
    assert len(econ.refresh(store, fresh, offline, NOW)) == 3
    c = econ.calendar(store, "2026-12-01", "2026-12-12", now=NOW)
    assert c["feed"] == "unavailable" and any(r["source"] == "schedule" for r in c["result"])
    assert not econ.releases(store, NOW)["ok"]


def test_yfinance_injected_download():
    df = pd.DataFrame({"Open": [1.0, 2.0], "High": [1.0, 2.0], "Low": [1.0, 2.0], "Close": [1.0, 2.0], "Adj Close": [0.9, 1.8], "Volume": [10, 20]},
                      index=pd.to_datetime(["2026-11-27", "2026-11-30"]))
    rows = yfinance_src.fetch_bars(["SPY"], download=lambda s, p: df)
    assert ("SPY|adj", "2026-11-30", 1.8, 1.8, 1.8, 1.8, 20.0) in rows
    with pytest.raises(SourceError):
        yfinance_src.fetch_bars(["SPY"], download=lambda s, p: (_ for _ in ()).throw(ConnectionError()))
    assert yfinance_src.yf_symbol("CME_MINI:ES1!") == "ES=F" and yfinance_src.yf_symbol("BRK.B") == "BRK-B"


def test_memberships_parse():
    html = "<table><tr><th>Symbol</th><th>GICS Sector</th></tr><tr><td>BRK.B</td><td>Financials</td></tr></table>"
    assert memberships.parse_sp500(html) == {"BRK-B": "Financials"}
    sheet = pd.DataFrame([["Fund", None], ["Ticker", "Weight"], ["AAPL", "7.1"], ["MSFT", "6.5"]])
    assert memberships.parse_spy_weights(sheet) == {"AAPL": 7.1, "MSFT": 6.5}
    with pytest.raises(SourceError):
        memberships.fetch_members(offline)


def test_breadth_from_members():
    idx = pd.bdate_range("2025-01-01", periods=260)
    px = pd.DataFrame({"A": range(1, 261), "B": range(260, 0, -1)}, index=idx, dtype=float)
    rows = analytics.compute_breadth(px, {"A": "Tech", "B": "Energy"}, [])
    last50 = [v for s, d, v in rows if s == "BR.SPX.50"][-1]
    assert last50 == 50.0
    assert any(s == "BR.SPX.Tech.50" for s, _, _ in rows)


def test_refresh_all_offline_keeps_going(st):
    store, fresh = st
    out = service.refresh_all(store, fresh, get=offline, download=lambda *a: (_ for _ in ()).throw(ConnectionError()), now=NOW)
    assert all("error" in out[k] for k in ("cboe", "yahoo", "history", "breadth"))


def test_d4_summaries_on_fixture():
    s = Store(db.open_db(":memory:"))
    mf.load_store(s)
    v = analytics.volatility(s)
    assert v["shape"] in ("Backwardation", "Full contango", "Mixed") and v["ivts"] > 0
    sec = analytics.sectors(s)
    assert sec["live"] == 13 and sec["offdef"] is not None and len(sec["ratio"]["vals"]) == 90
    x = analytics.cross_asset(s)
    assert x["canary"]["state"] and len(x["pairs"]) == 5
    w = analytics.watchlist(s)
    assert {r["sym"] for r in w["watch"]} == set(analytics.DEFAULT_WATCH) and w["accounts"] is None
    assert analytics.breadth(s)["series"]["BR.SPX.50"]["now"] is None  # missing, not zero
    with pytest.raises(LookupError):
        analytics.ohlcv(s, "INDEX:S5FI")


def test_breadth_prices_tracked_apart_from_members(st, monkeypatch):
    store, fresh = st
    monkeypatch.setattr(memberships, "fetch_members", lambda get=None: ({"AAPL": "Tech"}, []))
    out = service.refresh_all(store, fresh, get=offline, download=lambda *a: (_ for _ in ()).throw(ConnectionError()), now=NOW)
    assert "error" in out["breadth"]
    assert fresh.status("members", NOW)["state"] == "ok" and fresh.status("breadth", NOW)["state"] == "failed"


def test_readiness_without_base_history_is_unknown_not_500(monkeypatch):
    from trading_hub.market import vix_readiness as vr
    s = Store(db.open_db(":memory:"))
    mf.load_store(s)
    real = vr.vixcond_now
    monkeypatch.setattr(vr, "vixcond_now", lambda store, now=None: {**real(store, now), "base": None})
    r = vr.readiness_now(s)
    assert r["base"] is None and r["size"].startswith(("Unknown", "Stand aside"))
