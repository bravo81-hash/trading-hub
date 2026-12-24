import json,numpy as np,pandas as pd,warnings;warnings.filterwarnings("ignore")
def L(t):
    r=json.load(open("d/"+t.replace("^","_").replace("=","_")+".json"))["chart"]["result"][0]
    q=r["indicators"]["quote"][0];i=pd.to_datetime(np.array(r["timestamp"]),unit="s").normalize()
    d=pd.DataFrame({k:q[k] for k in("open","high","low","close")},index=i,dtype=float)
    a=r["indicators"].get("adjclose");d["adj"]=a[0]["adjclose"] if a else d.close
    d=d[~d.index.duplicated(keep="last")].dropna(subset=["close"]);f=d.adj/d.close
    for k in("open","high","low"):
        d[k]=d[k].where(d[k]>0,d.close)*f
    d["raw"]=d.close;d["close"]=d.adj;return d
def rsi(c,n):
    x=c.diff();u=x.clip(lower=0).ewm(alpha=1/n,adjust=False).mean();v=(-x.clip(upper=0)).ewm(alpha=1/n,adjust=False).mean();return 100*u/(u+v)
spy=L("SPY");RF=(L("^IRX").close/100/252).reindex(spy.index).ffill()
C=lambda t:L(t).close.reindex(spy.index).ffill(limit=3)
spr=spy.close.pct_change()
q=(1+spr).groupby(spr.index.to_period("Q")).prod()-1
lab=q.map(lambda x:"fall" if x<-.05 else("rise" if x>.05 else "side"))
Q=pd.Series(spr.index.to_period("Q").map(lab),index=spr.index)
BEARS={"00-02":("2000-09-01","2002-10-09"),"07-09":("2007-10-09","2009-03-09"),"2011":("2011-07-07","2011-10-03"),"18Q4":("2018-09-20","2018-12-24"),"2020":("2020-02-19","2020-03-23"),"2022":("2022-01-03","2022-10-12"),"2025":("2025-02-19","2025-04-08")}
def stat(x,rng=None):
    x=x.dropna()
    if rng:x=x[rng[0]:rng[1]]
    if len(x)<30:return None
    y=len(x)/252;e=(1+x).cumprod();return dict(cagr=e.iloc[-1]**(1/y)-1,dd=(e/e.cummax()-1).min(),sh=x.mean()/(x.std()+1e-12)*252**.5,t=x.mean()/(x.std()+1e-12)*len(x)**.5)
def row(nm,x,extra=""):
    """x = daily EXCESS return after costs"""
    x=x.dropna();a,tr,te=stat(x),stat(x,("1990","2012-12-31")),stat(x,("2013","2027"))
    f=lambda s:"   --            " if s is None else f"{s['cagr']*100:+5.1f} t{s['t']:+4.1f} dd{s['dd']*100:4.0f}"
    g=x.groupby(Q.reindex(x.index)).mean()*252*100
    b=" ".join(f"{k}:{((1+x[s:e]).prod()-1)*100:+.0f}" for k,(s,e) in BEARS.items() if len(x[s:e])>10 and x.index[0]<=pd.Timestamp(s))
    print(f"{nm:34s} ALL {f(a)} | ≤12 {f(tr)} | 13+ {f(te)} | fall {g.get('fall',np.nan):+5.0f} side {g.get('side',np.nan):+4.0f} rise {g.get('rise',np.nan):+4.0f} | {b} {extra}")
