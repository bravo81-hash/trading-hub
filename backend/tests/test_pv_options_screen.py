# from: pv tests/test_options_screen.py (ported for C6: imports point at trading_hub.stocks)
"""Stage 1b chart-state classifier, tiers and finalists."""

import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_screen as OS
import pv_opt_synth as O


@pytest.fixture(scope="module")
def S():
    return load_settings()


@pytest.mark.parametrize("fn,ticker,state", [
    (O.fresh_breakout, "AAA", "Fresh Breakout"),
    (O.jumped, "AAA", "Jumped / Extended Today"),
    (O.pullback, "AAA", "Pullback to Support"),
    (O.range_chop, "AAA", "Range / Chop"),
    (O.downtrend, "AAA", "Downtrend / Avoid"),
    (O.bounce_below_50d, "AAA", "Downtrend / Avoid"),
])
def test_each_chart_state(S, fn, ticker, state):
    cs = OS.classify(ticker, fn(), S, vix=20.0)
    assert cs.state == state, cs.reasons
    assert cs.reasons and cs.hv20 is not None and cs.hv60 is not None


def test_hedge_is_a_panel_flag_not_a_chart_state(S):
    """v2.3 (review #14): SPY/QQQ/IWM keep a normal chart state; the hedge window is a separate flag + panel."""
    cs = OS.classify("QQQ", O.hedge_bounce(), S, vix=22.0)
    assert cs.hedge and cs.state != "Hedge Candidate" and any("VIX 22.0" in r for r in cs.hedge_reasons)
    calm = OS.classify("QQQ", O.hedge_bounce(), S, vix=14.0)
    assert any("thinner" in r for r in calm.hedge_reasons)
    assert not OS.classify("QQQ", O.downtrend(), S).hedge                      # red tape: not a hedge entry day
    up = OS.classify("QQQ", O.fresh_breakout(), S, vix=20.0)
    assert up.state == "Fresh Breakout" and up.hedge                           # a bullish ETF can still be bought
    hs = OS.hedges([cs, calm, OS.classify("AAA", O.fresh_breakout(), S)], S)
    assert [h.ticker for h in hs] == ["QQQ", "QQQ"] and "Hedge Candidate" not in OS.STATES


def test_light_volume_breakout_is_not_fresh(S):
    """v2.3 (review #3): the breakout bar needs >= 1.5x its 50-day average volume."""
    light = OS.classify("AAA", O.fresh_breakout(last_vol=2.2e6), S)
    assert light.state == "No clear setup" and any("Light-volume" in r for r in light.reasons)
    heavy = OS.classify("AAA", O.fresh_breakout(last_vol=3.1e6), S)
    assert heavy.state == "Fresh Breakout" and heavy.brk_vol >= 1.5


def test_big_up_day_below_the_50d_is_avoid_not_jumped(S):
    """v2.3 (review #5)."""
    cs = OS.classify("AAA", O.bounce_below_50d(), S)
    assert cs.state == "Downtrend / Avoid" and any("below the 50-day" in r for r in cs.reasons)
    assert cs.state not in OS.STATE_BASE


def test_dollar_volume_is_only_a_tie_breaker(S):
    """v2.3 (review #10): liquidity no longer lifts mega-caps above better chart states."""
    a = OS.classify("AAA", O.pullback(), S)
    b = OS.classify("BBB", O.range_chop(), S)
    a.dollar_vol_m, b.dollar_vol_m = 5, 50000
    assert OS.score(a, S) > OS.score(b, S)


def test_support_is_below_close_and_fresh_is_not_stretched(S):
    cs = OS.classify("AAA", O.fresh_breakout(), S)
    assert cs.support < cs.close and cs.ext_atr <= 1.5
    j = OS.classify("AAA", O.jumped(), S)
    assert j.ret1 > 6 and j.ext_atr > 1.5


def test_tiers(S):
    assert OS.tier_for("SPY", None, 30000, "Hedge Candidate", S) == "Index / Liquid ETF"
    assert OS.tier_for("SPX", None, None, "Hedge Candidate", S) == "Index / Liquid ETF"
    assert OS.tier_for("NVDA", {"cap": 4e12}, 20000, "Fresh Breakout", S) == "Mega-Cap Liquid"
    assert OS.tier_for("AAL", {"cap": 8e9}, 400, "Fresh Breakout", S) == "Range-Bound Cyclical"
    assert OS.tier_for("INSM", {"cap": 25e9}, 600, "Fresh Breakout", S) == "High-Vol / Mid-Small / Scanner"
    assert OS.tier_for("ZZZ", None, 100, "Range / Chop", S) == "Range-Bound Cyclical"


def test_pv_badge_from_the_volume_scan():
    assert OS.pv_badge({"side": "LONG", "setup_name": "26w breakout"}) == ("PV: 26w breakout", "long")
    assert OS.pv_badge({"side": "", "washout_watch": "x"})[1] == "caution"
    assert OS.pv_badge({"side": "BEAR"})[1] == "bear"
    assert OS.pv_badge(None) == ("", "")


def _bundle():
    frames = {"AAA": O.fresh_breakout(), "BBB": O.jumped(), "CCC": O.pullback(), "DDD": O.downtrend(),
              "QQQ": O.hedge_bounce(), "^VIX": O.downtrend()}
    picks = pd.DataFrame([{"ticker": "AAA", "side": "LONG", "setup_name": "26w breakout", "washout_watch": "",
                           "dont_chase": "", "weekly_watch": ""}])
    return {"analysed": {t: (f, None) for t, f in frames.items()}, "picks": picks, "regime": {"vix": {"level": 20.0}}, "sizes": {}}


def test_screen_skips_index_series_and_sorts_by_score(S):
    states = OS.screen(_bundle(), S)
    names = [s.ticker for s in states]
    assert "^VIX" not in names and len(names) == 5
    assert states[0].ticker == "AAA" and states[0].pv_badge == "PV: 26w breakout"     # fresh + PV confirmation ranks first
    assert next(s for s in states if s.ticker == "QQQ").hedge
    assert [s.score for s in states] == sorted([s.score for s in states], reverse=True)


def test_finalists_floor_hide_states_and_manual_include(S):
    states = OS.screen(_bundle(), S)
    fin = OS.finalists(states, S)
    assert "DDD" not in [s.ticker for s in fin]                    # downtrend never a finalist
    s2 = dict(S, options=dict(S["options"], finalists=2))
    assert len(OS.finalists(states, s2)) == 2
    hidden = OS.finalists(states, S, hide={"aaa"})
    assert "AAA" not in [s.ticker for s in hidden]
    only_pb = OS.finalists(states, S, allowed_states=["Pullback to Support"])
    assert [s.ticker for s in only_pb] == ["CCC"]
    inc = OS.finalists(states, s2, include=["DDD"])
    assert inc[0].ticker == "DDD" and len(inc) == 3                # manual tickers come first, even if not actionable
    s3 = dict(S, options=dict(S["options"], min_dollar_vol_m=10_000))
    assert OS.finalists(states, s3) == []                          # liquidity floor
