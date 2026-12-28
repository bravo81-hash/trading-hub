"""Gemini's and Muse's trend rules on the same days, costs and funds; as 20% of a SPY book; in A$; 1992-2006 stand-ins."""
from lib import *
M=['SPY','EFA','IEF','GLD','VNQ'];G=['SPY','EFA','IEF','TLT','GLD','DBC']
def sma(P,syms,n=10,cost=5e-4,lag=0,on=True,size='eq',tv=.2,vw=60):
    P=P[syms].dropna(); me=P.groupby(P.index.to_period('M')).tail(1); s=(me>me.rolling(n).mean()).where(me.rolling(n).mean().notna())
    s=s.dropna(); w=s.astype(float) if on else s*0+1.
    if size=='eq': w=w/len(syms)
    else:
        v=(P.pct_change().rolling(vw).std()*252**.5).loc[w.index]; w=w*(tv/len(syms))/v; w=w.div(w.sum(axis=1).clip(lower=1),axis=0)
    rf=irx.reindex(P.index).ffill()/252; pos={d:i for i,d in enumerate(P.index)}; tg={pos[d]+lag:w.loc[d].values for d in w.index}
    R=P.pct_change().fillna(0).values;F=rf.values;cur=None;out=np.full(len(P),np.nan);pend=0
    for i in range(1,len(P)):
        if i-1 in tg: n_=tg[i-1];pend=cost*np.abs(n_-(0 if cur is None else cur)).sum();cur=n_
        if cur is None: continue
        g=(cur*R[i]).sum()+(1-cur.sum())*F[i];out[i]=g-pend;pend=0;cur=cur*(1+R[i])/(1+g)
    return pd.Series(out,P.index).dropna()
P=A.reindex(idx);spy=P['SPY'].pct_change();S='2007-01-03';C=((S,None),(S,'2016-12-31'),('2017',None));cash=irx.reindex(idx).ffill()/252
V={'Gemini rule, Gemini funds':trend(P,G)[0],'Muse rule, Muse funds':sma(P,M),'Muse rule, Gemini funds':sma(P,G),'Gemini rule, Muse funds':trend(P,M)[0],
 'Muse signal, Gemini sizing, Gemini funds':sma(P,G,size='iv'),'Muse funds always held, equal':sma(P,M,on=False),'Muse funds, one day late':sma(P,M,lag=1),'Muse funds, double costs':sma(P,M,cost=1e-3),
 'both 50/50':None}
V['both 50/50']=(V['Gemini rule, Gemini funds']+V['Muse rule, Muse funds'])/2
for k,r in V.items():
    r=r[S:]; f(k,r,C); print('    vs SPY',reg(r,spy),'| 2017+',reg(r['2017':],spy))
print('Muse: trend vs always held',reg(V['Muse rule, Muse funds'][S:],V['Muse funds always held, equal'][S:]))
print('Gemini vs Muse corr',V['Gemini rule, Gemini funds'][S:].corr(V['Muse rule, Muse funds'][S:]).round(2))
f('SPY',spy,C)
for k in list(V)[:2]+['both 50/50']:
    f('80% SPY 20% '+k,.8*spy+.2*V[k],C)
f('80% SPY 20% T-bills',.8*spy+.2*cash,C); f('80% SPY 20% IEF',.8*spy+.2*P.IEF.pct_change(),C)
y=lambda x:(1+x).groupby(x.index.year).prod()-1
print((100*pd.DataFrame({k:y(V[k][S:]) for k in list(V)[:2]})).round(1).T.to_string())
aud=P['AUDUSD=X'].ffill() if 'AUDUSD=X' in P else None
for k in list(V)[:2]:
    r=(1+V[k][S:])/(1+aud.pct_change().reindex(V[k][S:].index).fillna(0))-1; f(k+' in AUD',r)
# long stand-ins 1992-2006: S&P TR, foreign, treasuries, gold, commodity
for syms in (['^SP500TR','VGTSX','VFITX','GC=F'],['^SP500TR','VFITX','VUSTX','^SPGSCI']):
    Q=A[syms].dropna(); Q=Q[Q.index.isin(A['^SP500TR'].dropna().index)]; m_=sma(Q,syms); g=trend(Q,syms)[0]; b=sma(Q,syms,on=False)
    s=str(max(m_.index[0],g.index[0]).date()); e='2006-12-31'; print(syms,s)
    f('  Muse rule',m_,((s,e),)); f('  Gemini rule',g,((s,e),)); f('  always held',b,((s,e),)); print('   Muse vs held',reg(m_[s:e],b[s:e]),' Gemini vs held',reg(g[s:e],b[s:e]))
