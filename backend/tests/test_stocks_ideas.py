"""4 Dec Stocks ideas: scan + structurer joined, a verdict per ticker, IV percentile first, 5-step graph per structure."""
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import security
from trading_hub.stocks import ideas

client = TestClient(app, base_url="http://localhost:8800")
H = {"X-Hub-Token": security.TOKEN}


def test_no_run_is_missing():
    assert client.get("/api/stocks/ideas").json()["status"] == "missing"


def test_ideas_join_scan_and_structurer():
    client.post("/api/stocks/scan", headers=H, json={"demo": True, "r2000": False, "use_defaults": False, "pasted": "NVDA AAPL MSFT SPY"})
    assert client.post("/api/stocks/structurer", headers=H, json={"demo": True, "account": "MGN", "tickers": []}).status_code == 200
    d = client.get("/api/stocks/ideas").json()
    assert d["status"] == "ok" and d["rows"]
    order = [ideas.ORDER[r["verdict"]] for r in d["rows"]]
    assert order == sorted(order)
    built = [r for r in d["rows"] if r["best"]]
    assert built and all(r["verdict"] in ("Take", "Watch", "Held") for r in built)
    assert all(r["skip_why"] for r in d["rows"] if not r["best"])
    r = built[0]
    # no saved IV days and no IBKR history here: the percentile is missing with a reason, never 0
    assert r["iv"]["pctile"] is None and r["iv"]["pct_why"]
    g = client.get("/api/stocks/ideas/graph", params={"ticker": r["ticker"], "i": 0}).json()
    assert g["status"] == "ok" and g["steps"][0]["label"] == "T+0" and g["steps"][-1]["label"] == "Expiry"
    assert client.get("/api/stocks/ideas/graph", params={"ticker": "ZZZZ"}).json()["status"] == "missing"


def test_iv_prefers_saved_days_then_ibkr_history():
    own = {"iv": 30, "pctile": None, "rank": None, "n_hist": 3}
    got = ideas._iv(own, {"iv_percentile": 82.0, "iv_rank": 40.0, "samples": 251})
    assert got["pctile"] == 82.0 and got["rank"] == 40.0 and got["pct_source"] == "IBKR 1-year IV"
    assert ideas._iv({**own, "pctile": 55, "n_hist": 30}, {"iv_percentile": 82.0})["pctile"] == 55


def test_verdict_rules():
    assert ideas._verdict(None, False)[0] == "Skip"
    assert ideas._verdict({"liquidity": "PASS"}, False)[0] == "Take"
    v, why = ideas._verdict({"liquidity": "PASS", "earnings_span": True}, False)
    assert v == "Watch" and "earnings" in why[0]


def test_a_stock_with_an_old_chart_never_passes():
    """BUG-214: XLE read "Passes every rule" on a chart that stopped a week before its option prices; the rest of the scan was current."""
    card = {"key": "bull_call", "liquidity": "PASS", "legs": []}
    row = lambda day, held=False: {"cs": {"ticker": "XLE", "date": day}, "held": held, "top": [card], "chain": {"spot": 62.65, "fetched_at": "2026-12-30T15:18:00-05:00"}}  # noqa: E731
    says, why = ideas.verdict(row("2026-12-21"), card)
    assert says == "Watch" and why == ["its chart stops at 21 Dec, 6 sessions before its option prices: the setup may be gone"]
    assert ideas.verdict(row("2026-12-30"), card) == ("Take", [])
    assert ideas.verdict(row("2026-12-29"), card)[1][0].startswith("its chart stops at 29 Dec, 1 session before")
    assert ideas.verdict(row("2026-12-21", held=True), card)[0] == "Held"
    out = ideas.build(None, {"rows": [row("2026-12-21")]})
    assert out["rows"][0]["verdict"] == "Watch" and out["counts"]["Take"] == 0
    assert ideas.build(None, {"rows": [row("2026-12-21")], "demo": True})["rows"][0]["verdict"] == "Take"      # made-up charts have made-up days


def test_a_chart_without_a_day_does_not_pass_and_an_odd_time_breaks_nothing():
    """BUG-227: with no day on the chart nobody can say it is new enough."""
    from trading_hub.stocks import ideas
    card, at = {"liquidity": "PASS"}, {"fetched_at": "2026-12-30T15:00:00-05:00"}
    assert ideas.verdict({"cs": {"date": "2026-12-30"}, "chain": at}, card)[0] == "Take"
    assert ideas.verdict({"cs": {}, "chain": at}, card) == ("Watch", ["the day its chart stops isn't known"])
    assert ideas.verdict({"cs": {}, "chain": at}, card, demo=True)[0] == "Take"
    # BUG-231: a day that can't be read, or options read at an unknown time, is not known either
    for day in ("soon", "2026-13-40", "2026-1-2"):
        assert ideas.verdict({"cs": {"date": day}, "chain": at}, card) == ("Watch", ["the day its chart stops isn't known"]), day
    for chain in (None, {}, {"fetched_at": "yesterday"}):
        assert ideas.verdict({"cs": {"date": "2026-12-30"}, "chain": chain}, card) == ("Watch", ["when its option prices were read isn't known"]), chain
    assert ideas.chart_to({"cs": {"date": "2026-12-01"}, "chain": {"fetched_at": "yesterday"}}) is None
