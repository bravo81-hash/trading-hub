"""Volatility helpers (E6): realised vol, ATR, IV rank / percentile, term-structure maths.

One copy for the whole app. Standard library only; inputs are any sequence of floats (lists,
tuples, numpy arrays, pandas Series values). Missing data comes back as None, never 0 or NaN
(AGENTS.md "missing is missing"; FLY returned NaN, OD/PV/TM None).

What the old apps used (no app used Parkinson or Garman-Klass, so they are not added):
- Close-to-close realised vol, sample sd (ddof=1), x sqrt(252): PV `options_math.py:83`
  (percent, last n returns), FLY `regime.py:30` (percent, window 10), OD `a14.py:161`
  (decimal), OD `analytics.py:145` (percent), OD `history.py:75` (rolling, decimal).
  Here: percent, like PV/FLY/OD analytics; divide by 100 for a decimal.
- ATR: FLY `regime.py:37` (Wilder smoothing, alpha = 1/period, as % of close).
- IV rank / percentile: TM `market_metrics.py:424`.
- Percentile rank, z-score, forward vol, total-variance and delta interpolation: OD `volmath.py`.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

TRADING_DAYS = 252


def _clean(xs: Iterable) -> list[float]:
    out = []
    for x in xs:
        try:
            v = float(x)
        except (TypeError, ValueError):
            continue
        if math.isfinite(v):
            out.append(v)
    return out


def _sd(xs: Sequence[float], ddof: int = 1) -> float:
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - ddof))


def log_returns(closes: Iterable) -> list[float]:
    """Log returns of the finite, positive closes, in order."""
    c = [x for x in _clean(closes) if x > 0]
    return [math.log(b / a) for a, b in zip(c, c[1:])]


# from: PV scanner/options_math.py:83 (hist_vol); same maths as FLY regime.py:30, OD a14.py:161, analytics.py:145
def realised_vol(closes: Iterable, n: int = 20, min_returns: int | None = None) -> float | None:
    """Annualised close-to-close realised vol over the last n returns, in percent.

    Needs n returns (PV, OD); pass min_returns to accept fewer, as FLY's regime readout did
    (`max(3, n // 2)`). Non-finite closes are dropped first (PV).
    """
    lr = log_returns(closes)[-n:]
    need = n if min_returns is None else min_returns
    if len(lr) < max(need, 2):
        return None
    return _sd(lr) * math.sqrt(TRADING_DAYS) * 100.0


# from: OD desk/history.py:75 (realized_vol, rolling)
def rolling_realised_vol(closes: Sequence, n: int = 20) -> list[float | None]:
    """Realised vol (percent) for each close using the n returns ending there; None until n returns exist.

    Unlike `realised_vol`, positions line up with the input, so missing closes give None windows.
    """
    vals: list[float | None] = []
    for x in closes:
        try:
            v = float(x)
        except (TypeError, ValueError):
            v = math.nan
        vals.append(v if math.isfinite(v) and v > 0 else None)
    rets: list[float | None] = [None] + [
        math.log(b / a) if a is not None and b is not None else None for a, b in zip(vals, vals[1:])
    ]
    out: list[float | None] = []
    for i in range(len(vals)):
        win = rets[max(0, i - n + 1): i + 1]
        if i < n or any(r is None for r in win):
            out.append(None)
        else:
            out.append(_sd(win) * math.sqrt(TRADING_DAYS) * 100.0)
    return out


def true_range(high: Sequence, low: Sequence, close: Sequence) -> list[float]:
    """True range per bar; the first bar is high - low (no previous close)."""
    out = []
    for i, (h, lo, c) in enumerate(zip(high, low, close)):
        if i == 0:
            out.append(float(h) - float(lo))
        else:
            pc = float(close[i - 1])
            out.append(max(float(h) - float(lo), abs(float(h) - pc), abs(float(lo) - pc)))
    return out


def _wilder(values: Sequence[float], period: int) -> float | None:
    # pandas ewm(alpha=1/period, adjust=False): seeded with the first value
    if not values:
        return None
    a = 1.0 / period
    s = values[0]
    for v in values[1:]:
        s = (1 - a) * s + a * v
    return s


# from: FLY regime.py:37 (atr_pct, absolute value before dividing by close)
def atr(high: Sequence | None, low: Sequence | None, close: Sequence, period: int = 14) -> float | None:
    """Average true range (Wilder smoothing). With no high/low, FLY's close-to-close fallback."""
    if not close:
        return None
    if high is None or low is None:
        tr = [abs(float(b) - float(a)) for a, b in zip(close, close[1:])]
    else:
        tr = true_range(high, low, close)
    tr = [x for x in tr if math.isfinite(x)]
    return _wilder(tr, period)


# from: FLY regime.py:37
def atr_pct(high: Sequence | None, low: Sequence | None, close: Sequence, period: int = 14) -> float | None:
    """ATR as a percent of the last close."""
    a = atr(high, low, close, period)
    if a is None or not close:
        return None
    last = float(close[-1])
    if not math.isfinite(a) or last <= 0:
        return None
    return a / last * 100.0


# from: TM market_metrics.py:424 (collect_iv_stats, the maths only)
def iv_stats(history: Iterable) -> dict | None:
    """IV rank and IV percentile of the last value in a (1-year daily) IV history.

    Invalid values (None, NaN, <= 0, IBKR's DBL_MAX) are dropped first. IV rank places today
    in the year's low-high range (None if flat); IV percentile is the share of days strictly
    below today, counting today in the sample (TM). Returns None with fewer than 2 values.
    """
    vals = [v for v in _clean(history) if 0 < v < 1e300]
    if len(vals) < 2:
        return None
    cur, lo, hi, prev = vals[-1], min(vals), max(vals), vals[-2]
    return {
        "iv": cur,
        "iv_rank": ((cur - lo) / (hi - lo) * 100) if hi > lo else None,
        "iv_percentile": sum(1 for v in vals if v < cur) / len(vals) * 100,
        "chg": cur - prev,
        "chg_pct": ((cur - prev) / prev * 100) if prev else None,
        "low": lo,
        "high": hi,
        "samples": len(vals),
    }


def iv_rank(history: Iterable) -> float | None:
    s = iv_stats(history)
    return s["iv_rank"] if s else None


def iv_percentile(history: Iterable) -> float | None:
    s = iv_stats(history)
    return s["iv_percentile"] if s else None


# from: OD desk/volmath.py:96 (same rule as FLY regime.py:59 true_percentile)
def percentile(series: Iterable, value: float | None) -> float | None:
    """Percent of observations at or below `value` (OD/FLY). TM's IV percentile counts strictly below."""
    xs = _clean(series)
    if not xs or value is None or not math.isfinite(value):
        return None
    return 100.0 * sum(1 for x in xs if x <= value) / len(xs)


# from: OD desk/volmath.py:87
def zscore(series: Iterable, value: float | None, min_n: int = 20) -> float | None:
    """(value - mean) / population sd; None below min_n observations or with zero spread."""
    xs = _clean(series)
    if len(xs) < min_n or value is None:
        return None
    sd = _sd(xs, ddof=0)
    return None if sd == 0 else (value - sum(xs) / len(xs)) / sd


# from: OD desk/volmath.py:48
def forward_vol(iv1: float | None, t1: float, iv2: float | None, t2: float) -> float | None:
    """Vol implied between two maturities: sqrt((iv2^2 t2 - iv1^2 t1) / (t2 - t1))."""
    if iv1 is None or iv2 is None or t2 <= t1:
        return None
    var = (iv2 * iv2 * t2 - iv1 * iv1 * t1) / (t2 - t1)
    return math.sqrt(var) if var > 0 else None


# from: OD desk/volmath.py:56 (same scheme as FLY pricing.atm_iv)
def interp_total_variance(points: Iterable[tuple[float, float | None]], t: float) -> float | None:
    """points [(t, iv)]: linear in total variance, flat-vol extrapolation."""
    pts = sorted((a, b) for a, b in points if a and a > 0 and b is not None)
    if not pts:
        return None
    if t <= pts[0][0]:
        return pts[0][1]
    if t >= pts[-1][0]:
        return pts[-1][1]
    for (t1, v1), (t2, v2) in zip(pts, pts[1:]):
        if t1 <= t <= t2:
            w1, w2 = v1 * v1 * t1, v2 * v2 * t2
            w = w1 + (w2 - w1) * (t - t1) / (t2 - t1)
            return math.sqrt(max(w, 1e-12) / t)
    return None


# from: OD desk/volmath.py:74
def interp_by_delta(quotes: Iterable[tuple[float | None, float | None]], target: float) -> float | None:
    """quotes [(delta, iv)] for one right: linear IV at the target delta; no extrapolation."""
    q = sorted((d, v) for d, v in quotes if d is not None and v is not None)
    if len(q) < 2 or not (q[0][0] <= target <= q[-1][0]):
        return None
    for (d1, v1), (d2, v2) in zip(q, q[1:]):
        if d1 <= target <= d2:
            return v1 if d2 == d1 else v1 + (v2 - v1) * (target - d1) / (d2 - d1)
    return None
