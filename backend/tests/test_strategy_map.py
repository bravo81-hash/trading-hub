"""6 Dec 2026 strategy map: stocks = the structurer's own plan() grid + a causal trail; index = the two validated vol gates."""
from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import security
from trading_hub.index import service as IS
from trading_hub.index import strategy_map as IM
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks import strategy_map as SM

client = TestClient(app, base_url="http://localhost:8800")
H = {"X-Hub-Token": security.TOKEN}


def test_stock_grid_is_the_structurer_plan():
    g = SM.grid("Mega-Cap Liquid")
    assert len(g) == len(SM.ROWS) and all(len(r) == 3 for r in g)
    for i, (state, _) in enumerate(SM.ROWS[:4]):
        for j, reg in enumerate(SM.COLS):
            assert [x["key"] for x in g[i][j]] == OB.plan(state, reg, "Mega-Cap Liquid")
    pull_rich = g[SM.ROW_OF["Pullback to Support"]][2]
    assert "jade" in [x["key"] for x in pull_rich]
    assert [x["caution"] for x in pull_rich if x["key"] == "big_lizard"] == [True]
    # colour family + SMSF flag ride on each item (same-expiry 4-leg combos are a Check, like the cards)
    assert all(x["family"] in ("debit", "credit", "combo") for r in g for c in r for x in c)
    assert {x["key"]: x["smsf"] for x in pull_rich}["jade"] == "Check"
    assert all(x["smsf"] == "Allowed" for x in g[0][0])
    down = g[SM.ROW_OF["Downtrend / Avoid"]]
    assert all([x["key"] for x in c] == ["bear_ir"] and c[0]["hedge_only"] for c in down)


def test_stock_map_missing_before_a_run_then_placed_after_the_demo_structurer():
    # a fresh app state may already hold a run from another test: only check the shape when missing
    m = client.get("/api/stocks/strategy-map").json()
    if m["status"] == "missing":
        assert m["why"] and m["grid"]
    r = client.post("/api/stocks/scan", headers=H, json={"demo": True, "r2000": False, "use_defaults": False, "pasted": "NVDA AAPL SPY"})
    assert r.status_code == 200, r.text
    s = client.post("/api/stocks/structurer", headers=H, json={"demo": True, "account": "MGN", "tickers": ["NVDA"]})
    assert s.status_code == 200, s.text
    m = client.get("/api/stocks/strategy-map", params={"ticker": "NVDA"}).json()
    assert m["status"] == "ok" and m["ticker"] == "NVDA" and "NVDA" in m["tickers"]
    assert m["now"]["state"] and m["now"]["row"] is not None
    # demo data saves no IV: the trail days are missing, said so, never placed on a guessed column
    assert len(m["trail"]) + len(m["trail_missing"]) <= SM.TRAIL
    assert all(p["col"] is not None for p in m["trail"])
    assert client.get("/api/stocks/strategy-map", params={"ticker": "ZZZZ"}).json()["status"] == "missing"


class _Store:
    def __init__(self, cols: dict):
        idx = pd.date_range("2026-11-30", periods=5, freq="B")
        self.d = {k: pd.Series(v, index=idx) for k, v in cols.items()}

    def dseries(self, s):
        if s not in self.d:
            raise KeyError(s)
        return self.d[s]

    def get_meta(self, _k):
        return None


def _patch(monkeypatch, cols):
    monkeypatch.setattr(IS, "store_of", lambda st: _Store(cols))


def test_index_map_reads_the_gates_and_the_trail(monkeypatch):
    _patch(monkeypatch, {"VIX": [16, 16, 16, 16, 16.0], "VIX3M": [18, 18, 18, 18, 19.0], "VIX9D": [15, 15, 15, 15, 14.0],
                         "SKEW": [125, 125, 125, 125, 118.0]})
    m = client.get("/api/index/strategy-map").json()
    assert m["status"] == "ok"
    assert m["now"]["term"] == round(16 / 19, 3) and m["now"]["front"] == round(14 / 16, 3)
    fams = {f["family"]: f for f in m["families"]}
    assert fams["a14"]["fits"] is True and fams["f49"]["fits"] is True and fams["a14"]["zone"] == "both"
    skew = next(g for g in m["gates"] if g["name"] == "SKEW")
    assert skew["warn"] is True and skew["ok"] is None
    assert len(m["trail"]) == IM.TRAIL and m["trail"][0]["date"] < m["trail"][-1]["date"]
    assert {u["family"] for u in m["untested"]} == {"put_cal", "call_cal", "fly"}


def test_index_map_front_stress_dims_a14_only(monkeypatch):
    _patch(monkeypatch, {"VIX": [16.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [17.0] * 5})
    fams = {f["family"]: f for f in client.get("/api/index/strategy-map").json()["families"]}
    assert fams["a14"]["fits"] is False and fams["f49"]["fits"] is True and fams["put_bwb"]["fits"] is True


def test_index_map_missing_is_missing_not_a_pass(monkeypatch):
    _patch(monkeypatch, {})
    m = client.get("/api/index/strategy-map").json()
    assert m["status"] == "missing" and "VIX" in m["why"]
    assert all(f["fits"] is None for f in m["families"]) and m["trail"] == []


def test_index_map_locks_call_side_two_expiry_structures_for_the_smsf(monkeypatch):
    _patch(monkeypatch, {"VIX": [16.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [15.0] * 5})
    u = {x["family"]: x for x in client.get("/api/index/strategy-map", params={"account": "SMSF"}).json()["untested"]}
    assert u["call_cal"]["locked"] and u["fly"]["locked"] and not u["put_cal"]["locked"]
    u = {x["family"]: x for x in client.get("/api/index/strategy-map", params={"account": "MGN"}).json()["untested"]}
    assert not any(x["locked"] for x in u.values())
