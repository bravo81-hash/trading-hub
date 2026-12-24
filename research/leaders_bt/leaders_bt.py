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
PER = {"1995-2009": ("1995", "2009"), "2010-now": ("2010", "2026-11")}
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

    def run(held, n=None):
        cnt = held.sum(axis=1)
        w = held.astype(float).div(cnt.clip(lower=n or 10), axis=0)
        return (w * F.fillna(0)).sum(axis=1) - (w - w.shift(1).fillna(0)).abs().sum(axis=1) * COST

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
    ex = (R["leaders"] - R["spy"])["2010":"2026-11"].dropna()
    out["t_since_2010"] = round(float(ex.mean() / ex.std() * len(ex) ** .5), 2)
    lines.append(f"Leaders minus SPY since 2010: {ex.mean() * 1200:+.1f}%/yr, t = {out['t_since_2010']}")
    # growth of 1 from 1995, value AFTER each month
    g = pd.DataFrame({k: R[k] for k in ("leaders", "spy", "sk")})["1995":"2026-11"]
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
