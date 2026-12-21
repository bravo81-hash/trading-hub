"""Demo mode for every Review view: synthetic, seeded data with the same shapes as the live inputs. Not market data and
not your trades; every payload built from it says `demo: true`. Nothing here is ever written to the hub database.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import tempfile

import numpy as np
import pandas as pd

from .store import Db

DEMO_GROUP = "DEMO MGN"  # a ONE group name that maps to the alias MGN in demo settings
SETTINGS = {"positions": {"one_accounts": {DEMO_GROUP: "MGN"}}, "review": {"one_start": "2026-06-01"}}


def _bdays(start: str, end: str) -> list[str]:
    return [d.date().isoformat() for d in pd.bdate_range(start, end)]


def index_history(start="2019-01-02", end="2026-12-02", seed=11) -> dict[str, pd.Series]:
    """SPX, RUT and the CBOE vol indices as random walks with a vol regime, keyed like index_daily."""
    rng = np.random.default_rng(seed)
    days = _bdays(start, end)
    n = len(days)
    regime = np.clip(np.cumsum(rng.normal(0, 0.03, n)), -1.2, 1.8)
    vix = 16 * np.exp(0.35 * regime) + rng.normal(0, 0.4, n)
    vix = np.clip(vix, 10, 60)
    ret = rng.normal(0.0004, 1, n) * vix / 100 / np.sqrt(252)
    spx = 2500 * np.exp(np.cumsum(ret))
    rut = 1350 * np.exp(np.cumsum(ret * 1.2 + rng.normal(0, 0.003, n)))
    out = {"SPX": spx, "RUT": rut, "VIX": vix, "VIX9D": vix * (0.92 + 0.12 * (regime > 0.6)), "VIX3M": vix * 1.18 - 2.5 * regime,
           "VIX6M": vix * 1.24 - 2.9 * regime, "VIX1Y": vix * 1.28 - 3.2 * regime, "RVX": vix * 1.22, "SKEW": 135 + rng.normal(0, 6, n),
           "VVIX": 90 + 25 * regime + rng.normal(0, 4, n)}
    return {k: pd.Series(np.round(v, 4), index=days, dtype=float) for k, v in out.items()}


def series_loader(hist=None):
    hist = hist or index_history()

    def series(symbol, start=None):
        s = hist.get(symbol, pd.Series(dtype=float))
        return s[s.index >= start] if start else s
    return series


def bars_loader(hist=None):
    hist = hist or index_history()
    m = {"^GSPC": "SPX", "^RUT": "RUT"}
    return lambda sym: hist[m[sym]].to_dict() if sym in m else {}


def _occ(und, exp: dt.date, right, strike):
    return f"{und:<6}{exp:%y%m%d}{right}{int(round(strike * 1000)):08d}"


def _syd(t: dt.datetime) -> str:
    return t.strftime("%d/%m/%Y %I:%M:%S %p")


def detail_report(path: str, seed: int = 5, end=dt.date(2026, 11, 27)) -> str:
    """A synthetic ONE Detail Report: A14 put BWBs, TimeEdge calendars and an F49 tent, mostly closed."""
    rng = np.random.default_rng(seed)
    trades, fills = [], []
    tid = 100
    d = dt.date(2026, 6, 5)
    while d < end - dt.timedelta(days=10):
        for strat in ("A14", "TimeEdge") if d.weekday() == 4 else ("TimeEdge",):
            tid += 1
            und = "SPX" if rng.random() < 0.7 else "RUT"
            S = 6600.0 if und == "SPX" else 2400.0
            step = 25 if und == "SPX" else 10
            S = round(S * (1 + rng.normal(0, 0.03)) / step) * step
            t0 = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(6, 40))  # Sydney morning = US last hour
            if strat == "A14":
                exp = d + dt.timedelta(days=49)
                legs = [(1, "P", S), (-2, "P", S - 3 * step), (1, "P", S - 7 * step)]
                px = [60.0, 40.0, 22.0]
                name = f"{und} A14 {exp:%b} 1 LOT"
                hold = int(rng.integers(10, 35))
            else:
                exp = d + dt.timedelta(days=15)
                legs = [(-1, "P", S), (1, "P", S)]
                px = [55.0, 70.0]
                name = f"{und} TE {exp:%b} 1 LOT"
                hold = int(rng.integers(3, 12))
            exps = [exp, exp] if strat == "A14" else [exp, exp + dt.timedelta(days=7)]
            if strat == "A14":
                exps = [exp, exp, exp]
            t1 = t0 + dt.timedelta(days=hold)
            closed = t1.date() < end
            pnl = 0.0
            for (q, r, k), p, e in zip(legs, px, exps):
                sym = _occ(und, e, r, k)
                side = "Buy" if q > 0 else "Sell"
                fills.append((tid, t0, side, abs(q), sym, e, r, p))
                if closed:
                    drift = rng.normal(0.08 if strat == "A14" else 0.05, 0.25)
                    cp = max(0.05, p * (1 + drift * np.sign(q)))
                    fills.append((tid, t1, "Sell" if q > 0 else "Buy", abs(q), sym, e, r, round(cp, 2)))
                    pnl += (cp - p) * q * 100
            margin = 1500.0 if strat == "A14" else round(sum(p * 100 for (q, _, _), p in zip(legs, px) if q > 0) - sum(p * 100 for (q, _, _), p in zip(legs, px) if q < 0), 2)
            margin = abs(margin) or 1500.0
            comm = 1.36 * 2 * sum(abs(q) for q, _, _ in legs)
            trades.append((tid, "Closed" if closed else "Open", und, exp, name, t0, t1 if closed else None, (exp - t0.date()).days,
                           hold if closed else (end - t0.date()).days, margin, comm, round(pnl - comm, 2) if closed else None))
        d += dt.timedelta(days=7 if d.weekday() == 4 else 1)
        if d.weekday() >= 5:
            d += dt.timedelta(days=7 - d.weekday())
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["", "Account", "Status", "Underlying", "Expiration", "TradeType", "TradeId", "TradeName", "OpenDate", "CloseDate",
                    "DaysToExpiration", "DaysInTrade", "Margin", "Comms", "PnL", "PnLperc"])
        w.writerow(["", "", "Account", "TradeId", "Date", "Transaction", "Qty", "Symbol", "Expiry", "Type", "Description", "Underlying", "Price", "Commission"])
        for t in trades:
            tid_, status, und, exp, name, t0, t1, dte, dit, margin, comm, pnl = t
            w.writerow(["", DEMO_GROUP, status, und, exp.strftime("%d/%m/%Y"), "Custom", str(tid_), name, _syd(t0), _syd(t1) if t1 else "",
                        dte, dit, margin, round(comm, 2), "" if pnl is None else pnl, "" if pnl is None else round(100 * pnl / margin, 2)])
            for f in fills:
                if f[0] != tid_:
                    continue
                _, ft, side, q, sym, e, r, p = f
                w.writerow(["", "", DEMO_GROUP, str(tid_), _syd(ft), side, q, sym, e.strftime("%d/%m/%Y"), "Put" if r == "P" else "Call",
                            sym, und, p, 1.36 * q])
    return path


def nav_lookup(acct, day):
    """Demo NAV in USD: a steady account, so % of NAV figures have something to stand on."""
    return 250_000.0 if acct else None


_DB: dict = {}


def report_path() -> str:
    p = _DB.get("report")
    if not p or not os.path.exists(p):
        p = _DB["report"] = detail_report(os.path.join(tempfile.mkdtemp(prefix="hub-review-demo-"), "demo-ONEDetailReport.csv"))
    return p


def db() -> Db:
    """A seeded in-memory database (notes, a post-mortem, PV calls, structurer and income cards, market calls)."""
    if "db" in _DB:
        return _DB["db"]
    d = Db.memory()
    stamp = "2026-11-20T16:30:00-05:00"
    d.write("INSERT INTO journal_reviews VALUES (?,?,?,?,?,?)", ("SPX|A14|2026-08-21|2026-07-03", "gap down through the tent", "calm", "", "size down in flat term structure", stamp))
    d.write("INSERT INTO journal_tickets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("demo01", "2026-11-20T15:10:00", "A14", "SPX", "MGN", 1500.0, 20, 300.0, 250000.0, json.dumps({"gate": True}), "calm", 4, 0, "Friday entry", stamp))
    rng = np.random.default_rng(3)
    days = _bdays("2026-06-01", "2026-11-27")
    rows = []
    for i, day in enumerate(days[::3]):
        for t, setup, side, grade in (("AAPL", "BRK26", "LONG", "A"), ("XYZ", "MA50", "LONG", "B"), ("QRS", "QUIET", "BEAR", "-")):
            r = [round(float(x), 3) for x in rng.normal(0.5 if side == "LONG" else -0.3, 3, 9)]
            done = i < len(days[::3]) - 7
            rows.append((day, t, setup, side, grade, 1.2, 1.0, 1.1, "small", 100.0, 500.0, "demo", "Demo", "synthetic",
                         *(r if done else [None] * 9)))
    d.write("INSERT INTO pv_calls VALUES (" + ",".join("?" * 23) + ")", rows, many=True)
    legs = json.dumps([{"qty": -1, "right": "P", "strike": 95.0, "expiry": "2026-10-16", "dte": 30}, {"qty": 1, "right": "P", "strike": 90.0, "expiry": "2026-10-16", "dte": 30}])
    cards = [(day, "XYZ", "Pullback to Support", "bull_put", "Bull put spread", "PASS" if k % 2 else "CHECK", "MGN", 100.0, -1.1, -1.0, 4.0, 1.0,
              legs, "2026-10-16", "demo", round(float(rng.normal(1, 4)), 3), 96.0, round(float(rng.normal(0.4, 1.5)), 4), round(float(rng.normal(10, 30)), 1), "expired", 0, 0)
             for k, day in enumerate(days[:60:12])]
    d.write("INSERT INTO options_cards VALUES (" + ",".join("?" * 22) + ")", cards, many=True)
    d.write("INSERT INTO income_cards VALUES (" + ",".join("?" * 18) + ")",
            ("2026-11-02", "MSFT", "itm_diag", "MGN", "PASS", 420.0, 60.0, 59.0, 340.0, "2027-12-17", 430.0, "2026-12-04", 6.5, 0.28, -2.1, "demo", "open", "range"))
    for day, mine, app in (("2026-11-16", "quiet", "quiet"), ("2026-11-18", "normal", "quiet"), ("2026-11-20", "rough", "normal")):
        d.write("INSERT INTO market_calls VALUES (?,?,?,?,?)", (day, mine, app, 18.0, stamp))
    signal_log(d)
    _DB["db"] = d
    return d


def weekly(weeks=26, seed=9):
    rng = np.random.default_rng(seed)
    mons = pd.date_range(end="2026-11-23", periods=weeks, freq="W-MON")
    return {"accounts": [{"id": "MGN", "label": "MGN"}, {"id": "SMSF", "label": "SMSF"}],
            "weeks": [{"week": m.date().isoformat(), "acct": {a: {"pct": float(rng.normal(0.4, 1.4))} for a in ("MGN", "SMSF")}} for m in mons[::-1]]}


def learn_frames(n_tickers=4, n=700, seed=21):
    """(features, patterns) per ticker with the columns learning.py reads, standing in for C6's engine.analyse."""
    rng = np.random.default_rng(seed)
    out = {}
    idx = pd.bdate_range(end="2026-11-27", periods=n)
    for k in range(n_tickers):
        c = 50 * np.exp(np.cumsum(rng.normal(0.0004, 0.02, n)))
        f = pd.DataFrame({"Close": c, "vol_ratio": np.round(rng.lognormal(0, 0.4, n), 3)}, index=idx)
        for h in (5, 10, 20):
            f[f"fwd{h}"] = (f["Close"].shift(-h) / f["Close"] - 1) * 100
        f["wk_end"] = idx.day_of_week == 4
        p = pd.DataFrame(index=idx)
        for code in ("BRK26", "BRK26_LIGHT", "MA50", "RALLY_LIGHT", "WKUP", "WASH", "WASH_DAY", "LOW_HEAVY", "LOW_LIGHT", "HEAVY_SELL_LOW", "QUIET", "FAIL"):
            p[f"SIG_{code}"] = rng.random(n) < 0.02
        p["setup"] = np.where(p["SIG_BRK26"], "BRK26", "")
        out[f"DEMO{k}"] = (f, p)
    return out


def signal_log(d: Db, start="2026-08-03", end="2026-11-24", seed=17) -> None:
    """Synthetic ideas, daily marks and fills for the Signal log, written through the same functions the live log uses."""
    from trading_hub.core import clock

    from . import signals as SG
    rng = np.random.default_rng(seed)
    kinds = [("a14:SPX", "A14 put BWB", "SPX", 9000, 0.4, 2.2), ("f49:RUT", "F49 tent", "RUT", 6000, 0.5, 2.6),
             ("stock:bull_put", "Bull put spread", "XYZ", 380, 0.2, 6.0), ("stock:bull_call", "Bull call spread", "QRS", 210, -0.4, 7.0)]
    for i, day in enumerate(x for x in _bdays(start, end) for _ in range(2)):      # two ideas a day
        at = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(15, 5), tzinfo=clock.ET)
        rule, label, sym, risk, drift, vol = kinds[i % 4]
        index = sym in ("SPX", "RUT")
        take = i % 12 != 4 and i % 12 != 9
        k = float(round((6500 if sym == "SPX" else 2400 if sym == "RUT" else 100) * (1 + rng.normal(0, 0.02)), 0))
        exp = (dt.date.fromisoformat(day) + dt.timedelta(days=45)).strftime("%Y%m%d")
        w = 100 if index else 5
        half = 0.4 if index else 0.05
        px = (risk / 300 + 4, 4.0)
        right, step = ("C", w) if rule == "stock:bull_call" else ("P", -w)
        legs = [{"qty": q, "right": right, "strike": k + j * step, "expiry": exp, "tradingClass": sym + ("W" if index else ""), "bid": round(p - half, 2), "ask": round(p + half, 2)}
                for j, (q, p) in enumerate(zip((1, -1), px))]
        SG.add(d, source="index" if index else "stocks", rule=rule, sym=sym, name=f"{label} · {sym} {k:g}/{k + step:g}{right}", legs=legs,
               state=("passes" if index else "take") if take else ("fails" if index else "watch"), take=take, track=index or take,
               entry={"max_loss": float(risk), "max_profit": float(risk) * 1.4}, exits={"card": "A14" if index else "Stocks", "tp": 4, "stop": -6, "time_dte": 21},
               inputs={"label": label, "spot": k, "vix": round(float(rng.normal(17, 1.5)), 2), "term": round(float(rng.normal(0.88, 0.03)), 3),
                       "gates": [{"name": "VIX/VIX3M", "ok": take, "value": 0.88 if take else 0.97}]}, now=at)
        if take and i % 3 == 0:
            fills = [{"account": "MGN", "side": "BOT" if lg["qty"] > 0 else "SLD", "shares": 1, "strike": lg["strike"], "right": right, "expiry": exp,
                      "tradingClass": lg["tradingClass"], "secType": "OPT", "commission": 1.36, "time": (at + dt.timedelta(minutes=9)).isoformat(),
                      "price": round((lg["bid"] + lg["ask"]) / 2 + (0.5 if lg["qty"] > 0 else -0.5) * half * float(rng.uniform(0.2, 1.1)), 2)} for lg in legs]
            SG.match_fills(d, {"fills_today": fills}, at + dt.timedelta(minutes=10))
            if i % 6 == 0:
                out = at + dt.timedelta(minutes=40)
                SG.match_fills(d, {"fills_today": fills + [{**f, "side": "SLD" if f["side"] == "BOT" else "BOT", "price": round(f["price"] + float(rng.normal(0, 0.4)), 2),
                                                            "time": out.isoformat()} for f in fills]}, out)
        for s in SG.open_tracked(d):
            if s["day"] == day or i % 2:
                continue
            days = (dt.date.fromisoformat(day) - dt.date.fromisoformat(s["day"])).days
            g = np.random.default_rng(s["id"])
            pct = float(np.cumsum(g.normal(next(x[4] for x in kinds if x[0] == s["rule"]) / (1 if s["take"] else -2), next(x[5] for x in kinds if x[0] == s["rule"]) / 2, days + 1))[-1])
            shift = pct / 100 * s["entry"]["max_loss"] / 100
            rows = {SG.tws_leg(lg): {"bid": round(max(0.0, lg["bid"] + (shift if lg["qty"] > 0 else 0)), 2), "ask": round(max(0.05, lg["ask"] + (shift if lg["qty"] > 0 else 0)), 2)}
                    for lg in s["legs"]}
            SG.mark(d, s, rows, at + dt.timedelta(minutes=45), spot=s["inputs"]["spot"], term=0.88)
