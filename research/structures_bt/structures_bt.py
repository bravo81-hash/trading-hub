"""Which stock option structures make money after costs? Replay of every shape the hub had (and some it had not).

Every fifth day, on each name, the hub's own chart classifier (`trading_hub.stocks.options_screen.classify`) sets the
state and the support line; every structure is then opened at the next day's open and followed on daily closes to its own
exit. Findings: docs/research/STOCK_STRUCTURES.md. Research only: nothing in the hub imports this file.

The hub has no stock option history, so option prices are a MODEL: Black-Scholes on a volatility built from trailing
realised vol (25% 20-day, 50% 60-day, 25% 250-day, times IV_MULT) with an equity skew. Costs are charged per leg per side.

    PYTHONPATH=../../backend python structures_bt.py DATA_DIR [WORKERS] > results.txt

DATA_DIR holds one parquet of adjusted daily bars per ticker (Open, High, Low, Close, Volume). Not committed.
"""
from __future__ import annotations

import os
import sys
import warnings
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import ndtr, ndtri

warnings.filterwarnings("ignore")
RATE, IV_MULT, N_NAMES, EVERY = 0.03, 1.05, 78, 5
COST_PCT = 0.015          # full cost: 1.5% of each leg's mid, per side (half cost = 0.75%), plus commission
COMMISSION = 0.00005      # of the stock price, per leg per side


# ------------------------------------------------------------------ option model
def skewed_vol(S, K, T, atm):
    """A 25-delta put trades about 8% above the at-the-money vol, a 25-delta call about 4% below."""
    z = np.log(K / S) / (atm * np.sqrt(np.maximum(T, 5 / 365)))
    return atm * np.where(z < 0, 1 + 0.12 * np.minimum(-z, 2.5), 1 - 0.06 * np.minimum(z, 1.5))


def price(S, K, T, atm, right):
    T = np.maximum(T, 1e-6)
    v = skewed_vol(S, K, T, atm)
    sq = v * np.sqrt(T)
    d1 = (np.log(S / K) + (RATE + v * v / 2) * T) / sq
    df = np.exp(-RATE * T)
    call = S * ndtr(d1) - K * df * ndtr(d1 - sq)
    return call if right == "C" else call - S + K * df


def strike_at(S, T, atm, call_delta):
    K = S
    for _ in range(6):
        v = skewed_vol(S, K, T, atm)
        K = S * np.exp(-ndtri(call_delta) * v * np.sqrt(T) + (RATE + v * v / 2) * T)
    return K


def put_delta(S, K, T, atm):
    v = skewed_vol(S, K, T, atm)
    return 1 - ndtr((np.log(S / K) + (RATE + v * v / 2) * T) / (v * np.sqrt(T)))


# ------------------------------------------------------------------ the structures
KEYS = ("shares", "long_call", "itm_call", "zebra", "zebra_35d", "bull_call", "diagonal", "itm_diag", "collar",
        "put_spread_wide", "put_spread_wide_no_stop", "put_spread_25_5", "csp", "csp_no_stop",
        "put_spread_narrow", "asym_ir", "jade", "iron_condor", "big_lizard", "double_calendar", "bear_ir", "bear_zebra", "back_ratio")


def build(key: str, S: float, atm: float, support: float | None):
    """(legs [(qty, right, strike, dte)], shares, exits) or None when the hub's shape doesn't fit.

    exits: out = days left when it is closed; support = close under the chart's support; below / above = a strike; tp_max,
    tp_credit, tp_debit = target as a share of the max profit / credit / debit; sl_credit, sl_debit = loss limit;
    cash = the capital the return is measured on when it isn't the max loss."""
    def k(cd, d): return float(strike_at(S, d / 365, atm, cd))
    def p(K, d, r): return float(price(S, K, d / 365, atm, r))
    def put_at_support(d):          # the old rule: short put at support, 10 to 35 delta
        K = min(support if support and support < S else 0.96 * S, k(.65, d))
        return K if put_delta(S, K, d / 365, atm) >= 0.10 else None
    up = {"out": 21, "support": True}
    if key == "shares": return [], 1, {"hold": 54, "support": True}
    if key == "long_call": return [(1, "C", k(.60, 75), 75)], 0, up
    if key == "itm_call": return [(1, "C", k(.80, 75), 75)], 0, up
    if key == "zebra": return [(2, "C", k(.70, 75), 75), (-1, "C", k(.50, 75), 75)], 0, up
    if key == "zebra_35d": return [(2, "C", k(.70, 35), 35), (-1, "C", k(.50, 35), 35)], 0, {**up, "out": 10}
    if key == "bull_call": return [(1, "C", k(.50, 75), 75), (-1, "C", k(.275, 75), 75)], 0, {**up, "tp_max": .60}
    if key == "diagonal": return [(1, "C", k(.70, 130), 130), (-1, "C", k(.30, 35), 35)], 0, {"out": 98, "support": True, "sl_debit": .37}
    if key == "itm_diag": return [(1, "C", k(.80, 400), 400), (-1, "C", k(.67, 17), 17)], 0, {"out": 388, "support": True}   # one cycle
    if key == "collar": return [(1, "P", k(.70, 180), 180), (-1, "C", k(.25, 180), 180)], 1, {"out": 150}
    if key.startswith("put_spread_wide") or key == "put_spread_25_5":
        K = k(.75 if key == "put_spread_25_5" else .80, 35)
        x = {"tp_credit": .5, "out": 7}
        return [(-1, "P", K, 35), (1, "P", k(.95, 35), 35)], 0, {**x, "below": K} if key == "put_spread_wide" else x
    if key == "csp": K = k(.80, 30); return [(-1, "P", K, 30)], 0, {"tp_credit": .5, "out": 5, "below": K, "cash": K}
    if key == "csp_no_stop": K = k(.80, 35); return [(-1, "P", K, 35)], 0, {"tp_credit": .5, "out": 7, "cash": K}
    if key == "put_spread_narrow":  # the hub's old card: credit nearest 30% of the width, at least 20%
        K = put_at_support(35)
        if K is None: return None
        cr = {w: (p(K, 35, "P") - p(K - w * S, 35, "P")) / (w * S) for w in np.arange(.01, .081, .005)}
        w = min(cr, key=lambda x: abs(cr[x] - .30))
        return None if cr[w] < .20 else ([(-1, "P", K, 35), (1, "P", K - w * S, 35)], 0, {"tp_credit": .5, "out": 7, "below": K})
    if key == "asym_ir":
        K, w, c = put_at_support(75), .022 * S, k(.48, 75)
        if K is None: return None
        return [(1, "C", c, 75), (-1, "C", c + 2.5 * w, 75), (-1, "P", K, 75), (1, "P", K - w, 75)], 0, {"tp_max": .60, "out": 21, "below": K}
    if key == "jade":               # with the put wing the hub's card had; the call wing covered by the credit
        K, c = put_at_support(45) or k(.75, 45), k(.22, 45)
        def credit(w): return p(K, 45, "P") - p(K - .03 * S, 45, "P") + p(c, 45, "C") - p(c + w * S, 45, "C")
        w = min(np.arange(.005, .08, .005), key=lambda x: abs((p(c, 45, "C") - p(c + x * S, 45, "C")) / (x * S) - 1 / 3))
        while credit(w) < w * S and w > .005: w -= .005
        return [(-1, "P", K, 45), (1, "P", K - .03 * S, 45), (-1, "C", c, 45), (1, "C", c + w * S, 45)], 0, {"tp_credit": .5, "sl_credit": 3, "out": 21}
    if key == "iron_condor":
        a, c = k(.82, 35), k(.18, 35)
        w = min((.015, .02, .025, .03, .04), key=lambda x: abs((p(a, 35, "P") - p(a - x * S, 35, "P") + p(c, 35, "C") - p(c + x * S, 35, "C")) / (x * S) - .33))
        return [(1, "P", a - w * S, 35), (-1, "P", a, 35), (-1, "C", c, 35), (1, "C", c + w * S, 35)], 0, {"tp_credit": .5, "out": 9, "below": a, "above": c}
    if key == "big_lizard":
        em = S * atm * np.sqrt(45 / 365)
        st = p(S, 45, "C") + p(S, 45, "P") - p(S - em, 45, "P")
        K = S + .9 * st
        for _ in range(8): K = S + .9 * (st - p(K, 45, "C"))
        return [(-1, "C", S, 45), (-1, "P", S, 45), (1, "P", S - em, 45), (1, "C", K, 45)], 0, {"tp_credit": .25, "sl_credit": 3, "out": 21}
    if key == "double_calendar":
        c, a = k(.30, 14), k(.70, 14)
        return [(-1, "C", c, 14), (1, "C", c, 28), (-1, "P", a, 14), (1, "P", a, 28)], 0, {"tp_debit": .20, "sl_debit": .35, "out": 17}
    if key == "bear_ir": return [(1, "P", .955 * S, 35), (-1, "P", .925 * S, 35), (-1, "C", 1.065 * S, 35), (1, "C", 1.095 * S, 35)], 0, {"tp_max": .75, "out": 5}
    if key == "bear_zebra": return [(2, "P", k(.30, 35), 35), (-1, "P", k(.50, 35), 35)], 0, {"out": 10}
    if key == "back_ratio": return [(-1, "C", k(.40, 28), 28), (2, "C", k(.20, 28), 28)], 0, {"out": 5, "tp_debit": 9}
    raise KeyError(key)


def replay(built, C, S0, a0, atm, cal, e, support):
    """One trade opened at S0 on bar e: {mid, full} = % of its risk without and with full costs, days, credit / width."""
    legs, shares, X = built
    last = X.get("hold") or max(d for *_, d in legs) - X["out"]
    j = np.arange(e, min(len(C), e + 130))
    j = j[cal[j] - cal[e] <= max(last, 1)]
    dd = cal[j] - cal[e]
    if len(j) < 2 or (j[-1] == len(C) - 1 and dd[-1] < last - 4):
        return None                                     # still open when the data ends
    S, V, v0, cost = C[j], np.zeros(len(j)), 0.0, 0.0
    for q, right, K, d in legs:
        p0 = float(price(S0, K, d / 365, a0, right))
        v0 += q * p0
        V += q * price(S, K, (d - dd) / 365, atm[j], right)
        cost += abs(q) * (max(COST_PCT * p0, .0001 * S0) + COMMISSION * S0)
    pnl = V - v0 + shares * (S - S0)
    best = None
    if "cash" in X or shares:
        risk = X.get("cash", S0)
    else:                                               # max loss at the first expiry
        G, first = S0 * np.linspace(.3, 1.9, 161), min(d for *_, d in legs)
        E = sum(q * price(G, K, (d - first) / 365 + 1e-6, a0, r) for q, r, K, d in legs) - v0
        risk, best = max(-E.min(), .002 * S0), E.max()
    hit = np.zeros(len(j), bool)
    if X.get("support") and support and support < S0: hit |= S < support
    if "below" in X: hit |= S < X["below"]
    if "above" in X: hit |= S > X["above"]
    if "tp_credit" in X: hit |= pnl >= X["tp_credit"] * -v0
    if "sl_credit" in X: hit |= pnl <= -X["sl_credit"] * -v0
    if "tp_max" in X: hit |= pnl >= X["tp_max"] * best
    if "tp_debit" in X: hit |= pnl >= X["tp_debit"] * abs(v0)
    if "sl_debit" in X: hit |= pnl <= -X["sl_debit"] * abs(v0)
    z = int(np.argmax(hit)) if hit.any() else len(j) - 1
    span = abs(legs[0][2] - legs[-1][2]) if len(legs) > 1 else legs[0][2] if legs else None
    return 100 * pnl[z] / risk, 100 * (pnl[z] - 2 * cost) / (risk + cost), int(max(dd[z], 1)), -v0 / span if span else None


# ------------------------------------------------------------------ one name
def bars(path) -> pd.DataFrame:
    return pd.read_parquet(path)[["Open", "High", "Low", "Close", "Volume"]].dropna()


def model_vol(close: pd.Series) -> np.ndarray:
    r = np.log(close).diff()
    hv = {n: r.rolling(n).std().to_numpy() * np.sqrt(252) for n in (20, 60, 250)}
    return np.clip(IV_MULT * np.sqrt(.25 * hv[20] ** 2 + .5 * hv[60] ** 2 + .25 * hv[250] ** 2), .10, 1.6)


def run_name(path) -> list[tuple]:
    from trading_hub.stocks import options_screen as OS
    f, t = bars(path), Path(path).stem
    C, O = f["Close"].to_numpy(float), f["Open"].to_numpy(float)
    cal, atm, out = (f.index - f.index[0]).days.to_numpy(), model_vol(f["Close"]), []
    for i in range(260, len(f) - 2, EVERY):
        cs = OS.classify(t, f.iloc[i - 259:i + 1], {})
        if not cs or not atm[i] > 0 or not O[i + 1] > 0:
            continue
        for key in KEYS:
            b = build(key, O[i + 1], atm[i], cs.support)
            r = b and replay(b, C, O[i + 1], atm[i], atm, cal, i + 1, cs.support)
            if r:
                out.append((t, f.index[i], cs.state, key, *r))
    return out


def liquid_names(root: str, n: int = N_NAMES) -> list[str]:
    """The n most traded names (median dollar volume, last 1,000 days) with at least 1,200 bars and a price over $15."""
    r = []
    for p in Path(root).glob("*.parquet"):
        if p.stem.startswith(("^", "_")) or "=" in p.stem or p.stem.endswith("-USD"):
            continue
        d = pd.read_parquet(p)
        if len(d) >= 1200 and d["Close"].iloc[-1] >= 15:
            r.append(((d["Close"] * d["Volume"]).iloc[-1000:].median(), str(p)))
    return [p for _, p in sorted(r, reverse=True)[:n]]


# ------------------------------------------------------------------ report
def interval(x: pd.DataFrame, col: str = "half", n: int = 600) -> str:
    """95% range of the mean, drawing whole months (trades of one month move together)."""
    g = x.groupby(x.date.dt.to_period("M"))[col].agg(["sum", "size"]).to_numpy(float)
    rng = np.random.default_rng(1)
    b = [(lambda s: s[:, 0].sum() / s[:, 1].sum())(g[rng.integers(0, len(g), len(g))]) for _ in range(n)]
    lo, hi = np.percentile(b, [2.5, 97.5])
    return f"[{lo:.2f}, {hi:.2f}]"


def report(d: pd.DataFrame) -> None:
    pd.set_option("display.width", 250, "display.max_columns", 40)
    d["half"] = (d.mid + d.full) / 2
    print(f"{d.t.nunique()} names, {d.date.min().date()} to {d.date.max().date()}, {len(d):,} trades. Average % of risk per trade.\n")
    rows = [{"structure": k, "n": len(x), "mid": x.mid.mean(), "half cost": x.half.mean(), "95% range (half)": interval(x),
             "full cost": x.full.mean(), "win %": 100 * (x.half > 0).mean(), "worst": x.half.min(), "days": x.days.mean(),
             "to 2021": x[x.date.dt.year < 2022].half.mean(), "2022 on": x[x.date.dt.year >= 2022].half.mean()} for k, x in d.groupby("key")]
    print(pd.DataFrame(rows).sort_values("half cost", ascending=False).round(2).to_string(index=False))
    print("\nBy year, half cost")
    print(d.pivot_table(index="key", columns=d.date.dt.year, values="half").round(1).to_string())
    print("\nBy the hub's chart state, half cost")
    print(d.pivot_table(index="key", columns="state", values="half").round(1).to_string())
    for k, what in (("put_spread_wide_no_stop", "credit / width"), ("csp_no_stop", "credit / strike")):
        x = d[d.key == k]
        print(f"\n{k} by {what} (fifths)")
        print(x.groupby(pd.qcut(x.credit, 5), observed=True)[["mid", "half", "full"]].mean().round(2).to_string())


if __name__ == "__main__":
    names = liquid_names(sys.argv[1])
    with Pool(int(sys.argv[2]) if len(sys.argv) > 2 else os.cpu_count()) as pool:
        got = [r for rows in pool.imap_unordered(run_name, names) for r in rows]
    df = pd.DataFrame(got, columns=["t", "date", "state", "key", "mid", "full", "days", "credit"]).sort_values(["t", "date", "key"])
    report(df)
