"""Shares setups (own simple versions) by market state at entry. 78 names 2018-2026; exits: 3 ATR stop, or close under 50-day."""
import glob,numpy as np,pandas as pd
L=pd.read_pickle('L.pkl');L.index=pd.to_datetime(L.index)
import sqlite3
k=sqlite3.connect(__import__('os').environ['HUB_DB']);c=pd.Series(dict(k.execute("select date,close from index_daily where symbol='SPX' and date>='2015'")));c.index=pd.to_datetime(c.index);b50=c<c.rolling(50).mean()
out=[]
for p in glob.glob('stk/*.parquet'):
    d=pd.read_parquet(p);d=d[d.Volume>0];C,H,Lo,O,V=(d[x] for x in('Close','High','Low','Open','Volume'));m=C.rolling(50).mean();m2=C.rolling(200).mean();av=V.rolling(50).mean()
    atr=pd.concat([H-Lo,(H-C.shift()).abs(),(Lo-C.shift()).abs()],axis=1).max(axis=1).rolling(20).mean()
    sig={'breakout':(C>C.shift(1).rolling(126).max())&(V>1.5*av),'50-day reclaim':(C>m)&(C.shift(1)<m.shift(1))&(V>1.3*av)&(C>m2*.9)}
    wk=m.notna()&(C>m)&(pd.Series(range(len(d)),d.index)%10==0);sig['any day over 50d']=wk
    a=d[['Open','Low','Close']].to_numpy();mm=m.to_numpy();at=atr.to_numpy();ix=d.index
    lon=L.reindex(ix,method='ffill').to_numpy();lb=b50.reindex(ix,method='ffill').to_numpy()
    for n,s in sig.items():
        free=0
        for i in np.flatnonzero(s.to_numpy()):
            if i<220 or i<free or i+2>=len(d):continue
            e=a[i+1,0];st=e-3*at[i];j=i+1;x=None
            while j<len(d)-1:
                if a[j,1]<=st: x=min(st,a[j,0]);break
                if a[j,2]<mm[j]: x=a[j+1,0];j+=1;break
                j+=1
            if x is None: x=a[j,2]
            free=j;out.append((n,ix[i],bool(lon[i]),bool(lb[i]),100*(x/e-1)-.1,j-i))
f=pd.DataFrame(out,columns='s d on b r n'.split());f['mo']=f.d.dt.to_period('M')
def z(x):
    if len(x)<20:return 'few'
    g=x.groupby('mo').r.agg(['sum','size']).to_numpy(float);q=np.random.default_rng(1);b=[(lambda s:s[:,0].sum()/s[:,1].sum())(g[q.integers(0,len(g),len(g))]) for _ in range(400)];a=np.percentile(b,[2.5,97.5])
    return f"n{len(x):5d} {x.r.mean():+5.2f}% [{a[0]:+.1f},{a[1]:+.1f}] won{100*(x.r>0).mean():3.0f} p5{x.r.quantile(.05):+4.0f} to21{x[x.d<'2022'].r.mean():+5.2f} 22on{x[x.d>='2022'].r.mean():+5.2f}"
for n,x in f.groupby('s'):
    print(n);print('  all      ',z(x));print('  light off',z(x[~x.on]));print('  light ON ',z(x[x.on]));print('  S&P>50d  ',z(x[~x.b]));print('  S&P<50d  ',z(x[x.b]))
