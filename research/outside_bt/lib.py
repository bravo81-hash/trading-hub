"""Shared pieces: volatility-managed SPY, the six-fund trend rule, yearly figures (a year, swing, Sharpe over T-bills, worst
fall) and a monthly regression on SPY with Newey-West errors. A signal at a close earns from that close on; `lag=1` is a day late."""
import os

import numpy as np
import pandas as pd

DATA = os.environ.get('DATA', '/tmp/outside')
D=pd.read_pickle(os.path.join(DATA, 'd.pkl'))
A=pd.DataFrame({k:v['a'] for k,v in D.items()}).sort_index()
idx=D['SPY'].index
irx=(A['^IRX'].ffill()/100-.0015).clip(lower=0)
def m(r,rf=None,a=None,b=None):
    r=r[a:b].dropna(); f=irx.reindex(r.index).ffill()/252 if rf is None else rf.reindex(r.index)
    e=(1+r).cumprod(); y=len(r)/252; x=r-f
    return dict(cagr=100*(e.iloc[-1]**(1/y)-1),vol=100*r.std()*252**.5,sh=x.mean()/x.std()*252**.5,dd=100*(e/e.cummax().clip(lower=1)-1).min())
def f(n,r,cuts=((None,None),)):
    print(f'{n:44s}',' | '.join('{cagr:6.2f} vol{vol:5.1f} sh{sh:5.2f} dd{dd:6.1f}'.format(**m(r,a=a,b=b)) for a,b in cuts))
def volman(p,tgt,cap,lb=20,band=.1,cost=5e-4,spread=.015,lag=0,start=None):
    r=p.pct_change(); s=r.rolling(lb).std()*252**.5; w=(tgt/s).clip(upper=cap)
    if lag: w=w.shift(lag)
    rf=irx.reindex(p.index).ffill()/252; out=np.zeros(len(p)); W=np.zeros(len(p)); cur=np.nan; n=0
    R=r.values; T=w.values; F=rf.values
    for i in range(1,len(p)):
        if np.isnan(T[i-1]): continue
        c=0
        if np.isnan(cur) or abs(T[i-1]-cur)>=band:
            c=cost*abs(T[i-1]-(0 if np.isnan(cur) else cur)); cur=T[i-1]; n+=1
        out[i]=cur*R[i]+(1-cur)*F[i]-max(cur-1,0)*spread/252-c; W[i]=cur
        cur=cur*(1+R[i])/(1+cur*R[i]+(1-cur)*F[i])
    o=pd.Series(out,p.index); w=pd.Series(W,p.index)
    return (o[start:],w[start:],n)
def trend(P,syms,lb=210,tv=.2,vw=60,cost=5e-4,on=True,signal=None,lag=0,alloc='iv'):
    P=P[syms].dropna(); r=P.pct_change(); rf=irx.reindex(P.index).ffill()/252
    cr=(1+rf).cumprod(); ex=(P/P.shift(lb)).sub(cr/cr.shift(lb),axis=0); v=r.rolling(vw).std()*252**.5
    w=(tv/len(syms))/v
    if alloc=='eq': w=w*0+1/len(syms)
    if on: w=w*(ex>0)
    w=w[ex.notna().all(axis=1)]
    tot=w.sum(axis=1); w=w.div(tot.clip(lower=1),axis=0)
    me=w.groupby(w.index.to_period('M')).tail(1)
    pos={d:i for i,d in enumerate(P.index)}; tg={pos[d]+lag:me.loc[d].values for d in me.index}
    R=r.fillna(0).values;F=rf.values; cur=None; out=np.full(len(P),np.nan); W=np.full((len(P),len(syms)),np.nan)
    pend=0
    for i in range(1,len(P)):
        if i-1 in tg:
            n=tg[i-1]; pend=cost*np.abs(n-(0 if cur is None else cur)).sum(); cur=n
        if cur is None: continue
        g=(cur*R[i]).sum()+(1-cur.sum())*F[i]; out[i]=g-pend; pend=0; W[i]=cur
        cur=cur*(1+R[i])/(1+g)
    return pd.Series(out,P.index).dropna(),pd.DataFrame(W,P.index,syms).dropna()
def reg(y,x):
    d=pd.concat([y,x],axis=1).dropna(); f0=irx.reindex(d.index).ffill()/252
    mth=lambda s:(1+s).groupby(s.index.to_period('M')).prod()-1
    fm=mth(f0); Y=(mth(d.iloc[:,0])-fm).values; X=(mth(d.iloc[:,1])-fm).values
    Z=np.c_[np.ones(len(X)),X]; b=np.linalg.lstsq(Z,Y,rcond=None)[0]; e=Y-Z@b
    # Newey-West 6
    S=(Z*e[:,None]).T@(Z*e[:,None])
    for L in range(1,7):
        G=(Z[L:]*e[L:,None]).T@(Z[:-L]*e[:-L,None]); S+=(1-L/7)*(G+G.T)
    I=np.linalg.inv(Z.T@Z); V=I@S@I
    return f'beta {b[1]:.2f} alpha {1200*b[0]:+.2f}%/yr t={b[0]/V[0,0]**.5:.2f}'
