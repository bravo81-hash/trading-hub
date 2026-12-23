"""Do the hub's stock cards make money exactly as the screen offers them? (23 Dec 2026, second Meta Muse review, brief 9.)

`structures_bt.py` opened every shape on every fifth day. Here the hub's own code decides: on each date it gets a modelled
option chain, `iv_regime` rates the IV, and `propose` builds the cards with their real rules (chart state, IV, expiry window,
delta bands, least credit, bid-ask gate). Only trades it would have shown are opened, and each is closed by its card's own
exit rule. Findings: docs/research/STOCK_STRUCTURES.md. Research only: nothing in the hub imports this file.

    PYTHONPATH=../../backend python card_exact.py DATA_DIR [WORKERS] > card_exact.txt

Same data, option model and 78 names as structures_bt.py. What is not in it: earnings, dividends as an event, real skew.
"""
from __future__ import annotations

import os
import sys
import warnings
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import ndtr
from structures_bt import EVERY, IV_MULT, RATE, bars, interval, liquid_names, model_vol, price, skewed_vol

from trading_hub.risk.plans import COMM_SIDE
from trading_hub.stocks.exits import CARD_EXITS

warnings.filterwarnings("ignore")
CARDS = ("bull_put", "csp", "bull_call", "zebra", "diagonal")
COMM = COMM_SIDE / 100 / 100      # what Bhavik pays per contract and side, as a share of a $100 stock's price
# name: (IV as a multiple of realised vol, quoted bid-ask as a share of each leg's mid, its floor and the commission per contract
# and side, both as a share of the stock price). Shares, not dollars: the bars are split-adjusted, so an old price can be a
# tenth of what the stock really traded at. "$30 stock" shows what the same dollars do to a cheap stock.
CASES = {"headline": (1.05, .06, .0003, COMM),            # 6% of the mid, at least 3 cents on a $100 stock
         "tight quotes": (1.05, .03, .0002, COMM),        # what structures_bt.py called full cost
         "$30 stock": (1.05, .06, .0010, COMM * 100 / 30),
         "IV 10 points lower": (0.95, .06, .0003, COMM), "IV 10 points higher": (1.15, .06, .0003, COMM)}
GRID = np.arange(.60, 1.45, .005)                         # strikes, as a share of the stock price


def chain(S: float, atm: float, day: pd.Timestamp, spread: tuple, settings: dict) -> dict:
    """The chain the cards are built from, in the hub's own row format. Expiries are the real Fridays."""
    from trading_hub.stocks import options_data as OD
    fridays = [d.date().isoformat() for d in pd.date_range(day, periods=26, freq="W-FRI")]
    out = {"ticker": "", "spot": S, "source": "MODEL", "expiries": {}, "notes": [], "earnings": None}
    K = S * GRID
    for bucket, (exp, dte) in OD.pick_expiries(fridays, day.date(), settings).items():
        e, T = {"dte": dte, "bucket": bucket}, dte / 365
        v = skewed_vol(S, K, T, atm)
        d1 = (np.log(S / K) + (RATE + v * v / 2) * T) / (v * np.sqrt(T))
        for side, right in (("calls", "C"), ("puts", "P")):
            mid, delta = price(S, K, T, atm, right), ndtr(d1) - (right == "P")
            half = np.maximum(spread[0] * mid, spread[1] * S) / 2
            e[side] = [{"strike": float(k), "bid": max(m - h, 0.0), "ask": m + h, "mid": m, "two_sided": m > h, "stale": m <= h,
                        "iv": float(iv), "delta": float(d), "theta": None, "vega": None}
                       for k, m, h, iv, d in zip(K, mid.tolist(), half.tolist(), v, delta)]
        out["expiries"][exp] = e
    out["atm_iv"] = OD.atm_iv(out)
    return out


def exits(st, support: float | None) -> dict:
    """The hub's one exit definition for the card (stocks/exits.CARD_EXITS), the same one the signal log's paper trades close
    by. `out`: days left on the short leg. The diagonal is one short-call cycle, then closed: no rolls."""
    x = CARD_EXITS[st.key]
    line = next(lg.strike for lg in st.legs if lg.qty < 0) if x["below"] == "the short strike" else support if support and support < st.spot else None
    return {"out": x["time_dte"], **({"tp": x["tp_of_max_profit"] / 100 * st.max_profit} if "tp_of_max_profit" in x else {}),
            **({"sl": -x["stop"] / 100 * st.net_mid} if "stop" in x else {}), **({"below": line} if line is not None else {})}


def fires(X: dict, close, pnl):
    """Which days a price or profit rule closes the card: `close` is the day's close, `pnl` the profit at the mid before costs.
    The signal log must fire on the same numbers (tests/test_signals.py runs both)."""
    hit = np.zeros(len(pnl), bool)
    if "below" in X: hit |= close < X["below"]
    if "tp" in X: hit |= pnl >= X["tp"]
    if "sl" in X: hit |= pnl <= -X["sl"]
    return hit


def follow(st, X: dict, C, O, atm, cal, e: int, spread: tuple):
    """(% of the money at risk after costs, at mid, days held, the same trade closed at the next open) or None."""
    last = min(lg.dte for lg in st.legs) - X["out"]
    j = np.arange(e, min(len(C) - 1, e + 130))
    j = j[cal[j] - cal[e] <= max(last, 1)]
    dd = cal[j] - cal[e]
    if len(j) < 2 or (j[-1] == len(C) - 2 and dd[-1] < last - 4):
        return None                                       # still open when the data ends

    def legs_at(S, days, vol):
        return [price(S, lg.strike, (lg.dte - days) / 365, vol, lg.right) for lg in st.legs]

    def crossing(mids, S):                                # half the bid-ask on every leg, plus commission
        return sum(abs(lg.qty) * (min(max(spread[0] * m, spread[1] * S) / 2, m) + spread[2] * S) for lg, m in zip(st.legs, mids))

    pnl = sum(lg.qty * v for lg, v in zip(st.legs, legs_at(C[j], dd, atm[j]))) - st.net_mid
    hit = fires(X, C[j], pnl)
    z = int(np.argmax(hit)) if hit.any() else len(j) - 1
    paid = crossing([lg.mid for lg in st.legs], st.spot)
    risk = (st.legs[0].strike if st.key == "csp" else st.max_loss) + paid
    n = j[z] + 1                                          # the rule reads the close; this fills it at the next open instead
    late = legs_at(O[n], cal[n] - cal[e], atm[j[z]])
    pnl_late = sum(lg.qty * v for lg, v in zip(st.legs, late)) - st.net_mid
    out = crossing([float(v[z]) for v in legs_at(C[j], dd, atm[j])], C[j[z]])
    return (100 * (pnl[z] - paid - out) / risk, 100 * pnl[z] / risk, int(max(dd[z], 1)), 100 * (pnl_late - paid - crossing([float(v) for v in late], O[n])) / risk)


def run_name(path) -> list[tuple]:
    from trading_hub import config
    from trading_hub.stocks import options_data as OD
    from trading_hub.stocks import options_screen as OS
    from trading_hub.stocks import options_structures as OB
    settings = config.load_settings(Path("/nonexistent"))  # the hub's defaults, never a local file
    f, t = bars(path), Path(path).stem
    C, O, V = f["Close"].to_numpy(float), f["Open"].to_numpy(float), f["Volume"].to_numpy(float)
    cal, base, out = (f.index - f.index[0]).days.to_numpy(), model_vol(f["Close"]), []
    now_dv = np.median((C * V)[-1000:]) / 1e6
    for i in range(520, len(f) - 2, EVERY):                # a year of IV history first, for the hub's IV rank
        cs = OS.classify(t, f.iloc[i - 259:i + 1], settings)
        if not cs or not base[i] > 0 or not O[i + 1] > 0:
            continue
        if cs.tier not in OB.LIQUID_TIERS and now_dv >= 3000:
            cs.tier = OB.LIQUID_TIERS[1]                   # adjusted prices understate old dollar volume
        for case, (mult, *spread) in CASES.items():
            atm = base * mult / IV_MULT
            S = O[i + 1]
            ch = chain(S, atm[i], f.index[i + 1], spread, settings)
            iv = OD.iv_regime(ch["atm_iv"], cs.hv20, list(100 * atm[i - 252:i]), settings, hv60=cs.hv60, rank_iv=100 * atm[i])
            got = {c.key: c for c in OB.propose(cs, ch, iv, "MGN", settings)["top"]}
            if case == "headline":
                out.append((t, f.index[i], cs.state, case, "", "", *[np.nan] * 4, iv["regime"]))
            for key in CARDS:
                st = got.get(key)
                if st is None or st.liquidity == "FAIL":
                    continue
                r = follow(st, exits(st, cs.support), C, O, atm, cal, i + 1, spread)
                if r:
                    out.append((t, f.index[i], cs.state, case, key, st.liquidity, *r, iv["regime"]))
    return out


def table(d: pd.DataFrame, looks: int) -> pd.DataFrame:
    rows = [{"card": k, "n": len(x), "shown %": 100 * len(x) / looks, "after costs": x.net.mean(), "95% range": interval(x, "net"), "at mid": x.mid.mean(),
             "won %": 100 * (x.net > 0).mean(), "worst": x.net.min(), "days": x.days.mean(), "per 30 days": 30 * x.net.sum() / x.days.sum(),
             "next open": x.late.mean(), "to 2021": x[x.date.dt.year < 2022].net.mean(), "2022 on": x[x.date.dt.year >= 2022].net.mean()}
            for k, x in d.groupby("key")]
    return pd.DataFrame(rows).sort_values("after costs", ascending=False).round(2)


if __name__ == "__main__":
    names = liquid_names(sys.argv[1])
    with Pool(int(sys.argv[2]) if len(sys.argv) > 2 else os.cpu_count()) as pool:
        got = [r for rows in pool.imap_unordered(run_name, names) for r in rows]
    df = pd.DataFrame(got, columns=["t", "date", "state", "case", "key", "liq", "net", "mid", "days", "late", "regime"]).sort_values(["t", "date", "case", "key"])
    looks, df = int((df.key == "").sum()), df[df.key != ""]
    pd.set_option("display.width", 250, "display.max_columns", 40)
    print(f"{df.t.nunique()} names, {df.date.min().date()} to {df.date.max().date()}, {looks:,} looks. Average % of the money at risk per trade "
          "(cash-secured put: % of the strike).")
    for case in CASES:
        print(f"\n{case}: IV {CASES[case][0]} x realised, bid-ask {100 * CASES[case][1]:g}% of each leg, at least {100 * CASES[case][2]:g}% of the stock, "
              f"commission {100 * CASES[case][3]:.4f}% of the stock per contract and side (${COMM_SIDE:.2f} at ${COMM_SIDE / 100 / CASES[case][3]:.0f}). Take and Watch cards.")
        print(table(df[df.case == case], looks).to_string(index=False))
    head = df[df.case == "headline"]
    print("\nheadline, only the cards whose bid-ask passes the hub's gate (PASS: what the list calls Take)")
    print(table(head[head.liq == "PASS"], looks).to_string(index=False))
    for what in ("state", "regime"):
        print(f"\nheadline by {what}: after costs, and how many")
        print(head.pivot_table(index="key", columns=what, values="net", aggfunc=["mean", "size"]).round(2).to_string())
