"""Does pricing A14 off the spot instead of the forward matter? Usage: DESK_DB=copy of desk.db python a14_forward.py SPX 45 [cost multiple]"""
import os,sys
from pathlib import Path
R_=Path(__file__).resolve().parents[2]; sys.path[:0]=[str(R_/'backend'),str(R_/'research/index_bt')]
import numpy as np,pandas as pd
from trading_hub.review import backtest as bt; import data; from common import stats,block_ci,split
D=data.load(); irx=(pd.read_pickle(os.path.join(os.environ.get('DATA','/tmp/outside'),'d.pkl'))['^IRX'].c/100).clip(lower=0); irx.index=irx.index.strftime('%Y-%m-%d'); R=irx.reindex(D['days']).ffill().fillna(0).values
Q=.015; MODE=0; orig=bt.put_price; val0=bt.value
def value(D,u,idx,expiry,K,w):
    if not MODE: return val0(D,u,idx,expiry,K,w)
    exp=np.broadcast_to(np.asarray(expiry,dtype=object),K.shape); days=np.array([[(e-D['date'][i]).days for e in exp] for i in idx],float); I=np.asarray(idx)[:,None]
    iv=bt.leg_iv(D,u,I,days,K[None,:]); T=np.maximum(days,0)/365; r=R[I]; F=D[u][I]*np.exp((r-Q)*T)
    if MODE==2: iv=bt.leg_iv(D,u,I,days,K[None,:]*np.exp(-(r-Q)*T))
    return (orig(F,K[None,:],T,iv)*np.exp(-r*T)*w).sum(axis=1),days
bt.value=value; bt.COST_SCALE=float(sys.argv[3]) if len(sys.argv)>3 else 1.
u,dte=sys.argv[1],int(sys.argv[2])
for MODE in(0,1,2):
    P=bt.a14_paths(D,u,dte,0); r=np.array([bt.exit_at(p,**bt.plan_rule(dte))[0] for p in P]); d=[p['cond']['date'] for p in P]; iv=np.array([p['cond']['ivts'] for p in P],float)
    yr=np.array([int(x[:4]) for x in d]); g=iv<.90
    ci=block_ci(r[g],[x for x,k in zip(d,g) if k])
    print(u,dte,['F=S','forward','forward+smile on forward'][MODE],f'cost x{bt.COST_SCALE}',len(r),'all %.2f'%r.mean(),'2018+ %.2f'%r[yr>=2018].mean(),'2022+ %.2f'%r[yr>=2022].mean(),'| gated n%d %.2f (%.2f..%.2f) 2018+ %.2f 2022+ %.2f'%(g.sum(),r[g].mean(),*ci,r[g&(yr>=2018)].mean(),r[g&(yr>=2022)].mean()),flush=True)
