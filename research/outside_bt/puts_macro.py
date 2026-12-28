"""Gemini S3 against real put-writing results (CBOE PUT), the macro ETFs, managed futures paid from the account, SPMO."""
from lib import *
S='2007-01-03';P=A.reindex(idx); spy=P['SPY'].pct_change(); c=irx.reindex(idx).ffill()/252
C=((S,None),(S,'2016-12-31'),('2017',None))
put=A['^PUT'].reindex(idx).ffill().pct_change(); f('PUT index (real prices)',put,C); print(reg(put[S:],spy[S:])); k=put[S:].std()/spy[S:].std(); f(f'constant {k:.2f} SPY',k*spy+(1-k)*c,C)
f('PUT 1997-2006',put,(('1997','2006'),)); f('SPY',spy,(('1997','2006'),))
for y in('2008','2020','2022'): print(y,'PUT',round(100*((1+put[y]).prod()-1),1),'SPY',round(100*((1+spy[y]).prod()-1),1))
print('mar20',100*((1+put['2020-02-20':'2020-03-23']).prod()-1),'feb18',100*((1+put['2018-02-01':'2018-02-09']).prod()-1),'dd08-09',m(put,a='2007-06',b='2009-12'))
# macro 40w
M="GLD SLV GDX PPLT CPER DBB USO UNG XLE XOP DBA DBC TLT IEF TIP UUP FXE FXY FXA EEM FXI EWZ XLU VNQ".split()
px=P[M]; wk=px.resample('W-FRI').last(); sm=wk.rolling(40,min_periods=40).mean(); sg=(wk>sm)&(sm>sm.shift(1))
def mac(sg,invvol=False,lagd=1):
    if invvol:
        v=px.pct_change().rolling(60).std().resample('W-FRI').last()*252**.5; w=(sg*(.2/6)/v).fillna(0); w=w.div(w.sum(axis=1).clip(lower=1),axis=0)
    else: w=sg.astype(float).div(sg.sum(axis=1).clip(lower=6),axis=0)
    w=w.reindex(idx.union(w.index)).ffill().reindex(idx).shift(lagd).fillna(0); r=px.pct_change()
    return (w*r).sum(axis=1)+(1-w.sum(axis=1))*c-w.diff().abs().sum(axis=1).fillna(0)*5e-4
f('Macro 40w, all as listed',mac(sg),C)
av=[t for t in M if px[t].dropna().index[0]<=pd.Timestamp('2008-01-01')]; sg2=sg.copy(); sg2[[t for t in M if t not in av]]=False; r=mac(sg2); f(f'Gemini version ({len(av)} ETFs)',r,C); f(' same, inverse vol',mac(sg,True),C)
pp=px.notna(); ew=(px.pct_change()*(1)).mean(axis=1); f(' all 24 held, equal',ew,C)
for y in('2008','2022'): print(y,round(100*((1+r[y]).prod()-1),1))
print('mar20',100*((1+r['2020-02-20':'2020-03-23']).prod()-1))
# exit rule per hub is price below avg only; entry needs rising
# managed futures
mf=P[['DBMF','KMLM','CTA']].dropna().pct_change().dropna().mean(axis=1); a=mf.index[0]; f('MF slice live',mf,((a,None),)); f('SPY same',spy,((a,None),)); print('corr',mf.corr(spy)); print('2022 from',a, 100*((1+mf['2022']).prod()-1))
s2=trend(P,['SPY','EFA','IEF','TLT','GLD','DBC'])[0]; print('MF v S2 corr',mf.corr(s2)); f('S2 same dates',s2,((a,None),))
for n,b in(('90/10',.9*spy+.1*mf),('90 SPY/10 cash',.9*spy+.1*c),('90/10 S2',.9*spy+.1*s2)): f(n,b,((a,None),))
f('SPMO since Nov 2015',P['SPMO'].pct_change(),(('2015-11',None),)); f('SPY',spy,(('2015-11',None),)); print(reg(P['SPMO'].pct_change()['2015-11':],spy))
