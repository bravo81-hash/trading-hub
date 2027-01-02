import pandas as pd,numpy as np
d=pd.read_pickle('t2.pkl');d['mo']=d.date.dt.to_period('M')
def ci(x):
    g=x.groupby('mo').net.agg(['sum','size']).to_numpy(float);r=np.random.default_rng(1);b=[(lambda s:s[:,0].sum()/s[:,1].sum())(g[r.integers(0,len(g),len(g))]) for _ in range(400)];return np.percentile(b,[2.5,97.5])
def z(x):
    if len(x)<25:return f'n{len(x)} few'
    a=ci(x);return f"n{len(x):5d} {x.net.mean():+6.2f} [{a[0]:+.1f},{a[1]:+.1f}] mid{x.mid.mean():+6.1f} won{100*(x.net>0).mean():3.0f} p5{x.net.quantile(.05):+5.0f} to21{x[x.date<'2022'].net.mean():+6.2f} 22on{x[x.date>='2022'].net.mean():+6.2f}"
print(d.t.nunique(),d.date.min(),d.date.max())
for case in('normal','tight'):
  for k in d.key.unique():
    x=d[(d.key==k)&(d.case==case)];print('==',case,k)
    for v in x['var'].unique():print('  exit',f'{v:10s}',z(x[x['var']==v]))
    b=x[x['var']=='now']
    print('   light off ',z(b[~b.light]));print('   light ON  ',z(b[b.light]));print('   S&P>50d   ',z(b[~b.m50]));print('   S&P<50d   ',z(b[b.m50])); print('   <50d, light off',z(b[b.m50&~b.light]))
    print('   curve<.9  ',z(b[b.ts<.9]));print('   .9-1      ',z(b[(b.ts>=.9)&(b.ts<1)]));print('   >=1       ',z(b[b.ts>=1]))
    if case=='normal':
        for s in b.state.unique():print('   st',f'{s:24s}',z(b[b.state==s]))
    if k in('bull_put','csp'):
        q=[0,.10,.12,.15,1] if k=='bull_put' else [0,.0115,.015,.02,1]
        for a,c in zip(q,q[1:]):print('   credit',a,c,z(b[(b.cw>=a)&(b.cw<c)]))
