"""Pine-equivalent maths on plain lists with None gaps (port of OD web/market.html's JS helpers).

Kept list-based (not pandas) so each function matches the page line for line.
"""
from __future__ import annotations

import math


def ok(v) -> bool:
    return v is not None and isinstance(v, (int, float)) and math.isfinite(v)


# from: OD web/market.html:324
def sma(a, n):
    o = [None] * len(a)
    for i in range(n - 1, len(a)):
        w = a[i - n + 1:i + 1]
        if all(x is not None for x in w):
            o[i] = sum(w) / n
    return o


# from: OD web/market.html:325 (population stdev, like Pine ta.stdev)
def stdev(a, n):
    m = sma(a, n)
    return [None if m[i] is None else math.sqrt(sum((a[k] - m[i]) ** 2 for k in range(i - n + 1, i + 1)) / n) for i in range(len(a))]


# from: OD web/market.html:326
def ema_like(a, n, alpha):
    o, prev, run, s = [None] * len(a), None, 0, 0.0
    for i, x in enumerate(a):
        if prev is None:
            if x is None:
                run, s = 0, 0.0
                continue
            run += 1
            s += x
            if run > n:
                s -= a[i - n]
            if run >= n:
                prev = s / n
                o[i] = prev
        elif x is not None:
            prev = alpha * x + (1 - alpha) * prev
            o[i] = prev
    return o


def ema(a, n):  # from: OD web/market.html:330
    return ema_like(a, n, 2 / (n + 1))


def rma(a, n):  # from: OD web/market.html:331
    return ema_like(a, n, 1 / n)


# from: OD web/market.html:333
def wma(a, n):
    o, den = [None] * len(a), n * (n + 1) / 2
    for i in range(n - 1, len(a)):
        w = a[i - n + 1:i + 1]
        if all(x is not None for x in w):
            o[i] = sum(x * (k + 1) for k, x in enumerate(w)) / den
    return o


# from: OD web/market.html:334
def hma(a, n):
    h, f = wma(a, n // 2), wma(a, n)
    return wma([None if x is None or f[i] is None else 2 * x - f[i] for i, x in enumerate(h)], int(math.floor(math.sqrt(n))))


def change(a):  # from: OD web/market.html:335
    return [None if i == 0 or x is None or a[i - 1] is None else x - a[i - 1] for i, x in enumerate(a)]


def true_range(h, lo, c):  # from: OD web/market.html:336
    return [h[0] - lo[0] if i == 0 else max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1])) for i in range(len(c))]


# from: OD web/market.html:337
def rsi(a, n):
    ch = change(a)
    up = rma([None if x is None else max(x, 0) for x in ch], n)
    dn = rma([None if x is None else max(-x, 0) for x in ch], n)
    return [None if u is None or dn[i] is None else 100 if dn[i] == 0 else 0 if u == 0 else 100 - 100 / (1 + u / dn[i])
            for i, u in enumerate(up)]


# from: OD web/market.html:340
def zs(a, n):
    m, sd = sma(a, n), stdev(a, n)
    return [None if m[i] is None or not sd[i] else (x - m[i]) / sd[i] for i, x in enumerate(a)]


# from: OD web/market.html:341
def ret(c, i, k):
    return None if i - k < 0 or not c[i - k] else (c[i] / c[i - k] - 1) * 100


def last(a):
    return a[-1] if a else None
