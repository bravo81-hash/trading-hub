"""Option pricing (N6): Black-Scholes, Black-76, implied vol, Greeks, diagnostic theta, VIX skew model.

One copy for the whole app. Standard library only (normal CDF via math.erf).
Units (FLY convention, also PV/TM): vols are decimals (0.18), T in years of 365 calendar days,
Greeks per share/point: theta per calendar day, vega per 1 vol point (0.01).

Tie-break where the old apps differed: FLY `pricing.py` (Bhavik, Phase 3 plan). Deviations:
- PV `scanner/options_math.py:30` has the same maths with a different argument order
  (S, K, T, r, sigma, right, q) and returns undiscounted intrinsic when sigma <= 0; FLY
  discounts the forward intrinsic. Its IV is bisection only (lo 0.005, hi 5).
- OD `desk/volmath.py:14` prices with r = q = 0 (forward-style) and a bisection IV capped at
  3.0; pass r=q=0 here for the same numbers. OD `desk/a14.py:38` uses a polynomial normal-CDF
  approximation (Abramowitz-Stegun 26.2.17, error < 1e-7); math.erf here is exact.
- TM `market_metrics.py:90` is ported as `bs_theta_per_day` (a diagnostic, not IB's theta).
FLY used scipy.stats.norm; math.erf agrees to ~1e-15.

Model prices are a model, not a live quote: label them "model" in the UI.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timezone

from . import calendar as nyse

SQRT2 = math.sqrt(2.0)
DAYS_PER_YEAR = 365.0
DBL_MAX = 1.7976931348623157e308


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / SQRT2))


def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _right(right: str) -> str:
    r = (right or "").strip().upper()[:1]
    if r not in ("C", "P"):
        raise ValueError(f"right must be 'C' or 'P', got {right!r}")
    return r


def _safe_t(dte: float) -> float:
    # from: FLY pricing.py:17
    return max(float(dte), 0.0) / DAYS_PER_YEAR


# ------------------------------------------------------------------ Black-Scholes (spot, with carry q)
# from: FLY pricing.py:21
def bs_d1_d2(S: float, K: float, T: float, r: float, q: float, sigma: float) -> tuple[float, float]:
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return float("nan"), float("nan")
    vol_sq = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / vol_sq
    return d1, d1 - vol_sq


# from: FLY pricing.py:30
def bs_price(S: float, K: float, T: float, r: float, q: float, sigma: float, right: str) -> float:
    """European Black-Scholes price per share/point."""
    right = _right(right)
    if T <= 1e-8:
        return max(K - S, 0.0) if right == "P" else max(S - K, 0.0)
    if sigma <= 1e-8:
        fwd = S * math.exp((r - q) * T)
        df = math.exp(-r * T)
        return df * max(K - fwd, 0.0) if right == "P" else df * max(fwd - K, 0.0)
    d1, d2 = bs_d1_d2(S, K, T, r, q, sigma)
    df_r, df_q = math.exp(-r * T), math.exp(-q * T)
    if right == "C":
        return S * df_q * norm_cdf(d1) - K * df_r * norm_cdf(d2)
    return K * df_r * norm_cdf(-d2) - S * df_q * norm_cdf(-d1)


# from: FLY pricing.py:48
def bs_greeks(S: float, K: float, T: float, r: float, q: float, sigma: float, right: str) -> dict:
    """{'price','delta','gamma','theta','vega'}: theta per calendar day, vega per vol point."""
    right = _right(right)
    if T <= 1e-8 or sigma <= 1e-8 or S <= 0:
        intrinsic = max(K - S, 0.0) if right == "P" else max(S - K, 0.0)
        delta = (-1.0 if S < K else 0.0) if right == "P" else (1.0 if S > K else 0.0)
        return {"price": intrinsic, "delta": delta, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    d1, d2 = bs_d1_d2(S, K, T, r, q, sigma)
    df_r, df_q = math.exp(-r * T), math.exp(-q * T)
    nd1 = norm_pdf(d1)
    sqrt_t = math.sqrt(T)
    if right == "C":
        price = S * df_q * norm_cdf(d1) - K * df_r * norm_cdf(d2)
        delta = df_q * norm_cdf(d1)
        theta_yr = -S * df_q * nd1 * sigma / (2.0 * sqrt_t) - r * K * df_r * norm_cdf(d2) + q * S * df_q * norm_cdf(d1)
    else:
        price = K * df_r * norm_cdf(-d2) - S * df_q * norm_cdf(-d1)
        delta = -df_q * norm_cdf(-d1)
        theta_yr = -S * df_q * nd1 * sigma / (2.0 * sqrt_t) + r * K * df_r * norm_cdf(-d2) - q * S * df_q * norm_cdf(-d1)
    return {
        "price": float(price),
        "delta": float(delta),
        "gamma": float(df_q * nd1 / (S * sigma * sqrt_t)),
        "theta": float(theta_yr / DAYS_PER_YEAR),
        "vega": float(S * df_q * nd1 * sqrt_t / 100.0),
    }


# from: FLY pricing.py:212 (Newton, then bisection fallback)
def implied_vol(price: float | None, S: float, K: float, T: float, r: float, q: float, right: str,
                tol: float = 1e-6, max_iter: int = 60) -> float | None:
    """Black-Scholes implied vol (decimal) from a mid/last/close; None when the price is unusable.

    PV (bisection, 0.005-5), OD (bisection, r=0, cap 3.0, None above spot/strike) and TM
    (bisection 1e-4-5) agree to the tolerance on valid prices; FLY's edge rules win here.
    """
    if price is None or not math.isfinite(price) or price <= 0 or S <= 0 or K <= 0 or T <= 1e-12:
        return None
    right = _right(right)
    disc_k, disc_s = K * math.exp(-r * T), S * math.exp(-q * T)
    intrinsic = max(0.0, disc_k - disc_s) if right == "P" else max(0.0, disc_s - disc_k)
    if price < intrinsic - 0.05:
        return None
    if price < intrinsic:
        price = intrinsic + 1e-6

    sigma = 0.25
    for _ in range(max_iter):
        g = bs_greeks(S, K, T, r, q, sigma, right)
        vega_per_unit = g["vega"] * 100.0
        diff = g["price"] - price
        if abs(diff) < tol and vega_per_unit > 0:
            return float(max(sigma, 1e-4))
        if vega_per_unit < 1e-12:
            break
        sigma -= diff / vega_per_unit
        if not (1e-4 < sigma < 5.0):
            break
    else:
        return float(max(min(sigma, 5.0), 1e-4))

    lo, hi = 1e-4, 5.0
    plo = bs_price(S, K, T, r, q, lo, right) - price
    phi = bs_price(S, K, T, r, q, hi, right) - price
    if plo * phi > 0:
        if abs(plo) < 0.05:
            return lo
        if abs(phi) < 0.05:
            return hi
        return None
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        pm = bs_price(S, K, T, r, q, mid, right) - price
        if abs(pm) < tol:
            return float(mid)
        if plo * pm <= 0:
            hi, phi = mid, pm
        else:
            lo, plo = mid, pm
    return float(0.5 * (lo + hi))


# ------------------------------------------------------------------ Black-76 (forward)
# from: OD desk/a14.py:46 (put_price; generalised to calls and a discount factor)
def black76_price(F: float, K: float, T: float, r: float, sigma: float, right: str) -> float:
    """Black-76 price on a forward F, discounted at r. OD's A14 scanner used r = 0 (undiscounted)."""
    right = _right(right)
    df = math.exp(-r * max(T, 0.0))
    if T <= 1e-6 or sigma <= 1e-6:
        return df * (max(K - F, 0.0) if right == "P" else max(F - K, 0.0))
    sT = sigma * math.sqrt(T)
    d1 = (math.log(F / K) + 0.5 * sT * sT) / sT
    d2 = d1 - sT
    if right == "C":
        return df * (F * norm_cdf(d1) - K * norm_cdf(d2))
    return df * (K * norm_cdf(-d2) - F * norm_cdf(-d1))


def black76_greeks(F: float, K: float, T: float, r: float, sigma: float, right: str) -> dict:
    """Black-76 price, delta (dP/dF), gamma, theta per calendar day, vega per vol point."""
    right = _right(right)
    price = black76_price(F, K, T, r, sigma, right)
    if T <= 1e-6 or sigma <= 1e-6 or F <= 0 or K <= 0:
        delta = (-1.0 if F < K else 0.0) if right == "P" else (1.0 if F > K else 0.0)
        return {"price": price, "delta": delta * math.exp(-r * max(T, 0.0)), "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    df = math.exp(-r * T)
    sT = sigma * math.sqrt(T)
    d1 = (math.log(F / K) + 0.5 * sT * sT) / sT
    pdf = norm_pdf(d1)
    delta = df * (norm_cdf(d1) if right == "C" else norm_cdf(d1) - 1.0)
    theta_yr = -df * F * pdf * sigma / (2.0 * math.sqrt(T)) + r * price
    return {
        "price": price,
        "delta": delta,
        "gamma": df * pdf / (F * sT),
        "theta": theta_yr / DAYS_PER_YEAR,
        "vega": df * F * pdf * math.sqrt(T) / 100.0,
    }


# ------------------------------------------------------------------ diagnostic theta (TM)
def _num(x) -> float | None:
    # from: TM market_metrics.py:58 (IBKR reports "no value" as DBL_MAX)
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v) or abs(v) >= DBL_MAX / 10:
        return None
    return v


# from: TM market_metrics.py:90
def bs_theta_per_day(spot, strike, years, sigma, right, rate: float = 0.04, div: float = 0.0) -> float | None:
    """Black-Scholes theta per calendar day, per share (negative = decay); None on bad inputs.

    Diagnostic only (heuristic label): IB's model theta stays the headline, especially for
    American options and contracts near settlement. TM's defaults: rate 4%, no dividend yield.
    """
    values = [_num(x) for x in (spot, strike, years, sigma, rate, div)]
    if any(x is None for x in values) or right not in ("C", "P"):
        return None
    spot, strike, years, sigma, rate, div = values
    if min(spot, strike, years, sigma) <= 0:
        return None
    vt = sigma * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate - div + 0.5 * sigma * sigma) * years) / vt
    d2 = d1 - vt
    dfq, dfr = math.exp(-div * years), math.exp(-rate * years)
    decay = -spot * dfq * norm_pdf(d1) * sigma / (2 * math.sqrt(years))
    if right == "C":
        annual = decay - rate * strike * dfr * norm_cdf(d2) + div * spot * dfq * norm_cdf(d1)
    else:
        annual = decay + rate * strike * dfr * norm_cdf(-d2) - div * spot * dfq * norm_cdf(-d1)
    return annual / DAYS_PER_YEAR


# ------------------------------------------------------------------ time to expiry (BUG-6)
def years_to_expiry(expiry: date, now: datetime, am_settled: bool = False, floor_days: float = 0.5) -> float:
    """Years (365-day) from `now` to the expiry moment, never below `floor_days`.

    BUG-6 fix: OD `desk/risk.py:699` did `max((expiry_midnight - datetime.now()).days, 0.5) / 365`
    with a naive local clock, so in Melbourne it was up to ~16 h off (and whole days were
    truncated). Here `now` must be timezone-aware and the expiry moment is 09:30 ET for
    AM-settled monthlies or the ET close (13:00 on early closes) otherwise, so the answer is the
    same whatever zone `now` is expressed in. OD's 0.5-day floor is kept.
    """
    if now.tzinfo is None:
        raise ValueError("naive datetime: pass a timezone-aware datetime")
    moment = nyse.expiry_datetime(expiry, am_settled=am_settled)
    days = (moment - now.astimezone(timezone.utc)).total_seconds() / 86400.0
    return max(days, floor_days) / DAYS_PER_YEAR


# from: OD desk/risk.py:697 (the IV-from-mid fallback), with the BUG-6 clock fix
def iv_from_mid(mid: float | None, spot: float | None, strike: float | None, expiry: date, right: str,
                now: datetime, am_settled: bool = False, r: float = 0.0, q: float = 0.0) -> float | None:
    """IV from a quote mid when TWS gave none. OD priced with r = q = 0; that stays the default."""
    if not mid or not spot or not strike:
        return None
    return implied_vol(mid, spot, strike, years_to_expiry(expiry, now, am_settled), r, q, right)


# ------------------------------------------------------------------ VIX term structure + skew model (FLY)
# from: FLY pricing.py:105
@dataclass
class VolTerm:
    """Spot VIX-family levels used to pin ATM vol at a given DTE."""

    vix: float
    vix9d: float | None = None
    vix3m: float | None = None
    vix6m: float | None = None

    def points(self) -> list[tuple[float, float]]:
        pts = []
        if self.vix9d and self.vix9d > 0:
            pts.append((9.0, self.vix9d / 100.0))
        if self.vix and self.vix > 0:
            pts.append((30.0, self.vix / 100.0))
        if self.vix3m and self.vix3m > 0:
            pts.append((93.0, self.vix3m / 100.0))
        if self.vix6m and self.vix6m > 0:
            pts.append((180.0, self.vix6m / 100.0))
        pts.sort()
        return pts


# from: FLY pricing.py:128
def atm_iv(dte: float, term: VolTerm) -> float:
    """ATM IV interpolated in total-variance space along the VIX term structure (18% if no points)."""
    pts = term.points()
    if not pts:
        return 0.18
    t = max(dte, 1.0)
    if t <= pts[0][0]:
        return pts[0][1]
    if t >= pts[-1][0]:
        return pts[-1][1]
    for (d1, v1), (d2, v2) in zip(pts, pts[1:]):
        if d1 <= t <= d2:
            w1, w2 = v1 * v1 * d1, v2 * v2 * d2
            w = w1 + (t - d1) / (d2 - d1) * (w2 - w1)
            return math.sqrt(max(w, 1e-8) / t)
    return pts[-1][1]


# from: FLY pricing.py:149
def skewed_iv(S: float, K: float, dte: float, r: float, q: float, term: VolTerm,
              put_skew: float = 0.35, call_skew: float = 0.10, smile: float = 0.50,
              wing_convexity: float = 0.15) -> float:
    """Sticky-moneyness SPX skew model (heuristic, not a calibrated surface).

    A 10% OTM put picks up about put_skew * 0.10 vol (0.35 -> +3.5 vol points).
    """
    T = _safe_t(dte)
    atm = atm_iv(dte, term)
    F = S * math.exp((r - q) * T) if T > 0 else S
    m = (K - F) / F if F else 0.0
    if m < 0:
        iv = atm + put_skew * (-m) + smile * m * m
        if m < -0.08:
            extra = -m - 0.08
            iv += wing_convexity * extra * extra
    else:
        iv = atm + call_skew * m + smile * m * m
    return float(min(max(iv, 0.05), 1.50))


# from: FLY pricing.py:180
def option_metrics(S: float, K: float, dte: float, right: str, term: VolTerm, r: float, q: float,
                   skew_params: dict | None = None, iv_override: float | None = None,
                   iv_shock: float = 0.0) -> dict:
    """Model price + Greeks for one option; iv_shock in vol points (+3.0). 'iv' is returned in vol points."""
    sk = skew_params or {}
    iv = iv_override if iv_override is not None else skewed_iv(
        S, K, dte, r, q, term,
        put_skew=sk.get("put_skew", 0.35),
        call_skew=sk.get("call_skew", 0.10),
        smile=sk.get("smile", 0.50),
        wing_convexity=sk.get("wing_convexity", 0.15),
    )
    iv = max(0.05, iv + iv_shock / 100.0)
    g = bs_greeks(S, K, _safe_t(dte), r, q, iv, right)
    g["iv"] = iv * 100.0
    g["strike"] = float(K)
    g["right"] = _right(right)
    g["dte"] = float(dte)
    g["mid"] = g["price"]
    return g


# from: FLY pricing.py:277
def strike_for_delta(S: float, dte: float, target_delta: float, sigma: float, r: float, q: float,
                     right: str, step: int = 5) -> float:
    """Strike whose BS delta is closest to target_delta; sigma > 2 is read as percent."""
    if sigma > 2.0:
        sigma = sigma / 100.0
    sigma = max(sigma, 0.05)
    T = _safe_t(dte)
    right = _right(right)
    lo, hi = S * 0.4, S * 1.8
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        d = bs_greeks(S, mid, T, r, q, sigma, right)["delta"]
        if right == "P":
            if d < target_delta:
                hi = mid
            else:
                lo = mid
        else:
            if d > target_delta:
                lo = mid
            else:
                hi = mid
    k = 0.5 * (lo + hi)
    if step and step > 0:
        k = round(k / step) * step
    return float(k)
