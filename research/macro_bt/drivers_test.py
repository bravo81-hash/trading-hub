"""Do macro drivers separate good from bad trades? Score at the signal week from 13-week trends. Context/sizing test only."""
import numpy as np, pandas as pd
from ltsp import daily, weekly, sim, stats, RULES, UNIV, SPLIT
from ltsp2 import sigs
from trend import trend_trades
def wc(t): return daily(t).Close.resample("W-FRI").last()
S={"usd":wc("DX-Y.NYB"),"tip":wc("TIP"),"tnx":wc("^TNX"),"cu_au":wc("HG=F")/wc("GC=F"),"au_ag":wc("GC=F")/wc("SI=F"),"spy":wc("SPY")}
up=lambda s,d: (s.loc[:d].iloc[-1] > s.loc[:d].iloc[-14]) if len(s.loc[:d])>14 else np.nan
spy40=lambda d: S["spy"].loc[:d].iloc[-1] > S["spy"].loc[:d].iloc[-40:].mean()
# +1 = driver supports the long. Mapping is judgement (standard macro links); the test below checks it.
DRV={
 "precious": (["GLD","SLV","GDX","PPLT"], lambda d,t: [-1 if up(S["usd"],d) else 1, 1 if up(S["tip"],d) else -1] + ([1 if not up(S["au_ag"],d) else -1] if t in("SLV","GDX","PPLT") else [])),
 "industrial":(["CPER","DBB"], lambda d,t:[-1 if up(S["usd"],d) else 1, 1 if up(S["cu_au"],d) else -1, 1 if spy40(d) else -1]),
 "energy":(["USO","UNG","XLE","XOP"], lambda d,t:[-1 if up(S["usd"],d) else 1, 1 if up(S["cu_au"],d) else -1]),
 "broad":(["DBA","DBC"], lambda d,t:[-1 if up(S["usd"],d) else 1, 1 if up(S["cu_au"],d) else -1]),
 "rates":(["TLT","IEF","TIP"], lambda d,t:[-1 if up(S["tnx"],d) else 1, -1 if spy40(d) else 1]),
 "rate_eq":(["XLU","VNQ"], lambda d,t:[-1 if up(S["tnx"],d) else 1, 1 if spy40(d) else -1]),
 "usd":(["UUP"], lambda d,t:[1 if up(S["tnx"],d) else -1, -1 if spy40(d) else 1]),
 "fx":(["FXE","FXY","FXA"], lambda d,t:[-1 if up(S["usd"],d) else 1] + ([1 if spy40(d) else -1, 1 if up(S["cu_au"],d) else -1] if t=="FXA" else [-1 if up(S["tnx"],d) else 1] if t=="FXY" else [])),
 "em":(["EEM","FXI","EWZ"], lambda d,t:[-1 if up(S["usd"],d) else 1, 1 if up(S["cu_au"],d) else -1, 1 if spy40(d) else -1]),
}
G={t:(g,f) for g,(ts,f) in DRV.items() for t in ts}
def score(t,d):
    try: v=G[t][1](d,t); return np.mean(v)
    except Exception: return np.nan
rows=[]
for t in UNIV:
    w=weekly(daily(t))
    for d,r,wk in trend_trades(w): rows.append(("trend",t,d,r,score(t,d)))
    for i,s in sigs(w,ma="ma200",trend="down",entry="reversal"):
        rows.append(("support",t,w.index[i],sim(w,i,s,RULES["C B with stop under signal low"])[0],score(t,w.index[i])))
df=pd.DataFrame(rows,columns=["kind","t","d","ret","sc"])
for k in ("trend","support"):
    x=df[df.kind==k]
    for lab,m in (("drivers for (>0)",x.sc>0),("mixed (=0)",x.sc==0),("drivers against (<0)",x.sc<0)):
        y=x[m]; print(k,lab.ljust(22),"ALL",stats(y.ret),"| early",stats(y[y.d<SPLIT].ret),"| late",stats(y[y.d>=SPLIT].ret))
    for g in DRV:
        y=x[x.t.isin(DRV[g][0])]
        print("   ",g.ljust(10),"for",stats(y[y.sc>0].ret)," against",stats(y[y.sc<0].ret))
