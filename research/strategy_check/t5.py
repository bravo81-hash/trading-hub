"""Recorded TWS quotes only, 9 Oct - 31 Dec 2026. Open each structure every recorded day, close by its rule. Mids, and crossing each leg's recorded bid-ask."""
import sys,math,datetime as dt,sqlite3,numpy as np,pandas as pd
from collections import defaultdict
sys.path[:0]=['../../backend']
from trading_hub.review import backtest as bt
from scipy.stats import norm
con=sqlite3.connect(__import__('os').environ['HUB_DB'])
ser=lambda s:pd.Series(dict(con.execute("select date,close from index_daily where symbol=? and date>='1990'",(s,))))
spx=ser('SPX');V=ser('VIX');V3=ser('VIX3M');V9=ser('VIX9D');ts=(V/V3);fr=(V9/V)
Q={}
for sid,sym,d,spot in con.execute("select id,symbol,date,spot from snaps order by ts").fetchall():
    ch=defaultdict(dict)
    for e,dte,k,r,b,a,mid,iv,fwd,de in con.execute("select expiry,dte,strike,right,bid,ask,mid,iv,fwd,delta from quotes where snap_id=?",(sid,)):
        if iv and fwd and mid: ch[e][(k,r)]=(mid,iv,fwd,dte,(a-b) if a and b and b>0 else None)
    Q[(sym,d)]=(spot,ch)
ed=lambda e:dt.date(int(e[:4]),int(e[4:6]),int(e[6:]))
def smile(c):
    o={}
    for (k,r),(m,iv,f,dte,s) in c.items():
        o.setdefault(k,[]).append(iv)
    ks=sorted(o); f=next(iter(c.values())); 
    sp=sorted((v[0],v[4]) for v in c.values() if v[4])
    return np.array(ks),np.array([np.mean(o[k]) for k in ks]),f[2],max(f[3],.5),sp
def px(c,K,r):
    v=c.get((K,r)); ks,ivs,F,dte,sp=smile(c)
    if K<ks[0]-150 or K>ks[-1]+150: return None
    iv=float(np.interp(K,ks,ivs)); p=float(bt.put_price(F,K,dte/365,iv)); m=v[0] if v else (p if r=='P' else p+F-K)
    s=float(np.interp(m,[x[0] for x in sp],[x[1] for x in sp])) if sp else .03*m
    return m,min(s,2*m)
def kd(c,target,r):
    ks,ivs,F,dte,_=smile(c); g=np.arange(ks[0],ks[-1]+1,5.); iv=np.interp(g,ks,ivs); d=norm.cdf((np.log(F/g)+.5*iv**2*dte/365)/(iv*np.sqrt(dte/365)))
    if r=='P': d=d-1
    return float(g[int(np.argmin(abs(d-target)))])
def near(ch,d,t,tol=10,third=False):
    D=dt.date.fromisoformat(d); es=[e for e in ch if len(ch[e])>=6]
    if not es: return None
    e=min(es,key=lambda e:abs((ed(e)-D).days-t)); return e if abs((ed(e)-D).days-t)<=tol else None
R5=lambda x:round(x/5)*5.
def build(kind,S,ch,d):
    def one(t,tol=10): return near(ch,d,t,tol)
    if kind=='A14':
        e=one(49); 
        if not e: return
        k=S/7400; return [(1,'P',R5(S),e),(-2,'P',R5(S*.98),e),(1,'P',R5(S*.98-S*.02*1.35),e)]
    if kind=='F49':
        e=one(49)
        if not e: return
        a=px(ch[e],R5(S),'P');b=px(ch[e],R5(S),'C'); em=a[0]+b[0]; sh=S-em
        return [(1,'P',R5(sh+.2375*em),e),(-2,'P',R5(sh),e),(1,'P',R5(sh-.3575*em),e)]
    if kind=='BWB90':
        e=one(90,20)
        if not e: return
        k=S/7400; sh=kd(ch[e],-.3,'P'); return [(1,'P',R5(sh+75*k),e),(-2,'P',sh,e),(1,'P',R5(sh-100*k),e)]
    if kind=='BearPut':
        e=one(45)
        return e and [(1,'P',kd(ch[e],-.5,'P'),e),(-1,'P',kd(ch[e],-.25,'P'),e)]
    if kind=='BearCall':
        e=one(35)
        return e and [(-1,'C',kd(ch[e],.2,'C'),e),(1,'C',max(kd(ch[e],.05,'C'),kd(ch[e],.2,'C')+50),e)]
    if kind=='BullPut':
        e=one(35)
        return e and [(-1,'P',kd(ch[e],-.2,'P'),e),(1,'P',kd(ch[e],-.05,'P'),e)]
    if kind=='PutCal':
        a,b=one(40),one(70,15)
        if not a or not b or a>=b: return
        return [(-1,'P',R5(S),a),(1,'P',R5(S),b)]
    if kind=='PutDiag':
        a,b=one(30),one(105,20)
        if not a or not b or a>=b: return
        return [(1,'P',kd(ch[b],-.65,'P'),b),(-1,'P',kd(ch[a],-.3,'P'),a)]
    if kind=='BearFly':
        e=one(50)
        return e and [(1,'P',R5(S*.98),e),(-2,'P',R5(S*.94),e),(1,'P',R5(S*.90),e)]
def val(ch,legs):
    m=c=0
    for q,r,K,e in legs:
        if e not in ch or len(ch[e])<4: return None
        p=px(ch[e],K,r)
        if p is None: return None
        m+=q*p[0]; c+=abs(q)*p[1]/2
    return m,c
RULE={'A14':dict(tp=.07,sl=.20,t=7),'F49':dict(tp=.07,sl=.10,t=7,below=1),'BWB90':dict(tp=.10,t=21,below=1),'BearPut':dict(days=14),'BearCall':dict(cr=.5,sc=1,t=10),'BullPut':dict(cr=.5,t=7,below=1),'PutCal':dict(tp=.05,sl=.15,t=14),'PutDiag':dict(tp=.5,sl=.5,t=3),'BearFly':dict(tpd=.25,t=14)}
def go(sym,kind):
    ds=sorted(d for s,d in Q if s==sym); out=[]
    for i,d in enumerate(ds):
        S,ch=Q[(sym,d)]; legs=build(kind,S,ch,d)
        if not legs: continue
        v=val(ch,legs)
        if v is None: continue
        v0,c0=v; same=len({l[3] for l in legs})==1; g=np.arange(S*.6,S*1.4,5)
        if same: risk=v0-min(sum(q*(max(K-x,0) if r=='P' else max(x-K,0)) for q,r,K,e in legs) for x in g)
        else: risk=v0
        if risk<=0: continue
        first=min(ed(l[3]) for l in legs); X=RULE[kind]; sh=next(l[2] for l in legs if l[0]<0); last=None; done=False
        for dd in ds[i+1:]:
            s2,c2=Q[(sym,dd)]; w=val(c2,legs); D=dt.date.fromisoformat(dd); left=(first-D).days; held=(D-dt.date.fromisoformat(d)).days
            if w is None:
                if left<=0: break
                continue
            pnl=w[0]-v0; last=(pnl,w[1],held,dd)
            hit=left<=X.get('t',-99) or held>=X.get('days',999)
            if 'tp' in X: hit|=pnl>=X['tp']*risk
            if 'sl' in X: hit|=pnl<=-X['sl']*risk
            if 'tpd' in X: hit|=pnl>=X['tpd']*(sum(q*max(K-sh,0) for q,r,K,e in legs)-v0)
            if 'cr' in X: hit|=pnl>=X['cr']*-v0
            if 'sc' in X: hit|=pnl<=X['sc']*v0
            if X.get('below'): hit|=s2<sh
            if hit: done=True;break
        if last:
            com=1.36*sum(abs(l[0]) for l in legs)*2/100
            out.append((d,done,100*(last[0])/risk,100*(last[0]-c0-last[1]-com)/risk,last[2],last[3],risk,ts.get(d),fr.get(d),spx[d]/spx[:d].tail(200).mean()))
    return pd.DataFrame(out,columns='d done mid net held z risk ts fr g200'.split())
if __name__=='__main__':
    res={}
    for sym in('SPX','RUT'):
        for k in RULE:
            f=go(sym,k); res[(sym,k)]=f
            if f.empty: print(sym,k,'none');continue
            pre=f[f.d<'2026-11-05'];fa=f[(f.d>='2026-11-05')&(f.d<'2026-12-17')]; on=f[f.d>='2026-11-19']
            z=lambda x:f"n{len(x):2d} mid{x.mid.mean():+6.1f} net{x.net.mean():+6.1f} won{100*(x.net>0).mean():3.0f}% worst{x.net.min():+5.0f}" if len(x) else 'n 0'
            print(f"{sym} {k:8s} closed{int(f.done.sum()):2d} risk{f.risk.median():5.0f}| ALL {z(f)} | before 5 Nov {z(pre)} | fall 5Nov-16Dec {z(fa)}| light on(19 Nov+) {z(on)}")
            if k in('A14','PutCal'): h=f[(f.ts<.9)&(f.fr<.96)]; print('      gated',z(h))
    import pickle; pickle.dump(res,open('t5.pkl','wb'))
