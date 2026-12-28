"""The hub's index dips with interest on idle cash and a 100% cap. Also writes the CSVs bounce_adjusted.py reads."""
import sys
from pathlib import Path
R=Path(__file__).resolve().parents[2]; sys.path[:0]=[str(R/'backend'),str(R/'research/dip_bt')]
import os; from lib import *; os.chdir(DATA)
os.makedirs('adj',exist_ok=True); os.makedirs('raw',exist_ok=True); D2=D
for s in('SPY','QQQ','IWM'):
    d=D[s]; k=d.a/d.c
    pd.DataFrame({'Open':d.o*k,'High':d.h*k,'Low':d.l*k,'Close':d.a}).rename_axis('Date').to_csv(f'adj/{s}.csv'); d[['o','h','l','c']].set_axis(['Open','High','Low','Close'],axis=1).rename_axis('Date').to_csv(f'raw/{s}.csv')
for n,x in(('VIX',D['^VIX']),('VXN',D2['^VXN']),('RVX',D['^VIX']*1.25)):
    for q in('adj','raw'): x[['o','h','l','c']].set_axis(['Open','High','Low','Close'],axis=1).rename_axis('Date').to_csv(f'{q}/{n}.csv')
import dip_bt as T; T.DATA='adj'; from trading_hub.stocks import dips as DD
bars={s:T.load(s) for s in('SPY','QQQ','IWM')}; tr={s:DD.signals(d)[1] for s,d in bars.items()}
C=(('2007-01-03',None),('2007-01-03','2016-12-31'),('2017',None))
# weight-based replay from the hub's own trades, next open fills, T-bill on idle cash, cap or not
def acct(cap,rate=True,half=False):
    days=bars['SPY'].index; cash=1.;h=dict.fromkeys(bars,0.);v=1.;out=[];g=[];b={};s_={}
    for s,ts in tr.items():
        for t in ts:
            if t['buy'] is None: continue
            b.setdefault(t['buy_day'],[]).append((s,.4 if t['strict_i']==t['entry_i'] else .2))
            if t['add']: b.setdefault(t['add_day'],[]).append((s,.2))
            if t['sell']: s_.setdefault(t['sell_day'],[]).append(s)
    for d in days:
        r=irx.asof(d)/252; cash*=1+(r if cash>0 else r+.015/252) if rate else 1
        for s in s_.get(d,[]): cash+=h[s]*bars[s].Open[d]*(1-DD.COST);h[s]=0
        for s,w in b.get(d,[]):
            w=w*(.5 if half else 1); amt=min(w*v,cash) if cap else w*v
            if amt<=0: continue
            h[s]+=amt/bars[s].Open[d];cash-=amt*(1+DD.COST)
        v=cash+sum(h[s]*bars[s].Close.get(d,0) for s in h if h[s]);out.append(v);g.append(1-cash/v)
    return pd.Series(out,days).pct_change(),pd.Series(g,days)
for n,a in(('dips capped+Tbill',(True,)),('dips uncapped+Tbill, margin charged',(False,)),('dips uncapped, 0% cash',(False,False)),('half size, capped',(True,True,True))):
    r,g=acct(*a); f(n,r,C); print('  avg invested',round(g['2007':].mean(),3),'max',round(g['2007':].max(),2),'days>100%',(g['2007':]>1.001).sum(),reg(r['2007':],A['SPY'].reindex(idx).pct_change()['2007':]),'| since 2017',reg(r['2017':],A['SPY'].reindex(idx).pct_change()['2017':]))
r,g=acct(True); print([ (y,round(100*((1+r[y]).prod()-1),1)) for y in('2008','2022')], 100*((1+r['2020-02-20':'2020-03-23']).prod()-1))
