"""Control: classic trend entry on the same macro ETFs. Long on a weekly close above the 40-week (~200-day) with the
40-week rising; exit on a weekly close below it. Compared with the support pullback."""
import numpy as np, pandas as pd
from ltsp import daily, weekly, stats, UNIV, SPLIT, COST
def trend_trades(w):
    O,C=w.Open.to_numpy(),w.Close.to_numpy(); m=w.ma40.to_numpy(); out=[]; i=50
    while i<len(w)-2:
        if C[i]>m[i] and C[i-1]<=m[i-1] and m[i]>m[i-4]:
            e=i+1; px=O[e]; k=e
            while k<len(w)-2 and not C[k]<m[k]: k+=1
            out.append((w.index[i],(O[k+1]/px-1)*100-COST,k-e+1)); i=k+1
        else: i+=1
    return out
if __name__=="__main__":
    rows=[]
    for t in UNIV:
        w=weekly(daily(t))
        for d,r,wk in trend_trades(w): rows.append((t,d,r,wk))
    df=pd.DataFrame(rows,columns=["t","d","ret","wk"])
    print("TREND ALL",stats(df.ret),"| early",stats(df[df.d<SPLIT].ret),"| late",stats(df[df.d>=SPLIT].ret),"wk",round(df.wk.mean()))
    print("per-week mean %", round(df.ret.sum()/df.wk.sum(),3))
    print(df.groupby("t").ret.agg(["count","mean","sum"]).round(1).T.to_string())
