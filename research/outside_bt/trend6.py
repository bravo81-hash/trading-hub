"""Gemini S2: the six-fund trend rule, against the same funds without the trend and on earlier years."""
from lib import *
S='2007-01-03';C=((S,None),(S,'2016-12-31'),('2017',None)); Q=['SPY','EFA','IEF','TLT','GLD','DBC']; spy=A['SPY'].reindex(idx).pct_change()
P=A.reindex(idx)
r,w=trend(P,Q); print('start',r.index[0]); f('S2',r,C); f('S2 one day late',trend(P,Q,lag=1)[0],C); f('S2 2x',trend(P,Q,cost=1e-3)[0],C)
print(' vs SPY',reg(r,spy),'| avg invested',w.sum(axis=1).mean().round(2),w.mean().round(3).to_dict())
b,_=trend(P,Q,on=False); f('same 6, inv-vol, no trend',b,C); print('  trend vs no trend',reg(r,b))
q,_=trend(P,Q,on=False,alloc='eq'); f('same 6, equal, no trend',q,C)
e,_=trend(P,Q,alloc='eq'); f('same 6, equal, trend',e,C)
c=irx.reindex(idx).ffill()/252; f('60/40 SPY/IEF daily',.6*spy+.4*P['IEF'].pct_change(),C)
k=r.std()/spy[r.index].std(); f(f'constant {k:.2f} SPY+cash (same vol)',k*spy+(1-k)*c,C)
alt=['SPY','QQQ','TLT','GLD','DBC','UUP']; f('other list in Gemini part 2',trend(P,alt)[0],((S,None),('2017',None)))
for lb in(120,180,252): 
  for tv in(.15,.25): f(f' lb{lb} tv{tv}',trend(P,Q,lb=lb,tv=tv)[0],C)
y=lambda x:(1+x).groupby(x.index.year).prod()-1
print((100*pd.DataFrame({'s2':y(r),'notrend':y(b),'spy':y(spy[S:])})).round(1).T.to_string())
d=spy[S:]< -.01; x=pd.concat([spy,r],axis=1).dropna(); x.columns=['spy','s2']; z=x[x.spy<-.01]; print('days SPY<-1%',len(z),'mean spy',100*z.spy.mean(),'mean s2',100*z.s2.mean(),'corr',z.corr().iloc[0,1],'full corr',x.corr().iloc[0,1])
mm=(1+x).groupby(x.index.to_period('M')).prod()-1; z=mm.nsmallest(12,'spy'); print('12 worst SPY months: mean',100*z.mean().round(4).values)
for n,rr in(('2018-02',r['2018-02-01':'2018-02-09']),('cov',r['2020-02-20':'2020-03-23'])): print(n,100*((1+rr).prod()-1))
print('--- before: index funds stand-in (VFINX=S&P TR, VTRIX/VGTSX intl, VFITX, VUSTX, gold fut, commodity index)')
B=pd.DataFrame({'SPY':A['^SP500TR'],'EFA':A['VTRIX'],'IEF':A['VFITX'],'TLT':A['VUSTX'],'DBC':A['^SPGSCI']}).loc['1991-10-28':'2007-01-03'].ffill().dropna()
r0,_=trend(B,list(B)); n0,_=trend(B,list(B),on=False); C0=((r0.index[0],None),); print(r0.index[0]); f('5 assets, no gold: trend',r0,C0); f('  no trend',n0,C0); f('  S&P',B.SPY.pct_change(),C0); print(reg(r0,n0))
print('--- combos since 2007'); 
from lib import volman
s1=volman(P['SPY'],.14,1)[0]; f('60 S1A/40 S2',.6*s1+.4*r,C); f('60 SPY/40 S2',.6*spy+.4*r,C); 
k=(.6*s1+.4*r)[S:].std()/spy[S:].std(); f(f'constant {k:.2f} SPY',k*spy+(1-k)*c,C)
# hub rotation
def rot(P,syms,k=3,cost=5e-4):
    P=P[syms].dropna(); rf=irx.reindex(P.index).ffill()/252; cr=(1+rf).cumprod(); g=lambda n:P/P.shift(n)-1; sc=(g(63)+g(126)+g(252))/3; cs=sum(cr/cr.shift(n)-1 for n in(63,126,252))/3
    w=((sc.rank(axis=1,ascending=False)<=k)&sc.gt(cs,axis=0)).astype(float)/k; w=w[sc.notna().all(axis=1)]
    me=w.groupby(w.index.to_period('M')).tail(1).reindex(P.index,method='ffill').shift(1).fillna(0); R=P.pct_change().fillna(0)
    return ((me*R).sum(axis=1)+(1-me.sum(axis=1))*rf-me.diff().abs().sum(axis=1).fillna(0)*cost)
f('rotation top3 of 6 same list',rot(P,Q)[S:],C)
# AUD
fx=A['AUDUSD=X'].reindex(idx).ffill(); fr=(1/fx).pct_change()
s=S
f('In AUD: SPY',((1+spy)*(1+fr)-1),C); f('In AUD: S1A',((1+s1)*(1+fr)-1),C); f('In AUD: S2',((1+r)*(1+fr)-1),C)
