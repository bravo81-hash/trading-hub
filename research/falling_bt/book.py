from lib import *
import re
exec(open("rob.py").read().split("if __name__")[0])
import sys
r=lambda t:C(t).pct_change(fill_method=None)-RF
book=(.5*r("^PUT")+.5*r("SPY"))
mf=pd.DataFrame({t:r(t) for t in("RYMFX","AQMIX","PQTIX","DBMF","KMLM","CTA")});
mfa=mf.mean(axis=1)   # equal weight of everything that existed, incl. the poor one
sx=run("SPY",fill="close")[0].shift(1)
vs=lambda t:None
ratio=C("^VIX")/C("^VIX3M");o=L("VIXY").open.reindex(spy.index);p=(ratio>1)*1.
vx=(p*(o.shift(-2)/o.shift(-1)-1)-p.diff().abs().fillna(0)*.0015).shift(2)
b=(spy.close<spy.close.rolling(200).mean())*1.;b1=b.shift(1);cut=-b1*book*.5-b1.diff().abs().fillna(0)*.0005
sh=-b1*r("SPY")-b1.diff().abs().fillna(0)*.0002
def show(s,e):
    B=book[s:e];print(s,e)
    H={"book alone":0*B,"cut book 20% always":-.2*B,"+20% managed futures (avg fund)":.2*mfa,"+30% managed futures":.3*mfa,"+20% DBMF":.2*r("DBMF"),"+20% gold":.2*r("GLD"),"+10% MF +10% gold":.1*mfa+.1*r("GLD"),"+20% T-bonds":.2*r("TLT"),"+20% BTAL":.2*r("BTAL"),"+10% TAIL":.1*r("TAIL"),"+50% panic short (L)":.5*sx,"+5% VIXY when inverted":.05*vx,"halve book below200":cut,"+20% short SPY below200":.2*sh,"+20%MF +50% panic short":.2*mfa+.5*sx}
    for k,h in H.items():
        if h[s:e].notna().mean()<.97:continue
        x=(B+h[s:e].fillna(0));z=stat(x);w=" ".join(f"{n}:{((1+x[a:c]).prod()-1)*100:+.0f}" for n,(a,c) in BEARS.items() if pd.Timestamp(a)>=B.index[0]-pd.Timedelta(days=5))
        y=(1+x).groupby(x.index.year).prod()-1
        print(f"  {k:34s} ann{z['cagr']*100:+5.1f} dd{z['dd']*100:5.0f} sharpe{z['sh']:.2f} ret/dd {z['cagr']/-z['dd']:.2f} | {w} | worst yr {y.min()*100:.0f}")
show("2007-03-01","2026");show("2011-10-01","2026");show("2019-06-01","2026")
print("fund yearly");print(((1+mf).groupby(mf.index.year).prod()-1).mul(100).round(0).assign(avg=((1+mfa).groupby(mfa.index.year).prod()-1)*100,spy=((1+r("SPY")).groupby(spy.index.year).prod()-1)*100)["2007":].round(0).to_string() if 0 else pd.DataFrame({**{k:((1+mf[k].dropna()).groupby(mf[k].dropna().index.year).prod()-1)*100 for k in mf},"avg":((1+mfa["2007-03":]).groupby(mfa["2007-03":].index.year).prod()-1)*100,"spy":((1+r("SPY")["2007-03":]).groupby(spy["2007-03":].index.year).prod()-1)*100}).round(0).to_string())
