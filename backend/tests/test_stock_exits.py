"""Stocks exit plans (EXITS.md part 1): per-setup plan, held status, drivers. Advice only."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from trading_hub.stocks import exits as X


def _bars(closes, rng=1.0):
    c = pd.Series(closes, index=pd.bdate_range("2025-01-01", periods=len(closes)), dtype=float)
    return pd.DataFrame({"Open": c, "High": c + rng / 2, "Low": c - rng / 2, "Close": c, "Volume": 1e6})


def LV(**k):
    base = {"date": "2026-12-04", "close": 100.0, "atr": 2.0, "ma20": 98.0, "ma50": 95.0, "ma200": 90.0, "low20": 94.0, "high20": 101.0}
    return {**base, **k}


def test_brk26_three_atr_stop_and_50_day_trail_no_target():
    p = X.entry_plan("BRK26", LV())
    assert p["stop"]["level"] == 94.0 and p["stop"]["tag"] == "tested"
    assert p["target"] is None and p["trail"]["level"] == 95.0
    assert p["r"] == 6.0 and p["size"]["shares_per_1k"] == 166 and p["size"]["risk_pct"] == [0.5, 1.0]


def test_ma50_stop_under_the_50_day_kept_between_1_and_2_5_atr():
    assert X.entry_plan("MA50", LV(ma50=97.0))["stop"]["level"] == 96.0          # 97 − 1, 2 ATR away
    far = X.entry_plan("MA50", LV(ma50=90.0))["stop"]
    assert far["level"] == 95.0 and "2.5 ATR" in far["basis"]
    near = X.entry_plan("MA50", LV(ma50=100.5))["stop"]
    assert near["level"] == 98.0 and "1 ATR" in near["basis"]


def test_wash_target_3r_half_size_never_add_and_driver_halving():
    p = X.entry_plan("WASH", LV())
    assert p["stop"]["level"] == 96.0 and p["target"]["level"] == 112.0 and p["trail"] is None
    assert p["size"]["risk_pct"] == [0.25, 0.5] and "Never add" in p["adds"] and p["time"]["tag"] == "judgement"
    assert X.entry_plan("BRK26", LV(), half=True)["size"]["risk_pct"] == [0.25, 0.5]


def test_non_long_or_missing_levels_are_missing():
    assert X.entry_plan("QUIET", LV())["status"] == "missing"
    assert X.entry_plan(None, LV())["status"] == "missing"
    assert X.entry_plan("BRK26", None)["status"] == "missing"


def test_levels_from_bars():
    lv = X.levels(_bars(np.linspace(50, 100, 250)))
    assert lv["close"] == 100.0 and abs(lv["atr"] - 1.0) < 0.3 and lv["ma50"] < 100 and lv["ma200"] < lv["ma50"]
    assert X.levels(_bars([1.0] * 30)) is None


E = {"accounts": ["SMSF"], "public_accounts": ["SMSF"], "structures": ["ZEBRA (SMSF)"], "public_structures": ["ZEBRA (SMSF)"], "bias": "Long exposure"}
T = date(2026, 12, 4)


def test_held_status_hold_review_act():
    h = X.held_plan("AAPL", E, [], LV(), T)
    assert h["status"] == "hold" and h["line"] == 94.0 and h["hard"] == 90.0 and any("ZEBRA" in r for r in h["rules"])
    r = X.held_plan("CVX", E, [], LV(close=93.0), T)
    assert r["status"] == "review" and r["line"] == 94.0 and r["hard"] == 90.0
    a = X.held_plan("NKE", E, [], LV(close=85.0), T)
    assert a["status"] == "act" and a["line"] == 98.0


def test_short_put_through_the_strike_is_act_even_in_an_uptrend():
    legs = [{"secType": "OPT", "right": "P", "qty": -1, "strike": 105.0, "expiry": "2026-12-18"}]
    h = X.held_plan("TSCO", E, legs, LV(), T)
    assert h["status"] == "act" and h["flags"][0]["dte"] == 14 and "roll out" in h["flags"][0]["text"]
    otm = [{**legs[0], "strike": 95.0}]
    assert X.held_plan("TSCO", E, otm, LV(), T)["status"] == "hold"


def test_no_bars_is_missing_not_hold():
    assert X.held_plan("XYZ", E, [], None, T)["status"] == "missing"


def test_drivers_tail_and_headwinds_and_half_size():
    rng = np.random.default_rng(1)
    base = np.cumsum(rng.normal(0, 0.01, 200))
    stock = pd.Series(100 * np.exp(base + rng.normal(0, 0.002, 200)), index=pd.bdate_range("2026-01-01", periods=200))
    falling = pd.Series(100 * np.exp(base - np.linspace(0, 0.5, 200)), index=stock.index)   # same moves, downtrend
    dollar = pd.Series(100 * np.exp(-base + np.linspace(0, 0.5, 200)), index=stock.index)   # opposite moves, uptrend
    get = {"SPY": falling, "XLK": falling, "DX-Y.NYB": dollar}.get
    d = X.drivers("AAA", stock, get)
    by = {r["sym"]: r for r in d["rows"] if r["sym"]}
    assert by["XLK"]["role"] == "sector" and by["XLK"]["corr"] > 0.9 and by["XLK"]["effect"] == "headwind"
    assert by["DX-Y.NYB"]["corr"] < -0.9 and by["DX-Y.NYB"]["effect"] == "headwind"
    assert d["main_macro"] == "DX-Y.NYB" and d["half_size"] is True
    assert by["^TNX"]["corr"] is None and by["^TNX"]["why"] == "no bars"      # missing stays missing
    assert X.drivers("AAA", stock[:30], get)["status"] == "missing"


def test_held_plans_skips_index_options_and_missing_positions():
    assert X.held_plans(None, None, None, None)["status"] == "missing"

    class Store:
        def bars(self, s):
            return pd.DataFrame()

        def closes(self, s):
            return pd.Series(dtype=float)
    pos = {"status": "ok", "rows": [], "agg": {"SPX": {**E}, "AAPL": {**E}}}
    out = X.held_plans(pos, None, None, Store())
    assert [r["ticker"] for r in out["rows"]] == ["AAPL"] and out["rows"][0]["status"] == "missing"


def test_routes_answer_without_a_scan():
    from trading_hub.app import app
    c = TestClient(app, base_url="http://localhost:8800")
    assert c.get("/api/stocks/held-plans").json()["status"] == "missing"
    r = c.get("/api/stocks/exit-plan", params={"ticker": "AAPL"}).json()
    assert r["plan"]["status"] == "missing"


def test_bearish_structures_are_not_judged_on_the_long_trend():
    e = {**E, "public_structures": ["bear call spread (MGN)"], "bias": "Mixed/Spread"}
    h = X.held_plan("XYZ", e, [], LV(close=85.0), T)
    assert h["short"] is True and h["status"] == "review" and "Short exposure" in h["why"]


def test_chart_states_get_default_plans_labelled_judgement():
    t = X.entry_plan("TREND", LV())
    assert t["stop"]["level"] == 94.0 and t["stop"]["tag"] == "judgement" and t["from_state"] is True
    rg = X.entry_plan("RANGE", LV())
    assert rg["target"]["level"] == 108.0 and rg["size"]["risk_pct"] == [0.25, 0.5]
    under = X.entry_plan("BRK26", LV(ma50=101.0))
    assert "after a close above" in under["trail"]["basis"]
    assert X.STATE_SETUP.get("Downtrend / Avoid") is None


def test_the_most_correlated_stocks_are_the_same_as_one_by_one_when_their_bars_have_gaps():
    rng = np.random.default_rng(3)
    d, m = pd.bdate_range("2025-01-01", periods=300), rng.normal(0, .01, 300)
    closes = {}
    for i in range(60):
        s = pd.Series(100 * np.exp(np.cumsum(m * rng.uniform(0, 1.5) + rng.normal(0, .01, 300))), index=d)
        closes[f"T{i}"] = s.drop(s.index[rng.choice(300, int(rng.integers(1, 270)), replace=False)]) if i % 3 else s
    P, r = X.Peers(closes), X._rets(closes["T0"])
    want = sorted(((p[0], t) for t in P.names if t != "T0" for p in [X._pair(r, P.rets[t].dropna())] if p), reverse=True)
    assert len(want) > 20 and P.top(r, "T0", 20) == [t for _, t in want[:20]]
