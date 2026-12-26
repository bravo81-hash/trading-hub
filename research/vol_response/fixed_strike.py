"""How far an option's volatility moves when the index does, from the hub's own recorded quotes (27 Dec 2026).

The same option (expiry, strike, right) is read on two recorded days next to each other. Its change in volatility, scaled to 30 days with the
hub's own rule (model.reach), is set against the change of that expiry's own forward price. Slopes go through zero; the range is a
bootstrap over days, because the options of one day move together.

Run from backend/ on a copy of the database, after the hub has started once (it repairs BUG-137's volatilities):
  PYTHONPATH=. python ../research/vol_response/fixed_strike.py COPY.db > ../research/vol_response/results.txt
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date

import numpy as np
import pandas as pd

from trading_hub.risk.model import reach


def slope(g: pd.DataFrame) -> float:
    return float((g.move * g.points).sum() / (g.move ** 2).sum())


def pairs(con: sqlite3.Connection, sym: str) -> pd.DataFrame:
    snaps = con.execute("SELECT id, date, ts FROM snaps WHERE symbol=? AND id IN (SELECT MAX(id) FROM snaps GROUP BY symbol, date) ORDER BY date", (sym,)).fetchall()
    snaps = [s for s in snaps if s[1] not in ("2026-11-27", "2026-12-24")]      # taken hours after an early close
    read = lambda i: pd.read_sql("SELECT expiry, dte, strike, right, iv, fwd FROM quotes WHERE snap_id=? AND iv>0 AND right='P'", con, params=(i,))  # noqa: E731
    out, before = [], None
    for sid, day, _ts in snaps:
        q = read(sid)
        if before and (date.fromisoformat(day) - before[1]).days <= 4:
            m = before[0].merge(q, on=["expiry", "strike", "right"], suffixes=("0", "1"))
            m = m[(m.dte1 >= 5) & (m.strike / m.fwd0 - 1).between(-.12, .01)]
            out.append(pd.DataFrame({"day": day, "dte": m.dte1, "move": 100 * (m.fwd1 / m.fwd0 - 1), "points": 100 * (m.iv1 - m.iv0) / [reach(d * 86400) for d in m.dte1]}))
        before = (q, date.fromisoformat(day))
    return pd.concat(out)


def main(path: str) -> None:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    n = con.execute("SELECT COUNT(DISTINCT date), MIN(date), MAX(date) FROM snaps").fetchone()
    print(f"{n[0]} recorded days, {n[1]} to {n[2]}. Points of 30-day volatility per 1% the index moves, puts 12% below to 1% above.\n")
    for sym in ("SPX", "RUT"):
        r = pairs(con, sym)
        for lo, hi in ((5, 20), (20, 75), (5, 75), (75, 200)):
            g = r[r.dte.between(lo, hi)].groupby("day")[["move", "points"]].mean()
            boot = [slope(g.sample(len(g), replace=True, random_state=i)) for i in range(400)]
            big = g.reindex(g.move.abs().sort_values().index)
            print(f"{sym} {lo:>2}-{hi:<3} days  {len(g)} days  {slope(g):+.2f}  90% range {np.quantile(boot, .05):+.2f} to {np.quantile(boot, .95):+.2f}"
                  f"  falls {slope(g[g.move < 0]):+.2f}  rises {slope(g[g.move > 0]):+.2f}  without the two largest {slope(big.iloc[:-2]):+.2f}  worst day {g.move.min():.1f}%")


if __name__ == "__main__":
    main(sys.argv[1])
