from lib import *
vix=C("^VIX");v3=C("^VIX3M");ratio=(vix/v3)["2006-07-17":]
def run(t,lo=1,ma=200,rs=25,fill="close"):
    d=L(t);c=d.close;o=d.open;r=ratio.reindex(c.index);rf=RF.reindex(c.index).ffill()
    p=((r>lo)&(c<c.rolling(ma).mean())&(rsi(c,2)>rs)).astype(float)
    rr=c.shift(-1)/c-1 if fill=="close" else o.shift(-2)/o.shift(-1)-1
    x=(-p*(rr-rf)-p.diff().abs().fillna(0)*.0004)["2006-07-17":];return x,p["2006-07-17":],rr["2006-07-17":],rf
if __name__!="__main__":raise SystemExit
print("grid SPY: ann% (t)  close/open fill");n=0;pos=0
for ma in(100,150,200,250):
  for lo in(.95,1,1.03):
    s=f"ma{ma} ratio>{lo}: "
    for rs in(0,10,25,40,60):
        a=stat(run("SPY",lo,ma,rs)[0]);b=stat(run("SPY",lo,ma,rs,"open")[0]);n+=2;pos+=(a["cagr"]>0)+(b["cagr"]>0)
        s+=f" rsi>{rs}:{a['cagr']*100:+.1f}({a['t']:+.1f})/{b['cagr']*100:+.1f}({b['t']:+.1f})"
    print(s)
print("positive cells",pos,n)
for t in("QQQ","IWM"):
    for f in("close","open"):row(f"{t} {f}",run(t,fill=f)[0])
x,p,rr,rf=run("SPY");g=x[p>0];print("days",len(g),"win",(g>0).mean(),"mean",g.mean())
ep=(p.diff()>0).cumsum()[p>0];e=g.groupby(ep).sum();print("trades",len(e),"win",(e>0).mean(),"avg",e.mean(),"top5 share",e.sort_values()[-5:].sum()/e.sum())
print("without best 5 days: ann",(x.sum()-g.sort_values()[-5:].sum())/len(x)*252)
print((g.groupby(g.index.year).sum()*100).round(1).to_dict())
# best-of-search null: rotate the signal in time
rng=np.random.default_rng(0);ex=(rr-rf).values;pv=p.values;t0=[]
for _ in range(3000):
    q0=np.roll(pv,rng.integers(60,len(pv)-60));y=np.nan_to_num(-q0*ex)-np.abs(np.diff(q0,prepend=0))*.0004;t0.append(y.mean()/y.std()*len(y)**.5)
t0=np.array(t0);tt=x.mean()/x.std()*len(x)**.5;print("p single",(t0>=tt).mean(),"p best of 12",1-(1-(t0>=tt).mean())**12,"of 48",1-(1-(t0>=tt).mean())**48)
c=spy.close;print("NOW",c.index[-1].date(),"SPY",spy.raw.iloc[-1],"200d",c.rolling(200).mean().iloc[-1],"50",c.rolling(50).mean().iloc[-1],"50 10ago",c.rolling(50).mean().iloc[-11],"rsi2",rsi(c,2).iloc[-1],"ratio",ratio.iloc[-1],"vix",vix.iloc[-1],"from high",c.iloc[-1]/c.max()-1)
b=c<c.rolling(200).mean();print("days below 200 in row",int((b[::-1].cumprod()).sum()))
f=c.shift(-21)/c-1
bb=b&(b.astype(int).diff()==1);print("21d after: below200",f[b].mean(),(f[b]>0).mean(),"above",f[~b].mean(),(f[~b]>0).mean(),"vol",f[b].std(),f[~b].std())
