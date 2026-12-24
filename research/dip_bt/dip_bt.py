"""The index dips of docs/research/DIPS.md, replayed with the hub's own code (trading_hub.stocks.dips), 25 Dec 2026.

Data: daily OHLC CSVs (Date, Open, High, Low, Close; adjusted for dividends and splits) for SPY, QQQ, IWM in DATA.
Fills at the open after each signal, 0.05% each way. The account test marks open trades at each close and leaves the rest
in cash that earns nothing, so its yearly figure is what the dips add on top of cash.

Run from backend/:  DATA=/tmp/bdata PYTHONPATH=. python ../research/dip_bt/dip_bt.py > ../research/dip_bt/results.txt
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

from trading_hub.stocks import bounce as B
from trading_hub.stocks import dips as D

DATA = os.environ.get("DATA", "/tmp/bdata")


def load(sym: str) -> pd.DataFrame:
    df = pd.read_csv(os.path.join(DATA, f"{sym}.csv"), parse_dates=["Date"], index_col="Date")
    return df[~df.index.duplicated() & df["Close"].notna()].sort_index()


def line(name: str, r: pd.Series) -> str:
    if not len(r):
        return f"{name:<26} no trades"
    win, loss = r[r > 0], r[r <= 0]
    pf = win.sum() / -loss.sum() if len(loss) and loss.sum() else float("nan")
    return f"{name:<26} n {len(r):>4}  won {100 * (r > 0).mean():>3.0f}%  avg {100 * r.mean():+.2f}%  PF {pf:.2f}  avg win {100 * win.mean():+.2f}%  avg loss {100 * loss.mean():+.2f}%  worst {100 * r.min():+.1f}%"


def account(bars: dict, trades: dict, base: float, strict: float) -> pd.Series:
    """Account value per day. Each ETF gets `base` of the account at its buy, `strict` in all once the strict bounce fires."""
    days = sorted(set().union(*[set(df.index) for df in bars.values()]))
    cash, held, path = 1.0, {s: 0.0 for s in bars}, []
    buys, sells = {}, {}
    for s, ts in trades.items():
        for t in ts:
            if t["buy"] is None:
                continue
            buys.setdefault(t["buy_day"], []).append((s, strict if t["strict_i"] == t["entry_i"] else base))
            if t["add"] and strict > base:
                buys.setdefault(t["add_day"], []).append((s, strict - base))
            if t["sell"]:
                sells.setdefault(t["sell_day"], []).append(s)
    opens, closes = {s: df["Open"].to_dict() for s, df in bars.items()}, {s: df["Close"].to_dict() for s, df in bars.items()}
    value = 1.0
    for d in days:
        for s in sells.get(d, []):
            cash += held[s] * opens[s][d] * (1 - D.COST)
            held[s] = 0.0
        for s, w in buys.get(d, []):
            n = w * value / opens[s][d]
            cash -= n * opens[s][d] * (1 + D.COST)
            held[s] += n
        value = cash + sum(held[s] * closes[s].get(d, 0) for s in bars if held[s])
        path.append(value)
    return pd.Series(path, index=days)


def main() -> None:
    bars = {s: load(s) for s in B.TICKERS}
    trades = {s: D.signals(df)[1] for s, df in bars.items()}
    rows = pd.DataFrame([{"sym": s, "day": t["buy_day"], "sell": t["sell_day"], "ret": t["ret"], "days": t["days"],
                          "first": t["sell"] * (1 - D.COST) / (t["buy"] * (1 + D.COST)) - 1}
                         for s, ts in trades.items() for t in ts if t["ret"] is not None]).sort_values("day")
    print("Bars:", ", ".join(f"{s} {df.index[0].date()} to {df.index[-1].date()}" for s, df in bars.items()))
    y = rows["day"].dt.year
    new = rows[y >= 2018]
    eras = {"all": y > 0, "to 2008": y <= 2008, "2009-2017": (y >= 2009) & (y <= 2017), "since 2018": y >= 2018}
    for col, what in (("first", "The first buy on its own (one unit in at the signal, out at the sale)"),
                      ("ret", "All the money in the trade (the strict signal's second half bought lower)")):
        print(f"\n{what}")
        for name, m in eras.items():
            print(line(name, rows[col][m]))
        for s in B.TICKERS:
            print(line(f"since 2018, {s}", new[col][new["sym"] == s]))
    print("\nThe added half and the calendar")
    legs = pd.Series({(s, t["strict_i"]): t["sell"] / (t["add"] or t["buy"]) * (1 - 2 * D.COST) - 1 for s, ts in trades.items() for t in ts
                      if t["strict_i"] is not None and t["ret"] is not None and t["buy_day"].year >= 2018}, dtype=float)
    print(line("since 2018, the added half", legs))
    streak = best = 0
    for r in new.sort_values("sell")["first"]:
        streak = streak + 1 if r <= 0 else 0
        best = max(best, streak)
    n_days = np.diff(np.sort(new["day"].unique())).astype("timedelta64[D]").astype(int)
    print(f"since 2018: longest losing run {best}, longest wait between buys {n_days.max()} days, {len(new) / 8.92:.0f} trades a year")
    for base, strict in ((0.10, 0.20), (0.20, 0.20), (0.20, 0.40)):
        eq = account(bars, trades, base, strict)
        for a in (2008, 2018):
            e = eq[eq.index >= eq.index[eq.index.year < a][-1]]        # from the last value of the year before
            yrs = (e.index[-1] - e.index[0]).days / 365.25
            per = e.groupby(e.index.year).last().pct_change().dropna()
            print(f"account {base:.0%}/{strict:.0%} since {a}: {100 * ((e.iloc[-1] / e.iloc[0]) ** (1 / yrs) - 1):+.1f}% a year over cash, "
                  f"worst fall {100 * (e / e.cummax() - 1).min():.1f}%, years up {(per > 0).sum()} of {len(per)}, worst year {100 * per.min():+.1f}% ({per.idxmin()})")


if __name__ == "__main__":
    main()
