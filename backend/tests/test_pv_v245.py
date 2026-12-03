# from: pv tests/test_v245.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_income_tool_is_separate_and_open_income
"""v2.4.5: Claude's v2.4.4 review fixes (time-value monitor instead of a fixed-price close, rally wording + payoff
table, Black-Scholes ex-dividend extrinsic, exact delta bands, stale-leg penalty, 5/15% short-spread limits, VIX/VXN
rank gate, IV-history wait, Cheap-only plan, price-volume exits, separate income log), the SMSF far-dated diagonal
setting, and the 1-5 ticker Quick check. Offline (synthetic / mocked)."""

import copy
from datetime import date

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import iv_auto
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_pipeline as OP
from trading_hub.stocks import options_screen as OS
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks.demo import calm_range, demo_frames
from trading_hub.stocks.options_math import bs_price

ASOF = date(2026, 11, 20)
IV_OK = {"regime": "Cheap", "rank": None, "pctile": 18.0, "n_hist": 45, "ratio": 0.9, "basis": "45-day IV percentile 18"}
NO_DIV = {"ex_div": None, "amount": None, "status": "none", "src": "test"}
POS = {"source": "test", "saved_at": "", "accounts": [], "rows": [], "agg": {}, "note": ""}


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    s.setdefault("data", {})["cache_dir"] = str(tmp_path / "cache")
    s["options"]["itm_diag"].update(short_mode="fixed", long_delta=[0.75, 0.85])   # v2.4.9: pins the fixed-band builder these tests cover
    return s


def _cs(S, **kw):
    cs = OS.classify("SPY", calm_range(), S)
    for k, v in kw.items():
        setattr(cs, k, v)
    return cs


def _chain(S, spot=560.0, div=NO_DIV):
    ch = OD.synthetic_chain("SPY", spot, 13, OD.with_itm_buckets(S), asof=ASOF, spread_pct=0.02)
    ch["earnings"] = None
    ch["dividend"] = div
    return ch


def _card(S, ch=None, cs=None, held=False):
    st, why = OB.itm_diagonal(ch or _chain(S), cs or _cs(S), S, "MGN", iv=IV_OK, held=held)
    assert st is not None, why
    return st


# ---------------------------------------------------------------- bug 1: time-value monitor

def test_tv_monitor_states(S):
    m = OB.tv_monitor(600, 590, 14.0, 5.0, 15, S)                    # 4.0 left of 5.0 collected
    assert m["state"] == "HOLD" and m["left"] == pytest.approx(4.0) and m["pct"] == pytest.approx(80.0)
    assert OB.tv_monitor(600, 590, 10.9, 5.0, 15, S)["state"] == "ROLL SOON"   # 18% left
    assert OB.tv_monitor(600, 590, 10.4, 5.0, 15, S)["state"] == "ROLL NOW"    # 8% left
    assert OB.tv_monitor(600, 590, 14.0, 5.0, 7, S)["state"] == "ROLL SOON"    # 7 DTE
    assert OB.tv_monitor(600, 590, 14.0, 5.0, 5, S)["state"] == "ROLL NOW"     # 5 DTE
    assert OB.tv_monitor(600, 590, None, 5.0, 15, S)["state"] == "n/a"
    # a ~1% dip only shrinks intrinsic: the monitor tracks extrinsic, so no false trigger
    assert OB.tv_monitor(594, 590, 8.5, 5.0, 15, S)["state"] == "HOLD"


def test_itm_card_has_monitor_not_a_fixed_price(S):
    st = _card(S)
    x = st.extra
    assert "btc_price" not in x and x["monitor"]["state"] == "HOLD" and x["monitor"]["pct"] == pytest.approx(100.0)
    txt = " ".join(st.notes + st.rules)
    assert "GTC" not in txt and "re-priced daily" in txt and "10-20%" in txt


# ---------------------------------------------------------------- bug 2: rally wording + payoff table

def test_upside_loss_and_payoff_moves(S):
    st = _card(S)
    x = st.extra
    assert x["upside_loss"] == pytest.approx(round(st.net_mid - x["width"], 2), abs=0.02)
    assert [m["move"] for m in x["payoff_moves"]] == [-10, -5, 0, 10, 20]
    pnl = {m["move"]: m["pnl"] for m in x["payoff_moves"]}
    assert pnl[0] > 0 and pnl[0] > pnl[20] and pnl[-10] < pnl[-5] < pnl[0]      # tent: peak near the short strike
    assert pnl[20] > -x["upside_loss"] - 0.01                                     # never worse than debit - width
    txt = " ".join(st.notes)
    assert "A big rally loses a little" in txt and "debit − width" in txt


# ---------------------------------------------------------------- bug 3: ex-dividend extrinsic by Black-Scholes

def test_exdiv_extrinsic_uses_bs_at_days_left_claude_case(S):
    exp = "2026-12-04"
    leg = lambda q, k, mid: OB.Leg(q, "C", k, exp, 10, mid - 0.05, mid + 0.05, mid, 0.14, 0.8 if q > 0 else 0.7, 0, 0, False)
    ch = {"dividend": {"ex_div": "2026-12-01", "amount": 1.85, "status": "known", "src": "t"}}
    st = OB.Structure("itm_diag", "ITM", "SPY", [leg(1, 560, 45.0), leg(-1, 593, 9.5)], 600.0)
    OB._exdiv_check(st, ch, S)
    ext3 = bs_price(600, 593, 3 / 365, 0.04, 0.14, "C") - 7
    assert 0.6 < ext3 < 1.1                               # ~0.84 (Claude), not the ~2.5 the old sqrt-time scaling gave
    assert st.exdiv_risk and any("early assignment is likely" in c and f"{ext3:.2f}" in c for c in st.checks)


# ---------------------------------------------------------------- low-priority items

def test_plan_cheap_only(S):
    assert "itm_diag" not in OB.plan("Range / Chop", "Normal", "Index / Liquid ETF")
    assert OB.plan("Range / Chop", "Cheap", "Index / Liquid ETF")[0] == "itm_diag"


def test_iv_gate_uses_vol_index_then_own_history(S):
    base = {"regime": "Cheap", "rank": 80.0, "pctile": None, "n_hist": 200}
    ok, why = OB.itm_iv_gate({**base, "vol_index": {"sym": "^VIX", "rank": 22.0, "level": 14.1, "n": 252}}, S)
    assert ok and "VIX percentile 22" in why                    # the vol index wins over the ETF's own (high) rank
    ok, why = OB.itm_iv_gate({**base, "vol_index": {"sym": "^VXN", "rank": 76.0, "level": 25.0, "n": 252}}, S)
    assert not ok and "VXN percentile 76" in why
    ok, why = OB.itm_iv_gate({"regime": "Cheap", "rank": None, "pctile": None, "ratio": 0.8, "n_hist": 12}, S)
    assert not ok and "IV history building (12/20" in why


def test_vol_index_rank_injected_closes_not_cached(S, tmp_path):
    closes = list(np.linspace(10, 30, 252)) + [12.0]
    r = OD.vol_index_rank("^VIX", S, today=ASOF, closes=closes)
    assert r["level"] == 12.0 and r["n"] >= 252 and r["rank"] == pytest.approx(10.0, abs=1.5)
    assert not (tmp_path / "cache" / "meta" / "vol_index.json").exists()
    assert OD.vol_index_rank("^VIX", S, today=ASOF, closes=[15.0] * 30)["rank"] is None        # < 60 closes


def test_delta_bands_exact_from_settings(S):
    st = _card(S)
    L, Sh = st.legs
    assert 0.75 <= L.delta <= 0.85 and 0.65 <= Sh.delta <= 0.70
    S2 = copy.deepcopy(S)
    S2["options"]["itm_diag"]["short_delta"] = [0.40, 0.45]          # out of the money: no hidden widening into ITM
    st2, why = OB.itm_diagonal(_chain(S2), _cs(S2), S2, "MGN", iv=IV_OK)
    assert st2 is None and "0.40-0.45" in why
    S2["options"]["itm_diag"]["short_delta"] = [0.90, 0.95]          # honoured exactly, but net delta < 0: CHECK
    S2["options"]["itm_diag"]["min_short_extrinsic_pct"] = 0.0; S2["options"]["itm_diag"]["min_short_extrinsic_abs"] = 0.0           # v2.4.8: a 0.90+ delta short is under the $2 floor
    st3, _ = OB.itm_diagonal(_chain(S2), _cs(S2), S2, "MGN", iv=IV_OK)
    assert 0.90 <= st3.legs[1].delta <= 0.95 and st3.liquidity != "PASS" and any("outside" in c for c in st3.checks)
    assert OB._band(0.7, [0, 1]) == pytest.approx((0.675, 0.725))


def test_stale_legs_lose_before_better_net_delta(S):
    ch = _chain(S)
    good = _card(S, ch)
    short_e = next(e for e, v in ch["expiries"].items() if v["bucket"] == "itm_short")
    for r in ch["expiries"][short_e]["calls"]:
        if abs(r["strike"] - good.legs[1].strike) < 1e-6:
            r["stale"] = True
    st = _card(S, ch)
    assert not any(l.stale for l in st.legs) and st.legs[1].strike != good.legs[1].strike


def test_short_spread_soft_and_hard_limits(S):
    def with_spread(half):
        ch = _chain(S)
        e = next(e for e, v in ch["expiries"].items() if v["bucket"] == "itm_short")
        for r in ch["expiries"][e]["calls"]:
            r["bid"], r["ask"] = round(r["mid"] - half, 2), round(r["mid"] + half, 2)
        return OB.itm_diagonal(ch, _cs(S), S, "MGN", iv=IV_OK)[0]
    ext = _card(S).extra["short_extrinsic"]
    assert with_spread(0.01).liquidity == "PASS"
    soft = with_spread(ext * 0.06)                       # half-spread 6% of extrinsic: CHECK (> 5%), full 12% < 15%
    assert soft.liquidity == "CHECK" and "extrinsic" in soft.liquidity_note
    assert with_spread(ext * 0.10).liquidity == "FAIL"   # full spread 20% of extrinsic


# ---------------------------------------------------------------- price-volume exits + separation

def test_exit_flags(S):
    base = dict(rng_hi20=110.0, rng_lo20=100.0, vr5=1.0, ret5=0.0)
    f = lambda **kw: [c for c, _ in OB.itm_exit_flags(_cs(S, **{**base, **kw}), S)]
    assert f(close=111.0, vol_r1=1.6) == ["BREAK_UP"]
    assert f(close=111.0, vol_r1=1.2) == []                                  # break on light volume: no flag
    assert f(close=99.0, vol_r1=1.6) == ["BREAK_DN"]
    assert "WASHOUT" in f(close=99.0, vol_r1=2.3)
    assert f(close=101.0, vol_r1=0.7, vr5=0.8, ret5=-2.0) == ["SLIDE"]
    assert f(close=105.0, vol_r1=1.0) == []
    st = _card(S, cs=_cs(S, rng_hi20=500.0, rng_lo20=400.0, vol_r1=1.8), held=True)   # spot ~560 > range on heavy volume (held: kept as CHECK)
    assert any(c == "BREAK_UP" for c, _ in st.extra["exit_flags"]) and st.liquidity == "CHECK"




def test_pinned_expiry_is_fetched_exactly(S):
    exps = [(pd.Timestamp(ASOF) + pd.Timedelta(days=d)).date().isoformat() for d in (3, 10, 17, 30, 60, 120, 270)]
    pin = exps[1]
    got = OD.pick_expiries(exps, ASOF, OD.with_pinned(S, {"itm_held": pin}))
    assert got["itm_held"] == (pin, 10)


# ---------------------------------------------------------------- Part B: SMSF setting

def test_smsf_far_dated_setting_flip(S):
    st = _card(S)
    assert OB.smsf_tag(copy.deepcopy(st), "Index / Liquid ETF", S).smsf == "Allowed"
    x = copy.deepcopy(st); x.ticker = "XSP"
    assert OB.smsf_tag(x, "Index / Liquid ETF", S).smsf == "Blocked"
    S["options"]["smsf_far_dated_diagonals"] = "block"
    assert OB.smsf_tag(copy.deepcopy(st), "Mega-Cap Liquid", S).smsf == "Blocked"


# ---------------------------------------------------------------- Part C: Quick check

def test_parse_tickers():
    names, bad = OP.parse_tickers("nvda, msft spy;; $qqq 1abc nvda aapl tsla")
    assert names == ["NVDA", "MSFT", "SPY", "QQQ", "AAPL"]
    assert any("1ABC" in b for b in bad) and any("TSLA" in b for b in bad)
    assert OP.parse_tickers("brk.b") == (["BRK.B"], [])
    assert OP.parse_tickers("")[0] == []


@pytest.fixture
def demo_bundle(S):
    from trading_hub.stocks import pipeline
    names = ["SPY", "NVDA", "MSFT", "QQQ", "^VIX"]
    return pipeline.run(S, "free", [], False, names[:-1], {}, False, None, frames_override=demo_frames(names, calm=("SPY",)),
                        demo=True, journal=False)


def test_quick_check_demo_three_tickers(S, demo_bundle):
    ev, busy = [], []
    orig = OP.price_one

    def spy_price_one(*a, **k):
        busy.append(iv_auto.options_busy())
        return orig(*a, **k)
    OP.price_one = spy_price_one
    try:
        r = OP.quick_check(demo_bundle, S, "spy, nvda msft", demo=True, positions=POS, on_status=lambda *a: ev.append(a))
    finally:
        OP.price_one = orig
    assert r["quick"] and [x["cs"]["ticker"] for x in r["rows"]][0] == "SPY"            # PASS first
    assert {x["cs"]["ticker"] for x in r["rows"]} == {"SPY", "NVDA", "MSFT"}
    assert set(r["timings"]) >= {"bars", "SPY", "NVDA", "MSFT"} and r["secs"] >= 0
    assert all(busy) and not iv_auto.options_busy()
    states = {(t, s) for t, s, *_ in ev}
    assert {("SPY", "running"), ("SPY", "done"), ("NVDA", "done"), ("MSFT", "done")} <= states
    spy = r["rows"][0]
    assert "itm_diag" in [t["key"] for t in spy["top"]]


def test_quick_check_with_mocked_bars_and_chain_loader(S, demo_bundle):
    frames = demo_frames(["AAPL", "SPY", "^VIX"], calm=("AAPL",))
    calls = {"bars": 0, "chain": []}

    class _Res:
        primary = "mock"

    def bars(names, settings, mode, port):
        calls["bars"] += 1
        return {t: frames[t] for t in names + ["SPY"] if t in frames}, _Res()

    def chain_loader(t, settings, spot):
        calls["chain"].append(t)
        return OD.synthetic_chain(t, spot, 25, settings, asof=ASOF, spread_pct=0.02)
    r = OP.quick_check(demo_bundle, S, ["aapl", "zzzz"], demo=False, positions=POS, bars_loader=bars,
                       loaders={"yahoo": chain_loader, "earnings": lambda t: "2027-01-29",
                                "dividend": lambda t: NO_DIV,
                                "vol_index": lambda sym, s: {"sym": sym, "rank": 20.0, "level": 14.0, "n": 252}},
                       caps_fetcher=lambda t: 3.0e12)
    assert calls["bars"] == 1 and calls["chain"] == ["AAPL"]
    assert [x["cs"]["ticker"] for x in r["rows"]] == ["AAPL"]
    assert any("ZZZZ" in e for e in r["errors"])
    assert r["bars_source"] == "mock"
