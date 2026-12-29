"""Trade journal (I1a-j) and its export/import (L5): every trade in the newest ONE export with its legs, how it got there,
the market around it, what it risked (positions.py) and how it was run, plus everything typed in (notes, tags, tickets,
overrides, post-mortems, plan log). Ported from OD desk/journal.py.

P&L fluctuation (exact data only): the price path (underlying closes through the trade, from index_daily when present) and,
where this app recorded it, the marked path (trade_pnl at each session close) for the true MAE/MFE.

BUG-7 (FEATURES.md section 6): OD looked up "NAV now" with dt.date.today() (the computer's Melbourne date, a US date that
may not exist yet). Here it is clock.us_date(now): the US session date.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import uuid

import pandas as pd

from trading_hub.core import clock

from . import a14_scoring as a14rules
from . import one_report as one
from . import positions
from .trades import classify, fix_name, labels, one_start, stored_optionstrat

SYD = dt.timezone(dt.timedelta(hours=10))  # ONE times are Sydney local; -14h gives the US session date (AEDT)
# The guest's rules of thumb and the desk's filters: every one can be changed in Journal > Settings
DEFAULTS = {"cap_warn_pct": 1.0, "cap_pct": 2.0, "loss_bar": 30, "cv_max": 10.0, "skew_min": 0.5, "extreme_x": 2.5, "streak_n": 4,
            "revenge_minutes": 30, "revenge_loss_r": 0.25, "revenge_size": 1.25, "roll_minutes": 60, "creep_x": 2.0}
# Everything a person typed or the page logged: no report can rebuild these, so export/import carry them
MANUAL = ("journal_notes", "journal_settings", "journal_tags", "journal_tickets", "journal_overrides", "journal_reviews", "journal_planlog")


def _now(now=None):
    return clock.now_et(now).isoformat(timespec="seconds")


# from: OD desk/journal.py:47 (_us)
def _us(t):
    """ONE local (Sydney) timestamp -> US session date (ISO)."""
    return (t - dt.timedelta(hours=14)).date().isoformat() if t else None


# from: OD desk/journal.py:71 (_context)
def _context(t, load):
    """Market at entry and the underlying's path through the trade."""
    d0, d1 = _us(t["open"]), _us(t["close"])
    out = {"entry": d0, "exit": d1}
    vix, v3 = load("VIX"), load("VIX3M")
    a = lambda s, d: float(s[s.index <= d].iloc[-1]) if d and len(s) and len(s[s.index <= d]) else None  # noqa: E731
    out["vix"] = a(vix, d0)
    v3m = a(v3, d0)
    out["ivts"] = out["vix"] / v3m if out["vix"] and v3m else None
    und = t["underlying"] if t["underlying"] in ("SPX", "RUT", "NDX") else None
    if und and d0 and len(s := load(und)):
        pre = s[s.index <= d0]
        if len(pre) >= 20:
            out["vs_sma20"] = 100 * (float(pre.iloc[-1]) / float(pre.iloc[-20:].mean()) - 1)
        seg = s[(s.index >= d0) & (s.index <= (d1 or s.index[-1]))]
        if len(seg):
            base = float(seg.iloc[0])
            out["path"] = [{"d": k, "v": float(v)} for k, v in seg.items()]
            out["move"] = 100 * (float(seg.iloc[-1]) / base - 1)
            out["maxdn"] = 100 * (float(seg.min()) / base - 1)
            out["maxup"] = 100 * (float(seg.max()) / base - 1)
    return out


# from: OD desk/journal.py:96 (_realised_path)
def _realised_path(t):
    """Cumulative realised P&L at each leg close, in time order (commissions are inside the leg P&L)."""
    ev = sorted([lg for lg in t["legs"] if lg["close"] and lg["pnl"] is not None], key=lambda lg: lg["close"])
    pts, run = [{"t": t["open"].isoformat() if t["open"] else None, "v": 0.0, "what": "open"}], 0.0
    for lg in ev:
        run += lg["pnl"]
        pts.append({"t": lg["close"].isoformat(), "v": round(run, 2), "what": f"{lg['side']} {lg['qty']:g} {lg['strike'] or ''}{lg['right']}"})
    # merge legs closed in the same minute (one adjustment ticket)
    merged = []
    for p in pts:
        if merged and p["t"] and merged[-1]["t"] and p["t"][:16] == merged[-1]["t"][:16]:
            merged[-1] = {**p, "what": merged[-1]["what"] + ", " + p["what"] if merged[-1]["what"] != "open" else p["what"]}
        else:
            merged.append(p)
    return merged


# from: OD desk/journal.py:118 (_adjustments)
def _adjustments(t):
    if not t["open"]:
        return 0
    stamps = {lg["open"].strftime("%Y%m%d%H%M") for lg in t["legs"] if lg["open"] and (lg["open"] - t["open"]).total_seconds() > 600}
    stamps |= {lg["close"].strftime("%Y%m%d%H%M") for lg in t["legs"] if lg["close"] and t["close"] and (t["close"] - lg["close"]).total_seconds() > 600}
    return len(stamps)


# from: OD desk/journal.py:126 (suggest_note)
def suggest_note(t, ctx, adj, swing):
    """One plain-English line from the data: the outcome and what most likely drove it."""
    ret, dit, pnl = t["ret"] or 0, max(t["dit"] or 1, 1), t["pnl"] or 0
    win = pnl > 0
    bits = []
    if win and dit <= 5 and ret >= 4:
        bits.append(f"fast win: {ret:.1f}% in {int(dit)} days")
    elif win and ret / dit < 0.15:
        bits.append(f"slow capital: {ret / dit:.2f}%/day over {int(dit)} days")
    elif win:
        bits.append(f"won {ret:.1f}% in {int(dit)} days")
    else:
        bits.append(f"lost {abs(ret):.1f}% in {int(dit)} days")
    if adj >= 8:
        bits.append(f"{adj} adjustments — management-heavy")
    elif adj == 0 and win:
        bits.append("no adjustments needed")
    md = ctx.get("maxdn")
    if md is not None and md <= -3:
        bits.append(f"{'survived' if win else 'hit by'} a {abs(md):.1f}% drop in {t['underlying']}")
    if t["strategy"] in ("TimeEdge", "TimeZone", "Triple Cal") and ctx.get("ivts") and ctx["ivts"] >= 0.90:
        bits.append(f"entered at VIX/VIX3M {ctx['ivts']:.2f} (0.90+: calendars lost on average there since 2009)")
    if t["strategy"] == "A14" and ctx.get("vs_sma20") is not None and ctx["vs_sma20"] < 0:
        bits.append("entered below the 20-day average (weaker A14 setup)")
    if swing and swing.get("mae") is not None and win and swing["mae"] < -0.5 * abs(pnl):
        bits.append(f"was {swing['mae']:,.0f} down at worst before recovering")
    s = "; ".join(bits[:3])
    return s[0].upper() + s[1:] + "."


# from: OD desk/journal.py:161 (_heat)
def _heat(rows):
    """Open risk at each entry, per account: what else was on when this one went on, this one included."""
    for r in rows:
        live = [x for x in rows if x["acct"] == r["acct"] and x["entry"] <= r["entry"] and (x["close"] is None or x["close"] > r["entry"])]
        r["heat_n"] = len(live)
        r["heat_noplan"] = sum(1 for x in live if x["plan"] is None)
        r["heat_plan_pct"] = 100 * sum(x["plan"] or 0 for x in live) / r["nav"] if r["nav"] else None
        r["heat_risk_pct"] = 100 * sum(x["risk0"] for x in live) / r["nav"] if r["nav"] else None


# from: OD desk/journal.py:171 (heat_series)
def heat_series(rows, nav):
    """{account: [{d, plan, risk, n}]} on every session a position opened or closed. Planned loss leaves out trades with no card."""
    out = {}
    for acct in sorted({r["acct"] for r in rows}):
        mine = [r for r in rows if r["acct"] == acct]
        pts = []
        for d in sorted({r["entry_us"] for r in mine} | {r["exit_us"] for r in mine if r["exit_us"]}):
            live = [r for r in mine if r["entry_us"] <= d and (r["exit_us"] is None or r["exit_us"] > d)]
            usd = nav(mine[0]["ib"], d)
            if usd:
                pts.append({"d": d, "plan": round(100 * sum(r["plan"] or 0 for r in live) / usd, 2), "risk": round(100 * sum(r["risk0"] for r in live) / usd, 1), "n": len(live)})
        out[acct] = pts
    return out


# from: OD desk/journal.py:52 (parse; path and name fixes passed in)
def parse(path, name_fixes=None):
    rows, path, _ = one.read(path)
    trades = []
    for r in rows:
        legs = []
        for lg in r["legs"]:
            if not lg["close"]:
                continue
            m = re.search(r"(\d{6})([CP])(\d{8})$", lg["symbol"].replace(" ", ""))
            legs.append({"open": lg["open"], "side": lg["side"], "qty": lg["qty"], "symbol": lg["symbol"], "expiry": lg["expiry"],
                         "right": m.group(2) if m else lg["type"][:1], "strike": int(m.group(3)) / 1000 if m else None,
                         "open_px": lg["open_px"], "comm": lg["comm"], "close": lg["close"], "close_px": lg["close_px"], "dit": lg["dit"], "pnl": lg["pnl"]})
        trades.append({"key": f"{r['account']}#{r['trade_id']}", "group": r["account"], "status": r["status"], "underlying": r["underlying"],
                       "expiry": r["expiration"], "trade_id": r["trade_id"], "name": fix_name(r["name"], name_fixes), "raw_name": r["name"], "open": one.when(r["opened"]),
                       "close": one.when(r["closed"]), "dte": r["dte"], "dit": r["dit"], "margin": r["margin"], "comms": r["comms"],
                       "pnl": r["pnl"], "ret": r["ret"], "legs": legs, "strategy": classify(r["account"], r["name"])})
    return trades, path


# from: OD desk/journal.py:113 (_marked_path)
def mark_key(key: str) -> str:
    """One spelling for a trade's daily-mark key: ONE's account number prefix ("1.A14+HV7#191") is dropped,
    so the risk feed (normalised account) and the journal (raw ONE group) read and write the same rows."""
    return re.sub(r"^\d+\.\s*", "", key or "")


def _marked_path(db, key):
    keys = sorted({key, mark_key(key)})
    rows = db.query(f"SELECT date, pnl FROM trade_pnl WHERE trade_key IN ({','.join('?' * len(keys))}) ORDER BY date", tuple(keys))
    by_day = {r["date"]: r["pnl"] for r in rows if r["pnl"] is not None}  # both spellings on one day: either is the same mark
    return [{"d": d, "v": v} for d, v in sorted(by_day.items())]


# from: OD desk/journal.py:156 (settings)
def settings(db):
    saved = {r["key"]: r["value"] for r in db.query("SELECT key, value FROM journal_settings")}
    return {k: saved.get(k, v) for k, v in DEFAULTS.items()}


def account_alias(settings_: dict, group: str) -> str | None:
    """ONE group -> account alias (positions.one_accounts), the label every Review view uses. Never an IBKR ID."""
    amap = ((settings_ or {}).get("positions") or {}).get("one_accounts") or {}
    return amap.get(re.sub(r"^\d+\.\s*", "", group or "").strip())


# from: OD desk/journal.py:186 (book; BUG-7 fixed at :240; NAV, size and cap lookups are injected)
def book(db, trades, ctxs, cfg, pos, *, hub_settings=None, nav=None, size_on=None, cap_on=None, now=None):
    """Every position with what it risked and how it was run, closed and open, twins and rolls resolved. All amounts USD."""
    nav = nav or (lambda acct, day: None)
    rows, pending = [], []
    for t in trades:
        p = pos.get(t["key"])
        if not p or p["risk0"] <= 0:
            pending.append(t["key"])
            continue
        ctx, done = ctxs.get(t["key"]) or {}, t["status"] != "Open"
        ib = account_alias(hub_settings, t["group"])
        exp = dt.datetime.strptime(t["expiry"], "%d/%m/%Y").date() if t["expiry"] else None
        close, entry_us = (t["close"] if done else None), _us(p["entry"])
        rows.append({"key": t["key"], "keys": [t["key"]], "trade_id": t["trade_id"], "name": t["name"], "group": t["group"], "ib": ib, "acct": ib or t["group"],
                     "strategy": t["strategy"], "labels": labels(t["group"], t["raw_name"]), "ticker": t["underlying"], "expiry_iso": exp.isoformat() if exp else None,
                     "entry": p["entry"], "close": close, "open": not done, "entry_us": entry_us, "exit_us": _us(close),
                     "dte0": (exp - dt.date.fromisoformat(entry_us)).days if exp else None, "dte_exit": (exp - dt.date.fromisoformat(_us(close))).days if exp and close else None,
                     "dit": t["dit"], "pnl": t["pnl"] if done else None, "ret": t["ret"], "margin": t["margin"], "comms": t["comms"], "risk0": p["risk0"], "peak": p["peak"],
                     "adj": p["adj"], "risk_days": p["risk_days"], "lots0": p["lots0"], "lots_peak": p["lots_peak"], "capped": p["capped"],
                     "r": t["pnl"] / p["risk0"] if done and t["pnl"] is not None else None, "vix": ctx.get("vix"), "ivts": ctx.get("ivts"), "vs20": ctx.get("vs_sma20")})
    positions.resolve_twins(rows)
    positions.link_rolls(rows, cfg["roll_minutes"])
    rows = positions.chains(rows)
    a14rules.score_fields(rows, pos, size_on)
    for r in rows:
        stop = (positions.CARDS.get(r["strategy"]) or {}).get("stop")
        r["decision"] = positions.decision_id(r["ticker"], r["strategy"], r["expiry_iso"], r["entry_us"])
        r["nav"] = nav(r["ib"], r["entry_us"])
        r["plan"] = r["risk0"] * stop / 100 if stop else None
        for k, v in (("plan_pct", r["plan"]), ("risk_pct", r["risk0"]), ("peak_pct", r["peak"])):
            r[k] = 100 * v / r["nav"] if r["nav"] and v is not None else None
        r["creep"] = r["peak"] / r["risk0"]
        r["rod"] = 100 * r["pnl"] / r["risk_days"] if r["close"] and r["risk_days"] > 0 else None
        marks = [m["v"] for k in r["keys"] for m in _marked_path(db, k)]
        r["mae_r"] = min(marks + [0]) / r["risk0"] if marks else None
        r["mfe_r"] = max(marks + [0]) / r["risk0"] if marks else None
        r["checks"] = positions.rule_checks(r, cfg["cap_pct"], cap_on)
        live = [c for c in r["checks"] if c[2]]
        r["followed"] = all(c[1] for c in live) if live else None
        r["followed_ever"] = all(c[1] for c in r["checks"]) if r["checks"] else None
    _heat(rows)
    heat = heat_series(rows, nav)
    decisions = positions.fold(rows)
    flags = positions.behaviour(decisions, cfg)
    plans = {}
    for r in rows:
        if r["plan"] is not None:
            plans[r["decision"]] = plans.get(r["decision"], 0) + r["plan"]
    extreme, avg_loss = positions.extreme_flags(decisions, plans, cfg["extreme_x"])
    tickets = positions.link_tickets(decisions, db.query("SELECT * FROM journal_tickets"))
    nav_now = {}
    today_us = clock.us_date(now).isoformat()  # BUG-7: OD had dt.date.today() (local date) here
    for label in sorted({r["acct"] for r in rows if r.get("ib")}):
        usd = nav(label, today_us)
        if usd:
            nav_now[label] = round(usd)
    for r in rows:
        r.update(flags.get(r["decision"], {}), extreme=extreme.get(r["decision"], []), ticket=tickets.get(r["decision"]))
        r["entry"], r["close"] = r["entry"].isoformat(), r["close"].isoformat() if r["close"] else None
        for k in ("labels", "ib", "group"):
            r.pop(k, None)
    rows.sort(key=lambda r: r["entry"])
    exits = {k: r["exit_us"] for r in rows for k in r["keys"]}
    return {"rows": rows, "pending": pending, "heat": heat, "avg_loss_r": avg_loss, "nav_now": nav_now, "nav_day": today_us,
            "streak_now": positions.streak_now(decisions), "plan": positions.plan_scores(db.query("SELECT * FROM journal_planlog"), pos, exits)}


# from: OD desk/journal.py:254 (history; reads the one-time OptionStrat import, not a live file)
def history(db, hub_settings=None):
    """Wins and losses before ONE took over, by strategy. OptionStrat kept no legs or margin, so there is no R for these."""
    cut = dt.date.fromisoformat(one_start(hub_settings))
    out = {}
    for t in stored_optionstrat(db):
        if t["opened"] and t["opened"] < cut and t["pnl"] is not None:
            c = out.setdefault(t["strategy"], {"n": 0, "losses": 0, "pnl": 0.0})
            c["n"] += 1
            c["losses"] += int(t["pnl"] <= 0)
            c["pnl"] += t["pnl"]
    return out


# from: OD desk/journal.py:276 (manual)
def manual(db):
    """What was typed in, read back for the page and the export."""
    return {t: [dict(r) for r in db.query(f"SELECT * FROM {t}")] for t in MANUAL}


# from: OD desk/journal.py:303 (due)
def due(J):
    """What the journal is owed, for the Desk badge: post-mortems not yet written, and the winning streak as it stands."""
    done, seen, items = {r["decision"] for r in J["manual"]["journal_reviews"]}, set(), []
    for r in J["book"]:
        if r["extreme"] and r["decision"] not in done and r["decision"] not in seen:
            seen.add(r["decision"])
            items.append({"decision": r["decision"], "ticker": r["ticker"], "strategy": r["strategy"], "why": r["extreme"], "exit": r["exit_us"]})
    return {"due": items, "streak": J["streak_now"], "streak_n": J["settings"]["streak_n"]}


# from: OD desk/journal.py:315 (_build; inputs injected: report paths, series loader, NAV/size/cap lookups)
def build(db, *, report=None, detail=None, load=None, hub_settings=None, nav=None, size_on=None, cap_on=None, now=None, pos=None):
    fixes = ((hub_settings or {}).get("review") or {}).get("name_fixes")
    trades, path = parse(report, fixes)
    cfg = settings(db)
    notes = {r["trade_key"]: r["note"] for r in db.query("SELECT * FROM journal_notes")}
    raw = load or (lambda sym: pd.Series(dtype=float))  # no index history yet: no path, never a made-up one
    memo: dict = {}
    # once per symbol per build: seen live, _context re-read VIX, VIX3M and the index (100k+ rows) for every trade (~55 s)
    load = lambda sym: memo[sym] if sym in memo else memo.setdefault(sym, raw(sym))  # noqa: E731
    ctxs = {t["key"]: _context(t, load) for t in trades}
    pos = pos if pos is not None else positions.load(detail, now=None)
    bk = book(db, trades, ctxs, cfg, pos, hub_settings=hub_settings, nav=nav, size_on=size_on, cap_on=cap_on, now=now)
    side = {k: r for r in bk["rows"] for k in r["keys"]}
    out = []
    for t in trades:
        if t["status"] not in ("Closed", "Expired"):
            continue
        ctx = ctxs[t["key"]]
        rp = _realised_path(t)
        mp = _marked_path(db, t["key"])
        vals = [p["v"] for p in rp]
        swing = {"realised_min": min(vals) if vals else None, "realised_max": max(vals) if vals else None,
                 "mae": min([p["v"] for p in mp] + [0]) if mp else None, "mfe": max([p["v"] for p in mp] + [0]) if mp else None,
                 "marked_days": len(mp)}
        p, s = pos.get(t["key"]), side.get(t["key"])
        adj = p["adj"] if p else _adjustments(t)
        auto = suggest_note(t, ctx, adj, swing)
        adj_dates = sorted({_us(e) for e in p["events"][1:]}) if p else sorted(
            {_us(lg["open"]) for lg in t["legs"] if lg["open"] and t["open"] and (lg["open"] - t["open"]).total_seconds() > 600}
            | {_us(lg["close"]) for lg in t["legs"] if lg["close"] and t["close"] and (t["close"] - lg["close"]).total_seconds() > 600})
        out.append({"key": t["key"], "trade_id": t["trade_id"], "group": account_alias(hub_settings, t["group"]) or t["group"], "name": t["name"], "ticker": t["underlying"],
                    "strategy": s["strategy"] if s else t["strategy"], "expiry": t["expiry"], "open": t["open"].isoformat() if t["open"] else None,
                    "close": t["close"].isoformat() if t["close"] else None, "entry_us": ctx.get("entry"), "exit_us": ctx.get("exit"),
                    "dit": t["dit"], "dte": t["dte"], "margin": t["margin"], "comms": t["comms"], "pnl": t["pnl"], "ret": t["ret"],
                    "adjustments": adj, "adj_dates": adj_dates, "legs_n": len(t["legs"]), "swing": swing, "realised_path": rp, "marked_path": mp,
                    "ctx": {k: v for k, v in ctx.items() if k != "path"}, "path": ctx.get("path"),
                    "strikes": sorted({lg["strike"] for lg in t["legs"] if lg["strike"]}),
                    "entry_strikes": sorted({lg["strike"] for lg in t["legs"] if lg["strike"] and lg["open"] and t["open"]
                                             and (lg["open"] - t["open"]).total_seconds() <= 600}),
                    "legs": [{**lg, "open": lg["open"].isoformat() if lg["open"] else None, "close": lg["close"].isoformat() if lg["close"] else None}
                             for lg in t["legs"]],
                    "note": notes.get(t["key"]) or auto, "note_auto": auto, "note_edited": t["key"] in notes})
    out.sort(key=lambda x: x["close"] or "", reverse=True)
    return {"trades": out, "file": path, "book": bk["rows"], "pending": bk["pending"], "heat": bk["heat"],
            "avg_loss_r": bk["avg_loss_r"], "nav_now": bk["nav_now"], "nav_day": bk["nav_day"], "streak_now": bk["streak_now"], "plan": bk["plan"],
            "settings": cfg, "defaults": DEFAULTS, "history": history(db, hub_settings), "cards": positions.CARDS,
            "rules_from": {"card": positions.CARD_FROM, "gate": positions.GATE_FROM, "cap": positions.CAP_FROM, "a14": a14rules.FROM},
            "a14_rule": a14rules.rule(positions.CARDS["A14"]["stop"], positions.CARDS["A14"]["time"]), "manual": manual(db)}


# ------------------------------------------------------------------ what the page saves (POST + token in api/review.py)
# from: OD desk/journal.py:353 (save_note)
def save_note(db, key, note, now=None):
    note = (note or "").strip()
    if note:
        db.write("INSERT OR REPLACE INTO journal_notes VALUES (?,?,?)", (key, note[:2000], _now(now)))
    else:
        db.write("DELETE FROM journal_notes WHERE trade_key=?", (key,))
    return {"ok": True}


# from: OD desk/journal.py:367 (save_settings)
def save_settings(db, values, now=None):
    for k, v in (values or {}).items():
        if k in DEFAULTS:
            db.write("INSERT OR REPLACE INTO journal_settings VALUES (?,?,?)", (k, float(v), _now(now)))
    return {"ok": True, "settings": settings(db)}


# from: OD desk/journal.py:375 (save_tag)
def save_tag(db, b, now=None):
    db.write("INSERT OR REPLACE INTO journal_tags VALUES (?,?,?,?,?,?)", (b["decision"], "before" if b.get("phase") == "before" else "after", (b.get("mood") or "")[:30],
             b.get("confidence"), 1 if b.get("tired") else 0, _now(now)))
    return {"ok": True}


# from: OD desk/journal.py:382 (save_ticket)
def save_ticket(db, b, now=None):
    """A pre-commitment, written before the trade exists: the desk only sees a trade once it has filled."""
    worst, stop = float(b.get("worst") or 0), b.get("stop_pct")
    tid = b.get("id") or uuid.uuid4().hex[:12]
    db.write("INSERT OR REPLACE INTO journal_tickets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (tid, b.get("created") or _now(now), b.get("strategy"), (b.get("ticker") or "").upper(), b.get("account"), worst, stop, worst * float(stop) / 100 if stop else None,
              b.get("nav"), json.dumps(b.get("checklist") or {}), (b.get("mood") or "")[:30], b.get("confidence"), 1 if b.get("tired") else 0, (b.get("note") or "")[:300], _now(now)))
    return {"ok": True, "id": tid}


# from: OD desk/journal.py:393 (delete_ticket)
def delete_ticket(db, tid):
    db.write("DELETE FROM journal_tickets WHERE id=?", (tid,))
    return {"ok": True}


# from: OD desk/journal.py:399 (save_override)
def save_override(db, b, now=None):
    oid = b.get("id") or uuid.uuid4().hex[:12]
    db.write("INSERT OR REPLACE INTO journal_overrides VALUES (?,?,?,?,?,?,?)", (oid, b.get("decision"), (b.get("kind") or "other")[:20], (b.get("rule") or "")[:120],
             (b.get("why") or "")[:300], (b.get("rules_said") or "")[:120], _now(now)))
    return {"ok": True, "id": oid}


# from: OD desk/journal.py:407 (delete_override)
def delete_override(db, oid):
    db.write("DELETE FROM journal_overrides WHERE id=?", (oid,))
    return {"ok": True}


# from: OD desk/journal.py:413 (save_review)
def save_review(db, b, now=None):
    db.write("INSERT OR REPLACE INTO journal_reviews VALUES (?,?,?,?,?,?)", (b["decision"], (b.get("cause") or "")[:300], (b.get("emotion") or "")[:120],
             (b.get("rule_broken") or "")[:120], (b.get("lesson") or "")[:300], _now(now)))
    return {"ok": True}


# from: OD desk/journal.py:420 (log_plan; session date from core/clock)
def log_plan(db, items, sess=None, now=None):
    """What Trade plan said about each open trade, as it stood when last looked at that session. A trade with unpriced legs
    has no plan ("marks"): it is never logged, so a label read off a partial total can't be scored."""
    sess = sess or clock.us_date(now).isoformat()
    have = {r["trade_key"]: (r["act"], r["label"], r["adj"]) for r in db.query("SELECT * FROM journal_planlog WHERE date=?", (sess,))}
    rows = [(sess, i["key"], i.get("act"), i.get("label"), i.get("adj"), i.get("pct"), _now(now)) for i in items or []
            if i.get("key") and i.get("act") not in (None, "marks") and not i.get("partial")
            and have.get(i["key"]) != (i.get("act"), i.get("label"), i.get("adj"))]
    if rows:
        db.write("INSERT OR REPLACE INTO journal_planlog VALUES (?,?,?,?,?,?,?)", rows, many=True)
    return {"ok": True, "n": len(rows)}


# from: OD desk/journal.py:436 (export_manual) -- L5
def export_manual(db, now=None):
    return {"version": 1, "exported": _now(now), "tables": manual(db)}


# from: OD desk/journal.py:441 (import_manual) -- L5
def import_manual(db, body):
    """Put an export back. Rows with the same key are replaced by the file's; nothing else is touched."""
    n = 0
    for table, rows in ((body or {}).get("tables") or {}).items():
        if table in MANUAL and rows:
            cols = db.columns(table)
            db.write(f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [[r.get(c) for c in cols] for r in rows], many=True)
            n += len(rows)
    return {"ok": True, "rows": n}


# from: OD desk/journal.py:453 (snapshot_open; the risk book's open trades are passed in by C2)
def snapshot_open(db, open_trades, now=None):
    """Record every fully priced open trade's P&L for the current session (called after each risk refresh).

    P&L = ONE's realised P&L on closed legs (`one_pnl`, from the Detail fills) + open legs at the IBKR mid.
    A trade with closed legs but no realised figure, or any leg without a mark or entry price, is skipped:
    a part-priced day would put a wrong point in the path. Later refreshes in a session overwrite earlier ones,
    so the stored row is the last mark of the day."""
    sess = clock.us_date(now).isoformat()
    stamp = _now(now)
    rows = []
    for t in open_trades or []:
        legs = t.get("legs") or []
        if not legs or t.get("realized_missing") or t.get("one_pnl") is None:
            continue
        if any((lg.get("mark") or {}).get("mid") is None or lg.get("open_price") is None for lg in legs):
            continue  # only fully marked trades: a missing leg would distort the path
        unreal = sum((lg["mark"]["mid"] - lg["open_price"]) * lg["qty"] * 100 for lg in legs)
        key = mark_key(t.get("one_key") or t["id"])
        rows.append((sess, key, t.get("name"), t.get("account"), t.get("underlying"), round(t["one_pnl"] + unreal, 2), t.get("margin"), stamp))
    if rows:
        db.write("INSERT OR REPLACE INTO trade_pnl VALUES (?,?,?,?,?,?,?,?)", rows, many=True)
    return len(rows)
