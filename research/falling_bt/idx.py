from lib import *
vix=C("^VIX");v3=C("^VIX3M");ratio=vix/v3;hyg=C("HYG")/C("IEF")
def hold(ent,ex,maxd=None):
    e,x=ent.fillna(False).values,ex.fillna(False).values;p=np.zeros(len(e));on=0;n=0
    for i in range(len(e)):
        if on:
            n+=1
            if x[i] or(maxd and n>=maxd):on=0
        elif e[i] and not x[i]:on=1;n=0
        p[i]=on
    return pd.Series(p,index=ent.index)
print(q.map(lambda x:"fall" if x<-.05 else("rise" if x>.05 else "side")).value_counts().to_dict())
def sigs(d):
    c=d.close;m=lambda n:c.rolling(n).mean();b=c<m(200);r2=rsi(c,2)
    r=ratio.reindex(c.index);h=hyg.reindex(c.index);m12=c/c.shift(252)-1
    pull=(c.shift(1)>m(20).shift(1)*.995)
    yield"A below200&50 falling",(b&(m(50)<m(50).shift(10))).astype(float)
    yield"B 50<200 & c<50",((m(50)<m(200))&(c<m(50))).astype(float)
    yield"C 20d low, below200, x10d high",hold(b&(c<=c.rolling(20).min()),c>=c.rolling(10).max())
    yield"D 50d low, x20d high",hold(c<=c.rolling(50).min(),c>=c.rolling(20).max())
    yield"E 12m mom <0 (monthly)",(m12<0).groupby(c.index.to_period("M")).transform("last").shift(21).fillna(False).astype(float) if 0 else (m12<0).where(c.index.to_series().dt.month!=c.index.to_series().shift(-1).dt.month).ffill().fillna(False).astype(float)
    yield"F VIX/VIX3M>1",(r>1).astype(float).where(r.notna())
    yield"G VIX/VIX3M>1 & below200",((r>1)&b).astype(float).where(r.notna())
    yield"H failed rally to 20d, below200",hold(b&(m(50)<m(200))&pull&(c<d.low.shift(1)),(c<=c.rolling(20).min())|(c>m(50)),15)
    yield"I -1.5% day, below 50&200, 5d",hold(b&(c<m(50))&(c.pct_change()<-.015),c<0,5)
    yield"J credit<100d & below200",((h<h.rolling(100).mean())&b).astype(float).where(h.rolling(100).mean().notna())
    yield"K first close <200d, 20d",hold(b&(c.shift(1)>m(200).shift(1)),c>m(200),20)
    yield"L G but not after RSI2<10",((r>1)&b&(r2>25)).astype(float).where(r.notna())
for t in("SPY","QQQ","IWM"):
    d=L(t);o=d.open;rf=RF.reindex(d.index).ffill()
    oo=o.shift(-2)/o.shift(-1)-1          # held from next open to the one after
    cc=d.close.shift(-1)/d.close-1
    print("==",t)
    for nm,p in sigs(d):
        for fill,rr in(("open",oo),("close",cc)):
            if fill=="close" and t!="SPY":continue
            turn=p.diff().abs().fillna(0)
            x=-p*(rr-rf)-turn*.0004
            row(f"{nm} [{fill}]",x[p.notna()],f"in{p.mean()*100:.0f}% n{int(turn.sum()/2)}")
print("== long VIX futures ETF (VIXY) real prices")
d=L("VIXY");o=d.open;oo=o.shift(-2)/o.shift(-1)-1;s=spy.reindex(d.index);r=ratio.reindex(d.index);b=s.close<s.close.rolling(200).mean() 
b=(spy.close<spy.close.rolling(200).mean()).reindex(d.index)
for nm,p in{"always":r*0+1,"ratio>1":(r>1)*1.,"ratio>.95 rising":((r>.95)&(r>r.shift(1)))*1.,"ratio crosses .92 up,5d":hold((r>.92)&(r.shift(1)<=.92),r<0,5),"below200&ratio>.95":(b&(r>.95))*1.}.items():
    row("VIXY 25% "+nm,.25*(p*oo-p.diff().abs().fillna(0)*.0015),f"in{p.mean()*100:.0f}%")
