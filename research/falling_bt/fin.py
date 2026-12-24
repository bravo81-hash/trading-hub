src=open("last.py").read().split("V={")[0];exec(src)
ma=spy.close.rolling(200).mean()
band=pd.Series(np.where(spy.close<ma*.98,1.,np.where(spy.close>ma*1.02,0.,np.nan)),spy.index).ffill().fillna(0);B1=band.shift(1)
f=lambda p,k:-p*k*r("SPY")-p.diff().abs().fillna(0)*.0004*k
for s in("1997-06-01","2013-01-01"):
  for k in(.25,.5,.75):
    for n,p in(("plain",b1),("band",B1)):
      x=(B+f(p,k))[s:].dropna();z=stat(x);print(s,k,n,f"ann{z['cagr']*100:.1f} dd{z['dd']*100:.0f} r/d{z['cagr']/-z['dd']:.2f}"," ".join(f"{q_}:{((1+x[a:c]).prod()-1)*100:+.0f}" for q_,(a,c) in BEARS.items() if pd.Timestamp(a)>=x.index[0]))
print("hedge alone plain/band");row("plain",f(b1,1.));row("band",f(B1,1.))
print("band now",band.iloc[-1],"trigger level",ma.iloc[-1]*.98,"trips/yr",band["1997":].diff().abs().sum()/2/29.5,"plain",b["1997":].diff().abs().sum()/2/29.5,"share",band["1997":].mean(),b["1997":].mean())
g=L("^GSPC")["1970":].close;rf=(L("^IRX").close/100/252).reindex(g.index).ffill();m2=g.rolling(200).mean();gr=g.pct_change()+.03/252-rf
p=pd.Series(np.where(g<m2*.98,1.,np.where(g>m2*1.02,0.,np.nan)),g.index).ffill().fillna(0).shift(1);pp=((g<m2)*1.).shift(1)
for nm,h in(("hold",0*gr),("half hedge plain",f"x"),("band","y")):
  h=0*gr if nm=="hold" else -(pp if h=="x" else p)*.5*gr-(pp if h=="x" else p).diff().abs()*.0002
  x=(gr+h)["1971":"1996"].dropna();z=stat(x);print("1971-96 SPX",nm,{k:round(v,3) for k,v in z.items()},{n:round(((1+x[a:c]).prod()-1)*100) for n,(a,c) in {"73-74":("1973-01-11","1974-10-03"),"80-82":("1980-11-28","1982-08-12"),"87":("1987-08-25","1987-12-04"),"90":("1990-07-16","1990-10-11")}.items()})
# chart data
w=lambda x:[round(v,2) for v in ((1+x["1997-06-01":].dropna()).cumprod().resample("ME").last()*100)]
json.dump({"book":w(B),"hedged":w(B+f(b1,.5)),"on":[int(v) for v in b.resample("ME").last()["1997-06":]],"start":"1997-06"},open("eq.json","w"))
print(len(w(B)),len(w(B+f(b1,.5))))
