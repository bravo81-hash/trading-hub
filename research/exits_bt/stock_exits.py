"""Exit rules for the Stocks scanner's long setups (BRK26, MA50, WASH), on PV's cached daily bars (659 tickers,
Nov 2016 - Dec 2026, Yahoo, split-adjusted). Entry at the next session's open after the signal. Stops act intraday
(filled at the stop, or the open when it gaps through); close-based exits fill at the next open. 0.10% round-trip cost.
Survivor bias: today's lists only, which flatters longs. Discovery 2017-2021, test 2022-2026: a rule is preferred only
if it beats the simple ones in both halves. Stock-price exits only: an option structure on the stock inherits them."""
import glob
import os
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from trading_hub.stocks import engine

CACHE = os.environ.get("PV_CACHE", "/mnt/project-files/pv_scanner_v2/cache/yfinance")
COST = 0.10
MAXH = 120
SPLIT = pd.Timestamp("2022-01-01")


def _vts():
    import sqlite3
    con = sqlite3.connect(os.environ.get("DESK_DB", "/tmp/bt/desk_pc.db"))
    q = lambda s: pd.Series(dict(con.execute("select date, close from index_daily where symbol=? order by date", (s,)).fetchall()), dtype=float)  # noqa: E731
    v = q("VIX") / q("VIX3M")
    v.index = pd.to_datetime(v.index)
    return v.dropna()


VTS = _vts()


def load():
    spy = pd.read_parquet(f"{CACHE}/SPY.parquet")
    frames = {}
    for fn in sorted(glob.glob(f"{CACHE}/*.parquet")):
        t = Path(fn).stem
        if t.startswith("^") or "=" in t or t.endswith("-USD"):
            continue
        df = pd.read_parquet(fn)
        if len(df) < 400 or df["Close"].iloc[-1] < 5:
            continue
        frames[t] = df
    return frames, spy


def events(f, p, codes=("BRK26", "MA50", "WASH"), dedupe=10):
    out, last = [], -999
    sig = np.zeros(len(f), bool)
    code = np.array([""] * len(f), dtype=object)
    for c in codes:
        m = p[f"SIG_{c}"].fillna(False).to_numpy()
        code[(code == "") & m] = c
        sig |= m
    for i in np.flatnonzero(sig):
        if i - last < dedupe or i + 2 >= len(f) or i < 220:
            continue
        last = i
        out.append((i, code[i]))
    return out


def sim(f, spy_ok, i, code, rule):
    """Walk forward from entry (open of i+1). rule: dict of switches. Returns (ret %, days, why, R multiple)."""
    O, H, L, C = (f[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    atr = f["atr20"].to_numpy()
    ma20, ma50 = f["ma20"].to_numpy(), f["ma50"].to_numpy()
    rs = f["rs"].to_numpy()
    vts = VTS.reindex(f.index).ffill().to_numpy()
    e = i + 1
    px = O[e]
    a = atr[i]
    if not (a > 0 and px > 0):
        return None
    # initial (structure) stop
    if code == "BRK26":
        struct = f["hi26_prior"].iloc[i] - 0.5 * a          # back inside the old range
    elif code == "MA50":
        struct = ma50[i] - 0.5 * a                            # back under the reclaimed 50-day
    else:
        struct = min(L[max(0, i - 3): i + 1]) - 0.25 * a       # under the washout low
    atr_stop = px - rule.get("atr_k", 2.0) * a
    if rule["stop"] == "pct":
        stop = px * (1 - rule["pct"] / 100)
    elif rule["stop"] == "atr":
        stop = atr_stop
    elif rule["stop"] == "struct":
        stop = struct
    elif rule["stop"] == "struct_cap":  # structure stop, but never risk more than atr_k ATR and never less than 1 ATR
        stop = min(max(struct, atr_stop), px - 1.0 * a)
    else:
        stop = -np.inf
    risk = px - stop if np.isfinite(stop) else 2.0 * a
    tgt = px + rule["tgt_r"] * risk if rule.get("tgt_r") else (px * (1 + rule["tgt_pct"] / 100) if rule.get("tgt_pct") else np.inf)
    hi = px
    be_done = False
    for k in range(e, min(len(f), e + MAXH)):
        # intraday stop / target on day k
        if L[k] <= stop:
            x = min(O[k], stop) if k > e else min(O[k], stop) if O[k] < stop else stop
            return (100 * (x / px - 1) - COST, k - e + 1, "stop", (x - px) / risk)
        if H[k] >= tgt:
            x = max(O[k], tgt)
            return (100 * (x / px - 1) - COST, k - e + 1, "target", (x - px) / risk)
        hi = max(hi, C[k])
        why = None
        held = k - e + 1
        if rule.get("be_r") and not be_done and C[k] >= px + rule["be_r"] * risk:
            stop, be_done = max(stop, px), True
        if rule.get("chand"):
            if not rule.get("chand_after_r") or hi >= px + rule["chand_after_r"] * risk:
                stop = max(stop, hi - rule["chand"] * atr[k])
        if rule.get("trail_ma") == 50 and C[k] < ma50[k]:
            why = "ma50"
        if rule.get("trail_ma") == 20 and C[k] < ma20[k]:
            why = "ma20"
        if rule.get("time") and held >= rule["time"]:
            why = "time"
        if rule.get("slow") and held >= rule["slow"][0] and C[k] < px + rule["slow"][1] * risk:
            why = "slow"
        if rule.get("regime") and not spy_ok[k] and C[k] < ma20[k]:
            why = "regime"
        if rule.get("vixts") and vts[k] >= rule["vixts"] and C[k] < ma20[k]:
            why = "vix"
        if rule.get("rs_fade") and rs[k] < 0 and C[k] < ma20[k]:
            why = "rs"
        if why and k + 1 < len(f):
            x = O[k + 1]
            return (100 * (x / px - 1) - COST, held + 1, why, (x - px) / risk)
    k = min(len(f), e + MAXH) - 1
    if k < e + MAXH - 1 and k == len(f) - 1:
        return None  # still open at the data's end
    return (100 * (C[k] / px - 1) - COST, k - e + 1, "max", (C[k] - px) / risk)


RULES_ALL = {
    "A  hold 20 sessions (PV evidence horizon)": dict(stop="none", time=20),
    "B  -8% stop / +20% target": dict(stop="pct", pct=8, tgt_pct=20),
    "C  2 ATR stop / 3R target": dict(stop="atr", tgt_r=3),
    "D  2 ATR stop, exit on close < 50-day": dict(stop="atr", trail_ma=50),
    "E  2 ATR stop, chandelier 3 ATR": dict(stop="atr", chand=3.0),
    "F  structure stop, close < 50-day": dict(stop="struct", trail_ma=50),
    "G  structure stop (1-2.5 ATR), +1.5R breakeven, chandelier 3 ATR after +2R, slow exit 30d < +0.5R":
        dict(stop="struct_cap", atr_k=2.5, be_r=1.5, chand=3.0, chand_after_r=2.0, slow=(30, 0.5)),
    "H  G + regime: SPY < 50-day and stock < 20-day": dict(stop="struct_cap", atr_k=2.5, be_r=1.5, chand=3.0, chand_after_r=2.0,
                                                            slow=(30, 0.5), regime=True),
    "I  G with a 3R target instead of the chandelier": dict(stop="struct_cap", atr_k=2.5, be_r=1.5, tgt_r=3, slow=(30, 0.5)),
    "J  2 ATR stop, +20 sessions then close < 20-day": dict(stop="atr", trail_ma=20, time=None),
}

OVERLAYS = {
    "D  2 ATR stop, exit on close < 50-day": dict(stop="atr", trail_ma=50),
    "F  structure stop, close < 50-day": dict(stop="struct", trail_ma=50),
    "K  D + exit if VIX/VIX3M >= 1.0 and stock < 20-day": dict(stop="atr", trail_ma=50, vixts=1.0),
    "L  D + exit if 3-12m RS < 0 and stock < 20-day": dict(stop="atr", trail_ma=50, rs_fade=True),
    "M  D + 60-session time cap": dict(stop="atr", trail_ma=50, time=60),
    "N  D with a 3 ATR stop": dict(stop="atr", atr_k=3.0, trail_ma=50),
    "O  2 ATR stop / 2R target": dict(stop="atr", tgt_r=2),
    "C  2 ATR stop / 3R target": dict(stop="atr", tgt_r=3),
    "P  2 ATR stop / 3R target / 30-session cap": dict(stop="atr", tgt_r=3, time=30),
    "E  2 ATR stop, chandelier 3 ATR": dict(stop="atr", chand=3.0),
    "A  hold 20 sessions (PV evidence horizon)": dict(stop="none", time=20),
}
RULES = OVERLAYS if os.environ.get("OVERLAYS") else RULES_ALL


def run():
    frames, spy = load()
    sc = spy["Close"]
    spy_ok_all = sc > sc.rolling(50).mean()
    ev = []
    for t, df in frames.items():
        f, p = engine.analyse(df, sc, {})
        sok = spy_ok_all.reindex(f.index).ffill().fillna(True).to_numpy()
        for i, code in events(f, p):
            row = {"t": t, "date": f.index[i], "code": code}
            for rn, rule in RULES.items():
                row[rn] = sim(f, sok, i, code, rule)
            ev.append(row)
    return ev


def report(ev):
    df = pd.DataFrame(ev)
    lines = [f"events: {len(df)} on {df.t.nunique()} tickers, {df.date.min().date()} to {df.date.max().date()}"]
    for code in ("ALL", "BRK26", "MA50", "WASH"):
        sub = df if code == "ALL" else df[df.code == code]
        lines.append(f"\n== {code} (n={len(sub)})")
        for rn in RULES:
            x = sub[rn].dropna()
            if x.empty:
                continue
            r = np.array([v[0] for v in x]); d = np.array([v[1] for v in x]); R = np.array([v[3] for v in x])
            dt = sub.loc[x.index, "date"]
            a, b = (dt < SPLIT).to_numpy(), (dt >= SPLIT).to_numpy()
            why = pd.Series([v[2] for v in x]).value_counts(normalize=True)
            lines.append(f"  {rn[:60]:60s} avg {r.mean():+5.2f}% /day {100*r.sum()/d.sum():+5.1f}bp win {100*(r>0).mean():3.0f}% "
                         f"p5 {np.percentile(r,5):+6.1f} avgR {R.mean():+.2f} held {d.mean():4.0f}d | 17-21 {r[a].mean():+5.2f} 22-26 {r[b].mean():+5.2f}"
                         f" | " + ", ".join(f"{k} {100*v:.0f}%" for k, v in why.head(4).items()))
    return "\n".join(lines)


if __name__ == "__main__":
    ev = run()
    pickle.dump(ev, open("/tmp/bt/stock_exits%s.pkl" % ("_ov" if os.environ.get("OVERLAYS") else ""), "wb"))
    txt = report(ev)
    print(txt)
