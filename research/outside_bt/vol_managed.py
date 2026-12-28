"""Gemini S1: volatility-managed SPY, in its own window and on years it never looked at."""
from lib import *
S='2007-01-03';C=((S,None),(S,'2016-12-31'),('2017',None)); p=A['SPY'].reindex(idx); spy=p.pct_change()
print('full | 07-16 | 17-26'); f('SPY',spy,C); cash=irx.reindex(idx).ffill()/252
print('cash cagr',100*((1+cash[S:]).prod()**(252/len(cash[S:]))-1))
for n,t,c in(('S1A',.14,1),('S1B',.16,1.5)):
    r,w,k=volman(p,t,c); f(n,r,C); f(n+' 2x cost',volman(p,t,c,cost=1e-3)[0],C); f(n+' one day late',volman(p,t,c,lag=1)[0],C)
    print('  avg w',w[S:].mean().round(3),reg(r[S:],spy[S:]), 'yr>=17',reg(r['2017':],spy['2017':]))
    a=w[S:].mean(); st=a*spy+(1-a)*cash-max(a-1,0)*.015/252; f(f'  constant {a:.2f} SPY + cash',st,C)
    # same vol constant
    k2=r[S:].std()/spy[S:].std(); st=k2*spy+(1-k2)*cash; f(f'  constant {k2:.2f} SPY (same vol)',st,C)
    for y in('2008','2020','2022'): print('  ',y,round(100*((1+r[y]).prod()-1),1),end='')
    for a_,b_ in(('2018-02-01','2018-02-09'),('2020-02-20','2020-03-23')): print('  ',b_,round(100*((1+r[a_:b_]).prod()-1),1),end='')
    print()
def onoff(p,band=.01,cost=5e-4):
    s=p.rolling(200).mean();o=np.zeros(len(p));cur=0;out=[]
    for a,b in zip(p.values,s.values):
        if a>b*(1+band):cur=1
        elif a<b*(1-band):cur=0
        out.append(cur)
    w=pd.Series(out,p.index).shift(1).fillna(0);cf=irx.reindex(p.index).ffill()/252
    return w*p.pct_change()+(1-w)*cf-w.diff().abs().fillna(0)*cost
f('200d on/off 1% band',onoff(p),C); f('200d, half out when below',.5*onoff(p)+.5*spy,C)
print('--- before the test window: never seen by Gemini')
tr=A['^SP500TR'].dropna(); C2=(('1989','2006-12-31'),('1989','1999-12-31'),('2000','2006-12-31'))
f('S&P TR',tr.pct_change(),C2)
for n,t,c in(('S1A',.14,1),('S1B',.16,1.5)):
    r,w,_=volman(tr,t,c); f(n,r,C2); print('  ',reg(r['1989':'2006'],tr.pct_change()['1989':'2006'])); a=w['1989':'2006'].mean(); cf=irx.reindex(tr.index).ffill()/252
    f(f'  constant {a:.2f}',a*tr.pct_change()+(1-a)*cf,C2)
f('200d on/off',onoff(tr),C2)
g=A['^GSPC'].dropna()['1960':]; C3=(('1962','1988'),('1962',None))
print('S&P price only 1962-'); f('S&P',g.pct_change(),C3); r,w,_=volman(g,.14,1); f('S1A',r,C3); print(reg(r['1962':'1988'],g.pct_change()['1962':'1988'])); 
r,w,_=volman(g,.16,1.5); f('S1B',r,C3); print(reg(r['1962':'1988'],g.pct_change()['1962':'1988']))
print('years S1A beats SPY'); r=volman(p,.14,1)[0][S:]; y=lambda x:(1+x).groupby(x.index.year).prod()-1; d=y(r)-y(spy[S:]); print((d>0).sum(),len(d)); print((100*pd.DataFrame({'spy':y(spy[S:]),'s1a':y(r)})).round(1).T.to_string())
print('rebalances', volman(p[S:],.14,1)[2],volman(p[S:],.16,1.5)[2])
