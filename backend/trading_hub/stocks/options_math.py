"""Black-Scholes pricing, Greeks and implied volatility with the standard library only.

Research and education only. Look-only: nothing here talks to a broker.
Greeks are per share: theta per calendar day, vega per 1 vol point (0.01).
"""

from __future__ import annotations

import math

import numpy as np

SQRT2 = math.sqrt(2.0)


# from: pv scanner/options_math.py:16
def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / SQRT2))


# from: pv scanner/options_math.py:20
def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


# from: pv scanner/options_math.py:24
def _d1d2(S, K, T, r, q, sigma):
    v = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / v
    return d1, d1 - v


# from: pv scanner/options_math.py:30
def bs_price(S: float, K: float, T: float, r: float, sigma: float, right: str = "C", q: float = 0.0) -> float:
    right = right.upper()[0]
    if T <= 0 or sigma <= 0:
        return max(S - K, 0.0) if right == "C" else max(K - S, 0.0)
    d1, d2 = _d1d2(S, K, T, r, q, sigma)
    if right == "C":
        return S * math.exp(-q * T) * norm_cdf(d1) - K * math.exp(-r * T) * norm_cdf(d2)
    return K * math.exp(-r * T) * norm_cdf(-d2) - S * math.exp(-q * T) * norm_cdf(-d1)


# from: pv scanner/options_math.py:40
def bs_greeks(S: float, K: float, T: float, r: float, sigma: float, right: str = "C", q: float = 0.0) -> dict:
    right = right.upper()[0]
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        itm = (S > K) if right == "C" else (S < K)
        return {"delta": (1.0 if itm else 0.0) * (1 if right == "C" else -1), "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    d1, d2 = _d1d2(S, K, T, r, q, sigma)
    eq, er = math.exp(-q * T), math.exp(-r * T)
    pdf = norm_pdf(d1)
    gamma = eq * pdf / (S * sigma * math.sqrt(T))
    vega = S * eq * pdf * math.sqrt(T) / 100.0
    if right == "C":
        delta = eq * norm_cdf(d1)
        theta = (-S * eq * pdf * sigma / (2 * math.sqrt(T)) - r * K * er * norm_cdf(d2) + q * S * eq * norm_cdf(d1))
    else:
        delta = -eq * norm_cdf(-d1)
        theta = (-S * eq * pdf * sigma / (2 * math.sqrt(T)) + r * K * er * norm_cdf(-d2) - q * S * eq * norm_cdf(-d1))
    return {"delta": delta, "gamma": gamma, "theta": theta / 365.0, "vega": vega}


# from: pv scanner/options_math.py:59
def implied_vol(price: float, S: float, K: float, T: float, r: float, right: str = "C", q: float = 0.0,
                lo: float = 0.005, hi: float = 5.0, tol: float = 1e-6) -> float | None:
    """Bisection IV from an option price; None when the price is outside no-arbitrage bounds."""
    if price is None or not np.isfinite(price) or price <= 0 or T <= 0 or S <= 0 or K <= 0:
        return None
    disc_intr = max(S * math.exp(-q * T) - K * math.exp(-r * T), 0) if right.upper()[0] == "C" \
        else max(K * math.exp(-r * T) - S * math.exp(-q * T), 0)
    if price < disc_intr - 1e-9:
        return None
    f_lo, f_hi = bs_price(S, K, T, r, lo, right, q) - price, bs_price(S, K, T, r, hi, right, q) - price
    if f_lo > 0 or f_hi < 0:
        return None
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        f = bs_price(S, K, T, r, mid, right, q) - price
        if abs(f) < tol:
            return mid
        if f > 0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


# from: pv scanner/options_math.py:83
def hist_vol(close, n: int) -> float | None:
    """Annualised close-to-close realised volatility over the last n returns, in percent."""
    c = np.asarray(close, dtype=float)
    c = c[np.isfinite(c)]
    if len(c) < n + 1:
        return None
    lr = np.diff(np.log(c[-(n + 1):]))
    return float(np.std(lr, ddof=1) * math.sqrt(252) * 100)
