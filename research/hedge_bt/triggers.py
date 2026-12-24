"""When does shorting the S&P against a long book help? Each rule is on or off at a day's close; the hedge is a full short of SPX
held from that close (or the next one, --late) until the rule goes off. Prices from Yahoo's chart files: triggers.py DIR
where DIR holds GSPC.json, VIX.json and VIX3M.json. No dividends, 2 basis points a switch, no interest on the futures.
--early runs the price rules on 1950 to 1989 instead, years that played no part in choosing one (GSPC.json must start in 1950)."""
import json
import sys
from pathlib import Path

import pandas as pd

D, LATE, EARLY = Path(sys.argv[1]), "--late" in sys.argv, "--early" in sys.argv


def load(name):
    r = json.loads((D / f"{name}.json").read_text())["chart"]["result"][0]
    s = pd.Series(r["indicators"]["quote"][0]["close"], index=pd.to_datetime(r["timestamp"], unit="s").normalize())
    return s[~s.index.duplicated(keep="last")].dropna()


def latch(on, off):
    """On when `on`, stays until `off`."""
    out, cur = [], False
    for a, b in zip(on, off):
        cur = True if a else False if b else cur
        out.append(cur)
    return pd.Series(out, index=on.index)


spx, vix, v3 = load("GSPC"), load("VIX"), load("VIX3M")
if EARLY:
    spx = spx[:"1989-12-31"]
sma = {n: spx.rolling(n).mean() for n in (20, 50, 200)}
high = spx.rolling(252).max()
term = (vix / v3).reindex(spx.index)
RULES = {
    "under the 200-day average": (spx < sma[200], 200),
    "under it by 1%, back over by 1%": (latch(spx < .99 * sma[200], spx > 1.01 * sma[200]), 200),
    "under the 50-day average": (spx < sma[50], 50),
    "50-day under the 200-day": (sma[50] < sma[200], 200),
    "5% off the year's high": (spx < .95 * high, 252),
    "VIX over VIX3M": (term > 1, None),
    "VIX over VIX3M and under the 200-day": ((term > 1) & (spx < sma[200]), None),
    "VIX over VIX3M or under the 200-day": ((term > 1) | (spx < sma[200]), None),
    "always short a quarter": (spx > 0, None),
    "VIX over 25": ((vix.reindex(spx.index) > 25), None),
}


def dd(r):
    c = (1 + r).cumprod()
    return 100 * (c / c.cummax() - 1).min()


print(f"{'rule':40}{'from':>6}{'on %':>6}{'times':>7}{'SPX %/yr on':>12}{'hedge %/yr':>11}{'fall, bare':>11}{'hedged':>8}{'20d after':>10}{'any 20d':>9}")
for start in ("1950-10-20",) if EARLY else ("1990-01-02", "2007-01-03"):
    for name, (on, _) in RULES.items():
        if "VIX3M" in name and start < "2007" or EARLY and "VIX" in name:
            continue
        on = on.fillna(False).astype(bool)[start:]
        r = spx.pct_change()[start:].fillna(0)
        share = .25 if name.startswith("always") else 1.0
        pos = on.shift(2 if LATE else 1, fill_value=False).astype(float) * share
        sw = pos.diff().abs().fillna(0)
        hedge = -pos * r - sw * .0002
        yrs = len(r) / 252
        fwd = (spx.shift(-20) / spx - 1)[start:]
        fresh = on & ~on.shift(1, fill_value=False)
        print(f"{name:40}{start[:4]:>6}{100 * on.mean():6.0f}{int(fresh.sum()):7d}{252 * 100 * r[pos > 0].mean():12.1f}{100 * hedge.sum() / yrs:11.2f}{dd(r):11.1f}{dd(r + hedge):8.1f}{100 * fwd[fresh].mean():10.2f}{100 * fwd.mean():9.2f}")
