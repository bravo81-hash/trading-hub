# from: pv tests/test_options_math.py (ported for C6: imports point at trading_hub.stocks)
"""Black-Scholes, Greeks, implied vol and historical vol (stdlib math only)."""

import math

import numpy as np
import pytest

from trading_hub.stocks.options_math import bs_greeks, bs_price, hist_vol, implied_vol, norm_cdf


def test_norm_cdf_known_values():
    assert norm_cdf(0) == pytest.approx(0.5)
    assert norm_cdf(1.96) == pytest.approx(0.975, abs=1e-3)
    assert norm_cdf(-1.0) == pytest.approx(0.158655, abs=1e-5)


def test_bs_matches_hull_textbook_example():
    # Hull: S=42, K=40, r=10%, sigma=20%, T=0.5 -> call 4.76, put 0.81
    assert bs_price(42, 40, 0.5, 0.10, 0.20, "C") == pytest.approx(4.7594, abs=1e-3)
    assert bs_price(42, 40, 0.5, 0.10, 0.20, "P") == pytest.approx(0.8086, abs=1e-3)


@pytest.mark.parametrize("S,K,T,r,v", [(100, 100, 0.25, 0.04, 0.3), (250, 270, 0.1, 0.05, 0.6), (50, 40, 1.0, 0.0, 0.15)])
def test_put_call_parity(S, K, T, r, v):
    c, p = bs_price(S, K, T, r, v, "C"), bs_price(S, K, T, r, v, "P")
    assert c - p == pytest.approx(S - K * math.exp(-r * T), abs=1e-8)


def test_delta_matches_finite_difference_and_vega_is_per_vol_point():
    S, K, T, r, v = 100, 105, 0.3, 0.04, 0.35
    g = bs_greeks(S, K, T, r, v, "C")
    h = 0.01
    fd = (bs_price(S + h, K, T, r, v, "C") - bs_price(S - h, K, T, r, v, "C")) / (2 * h)
    assert g["delta"] == pytest.approx(fd, abs=1e-5)
    vfd = bs_price(S, K, T, r, v + 0.01, "C") - bs_price(S, K, T, r, v, "C")
    assert g["vega"] == pytest.approx(vfd, rel=0.02)
    assert g["theta"] < 0                                  # per calendar day, long option decays
    gp = bs_greeks(S, K, T, r, v, "P")
    assert gp["delta"] == pytest.approx(g["delta"] - 1, abs=1e-9)


def test_implied_vol_round_trip_and_bounds():
    px = bs_price(100, 110, 0.4, 0.04, 0.42, "C")
    assert implied_vol(px, 100, 110, 0.4, 0.04, "C") == pytest.approx(0.42, abs=1e-3)
    pp = bs_price(100, 90, 0.2, 0.04, 0.8, "P")
    assert implied_vol(pp, 100, 90, 0.2, 0.04, "P") == pytest.approx(0.8, abs=1e-3)
    assert implied_vol(0.0, 100, 110, 0.4, 0.04, "C") is None
    assert implied_vol(150.0, 100, 110, 0.4, 0.04, "C") is None      # above the stock price: impossible


def test_hist_vol_annualised_percent():
    rng = np.random.default_rng(1)
    r = rng.normal(0, 0.02, 400)
    close = 100 * np.exp(np.cumsum(r))
    hv = hist_vol(close, 252)
    assert hv == pytest.approx(0.02 * math.sqrt(252) * 100, rel=0.12)
    assert hist_vol(close[:5], 20) is None
