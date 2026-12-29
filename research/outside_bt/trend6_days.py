"""S2 traded on other days of the month, as a 20% slice, and the hub's 40-week macro rule run as a portfolio."""
from lib import *
# S2: does the day of the month matter? shift the rebalance 0..20 days after month end, and hub-rule macro
P=A.reindex(idx);Q=['SPY','EFA','IEF','TLT','GLD','DBC']
o=[]
for lag in range(0,21,2):
    P2=P[Q].dropna(); r=P2.pct_change();rf=irx.reindex(P2.index).ffill()/252;cr=(1+rf).cumprod();ex=(P2/P2.shift(210)).sub(cr/cr.shift(210),axis=0);v=r.rolling(60).std()*252**.5
    w=(.2/6/v*(ex>0))[ex.notna().all(axis=1)];w=w.div(w.sum(axis=1).clip(lower=1),axis=0)
    g=w.groupby(w.index.to_period('M')).nth(min(lag,18)); W=g.reindex(P2.index).ffill().shift(1).dropna(); R=(W*r.loc[W.index]).sum(axis=1)+(1-W.sum(axis=1))*rf.loc[W.index]-W.diff().abs().sum(axis=1).fillna(0)*5e-4
    x=m(R,a='2007-02');y=m(R,a='2017'); o.append((lag,round(x['cagr'],2),round(x['sh'],2),round(x['dd'],1),round(y['sh'],2)))
print('trading day of month, cagr, sharpe, dd, sharpe since 2017'); print(*o,sep='\n')
# what does a 20% slice do to SPY / vs alternatives
spy=P['SPY'].pct_change(); c=irx.reindex(idx).ffill()/252; s2=trend(P,Q)[0]; C=(('2007-01-03',None),('2017',None))
for n,x in(('80 SPY 20 cash',c),('80 SPY 20 S2',s2),('80 SPY 20 IEF',P.IEF.pct_change()),('80 SPY 20 GLD',P.GLD.pct_change())): f(n,.8*spy+.2*x,C)
M="GLD SLV GDX PPLT CPER DBB USO UNG XLE XOP DBA DBC TLT IEF TIP UUP FXE FXY FXA EEM FXI EWZ XLU VNQ".split()
px=P[M];wk=px.resample('W-FRI').last();sm=wk.rolling(40).mean();up=(wk>sm)&(sm>sm.shift(1));out=wk<sm
st=pd.DataFrame(False,wk.index,M);cur=np.zeros(24,bool)
for i in range(len(wk)): cur=(cur&~out.values[i])|up.values[i]; st.iloc[i]=cur
for n,cap in(('hub rule, max 1/6 each',6),('hub rule, 1/24 each',24)):
    w=st.astype(float).div(st.sum(axis=1).clip(lower=cap),axis=0); w=w.reindex(idx.union(w.index)).ffill().reindex(idx).shift(1).fillna(0); R=(w*px.pct_change()).sum(axis=1)+(1-w.sum(axis=1))*c-w.diff().abs().sum(axis=1).fillna(0)*5e-4
    f(n,R,(('2007',None),('2007','2016'),('2017',None))); print('  ',reg(R['2007':],spy['2007':]),'corr S2',R.corr(s2).round(2),[(y,round(100*((1+R[y]).prod()-1),1)) for y in('2008','2020','2022')])
