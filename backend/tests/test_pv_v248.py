# from: pv tests/test_v248.py (ported for C6: imports point at trading_hub.stocks)
"""v2.4.8: the ITM diagonal trade plan (QQQ backtest + Tom King videos) and the v2.4.7 review gap (a mid-session break
outside the range showed only a note and could still PASS). Offline."""

import copy
from datetime import date

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_screen as OS
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks.demo import calm_range

ASOF = date(2026, 11, 20)
IV_OK = {"regime": "Cheap", "rank": None, "pctile": 18.0, "n_hist": 45, "ratio": 0.9, "basis": "45-day IV percentile 18"}
IV_HIGH = {"regime": "Cheap", "rank": None, "pctile": None, "n_hist": 0, "ratio": 0.9, "basis": "x",
           "vol_index": {"sym": "^VXN", "pctile": 80.0, "rank": 80.0, "level": 25.0, "n": 252}}
NO_DIV = {"ex_div": None, "amount": None, "status": "none", "src": "test"}


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    s.setdefault("data", {})["cache_dir"] = str(tmp_path / "cache")
    s["options"]["itm_diag"].update(short_mode="fixed", long_delta=[0.75, 0.85])   # v2.4.9: pins the fixed-band builder these tests cover
    s["positions"] = {"cache": str(tmp_path / "pos.json"), "held_tickers": []}
    return s


def _cs(S, **kw):
    cs = OS.classify("SPY", calm_range(), S)
    if "ema8_21_gap" in kw and "ema_mode" not in kw:
        cs.ema_mode = None            # v2.5.1: a gap set by hand is judged by the plain band, not the hysteresis walk
    for k, v in kw.items():
        setattr(cs, k, v)
    return cs


def _chain(S, spot=560.0):
    ch = OD.synthetic_chain("SPY", spot, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    ch["earnings"], ch["dividend"] = None, NO_DIV
    return ch


def _build(S, cs=None, iv=IV_OK, held=False):
    return OB.itm_diagonal(_chain(S), cs or _cs(S), S, "MGN", iv=iv, held=held)


def _pullback_cs(S, **kw):
    base = dict(state="Pullback to Support", ma200=500.0, wk_ema8=560.0, wk_ema21=550.0, rsi14=44.0, rsi_rising=True,
                low20_break5=False, atr10_60=0.9)
    base.update(kw)
    return _cs(S, **base)


# ---------------------------------------------------------------- plan metrics

def test_plan_metrics_vol_state_calm_vs_spike():
    calm = OS.plan_metrics(calm_range())
    assert calm["atr10_60"] is not None and calm["atr10_60"] <= 1.3
    f = calm_range().copy()
    f.iloc[-10:, f.columns.get_loc("High")] *= 1.03         # 10 wide bars: short-term true range jumps
    f.iloc[-10:, f.columns.get_loc("Low")] *= 0.97
    assert OS.plan_metrics(f)["atr10_60"] > 1.3
    assert calm["rsi14"] is not None and isinstance(calm["rsi_rising"], bool)
    assert calm["wk_ema8"] and calm["wk_ema21"]


def test_plan_metrics_low20_break_in_last_5_bars():
    f = calm_range().copy()
    lo = f["Low"].iloc[-25:-3].min()
    f.iloc[-3, f.columns.get_loc("Close")] = lo * 0.99
    f.iloc[-3, f.columns.get_loc("Low")] = lo * 0.985
    assert OS.plan_metrics(f)["low20_break5"] is True
    assert OS.plan_metrics(calm_range())["low20_break5"] is False


def test_classify_carries_plan_fields(S):
    cs = OS.classify("SPY", calm_range(), S)
    assert cs.atr10_60 is not None and cs.rsi14 is not None


# ---------------------------------------------------------------- vol state: stand aside / exit

def test_vol_expanding_blocks_new_entry_and_flags_held(S):
    ok, why = OB.itm_chart_gates(_cs(S, atr10_60=1.6), S)
    assert not ok and any("EXPANDING" in w for w in why)
    ok, why = OB.itm_chart_gates(_cs(S, atr10_60=1.1), S)
    assert ok and any("vol calm" in w for w in why)
    codes = [c for c, _ in OB.itm_exit_flags(_cs(S, atr10_60=1.6), S)]
    assert "VOL_EXP" in codes
    assert "VOL_EXP" not in [c for c, _ in OB.itm_exit_flags(_cs(S, atr10_60=1.0), S)]


# ---------------------------------------------------------------- v2.4.7 gap: mid-session break

def _partial(S, vs, vol_ratio):
    cs = _cs(S)
    cs.partial = True
    cs.so_far = {"close": (cs.rng_lo20 - 1) if vs == "below" else (cs.rng_hi20 + 1) if vs == "above" else cs.close,
                 "vol_ratio": vol_ratio, "frac": 0.4, "vs_range": vs}
    cs.flag_close, cs.flag_date = cs.close, cs.date
    return cs


def test_so_far_break_turns_pass_into_check(S):
    base, _ = _build(S)
    assert base is not None and base.liquidity == "PASS"
    inside, _ = _build(S, _partial(S, "inside", 2.5))
    assert inside.liquidity == "PASS" and "so_far_break" not in inside.extra
    below, _ = _build(S, _partial(S, "below", 0.6))          # below the range at ANY volume
    assert below.liquidity == "CHECK" and "below the range low" in below.extra["so_far_break"]
    up_heavy, _ = _build(S, _partial(S, "above", 2.0))
    assert up_heavy.liquidity == "CHECK" and "above the range high" in up_heavy.extra["so_far_break"]
    up_light, _ = _build(S, _partial(S, "above", 0.8))       # a light poke above the high is not a break yet
    assert up_light.liquidity == "PASS"


def test_so_far_break_ignored_after_the_close(S):
    cs = _partial(S, "below", 0.6)
    cs.partial = False
    assert OB.so_far_break(cs, S) is None


# ---------------------------------------------------------------- time-value floor, IV gate mode

def test_extrinsic_floor_skips_new_entry_and_checks_held(S):
    S["options"]["itm_diag"]["min_short_extrinsic_abs"] = 500.0
    st, why = _build(S)
    assert st is None and "floor" in why
    held, _ = _build(S, held=True)
    assert held is not None and held.liquidity != "PASS" and any("floor" in c for c in held.checks)


def test_weekly_extrinsic_note(S):
    st, _ = _build(S)
    assert st.extra["extrinsic_per_week_pct"] > 0 and any("a week" in n for n in st.notes)


def test_iv_gate_check_info_block(S):
    assert S["options"]["itm_diag"]["iv_gate"] == "check"             # v2.5.1: IV above the cap keeps the card but makes it a CHECK
    st, _ = _build(S, iv=IV_HIGH)
    assert st is not None and st.liquidity == "CHECK" and any("above the income cap" in c for c in st.checks)
    assert not any("VXN" in g for g in st.extra["gates"])              # a failed IV read is never shown as a ✓ gate
    held, _ = _build(S, iv=IV_HIGH, held=True)
    assert held is not None and not any("above the income cap" in c for c in held.checks)   # a held card is not re-gated on IV
    S["options"]["itm_diag"]["iv_gate"] = "info"
    st, _ = _build(S, iv=IV_HIGH)
    assert st is not None and st.liquidity == "PASS" and any("info only" in n for n in st.notes)
    S["options"]["itm_diag"]["iv_gate"] = "block"
    st, why = _build(S, iv=IV_HIGH)
    assert st is None and "VXN" in why
    for mode in ("check", "info"):
        S["options"]["itm_diag"]["iv_gate"] = mode
        st, why = _build(S, iv={"regime": "Earnings", "basis": "earnings in the near expiry"})
        assert st is None                                              # earnings always blocks


# ---------------------------------------------------------------- pullback entry (Tom King's LEAPS checklist)

def test_pullback_gates(S):
    ok, why = OB.itm_chart_gates(_pullback_cs(S), S)
    assert ok, why
    for kw, word in [({"ma200": 600.0}, "200-day"), ({"wk_ema8": 540.0}, "weekly EMA"), ({"rsi14": 30.0}, "RSI"),
                     ({"low20_break5": True}, "20-day low"), ({"atr10_60": 1.5}, "EXPANDING")]:
        ok, why = OB.itm_chart_gates(_pullback_cs(S, **kw), S)
        assert not ok and any(word in w for w in why), (kw, why)
    S["options"]["itm_diag"]["pullback_entry"] = False
    assert not OB.itm_chart_gates(_pullback_cs(S), S)[0]


def test_pullback_card_uses_its_own_short_band(S):
    st, why = _build(S, _pullback_cs(S))
    assert st is not None, why
    assert 0.60 <= st.legs[1].delta <= 0.65 and st.extra["entry"] == "pullback"
    late, _ = _build(S, _pullback_cs(S, rsi14=58.0, rsi_rising=False))
    assert late is not None and late.liquidity != "PASS" and any("Entry timing" in c for c in late.checks)


def test_plan_offers_itm_diag_on_pullbacks_outside_rich_iv():
    # v2.5.1 (review R4): last in the plan, so it never displaces the default PV structure
    assert OB.plan("Pullback to Support", "Normal", "Index / Liquid ETF")[-1] == "itm_diag"
    assert OB.plan("Pullback to Support", "Normal", "Index / Liquid ETF")[0] == "bull_put"
    assert OB.plan("Pullback to Support", "Cheap", "Index / Liquid ETF")[-1] == "itm_diag"
    assert "bull_call" in OB.plan("Pullback to Support", "Cheap", "Index / Liquid ETF")
    assert "itm_diag" not in OB.plan("Pullback to Support", "Rich", "Index / Liquid ETF")
    assert "itm_diag" not in OB.plan("Pullback to Support", "Earnings", "Index / Liquid ETF")


def test_rules_carry_the_trade_plan(S):
    st, _ = _build(S)
    txt = " ".join(st.rules)
    assert "60 DTE" in txt and "ATR10/ATR60" in txt and "30%" in txt and "35%" in txt
