src=open("rob.py").read();exec(src.split("if __name__")[0])
import json
r=lambda t:C(t).pct_change(fill_method=None)-RF
# fund checks: correlation of slow/fast falls + fund average by year, book test w/ 200d halving + MF, all versions
B=.5*r("^PUT")+.5*r("SPY");mf=pd.DataFrame({t:r(t) for t in("RYMFX","AQMIX","PQTIX","DBMF","KMLM","CTA")}).mean(axis=1)
nr=pd.DataFrame({t:r(t) for t in("AQMIX","PQTIX","DBMF","KMLM","CTA")}).mean(axis=1)
b=((spy.close<spy.close.rolling(200).mean())*1.);b1=b.shift(1);sw=b1.diff().abs().fillna(0)
cut=-b1*.5*B-sw*.0005
hf=-b1*.5*r("SPY")-sw*.0002     # sell MES equal to half the book's size, when below
V={"book":0*B,"mf20":.2*mf,"cut":cut,"cut+mf20":cut+.2*mf,"MES half below200":hf,"cut always 25%":-.25*B}
wk=pd.Series(spy.index.weekday==4,spy.index);bw=b.where(wk).ffill().shift(1);V["cut weekly check"]=-bw*.5*B-bw.diff().abs().fillna(0)*.0005
ma=spy.close.rolling(200).mean();hy=pd.Series(np.where(spy.close<ma*.98,1.,np.where(spy.close>ma*1.02,0.,np.nan)),spy.index).ffill().fillna(0).shift(1);V["cut 2% band"]=-hy*.5*B-hy.diff().abs().fillna(0)*.0005
for s in("1997-06-01","2007-03-01","2013-01-01"):
  print(s)
  for k,h in V.items():
    if h[s:].notna().mean()<.97:continue
    x=(B+h)[s:].dropna();z=stat(x);print(f"  {k:20s} ann{z['cagr']*100:5.1f} dd{z['dd']*100:5.0f} sh{z['sh']:.2f} r/d{z['cagr']/-z['dd']:.2f}"," ".join(f"{n}:{((1+x[a:c]).prod()-1)*100:+.0f}" for n,(a,c) in BEARS.items() if pd.Timestamp(a)>=x.index[0]))
print("switches/yr",sw.sum()/33, hy.diff().abs().sum()/33)
print("mf by regime",(mf.groupby(Q).mean()*25200).round(1).to_dict(),"no RYMFX",(nr.groupby(Q).mean()*25200).round(1).to_dict())
for n,x in(("avg",mf["2007-03":]),("avg5 2010+",nr["2010-02":])):print(n,stat(x))
dd=C("DBMF").dropna();print("mf nominal last yr",{t:round(L(t).close.iloc[-1]/L(t).close.iloc[-253]-1,3) for t in("DBMF","KMLM","CTA","SPY","GLD")})
