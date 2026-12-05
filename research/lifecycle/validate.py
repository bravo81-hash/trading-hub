import json,sqlite3,statistics as S
P={r['key']:r for r in json.load(open('paths.json'))}
db=sqlite3.connect('desk.db')
real={}
for d,k,p,m in db.execute('select date,trade_key,pnl,margin from trade_pnl'): real.setdefault(k,{})[d]=(p,m)
errs=[];per=[]
for k,r in P.items():
    if k not in real: continue
    base=r['margin']
    e=[(v-c-real[k][d][0])/base*100 for d,v,c in r['path'][:-1] if d in real[k]]
    if e:
        errs+=e; per.append((r['strategy'],r['name'],len(e),round(S.mean(e),1),round(max(e,key=abs),1)))
print('trades with real marks:',len(per),'points',len(errs))
ae=sorted(abs(x) for x in errs); print('abs err, % of entry risk: median',round(ae[len(ae)//2],2),'p75',round(ae[int(.75*len(ae))],2),'p90',round(ae[int(.9*len(ae))],2),'mean signed',round(S.mean(errs),2))
from collections import defaultdict
g=defaultdict(list)
for p in per: g[p[0]].append(p)
for s,v in g.items(): print(s,len(v),'median |mean err|',sorted(abs(x[3]) for x in v)[len(v)//2])
for p in sorted(per,key=lambda x:-abs(x[4]))[:10]: print(p)
