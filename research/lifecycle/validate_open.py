# model vs real ONE marks for trades still open (adds calendars, IF, ZEBRA, CSP to the check)
import csv, json, sqlite3, statistics as S
import build4 as B
rows = list(csv.reader(open("one.csv", encoding="utf-8-sig")))
hdr = {f"{r[1]}#{r[6]}": r for r in rows if len(r) >= 16 and r[0] == "" and r[1] and r[2] in ("Open", "Closed")}
db = sqlite3.connect("desk.db")
real = {}
for d, k, p, m in db.execute("select date,trade_key,pnl,margin from trade_pnl"):
    real.setdefault(k, {})[d] = (p, m)
res = {}
for k, h in hdr.items():
    if h[2] != "Open" or k not in real or k not in B.TX:
        continue
    t = dict(key=k, name=h[7], strategy="?", ticker=h[3], group="", dit=0, dte=0, margin=float(h[12] or 0), comms=0, pnl=0, adjustments=0)
    if t["ticker"] not in ("SPX", "RUT") and t["ticker"] not in B.STK:
        continue
    try:
        r = B.build(t, B.TX[k], end="2026-12-04")
    except Exception as e:
        print("skip", h[7], e); continue
    if not r: continue
    e = [(v - c - real[k][d][0]) / real[k][d][1] * 100 for d, v, c in r["path"] if d in real[k] and real[k][d][1]]
    if e:
        res[h[7]] = (r["n_exp"], len(e), round(S.mean(e), 1), round(S.median(abs(x) for x in e), 1), round(max(e, key=abs), 1))
for n, v in sorted(res.items(), key=lambda kv: kv[1][0]):
    print(f"{n[:50]:50} expiries {v[0]} days {v[1]:3} mean err {v[2]:6.1f}  median |err| {v[3]:5.1f}  max {v[4]:6.1f}")
