# from: pv tests/test_weekly_calendar.py (ported for C6: imports point at trading_hub.stocks)
"""NYSE calendar + weekly bars: holiday weeks, mid-week partials, pandas-3 int volume."""

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks.weekly import holidays, sessions_in_week, to_weekly, week_is_finished
from trading_hub.stocks.engine import analyse, evaluate, compute_features
from trading_hub.stocks.timeutil import ET

S = load_settings()
FIX = Path(__file__).parent / "fixtures" / "pv"


def real(t):
    df = pd.read_csv(FIX / f"{t}.csv", index_col=0, parse_dates=True)
    assert df["Volume"].dtype == np.int64
    return df


def test_nyse_holidays_known_dates():
    h = {x.date() for x in holidays()}
    for d in ["2025-04-18", "2025-11-27", "2025-12-25", "2026-01-19", "2026-04-03", "2026-06-19", "2026-11-26"]:
        assert pd.Timestamp(d).date() in h
    assert sessions_in_week(pd.Timestamp("2025-04-18")) == 4  # Good Friday
    assert sessions_in_week(pd.Timestamp("2026-11-27")) == 4  # Thanksgiving
    assert sessions_in_week(pd.Timestamp("2026-11-20")) == 5


def _days(dates, vol=1_000_000):
    idx = pd.DatetimeIndex(dates)
    c = np.linspace(100, 101, len(idx))
    return pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Volume": np.full(len(idx), vol, dtype=np.int64)}, index=idx)


def test_holiday_week_is_complete_after_the_week_and_not_prorated():
    df = _days(["2025-04-14", "2025-04-15", "2025-04-16", "2025-04-17"])
    w = to_weekly(df, now=datetime(2025, 4, 21, 10, 0, tzinfo=ET))
    assert len(w) == 1 and not bool(w["partial"].iloc[-1]) and w["Volume"].iloc[-1] == pytest.approx(4e6)
    # v1 bug: a 4-session holiday week was flagged partial forever and pro-rated by 5/4
    assert week_is_finished(pd.Timestamp("2025-04-17"), datetime(2025, 4, 17, 17, 0, tzinfo=ET))


def test_midweek_partial_is_prorated_by_real_sessions():
    df = _days(["2025-04-14", "2025-04-15", "2025-04-16"])
    w = to_weekly(df, now=datetime(2025, 4, 16, 12, 0, tzinfo=ET))
    assert bool(w["partial"].iloc[-1]) and w["Volume"].iloc[-1] == pytest.approx(3e6 * 4 / 3)


def test_pandas3_int_volume_does_not_raise():
    df = real("AAPL")
    w = to_weekly(df, now=datetime(2026, 11, 22, 12, 0, tzinfo=ET))
    assert w["Volume"].dtype.kind == "f" and not bool(w["partial"].iloc[-1])
    assert w.index[-1].date().isoformat() == "2026-11-20"


@pytest.mark.parametrize("ticker", ["AAPL", "CAVA"])
@pytest.mark.parametrize("cut", ["2026-11-17", "2026-11-18"])  # Tuesday, Wednesday
def test_midweek_run_on_real_bars(ticker, cut):
    df = real(ticker).loc[:cut]
    spy = real("SPY").loc[:cut]["Close"]
    now = datetime.fromisoformat(cut + "T15:00:00").replace(tzinfo=ET)
    w = to_weekly(df, now=now)
    assert bool(w["partial"].iloc[-1])
    f, p = analyse(df, spy, S)
    r = f.iloc[-1]
    assert r["wk_days"] == (2 if cut.endswith("17") else 3) and not bool(r["wk_end"])
    assert np.isfinite(r["wk_vol_ratio"]) and 0 <= r["wk_clv"] <= 1
    size = {"size": "mid", "cap": 5e9, "src": "test"}
    pk = evaluate(ticker, f, p, S, -1, size=size)
    assert pk.side in ("LONG", "BEAR", "SKIP")
    # a weekly heavy-up signal can only be taken on a finished week
    assert not any(h["code"] == "WKUP" and h["bars_ago"] == 0 for h in pk.hits)


def test_features_are_causal_on_real_bars():
    """Recomputing on data cut at day i gives the same row i as the full run (no look-ahead)."""
    df, spy = real("CAVA"), real("SPY")["Close"]
    f_full, p_full = analyse(df, spy, S)
    for i in (len(df) - 31, len(df) - 12, len(df) - 3):
        f_cut, p_cut = analyse(df.iloc[: i + 1], spy.iloc[: i + 1], S)
        cols = [c for c in f_full.columns if not c.startswith("fwd") and f_full[c].dtype.kind in "fib"]
        a, b = f_full[cols].iloc[i], f_cut[cols].iloc[-1]
        for c in cols:
            if c.startswith("wk_") or c in ("wk_end",):
                continue  # the weekly bar is week-to-date by design; checked separately
            x, y = a[c], b[c]
            assert (pd.isna(x) and pd.isna(y)) or x == pytest.approx(y, rel=1e-9, abs=1e-9), (i, c, x, y)
        sig = [c for c in p_full.columns if c.startswith("SIG_") or c in ("BRK26", "MA50", "WASH", "QUIET", "FAIL")]
        for c in sig:
            assert bool(p_full[c].iloc[i]) == bool(p_cut[c].iloc[-1]), (i, c)


def test_week_end_flag_is_calendar_based():
    from trading_hub.stocks.weekly import is_last_session_of_week
    d = pd.DatetimeIndex(["2025-04-16", "2025-04-17", "2026-11-18", "2026-11-20", "2026-11-25"])
    assert list(is_last_session_of_week(d)) == [False, True, False, True, False]
