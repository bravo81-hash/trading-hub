from lib import *
import math,pickle
d=L("^GSPC")["1990-01-02":];S=d.close.values;ix=d.index
V=lambda t:L(t).close.reindex(ix).ffill(limit=3)
v=V("^VIX").values/100;v3=V("^VIX3M").values/100;v9=V("^VIX9D").values/100
v3n=np.where(np.isnan(v3),v*.0+np.where(v<.2,v*1.09,np.where(v<.3,v*1.0,v*.92)),v3)
c=d.close;m=lambda n:c.rolling(n).mean();b=c<m(200);r2=rsi(c,2);ratio=pd.Series(np.where(np.isnan(v3),np.nan,v/v3),ix)
rate=L("^IRX").close.reindex(ix).ffill().values/100
N=lambda x:.5*math.erfc(-x/2**.5)
def iv(i,days,K,s):
    t=max(days,1)
    a,bb=(v[i],v3n[i]);var30,var93=a*a*30,bb*bb*93
    sg=a if t<=30 else math.sqrt(max((var30+(var93-var30)*min(t-30,63)/63)/min(t,93),1e-4))
    x=np.clip(math.log(K/s)/math.sqrt(t/365),-1.5,1.102/(2*1.584))
    return sg*max(.798-1.102*x+1.584*x*x,.3)
def px(i,days,K,s,cp):
    if days<=0:return max(K-s,0) if cp=="p" else max(s-K,0)
    T=days/365;sg=iv(i,days,K,s)*T**.5;F=s*math.exp((rate[i]-.015)*T);d1=math.log(F/K)/sg+sg/2;df=math.exp(-rate[i]*T)
    return df*(K*N(-d1+sg)-F*N(-d1)) if cp=="p" else df*(F*N(d1)-K*N(d1-sg))
def kd(i,days,dl,cp):
    s=S[i];lo,hi=(s*.5,s*1.05) if cp=="p" else (s*.95,s*1.6)
    for _ in range(40):
        K=(lo+hi)/2;T=days/365;sg=iv(i,days,K,s)*T**.5;d1=math.log(s/K)/sg+sg/2
        D=N(-d1) if cp=="p" else N(d1)
        if cp=="p":lo,hi=(lo,K) if D>dl else (K,hi)
        else:lo,hi=(K,hi) if D>dl else (lo,K)
    return K
dates=ix.values.astype("datetime64[D]").astype(int)
STR={"put spread 50/25 45d":(45,[("p",.5,1),("p",.25,-1)]),"put spread 30/10 45d":(45,[("p",.3,1),("p",.1,-1)]),"long put 30d 45d":(45,[("p",.3,1)]),
"call credit 25/10 35d":(35,[("c",.25,-1),("c",.10,1)]),"put backspread 1x50/2x25 60d":(60,[("p",.5,-1),("p",.25,2)])}
def trade(i,st,mode,slipx=1):
    dte,legs=STR[st];K=[kd(i,dte,x[1],x[0]) for x in legs];s0=S[i]
    slip=slipx*(.25*s0/6000+0.02)   # points per leg contract each way
    cs=sum(abs(l[2]) for l in legs)*(slip+.0136*1.0)
    val=lambda j:sum(l[2]*px(j,dte-(dates[j]-dates[i]),k,S[j],l[0]) for l,k in zip(legs,K))
    v0=val(i)+cs
    if st.startswith("call"):risk=(K[1]-K[0])+v0
    elif "back" in st:risk=(K[0]-K[1])+v0
    else:risk=v0
    if st.startswith("put spread") and not .15<=risk/(K[0]-K[1])<=.6:return None
    j=i
    while True:
        j+=1
        if j>=len(S):return None
        cur=val(j)-cs;p=(cur-v0)/risk;left=dte-(dates[j]-dates[i])
        if mode=="10d" and j-i>=10 or left<=7:break
        if st.startswith("call") and (p*risk>=.5*-v0 or p*risk<=-2*-v0):break
        if mode=="21dte" and left<=21:break
        if mode=="10d" and not st.startswith("call") and r2.values[j]<10 and p>0:break
    return i,j,p
wk=pd.Series(ix.weekday==2,ix)
SG={"every week":wk,"below200":b&wk,"below200,50 falling":b&wk&(m(50)<m(50).shift(10)),"curve inverted+below200, RSI2>25":(ratio>1)&b&(r2>25),"rally RSI2>90 in downtrend":b&(r2>90),"first close <200d":b&~b.shift(1).fillna(True).astype(bool)}
if __name__=="__main__":
    AR=dict(spy=Q.reindex(ix).ffill())
    fwd=c.shift(-10)/c-1
    res={}
    for sn,s in SG.items():
        for st in STR:
            for mode in(("10d",) if not st.startswith("call") else("7dte",)):
                T=[];free=-1
                for i in np.where(s.fillna(False).values)[0]:
                    if i<252 or i<free:continue
                    t=trade(i,st,mode,1)
                    if t is None:continue
                    T.append(t);free=t[1] if sn!="every week" else i
                T=pd.DataFrame(T or [(300,301,0.)],columns=["i","j","p"]);T["d"]=ix[T.i];res[sn,st]=T
                mv=S[T.j]/S[T.i]-1;f=lambda x:f"n{len(x):4d} win{(x>0).mean()*100:3.0f} avg{x.mean()*100:+6.1f} t{x.mean()/x.std()*len(x)**.5:+4.1f}" if len(x)>4 else "few"
                g=[T.p[mv<-.03],T.p[(mv>=-.03)&(mv<=.02)],T.p[mv>.02]]
                print(f"{sn:34s}{st:30s} {f(T.p)} | ≤12 {f(T.p[T.d<'2013'])} | 13+ {f(T.p[T.d>='2013'])} | SPX<-3% {g[0].mean()*100:+.0f} flat {g[1].mean()*100:+.0f} up {g[2].mean()*100:+.0f}")
    pickle.dump(res,open("res.pkl","wb"))
