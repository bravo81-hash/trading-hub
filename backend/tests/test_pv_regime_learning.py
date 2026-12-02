# from: pv tests/test_regime_learning.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_instances_dedupe_and_forward_returns, test_summarise_handles_empty, test_scan_and_quiz_on_demo_universe
import random

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks.engine import analyse, scan
from trading_hub.stocks.regime import breadth_proxy, distribution_days, regime_summary
from trading_hub.stocks.demo import demo_frames, random_walk
from trading_hub.stocks.timeutil import ET, both_zones, session_fraction
import pv_synth as synth

S = load_settings()


def test_distribution_days_rule():
    closes = [100, 99.7, 99.8, 99.0, 99.0]
    vols = [1e6, 2e6, 1e6, 0.5e6, 3e6]
    dd = distribution_days(synth.frame(closes, vols))
    # day1 -0.3% on more volume = yes; day3 -0.8% on less volume = no; day4 flat = no
    assert list(dd) == [False, True, False, False, False]


def test_breadth_panic_proxy():
    frames = {f"T{i}": synth.frame([100, 100, 90], [1e6, 1e6, 1e6]) for i in range(12)}
    b = breadth_proxy(frames, list(frames))
    assert b["down_share"] == 1.0 and b["panic"]


def test_regime_summary_shapes():
    names = ["SPY", "QQQ", "IWM", "XLK", "XLF", "^VIX"]
    frames = demo_frames(names)
    reg = regime_summary(frames, S, [])
    assert set(reg["indexes"]) == {"SPY", "QQQ", "IWM"}
    assert reg["label"] in ("Risk-on", "Mixed", "Risk-off")
    assert reg["vix"] is not None and "XLK" in reg["sectors"]








def test_regime_has_no_distribution_penalty_and_explains_panic(monkeypatch):
    import trading_hub.stocks.regime as R
    names = ["SPY", "QQQ", "IWM", "^VIX"] + [f"S{i}" for i in range(10)]
    frames = demo_frames(names)
    r = R.regime_summary(frames, S, names[4:])
    assert any("normal returns" in n for n in r["notes"])
    expect = sum((1 if x["vs50"] > 0 else -1) + (1 if x["vs200"] > 0 else -1) for x in r["indexes"].values())
    v = r["vix"]["level"]
    expect += 1 if v < 18 else (-2 if v >= 30 else (-1 if v >= 22 else 0))
    assert r["points"] == expect  # distribution days add nothing
    monkeypatch.setattr(R, "breadth_proxy", lambda *a, **k: {"panic": True, "down_share": 0.95})
    r2 = R.regime_summary(frames, S, names[4:])
    assert "mildly bullish" in r2["notes"][0] and "41%" in r2["notes"][0]


def test_time_helpers():
    from datetime import datetime
    assert session_fraction(datetime(2026, 11, 23, 15, 0, tzinfo=ET)) == pytest.approx(0.70)
    assert session_fraction(datetime(2026, 11, 22, 15, 0, tzinfo=ET)) == 1.0  # Sunday
    s = both_zones(datetime(2026, 11, 23, 14, 30, tzinfo=ET))
    assert "14:30 ET" in s and "06:30 Melbourne" in s
