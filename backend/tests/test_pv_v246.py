# from: pv tests/test_v246.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_positions_keep_short_call_fill_only_and_no_ids, test_real_short_matches_expiry_and_strike_then_pairing, test_price_one_prefers_the_real_position_over_the_logged_card, test_income_log_only_pass_check_and_one_card_per_cycle
"""v2.4.6: fixes from the Claude re-review of v2.4.5: quiet break-down flag, completed-bar exit flags with a 'so far'
partial bar, percentile VIX/VXN gate, real-position roll monitor, income log dedupe, new-entry drop on a heavy range
break, SMSF 'unverified' pill. Offline."""

import copy
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_pipeline as OP
from trading_hub.stocks import options_screen as OS
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks import held as POS
from trading_hub.stocks.demo import calm_range
from trading_hub.stocks.timeutil import ET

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
    for k, v in kw.items():
        setattr(cs, k, v)
    return cs


def _chain(S, spot=560.0):
    ch = OD.synthetic_chain("SPY", spot, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    ch["earnings"], ch["dividend"] = None, NO_DIV
    return ch


def _card(S, cs=None, held=False):
    st, why = OB.itm_diagonal(_chain(S), cs or _cs(S), S, "MGN", iv=IV_OK, held=held)
    assert st is not None, why
    return st


# ---------------------------------------------------------------- 1. any close below the range low

def test_quiet_break_below_range_flags_claude_case(S):
    cs = _cs(S, rng_hi20=620.0, rng_lo20=590.0, close=587.0, vol_r1=0.8, vr5=0.9, ret5=-1.0)
    codes = [c for c, _ in OB.itm_exit_flags(cs, S)]
    assert "BREAK_DN" in codes and "WASHOUT" not in codes
    assert [c for c, _ in OB.itm_exit_flags(_cs(S, rng_hi20=620.0, rng_lo20=590.0, close=587.0, vol_r1=1.7, vr5=1, ret5=-1), S)] == ["BREAK_DN"]
    assert "WASHOUT" in [c for c, _ in OB.itm_exit_flags(_cs(S, rng_hi20=620.0, rng_lo20=590.0, close=587.0, vol_r1=2.4, vr5=1, ret5=-1), S)]
    assert OB.itm_exit_flags(_cs(S, rng_hi20=620.0, rng_lo20=590.0, close=600.0, vol_r1=0.8, vr5=0.9, ret5=0.0), S) == []


# ---------------------------------------------------------------- 2. partial bar

def _frame(last_vol_mult, n=120, last_close=None):
    idx = pd.bdate_range(end="2026-11-24", periods=n)           # Tue 24 Nov 2026: a normal trading day
    rng = np.random.default_rng(3)
    c = 100 + np.cumsum(rng.normal(0, 0.3, n))
    df = pd.DataFrame({"Open": c, "High": c + 0.5, "Low": c - 0.5, "Close": c, "Volume": 1_000_000.0}, index=idx)
    df.iloc[-1, df.columns.get_loc("Volume")] = 1_000_000.0 * last_vol_mult
    if last_close is not None:
        df.iloc[-1, df.columns.get_loc("Close")] = last_close
        df.iloc[-1, df.columns.get_loc("High")] = max(last_close, df["High"].iloc[-1])
    return df


def test_partial_bar_judged_on_last_completed_bar_with_scaled_so_far():
    at_11 = datetime(2026, 11, 24, 11, 0, tzinfo=ET)
    f = _frame(0.30, last_close=140.0)                        # 30% of a day's volume, price far above the range
    m = OS.exit_metrics(f, at_11)
    assert m["partial"] and m["flag_date"] == "2026-11-23"                          # yesterday's completed bar
    assert m["flag_close"] == pytest.approx(float(f["Close"].iloc[-2]))
    assert m["rng_hi20"] == pytest.approx(float(f["High"].iloc[-22:-2].max()))
    sf = m["so_far"]
    assert sf["frac"] == pytest.approx(0.26, abs=0.08) and sf["vs_range"] == "above"
    assert sf["vol_ratio"] == pytest.approx(0.30 / sf["frac"], rel=0.1) and sf["vol_ratio"] > 0.9   # 0.3x raw -> ~1.1-1.2x of a day
    # after the close the same bar is complete: judged as itself, no 'so far'
    m2 = OS.exit_metrics(_frame(1.0), datetime(2026, 11, 24, 17, 0, tzinfo=ET))
    assert not m2["partial"] and m2["so_far"] is None and m2["flag_date"] == "2026-11-24"


def test_partial_bar_real_breakout_is_scaled_not_read_as_half_a_day():
    at_11 = datetime(2026, 11, 24, 11, 0, tzinfo=ET)
    f = _frame(0.55)                                            # 0.55x raw at 11:00 = a real ~2x day
    sf = OS.exit_metrics(f, at_11)["so_far"]
    assert sf["vol_ratio"] >= 1.5
    # an already-projected frame (live run) is not scaled twice
    assert OS.exit_metrics(_frame(2.1), at_11, vol_scaled=True)["so_far"]["vol_ratio"] == pytest.approx(2.1, abs=0.1)


def test_vr5_uses_completed_bars_only_when_partial():
    at_11 = datetime(2026, 11, 24, 11, 0, tzinfo=ET)
    quiet_today = OS.exit_metrics(_frame(0.05), at_11)["vr5"]   # a nearly empty forming bar must not drag vr5 down
    done = OS.exit_metrics(_frame(1.0), at_11.replace(hour=17))["vr5"]
    assert quiet_today == pytest.approx(1.0, abs=0.05) and done == pytest.approx(1.0, abs=0.05)


def test_early_close_day_scales_by_the_shorter_session():
    # Fri 27 Nov 2026 (day after Thanksgiving) closes 13:00 ET: 11:00 is 43% of that session, not 26% of a full one
    f = _frame(0.5)
    f.index = f.index + pd.Timedelta(days=3)
    assert f.index[-1].date() == date(2026, 11, 27)
    early = OS.exit_metrics(f, datetime(2026, 11, 27, 11, 0, tzinfo=ET))["so_far"]["frac"]
    normal = OS.exit_metrics(_frame(0.5), datetime(2026, 11, 24, 11, 0, tzinfo=ET))["so_far"]["frac"]
    assert early > normal + 0.1


def test_card_shows_so_far_note(S):
    cs = _cs(S, partial=True, so_far={"close": 555.0, "vol_ratio": 1.1, "frac": 0.3, "vs_range": "inside"}, flag_date="2026-11-23")
    st = _card(S, cs)
    assert any(n.startswith("So far today (30% of the session)") for n in st.notes) and st.extra["so_far"]


# ---------------------------------------------------------------- 3. percentile gate

def test_vol_index_percentile_not_min_max_claude_case():
    closes = [12.0] + [45.0] + list(np.linspace(12, 20, 249)) + [17.0] + [17.0]      # one spike to 45 in a 12-45 year
    closes = list(np.linspace(12, 20, 250)) + [45.0] + [14.0] * 0 + [17.0]
    r = OD.vol_index_rank("^VIX", {}, today=ASOF, closes=closes)
    minmax = (17 - 12) / (45 - 12) * 100
    assert minmax < 16 and r["pctile"] > 50 and r["rank"] == r["pctile"]            # min-max said 15; percentile says ~ 62
    ok, why = OB.itm_iv_gate({"regime": "Cheap", "vol_index": r}, {"options": {}})
    assert not ok and "percentile" in why


def test_stock_gate_uses_percentile_at_120_plus_days():
    reg = OD.iv_regime(30.0, 28.0, [20 + (i % 10) for i in range(150)] + [60.0], {"options": {}})
    assert reg["rank"] is not None and reg["pctile"] is not None
    ok, why = OB.itm_iv_gate({**reg, "regime": "Cheap"}, {"options": {}})
    assert "percentile" in why


# ---------------------------------------------------------------- 4. real position monitor

def _rows(S, fill=9.0, k=555.0, exp="2026-12-11"):
    ib = lambda sym, q, right, strike, e, avg: {"account": "U9876543", "symbol": sym, "secType": "OPT", "right": right,
                                                "strike": strike, "expiry": e, "qty": q, "avg_cost": avg, "multiplier": 100}
    rows, _ = POS.from_ib_positions([ib("SPY", 1, "C", 500.0, "20270820", 5200.0), ib("SPY", -1, "C", k, exp.replace("-", ""), fill * 100),
                                     ib("SPY", -1, "C", 580.0, "20261211", 400.0)], S)
    return rows






def test_income_watch_position_collected_basis_and_source(S):
    cs = _cs(S)
    ch = _chain(S)
    exp = next(e for e, v in ch["expiries"].items() if v["bucket"] == "itm_short")
    strike = ch["expiries"][exp]["calls"][len(ch["expiries"][exp]["calls"]) // 2]["strike"]
    real = {"short_strike": strike, "short_expiry": exp, "fill": 12.0, "leaps_strike": 500.0, "leaps_expiry": "2027-08-20"}
    logged = {"short_expiry": exp, "short_strike": strike, "date": "2026-11-18", "spot": strike + 4.0, "collected": 3.0}
    w = OP.income_watch(cs, ch, real, S, logged)
    assert w["source"] == "Position" and "2026-11-18 card close" in w["basis"]
    assert w["monitor"]["collected"] == pytest.approx(12.0 - 4.0, abs=0.01)         # fill - intrinsic at the logged close
    w2 = OP.income_watch(cs, ch, real, S, None)
    assert "approx" in w2["basis"] and w2["monitor"]["collected"] == pytest.approx(12.0 - max(ch["spot"] - strike, 0), abs=0.01)
    w3 = OP.income_watch(cs, ch, {**real, "fill": None}, S, None)
    assert w3["monitor"]["state"] == "n/a" and "fill price" in w3["basis"]
    lg = OP.income_watch(cs, ch, {"date": "2026-11-18", "short_strike": strike, "short_expiry": exp, "collected": 3.0,
                                  "leaps_strike": 500.0, "leaps_expiry": "2027-08-20"}, S)
    assert lg["source"] == "Logged" and lg["monitor"]["collected"] == 3.0






# ---------------------------------------------------------------- 5. new entries vs held

def test_heavy_range_break_drops_new_entry_but_held_keeps_check(S):
    cs = _cs(S, rng_hi20=500.0, rng_lo20=400.0, vol_r1=1.8)                            # spot ~560 above the range on 1.8x
    st, why = OB.itm_diagonal(_chain(S), cs, S, "MGN", iv=IV_OK, held=False)
    assert st is None and "range broke on heavy volume" in why
    held = _card(S, cs, held=True)
    assert held.liquidity == "CHECK" and any(c == "BREAK_UP" for c, _ in held.extra["exit_flags"])
    assert any(c.startswith("Held position:") for c in held.checks)
    prop = OB.propose(cs, _chain(S), {**IV_OK, "regime": "Cheap"}, "MGN", S, held_itm=False)
    assert any("range broke on heavy volume" in w for _, w in prop["skipped"])
    assert "itm_diag" in [x.key for x in OB.propose(cs, _chain(S), {**IV_OK, "regime": "Cheap"}, "MGN", S, held_itm=True)["top"]]
    quiet = _cs(S, rng_hi20=620.0, rng_lo20=590.0, close=587.0, vol_r1=0.8, vr5=0.9, ret5=-1.0)
    st, _ = OB.itm_diagonal(_chain(S), quiet, S, "MGN", iv=IV_OK, held=False)
    assert st is None or st.liquidity == "CHECK"                                      # a quiet break is a CHECK, not a drop


# ---------------------------------------------------------------- 6. SMSF unverified pill

def test_smsf_unverified_flag_on_etf_or_long_leg(S):
    etf = OB.smsf_tag(_card(S), "Index / Liquid ETF", S)
    # v2.4.7: verified by the user on SPY (26 Nov 2026): no "unverified" flag, a small verified tooltip instead
    assert etf.smsf == "Allowed" and "smsf_unverified" not in etf.extra and "unverified" not in etf.smsf_note.lower()
    assert "SPY" in etf.extra["smsf_verified"]
    stock = _card(S)
    stock.legs[0].dte = 300
    assert OB.smsf_tag(stock, "Mega-Cap Liquid", S).smsf == "Allowed" and "smsf_unverified" not in stock.extra
    S["options"]["smsf_far_dated_diagonals"] = "block"
    assert OB.smsf_tag(copy_card(stock), "Mega-Cap Liquid", S).smsf == "Blocked"          # default allow unchanged otherwise


def copy_card(st):
    return copy.deepcopy(st)


def test_smsf_blocks_cash_indexes_only_v247(S):
    base = _card(S)
    for sym in ("SPX", "RUT", "XSP", "NDX", "VIX", "DJX", "OEX", "XEO", "MRUT"):
        c = copy_card(base); c.ticker = sym
        assert OB.smsf_tag(c, "Index / Liquid ETF", S).smsf == "Blocked", sym
    for sym in ("SPY", "IWM", "QQQ", "AAPL"):
        c = copy_card(base); c.ticker = sym
        assert OB.smsf_tag(c, "Index / Liquid ETF", S).smsf == "Allowed", sym
