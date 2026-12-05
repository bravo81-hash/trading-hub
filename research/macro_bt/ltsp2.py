"""Variants: entry on reclaim of the 20-week after a support touch; support = 200w or 40w (200-day) MA; uptrend vs downtrend."""
import sys, numpy as np, pandas as pd
from ltsp import daily, weekly, sim, stats, RULES, UNIV, SPLIT, COST

def sigs(w, ma="ma200", trend="down", entry="reversal", dd=0.15, prior=True):
    O,H,L,C=(w[k].to_numpy() for k in ("Open","High","Low","Close")); a=w.atr.to_numpy()
    m=w[ma].to_numpy(); m50=w.ma50.to_numpy(); m20=w.ma20.to_numpy(); lp=w.low_prior.to_numpy(); hi=w.hi52.to_numpy()
    out=[]; busy=-1
    start = 210 if ma=="ma200" else 60
    for i in range(start, len(w)-2):
        if i<=busy or not a[i]>0: continue
        sup=[]
        if np.isfinite(m[i]) and L[i]<=m[i]+0.5*a[i] and C[i]>=m[i]-0.25*a[i]: sup.append(m[i])
        if prior and np.isfinite(lp[i]) and L[i]<=lp[i]+0.5*a[i] and C[i]>=lp[i]-0.25*a[i]: sup.append(lp[i])
        if not sup: continue
        s=max(sup)
        if C[i]>hi[i]*(1-dd): continue
        down = C[i]<m50[i] and m50[i]<m50[i-10]
        if trend=="down" and not down: continue
        if trend=="up" and (down or not m50[i]>m50[i-10]): continue
        if entry=="reversal":
            rng=H[i]-L[i]
            if not(rng>0 and (C[i]-L[i])/rng>=0.6 and C[i]>C[i-1]): continue
            out.append((i,s)); busy=i+8
        elif entry=="reclaim":
            for j in range(i, min(i+13, len(w)-2)):
                if C[j] < s-0.5*a[i]: break
                if C[j] > m20[j]:
                    out.append((j,s)); break
            busy=i+13
    return out

def run(W, label, **kw):
    res={r:[] for r in RULES}
    for t,w in W.items():
        for i,s in sigs(w,**kw):
            for rn,rule in RULES.items():
                res[rn].append((t,w.index[i],*sim(w,i,s,rule)))
    print(f"\n=== {label} {kw}")
    out={}
    for rn,L in res.items():
        df=pd.DataFrame(L,columns=["t","d","ret","R","wk","why","add"]); out[rn]=df
        if df.empty: print(rn,"n=0"); continue
        a,b=df[df.d<SPLIT],df[df.d>=SPLIT]
        print(f"{rn:32s} ALL {stats(df.ret)} | early {stats(a.ret)} | late {stats(b.ret)} | avgR {df.R.mean():+.2f} wk {df.wk.mean():.0f}")
    return out

if __name__=="__main__":
    W={t:weekly(daily(t)) for t in UNIV}
    for ma in ("ma200","ma50"):
        pass
    run(W,"macro",ma="ma200",trend="down",entry="reclaim")
    run(W,"macro",ma="ma200",trend="up",entry="reversal")
    run(W,"macro",ma="ma200",trend="up",entry="reversal",prior=False)
