"""Which switch? S&P price returns, close signal, act next close; 3bp per unit turned. Real VIX/VIX3M from Sept 2009."""
import sqlite3,numpy as np,pandas as pd
k=sqlite3.connect(__import__('os').environ['HUB_DB']);ser=lambda s:pd.Series(dict(k.execute("select date,close from index_daily where symbol=?",(s,)))).sort_index()
c=ser('SPX');c=c[c.index>='1949'];r=c.pct_change().fillna(0);v=ser('VIX').reindex(c.index).ffill(limit=3);ts=(ser('VIX')/ser('VIX3M')).reindex(c.index).ffill(limit=3)
m=lambda n:c.rolling(n).mean();g=c/m(200);f50=(c<m(50))&(m(50)<m(50).shift(10));dd=c/c.rolling(252).max()-1
def lat(on,off):
    s=False;o=[]
    for a,b in zip(on.values,off.values):
        s=(not b) if s else bool(a);o.append(s)
    return pd.Series(o,c.index)
L=lat(g<.99,g>1.01)
votes=f50.astype(int)+(dd<=-.05)+((ts>=.95)&(ts.shift(1)>=.95))+(v>=22)
caution=votes>=2; cb=(votes>=1)
stress=(dd<=-.15)|(v>=35)|((ts>=1.05)&(ts.shift(1)>=1.05)); fast=(dd<=-.10)&(c<m(50))&(ts>=.95)
red1=lat((g<.99)|(ts>=1),(g>1.01)&(ts<.92)&(g.shift(1)>1.01)&(ts.shift(1)<.92)); amber=(c<m(50))|(ts>=.90)
def five():  # answer with five stages: 1.0/0.8/0.4/0.2, dwell 3, one step down per 5 sessions, recovery steps
    st=0;dw=0;o=[]
    for i in range(len(c)):
        tgt=3 if stress.iloc[i] and(L.iloc[i] or fast.iloc[i]) else 2 if L.iloc[i] or fast.iloc[i] else 1 if caution.iloc[i] else 0
        dw+=1
        if tgt>st: st=tgt;dw=0
        elif tgt<st and dw>=5: st-=1;dw=0
        o.append(st)
    return pd.Series(o,c.index)
F=five()
P={'hold':r*0+1.,'light: half':1-.5*L,'light: all out':1-1.*L,'light: a quarter off':1-.25*L,'two cautions: half, else light half':1-.5*(L|caution),'light half + cautions -20%':1-.5*L-.2*(caution&~L),
 'below falling 50d: half':1-.5*f50,'five stages (1/.8/.4/.2)':F.map({0:1.,1:.8,2:.4,3:.2}),'three colours (1/.5/0)':pd.Series(np.where(red1,0,np.where(amber,.5,1.)),c.index),'curve>=1: half':1-.5*(ts>=1),'light + curve>=1: half':1-.5*(L|(ts>=1)),'light+5-step re-entry(+10d)':1-.5*(L.rolling(10).max()>0)}
def run(p,a,b):
    w=p.shift(1).fillna(1);x=(w*r-w.diff().abs().fillna(0)*.0003)[a:b];e=(1+x).cumprod();y=(1+x).groupby(x.index.str[:4]).prod()-1
    return 100*(e.iloc[-1]**(252/len(x))-1),100*(e/e.cummax()-1).min(),100*y.min(),int((w[a:b].diff().abs()>.01).sum()),100*(1-w[a:b].mean())
for a,b in(('1950','1989-12-31'),('1990','2026-12-31'),('2009-10','2026-12-31'),('2009-10','2017-12-31'),('2018','2026-12-31')):
    print(a,b)
    for n,p in P.items():
        if a<'2009' and any(q in n for q in('caution','stages','colours','curve')):continue
        z=run(p,a,b);print(f"  {n:38s} yr {z[0]:5.1f}%  worst fall {z[1]:5.0f}%  worst year {z[2]:4.0f}%  changes {z[3]:4d}  avg out {z[4]:3.0f}%")
print('falls: peak to trough, hold / light half / five / three')
for n,(a,b) in{'2011':('2011-04-29','2011-10-03'),'2015-16':('2015-05-21','2016-02-11'),'2018Q4':('2018-09-20','2018-12-24'),'2020':('2020-02-19','2020-03-23'),'2022':('2022-01-03','2022-10-12'),'2025':('2025-02-19','2025-04-08'),'2026':('2026-10-06','2026-12-31')}.items():
    l=L[a:b];on=l[l].index[0] if l.any() else '-'
    print(n,on,f"S&P already {100*(c[on]/c[a:].iloc[0]-1):.0f}% down when light came on" if on!='-' else '',*[f"{100*((1+(P[q].shift(1)*r)[a:b].iloc[1:]).prod()-1):.0f}" for q in('hold','light: half','five stages (1/.8/.4/.2)','three colours (1/.5/0)')])
print('light now',L.iloc[-1],'since',L[~L].index[-1],'line off',round(1.01*m(200).iloc[-1]),'votes',votes.iloc[-1],'F',F.iloc[-1],'red1',red1.iloc[-1]); L.to_pickle('L.pkl')
on=L&~L.shift(1).fillna(False);d=np.diff(np.flatnonzero(np.r_[on.values[(c.index>='1990')]]));
runs=(L!=L.shift()).cumsum();q=[(x.index[0],len(x),100*(c[x.index[-1]]/c[x.index[0]]-1)) for _,x in L.groupby(runs) if x.iloc[0] and x.index[0]>='1990'];q=pd.DataFrame(q,columns=['a','n','mv']);print(len(q),'on spells since 1990; median days',q.n.median(),'; S&P rose during',(q.mv>0).sum(),'; fell >5%',(q.mv<-5).sum(), q.mv.describe().round(1).to_dict())
