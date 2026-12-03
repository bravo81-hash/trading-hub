# from: pv tests/test_v244.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_pipeline_fetches_itm_expiries_only_for_gated_names_and_journals_the_card
"""v2.4.4: finalists sorted PASS > CHECK > FAIL > none with the detail pane on the first PASS; the ITM diagonal (income)
with its chart / IV gates, health numbers and the ex-dividend CHECK on short in-the-money calls. Offline (synthetic)."""

import copy
from datetime import date

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_pipeline as OP
from trading_hub.stocks import options_screen as OS
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks.demo import calm_range, demo_frames, random_walk

ASOF = date(2026, 11, 20)


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    s.setdefault("data", {})["cache_dir"] = str(tmp_path / "cache")
    s["options"]["itm_diag"].update(short_mode="fixed", long_delta=[0.75, 0.85])   # v2.4.9: pins the fixed-band builder these tests cover
    return s


def _row(t, status):
    return {"cs": {"ticker": t}, "top": [] if status == "none" else [{"liquidity": status}]}


# ---------------------------------------------------------------- 1. sort + default row

def test_sort_by_status_is_stable_and_ordered():
    rows = [_row("INSM", "none"), _row("A", "CHECK"), _row("CVX", "PASS"), _row("B", "FAIL"), _row("PEP", "PASS"),
            _row("C", "CHECK"), _row("D", "none")]
    out = OP.sort_by_status(rows)
    assert [r["cs"]["ticker"] for r in out] == ["CVX", "PEP", "A", "C", "B", "INSM", "D"]
    assert OP.default_row(out) == 0


def test_default_row_first_pass_else_check_else_first():
    assert OP.default_row([_row("INSM", "none"), _row("A", "CHECK"), _row("CVX", "PASS")]) == 2
    assert OP.default_row([_row("INSM", "none"), _row("B", "FAIL"), _row("A", "CHECK")]) == 2
    assert OP.default_row([_row("INSM", "none"), _row("B", "FAIL")]) == 0
    assert OP.default_row([]) == 0


# ---------------------------------------------------------------- 2. ADX / ATR% percentile

def test_adx_atr_calm_range_vs_trend():
    calm = OS.adx_atr(calm_range())
    assert calm["adx14"] < 20 and calm["atr_pctile"] <= 10 and calm["atr_n"] == 252 and calm["atr_pct14"] > 0
    idx = pd.bdate_range(end="2026-11-20", periods=300)
    c = 100 * np.exp(np.linspace(0, 0.8, 300))                 # steady climb: strong trend
    trend = pd.DataFrame({"Open": c * 0.998, "High": c * 1.004, "Low": c * 0.994, "Close": c, "Volume": 1e6}, index=idx)
    assert OS.adx_atr(trend)["adx14"] > 40
    assert OS.adx_atr(trend.iloc[:20])["adx14"] is None        # too short


def test_chart_state_carries_adx_and_atr(S):
    cs = OS.classify("SPY", calm_range(), S)
    assert cs.state == "Range / Chop" and cs.tier == "Index / Liquid ETF"
    assert cs.adx14 is not None and cs.atr_pctile is not None and "adx14" in cs.to_dict()
    assert OB.itm_chart_gates(cs, S)[0]


# ---------------------------------------------------------------- 3. gates

def _calm_cs(S, **kw):
    cs = OS.classify("SPY", calm_range(), S)
    for k, v in kw.items():
        setattr(cs, k, v)
    return cs


def test_chart_gates_each_fail(S):
    for kw, word in (({"state": "Fresh Breakout"}, "Range / Chop"), ({"tier": "High-Vol / Mid-Small / Scanner"}, "mega-cap"),
                     ({"adx14": 23.0}, "ADX"), ({"atr_pctile": 60.0}, "ATR%"), ({"atr_pctile": None}, "ATR%")):
        ok, why = OB.itm_chart_gates(_calm_cs(S, **kw), S)
        assert not ok and any(word in w for w in why), (kw, why)


def test_iv_gate_rank_percentile_and_fallback(S):
    g = lambda **iv: OB.itm_iv_gate({"regime": "Normal", "rank": None, "pctile": None, "ratio": None, "n_hist": 0, **iv}, S)[0]
    assert g(rank=25.0) and not g(rank=35.0)
    assert g(pctile=10.0, n_hist=40) and not g(pctile=30.0, n_hist=40)
    # v2.4.5: no IV/HV stand-in any more: under 20 saved IV days the gate waits
    ok, why = OB.itm_iv_gate({"regime": "Normal", "rank": None, "pctile": None, "ratio": 0.9, "n_hist": 7}, S)
    assert not ok and "IV history building" in why and "7/20" in why
    assert not OB.itm_iv_gate({"regime": "Earnings", "basis": "x"}, S)[0]


# ---------------------------------------------------------------- 4. the builder

IV_OK = {"regime": "Cheap", "rank": None, "pctile": 18.0, "n_hist": 45, "ratio": 0.9, "basis": "45-day IV percentile 18"}


def _chain(S, spot=560.0, div=None, earnings=None, buckets=True):
    ch = OD.synthetic_chain("SPY", spot, 13, OD.with_itm_buckets(S) if buckets else S, asof=ASOF, spread_pct=0.02)
    ch["earnings"] = earnings
    if div is not None:
        ch["dividend"] = div
    return ch


NO_DIV = {"ex_div": None, "amount": None, "status": "none", "src": "test"}


def test_itm_diagonal_legs_and_health_numbers(S):
    st, why = OB.itm_diagonal(_chain(S, div=NO_DIV), _calm_cs(S), S, "MGN", iv=IV_OK)
    assert st is not None, why
    L, Sh = st.legs
    assert L.qty == 1 and Sh.qty == -1 and L.right == Sh.right == "C"
    lo, hi = S["options"]["itm_diag"]["leaps_dte"]          # v2.4.8: LEAPS window is a setting (now 300-560)
    assert lo - 10 <= L.dte <= hi + 10 and 14 <= Sh.dte <= 21
    assert 0.75 <= L.delta <= 0.85 and 0.65 <= Sh.delta <= 0.70 and L.strike < Sh.strike < st.spot   # v2.4.5: exact bands
    x = st.extra
    assert 0.08 <= x["net_delta"] <= 0.15
    assert x["short_intrinsic"] == pytest.approx(st.spot - Sh.strike, abs=0.01)
    assert x["short_extrinsic"] == pytest.approx(Sh.mid - (st.spot - Sh.strike), abs=0.01)
    assert x["short_extrinsic_pct_leaps"] == pytest.approx(x["short_extrinsic"] / L.mid * 100, abs=0.05)
    assert x["short_strike_vs_spot_pct"] < 0
    assert "btc_price" not in x and x["monitor"]["state"] == "HOLD"          # v2.4.5: time-value monitor, no fixed price
    assert x["adx14"] is not None and x["atr_pctile"] is not None
    txt = " ".join(st.notes + st.rules)
    assert "peaks" in txt and "Crash risk" in txt and "time value" in txt and "GTC" not in txt and "net delta climbs" in txt
    assert st.net_mid > 0 and st.net_nat >= st.net_mid and st.estimated and st.max_loss > 0
    assert st.liquidity == "PASS" and not st.exdiv_risk, st.liquidity_note


def test_itm_diagonal_needs_its_expiries_and_no_earnings_before_short(S):
    assert OB.itm_diagonal(_chain(S, buckets=False), _calm_cs(S), S, "MGN", iv=IV_OK)[0] is None
    ch = _chain(S, div=NO_DIV)
    short = next(e for e, v in ch["expiries"].items() if v["bucket"] == "itm_short")
    st, why = OB.itm_diagonal({**ch, "earnings": short}, _calm_cs(S), S, "MGN", iv=IV_OK)
    assert st is None and "earnings" in why
    leaps = next(e for e, v in ch["expiries"].items() if v["bucket"] == "itm_leaps")
    st, _ = OB.itm_diagonal({**ch, "earnings": leaps}, _calm_cs(S), S, "MGN", iv=IV_OK)   # only the LEAPS spans it
    assert st is not None and not st.earnings_short


def test_itm_diagonal_is_a_premium_seller_for_earnings(S):
    st, _ = OB.itm_diagonal(_chain(S, div=NO_DIV), _calm_cs(S), S, "MGN", iv=IV_OK)
    assert OB.sells_premium(st)
    assert "itm_diag" not in OB.plan("Range / Chop", "Earnings", "Index / Liquid ETF")
    assert OB.plan("Range / Chop", "Cheap", "Mega-Cap Liquid")[0] == "itm_diag"
    assert "itm_diag" not in OB.plan("Range / Chop", "Normal", "Mega-Cap Liquid")   # v2.4.5: Cheap IV only
    assert "itm_diag" not in OB.plan("Range / Chop", "Rich", "Mega-Cap Liquid")
    st2, _ = OB.itm_diagonal({**_chain(S, div=NO_DIV), "earnings_unknown": True}, _calm_cs(S, ticker="MSFT", tier="Mega-Cap Liquid"),
                             S, "MGN", iv=IV_OK)
    assert st2.liquidity == "CHECK" and any("Earnings date unknown" in c for c in st2.checks)


def test_itm_diagonal_short_quote_too_wide_fails(S):
    ch = _chain(S, div=NO_DIV)
    short = next(e for e, v in ch["expiries"].items() if v["bucket"] == "itm_short")
    for r in ch["expiries"][short]["calls"]:
        r["bid"], r["ask"] = round(r["mid"] - 2.5, 2), round(r["mid"] + 2.5, 2)
    st, _ = OB.itm_diagonal(ch, _calm_cs(S), S, "MGN", iv=IV_OK)
    assert st.liquidity == "FAIL" and "extrinsic" in st.liquidity_note


def test_smsf_allows_the_itm_diagonal_on_etfs_and_stocks_v245(S):
    st, _ = OB.itm_diagonal(_chain(S, div=NO_DIV), _calm_cs(S), S, "MGN", iv=IV_OK)
    assert OB.smsf_tag(copy.deepcopy(st), "Index / Liquid ETF", S).smsf == "Allowed"
    assert OB.smsf_tag(copy.deepcopy(st), "Mega-Cap Liquid", S).smsf == "Allowed"
    S["options"]["smsf_far_dated_diagonals"] = "block"                   # the old rule, one settings line away
    assert OB.smsf_tag(copy.deepcopy(st), "Mega-Cap Liquid", S).smsf == "Blocked"


# ---------------------------------------------------------------- 5. ex-dividend CHECK

def _short_exp(ch, b="itm_short"):
    return next(e for e, v in ch["expiries"].items() if v["bucket"] == b)


def test_exdiv_before_short_expiry_checks_the_itm_diagonal(S):
    ch = _chain(S)
    exd = (pd.Timestamp(_short_exp(ch)) - pd.Timedelta(days=5)).date().isoformat()
    ch["dividend"] = {"ex_div": exd, "amount": 0.5, "status": "known", "src": "test"}
    st, _ = OB.itm_diagonal(ch, _calm_cs(S), S, "MGN", iv=IV_OK)
    assert st.liquidity == "CHECK" and st.exdiv_risk and any("Ex-dividend" in c for c in st.checks)
    ch["dividend"] = {"ex_div": exd, "amount": 50.0, "status": "known", "src": "test"}      # dividend > extrinsic
    st, _ = OB.itm_diagonal(ch, _calm_cs(S), S, "MGN", iv=IV_OK)
    assert any("early assignment is likely" in c for c in st.checks)
    late = (pd.Timestamp(_short_exp(ch)) + pd.Timedelta(days=5)).date().isoformat()
    ch["dividend"] = {"ex_div": late, "amount": 50.0, "status": "known", "src": "test"}
    st, _ = OB.itm_diagonal(ch, _calm_cs(S), S, "MGN", iv=IV_OK)
    assert not st.exdiv_risk and st.liquidity == "PASS"
    ch["dividend"] = {"ex_div": None, "amount": None, "status": "unknown", "src": "test"}
    st, _ = OB.itm_diagonal(ch, _calm_cs(S), S, "MGN", iv=IV_OK)
    assert st.liquidity == "CHECK" and any("Ex-dividend date unknown" in c for c in st.checks)


def _mk(S, legs, spot, chain, key="bull_call"):
    st = OB.Structure(key, OB.NAMES[key], "XYZ", legs, spot, width=abs(legs[1].strike - legs[0].strike))
    return OB._finish(st, S, chain)


def test_exdiv_check_only_touches_short_itm_calls(S):
    ch = _chain(S, div={"ex_div": "2026-12-01", "amount": 25.0, "status": "known", "src": "t"})
    e = _short_exp(ch, "near")
    leg = lambda q, k, mid: OB.Leg(q, "C", k, e, 34, mid - 0.05, mid + 0.05, mid, 0.2, 0.5, 0, 0, False)
    otm = _mk(S, [leg(1, 600, 12.0), leg(-1, 620, 5.0)], 600.0, ch)              # short call OTM: unchanged
    assert not otm.exdiv_risk and not any("Ex-dividend" in c for c in otm.checks)
    itm = _mk(S, [leg(1, 560, 45.0), leg(-1, 580, 24.0)], 600.0, ch)             # short call ITM, dividend > extrinsic
    assert itm.exdiv_risk and itm.liquidity == "CHECK"
    ch["dividend"] = {"ex_div": None, "amount": None, "status": "none", "src": "t"}
    assert not _mk(S, [leg(1, 560, 45.0), leg(-1, 580, 24.0)], 600.0, ch).exdiv_risk
    ch.pop("dividend")                                                              # no lookup (tests / demo): no check
    assert not _mk(S, [leg(1, 560, 45.0), leg(-1, 580, 24.0)], 600.0, ch).exdiv_risk


class _FakeTk:
    def __init__(self, days, amts, cal=None):
        self.dividends = pd.Series(amts, index=pd.to_datetime(days))
        self.calendar = cal or {}


def test_yahoo_dividend_known_estimated_none():
    today = date(2026, 11, 26)
    k = OD._yahoo_dividend(_FakeTk(["2026-08-20", "2026-11-19"], [0.91, 0.98], {"Ex-Dividend Date": date(2026, 12, 1)}), today)
    assert k == {"ex_div": "2026-12-01", "amount": 0.98, "status": "known", "src": "Yahoo calendar"}
    e = OD._yahoo_dividend(_FakeTk(["2026-03-20", "2026-06-18", "2026-09-18"], [1.8, 1.9, 1.889]), today, fund=True)
    assert e["status"] == "estimated" and "2026-12-10" <= e["ex_div"] <= "2026-12-25"
    assert OD._yahoo_dividend(_FakeTk([], []), today)["status"] == "none"
    assert OD._yahoo_dividend(_FakeTk(["2024-01-05"], [0.1]), today)["status"] == "none"


def test_dividend_cache_and_load_chain_hook(S, monkeypatch):
    calls = []
    ch = OD.load_chain("SPY", S, 600.0, 13, loaders={"yahoo": lambda t, s, sp: _chain(S, buckets=False),
                                                     "earnings": lambda t: None,
                                                     "dividend": lambda t: calls.append(t) or {"ex_div": "2026-12-19", "amount": 1.9,
                                                                                               "status": "estimated", "src": "t"}})
    assert calls == ["SPY"] and ch["dividend"]["ex_div"] == "2026-12-19" and any("ex-dividend" in n for n in ch["notes"])
    no = OD.load_chain("SPY", S, 600.0, 13, loaders={"yahoo": lambda t, s, sp: _chain(S, buckets=False), "earnings": lambda t: None})
    assert "dividend" not in no                                                     # injected loaders without a fetcher: skipped
    assert OD.yahoo_dividend("SPX", S)["status"] == "none"


def test_atm_iv_ignores_the_itm_expiries(S):
    a = _chain(S, buckets=False)
    b = _chain(S)
    assert OD.atm_iv(a) == OD.atm_iv(b)


# ---------------------------------------------------------------- 6. pipeline + journal

