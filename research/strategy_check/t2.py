import sys,os,warnings; warnings.filterwarnings('ignore')
sys.path[:0]=['../../research/structures_bt','../../backend']
import numpy as np,pandas as pd,sqlite3
from pathlib import Path
from multiprocessing import Pool
import card_exact as X
from structures_bt import EVERY,IV_MULT,bars,liquid_names,model_vol,price
c=sqlite3.connect(__import__('os').environ['HUB_DB']);spx=pd.Series(dict(c.execute("select date,close from index_daily where symbol='SPX' and date>='2014'")));spx.index=pd.to_datetime(spx.index)
g=spx/spx.rolling(200).mean();on=[];s=False
for v in g:
    s=(v<1.01) if s else (v<.99);on.append(s)
L=pd.Series(on,index=spx.index);M5=(spx<spx.rolling(50).mean())
V=pd.Series(dict(c.execute("select date,close from index_daily where symbol='VIX'")));V3=pd.Series(dict(c.execute("select date,close from index_daily where symbol='VIX3M'")));TS=V/V3;TS.index=pd.to_datetime(TS.index)
SP=(.06,.0003,X.COMM); CASES={'normal':SP,'tight':(.03,.0002,X.COMM)}
def var(st,sup):
    b=X.exits(st,sup); o={'now':b}; k=st.key
    if k in('bull_call','zebra'): o['sl25']={**b,'sl':.25*st.net_mid};o['sl35']={**b,'sl':.35*st.net_mid};o['sl50']={**b,'sl':.5*st.net_mid}
    if k=='diagonal': o['sl25']={**b,'sl':.25*st.net_mid}
    if k in('bull_put','csp'):
        cr=-st.net_mid; o['2x']={**b,'sl':cr}; n={q:v for q,v in b.items() if q!='below'};o['nobelow']=n;o['2x_nobelow']={**n,'sl':cr}
    o['light']={**b,'light':1}
    return o
def run(path):
    from trading_hub import config
    from trading_hub.stocks import options_data as OD,options_screen as OS,options_structures as OB
    st_=config.load_settings(Path('/nonexistent'));f,t=bars(path),Path(path).stem
    C,O,VV=(f[k].to_numpy(float) for k in('Close','Open','Volume'));cal=(f.index-f.index[0]).days.to_numpy();base=model_vol(f['Close']);out=[]
    la=L.reindex(f.index,method='ffill').fillna(False).to_numpy(bool);m5=M5.reindex(f.index,method='ffill').fillna(False).to_numpy(bool);ts=TS.reindex(f.index,method='ffill').to_numpy()
    dv=np.median((C*VV)[-1000:])/1e6
    for i in range(520,len(f)-2,EVERY):
        cs=OS.classify(t,f.iloc[i-259:i+1],st_)
        if not cs or not base[i]>0 or not O[i+1]>0: continue
        if cs.tier not in OB.LIQUID_TIERS and dv>=3000: cs.tier=OB.LIQUID_TIERS[1]
        for cn,sp in CASES.items():
            atm=base;S=O[i+1];ch=X.chain(S,atm[i],f.index[i+1],sp,st_);iv=OD.iv_regime(ch['atm_iv'],cs.hv20,list(100*atm[i-252:i]),st_,hv60=cs.hv60,rank_iv=100*atm[i])
            got={q.key:q for q in OB.propose(cs,ch,iv,'MGN',st_)['top']}
            for k in X.CARDS:
                q=got.get(k)
                if q is None or q.liquidity=='FAIL':continue
                cw=None
                if k=='bull_put': ks=[l.strike for l in q.legs];cw=-q.net_mid/(max(ks)-min(ks))
                if k=='csp': cw=-q.net_mid/q.legs[0].strike
                for vn,E in var(q,cs.support).items():
                    r=follow(q,E,C,O,atm,cal,i+1,sp,la)
                    if r: out.append((t,f.index[i],cs.state,cn,k,vn,cw,la[i],m5[i],ts[i],*r))
    return out
_f=X.fires
def follow(q,E,C,O,atm,cal,e,sp,la):
    if 'light' not in E:return X.follow(q,E,C,O,atm,cal,e,sp)
    on=la[e:]; 
    def fires(x,close,pnl):
        h=_f(x,close,pnl);a=on[:len(h)]; return h|(a&~on[0])
    X.fires=fires
    try:return X.follow(q,E,C,O,atm,cal,e,sp)
    finally:X.fires=_f
if __name__=='__main__':
    n=liquid_names(__import__('os').environ['BARS']);n=n[:int(sys.argv[1])] if len(sys.argv)>1 else n
    with Pool(4) as p: got=[r for x in p.imap_unordered(run,n) for r in x]
    pd.DataFrame(got,columns='t date state case key var cw light m50 ts net mid days late'.split()).to_pickle('t2.pkl');print(len(n),len(got))
