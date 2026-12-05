"""Lifecycle stats and exit-rule replay on the rebuilt paths (paths.json from build4.py, MODE=none BRIDGE=0).

Levels are % of ONE margin at close (what the hub's plan levels use). Daily closes only.
Real ONE marks (desk.db trade_pnl, 21 Oct - 4 Dec) replace the model wherever they exist.
"""
import json, sqlite3, statistics as S, sys
from collections import defaultdict

P = json.load(open("paths.json"))
db = sqlite3.connect("desk.db")
REAL = defaultdict(dict)
for d, k, p in db.execute("select date,trade_key,pnl from trade_pnl"):
    REAL[k][d] = p

FAM = [("CSP", "CSP"), (".CC", "Covered call"), (" CC", "Covered call"), ("ZEBRA", "ZEBRA"), (".IC.", "Stock IC"),
       ("PCS", "Stock credit spread"), ("CDS", "Stock debit spread"), ("DCS", "Stock debit spread"),
       ("PDS", "Stock debit spread"), (".LC.", "Long call"), (".PD.", "Stock debit spread")]


def family(r):
    s = r["strategy"]
    if s == "A14":
        return "A14 " + r["ticker"]
    if s in ("TimeEdge", "TimeZone"):
        return "TimeEdge/TZ"
    if s != "Other":
        return s
    n = r["name"].upper()
    return next((v for k, v in FAM if k in n), "Other")


T = []
for r in P:
    m = r["margin"]
    pts = []
    for d, v, c in r["path"]:
        net = REAL[r["key"]].get(d, v - c) if d != r["exit"] else r["pnl"]
        pts.append((d, net / m * 100, d in REAL[r["key"]]))
    pre = pts[:-1] or pts
    T.append(dict(r, fam=family(r), p=pts, final=r["pnl"] / m * 100, mfe=max(x[1] for x in pre),
                  mae=min(x[1] for x in pre), real_share=sum(x[2] for x in pts) / len(pts)))

T.sort(key=lambda t: t["entry"])
mid = T[len(T) // 2]["entry"]


def stats(g):
    if not g:
        return None
    f = [t["final"] for t in g]
    return dict(n=len(g), win=100 * sum(x > 0 for x in f) / len(g), avg=S.mean(f), pnl=sum(t["pnl"] for t in g),
                mfe=S.median(t["mfe"] for t in g), mae=S.median(t["mae"] for t in g),
                days=S.median(t["dit"] for t in g), adj=S.median(t["adjustments"] for t in g),
                g3=sum(t["mfe"] >= 3 and t["final"] < 0 for t in g), g5=sum(t["mfe"] >= 5 and t["final"] < 0 for t in g),
                touch7=sum(t["mfe"] >= 7 for t in g), giveback=S.median(t["mfe"] - t["final"] for t in g))


def show(label, g):
    s = stats(g)
    if s:
        print(f"{label:24} n{s['n']:4} win{s['win']:4.0f}% avg{s['avg']:6.1f}% P&L{s['pnl']:9,.0f}  medMFE{s['mfe']:5.1f} "
              f"medMAE{s['mae']:6.1f} days{s['days']:4.0f} adj{s['adj']:3.0f}  up>=3->loss {s['g3']:2}  up>=5->loss {s['g5']:2}  "
              f"touched+7 {s['touch7']:3}  med giveback{s['giveback']:5.1f}")


print(f"{len(T)} trades, entries {T[0]['entry']} .. {T[-1]['entry']}; split at {mid}")
print(f"share of trade-days on real ONE marks: {100 * S.mean(t['real_share'] for t in T):.0f}%\n")
print("== Lifecycle by strategy (levels = % of ONE margin)")
show("ALL", T)
fams = defaultdict(list)
for t in T:
    fams[t["fam"]].append(t)
for k, g in sorted(fams.items(), key=lambda kv: -len(kv[1])):
    show(k, g)

print("\n== Trades that were up >= 5% and closed red")
for t in T:
    if t["mfe"] >= 5 and t["final"] < 0:
        dpk = max(t["p"][:-1] or t["p"], key=lambda x: x[1])[0]
        print(f"  {t['fam']:18} {t['name'][:42]:42} {t['entry']}..{t['exit']} peak {t['mfe']:5.1f}% on {dpk}  final {t['final']:6.1f}%  "
              f"${t['pnl']:8,.0f}  adj {t['adjustments']}")

# ------------- rule replay ---------------
COST = 0.5  # % of margin: spread paid on a rule exit at a model/ONE mid


def replay(t, rule):
    pre = t["p"][:-1]
    peak = -1e9
    for i, (d, x, _) in enumerate(pre):
        peak = max(peak, x)
        out = rule(x, peak, i, t)
        if out is not None:
            return out - COST
    return t["final"]


RULES = {
    "actual": None,
    "target +3": lambda x, pk, i, t: x if x >= 3 else None,
    "target +5": lambda x, pk, i, t: x if x >= 5 else None,
    "target +7": lambda x, pk, i, t: x if x >= 7 else None,
    "target +10": lambda x, pk, i, t: x if x >= 10 else None,
    "lock 0 after +3": lambda x, pk, i, t: x if pk >= 3 and x <= 0 else None,
    "lock 0 after +5": lambda x, pk, i, t: x if pk >= 5 and x <= 0 else None,
    "lock +2 after +5": lambda x, pk, i, t: x if pk >= 5 and x <= 2 else None,
    "trail 3 after +4": lambda x, pk, i, t: x if pk >= 4 and x <= pk - 3 else None,
    "trail 5 after +5": lambda x, pk, i, t: x if pk >= 5 and x <= pk - 5 else None,
    "+7 or lock 0 after +3": lambda x, pk, i, t: x if x >= 7 or (pk >= 3 and x <= 0) else None,
    "close at 1st adjustment": lambda x, pk, i, t: x if sum(a <= t["p"][i][0] for a in t["adj_days"]) >= 1 else None,
    "close at 4th adjustment": lambda x, pk, i, t: x if sum(a <= t["p"][i][0] for a in t["adj_days"]) >= 4 else None,
    "close at 8th adjustment": lambda x, pk, i, t: x if sum(a <= t["p"][i][0] for a in t["adj_days"]) >= 8 else None,
    "max 21 days": lambda x, pk, i, t: x if i >= 15 else None,
    "max 30 days": lambda x, pk, i, t: x if i >= 21 else None,
    "max 45 days": lambda x, pk, i, t: x if i >= 31 else None,
    "stop -20": lambda x, pk, i, t: x if x <= -20 else None,
    "+7 / -20 (card)": lambda x, pk, i, t: x if x >= 7 or x <= -20 else None,
    "+7 / -10": lambda x, pk, i, t: x if x >= 7 or x <= -10 else None,
}


import re


def cluster(t):  # MGN and SMSF often mirror the same trade: count a mirrored pair once
    return (re.sub(r"\b(MGN|SMSF)\b", "", t["name"].upper()).strip(), t["entry"])


def table(title, g):
    if len(g) < 4:
        return
    g = sorted(g, key=lambda t: t["entry"])
    gm = g[len(g) // 2]["entry"]
    h1 = [t for t in g if t["entry"] < gm]
    nc = len({cluster(t) for t in g})
    print(f"\n-- {title}: n {len(g)} ({nc} independent), halves split at {gm} ({len(h1)}/{len(g) - len(h1)}). avg % of margin a trade")
    act = [t["final"] for t in g]
    a1b, a2b = S.mean(act[:len(h1)]), S.mean(act[len(h1):])
    for name, rule in RULES.items():
        res = [t["final"] if rule is None else replay(t, rule) for t in g]
        dol = sum(x / 100 * t["margin"] for x, t in zip(res, g))
        a1, a2 = S.mean(res[:len(h1)]), S.mean(res[len(h1):])
        worst = S.mean(sorted(res)[:max(len(res) // 10, 1)])
        cl = defaultdict(list)
        for x, t in zip(res, g):
            cl[cluster(t)].append(x - t["final"])
        cd = [S.mean(v) for v in cl.values()]
        sd = S.stdev(cd) if len(cd) > 2 else 0
        tstat = S.mean(cd) / (sd / len(cd) ** 0.5) if sd > 0 else float("nan")
        both = "BOTH" if rule and a1 > a1b and a2 > a2b else ""
        print(f"  {name:22} avg {S.mean(res):6.2f}  1st {a1:6.2f}  2nd {a2:6.2f}  vs actual {S.mean(cd):+6.2f} (t {tstat:5.1f})  "
              f"${dol:9,.0f}  worst-10% avg {worst:6.1f}  {both}")


print("\n== Rule replay (rule acts on the trade as you actually managed it, up to the trigger; exit at that day's mark "
      f"minus {COST}% spread; 'both' = beats actual in both halves)")
table("ALL", T)
for k in ("A14 SPX", "A14 RUT", "Allantis", "TimeEdge/TZ"):
    table(k, fams[k])
table("Single-name options (all)", [t for t in T if t["ticker"] not in ("SPX", "RUT")])
table("A14, 0-3 adjustments", [t for t in T if t["strategy"] == "A14" and t["adjustments"] <= 3])
table("A14, 4+ adjustments", [t for t in T if t["strategy"] == "A14" and t["adjustments"] >= 4])

print("\n== A14: what happened after the trade first reached +7% (the card target)")
for t in T:
    if t["strategy"] != "A14":
        continue
    hit = next((i for i, (d, x, _) in enumerate(t["p"][:-1]) if x >= 7), None)
    if hit is not None:
        d = t["p"][hit][0]
        days_after = len(t["p"]) - 1 - hit
        t["after7"] = (d, days_after, t["final"])
a7 = [t for t in T if t.get("after7")]
print(f"  {len(a7)} of {len(fams['A14 SPX']) + len(fams['A14 RUT'])} A14s reached +7% before the close; "
      f"held a median {S.median(t['after7'][1] for t in a7)} more trading days; final avg {S.mean(t['final'] for t in a7):.1f}%, "
      f"{sum(t['final'] < 0 for t in a7)} closed red, {sum(t['final'] < 7 for t in a7)} closed under +7")
for t in a7:
    if t["final"] < 3:
        print(f"    {t['name'][:40]:40} hit +7 on {t['after7'][0]}, held {t['after7'][1]} more days, closed {t['final']:6.1f}% (${t['pnl']:,.0f}), adj {t['adjustments']}")

print("\n== Time in trade vs result (all trades)")
for lo, hi in ((0, 7), (8, 21), (22, 45), (46, 999)):
    g = [t for t in T if lo <= t["dit"] <= hi]
    show(f"days {lo}-{hi}", g)
print("\n== Adjustments vs result")
for lo, hi in ((0, 0), (1, 3), (4, 10), (11, 99)):
    g = [t for t in T if lo <= t["adjustments"] <= hi]
    show(f"adj {lo}-{hi}", g)
print("\n== Halves")
show("1st half", [t for t in T if t["entry"] < mid])
show("2nd half", [t for t in T if t["entry"] >= mid])
json.dump([{k: v for k, v in t.items() if k != "path"} for t in T], open("lifecycle.json", "w"), default=str)
