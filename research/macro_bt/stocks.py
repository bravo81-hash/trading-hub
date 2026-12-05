"""Support pullback on PV's 659 tickers (stocks + sector ETFs), weekly bars from daily, Nov 2016 - Dec 2026. Survivor-biased."""
import glob, os, numpy as np, pandas as pd
from pathlib import Path
import ltsp
from ltsp import weekly, sim, stats, RULES
from ltsp2 import sigs
from trend import trend_trades
SPLIT=pd.Timestamp("2022-01-01")
ETFS={"SPY","QQQ","IWM","DIA","SMH","XLB","XLC","XLE","XLF","XLI","XLK","XLP","XLRE","XLU","XLV","XLY","XHB","XBI","KRE","IBB","ITB","GDX","ARKK","EEM","EFA","TLT","HYG","GLD","SLV","USO","XOP","XRT","OIH","KWEB","TAN","IYR","VNQ","MDY","RSP"}
W={}
for fn in sorted(glob.glob(os.environ.get("PV_CACHE", "/tmp/bt/pv/yfinance") + "/*.parquet")):
    t=Path(fn).stem
    if t.startswith("_") or "=" in t or t.endswith("-USD") or t.startswith("^"): continue
    d=pd.read_parquet(fn)
    if len(d)<600 or d["Close"].iloc[-1]<5: continue
    d.index=pd.to_datetime(d.index).tz_localize(None) if getattr(d.index,"tz",None) else pd.to_datetime(d.index)
    W[t]=weekly(d)
print("tickers",len(W),"etfs",sorted(set(W)&ETFS))
def run(label,**kw):
    res={r:[] for r in RULES}
    for t,w in W.items():
        for i,s in sigs(w,**kw):
            for rn,rule in RULES.items(): res[rn].append((t,w.index[i],*sim(w,i,s,rule)))
    print(f"\n=== {label} {kw}")
    for rn,L in res.items():
        df=pd.DataFrame(L,columns=["t","d","ret","R","wk","why","add"])
        if df.empty: print(rn,"n=0"); continue
        a,b=df[df.d<SPLIT],df[df.d>=SPLIT]
        print(f"{rn:32s} ALL {stats(df.ret)} | 17-21 {stats(a.ret)} | 22-26 {stats(b.ret)} | avgR {df.R.mean():+.2f} wk {df.wk.mean():.0f}")
        e=df[df.t.isin(ETFS)]
        if rn.startswith("C") : print("   ETFs only:",stats(e.ret), " stocks only:", stats(df[~df.t.isin(ETFS)].ret))
    return res
for ma in ("ma40","ma200"):
    for tr in ("down","up"):
        run("stocks",ma=ma,trend=tr,entry="reversal")
run("stocks",ma="ma40",trend="down",entry="reclaim")
# unconditional 26w
allr=[]
for t,w in W.items():
    O=w.Open.to_numpy()
    for i in range(60,len(w)-27,4): allr.append(((O[i+27]/O[i+1]-1)*100-0.1,w.index[i]))
u=pd.DataFrame(allr,columns=["ret","d"]);print("\nUnconditional 26w",stats(u.ret),"| 17-21",stats(u[u.d<SPLIT].ret),"| 22-26",stats(u[u.d>=SPLIT].ret))
rows=[]
for t,w in W.items():
    for d,r,wk in trend_trades(w): rows.append((t,d,r,wk))
df=pd.DataFrame(rows,columns=["t","d","ret","wk"])
print("TREND 40w reclaim",stats(df.ret),"| 17-21",stats(df[df.d<SPLIT].ret),"| 22-26",stats(df[df.d>=SPLIT].ret),"wk",round(df.wk.mean()))
