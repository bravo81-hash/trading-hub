"""Muse's option trades repriced with the skew recorded on 13 SPX days (Oct 2026)."""
import sys,io,os,contextlib
MUSE=os.environ['MUSE']
from lib import *
import math
sys.argv=['x'];os.chdir(MUSE);src=open('research.py').read().split('eq,tr,rows = option_strategy("put_write"')[0]
g={'__file__':MUSE+'/research.py','__name__':'x'}
with contextlib.redirect_stdout(io.StringIO()): exec(src,g)
spy=A['SPY'].reindex(idx).pct_change()
orig=g['iv_for'];o=g['option_strategy']
def rec(S,K,vix,skew_slope=3.0,atm_divisor=None):
    a=.779*vix; z=math.log(S/K)/(a*(21/252)**.5)
    return max(a*(1+(.285 if z>0 else .195)*max(min(z,4),-3)),.03)
g['iv_for']=rec
sk=g['strike_for_delta']
print({n:round(rec(7500,sk(7500,21/252,.038,.015,.17,dl,kd),.17)/.17,3) for n,dl,kd in (('p25',.25,'put'),('p10',.1,'put'),('c25',.25,'call'))},'recorded .953 1.243 .688')
def run(n,*a,**k):
    for lab,fn in (('Muse prices',orig),('recorded skew',rec)):
        g['iv_for']=fn; r=o(*a,**k)[0].pct_change().dropna(); f(f'{n}, {lab}',r,((None,None),('2007',None),('2017',None))); print('     2007+',reg(r['2007':],spy),'| 2017+',reg(r['2017':],spy))
run('covered call 30d','covered_call',delta=.3); run('put spread 16d 5%','put_spread',delta=.16,risk_frac=.05); run('put-write ATM','put_write',delta=.5); run('iron condor','iron_condor',delta=.16,risk_frac=.05)
