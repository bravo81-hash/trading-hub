import sys,pickle,numpy as np
sys.path[:0]=['../../research/index_bt','../../research/exits_bt']
import sqlite3,pandas as pd
import index_exits as X
from common import block_ci
c=sqlite3.connect(__import__('os').environ['HUB_DB'])
spx=pd.Series(dict(c.execute("select date,close from index_daily where symbol='SPX' and date>='1949'"))); ma=spx.rolling(200).mean(); g=spx/ma
on=[];s=False
for v in g:
    s = (v<1.01) if s else (v<0.99); on.append(s)
latch=pd.Series(on,index=spx.index); above=(g>=1); ma50=spx.rolling(50).mean(); above50=spx>=ma50
vix=pd.Series(dict(c.execute("select date,close from index_daily where symbol='VIX'"))); vr=vix/vix.rolling(60).max()
P={'base':pickle.load(open('exit_paths.pkl','rb')),'corr':pickle.load(open('exit_paths_fix.pkl','rb'))}
def dts(p):  # dates along path
    d0=pd.Timestamp(p['date']); return [(d0+pd.Timedelta(days=int(h))).strftime('%Y-%m-%d') for h in p['held']]
for m in P.values():
    for n,ps in m.items():
        for p in ps:
            d=dts(p); p['d']=d; p['latch']=latch.reindex(d).ffill().fillna(False).to_numpy(bool)
def ex(p,tp=None,sl=None,t=7,below=False,reg=None,cond=None,pace=None,lat=False):
    r=p['ret'];n=len(r);hit=p['dleft']<=t
    if tp is not None: hit|=r>=tp
    if sl is not None:
        h=r<=-sl
        if cond: h&=p['ivts']>=cond
        hit|=h
    if below: hit|=p['S']<p['short']
    if reg: hit|=p['ivts']>=reg
    if pace: hit|=(p['held']>=pace[0])&(r>=0)&(r<pace[1]*p['held'])
    if lat: hit|=p['latch']&~p['latch'][0]
    hit=hit.copy();hit[0]=False
    k=int(np.argmax(hit)) if hit.any() else n-1
    return r[k],max(int(p['held'][k]),1)
def row(tag,ps,**k):
    if not ps: print(tag,'none');return
    a=np.array([ex(p,**k) for p in ps]);r=a[:,0];dt=np.array([p['date'] for p in ps]);h=dt<'2018';lo,hi=block_ci(r,list(dt))
    f=lambda x:f"{x.mean():+5.2f}" if len(x) else '  -  '
    print(f"  {tag:42s} n{len(r):4d} avg {r.mean():+5.2f} [{lo:+.1f},{hi:+.1f}] 09-17 {f(r[h])} 18-26 {f(r[~h])} p5 {np.percentile(r,5):+5.0f} worst {r.min():+5.0f} win {100*(r>0).mean():.0f} d{a[:,1].mean():.0f}")
G=lambda p:X.gate(p,'gated')
if __name__=='__main__':
  for m in ('base','corr'):
    print('=====',m)
    for n in ('A14 SPX 49','A14 RUT 49'):
        ps=[p for p in P[m][n] if G(p)]; R='RUT' in n; print(n)
        now=dict(tp=10,sl=20,reg=1.0,pace=(21,.2)) if R else dict(tp=7,sl=20,cond=.95,pace=(21,.2))
        row('HUB NOW',ps,**now); row('claimed: out at .95 always',ps,**{**now,'reg':.95}); row('-20 always',ps,**{**now,'cond':None})
        row('+close when 200d light turns on',ps,**now,lat=True)
        row('entry: light off',[p for p in ps if not p['latch'][0]],**now); row('entry: light ON',[p for p in ps if p['latch'][0]],**now)
        row('entry above 50d',[p for p in ps if above50[p['date']]],**now); row('entry below 50d',[p for p in ps if not above50[p['date']]],**now)
    for n in ('Put BWB SPX 90','Put BWB SPX 60'):
        print(n); now=dict(tp=10,t=21,below='90' in n); al=P[m][n]; ps=[p for p in al if p['ivts'][0]<1]
        row('HUB NOW (<1.00)',ps,**now); row('claimed: -25 stop',ps,**now,sl=25); row('claimed: out at 1.00',ps,**now,reg=1.0); row('claimed: both',ps,**now,sl=25,reg=1.0)
        row('entry <0.95',[p for p in ps if p['ivts'][0]<.95],**now); row('entry light off',[p for p in ps if not p['latch'][0]],**now); row('entry light ON',[p for p in ps if p['latch'][0]],**now); row('+close when light turns on',ps,**now,lat=True)
    for n in ('F49 SPX','F49 RUT'):
        print(n); al=P[m][n]; ps=[p for p in al if p['ivts'][0]<1]; now=dict(tp=7,t=7,below=True,sl=10)
        row('HUB NOW (<1.00)',ps,**now); row('no -10 stop',ps,**{**now,'sl':None}); row('<0.90',[p for p in ps if p['ivts'][0]<.9],**now)
        row('VIX<70% of 60d high',[p for p in ps if vr[p['date']]<.7],**now); row('VIX>=70%',[p for p in ps if vr[p['date']]>=.7],**now)
        row('time 14',ps,**{**now,'t':14}); row('light off',[p for p in ps if not p['latch'][0]],**now); row('light ON',[p for p in ps if p['latch'][0]],**now); row('+close when light turns on',ps,**now,lat=True)
