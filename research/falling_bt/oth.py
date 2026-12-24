from lib import *
def ff(f,cols):
    out=[];on=0
    for l in open("d/kf/"+f):
        if on==0 and l.startswith(","):on=1;hdr=[x.strip() for x in l.strip().split(",")[1:]];continue
        if on:
            a=l.split(",")
            if len(a)<2 or not a[0].strip().isdigit():break
            out.append([a[0].strip()]+[float(v) for v in a[1:]])
    d=pd.DataFrame(out,columns=["d"]+hdr);d.index=pd.to_datetime(d.d);d=d.drop(columns="d").replace([-99.99,-999],np.nan)/100;return d["1970":]
dec=ff("10_Portfolios_Prior_12_2_Daily.csv",0);me=ff("25_Portfolios_ME_Prior_12_2_Daily.csv",0);fa=ff("F-F_Research_Data_Factors_daily.csv",0)
import lib
mk=fa["Mkt-RF"]+fa.RF;P=(1+mk).cumprod();below=P<P.rolling(200).mean();dn=below&(P.rolling(50).mean()<P.rolling(50).mean().shift(10))
hot=P/P.rolling(252).max()-1   # drawdown
reb=P.pct_change(21)
# regimes over the whole FF period
qq=(1+mk).groupby(mk.index.to_period("Q")).prod()-1;lab2=qq.map(lambda x:"fall" if x<-.05 else("rise" if x>.05 else "side"))
lib.Q=pd.Series(mk.index.to_period("Q").map(lab2),index=mk.index)
BE=dict(BEARS);BE={"73-74":("1973-01-11","1974-10-03"),"80-82":("1980-11-28","1982-08-12"),"87":("1987-08-25","1987-12-04"),**BE};lib.BEARS=BE
big=me["BIG LoPRIOR"];big4=me["ME4 PRIOR1"];rf=fa.RF
state={"always":below*0+1.,"below200":below*1.,"below200&50falling":dn*1.,"below200, not after +8%/21d":(below&(reb<.08))*1.,"first 6m below":(below&(hot>-.25))*1.}
print("costs: big losers 6bp/day-equivalent? -> monthly turnover 35% x 2 sides x10bp + borrow 1%/yr")
for nm,ser in(("big-stock losers",big),("mid-large losers",big4),("loser decile",dec["Lo PRIOR"])):
    for sn,s in state.items():
        p=s.shift(2);tc=.35*2*.001/21+.01/252 if nm!="loser decile" else .35*2*.0025/21+.03/252
        sw=p.diff().abs().fillna(0)
        row(f"short {nm}|{sn}",-p*(ser-rf)-p*tc-sw*.001,f"in{p.mean()*100:.0f}%")
        row(f"  ..long mkt vs short, {sn}",p*(mk-ser)-p*tc-sw*.0012)
lib.Q=pd.Series(spr.index.to_period("Q").map(lab),index=spr.index)
lib.BEARS=BEARS
print("== real funds, excess over T-bills")
for t in"RYMFX AQMIX PQTIX WTMF DBMF KMLM CTA BTAL TAIL CAOS ^VXTH VIXM TLT GLD UUP SH ^PUT".split():
    x=C(t).pct_change(fill_method=None)-RF;x=x[x.ne(0)&x.notna()|(x.index>C(t).first_valid_index())].dropna()
    c=x.corr(spr);row(t+f" from {x.index[0].year}",x,f"corrSPY{c:+.2f}")
print("== defensive rotation: when SPY<200d hold best by 63d return, else cash")
U="TLT IEF GLD UUP DBC SH BIL".split();R=pd.DataFrame({t:C(t) for t in U})
b=(spy.close<spy.close.rolling(200).mean())
rr=R.pct_change(fill_method=None)
for lk in(21,63,126):
  for top in(1,2):
    for un in(U,[u for u in U if u!="SH"]):
        for cond,cn in((b,"below200"),(b|True,"always")):
            m=R[un].pct_change(lk,fill_method=None);first=pd.Series(b.index.to_period("W"),index=b.index);chg=(first!=first.shift(-1))
            w=(m.rank(axis=1,ascending=False)<=top).astype(float)/top
            w=w.where(m.sub(m["BIL"],axis=0).ge(0),0);w=w[chg].reindex(w.index).ffill();w=w.mul(cond*1.,axis=0)
            w=w["2008-03":];tc=w.diff().abs().sum(axis=1)*.0006
            x=(w.shift(1)*(rr[un].sub(RF,axis=0))).sum(axis=1)-tc.shift(1)
            row(f"rot lk{lk} top{top} {'SH' if 'SH' in un else 'noSH'} {cn}",x)
