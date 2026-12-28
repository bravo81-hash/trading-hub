"""Daily bars from Yahoo for the checks in docs/research/OUTSIDE_IDEAS.md, kept in DATA (not in the repo)."""
import json, os, time, urllib.request

import pandas as pd

DATA = os.environ.get('DATA', '/tmp/outside')
os.makedirs(DATA, exist_ok=True)
T="^VXN SPY QQQ IWM EFA IEF TLT GLD DBC SLV GDX PPLT CPER DBB USO UNG XLE XOP DBA TIP UUP FXE FXY FXA EEM FXI EWZ XLU VNQ DBMF KMLM CTA SPMO MTUM BIL AUDUSD=X ^IRX ^VIX ^VIX3M ^VIX9D ^GSPC ^SP500TR ^PUT VFITX VUSTX VTRIX GC=F ^SPGSCI PCRIX VGTSX".split()
D={}
for t in T:
  for k in range(4):
    try:
      u=f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(t)}?period1=-1500000000&period2=1798500000&interval=1d&events=div%2Csplits"
      j=json.load(urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=40))['chart']['result'][0]
      q=j['indicators']['quote'][0]; a=j['indicators'].get('adjclose',[{'adjclose':q['close']}])[0]['adjclose']
      d=pd.DataFrame({'o':q['open'],'h':q['high'],'l':q['low'],'c':q['close'],'a':a},index=pd.to_datetime(j['timestamp'],unit='s').tz_localize('UTC').tz_convert('America/New_York').tz_localize(None).normalize())
      D[t]=d[~d.index.duplicated(keep='last')].dropna(subset=['c']); print(t,D[t].index[0].date(),D[t].index[-1].date(),len(D[t])); break
    except Exception as e: err=e; time.sleep(3)
  else: print(t,'FAIL',err)
  time.sleep(.4)
pd.to_pickle(D, os.path.join(DATA, 'd.pkl'))
