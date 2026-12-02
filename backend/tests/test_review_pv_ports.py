"""PV journal, structurer record and Learn tests, ported from PV tests/test_backtest_journal.py, test_v23_records.py and
test_regime_learning.py onto the hub database. PV's engine/demo frames are replaced by small seeded random walks."""
from __future__ import annotations

import random

import numpy as np
import pandas as pd
import pytest

from trading_hub.review import demo, learning
from trading_hub.review import options_journal as OJ
from trading_hub.review import pv_journal as J
from trading_hub.review.store import Db


def random_walk(n=400, seed=1, start=50.0, drift=0.0003, end="2026-11-20"):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=end, periods=n)
    return pd.DataFrame({"Close": start * np.exp(np.cumsum(rng.normal(drift, 0.02, n)))}, index=idx)


def _universe(n_t=3, n=400):
    fr = {"SPY": random_walk(n=n, seed=1)}
    for k in range(n_t):
        fr[f"T{k}"] = random_walk(n=n, seed=10 + k, start=20 + 5 * k, drift=0.0004 * ((k % 5) - 2))
    return fr


@pytest.fixture
def db():
    return Db.memory()


# from: PV tests/test_backtest_journal.py:84
def test_journal_logs_ab_and_bear_once_per_day_and_fills_outcomes(db):
    fr = _universe()
    d0 = fr["T0"].index[-30]
    picks = pd.DataFrame([
        {"ticker": "T0", "setup": "BRK26", "side": "LONG", "grade": "A", "exp_edge": 2.3, "oos_edge": 2.0, "edge20": 2.5,
         "size": "small", "close": float(fr["T0"].loc[d0, "Close"]), "date": d0, "source": "Yahoo", "one_line": "x"},
        {"ticker": "T1", "setup": "MA50", "side": "LONG", "grade": "W", "exp_edge": 0.5, "oos_edge": None, "edge20": 0.4,
         "size": "mid", "close": 1.0, "date": d0, "source": "Yahoo", "one_line": "x"},
        {"ticker": "T2", "setup": "QUIET", "side": "BEAR", "grade": "-", "exp_edge": None, "oos_edge": None, "edge20": -1.0,
         "size": "small", "close": float(fr["T2"].loc[d0, "Close"]), "date": d0, "source": "Yahoo", "one_line": "x"},
    ])
    assert J.log_calls(db, picks, fr) == 3              # every long (W included) + the bearish watch
    assert J.log_calls(db, picks, fr) == 0              # same day again: deduped
    filled = J.fill_outcomes(db, fr)
    df = J.load(db)
    assert set(df["ticker"]) == {"T0", "T1", "T2"} and filled == 9
    assert df.loc[df["ticker"] == "T1", "grade"].iloc[0] == "W"
    r = df[df["ticker"] == "T0"].iloc[0]
    k = fr["T0"].index.get_loc(d0)
    assert r["ret20"] == pytest.approx((fr["T0"]["Close"].iloc[k + 20] / fr["T0"]["Close"].iloc[k] - 1) * 100)
    assert r["spy5"] == pytest.approx((fr["SPY"]["Close"].iloc[k + 5] / fr["SPY"]["Close"].iloc[k] - 1) * 100)
    sm = J.summary(df, 20, min_n=30)
    g = {x["key"]: x for x in sm["rows"] if x["by"] == "group"}
    assert g["Long A"]["n"] == 1 and g["Long A"]["note"] == "too few to judge" and "No new longs" in g
    assert "Long W" in g


# from: PV tests/test_backtest_journal.py:113
def test_journal_leaves_unknown_outcomes_empty(db):
    fr = _universe(n_t=1, n=300)
    d0 = fr["T0"].index[-3]
    picks = pd.DataFrame([{"ticker": "T0", "setup": "BRK26", "side": "LONG", "grade": "B", "exp_edge": 1.2, "oos_edge": 1.0,
                           "edge20": 1.0, "size": "small", "close": 1.0, "date": d0, "source": "Yahoo", "one_line": "x"}])
    J.log_calls(db, picks, fr)
    J.fill_outcomes(db, fr)
    r = J.load(db).iloc[0]
    assert pd.isna(r["ret5"]) and pd.isna(r["ret20"])


def _result(spot=100.0, legs=None, date="2026-01-05", key="bull_put", net_nat=-1.0, max_loss=4.0):
    legs = legs or [{"qty": -1, "right": "P", "strike": 95.0, "expiry": "2026-01-30", "dte": 25},
                    {"qty": 1, "right": "P", "strike": 90.0, "expiry": "2026-01-30", "dte": 25}]
    st = {"key": key, "name": key, "liquidity": "PASS", "spot": spot, "net_mid": net_nat + 0.1, "net_nat": net_nat,
          "max_loss": max_loss, "max_profit": 1.0, "legs": legs}
    return {"account": "MGN", "rows": [{"cs": {"date": date, "ticker": "XYZ", "state": "Pullback to Support"},
                                        "top": [st], "chain": {"source": "test"}}]}


def _frame(start="2026-01-02", n=60, px=100.0, end_px=None):
    idx = pd.bdate_range(start, periods=n)
    c = np.full(n, px)
    if end_px is not None:
        c[10:] = end_px
    return pd.DataFrame({"Close": c}, index=idx)


# from: PV tests/test_v23_records.py:63
def test_options_journal_records_and_scores_at_natural(db):
    assert OJ.record(db, _result()) == 1
    assert OJ.record(db, _result()) == 1 and len(OJ.load(db)) == 1          # same day re-run replaces
    assert OJ.record(db, {**_result(), "demo": True}) == 0
    OJ.fill_outcomes(db, {"XYZ": _frame(end_px=93.0)})
    r = OJ.load(db).iloc[0]
    assert r["status"] == "expired" and r["close_exp"] == 93.0
    assert r["pnl_exp"] == pytest.approx(-2.0 + 1.0)                     # short 95P worth 2 at 93, credit 1 at natural
    assert r["pnl_pct"] == pytest.approx(-25.0) and r["ret20"] == pytest.approx(-7.0)
    sm = OJ.summary(OJ.load(db), min_n=30)
    assert sm["by_structure"][0]["judge"] == "too few to judge"


# from: PV tests/test_v23_records.py:76
def test_options_journal_leaves_calendars_unscored(db):
    legs = [{"qty": 1, "right": "C", "strike": 90.0, "expiry": "2026-03-20", "dte": 74},
            {"qty": -1, "right": "C", "strike": 105.0, "expiry": "2026-01-30", "dte": 25}]
    OJ.record(db, _result(legs=legs, key="diagonal", net_nat=12.0, max_loss=12.0))
    OJ.fill_outcomes(db, {"XYZ": _frame()})
    r = OJ.load(db).iloc[0]
    assert r["status"] == "not scored" and pd.isna(r["pnl_exp"]) and r["ret20"] == pytest.approx(0.0)


# from: PV tests/test_v23_records.py:85
def test_grade_letters_wait_for_30_finished_calls_per_grade(db):
    df = pd.DataFrame({"side": ["LONG"] * 95, "grade": ["A"] * 30 + ["B"] * 35 + ["W"] * 30, "ret20": [1.0] * 94 + [None]})
    g = J.grades_ready(db, df=df)
    assert not g["ready"] and g["counts"] == {"A": 30, "B": 35, "W": 29}
    df.loc[94, "ret20"] = 2.0
    assert J.grades_ready(db, df=df)["ready"]
    assert not J.grades_ready(db)["ready"]                                   # empty journal: hidden


# from: PV tests/test_regime_learning.py:41 (PV's analyse() replaced by the fwd columns it adds)
def test_instances_dedupe_and_forward_returns():
    df = random_walk(n=300, seed=3)
    f = df.assign(vol_ratio=1.0)
    for h in (5, 10, 20):
        f[f"fwd{h}"] = (f["Close"].shift(-h) / f["Close"] - 1) * 100
    p = pd.DataFrame({"SIG_BRK26": False}, index=f.index)
    p.iloc[[100, 105, 120], p.columns.get_loc("SIG_BRK26")] = True
    assert len(learning.instances(p, "BRK26", 10)) == 2
    t = learning.pattern_table(f, p, "BRK26", 10)
    i = 100
    assert t["fwd5"].iloc[0] == pytest.approx((df["Close"].iloc[i + 5] / df["Close"].iloc[i] - 1) * 100)
    s = learning.summarise([t], [f[["fwd5", "fwd10", "fwd20"]]])
    assert list(s["horizon"]) == ["5 days", "10 days", "20 days"]
    assert s["n"].iloc[0] == 2


# from: PV tests/test_regime_learning.py:56
def test_summarise_handles_empty():
    s = learning.summarise([pd.DataFrame()], [])
    assert (s["n"] == 0).all()


# from: PV tests/test_regime_learning.py:61 (quiz half; the scan half is C6's)
def test_quiz_on_demo_frames():
    analysed = demo.learn_frames(n_tickers=6)
    analysed["SPY"] = analysed.pop("DEMO5")
    q = learning.pick_quiz(analysed, random.Random(1), index_like=lambda t: t == "SPY")
    assert q is None or q[2] in ("LONG", "SKIP", "BEAR WATCH")
    qs = learning.pick_quiz_set(analysed, 10, 3, index_like=lambda t: t == "SPY")
    assert 0 < len(qs) <= 10 and len({(a, str(b)) for a, b, *_ in qs}) == len(qs)
    assert "SPY" not in {c[0] for c in qs}
