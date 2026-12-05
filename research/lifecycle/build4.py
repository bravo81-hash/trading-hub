"""Daily P&L path for every closed trade, from ONE's real transactions (2026-12-05 detail report).

Mark on US day d = cash from fills so far + model value of the net position at d's close.
Model value (the run used for LIFECYCLE.md: MODE=none BRIDGE=0): Black-Scholes on the index close, ATM IV from the
VIX term structure (RVX for RUT), put skew from the surface fitted below, minus the model's own error on the entry
day. Held to expiry -> intrinsic. The MODE/BRIDGE variants (per-fill IV anchoring) were tried and checked worse
against real ONE marks (validate.py). Output: paths.json.
"""
import csv, json, math, sqlite3, sys
from datetime import datetime, timedelta, date
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "backend"))
from trading_hub.core.pricing import bs_price, implied_vol, skewed_iv, VolTerm, atm_iv

R = 0.04
import os
MODE = os.environ.get('MODE', 'none')
BRIDGE = os.environ.get('BRIDGE', '0') == '1'
J = {t["key"]: t for t in json.load(open("journal.json"))["journal"]["trades"]}
db = sqlite3.connect("desk.db")
IDX = {}
for sym, d, c in db.execute("select symbol,date,close from index_daily where symbol in ('SPX','RUT','VIX','RVX','VIX3M','VIX9D','VIX6M')"):
    IDX.setdefault(sym, {})[d] = c
STK = json.load(open("stock_bars.json"))
STKIV, STKV0 = {}, {}
# put skew fitted to 74 TWS chain snapshots (Oct-Dec 2026): IV / ATM = c0 + c1 m + c2 m^2, m = ln(K/S)/sqrt(T)
SKEW = {'SPX': (0.7849, -1.432, 0.0499), 'RUT': (0.8608, -0.8271, 0.4417)}

rows = list(csv.reader(open("one.csv", encoding="utf-8-sig")))
TX = {}
for r in rows:
    if len(r) >= 14 and r[0] == "" and r[1] == "" and r[3].isdigit():
        TX.setdefault(f"{r[2]}#{r[3]}", []).append(r)


def us_date(s):  # ONE times are Melbourne local, d/m/Y h:m:s AM; US session date = local - 15h
    dt = datetime.strptime(s, "%d/%m/%Y %I:%M:%S %p")
    return (dt - timedelta(hours=15)).date().isoformat()


def dmy(s):
    d, m, y = s.split("/")
    return date(int(y), int(m), int(d))


def yrs(d, exp):
    return max((exp - date.fromisoformat(d)).days, 0.25) / 365.0


def prev(series, d):
    if d in series:
        return series[d]
    ks = [k for k in series if k <= d]
    return series[max(ks)] if ks else None


def build(t, txs, end=None):
    tk = t["ticker"]
    sp = IDX[tk] if tk in ("SPX", "RUT") else STK.get(tk, {})
    vi = IDX["RVX"] if tk == "RUT" else IDX["VIX"]
    fills = []
    for r in txs:
        d = us_date(r[4])
        sign = 1 if r[5] == "Buy" else -1
        fills.append(dict(d=d, sign=sign, q=float(r[6]), sym=r[7], exp=dmy(r[8]), right="P" if r[9] == "Put" else "C",
                          K=float(r[7].split()[-1][-8:]) / 1000, px=float(r[12]), comm=float(r[13] or 0)))
    fills.sort(key=lambda f: f["d"])
    entry, exit_ = fills[0]["d"], (end or fills[-1]["d"])
    days = sorted(d for d in sp if entry <= d <= exit_)
    if not days:
        return None
    def surf(m, d):
        S = prev(sp, d)
        dte = max((m["exp"] - date.fromisoformat(d)).days, 0.25)
        if m["exp"].isoformat() <= d:
            return max(m["K"] - S, 0) if m["right"] == "P" else max(S - m["K"], 0)
        if tk in ("SPX", "RUT"):
            term = VolTerm(vix=prev(IDX["VIX"], d), vix9d=prev(IDX["VIX9D"], d), vix3m=prev(IDX["VIX3M"], d), vix6m=prev(IDX["VIX6M"], d))
            a = atm_iv(dte, term) * (prev(IDX["RVX"], d) / prev(IDX["VIX"], d) if tk == "RUT" else 1.0)
            mm = max(min(math.log(m["K"] / S) / math.sqrt(dte / 365.0), 1.5), -2.5)
            c0, c1, c2 = SKEW[tk]
            iv = a * (c0 + c1 * mm + c2 * mm * mm)
        else:
            iv = STKIV.get((tk, m["sym"])) or 0.3
            iv *= prev(IDX["VIX"], d) / STKV0[(tk, m["sym"])]
        return bs_price(S, m["K"], dte / 365.0, R, 0.0, iv, m["right"])

    for f in fills:  # stocks: IV per contract from its first fill, then scaled by VIX
        if tk not in ("SPX", "RUT") and (tk, f["sym"]) not in STKIV:
            S = prev(sp, f["d"])
            iv = implied_vol(f["px"], S, f["K"], yrs(f["d"], f["exp"]), R, 0.0, f["right"]) if S and f["exp"].isoformat() > f["d"] else None
            STKIV[(tk, f["sym"])] = iv if iv and 0.05 < iv < 3 else None
            STKV0[(tk, f["sym"])] = prev(IDX["VIX"], f["d"])
    # per-contract price offset (fill - model) at each fill, linear between fills, flat outside
    offs = {}
    for f in fills:
        if f["exp"].isoformat() > f["d"]:
            offs.setdefault(f["sym"], []).append((f["d"], f["px"] - surf(f, f["d"])))

    def off(sym, d):
        if MODE == "none":
            return 0.0
        a = offs.get(sym) or []
        if not a:
            return 0.0
        b = [x for x in a if x[0] <= d]; n = [x for x in a if x[0] > d]
        if not b:
            return n[0][1]
        if not n:
            return b[-1][1]
        (d0, o0), (d1, o1) = b[-1], n[0]
        fr = (date.fromisoformat(d) - date.fromisoformat(d0)).days / max((date.fromisoformat(d1) - date.fromisoformat(d0)).days, 1)
        return o0 + (o1 - o0) * fr

    meta = {}
    for f in fills:
        meta[f["sym"]] = f
    path, cash, pos, comm, fi = [], 0.0, {}, 0.0, 0
    for d in days:
        while fi < len(fills) and fills[fi]["d"] <= d:
            f = fills[fi]
            cash -= f["sign"] * f["q"] * 100 * f["px"]
            pos[f["sym"]] = pos.get(f["sym"], 0) + f["sign"] * f["q"]
            comm += f["comm"]
            fi += 1
        S, v = sp[d], prev(vi, d)
        val = 0.0
        for sym, q in pos.items():
            if abs(q) < 1e-9:
                continue
            m = meta[sym]
            px = surf(m, d)
            if m["exp"].isoformat() > d:
                px = max(px + off(sym, d), 0.0)
            val += q * 100 * px
        path.append((d, round(cash + val, 2), round(comm, 2)))
    gross = -sum(f["sign"] * f["q"] * 100 * f["px"] for f in fills)
    if (len({f["exp"] for f in fills}) > 1 or os.environ.get("ALL0") == "1") and path:
        # two-expiry trades: the model misprices the term spread; remove its entry-day error (true mark ~ 0 at entry)
        e0 = path[0][1]
        path = [(d, round(v - e0, 2), c) for d, v, c in path]
        if path[-1][0] == fills[-1]["d"] and not any(abs(q) > 1e-9 for q in pos.values()):
            path[-1] = (path[-1][0], round(-sum(f["sign"] * f["q"] * 100 * f["px"] for f in fills), 2), path[-1][2])
    if MODE == "none" and BRIDGE and len(path) >= 2:
        # model error at entry (true mark there ~ 0) and just before the exit fills (true = final), bridged linearly
        err0 = path[0][1]
        c2, p2 = 0.0, {}
        for f in fills:
            if f["d"] < exit_:
                c2 -= f["sign"] * f["q"] * 100 * f["px"]
                p2[f["sym"]] = p2.get(f["sym"], 0) + f["sign"] * f["q"]
        pre = c2 + sum(q * 100 * surf(meta[s_], exit_) for s_, q in p2.items() if abs(q) > 1e-9)
        errN = pre - gross
        n = len(path) - 1
        path = [(d, round(v - (err0 + (errN - err0) * i / n), 2), c) for i, (d, v, c) in enumerate(path)]
        path[-1] = (path[-1][0], round(gross, 2), path[-1][2])
    open_left = {s: q for s, q in pos.items() if abs(q) > 1e-9}
    # entry structure: fills on the entry day; exact max loss when they share one expiry
    l0 = [f for f in fills if f["d"] == entry]
    risk = None
    if len({f["exp"] for f in l0}) == 1:
        S0 = sp.get(entry) or prev(sp, entry)
        cost = sum(f["sign"] * f["q"] * 100 * f["px"] for f in l0)
        def pay(x):
            return sum(f["sign"] * f["q"] * 100 * (max(f["K"] - x, 0) if f["right"] == "P" else max(x - f["K"], 0)) for f in l0)
        grid = [S0 * (0.3 + i * 0.002) for i in range(701)] + [0.0]
        unb = pay(grid[-2]) - pay(grid[-3]) < -1e-6
        worst = min(pay(x) for x in grid) - cost
        risk = None if unb or worst >= 0 else -worst
    adj_days = sorted({f["d"] for f in fills} - {entry, exit_})
    return dict(key=t["key"], name=t["name"], strategy=t["strategy"], ticker=tk, group=t["group"], entry=entry, exit=exit_,
                dit=t["dit"], dte=t["dte"], margin=t["margin"], comms=t["comms"], pnl=t["pnl"], adjustments=t["adjustments"],
                adj_days=adj_days, risk_entry=risk, gross=round(gross, 2), open_left=open_left, path=path,
                ivts=(t.get("ctx") or {}).get("ivts"), vix=(t.get("ctx") or {}).get("vix"),
                n_exp=len({f["exp"] for f in fills}), )


if __name__ == "__main__":
    out, miss = [], []
    for k, t in J.items():
        if k not in TX:
            miss.append((k, t["name"]))
            continue
        r = build(t, TX[k])
        (out if r else miss.append((k, t["name"])) or []).append(r) if r else None
    json.dump(out, open("paths.json", "w"))
    print(len(out), "built; missing", miss)
    bad = [(r["name"], r["gross"], r["comms"], r["pnl"], r["open_left"]) for r in out
           if abs(r["gross"] - r["comms"] - r["pnl"]) > max(50, 0.02 * abs(r["pnl"]))]
    print("gross-comms vs journal P&L mismatches:", len(bad))
    for b in bad[:20]:
        print("  ", b)
