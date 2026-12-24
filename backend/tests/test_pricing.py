"""Pricing (N6) and BUG-6: goldens generated from the old apps' own code (fixtures/gen_p1_goldens.py)."""
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from trading_hub.core import pricing as px

ET = ZoneInfo("America/New_York")
MEL = ZoneInfo("Australia/Melbourne")
GOLD = json.loads((Path(__file__).parent / "fixtures" / "p1_goldens.json").read_text(encoding="utf-8"))
TOL = dict(rel=1e-9, abs=1e-12)


# ---- goldens: FLY (tie-break), PV, OD, TM on the same inputs
@pytest.mark.parametrize("row", GOLD["fly_bs"], ids=lambda r: f"{r[0]}-{r[1]}-{r[6]}")
def test_bs_greeks_match_fly(row):
    S, K, T, r, q, v, right, want = row
    got = px.bs_greeks(S, K, T, r, q, v, right)
    for k in ("price", "delta", "gamma", "theta", "vega"):
        assert got[k] == pytest.approx(want[k], **TOL), k
    assert px.bs_price(S, K, T, r, q, v, right) == pytest.approx(want["price"], **TOL)


@pytest.mark.parametrize("row", GOLD["pv_bs"], ids=lambda r: f"{r[0]}-{r[1]}-{r[6]}")
def test_bs_matches_pv(row):
    S, K, T, r, q, v, right, price, greeks = row
    got = px.bs_greeks(S, K, T, r, q, v, right)
    assert got["price"] == pytest.approx(price, **TOL)
    for k in ("delta", "gamma", "theta", "vega"):
        assert got[k] == pytest.approx(greeks[k], **TOL), k


@pytest.mark.parametrize("row", GOLD["iv"])
def test_implied_vol_matches_fly_and_pv(row):
    p, S, K, T, r, q, right, fly, pv = row
    got = px.implied_vol(p, S, K, T, r, q, right)
    assert got == pytest.approx(fly, abs=1e-10)
    assert got == pytest.approx(pv, abs=1e-6)   # PV bisection stops at a price tolerance


@pytest.mark.parametrize("row", GOLD["od_iv"])
def test_implied_vol_matches_od_with_zero_rates(row):
    p, S, K, T, right, od = row
    assert px.implied_vol(p, S, K, T, 0.0, 0.0, right) == pytest.approx(od, abs=1e-6)


@pytest.mark.parametrize("row", GOLD["tm_theta"])
def test_diagnostic_theta_matches_tm(row):
    S, K, T, v, right, rate, div, want = row
    assert px.bs_theta_per_day(S, K, T, v, right, rate, div) == pytest.approx(want, **TOL)


@pytest.mark.parametrize("row", GOLD["a14_put"])
def test_black76_matches_od_a14_put(row):
    F, K, T, s, want = row
    # OD's polynomial normal CDF is accurate to ~1e-7 (x the strike in points)
    assert px.black76_price(F, K, T, 0.0, s, "P") == pytest.approx(want, abs=K * 2e-7)


def test_vix_term_and_skew_match_fly():
    term = px.VolTerm(vix=18, vix3m=19, vix9d=16, vix6m=21)
    for dte, want in GOLD["atm_iv"]:
        assert px.atm_iv(dte, term) == pytest.approx(want, **TOL)
    for k, want in GOLD["skew"]:
        assert px.skewed_iv(7600, k, 130, 0.04, 0.013, term) == pytest.approx(want, **TOL)
    m = px.option_metrics(7600, 6800, 130, "P", term, 0.04, 0.013, iv_shock=3.0)
    for k, want in GOLD["metrics"].items():
        assert m[k] == (pytest.approx(want, **TOL) if isinstance(want, float) else want), k
    assert px.strike_for_delta(7600, 130, -0.30, 0.2, 0.04, 0.013, "P") == GOLD["sfd"][0]
    assert px.strike_for_delta(7600, 45, 0.25, 18, 0.04, 0.013, "C") == GOLD["sfd"][1]


# ---- ported old-app unit tests
# from: PV tests/test_options_math.py:11
def test_norm_cdf_known_values():
    assert px.norm_cdf(0) == pytest.approx(0.5)
    assert px.norm_cdf(1.96) == pytest.approx(0.975, abs=1e-3)
    assert px.norm_cdf(-1.0) == pytest.approx(0.158655, abs=1e-5)


# from: PV tests/test_options_math.py:17
def test_hull_textbook_example():
    assert px.bs_price(42, 40, 0.5, 0.10, 0.0, 0.20, "C") == pytest.approx(4.7594, abs=1e-3)
    assert px.bs_price(42, 40, 0.5, 0.10, 0.0, 0.20, "P") == pytest.approx(0.8086, abs=1e-3)


# from: PV tests/test_options_math.py:23, FLY tests/test_engine.py:52
@pytest.mark.parametrize("S,K,T,r,q,v", [(100, 100, 0.25, 0.04, 0, 0.3), (250, 270, 0.1, 0.05, 0, 0.6),
                                         (50, 40, 1.0, 0.0, 0, 0.15), (100, 100, 0.5, 0.04, 0.013, 0.18)])
def test_put_call_parity(S, K, T, r, q, v):
    c, p = px.bs_price(S, K, T, r, q, v, "C"), px.bs_price(S, K, T, r, q, v, "P")
    assert c - p == pytest.approx(S * math.exp(-q * T) - K * math.exp(-r * T), abs=1e-8)


# from: PV tests/test_options_math.py:29
def test_delta_matches_finite_difference_and_vega_is_per_vol_point():
    S, K, T, r, v = 100, 105, 0.3, 0.04, 0.35
    g = px.bs_greeks(S, K, T, r, 0.0, v, "C")
    h = 0.01
    fd = (px.bs_price(S + h, K, T, r, 0, v, "C") - px.bs_price(S - h, K, T, r, 0, v, "C")) / (2 * h)
    assert g["delta"] == pytest.approx(fd, abs=1e-5)
    vfd = px.bs_price(S, K, T, r, 0, v + 0.01, "C") - px.bs_price(S, K, T, r, 0, v, "C")
    assert g["vega"] == pytest.approx(vfd, rel=0.02)
    assert g["theta"] < 0
    gp = px.bs_greeks(S, K, T, r, 0.0, v, "P")
    assert gp["delta"] == pytest.approx(g["delta"] - 1, abs=1e-9)


# from: PV tests/test_options_math.py:42, OD tests/test_volmath.py:5
def test_implied_vol_round_trip_and_bounds():
    p = px.bs_price(100, 110, 0.4, 0.04, 0, 0.42, "C")
    assert px.implied_vol(p, 100, 110, 0.4, 0.04, 0, "C") == pytest.approx(0.42, abs=1e-3)
    pp = px.bs_price(100, 90, 0.2, 0.04, 0, 0.8, "P")
    assert px.implied_vol(pp, 100, 90, 0.2, 0.04, 0, "P") == pytest.approx(0.8, abs=1e-3)
    assert px.implied_vol(0.0, 100, 110, 0.4, 0.04, 0, "C") is None
    assert px.implied_vol(150.0, 100, 110, 0.4, 0.04, 0, "C") is None
    assert px.implied_vol(None, 100, 110, 0.4, 0.04, 0, "C") is None
    assert px.implied_vol(float("nan"), 100, 110, 0.4, 0.04, 0, "C") is None
    for right in "PC":
        p = px.bs_price(100, 95, 30 / 365, 0, 0, 0.22, right)
        assert px.implied_vol(p, 100, 95, 30 / 365, 0, 0, right) == pytest.approx(0.22, abs=1e-6)


# from: FLY tests/test_engine.py:45-72
def test_fly_engine_pricing_rules():
    assert 7.5 < px.bs_price(100, 100, 1.0, 0, 0, 0.2, "C") < 8.5
    assert px.bs_price(100, 90, 0.0, 0.04, 0.01, 0.2, "C") == 10
    assert px.bs_price(100, 90, 0.0, 0.04, 0.01, 0.2, "P") == 0
    assert px.bs_price(80, 90, 0.0, 0.04, 0.01, 0.2, "P") == 10
    g_p = px.bs_greeks(100, 95, 0.4, 0.04, 0.01, 0.2, "P")
    g_c = px.bs_greeks(100, 105, 0.4, 0.04, 0.01, 0.2, "C")
    assert g_p["delta"] < 0 < g_c["delta"]
    assert g_p["vega"] > 0 and g_c["vega"] > 0


# from: FLY tests/test_engine.py:75-91
def test_fly_skew_and_term_structure():
    term = px.VolTerm(vix=18, vix3m=19, vix9d=16, vix6m=21)
    atm = px.atm_iv(130, term)
    put_iv = px.skewed_iv(7600, 6800, 130, 0.04, 0.013, term)
    call_iv = px.skewed_iv(7600, 8400, 130, 0.04, 0.013, term)
    assert put_iv > atm and put_iv > call_iv
    term = px.VolTerm(vix=20, vix9d=16, vix3m=22, vix6m=24)
    assert px.atm_iv(30, term) == pytest.approx(0.20, abs=1e-9)
    assert px.atm_iv(93, term) == pytest.approx(0.22, abs=1e-9)
    assert px.atm_iv(30, term) < px.atm_iv(60, term) < px.atm_iv(93, term)
    assert px.atm_iv(30, px.VolTerm(vix=0)) == 0.18


# from: TM tests/test_risk_metrics.py:133
def test_theta_diagnostic_matches_finite_difference_and_rejects_bad_inputs():
    def price(t, right):
        s, k, r, q, vol = 100, 105, 0.04, 0.015, 0.2
        d1 = (math.log(s / k) + (r - q + vol * vol / 2) * t) / (vol * math.sqrt(t))
        d2 = d1 - vol * math.sqrt(t)
        n = lambda x: (1 + math.erf(x / math.sqrt(2))) / 2  # noqa: E731
        return (s * math.exp(-q * t) * n(d1) - k * math.exp(-r * t) * n(d2) if right == "C"
                else k * math.exp(-r * t) * n(-d2) - s * math.exp(-q * t) * n(-d1))
    for right in ("C", "P"):
        expected = -(price(.5 + 1e-5, right) - price(.5 - 1e-5, right)) / (2e-5 * 365)
        assert px.bs_theta_per_day(100, 105, .5, .2, right, div=.015) == pytest.approx(expected, abs=1e-8)
    assert px.bs_theta_per_day(-100, 105, .5, .2, "C") is None
    assert px.bs_theta_per_day(100, 105, .5, .2, "bad") is None
    assert px.bs_theta_per_day(100, 105, .5, px.DBL_MAX, "C") is None


def test_diagnostic_theta_equals_bs_greeks_theta():
    g = px.bs_greeks(7600, 7000, 20 / 365, 0.04, 0.0, 0.18, "P")
    assert px.bs_theta_per_day(7600, 7000, 20 / 365, 0.18, "P") == pytest.approx(g["theta"], **TOL)


def test_black76_parity_and_greeks():
    F, K, T, r, s = 7600, 7400, 0.2, 0.04, 0.18
    c, p = px.black76_price(F, K, T, r, s, "C"), px.black76_price(F, K, T, r, s, "P")
    assert c - p == pytest.approx(math.exp(-r * T) * (F - K), abs=1e-8)
    # Black-76 on F = S e^{(r-q)T} equals Black-Scholes on S
    S, q = 7500.0, 0.013
    Fw = S * math.exp((r - q) * T)
    assert px.black76_price(Fw, K, T, r, s, "P") == pytest.approx(px.bs_price(S, K, T, r, q, s, "P"), rel=1e-12)
    g = px.black76_greeks(F, K, T, r, s, "C")
    h = 0.01
    fd = (px.black76_price(F + h, K, T, r, s, "C") - px.black76_price(F - h, K, T, r, s, "C")) / (2 * h)
    assert g["delta"] == pytest.approx(fd, abs=1e-6)
    dt = 1e-5
    th = -(px.black76_price(F, K, T + dt, r, s, "C") - px.black76_price(F, K, T - dt, r, s, "C")) / (2 * dt) / 365
    assert g["theta"] == pytest.approx(th, rel=1e-5)
    vg = (px.black76_price(F, K, T, r, s + 1e-5, "C") - px.black76_price(F, K, T, r, s - 1e-5, "C")) / 2e-5 / 100
    assert g["vega"] == pytest.approx(vg, rel=1e-6)


def test_bad_right_rejected():
    with pytest.raises(ValueError):
        px.bs_price(100, 100, 0.1, 0, 0, 0.2, "X")


# ---- BUG-6: IV-from-mid time to expiry must not depend on the laptop's zone
EXPIRY = date(2026, 12, 18)  # PM-settled SPXW, 16:00 EST = 21:00 UTC
NOW_UTC = datetime(2026, 12, 15, 21, 0, tzinfo=timezone.utc)  # Tue 16:00 ET = Wed 08:00 Melbourne


def test_bug6_tte_and_iv_identical_in_melbourne_utc_and_et():
    instants = [NOW_UTC, NOW_UTC.astimezone(ET), NOW_UTC.astimezone(MEL)]
    assert instants[2].utcoffset().total_seconds() == 11 * 3600   # Melbourne summer time, UTC+11
    ttes = [px.years_to_expiry(EXPIRY, t) for t in instants]
    assert ttes[0] == ttes[1] == ttes[2] == pytest.approx(3.0 / 365, abs=1e-15)
    ivs = [px.iv_from_mid(25.0, 6800.0, 6750.0, EXPIRY, "P", t) for t in instants]
    assert ivs[0] is not None and ivs[0] == ivs[1] == ivs[2]
    # round trip: that IV reprices the mid on the same 3.0-day clock
    assert px.bs_price(6800.0, 6750.0, 3.0 / 365, 0, 0, ivs[0], "P") == pytest.approx(25.0, abs=1e-5)


def test_bug6_old_naive_clock_was_off_in_melbourne():
    # OD desk/risk.py:699: tt = max((expiry_midnight - datetime.now()).days, 0.5) / 365, naive local clock
    def old_tte(naive_now):
        return max((datetime(2026, 12, 18) - naive_now).days, 0.5) / 365
    mel_wall = NOW_UTC.astimezone(MEL).replace(tzinfo=None)   # what datetime.now() read in Melbourne
    et_wall = NOW_UTC.astimezone(ET).replace(tzinfo=None)
    assert old_tte(mel_wall) * 365 == pytest.approx(1)   # Wed 08:00 -> Fri 00:00 = 1 d 16 h, truncated to 1
    assert old_tte(et_wall) * 365 == pytest.approx(2)    # Tue 16:00 -> Fri 00:00 = 2 d 8 h, truncated to 2
    assert px.years_to_expiry(EXPIRY, NOW_UTC.astimezone(MEL)) * 365 == pytest.approx(3.0)
    old_iv = px.implied_vol(25.0, 6800.0, 6750.0, old_tte(mel_wall), 0, 0, "P")
    new_iv = px.iv_from_mid(25.0, 6800.0, 6750.0, EXPIRY, "P", NOW_UTC.astimezone(MEL))
    assert old_iv > new_iv * 1.5             # a 1-day clock instead of 3 overstated near-expiry IV


def test_bug6_am_settled_floor_and_naive_rejected():
    # AM monthly settles at the 09:30 open: Fri 18 Dec 09:30 ET is 6.5 h before the PM close
    pm = px.years_to_expiry(EXPIRY, NOW_UTC)
    am = px.years_to_expiry(EXPIRY, NOW_UTC, am_settled=True)
    assert (pm - am) * 365 * 24 == pytest.approx(6.5)
    assert px.years_to_expiry(EXPIRY, datetime(2026, 12, 18, 15, 0, tzinfo=ET)) == pytest.approx(0.5 / 365)
    assert px.years_to_expiry(EXPIRY, datetime(2026, 12, 21, tzinfo=ET)) == pytest.approx(0.5 / 365)
    with pytest.raises(ValueError):
        px.years_to_expiry(EXPIRY, datetime(2026, 12, 15, 16, 0))
    assert px.iv_from_mid(None, 6800.0, 6750.0, EXPIRY, "P", NOW_UTC) is None
    assert px.iv_from_mid(25.0, None, 6750.0, EXPIRY, "P", NOW_UTC) is None
