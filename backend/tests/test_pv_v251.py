# from: pv tests/test_v251.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_income_table_gains_an_entry_column_without_losing_rows, test_no_order_api_words_in_new_code
"""v2.5.1: the consolidation fixes from the 29 Nov review of Claude's v2.4.8-v2.5.0 changes (ET date, IV check, held cards,
missing-data CHECKs, trend exits for the pullback entry, income net-delta cap, scaled floor, hysteresis, holidays, journal)."""
import copy
import sqlite3
import types
from datetime import date, datetime

import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_screen as OS
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks import timeutil
from trading_hub.stocks.demo import calm_range

ASOF = date(2026, 11, 20)
IV_OK = {"regime": "Cheap", "rank": None, "pctile": 18.0, "n_hist": 45, "ratio": 0.9, "basis": "45-day IV percentile 18"}
IV_NORMAL = dict(IV_OK, regime="Normal")
NO_DIV = {"ex_div": None, "amount": None, "status": "none", "src": "test"}


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    s.setdefault("data", {})["cache_dir"] = str(tmp_path / "cache")
    s["positions"] = {"cache": str(tmp_path / "pos.json"), "held_tickers": []}
    return s


def _cs(S, **kw):
    cs = OS.classify("SPY", calm_range(), S)
    if "ema8_21_gap" in kw and "ema_mode" not in kw:
        cs.ema_mode = None
    for k, v in kw.items():
        setattr(cs, k, v)
    return cs


def _pb(S, **kw):
    base = dict(state="Pullback to Support", ma200=500.0, wk_ema8=560.0, wk_ema21=550.0, rsi14=44.0, rsi_rising=True,
                low20_break5=False, atr10_60=0.9)
    base.update(kw)
    return _cs(S, **base)


def _chain(S):
    ch = OD.synthetic_chain("SPY", 560.0, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    ch["earnings"], ch["dividend"] = None, NO_DIV
    return ch


def _build(S, cs, iv=IV_OK, held=False):
    return OB.itm_diagonal(_chain(S), cs, S, "MGN", iv=iv, held=held)


# ---- B1: the plan's date is the ET date
def test_diag_plan_default_date_is_et(S, monkeypatch):
    fixed = datetime(2026, 12, 1, 6, 30, tzinfo=timeutil.ET)          # Tue 1 Dec 06:30 ET = 22:30 Melbourne
    monkeypatch.setattr(timeutil, "now_et", lambda now=None: fixed)
    cs = dict(ticker="CVX", state="Pullback to Support", tier="Mega-Cap Liquid", close=209.5, ma20=212.0, ma50=208.5, ma200=193.8,
              wk_ema8=214.0, wk_ema21=206.2, rsi14=47.0, rsi_rising=True, atr10_60=0.94, low20_break5=False, ema8_21_gap=-0.8,
              hv20=22.0, hv60=21.0, support=205.0, adx14=18.0, atr_pctile=30.0, atr_n=250)
    a = OB.diag_plan(cs, S)
    b = OB.diag_plan(cs, S, date(2026, 12, 1))
    assert a["legs"][1]["Expiry"] == b["legs"][1]["Expiry"] and a["legs"][0]["DTE"] == b["legs"][0]["DTE"]


# ---- B5 / B6 / B7: missing data and held cards
def test_unknown_vol_state_is_a_check_not_a_pass(S):
    st, why = _build(S, _cs(S, atr10_60=None, ema8_21_gap=0.0))
    assert st is not None, why
    assert st.liquidity == "CHECK" and any("Vol state unknown" in c for c in st.checks)


def test_unknown_low20_break_is_a_check_on_pullbacks(S):
    st, why = _build(S, _pb(S, low20_break5=None))
    assert st is not None, why
    assert st.liquidity == "CHECK" and any("unknown" in c for c in st.checks)


def test_vol_exp_flag_survives_missing_range_data(S):
    cs = _cs(S, atr10_60=1.6, rng_hi20=None, rng_lo20=None)
    assert [c for c, _ in OB.itm_exit_flags(cs, S)] == ["VOL_EXP"]


def test_held_card_survives_vol_expansion_as_a_check_with_a_pill(S):
    cs = _cs(S, atr10_60=1.6, ema8_21_gap=0.0)
    st, _ = _build(S, cs)
    assert st is None                                                  # a NEW entry stands aside
    held, why = _build(S, cs, held=True)
    assert held is not None, why
    assert held.liquidity == "CHECK" and any("Held position" in c for c in held.checks)
    assert "VOL_EXP" in [c for c, _ in held.extra["exit_flags"]]


# ---- R2: IV protection is back as a CHECK
def test_default_iv_gate_is_check(S):
    assert S["options"]["itm_diag"]["iv_gate"] == "check"


# ---- R3: income design, pullback entries use trend exits
def test_dynamic_bands_keep_net_delta_capped(S):
    cap = S["options"]["itm_diag"]["net_delta_max"]
    for gap in (1.2, 0.0, -1.0):
        st, why = _build(S, _cs(S, ema8_21_gap=gap))
        assert st is not None, why
        assert st.extra["net_delta_target"][1] <= cap + 1e-9
        in_band = st.extra["net_delta_target"][0] <= st.extra["net_delta"] <= st.extra["net_delta_target"][1]
        assert in_band or st.liquidity != "PASS"                      # never a silent PASS outside the income range


def test_pullback_entry_uses_trend_exits(S):
    cs = _pb(S)
    cs.partial = False
    cs.rng_hi20, cs.rng_lo20 = cs.close - 5, cs.close - 20
    cs.vol_r1, cs.vr5, cs.ret5 = 2.0, 0.8, -1.0                         # a heavy break UP (close above the range high)
    cs.ma50 = cs.close - 10                                              # v2.5.2: a close ABOVE the 50-day (under it + heavy volume now exits)
    range_codes = [c for c, _ in OB.itm_exit_flags(cs, S, "range")]
    trend_codes = [c for c, _ in OB.itm_exit_flags(cs, S, "pullback")]
    assert "BREAK_UP" in range_codes and "BREAK_UP" not in trend_codes
    assert not OB.heavy_range_break(OB.itm_exit_flags(cs, S, "pullback"), cs, S, "pullback")
    cs.ma200 = cs.close + 1
    assert "BELOW_200" in [c for c, _ in OB.itm_exit_flags(cs, S, "pullback")]
    assert OB.heavy_range_break([("BELOW_200", "x")], cs, S, "pullback")


def test_pullback_card_is_labelled_and_uses_trend_rules(S):
    st, why = _build(S, _pb(S, ema8_21_gap=0.0))
    assert st is not None, why
    assert st.extra["entry_kind"] == "pullback" and "provisional" in st.extra
    assert any("200-day" in r for r in st.rules) and any("not an exit for a pullback entry" in r for r in st.rules)
    rng, _ = _build(S, _cs(S, ema8_21_gap=0.0))
    assert rng.extra["entry_kind"] == "range" and any("heavy-volume (1.5-2x" in r for r in rng.rules)


# ---- R4: the income card never displaces the PV structure
def test_pullback_income_card_is_an_extra_not_a_replacement(S):
    cs = _pb(S, ema8_21_gap=0.0)
    out = OB.propose(cs, _chain(S), IV_NORMAL, "MGN", S)
    keys = [t.key for t in out["top"]]
    assert "itm_diag" in keys and keys[0] != "itm_diag"
    assert len([k for k in keys if k != "itm_diag"]) >= 1 and len(keys) <= 3


# ---- R5: the floor scales with price
def test_extrinsic_floor_scales_with_price(S):
    ic = S["options"]["itm_diag"]
    assert OB.extrinsic_floor(600, ic) == pytest.approx(1.98)
    assert OB.extrinsic_floor(100, ic) == pytest.approx(0.33)
    assert OB.extrinsic_floor(20, ic) == pytest.approx(0.30)


# ---- R6: hysteresis
def test_mode_walk_does_not_flap_at_the_line():
    assert OS.ema_mode_walk([0.3, 0.55, 0.45, 0.52, 0.48, 0.51]) == "flat"      # never beyond 0.5 + 0.15
    assert OS.ema_mode_walk([0.3, 0.7, 0.55, 0.45, 0.52]) == "up"               # entered at 0.7, stays until under 0.35
    assert OS.ema_mode_walk([0.3, 0.7, 0.3]) == "flat"
    assert OS.ema_mode_walk([-0.7, -0.55, -0.4]) == "down" and OS.ema_mode_walk([-0.7, -0.2]) == "flat"
    assert OS.ema_mode_walk([]) is None


def test_short_mode_prefers_the_hysteresis_mode(S):
    cs = _cs(S, ema8_21_gap=0.55, ema_mode="flat")
    assert OB.short_mode(cs, S) == "flat"
    cs.ema_mode = None
    assert OB.short_mode(cs, S) == "up"


# ---- R7 / R8
def test_plan_expiry_avoids_good_friday(S):
    ic = S["options"]["itm_diag"]
    se, sd, le, ld = OB.plan_expiries(date(2026, 3, 19), ic)       # +14 days -> Fri 3 Apr 2026 = Good Friday
    assert se == date(2026, 4, 2)


def test_plan_uses_dividend_yield_for_index_etfs(S):
    base = dict(ticker="SPY", state="Pullback to Support", tier="Index / Liquid ETF", close=600.0, ma20=602.0, ma50=598.0,
                ma200=540.0, wk_ema8=600.0, wk_ema21=580.0, rsi14=45.0, rsi_rising=True, atr10_60=0.9, low20_break5=False,
                ema8_21_gap=0.0, hv20=14.0, hv60=15.0, support=590.0, adx14=18.0, atr_pctile=30.0, atr_n=250)
    a = OB.diag_plan(base, S, date(2026, 11, 28))
    S2 = copy.deepcopy(S)
    S2["options"]["itm_diag"]["plan_div_yield_pct"] = {}
    b = OB.diag_plan(base, S2, date(2026, 11, 28))
    assert a["div_yield_pct"] > 0 and b["div_yield_pct"] == 0
    assert (a["legs"][0]["Strike"], a["legs"][0]["Est. price"]) != (b["legs"][0]["Strike"], b["legs"][0]["Est. price"])   # q moves the strike/price


# ---- journal migration keeps the track record


# ---- safety: still look-only
