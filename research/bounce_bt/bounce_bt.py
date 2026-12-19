"""Independent re-check of the triple oversold bounce (docs/research/BOUNCE.md, 19 Dec 2026).

Uses the hub's own signal code (trading_hub.stocks.bounce) so research and hub cannot drift apart.

Data: daily OHLC CSVs (Date, Open, High, Low, Close) for SPY, QQQ, IWM and the vol indexes VIX, VXN, RVX in DATA
(default /tmp/bdata). The 19 Dec run used TradingView daily bars, 2000-2026 (not adjusted for dividends).

Run from backend/:  PYTHONPATH=. python ../research/bounce_bt/bounce_bt.py > ../research/bounce_bt/results.txt
(SLOPE=0 for the version without the rising 50-day filter: results_no_slope.txt)
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np
import pandas as pd

from trading_hub.core.pricing import bs_greeks, bs_price
from trading_hub.stocks import bounce as B

DATA = os.environ.get("DATA", "/tmp/bdata")
R, Q = 0.02, 0.013
COSTS = {"low": (0.005, 0.002), "mid": (0.01, 0.004), "high": (0.02, 0.01)}
COMM = 0.0065
# SLOPE=0 runs the rule without the rising 50-day filter (the research session's original version).
RULES = {"use_slope": os.environ.get("SLOPE", "1") != "0"}


def load(sym: str) -> pd.DataFrame:
    df = pd.read_csv(os.path.join(DATA, f"{sym}.csv"), parse_dates=["Date"], index_col="Date")
    return df[~df.index.duplicated()].sort_index()


def iv_at(atm: float, S: float, K: float, T: float, skew_up: float = 0.25, skew_dn: float = 0.08) -> float:
    """ATM IV with a simple skew: calls above spot cheaper per unit vol than puts below (z = log-moneyness in sd)."""
    z = math.log(S / K) / (atm * math.sqrt(max(T, 1e-6)))
    f = 1 + skew_up * z if z > 0 else 1 + skew_dn * z
    return atm * min(2.5, max(0.6, f))


def legs(S: float, atm: float, dte: int, short_delta: float = 0.25) -> tuple[float, float]:
    T = dte / 365
    k1 = float(round(S))
    best = None
    for k in np.arange(k1 + max(1, round(0.01 * S)), S * 1.25, 1.0):
        d = bs_greeks(S, k, T, R, Q, iv_at(atm, S, k, T), "C")["delta"]
        if best is None or abs(d - short_delta) < abs(best[1] - short_delta):
            best = (float(k), d)
        if d < short_delta - 0.05:
            break
    return k1, best[0]


def px(S, K, T, atm):
    return bs_price(S, K, T, R, Q, iv_at(atm, S, K, T), "C")


def spread_trades(sym: str, df: pd.DataFrame, vol: pd.Series, mode="strict", dte=30, cost="mid", ivm=0.9,
                  delay=0, structure="cds") -> list[dict]:
    ind = B.indicators(df, RULES)
    ent = B.entries(ind, mode, RULES)
    trades, _ = B.walk(ind, ent, RULES)
    a, b = COSTS[cost]
    out = []
    o = df["Open"].to_numpy()
    for t in trades:
        if t["why"] == "open":
            continue
        i, j = t["entry_i"] + delay, t["exit_i"]
        if delay and j <= i:
            j = i + 1
        if j >= len(df):
            continue
        S0 = float(o[i]) if delay else t["entry_close"]
        S1 = float(df["Close"].iat[j])
        v0, v1 = vol.asof(df.index[i]), vol.asof(df.index[j])
        if pd.isna(v0) or pd.isna(v1):
            continue
        atm0, atm1 = ivm * v0 / 100, ivm * v1 / 100
        cal = (df.index[j] - df.index[i]).days
        T0, T1 = dte / 365, max(dte - cal, 0) / 365
        if structure == "cds":
            k1, k2 = legs(S0, atm0, dte)
            ks = [(k1, 1), (k2, -1)]
        else:  # long ATM call
            ks = [(float(round(S0)), 1)]
        open_v = sum(q * px(S0, k, T0, atm0) for k, q in ks)
        close_v = sum(q * px(S1, k, T1, atm1) for k, q in ks)
        fee0 = sum(a + b * px(S0, k, T0, atm0) + COMM for k, _ in ks)
        fee1 = sum(a + b * px(S1, k, T1, atm1) + COMM for k, _ in ks)
        debit = open_v + fee0
        ret = (close_v - fee1 - debit) / debit
        out.append({"sym": sym, "entry": df.index[i], "exit": df.index[j], "days": t["days"], "why": t["why"],
                    "und": S1 / S0 - 1, "ret": ret})
    return out


def stats(rets) -> str:
    r = np.asarray(rets, float)
    if not len(r):
        return "n=0"
    pf = r[r > 0].sum() / -r[r < 0].sum() if (r < 0).any() else float("inf")
    return f"n={len(r):4d}  win {100 * (r > 0).mean():5.1f}%  avg {100 * r.mean():+6.2f}%  median {100 * np.median(r):+6.2f}%  PF {pf:5.2f}"


def equity(trades: list[dict], f: float, share: bool = False) -> tuple[float, float, float]:
    """Compounding: each trade risks f x equity at entry (the debit). share=True: ETFs entering within 2 sessions of
    each other split one trade's risk (the hub's cluster rule). Returns CAGR, max drawdown, years."""
    n_with = {k: sum(abs((u["entry"] - t["entry"]).days) <= 3 for u in trades) if share else 1
              for k, t in enumerate(trades)}
    ev = sorted([(t["entry"], 0, k) for k, t in enumerate(trades)] + [(t["exit"], 1, k) for k, t in enumerate(trades)],
                key=lambda x: (x[0], -x[1]))
    eq, alloc, peak, dd = 1.0, {}, 1.0, 0.0
    for _, kind, k in ev:
        if kind == 0:
            alloc[k] = f * eq / n_with[k]
            eq -= alloc[k]
        else:
            eq += alloc.pop(k) * (1 + trades[k]["ret"])
            peak = max(peak, eq)
            dd = min(dd, eq / peak - 1)
    yrs = (trades[-1]["exit"] - trades[0]["entry"]).days / 365.25
    return eq ** (1 / yrs) - 1, dd, yrs


def main():
    px_ = {s: load(s) for s in B.TICKERS}
    vols = {s: load(B.VOL_INDEX[s])["Close"] for s in B.TICKERS}
    p = print

    p(f"rising 50-day filter: {'on' if RULES['use_slope'] else 'off'}\n")
    p("== 1. The ETF move alone (close to close, strict rule) ==")
    und = []
    for s, df in px_.items():
        ind = B.indicators(df, RULES)
        tr, _ = B.walk(ind, B.entries(ind, "strict", RULES), RULES)
        rr = [t["exit_close"] / t["entry_close"] - 1 for t in tr if t["why"] != "open"]
        und += [(t["entry"], t["exit_close"] / t["entry_close"] - 1) for t in tr if t["why"] != "open"]
        p(f"{s}: {stats(rr)}  avg days {np.mean([t['days'] for t in tr if t['why'] != 'open']):.1f}")
    allr = [r for _, r in und]
    p(f"all: {stats(allr)}")
    p(f"2000-12: {stats([r for d, r in und if d.year <= 2012])}   2013-26: {stats([r for d, r in und if d.year >= 2013])}")
    # baseline: every uptrend day, held 4 sessions
    base = []
    for s, df in px_.items():
        ind = B.indicators(df)
        c = ind["close"]
        fwd = c.shift(-4) / c - 1
        base += list(fwd[ind["uptrend"]].dropna())
    p(f"baseline (any uptrend day, 4-day hold): avg {100 * np.mean(base):+.2f}%  win {100 * np.mean(np.array(base) > 0):.1f}%")

    p("\n== 2. Call debit spread, 30 DTE, mid costs, IV = 0.9 x vol index ==")
    tr = []
    for s in B.TICKERS:
        t = spread_trades(s, px_[s], vols[s])
        p(f"{s}: {stats([x['ret'] for x in t])}")
        tr += t
    tr.sort(key=lambda x: x["entry"])
    p(f"all: {stats([x['ret'] for x in tr])}")
    p(f"first half (to 2013): {stats([x['ret'] for x in tr if x['entry'].year <= 2013])}")
    p(f"second half (2014+):  {stats([x['ret'] for x in tr if x['entry'].year >= 2014])}")
    p(f"last 5 years (2022+): {stats([x['ret'] for x in tr if x['entry'].year >= 2022])}")
    p("per year (avg % on debit, trades): " + ", ".join(
        f"{y}: {100 * np.mean([x['ret'] for x in tr if x['entry'].year == y]):+.0f} ({sum(x['entry'].year == y for x in tr)})"
        for y in sorted({x["entry"].year for x in tr})))
    worst = sorted(tr, key=lambda x: x["ret"])[:5]
    p("worst 5: " + "; ".join(f"{w['sym']} {w['entry'].date()} {100 * w['ret']:+.0f}%" for w in worst))
    yrs = (tr[-1]["exit"] - tr[0]["entry"]).days / 365.25
    p(f"trades a year {len(tr) / yrs:.1f}; days in a trade a year {sum(x['days'] for x in tr) / yrs:.0f} (summed over ETFs)")
    for f in (0.02, 0.03, 0.05, 0.10):
        cg, dd, _ = equity(tr, f)
        cs, ds, _ = equity(tr, f, share=True)
        p(f"risk {100 * f:.0f}% of equity per trade: CAGR {100 * cg:+.1f}%  max drawdown {100 * dd:.1f}%   "
          f"| clusters share one trade's risk: CAGR {100 * cs:+.1f}%  max drawdown {100 * ds:.1f}%")
    spy = px_["SPY"]["Close"]
    a, z = spy.asof(tr[0]["entry"]), spy.iloc[-1]
    p(f"for scale: SPY price-only buy-and-hold over the same span {100 * ((z / a) ** (1 / yrs) - 1):+.1f}% a year "
      f"(plus ~1.5% dividends), drawdowns to -55%")

    p("\n== 3. Robustness ==")
    def run(**kw):
        out = []
        for s in B.TICKERS:
            out += spread_trades(s, px_[s], vols[s], **kw)
        return stats([x["ret"] for x in out])
    for c in ("low", "high"):
        p(f"costs {c}: {run(cost=c)}")
    for m in (0.8, 1.0, 1.1):
        p(f"IV = {m} x index: {run(ivm=m)}")
    for d in (14, 21, 45, 60):
        p(f"{d} DTE: {run(dte=d)}")
    p(f"enter next day's open (missed the last hour): {run(delay=1)}")
    p(f"loose entry (Gemini): {run(mode='loose')}")
    p(f"long ATM call instead of the spread: {run(structure='call')}")


if __name__ == "__main__":
    sys.exit(main())
