"""Long-term support pullback (LTSP) backtest on weekly bars of macro/commodity ETFs."""
import os, sys, numpy as np, pandas as pd
M = os.environ.get("MACRO_DIR", "/tmp/bt/mz/macro/")
UNIV = "GLD SLV GDX PPLT CPER DBB USO UNG XLE XOP DBA DBC TLT IEF TIP UUP FXE FXY FXA EEM FXI EWZ XLU VNQ".split()
COST = 0.10; SPLIT = pd.Timestamp("2016-01-01")

def daily(t):
    d = pd.read_csv(M + t.replace("^", "_").replace("=", "_") + ".csv", index_col=0, parse_dates=True).dropna(subset=["Close"])
    return d

def weekly(d):
    w = d.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    c = w["Close"]; tr = pd.concat([w.High - w.Low, (w.High - c.shift()).abs(), (w.Low - c.shift()).abs()], axis=1).max(axis=1)
    w["atr"] = tr.rolling(14).mean()
    for n in (10, 20, 40, 50, 200): w[f"ma{n}"] = c.rolling(n).mean()
    w["hi52"] = w.High.rolling(52).max()
    w["low_prior"] = w.Low.shift(26).rolling(130).min()      # lowest low 26-156 weeks ago: a prior major low
    return w

def signals(w, support="either", trend="down", trigger="reversal", dd=0.15):
    O, H, L, C = (w[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    a = w.atr.to_numpy(); m200 = w.ma200.to_numpy(); m50 = w.ma50.to_numpy(); m20 = w.ma20.to_numpy()
    lp = w.low_prior.to_numpy(); hi = w.hi52.to_numpy()
    out = []; last = -99
    for i in range(210, len(w) - 2):
        if not (a[i] > 0): continue
        sup = []
        if support in ("ma200", "either") and np.isfinite(m200[i]) and L[i] <= m200[i] + 0.5 * a[i] and C[i] >= m200[i] - 0.25 * a[i]:
            sup.append(m200[i])
        if support in ("prior_low", "either") and np.isfinite(lp[i]) and L[i] <= lp[i] + 0.5 * a[i] and C[i] >= lp[i] - 0.25 * a[i]:
            sup.append(lp[i])
        if not sup: continue
        s = max(sup) if len(sup) == 1 else min(sup)
        if C[i] > hi[i] * (1 - dd): continue                      # must be a real pullback
        down = C[i] < m50[i] and m50[i] < w.ma50.iloc[i - 10]
        if trend == "down" and not down: continue
        if trend == "up" and down: continue
        rng = H[i] - L[i]
        if trigger == "reversal" and not (rng > 0 and (C[i] - L[i]) / rng >= 0.6 and C[i] > C[i - 1]): continue
        if i - last < 8: continue
        last = i; out.append((i, s))
    return out

def sim(w, i, s, rule):
    O, H, L, C = (w[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    a = w.atr.to_numpy(); m20 = w.ma20.to_numpy(); m50 = w.ma50.to_numpy()
    e = i + 1; px = O[e]
    stop_close = s - 0.5 * a[i]                       # weekly close below support - 1/2 ATR
    stop_low = min(L[i], s) - 0.25 * a[i]
    R = px - (stop_low if rule.get("stop") == "low" else stop_close)
    if R <= 0: R = a[i]
    pos = 1.0; booked = 0.0; t1 = False; above20 = False; add = None
    for k in range(e, min(e + rule.get("maxw", 52), len(w) - 1)):
        # intraday stop
        if rule.get("stop") == "low" and L[k] <= stop_low:
            f = min(O[k], stop_low); booked += pos * (f / px - 1); pos = 0; why = "stop"; break
        # target: half (or all) at the 50-week
        tgt = m50[k]
        if rule.get("t1") and not t1 and np.isfinite(tgt) and tgt > px and H[k] >= tgt:
            f = max(O[k], tgt); q = rule["t1"]; booked += q * (f / px - 1); pos -= q; t1 = True
            if pos <= 1e-9: why = "target"; break
        if C[k] > m20[k]: above20 = True
        # add on first close above the 20-week
        if rule.get("add") and add is None and C[k] > m20[k] and k + 1 < len(w):
            add = O[k + 1]
        # close-based exits -> next open
        if rule.get("stop") != "low" and C[k] < stop_close:
            f = O[k + 1]; booked += pos * (f / px - 1); pos = 0; why = "stop"; break
        if rule.get("trail") == "ma20" and (t1 or rule.get("t1") is None) and above20 and C[k] < m20[k]:
            f = O[k + 1]; booked += pos * (f / px - 1); pos = 0; why = "trail"; break
        if rule.get("trail") == "ma20_after_t1" and t1 and C[k] < m20[k]:
            f = O[k + 1]; booked += pos * (f / px - 1); pos = 0; why = "trail"; break
    else:
        k = min(e + rule.get("maxw", 52), len(w) - 1); f = O[k] if k < len(w) else C[-1]
        booked += pos * (f / px - 1); why = "time"
    ret = booked * 100 - COST
    addret = None
    if add is not None:
        addret = (f / add - 1) * 100 - COST if why != "target" else None
    return ret, ret / (R / px * 100), k - e + 1, why, addret

RULES = {
    "A full exit at 50w, close-stop": {"t1": 1.0, "stop": "close"},
    "B half at 50w, trail 20w": {"t1": 0.5, "trail": "ma20_after_t1", "stop": "close"},
    "C B with stop under signal low": {"t1": 0.5, "trail": "ma20_after_t1", "stop": "low"},
    "D no target, trail 20w": {"t1": None, "trail": "ma20", "stop": "close"},
    "E hold 26w (edge check)": {"maxw": 26, "stop": "none"},
}

def stats(x):
    x = np.asarray([v for v in x if v is not None]); 
    if len(x) == 0: return "n=0"
    return f"n={len(x):4d} mean {x.mean():+6.2f} med {np.median(x):+6.2f} win {100*(x>0).mean():4.0f}% worst5 {np.percentile(x,5):+6.1f}"

if __name__ == "__main__":
    W = {t: weekly(daily(t)) for t in UNIV}
    variants = [("either", "down", "reversal"), ("ma200", "down", "reversal"), ("prior_low", "down", "reversal"),
                ("either", "down", "none"), ("either", "any", "reversal"), ("either", "up", "reversal")]
    for sv in variants:
        print("\n=== support", sv)
        res = {r: [] for r in RULES}; base = []
        for t, w in W.items():
            for i, s in signals(w, *sv):
                for rn, rule in RULES.items():
                    rr = sim(w, i, s, rule); res[rn].append((t, w.index[i], *rr))
        for rn, L in res.items():
            df = pd.DataFrame(L, columns=["t", "d", "ret", "R", "wk", "why", "add"])
            a, b = df[df.d < SPLIT], df[df.d >= SPLIT]
            print(f"{rn:32s} ALL {stats(df.ret)} | 06-15 {stats(a.ret)} | 16-26 {stats(b.ret)} | avgR {df.R.mean():+.2f} wk {df.wk.mean():.0f}")
        if sv == variants[0]:
            pd.DataFrame(res["B half at 50w, trail 20w"], columns=["t", "d", "ret", "R", "wk", "why", "add"]).to_pickle(os.environ.get("OUT", "/tmp/bt") + "/ltsp_B.pkl")
    # unconditional 26-week return from every week (benchmark)
    allr = []
    for t, w in W.items():
        O = w.Open.to_numpy()
        for i in range(210, len(w) - 27): allr.append(((O[i + 27] / O[i + 1] - 1) * 100 - COST, w.index[i]))
    u = pd.DataFrame(allr, columns=["ret", "d"])
    print("\nUnconditional 26w hold:", stats(u.ret), "| 06-15", stats(u[u.d < SPLIT].ret), "| 16-26", stats(u[u.d >= SPLIT].ret))
