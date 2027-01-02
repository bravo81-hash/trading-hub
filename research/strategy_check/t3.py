"""Bear structures, modelled prices (research/falling_bt pricing), 1990-2026, while the 200-day light is on."""
import math,sqlite3,numpy as np,pandas as pd
c0=sqlite3.connect(__import__('os').environ['HUB_DB']);ser=lambda s:pd.Series(dict(c0.execute("select date,close from index_daily where symbol=? and date>='1989'",(s,))))
c=ser('SPX');c.index=pd.to_datetime(c.index);f=lambda s:(lambda x:x.set_axis(pd.to_datetime(x.index)).reindex(c.index).ffill(limit=3))(ser(s))
S=c.values;ix=c.index;v=f('VIX').values/100;v3=f('VIX3M').values/100;v3n=np.where(np.isnan(v3),np.where(v<.2,v*1.09,np.where(v<.3,v,v*.92)),v3)
src=open('../../research/falling_bt/opt.py').read(); body=src[src.index('N=lambda'):src.index('STR={')]
rate=np.full(len(S),.03); exec(body)
m=lambda n:c.rolling(n).mean();ma=m(200);g=(c/ma).values;on=np.zeros(len(S),bool);s=False
for i,x in enumerate(g):
    s=(x<1.01) if s else (x<.99);on[i]=s
d_=c.diff();r2=(100-100/(1+d_.clip(lower=0).ewm(alpha=.5,adjust=False).mean()/(-d_.clip(upper=0)).ewm(alpha=.5,adjust=False).mean())).values
ts=v/v3n; m50=m(50).values; fall50=m50<np.roll(m50,10); lo10=c.rolling(10).min().values
def leg(st,i):
    s0=S[i]
    if st=='put spread 50/25 45d':return 45,[(kd(i,45,.5,'p'),'p',1),(kd(i,45,.25,'p'),'p',-1)]
    if st=='call credit 20/5 35d':return 35,[(kd(i,35,.2,'c'),'c',-1),(kd(i,35,.05,'c'),'c',1)]
    if st=='bear fly -2/-6/-10 50d':return 50,[(s0*.98,'p',1),(s0*.94,'p',-2),(s0*.90,'p',1)]
    if st=='put credit 20/5 35d':return 35,[(kd(i,35,.2,'p'),'p',-1),(kd(i,35,.05,'p'),'p',1)]
def trade(st,i,sl=1):
    dte,L=leg(st,i);val=lambda j:sum(q*px(j,dte-(dates[j]-dates[i]),K,S[j],cp) for K,cp,q in L)
    cs=sum(abs(q) for *_,q in L)*(sl*(.25*S[i]/6000+.02)+.0136);v0=val(i);gr=S[i]*np.arange(.3,1.6,.01)
    risk=v0-min(sum(q*(max(K-x,0) if cp=='p' else max(x-K,0)) for K,cp,q in L) for x in gr)+cs; j=i
    if st.startswith('put spread') and not .15<=risk/(L[0][0]-L[1][0])<=.6: return None
    if v0<0 and -v0/abs(L[0][0]-L[1][0])<.04: return None
    while True:
        j+=1
        if j>=len(S):return None
        p=val(j)-v0;left=dte-(dates[j]-dates[i])
        if st.startswith('put spread'):
            if j-i>=10 or(r2[j]<10 and p>2*cs):break
        elif 'credit' in st:
            if p>=.5*-v0 or p<=v0*1 or left<=(10 if 'call' in st else 7):break
            if 'call' in st and S[j]>m50[j] and j>i+0 and S[i]<m50[i]:break
        else:
            if p>=.25*(S[i]*.04-v0) or p<=-.5*v0 or left<=14 :break
        if left<=5:break
    return i,j,100*(p-2*cs)/risk,100*p/risk
SG={'light on, any day':on,'light on + bounce RSI2>65':on&(r2>65),'light on + below falling 50d, RSI2>75':on&(r2>75)&(S<m50)&fall50,'light on, bounce, VIX 20-38':on&(r2>75)&(S<m50)&(v>.2)&(v<.38),'slow grind: <falling 50d, VIX 20-30, curve<1':(S<m50)&fall50&(v>.2)&(v<.3)&(ts<1)&on,'light off':~on}
if __name__=='__main__':
  F=lambda x:f"{x.mean():+6.1f}" if len(x)>3 else '   -  '
  for st in('put spread 50/25 45d',):
    for sl in(1,2):
      for n,s in SG.items():
        if sl==2 and n not in('light on, any day','light on + below falling 50d, RSI2>75'):continue
        T=[];free=0
        for i in np.where(s)[0]:
            if i<252 or i<free or (n in('light off',) and i%5):continue
            t=trade(st,i,sl)
            if t:T.append(t);free=t[1]
        T=pd.DataFrame(T,columns='i j p mid'.split());d=ix[T.i];mv=S[T.j]/S[T.i]-1;e=pd.Series([f'{y}' for y in d.year])
        se=T.p.std()/len(T)**.5; crisis=d.year.isin([2008,2020])
        print(f"{st:24s}x{sl} {n:44s} n{len(T):4d} avg{T.p.mean():+6.1f} ±{2*se:4.1f} mid{T.mid.mean():+6.1f} won{100*(T.p>0).mean():3.0f} worst{T.p.min():+5.0f} | to2012{F(T.p[d<'2013'])} 2013on{F(T.p[d>='2013'])} ex08/20{F(T.p[~crisis])} 2022{F(T.p[d.year==2022])} | S&P<-3{F(T.p[mv<-.03])} flat{F(T.p[(mv>=-.03)&(mv<=.02)])} >+2{F(T.p[mv>.02])}")
