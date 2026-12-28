"""Muse's option models against real records: PUT index, covered-call funds, recorded SPX quotes."""
import sys,os,json,urllib.request
MUSE=os.environ['MUSE']     # unpacked results zip of Muse's Part 1: research.py and results/
from lib import *
import sqlite3
def y(t):
    u=f"https://query1.finance.yahoo.com/v8/finance/chart/{t}?period1=0&period2=1798500000&interval=1d&events=div%2Csplits"
    j=json.load(urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'})))['chart']['result'][0]
    s=pd.Series(j['indicators']['adjclose'][0]['adjclose'],pd.to_datetime(j['timestamp'],unit='s').tz_localize('UTC').tz_convert('America/New_York').tz_localize(None).normalize()); return s[~s.index.duplicated()].dropna()
E_=pd.read_csv(MUSE+'/results/equities.csv',index_col=0,parse_dates=True); spy=A['SPY'].reindex(idx).pct_change()
pw=E_['Put-write ATM monthly (modelled)'].dropna().pct_change(); cc=E_['Covered call 30d monthly (modelled)'].dropna().pct_change(); ps=E_['Put credit spread 16d monthly risk5% (modelled)'].dropna().pct_change()
put=A['^PUT'].dropna().pct_change()
for a,b in ((None,None),('2007',None),('2017',None)):
    print('---',a)
    for n,r in (('Muse put-write model',pw),('real PUT index',put['2000':]),('Muse covered call 30d model',cc),('Muse put spread 5%',ps),('SPY',spy['2000':])):
        r=r[a:b]; f(n,r); print('    ',reg(r,spy))
sys.argv=['x']; os.chdir(MUSE)
import io,contextlib,re
src=open('research.py').read().split('eq,tr,rows = option_strategy("put_write"')[0]
g={'__file__':MUSE+'/research.py','__name__':'x'}
with contextlib.redirect_stdout(io.StringIO()): exec(src,g)
r50=g['option_strategy']('covered_call',delta=.5)[0].pct_change()
for t,fee in (('PBP',.0049),('XYLD',.006)):
    p=y(t).pct_change().dropna(); s=str(p.index[0].date())
    print('---',t,'from',s); f(t+' real fund, fee added back',p+fee/252); f('Muse model, 50 delta call',r50[s:]); f('Muse 30 delta',cc[s:]); f('SPY',spy[s:]); print('  fund',reg(p+fee/252,spy),'| model50',reg(r50[s:],spy),'| model30',reg(cc[s:],spy))
c=sqlite3.connect(os.environ['DESK_DB'])
q=pd.read_sql("select s.date d,e.dte,e.atm_iv a,e.p25_iv p,e.p10_iv p10,e.c25_iv c,s.spot from expiry_summary e join snaps s on s.id=e.snap_id where s.symbol='SPX' and e.dte between 15 and 50 and e.p25_iv is not null",c)
rows=[]
for d,x in q.groupby('d'):
    x=x.groupby('dte').mean(numeric_only=True).reset_index(); v=A['^VIX'].get(pd.Timestamp(d)); k=100 if x.a.max()<3 else 1
    rows.append([d,v]+[np.interp(30,x.dte,x[z])*k/v for z in ('a','p','p10','c')])
R=pd.DataFrame(rows,columns=['d','vix','atm','p25','p10','c25']); print(R.round(3).to_string()); print(R.mean(numeric_only=True).round(3).to_string())
from math import log
iv=g['iv_for']; sk=g['strike_for_delta']
for v in (.17,.2):
    print('model/VIX at',v,{n:round(iv(7500,sk(7500,21/252,.038,.015,v,dl,kd),v)/v,3) for n,dl,kd in (('atm',.5,'put'),('p25',.25,'put'),('p16',.16,'put'),('p10',.1,'put'),('c25',.25,'call'),('c30',.3,'call'))})
