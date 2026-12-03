# from: pv tests/test_v252.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_no_naive_today_in_decision_code, test_backtest_mechanics_on_synthetic_prices
"""v2.5.2: fixes from Claude's review of v2.5.1 (held card needs its own expiries and a place in the plan, exits from the logged
entry kind, earnings date in ET, held + earnings = CHECK, 'no tradable structure' wording, heavy-volume 50-day exit)."""
import copy
from datetime import date, datetime

import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_pipeline as OP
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


def _fake_loader(captured):
    """Builds the synthetic chain from the settings it is GIVEN (like the real loader), so ITM expiries exist only if asked for."""
    def load(ticker, settings, spot=None, hv=None, **kw):
        captured.append(settings)
        ch = OD.synthetic_chain(ticker, spot, hv, settings, asof=ASOF, spread_pct=0.02)
        ch["earnings"], ch["dividend"] = None, NO_DIV
        return ch
    return load


POS = {"rows": [
    {"symbol": "SPY", "secType": "OPT", "right": "C", "qty": -1, "expiry": "2026-12-07", "strike": 556.0, "fill": 9.4},
    {"symbol": "SPY", "secType": "OPT", "right": "C", "qty": 1, "expiry": "2028-01-21", "strike": 505.0, "fill": 80.0}]}


def _price(S, monkeypatch, cs, positions=None):
    cap = []
    monkeypatch.setattr(OD, "load_chain", _fake_loader(cap))
    out = OP.price_one(cs, S, "MGN", demo=True, positions=positions)
    return out, cap


# ---- bug 1: a held diagonal gets its expiries and its card even when the chart gates fail
def test_held_card_survives_vol_expansion_in_a_real_run(S, monkeypatch):
    cs = _cs(S, atr10_60=1.6, ema8_21_gap=0.0)
    (_, chain, _, prop, watch), cap = _price(S, monkeypatch, cs, POS)
    assert "itm_short" in cap[0]["options"]["expiry_buckets"]            # fetched although the chart gates fail
    keys = [t.key for t in prop["top"]]
    assert "itm_diag" in keys
    card = next(t for t in prop["top"] if t.key == "itm_diag")
    assert card.liquidity == "CHECK" and "VOL_EXP" in [c for c, _ in card.extra["exit_flags"]]
    assert watch and watch["source"] == "Position"


def test_not_held_vol_expansion_stays_stood_aside(S, monkeypatch):
    cs = _cs(S, atr10_60=1.6, ema8_21_gap=0.0)
    (_, chain, _, prop, watch), cap = _price(S, monkeypatch, cs, None)
    assert "itm_short" not in cap[0]["options"].get("expiry_buckets", {})
    assert "itm_diag" not in [t.key for t in prop["top"]]


def test_plan_gets_itm_diag_for_held_in_any_iv_or_state(S):
    chain = OD.synthetic_chain("SPY", 560.0, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    chain["earnings"], chain["dividend"] = None, NO_DIV
    for state in ("Fresh Breakout", "Jumped / Extended Today", "Range / Chop"):
        for regime in ("Normal", "Rich"):
            cs = _cs(S, state=state, ema8_21_gap=0.0)
            iv = dict(IV_OK, regime=regime)
            out = OB.propose(cs, chain, iv, "MGN", S, held_itm=True)
            assert "itm_diag" in [t.key for t in out["top"]], (state, regime)
            assert "ITM Diagonal (income)" in out["plan"]
            if state != "Range / Chop":
                out2 = OB.propose(cs, chain, iv, "MGN", S, held_itm=False)
                assert "itm_diag" not in [t.key for t in out2["top"]]     # a new entry is not offered there


# ---- bug 2: the held card follows the logged entry kind
def test_held_card_exits_follow_the_logged_entry_kind(S):
    chain = OD.synthetic_chain("SPY", 560.0, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    chain["earnings"], chain["dividend"] = None, NO_DIV
    cs = _cs(S, state="Pullback to Support", ma200=500.0, wk_ema8=560.0, wk_ema21=550.0, rsi14=44.0, rsi_rising=True,
             low20_break5=False, atr10_60=0.9, ema8_21_gap=0.0)
    cs.partial = False
    cs.rng_hi20, cs.rng_lo20 = cs.close - 5, cs.close - 20
    cs.vol_r1, cs.vr5, cs.ret5 = 2.0, 0.8, -1.0                          # a heavy break UP
    st_range, _ = OB.itm_diagonal(chain, cs, S, "MGN", iv=IV_OK, held=True, held_entry="range")
    st_pb, _ = OB.itm_diagonal(chain, cs, S, "MGN", iv=IV_OK, held=True, held_entry="pullback")
    st_default, _ = OB.itm_diagonal(chain, cs, S, "MGN", iv=IV_OK, held=True)
    assert st_range.extra["entry_kind"] == "range" and st_default.extra["entry_kind"] == "range"
    assert "BREAK_UP" in [c for c, _ in st_range.extra["exit_flags"]]
    assert st_pb.extra["entry_kind"] == "pullback" and "BREAK_UP" not in [c for c, _ in st_pb.extra["exit_flags"]]


# ---- bug 3: Yahoo earnings use the ET date
def test_yahoo_earnings_filters_on_the_et_date(monkeypatch):
    class TK:
        calendar = {"Earnings Date": [date(2026, 12, 1)]}
    fixed = datetime(2026, 12, 1, 6, 30, tzinfo=timeutil.ET)             # Tue 06:30 ET = Tue 22:30 Melbourne
    monkeypatch.setattr(OD, "now_et", lambda now=None: fixed)          # C6: the clock is core.clock via now_et
    assert OD._yahoo_earnings(TK()) == "2026-12-01"                      # reports today after the US close: not filtered out


# ---- bug 4: held + earnings = CHECK, not a missing card
def test_held_card_with_earnings_ahead_is_a_check(S):
    chain = OD.synthetic_chain("SPY", 560.0, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    chain["dividend"] = NO_DIV
    chain["earnings"] = "2026-12-02"
    cs = _cs(S, ema8_21_gap=0.0)
    new, why = OB.itm_diagonal(chain, cs, S, "MGN", iv=IV_OK, held=False)
    assert new is None and "earnings" in why
    held, why = OB.itm_diagonal(chain, cs, S, "MGN", iv=IV_OK, held=True)
    assert held is not None and held.liquidity == "CHECK" and any("earnings" in c for c in held.checks)
    held2, _ = OB.itm_diagonal(chain, cs, S, "MGN", iv={"regime": "Earnings", "basis": "earnings in the near expiry"}, held=True)
    assert held2 is not None and held2.liquidity == "CHECK"


# ---- bug 5: wording
def test_no_trade_wording_when_only_the_income_card_was_built(S):
    chain = OD.synthetic_chain("SPY", 560.0, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    chain["earnings"], chain["dividend"] = None, NO_DIV
    cs = _cs(S, state="Fresh Breakout", ema8_21_gap=0.0)
    chain2 = dict(chain, expiries={k: v for k, v in chain["expiries"].items() if k in
                                   [e for e, v in chain["expiries"].items() if v["dte"] < 30 or v["dte"] > 250]})
    out = OB.propose(cs, chain2, IV_NORMAL, "MGN", S, held_itm=True)
    if [t.key for t in out["top"]] == ["itm_diag"]:
        assert "no structure could be built" in out["no_trade"] and "only the income card" in out["no_trade"]
        assert "liquidity gate" not in out["no_trade"]


# ---- judgment call 5: heavy-volume close under the 50-day exits a pullback entry
def test_pullback_heavy_volume_close_under_50d_exits(S):
    cs = _cs(S)
    cs.partial = False
    cs.ma50, cs.close = 570.0, 560.0
    cs.vol_r1 = 1.8
    assert "BELOW_50_HEAVY" in [c for c, _ in OB.itm_exit_flags(cs, S, "pullback")]
    assert "BELOW_50_HEAVY" not in [c for c, _ in OB.itm_exit_flags(cs, S, "range")]
    cs.vol_r1 = 0.9
    assert "BELOW_50_HEAVY" not in [c for c, _ in OB.itm_exit_flags(cs, S, "pullback")]      # a quiet close under it is a whipsaw


# ---- housekeeping: no naive 'today' in the decision paths


# ---- B: settings after the out-of-sample test + the backtest's mechanics (synthetic prices, no network)
def test_settings_after_oos_test():
    ic = load_settings()["options"]["itm_diag"]
    assert ic["dynamic_short_delta"]["up"] == ic["dynamic_short_delta"]["flat"] == [0.60, 0.65]
    assert ic["dynamic_short_delta"]["down"] == [0.65, 0.70] and ic["vol_state_max"] == 1.3
    assert OB.DYN_DEFAULT["up"] == [0.60, 0.65]


def test_vol_flag_is_a_warning_not_a_command(S):
    cs = _cs(S, atr10_60=1.6)
    msg = dict(OB.itm_exit_flags(cs, S, "range"))["VOL_EXP"]
    assert "consider closing" in msg and "warning" in msg


def _synth_frame(n=700, vol=0.01, shock_at=None, seed=3):
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0004, vol, n)
    if shock_at:
        r[shock_at:shock_at + 15] = rng.normal(-0.004, 0.03, 15)
    c = 400 * np.exp(np.cumsum(r))
    idx = pd.bdate_range("2021-01-04", periods=n)
    f = pd.DataFrame({"Open": c, "High": c * 1.004, "Low": c * 0.996, "Close": c}, index=idx)
    tr = pd.concat([f.High - f.Low, (f.High - f.Close.shift()).abs(), (f.Low - f.Close.shift()).abs()], axis=1).max(axis=1)
    f["iv30"], f["ivL"], f["r"], f["q"] = 0.16, 0.18, 0.03, 0.013
    f["atr"] = tr.rolling(10).mean() / tr.rolling(60).mean()
    f["ma200"] = f["Close"].rolling(200).mean()
    f["gap"] = (f.Close.ewm(span=8, adjust=False).mean() - f.Close.ewm(span=21, adjust=False).mean()) / f.Close * 100
    f.attrs["etf"] = True
    return f


