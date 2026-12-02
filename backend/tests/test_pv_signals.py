# from: pv tests/test_signals.py (ported for C6: imports point at trading_hub.stocks)
"""v2 signal logic on synthetic data. Research/education only."""

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings, parse_pasted
from trading_hub.stocks.engine import analyse, classify, compute_features, evaluate, base_points, evidence_map
import pv_synth as synth

S = load_settings()
SPY = synth.flat_spy()
SMALL = {"size": "small", "cap": 1.2e9, "src": "market cap"}
MID = {"size": "mid", "cap": 5e9, "src": "market cap"}
LARGE = {"size": "large", "cap": 300e9, "src": "market cap"}


def call(df, size=SMALL, scale=1.0, i=-1, ev=None, **kw):
    f, p = analyse(df, SPY, S, scale)
    return f, p, evaluate("TEST", f, p, S, i, size=size, evmap=evidence_map(ev), **kw)


def test_volume_ratio_uses_prior_50_days_only():
    df = synth.frame(np.full(80, 100.0), np.r_[np.full(79, 1e6), 3e6])
    f = compute_features(df, SPY, S["rules"])
    assert f["vol_ratio"].iloc[-1] == pytest.approx(3.0)
    assert f["vol_avg"].iloc[-1] == pytest.approx(1e6)


def test_intraday_projection_scales_only_last_bar():
    df = synth.frame(np.full(80, 100.0), np.full(80, 1e6))
    f = compute_features(df, SPY, S["rules"], last_volume_scale=2.0)
    assert f["vol_ratio"].iloc[-1] == pytest.approx(2.0)
    assert f["vol_ratio"].iloc[-2] == pytest.approx(1.0)


def test_heavy_volume_26w_breakout_is_long_with_rule_tags():
    f, p, pk = call(synth.breakout())
    assert pk.side == "LONG" and pk.setup == "BRK26" and pk.grade in ("A", "B", "W")
    tags = [t for t, _ in pk.reasons]
    assert any("Rule 2" in t for t in tags) and any("Rule 1" in t for t in tags) and any(t == "Size" for t in tags)
    assert pk.invalidation_level == pytest.approx(f["hi26_prior"].iloc[-1])
    assert "Defined risk" in pk.option_theme and "education" in pk.option_theme


def test_index_like_gets_no_volume_call():
    _, _, pk = call(synth.breakout(), {"size": "index", "cap": None, "src": "index"}, index_like=True)
    assert pk.side == "INDEX" and pk.score == 0 and any("Rule 5" in t for t, _ in pk.reasons)


def test_light_volume_breakout_is_dont_chase_not_short():
    _, p, pk = call(synth.breakout(vol_mult=0.8))
    assert pk.side == "SKIP" and bool(p["BRK26_LIGHT"].iloc[-1])
    assert "don't chase" in pk.dont_chase.lower() and "not a short" in pk.dont_chase


def test_breakout_on_1_3x_is_not_long():
    _, _, pk = call(synth.breakout(vol_mult=1.3))
    assert pk.side != "LONG"


def test_never_short_heavy_selling_into_lows():
    f, p, pk = call(synth.heavy_selloff_to_low())
    assert pk.side not in ("SHORT", "BEAR") and pk.washout_watch
    for df in (synth.heavy_selloff_to_low(), synth.quiet_slide(), synth.washout_reversal(), synth.failed_rally()):
        f2, p2 = analyse(df, SPY, S)
        assert not (p2["HEAVY_SELL_LOW"] & p2["SIG_QUIET"]).any()
        assert not (p2["HEAVY_SELL_LOW"] & p2["SIG_FAIL"]).any()


def test_quiet_slide_is_bearish_watch_not_a_short():
    _, _, pk = call(synth.quiet_slide(), SMALL)
    assert pk.side == "BEAR" and pk.setup == "QUIET" and pk.grade == "-" and pk.option_theme == ""
    assert pk.invalidation_level is not None


def test_quiet_slide_large_cap_is_not_listed():
    _, _, pk = call(synth.quiet_slide(), LARGE)
    assert pk.side == "SKIP"


def test_short_promoted_only_when_evidence_shows_edge():
    ev = {"rows": [{"code": "QUIET", "size": "small", "n": 400, "edge": -2.5, "t": -3.1},
                   {"code": "QUIET", "size": "all", "n": 900, "edge": -2.0}]}
    _, _, pk = call(synth.quiet_slide(), SMALL, ev=ev)
    assert pk.side == "BEAR"                     # v2.3 (answer 3): "No new longs" is a filter, never promoted by default
    S["shorts"]["allow_promote"] = True
    try:
        _, _, pk = call(synth.quiet_slide(), SMALL, ev=ev)
    finally:
        S["shorts"]["allow_promote"] = False
    assert pk.side == "SHORT" and pk.score < 0
    noisy = {"rows": [{"code": "QUIET", "size": "small", "n": 400, "edge": -2.5, "t": -0.9},
                      {"code": "QUIET", "size": "all", "n": 900, "edge": -2.0}]}
    assert call(synth.quiet_slide(), SMALL, ev=noisy)[2].side == "BEAR"
    weak = {"rows": [{"code": "QUIET", "size": "small", "n": 400, "edge": -0.4, "t": -3.0},
                     {"code": "QUIET", "size": "all", "n": 900, "edge": -0.4}]}
    _, _, pk2 = call(synth.quiet_slide(), SMALL, ev=weak)
    assert pk2.side == "BEAR"


def test_washout_reversal_small_cap_long_large_cap_watch_only():
    _, _, pk = call(synth.washout_reversal(), SMALL)
    assert pk.setup == "WASH" and pk.side == "LONG" and pk.invalidation_level == pytest.approx(93.5)
    assert any("Rule 3" in t for t, _ in pk.reasons)
    _, _, big = call(synth.washout_reversal(), LARGE)
    assert big.side != "LONG" and "large cap" in big.washout_watch.lower()


def test_failed_light_volume_rally_is_bearish_watch():
    _, _, pk = call(synth.failed_rally(), MID)
    assert pk.setup == "FAIL" and pk.side == "BEAR"


def test_weekly_contradiction_vetoes_daily_breakout():
    df = synth.breakout()
    f = compute_features(df, SPY, S["rules"])
    f.loc[f.index[-1], "wk_clv"] = 0.2
    p = classify(f, S["rules"])
    assert p["raw_setup"].iloc[-1] == "BRK26" and p["setup"].iloc[-1] == ""
    pk = evaluate("T", f, p, S, size=SMALL)
    assert pk.side != "LONG" or pk.setup == "WKUP"


def test_setup_persists_while_level_holds_then_expires():
    df = synth.breakout()
    lvl = None
    # two quiet days that hold above the breakout level
    for k in range(2):
        idx = df.index[-1] + pd.offsets.BDay(1)
        df.loc[idx] = [108.0, 108.6, 107.6, 108.2, 0.9e6]
    f, p, pk = call(df)
    assert pk.side == "LONG" and pk.setup == "BRK26" and pk.bars_ago == 2
    lvl = pk.invalidation_level
    # decayed score is below the same-day score
    _, _, fresh = call(synth.breakout())
    assert pk.score < fresh.score
    # a close back below the level kills it
    idx = df.index[-1] + pd.offsets.BDay(1)
    df.loc[idx] = [106.0, 106.2, lvl - 2.5, lvl - 2.0, 0.9e6]
    _, _, gone = call(df)
    assert not (gone.side == "LONG" and gone.setup == "BRK26")


def test_old_setup_beyond_window_expires():
    df = synth.breakout()
    for k in range(6):
        idx = df.index[-1] + pd.offsets.BDay(1)
        df.loc[idx] = [108.0, 108.6, 107.6, 108.2, 0.9e6]
    _, _, pk = call(df)
    assert not any(h["code"] == "BRK26" for h in pk.hits)


def test_pinned_price_gets_no_signal():
    df = synth.breakout()
    c = df["Close"].copy()
    df["High"], df["Low"] = c * 1.001, c * 0.999
    _, _, pk = call(df)
    assert pk.side == "SKIP" and pk.pinned and "pinned" in pk.skip_reason


def test_flat_quiet_tape_is_skip():
    df = synth.frame(np.full(300, 100.0) + np.sin(np.arange(300) / 5), np.full(300, 1e6))
    _, _, pk = call(df)
    assert pk.side == "SKIP"


def test_rs_vs_spy():
    df = synth.frame(np.linspace(100, 150, 300), np.full(300, 1e6))
    f = compute_features(df, SPY, S["rules"])
    assert f["rs"].iloc[-1] > 0
    f2 = compute_features(df, pd.Series(np.linspace(100, 300, 300), index=df.index), S["rules"])
    assert f2["rs"].iloc[-1] < 0


def test_weekly_features_week_to_date():
    df = synth.breakout()
    f = compute_features(df, SPY, S["rules"])
    r = f.iloc[-1]
    assert r["wk_days"] == 5 and r["wk_clv"] > 0.9 and bool(r["wk_end"])
    assert r["wk_vol_ratio"] == pytest.approx((4e6 + 2.5e6) / 5e6, rel=0.05)


def test_parse_pasted():
    assert parse_pasted("aapl, msft  $nvda\nbrk.b aapl") == ["AAPL", "MSFT", "NVDA", "BRK-B"]


def test_no_bearish_lean_after_heavy_selling_into_lows():
    df = synth.quiet_slide()
    idx = df.index[-1] + pd.offsets.BDay(1)
    last = df["Close"].iloc[-1]
    df.loc[idx] = [last, last * 1.002, last * 0.95, last * 0.955, 4e6]
    _, _, pk = call(df, SMALL)
    assert pk.side not in ("BEAR", "SHORT") and pk.washout_watch


def test_bearish_watch_dropped_when_size_evidence_is_bullish():
    ev = {"rows": [{"code": "QUIET", "size": "mid", "n": 600, "edge": 1.4, "t": 1.5},
                   {"code": "QUIET", "size": "all", "n": 1700, "edge": 0.5}]}
    _, _, pk = call(synth.quiet_slide(), MID, ev=ev)
    assert pk.side == "SKIP" and "not bearish" in pk.skip_reason


# ---------------- v2.1

def _ev(rows, rel=1.0, cells=None, pool=None):
    ev = {"rows": rows, "oos": {"reliability": rel}}
    if cells is not None:
        ev["oos"]["cells"] = cells
    if pool is not None:
        ev["oos"]["pool"] = pool
    return ev


def test_bucket_evidence_shrunk_toward_pooled_sets_grade():
    rows = [{"code": "BRK26", "size": "all", "n": 2000, "edge": 1.0},
            {"code": "BRK26", "size": "small", "n": 400, "edge": 3.0},
            {"code": "BRK26", "size": "large", "n": 1500, "edge": 0.3}]
    pooled = 1.0 * 2000 / 2100
    eb_small = (400 * 3.0 + 300 * pooled) / 700
    _, _, small = call(synth.breakout(), SMALL, ev=_ev(rows))
    assert small.exp_edge == pytest.approx(eb_small, abs=1e-3) and small.grade == "A"
    assert small.edge20 == pytest.approx(3.0) and small.edge_n == 400
    _, _, large = call(synth.breakout(), LARGE, ev=_ev(rows))
    assert large.exp_edge == pytest.approx((1500 * 0.3 + 300 * pooled) / 1800, abs=1e-3) and large.grade == "W"


def test_fallback_uses_in_sample_points_times_reliability():
    rows = [{"code": "BRK26", "size": "all", "n": 2000, "edge": 1.0},
            {"code": "BRK26", "size": "small", "n": 400, "edge": 3.0}]
    _, _, full = call(synth.breakout(), SMALL, ev=_ev(rows))
    _, _, half = call(synth.breakout(), SMALL, ev=_ev(rows, rel=0.5))
    assert half.exp_edge == pytest.approx(full.exp_edge * 0.5, abs=1e-3) and half.grade == "B"
    assert half.eb_edge == pytest.approx(full.eb_edge)        # points are unchanged; only the grade basis moves


def test_grade_comes_from_out_of_sample_cell_shrunk_to_pool():
    rows = [{"code": "BRK26", "size": "all", "n": 2000, "edge": 1.0},
            {"code": "BRK26", "size": "small", "n": 400, "edge": 3.0}]
    cells = [{"setup": "BRK26", "size": "small", "n": 600, "edge": 3.0}, {"setup": "BRK26", "size": "large", "n": 50, "edge": 5.0}]
    pool = {"n": 4000, "edge": 1.2}
    _, _, pk = call(synth.breakout(), SMALL, ev=_ev(rows, cells=cells, pool=pool))
    assert pk.exp_edge == pytest.approx((600 * 3.0 + 200 * 1.2) / 800, abs=1e-3) and pk.grade == "A"
    assert pk.oos_edge == pytest.approx(3.0) and pk.oos_n == 600
    assert any("Points = walk-forward edge" in t for _, t in pk.reasons)
    _, _, big = call(synth.breakout(), LARGE, ev=_ev(rows, cells=cells, pool=pool))
    assert big.exp_edge == pytest.approx((50 * 5.0 + 200 * 1.2) / 250, abs=1e-3)   # small n -> pulled to the pool
    _, _, mid = call(synth.breakout(), MID, ev=_ev(rows, cells=cells, pool=pool))
    assert mid.exp_edge == pytest.approx(1.2) and mid.grade == "B" and mid.oos_n == 0
    few = {"n": 20, "edge": 9.0}
    _, _, fb = call(synth.breakout(), SMALL, ev=_ev(rows, cells=cells, pool=few))
    assert fb.exp_edge == pytest.approx(fb.eb_edge, abs=1e-3)        # too few OOS calls: in-sample fallback


def test_grade_thresholds_follow_expected_edge():
    from trading_hub.stocks.engine import grade_for
    assert grade_for(2.0, S) == "A" and grade_for(1.99, S) == "B" and grade_for(1.0, S) == "B" and grade_for(0.99, S) == "W"


def test_small_cap_washout_scores_on_its_own_bucket():
    rows = [{"code": "WASH", "size": "all", "n": 1000, "edge": -0.34},
            {"code": "WASH", "size": "small", "n": 500, "edge": 0.95}]
    _, _, pk = call(synth.washout_reversal(), SMALL, ev=_ev(rows))
    pooled = -0.34 * 1000 / 1100
    assert pk.side == "LONG" and pk.exp_edge == pytest.approx((500 * 0.95 + 300 * pooled) / 800, abs=1e-3)
    rows_big = rows + [{"code": "WASH", "size": "mid", "n": 400, "edge": -1.6}]
    _, _, mid = call(synth.washout_reversal(), MID, ev=_ev(rows_big))
    assert mid.side != "LONG" and "no measured edge" in mid.skip_reason


def _weekly_only_frame():
    n = 300
    base = 100 + 3 * np.sin(np.arange(n - 5) / 6.0)
    closes = np.r_[base, base[-1] * np.cumprod([1.012] * 5)]
    vols = np.r_[np.full(n - 5, 1e6), np.full(5, 2.2e6)]
    return synth.frame(closes, vols)


def test_weekly_up_week_alone_is_a_weekly_watch_not_a_long():
    df = _weekly_only_frame()
    f, p = analyse(df, SPY, S)
    pk = evaluate("T", f, p.assign(SIG_BRK26=False, SIG_MA50=False, SIG_WASH=False), S, size=SMALL)
    assert pk.side == "SKIP" and pk.weekly_watch and "weekly watch" in pk.skip_reason
    assert "this week (w/e" in pk.weekly_watch


def test_weekly_up_week_adds_1x_only_with_a_daily_breakout():
    rows = [{"code": "BRK26", "size": "all", "n": 2000, "edge": 1.0}, {"code": "BRK26", "size": "small", "n": 400, "edge": 1.0},
            {"code": "WKUP", "size": "all", "n": 2000, "edge": 0.6}, {"code": "WKUP", "size": "small", "n": 400, "edge": 0.6}]
    f, p, plain = call(synth.breakout(), SMALL, ev=_ev(rows))
    p2 = p.copy()
    p2.loc[p2.index[-1], "SIG_WKUP"] = True
    from trading_hub.stocks.engine import evidence_map, eb_edge
    pk = evaluate("T", f, p2, S, size=SMALL, evmap=evidence_map(_ev(rows)))
    e_w, _ = eb_edge(evidence_map(_ev(rows)), "WKUP", "small", S)
    assert pk.side == "LONG" and pk.exp_edge == pytest.approx(plain.exp_edge + 1.0 * e_w, abs=1e-3)
    assert any(h["code"] == "WKUP" for h in pk.hits) and "heavy up week" in pk.setup_name


def test_weekly_reason_labels_on_a_wednesday_real_bars():
    from test_pv_weekly_calendar import real
    spy = real("SPY")["Close"]
    df = real("MOD")
    wed = df.loc[:"2026-11-18"]
    f, p = analyse(wed, spy.loc[:"2026-11-18"], S)
    pk = evaluate("MOD", f, p, S, -1, size=MID)
    assert "last completed week (w/e Fri 13 Nov)" in pk.weekly_watch and "this week" not in pk.weekly_watch
    fri = df.loc[:"2026-11-13"]
    f2, p2 = analyse(fri, spy.loc[:"2026-11-13"], S)
    pk2 = evaluate("MOD", f2, p2, S, -1, size=MID)
    assert "this week (w/e Fri 13 Nov, closed)" in pk2.weekly_watch
    # the week-to-date bar on a Wednesday is labelled as in progress
    from trading_hub.stocks.engine import week_label
    assert week_label(f, len(f) - 1, len(f) - 1).startswith("this week so far (in progress, Wed 18 Nov")
