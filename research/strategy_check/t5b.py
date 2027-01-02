import t5,pandas as pd,numpy as np
from trading_hub.review.backtest import GEOM,SKEW,_cost,COMM,SLIP,COST_SCALE
print(GEOM,COMM,SLIP)
ob=t5.build
def build(k,S,ch,d):
    if k!='A14' : return ob(k,S,ch,d)
    e=t5.near(ch,d,49)
    if not e: return
    u='SPX' if S>4500 else 'RUT'; up0,Uw,Lw=GEOM[u]; ks,ivs,F,dte,_=t5.smile(ch[e]); atm=float(np.interp(S,ks,ivs)); sd=atm*(dte/365)**.5
    K0=S*(1+up0*sd);K1=K0*(1-Uw*sd);K2=K1-S*Lw*sd; return [(1,'P',t5.R5(K0),e),(-2,'P',t5.R5(K1),e),(1,'P',t5.R5(K2),e)]
t5.build=build
n={'PutCal':2,'PutDiag':2,'BearPut':2,'BearCall':2,'BullPut':2}
for sym in('SPX','RUT'):
    for k in t5.RULE:
        f=t5.go(sym,k)
        if f.empty: continue
        leg=n.get(k,4); hub=2*(COMM*leg+SLIP[sym]*100*leg/4)/100; f['hub']=f.mid-100*hub/f.risk
        # his card: 1/day overlapping; show by phase
        z=lambda x:f"n{len(x):2d} {x.hub.mean():+6.1f}% won{100*(x.hub>0).mean():3.0f} worst{x.hub.min():+5.0f} (cross {x.net.mean():+5.0f})" if len(x) else 'n 0'
        gate=(f.ts<.9)&(f.fr<.96)
        if k in('F49','BWB90'): gate=f.ts<1
        print(f"{sym} {k:8s} risk{f.risk.median():4.0f} closed{int(f.done.sum())}| before 5Nov {z(f[f.d<'2026-11-05'])} | 5Nov-16Dec {z(f[(f.d>='2026-11-05')&(f.d<'2026-12-17')])} | light on {z(f[f.d>='2026-11-19'])} | entry rule ok {z(f[gate])}")
