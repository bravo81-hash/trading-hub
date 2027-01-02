from t1 import *
def ladder(ps,**k):
    d={}
    for p in ps:
        n=len(p['ret']);r,h=ex(p,**k);j=int(np.argmin(abs(p['held']-h)));pr=0
        for a in range(0,j+1): d[p['d'][a]]=d.get(p['d'][a],0)+p['ret'][a]-pr;pr=p['ret'][a]
    s=pd.Series(d).sort_index().cumsum();dd=(s-s.cummax()); y=s.groupby(s.index.str[:4]).last().diff()
    return s.iloc[-1],dd.min(),dd.idxmin(),y.min(),y.idxmin()
for m in('base','corr'):
  for n in('A14 SPX 49','A14 RUT 49'):
    ps=[p for p in P[m][n] if G(p)];R='RUT' in n
    now=dict(tp=10,sl=20,reg=1.0,pace=(21,.2)) if R else dict(tp=7,sl=20,cond=.95,pace=(21,.2))
    for t,k in {'now':now,'out .95':{**now,'reg':.95},'out .97':{**now,'reg':.97},'out 1.0':{**now,'reg':1.0},'light':{**now,'lat':True}}.items():
        r=[ex(p,**k)[0] for p in ps]; a=ladder(ps,**k); print(m,n,f"{t:8s} avg{np.mean(r):+5.2f} p5{np.percentile(r,5):+5.0f} cvar10{np.sort(r)[:44].mean():+5.0f} ladder total{a[0]:+6.0f} worstDD{a[1]:+5.0f} ({a[2]}) worst yr{a[3]:+5.0f} {a[4]}")
    ps2=[p for p in ps if above50[p['date']]]; a=ladder(ps2,**now);print('   only above 50d',round(a[0]),round(a[1]),a[2])
