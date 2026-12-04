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
