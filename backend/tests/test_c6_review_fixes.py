"""PR #11 review fixes: a missing value is never turned into a number (theta/vega, structure Greeks, IV/HV, dividend,
volume), call pairing stays inside one account, and 'Re-download all' reaches the TWS path."""
import asyncio

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from test_pv_v244 import S, _chain, _mk, _short_exp  # noqa: F401  (S is a fixture)
from trading_hub.stocks import data as D
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_pipeline as OP
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks import regime as RG
from trading_hub.stocks import sizing as SZ
import pv_synth as synth


# ---------------------------------------------------------------- theta / vega

def test_missing_broker_theta_vega_is_black_scholes_when_iv_known_never_zero():
    s = load_settings()
    row = OD.norm_row(100, 4.9, 5.1, 5.0, "C", 100, 30, s, greeks={"iv": 0.3, "delta": 0.52, "theta": None, "vega": None})
    assert row["delta"] == 0.52                                  # the broker's delta stays
    assert row["theta"] is not None and row["theta"] < 0 and row["vega"] > 0
    assert "Black-Scholes" in row["greeks_src"]


def test_missing_broker_theta_vega_stays_none_when_iv_unknown():
    s = load_settings()
    row = OD.norm_row(100, 0, 0, None, "C", 100, 30, s, greeks={"delta": 0.5})       # no quote, no IV
    assert row["iv"] is None and row["delta"] == 0.5
    assert row["theta"] is None and row["vega"] is None          # not 0.0
    both = OD.norm_row(100, 4.9, 5.1, 5.0, "C", 100, 30, s, greeks={"iv": 0.3, "delta": 0.5, "theta": -0.04, "vega": 0.1})
    assert both["theta"] == -0.04 and both["vega"] == 0.1 and both["greeks_src"] == "TWS model"


# ---------------------------------------------------------------- structure Greeks

def _leg(q, k, mid, e, dte=34, iv=0.2, delta=0.5, theta=-0.05, vega=0.1):
    return OB.Leg(q, "C", k, e, dte, mid - 0.05, mid + 0.05, mid, iv, delta, theta, vega, False)


def test_structure_greeks_total_only_when_every_leg_has_the_value(S):
    ch = _chain(S, div={"ex_div": None, "amount": None, "status": "none", "src": "t"})
    e = _short_exp(ch, "near")
    full = _mk(S, [_leg(1, 600, 12.0, e), _leg(-1, 620, 5.0, e, delta=0.3, theta=-0.03, vega=0.08)], 600.0, ch)
    assert full.greeks == {"delta": 20.0, "theta": -2.0, "vega": 2.0} and full.greeks_note == ""
    part = _mk(S, [_leg(1, 600, 12.0, e), _leg(-1, 620, 5.0, e, theta=None, vega=None)], 600.0, ch)
    assert part.greeks["delta"] == 0.0                                       # delta has a value on every leg: still totalled
    assert part.greeks["theta"] is None and part.greeks["vega"] is None     # not a quiet partial sum
    assert "net theta unavailable" in part.greeks_note and "net vega unavailable" in part.greeks_note
    assert "-1" in part.greeks_note                                           # names the leg with no value
    none_d = _mk(S, [_leg(1, 600, 12.0, e, delta=None), _leg(-1, 620, 5.0, e)], 600.0, ch)
    assert none_d.greeks["delta"] is None and none_d.to_dict()["greeks"]["delta"] is None


def test_unknown_vega_is_not_a_net_long_vega_for_the_credit_test(S):
    ch = _chain(S, div={"ex_div": None, "amount": None, "status": "none", "src": "t"})
    e = _short_exp(ch, "near")
    key = "bear_ir"         # not a named credit key and not a debit key: decided by net credit / net short vega
    assert key not in OB.CREDIT_KEYS and key not in OB.DEBIT_KEYS
    st = _mk(S, [_leg(1, 600, 12.0, e, vega=None), _leg(-1, 620, 5.0, e)], 600.0, ch, key=key)
    assert st.greeks["vega"] is None
    assert st.net_mid > 0 and OB.sells_premium(st) is False        # unknown vega is not read as negative (and not as 0 either)
    short_vega = _mk(S, [_leg(1, 600, 12.0, e, vega=0.05), _leg(-1, 620, 5.0, e, vega=0.2)], 600.0, ch, key=key)
    assert short_vega.greeks["vega"] < 0 and OB.sells_premium(short_vega) is True


# ---------------------------------------------------------------- missing IV / HV

def _em_chain(iv):
    rows = [{"strike": 100.0, "mid": 5.0, "delta": 0.5, "iv": iv, "two_sided": True}]
    return {"expiries": {"2026-12-18": {"dte": 30, "calls": rows, "puts": []}}}


def test_expected_move_is_missing_without_iv_or_hv_and_never_assumes_30pct():
    ch = _em_chain(None)
    assert OB._em(ch, "2026-12-18", 100.0, None) is None
    assert OB._em(ch, "2026-12-18", 100.0, type("CS", (), {"hv20": None})()) is None
    hv = OB._em(ch, "2026-12-18", 100.0, type("CS", (), {"hv20": 40.0})())      # HV20 still used when IV is absent
    assert hv == pytest.approx(100 * 0.40 * np.sqrt(30 / 365))
    iv = OB._em(_em_chain(0.25), "2026-12-18", 100.0, None)
    assert iv == pytest.approx(100 * 0.25 * np.sqrt(30 / 365))


def test_bull_call_is_not_priced_when_the_expected_move_is_missing(S):
    ch = _chain(S)
    for v in ch["expiries"].values():
        for side in ("calls", "puts"):
            for r in v[side]:
                r["iv"] = None
    cs = type("CS", (), {"state": "Trending", "hv20": None})()
    st, why = OB.bull_call(ch, cs, S, "MGN")
    assert st is None and ("no implied vol" in why or "expiry" in why)


def test_payoff_curve_is_missing_not_assumed_when_a_later_leg_has_no_iv(S):
    legs = [{"qty": -1, "right": "C", "strike": 100.0, "dte": 10, "iv": 0.3},
            {"qty": 1, "right": "C", "strike": 90.0, "dte": 200, "iv": None}]
    with pytest.raises(ValueError, match="not priceable"):
        OB.payoff_curve({"spot": 100.0, "legs": legs, "net_mid": 5.0}, S)
    legs[1]["iv"] = 0.3
    xs, ys = OB.payoff_curve({"spot": 100.0, "legs": legs, "net_mid": 5.0}, S)
    assert len(xs) == len(ys) == 121


def test_diagonal_payoff_estimate_is_labelled_when_it_has_to_assume_iv(S):
    ch = _chain(S, div={"ex_div": None, "amount": None, "status": "none", "src": "t"})
    e = _short_exp(ch, "near")
    st = _mk(S, [_leg(-1, 600, 5.0, e, dte=10), _leg(1, 560, 60.0, e, dte=200, iv=None)], 600.0, ch, key="itm_diag")
    OB._diag_payoff(st, S)
    assert any("assumed 30% IV (no IV or HV)" in n for n in st.notes)
    ok = _mk(S, [_leg(-1, 600, 5.0, e, dte=10), _leg(1, 560, 60.0, e, dte=200)], 600.0, ch, key="itm_diag")
    OB._diag_payoff(ok, S)
    assert not any("assumed" in n for n in ok.notes)


# ---------------------------------------------------------------- dividend

def test_unknown_dividend_amount_is_unknown_not_zero(S):
    ch = _chain(S, div={"ex_div": "2026-12-01", "amount": None, "status": "known", "src": "t"})
    e = _short_exp(ch, "near")
    itm = _mk(S, [_leg(1, 560, 45.0, e), _leg(-1, 580, 24.0, e)], 600.0, ch)
    assert itm.exdiv_risk and itm.liquidity == "CHECK"
    assert any("dividend amount is unknown" in c for c in itm.checks)
    assert not any("is under" in c or "beats" in c for c in itm.checks)          # not compared as a 0 dividend
    nan = _chain(S, div={"ex_div": "2026-12-01", "amount": float("nan"), "status": "estimated", "src": "t"})
    itm2 = _mk(S, [_leg(1, 560, 45.0, e), _leg(-1, 580, 24.0, e)], 600.0, nan)
    assert itm2.exdiv_risk and any("dividend amount is unknown" in c for c in itm2.checks)


def test_dividend_check_with_no_leg_iv_asks_for_a_manual_check(S):
    ch = _chain(S, div={"ex_div": "2026-12-01", "amount": 1.0, "status": "known", "src": "t"})
    e = _short_exp(ch, "near")
    itm = _mk(S, [_leg(1, 560, 45.0, e), _leg(-1, 580, 24.0, e, iv=None)], 600.0, ch)
    assert itm.exdiv_risk and any("has no implied vol" in c for c in itm.checks)


# ---------------------------------------------------------------- regime nit

def test_regime_summary_returns_a_tone_not_a_hex_colour():
    import re
    src = open(RG.__file__).read()
    assert not re.search(r"#[0-9a-fA-F]{6}", src) and "colour" not in src
    summ = RG.regime_summary.__doc__ or ""
    assert "colour" not in summ


# ---------------------------------------------------------------- volume

def test_missing_volume_column_and_nan_volume_stay_missing():
    df = pd.DataFrame({"Open": [1, 2], "High": [2, 3], "Low": [1, 1], "Close": [2, 3]}, index=pd.to_datetime(["2026-11-18", "2026-11-19"]))
    out = D.normalise(df)
    assert out["Volume"].isna().all()                                       # not 0
    df["Volume"] = [100.0, np.nan]
    assert D.normalise(df)["Volume"].tolist()[0] == 100.0 and np.isnan(D.normalise(df)["Volume"].iloc[1])


def test_volume_predicates_are_suppressed_when_volume_is_missing():
    from trading_hub.stocks import engine as E
    f = synth.frame([1.0] * 120, [1.0] * 120)
    f["Volume"] = np.nan
    feats = E.compute_features(f)
    assert feats["vol_ratio"].isna().all() and feats["dollar_vol20_m"].isna().all()
    bucket = SZ.bucket_from_dollar_volume(f, load_settings())
    assert bucket is None                                                      # unknown size, not 'small' from $0
    sizes = SZ.assign_sizes(load_settings(), {"ZZZ": f}, caps={})
    assert sizes["ZZZ"]["size"] == "small" and "assumed" in sizes["ZZZ"]["src"]


def test_tws_bar_without_volume_is_nan_not_zero(tmp_path):
    s = load_settings()
    s["data"]["cache_dir"] = str(tmp_path)

    class Bar:
        def __init__(self, d, vol):
            self.date, self.open, self.high, self.low, self.close, self.volume = d, 1, 2, 1, 2, vol

    class IB:
        async def qualifyContractsAsync(self, c):
            return [c]

        async def reqHistoricalDataAsync(self, c, **kw):
            return [Bar(pd.Timestamp("2026-11-19").date(), -1), Bar(pd.Timestamp("2026-11-20").date(), 500)]

    class Stock:
        def __init__(self, *a):
            pass
    out, errs = asyncio.run(D._tws_fetch_async(s, IB(), ["AAA"], {}, None, (Stock, Stock)))
    v = out["AAA"]["Volume"].tolist()
    assert np.isnan(v[0]) and v[1] == 500.0 and not errs


# ---------------------------------------------------------------- same-account call matching

def _opt(acct, qty, strike, expiry, fill=1.0):
    return {"symbol": "SPY", "secType": "OPT", "right": "C", "qty": qty, "strike": strike, "expiry": expiry, "account": acct, "fill": fill}


def test_real_short_never_pairs_across_accounts():
    rows = [_opt("A1", -1, 600.0, "2026-12-18"), _opt("A2", 1, 560.0, "2027-06-18")]     # short in A1, long in A2
    assert OP.real_short(rows, "SPY", "2026-11-20") is None
    same = rows + [_opt("A1", 1, 550.0, "2027-06-18")]
    got = OP.real_short(same, "SPY", "2026-11-20")
    assert got["short_strike"] == 600.0 and got["leaps_strike"] == 550.0               # the A1 long, never the A2 one


def test_real_short_leaps_comes_from_the_same_account_as_the_short():
    rows = [_opt("A1", -1, 600.0, "2026-12-18"), _opt("A1", 1, 550.0, "2027-03-19"), _opt("A2", 1, 570.0, "2027-09-17")]
    got = OP.real_short(rows, "SPY", "2026-11-20")
    assert got["leaps_strike"] == 550.0 and got["leaps_expiry"] == "2027-03-19"        # not the later A2 expiry
    logged = OP.real_short(rows, "SPY", "2026-11-20", {"short_expiry": "2026-12-18", "short_strike": 600.0})
    assert logged["leaps_strike"] == 550.0


# ---------------------------------------------------------------- TWS forced re-download

def test_tws_duration_force_asks_for_the_full_window_even_with_a_fresh_cache():
    fresh = pd.DataFrame({"Close": [1.0]}, index=[pd.Timestamp(D.now_et().date()) - pd.Timedelta(days=2)])
    assert D._tws_duration(fresh, "10 Y") == "1 M"
    assert D._tws_duration(fresh, "10 Y", force=True) == "10 Y"
    assert D._tws_duration(None, "10 Y", force=True) == "10 Y"


def _fake_ib(seen):
    class Bar:
        def __init__(self, d):
            self.date, self.open, self.high, self.low, self.close, self.volume = d, 1, 2, 1, 2, 10

    class IB:
        async def qualifyContractsAsync(self, c):
            return [c]

        async def reqHistoricalDataAsync(self, c, **kw):
            seen.append(kw["durationStr"])
            return [Bar(pd.Timestamp("2026-11-19").date())]
    return IB()


def test_tws_fetch_passes_force_to_the_duration_and_load_universe_passes_it_on(tmp_path):
    s = load_settings()
    s["data"]["cache_dir"] = str(tmp_path)

    class Stock:
        def __init__(self, *a):
            pass
    old = {"AAA": pd.DataFrame({"Close": [1.0]}, index=[pd.Timestamp(D.now_et().date()) - pd.Timedelta(days=2)])}
    seen: list[str] = []
    asyncio.run(D._tws_fetch_async(s, _fake_ib(seen), ["AAA"], old, None, (Stock, Stock)))
    asyncio.run(D._tws_fetch_async(s, _fake_ib(seen), ["AAA"], old, None, (Stock, Stock), force=True))
    assert seen == ["1 M", s["tws"].get("initial_duration", "10 Y")]
    got = {}

    def fake_tws(settings, port, todo, progress=None, **kw):
        got.update(kw)
        return {"AAA": synth.frame([1, 2], [1, 1])}, {}
    D.load_universe(s, ["AAA"], mode="tws", force=True, tws=object(), fetchers={"tws": fake_tws})
    assert got == {"force": True}
    got.clear()
    D.load_universe(s, ["AAA"], mode="tws", tws=object(), fetchers={"tws": fake_tws})
    assert got == {"force": False}
