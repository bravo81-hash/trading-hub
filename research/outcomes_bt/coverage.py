"""Is a past move, sized by today's VIX over the VIX of that day, a fair picture of what comes next? (docs/research/LIKELY_RESULTS.md)

Walks forward through the S&P: at each day the "1 in 20" line is drawn from the days before it only, then the real move is held against it.
A fair line is passed on 5% of the days, calm or wild.
Run: python coverage.py spx.json vix.json     (Yahoo chart files, daily, period from 1990: ^GSPC and ^VIX)
"""
import datetime as dt
import json
import sys

import numpy as np

START = 1500          # sessions of history before the first test


def read(path):
    r = json.load(open(path))["chart"]["result"][0]
    days = [dt.datetime.fromtimestamp(t + 3600, dt.UTC).date().isoformat() for t in r["timestamp"]]
    return {d: c for d, c in zip(days, r["indicators"]["quote"][0]["close"], strict=True) if c}


spx, vix = read(sys.argv[1]), read(sys.argv[2])
dates = sorted(set(spx) & set(vix))
S, V = np.array([spx[d] for d in dates]), np.array([vix[d] for d in dates])
print(f"{len(dates)} days, {dates[0]} to {dates[-1]}, tested from {dates[START]}")
for h, name in ((1, "day"), (5, "week"), (21, "month")):
    move, v0 = S[h:] / S[:-h] - 1, V[:-h]
    for how in ("as it was", "sized"):
        rows = []
        for t in range(START, len(move), 1 if h == 1 else 3):
            x = move[: t - h + 1]
            if how == "sized":
                x = x * v0[t] / v0[: t - h + 1]
            line = np.quantile(x, 0.05)
            rows.append((move[t] < line, move[t], x[x <= line].mean(), v0[t]))
        a = np.array(rows, float)
        hit, (lo, hi) = a[:, 0] == 1, np.quantile(a[:, 3], [1 / 3, 2 / 3])
        part = lambda m, a=a: f"{100 * a[m, 0].mean():5.1f}%"  # noqa: E731
        print(f"{name:6}{how:10} passed: all {part(slice(None))}  calm {part(a[:, 3] <= lo)}  middle {part((a[:, 3] > lo) & (a[:, 3] <= hi))}  wild {part(a[:, 3] > hi)}"
              f"   real loss past the line / predicted {a[hit, 1].mean() / a[hit, 2].mean():.2f}")
