"""The Leaders test (docs/research/MULTIBAGGERS.md) with the hub's own code (stocks/leaders.py).

Input: LEADERS_PKL, a pickle {ticker: {n, ty, cur, t[], c[], a[], v[]}} of Yahoo weekly bars (not in the repo, 4,172 US
stocks that are listed today, built 24 Dec 2026). Writes results.txt here and the hub's leaders_evidence.json.
Yahoo has no prices for dead companies: of 4,920 US stocks listed in February 2019 only 2,789 still have any.
"""
import json
import os
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from trading_hub.stocks import leaders as L

HERE = Path(__file__).parent
COST = 0.002      # each side
LAST = "2026-10"   # the last pick with a whole month after it: a row holds the return of the month that follows
PER = {"1995-2009": ("1995", "2009"), "2010-now": ("2010", LAST)}
KEEP_ETF = ("SPY",)


def load():
    raw = pickle.load(open(os.environ["LEADERS_PKL"], "rb"))
    A, D = {}, {}
    for t, x in raw.items():
        if not x or not x["a"] or x["cur"] != "USD" or len(x["t"]) < 30 or (x["ty"] != "EQUITY" and t not in (*KEEP_ETF, L.SPX)):
            continue
        ix = pd.to_datetime(x["t"], unit="s").normalize()
        ix = ix - pd.to_timedelta(ix.weekday, unit="D")
        df = pd.DataFrame({"a": x["a"], "c": x["c"], "v": x["v"]}, ix, dtype=float)
        df = df[~df.index.duplicated(keep="last")]
        A[t], D[t] = df.a.where(df.a > 0), df.c * df.v / 5
    A, D = pd.DataFrame(A).sort_index()["1985":], pd.DataFrame(D).sort_index()["1985":]
    r, n = A / A.shift(1), A.shift(-1) / A
    return A.where(~(((r > 4) & (n < .35)) | ((r < .25) & (n > 3)))), D      # one-week spikes that fully reverse


def perf(r, a, b):
    r = r[a:b].dropna()
    c = (1 + r).cumprod()
    return {"year": 100 * (c.iloc[-1] ** (12 / len(r)) - 1), "fall": 100 * (c / c.cummax().clip(lower=1) - 1).min(),
            "sharpe": r.mean() / r.std() * 12 ** .5}


def main():
    A, D = load()
    spy = A.pop("SPY")
    D = D.drop(columns=["SPY"])
    s = L.signals(A, D)
    C, me = s["close"], s["close"].index
    F = C.pct_change(fill_method=None).shift(-1).clip(-1, 3)
    m_spy = spy.reindex(me).pct_change(fill_method=None).shift(-1)

    def run(held, n=None, F=F, cost=COST):
        """Equal weights reset each month; trades are counted from where the weights drifted to, not from last month's targets."""
        w = held.astype(float).div(held.sum(axis=1).clip(lower=n or 10), axis=0)
        ret = F.reindex(columns=w.columns).fillna(0)
        end = w * (1 + ret)
        total = 1 - w.sum(axis=1) + end.sum(axis=1)                       # what isn't in stocks is cash at 0%
        drift = end.div(total, axis=0).shift(1).fillna(0)
        return (w * ret).sum(axis=1) - (w - drift).abs().sum(axis=1) * cost

    held = L.replay(s["rank"])
    liq = (s["size"].notna())
    up = s["cmo"] > L.RULES["sk_in"]
    ent = up & (s["cmo"].shift(1) <= L.RULES["sk_in"]) & (C > s["sk_avg"]) & (s["rs"] > s["rs_avg"]) & liq
    e, x = ent.to_numpy(), (s["cmo"] < L.RULES["sk_out"]).to_numpy()
    st, cur = np.zeros(e.shape, bool), np.zeros(e.shape[1], bool)
    for i in range(len(e)):
        cur = (cur & ~x[i]) | e[i]
        st[i] = cur
    sk = pd.DataFrame(st, me, C.columns) & C.notna()
    both = L.replay(s["score"].where(sk & s["uni"]).rank(axis=1, ascending=False, method="first"))
    R = {"leaders": run(held, 20), "spy": m_spy, "sk": run(sk), "both": run(both, 20), "all500": run(s["uni"])}
    lines, out = [], {"compare": [], "odds": []}
    lab = {"leaders": "Leaders, 20 stocks", "spy": "S&P 500 fund (SPY)", "sk": "SK template alone", "both": "Leaders that also pass SK",
           "all500": "All 500 most traded, equal"}
    for k, r in R.items():
        p = {n: perf(r, *ab) for n, ab in PER.items()}
        out["compare"].append({"key": k, "label": lab[k], **{n: {a: round(b, 2) for a, b in v.items()} for n, v in p.items()}})
        lines.append(f"{lab[k]:30s} " + " | ".join(f"{n}: {v['year']:5.1f}%/yr fall {v['fall']:4.0f}% sharpe {v['sharpe']:.2f}" for n, v in p.items()))
    # how much the result leans on the test's own choices (since 2010)
    wk = A.drop(columns=[L.SPX]).ffill(limit=2)
    late = wk.shift(-1).reindex(me)                                       # bought and sold at the close a week after the pick
    F_late = (late.shift(-1) / late - 1).clip(-1, 3)
    seed = [t for t in L.seed() if t in C]
    own = L.signals(A[[*seed, L.SPX]], D.reindex(columns=seed))

    def ranked(u):
        return s["score"].where((s["size"] <= u) & (C > s["avg"])).rank(axis=1, ascending=False, method="first")

    made = (held.div(held.sum(axis=1), axis=0) * F.fillna(0))["2010":LAST].sum().sort_values()
    no5 = L.replay(s["score"].where(s["uni"] & (C > s["avg"])).drop(columns=made.index[-5:]).rank(axis=1, ascending=False, method="first"))
    died = R["leaders"] - 0.024 / 12 * 0.8                                # 2.4% of the holdings a year lose 80%
    checks = [("bought and sold a week late", run(held, 20, F_late)), ("costs of 0.5% a side", run(held, 20, cost=.005)),
              ("2.4% of holdings a year lose 80%", died), ("without its 5 best stocks", run(no5, 20)),
              ("10 stocks", run(L.replay(s["rank"], 10, 20), 10)), ("30 stocks", run(L.replay(s["rank"], 30, 60), 30)),
              ("from the 200 most traded", run(L.replay(ranked(200)), 20)), ("from the 1,000 most traded", run(L.replay(ranked(1000)), 20)),
              ("only from the hub's list of today's big names", run(L.replay(own["rank"]), 20))]
    out["checks"] = []
    for k, x in checks:
        p = perf(x, *PER["2010-now"])
        out["checks"].append({"label": k, "year": round(p["year"], 1), "fall": round(p["fall"])})
        lines.append(f"Leaders, {k}: since 2010 {p['year']:.1f}%/yr fall {p['fall']:.0f}%")
    lost = int((held & F.isna())["2010":LAST].to_numpy().sum())
    lines.append(f"{C.shape[1]} stocks, all trading today; {lost} holdings without a price a month later; {len(seed)} on the hub's saved list")
    own_y = out["checks"][-1]["year"]
    out["live_note"] = (f"Not proven better than the fund. Tested on {C.shape[1]:,} stocks that still trade today, so the failures are missing. "
                        f"The live list is today's big names: the same test on only those shows {own_y}% a year, because they are the winners we know now.")
    ex = (R["leaders"] - R["spy"])["2010":LAST].dropna()
    out["t_since_2010"] = round(float(ex.mean() / ex.std() * len(ex) ** .5), 2)
    lines.append(f"Leaders minus SPY since 2010: {ex.mean() * 1200:+.1f}%/yr, t = {out['t_since_2010']}")
    # growth of 1 from 1995, value AFTER each month
    g = pd.DataFrame({k: R[k] for k in ("leaders", "spy", "sk")})["1995":LAST]
    lbl = [str(d)[:7] for d in me[me.get_indexer([g.index[0]])[0] + 1:][: len(g)]]
    out["growth"] = {"m": lbl, **{k: [round(v, 3) for v in (1 + g[k].fillna(0)).cumprod()] for k in g}}
    y = (1 + g).groupby([int(m[:4]) for m in lbl]).prod() - 1
    out["years"] = {"y": [int(v) for v in y.index], "leaders": [round(100 * v, 1) for v in y.leaders], "spy": [round(100 * v, 1) for v in y.spy]}
    # odds from each month-end, 2010 to Nov 2023: ever at 3x within 36 months; less than half after 36
    H = 36
    mx = C[::-1].rolling(H, min_periods=1).max()[::-1].shift(-1) / C
    end = C.ffill().shift(-H) / C
    hi = C / C.rolling(12).max()
    qs = s["swing"].where(liq).rank(axis=1, pct=True)
    G = {"Any stock": liq, "Leaders": held, "SK, all three green": liq & up & (C > s["sk_avg"]) & (s["rs"] > s["rs_avg"]),
         "Down 50% from its high": liq & (hi < .5), "Above 10-month average": liq & (C > s["avg"]), "Calmest half": liq & (qs < .5),
         "Wildest tenth": liq & (qs > .9)}
    for n, q in G.items():
        q = q["2010":"2023-11"]
        a, b = mx["2010":"2023-11"].where(q).stack().dropna(), end["2010":"2023-11"].where(q).stack().dropna()
        o = {"label": n, "n": len(b), "x3": round(100 * float((a >= 3).mean()), 1), "half": round(100 * float((b < .5).mean()), 1),
             "median": round(100 * float(b.median() - 1), 0)}
        out["odds"].append(o)
        lines.append(f"{n:26s} n={o['n']:7d} reached 3x {o['x3']:5.1f}%  lost half {o['half']:5.1f}%  median after 3 years {o['median']:+.0f}%")
    # every stay in the basket since 2010
    P, T = C.ffill(), []
    for t in held.columns[held.any()]:
        h, i = held[t].to_numpy(), 0
        while i < len(h):
            if h[i]:
                j = i
                while j + 1 < len(h) and h[j + 1]:
                    j += 1
                if j + 1 < len(h) and me[i] >= pd.Timestamp("2010"):
                    T.append((t, str(me[i])[:7], str(me[j + 1])[:7], 100 * float(P[t].iloc[j + 1] / P[t].iloc[i] - 1), j + 1 - i))
                i = j + 1
            i += 1
    T.sort(key=lambda z: -z[3])
    v = np.array([z[3] for z in T])
    edges = [-100, -30, -15, 0, 15, 30, 50, 100, 200, 1000]
    out["stays"] = {"n": len(v), "win": round(100 * float((v > 0).mean())), "median": round(float(np.median(v)), 1), "mean": round(float(v.mean()), 1),
                    "months": round(float(np.mean([z[4] for z in T])), 1), "hist": np.histogram(v, edges)[0].tolist(), "edges": edges,
                    "best": [[a, b, c, round(d)] for a, b, c, d, _ in T[:8]], "worst": [[a, b, c, round(d)] for a, b, c, d, _ in T[-3:]],
                    "top10_share": round(100 * float(v[: len(v) // 10].sum() / v.sum()))}
    lines.append(f"Stays since 2010: {json.dumps(out['stays'])}")
    (HERE / "results.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    # published returns that DO include dead companies (Ken French library, value weighted, before costs)
    out["dead_included"] = {"source": "Ken French library, strongest tenth of all US stocks by 12-1 month gain, to Oct 2026, before costs",
                            "rows": [["1963-1994", 19.6, 10.4], ["1995-2009", 11.9, 8.2], ["2010-now", 16.7, 14.0]]}
    out["fund"] = {"t": "SPMO", "since": "Nov 2015", "year": 16.6, "fall": -22, "spy_year": 13.9, "spy_fall": -24}
    out["survivor_note"] = "The hub's own test only knows stocks that still trade today, which flatters every line except SPY."
    out["asof"] = "2026-11"
    L.EVIDENCE.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
