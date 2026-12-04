"""Shared helpers: overlap-aware statistics and the discovery / test split."""
from __future__ import annotations

import numpy as np

SPLIT = "2018-01-01"  # discovery: entries before this date; test: on or after (never used to choose anything)
RNG = np.random.default_rng(7)


def stats(ret, days=None):
    r = np.asarray(ret, float)
    if len(r) == 0:
        return {"n": 0}
    out = {"n": int(len(r)), "avg": float(r.mean()), "win": float((r > 0).mean()), "p5": float(np.percentile(r, 5)),
           "worst": float(r.min()), "cvar10": float(np.sort(r)[: max(1, len(r) // 10)].mean())}
    if days is not None:
        d = np.asarray(days, float)
        out["per_day"] = float(r.sum() / d.sum())
        out["days"] = float(d.mean())
    return out


def block_ci(ret, dates, block_days=91, n=2000, f=np.mean):
    """95% interval for f(ret) by resampling whole calendar quarters (entries 45 days apart overlap, so trades
    in one quarter are not independent). dates: iso strings."""
    r = np.asarray(ret, float)
    keys = np.array([d[:4] + str((int(d[5:7]) - 1) // 3) for d in dates])
    blocks = [r[keys == k] for k in np.unique(keys)]
    vals = []
    for _ in range(n):
        pick = RNG.integers(0, len(blocks), len(blocks))
        vals.append(f(np.concatenate([blocks[i] for i in pick])))
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def split(dates):
    d = np.asarray(dates)
    return d < SPLIT, d >= SPLIT


def fmt(s):
    if not s or not s.get("n"):
        return "n=0"
    t = f"n={s['n']:4d} avg {s['avg']:+6.2f}% win {100*s['win']:3.0f}% p5 {s['p5']:+6.1f} worst {s['worst']:+6.1f} cvar10 {s['cvar10']:+6.1f}"
    if "per_day" in s:
        t += f" /day {s['per_day']:+.3f}% held {s['days']:.0f}d"
    return t


def diff_ci(r, skip, dates, n=1000):
    keys = np.array([d[:4] + str((int(d[5:7]) - 1) // 3) for d in dates])
    uk = np.unique(keys)
    idx = [np.flatnonzero(keys == k) for k in uk]
    out = []
    for _ in range(n):
        sel = np.concatenate([idx[j] for j in RNG.integers(0, len(uk), len(uk))])
        a, b = r[sel][skip[sel]], r[sel][~skip[sel]]
        if len(a) and len(b):
            out.append(a.mean() - b.mean())
    return np.percentile(out, 5), np.percentile(out, 95)
