# from: pv tests/test_v249.py (ported for C6: imports point at trading_hub.stocks)
"""v2.4.9: Tom King's Dynamic PMCC (the short's delta follows the daily EMA 8/21 mode), the deeper LEAPS band, the
Diagonal finder checklist and the new card rules."""
import copy

import pytest

from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_screen as OS
from trading_hub.stocks import options_structures as OB
from pv_compat import load_settings
from trading_hub.stocks.demo import calm_range
from datetime import date

ASOF = date(2026, 11, 20)
IV_OK = {"regime": "Cheap", "rank": None, "pctile": 18.0, "n_hist": 45, "ratio": 0.9, "basis": "45-day IV percentile 18"}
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
        cs.ema_mode = None            # v2.5.1: a gap set by hand is judged by the plain band, not the hysteresis walk
    for k, v in kw.items():
        setattr(cs, k, v)
    return cs


def _build(S, cs):
    ch = OD.synthetic_chain("SPY", 560.0, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    ch["earnings"], ch["dividend"] = None, NO_DIV
    return OB.itm_diagonal(ch, cs, S, "MGN", iv=IV_OK)


def test_settings_defaults():
    ic = load_settings()["options"]["itm_diag"]
    assert ic["short_mode"] == "dynamic" and ic["long_delta"] == [0.80, 0.92]
    assert ic["dynamic_short_delta"]["up"] == [0.60, 0.65] and ic["dynamic_short_delta"]["down"] == [0.65, 0.70]     # v2.5.2: up band removed


def test_plan_metrics_has_daily_ema_gap():
    m = OS.plan_metrics(calm_range())
    assert m["ema8_21_gap"] is not None and abs(m["ema8_21_gap"]) < 5
    cs = OS.classify("SPY", calm_range(), load_settings())
    assert cs.ema8_21_gap == m["ema8_21_gap"]


@pytest.mark.parametrize("gap,mode", [(1.2, "up"), (0.3, "flat"), (-0.3, "flat"), (-0.9, "down"), (None, "")])
def test_short_mode_from_gap(S, gap, mode):
    assert OB.short_mode(_cs(S, ema8_21_gap=gap), S) == mode


def test_short_mode_off_when_fixed(S):
    S["options"]["itm_diag"]["short_mode"] = "fixed"
    assert OB.short_mode(_cs(S, ema8_21_gap=2.0), S) == ""


@pytest.mark.parametrize("gap,lo,hi", [(1.2, 0.60, 0.65), (0.0, 0.60, 0.65), (-1.0, 0.65, 0.70)])
def test_builder_uses_mode_band(S, gap, lo, hi):
    st, why = _build(S, _cs(S, ema8_21_gap=gap))
    assert st is not None, why
    L, Sh = st.legs
    assert 0.80 <= L.delta <= 0.92 and lo <= Sh.delta <= hi
    assert st.extra["short_mode"] == OB.short_mode(_cs(S, ema8_21_gap=gap), S)
    assert any("Dynamic short" in n for n in st.notes)


def test_up_mode_may_sell_at_or_above_the_money(S):
    S["options"]["itm_diag"]["dynamic_short_delta"]["up"] = [0.40, 0.50]
    st, why = _build(S, _cs(S, ema8_21_gap=2.0))
    assert st is not None, why
    assert st.legs[1].strike >= st.spot * 0.99


def test_fixed_mode_keeps_itm_short(S):
    S["options"]["itm_diag"]["short_mode"] = "fixed"
    st, why = _build(S, _cs(S, ema8_21_gap=2.0))
    assert st is not None, why
    assert 0.65 <= st.legs[1].delta <= 0.70 and st.legs[1].strike < st.spot and st.extra["short_mode"] == ""


def test_card_rules_have_new_management(S):
    st, why = _build(S, _cs(S, ema8_21_gap=0.0))
    assert st is not None, why
    txt = " ".join(st.rules)
    assert "roll down and out" in txt and "+50%" in txt and "re-read the mode" in txt and "0.80-0.92" in txt


def test_diag_checklist_ready_and_fails(S):
    good = dict(ticker="SPY", tier="Index / Liquid ETF", close=560.0, ma20=556.0, ma50=540.0, ma200=500.0, wk_ema8=560.0,
                wk_ema21=550.0, rsi14=44.0, rsi_rising=True, atr10_60=0.9, low20_break5=False, ema8_21_gap=0.2)
    ck = OB.diag_checklist(good, S)
    assert ck["ready"] and ck["passed"] == ck["total"] == 7 and ck["mode"] == "flat"
    bad = dict(good, close=480.0, atr10_60=1.6, tier="Small Cap")
    ck2 = OB.diag_checklist(bad, S)
    assert not ck2["ready"] and ck2["passed"] <= 4
    labels = {lab: ok for lab, ok, _ in ck2["checks"]}
    assert labels["Above the 200-day MA"] is False and labels["Vol calm (ATR10/60 ≤ 1.3)"] is False


def test_diag_checklist_missing_inputs_are_unknown(S):
    ck = OB.diag_checklist({"ticker": "X", "tier": "Mega-Cap Liquid", "close": 100.0}, S)
    assert not ck["ready"] and any(ok is None for _, ok, _ in ck["checks"])


def test_diag_checklist_works_on_chartstate(S):
    cs = _cs(S)
    ck = OB.diag_checklist(cs, S)
    ck2 = OB.diag_checklist(cs.to_dict(), S)
    assert ck["passed"] == ck2["passed"] and ck["total"] == 7
