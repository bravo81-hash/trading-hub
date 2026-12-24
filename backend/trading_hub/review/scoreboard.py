"""Process scoreboard (B6): process over P&L (the 10 Nov 2026 decision). A daily read of the week ahead scored later,
what the book limits said each day, an automatic log of whether each new position followed the rules, and drawdown.
Ported from OD desk/process.py. Information only: nothing here sizes, blocks or places anything.

SPX closes come from bars_daily (^GSPC, C4) and weekly NAV changes from C2's account_daily, both only when present.
"""
from __future__ import annotations

import logging

import datetime as dt
import json

from trading_hub.core import calendar, clock
from trading_hub.risk.limits import loosest, value_for

ET = clock.ET
FROM = "2026-11-11"  # limits are scored against entries from here
CALLS = ("quiet", "normal", "rough")
AHEAD, QUIET, ROUGH = 5, -0.5, -2.0  # SPX's worst close over the next 5 sessions against the call day's close, %
WHY = {"aside": "entered with VIX/VIX3M in backwardation", "a14size": "loss at the stop above the rule's share of NAV", "a14add": "size added after entry",
       "a14dte": "entered outside the DTE window", "a14day": "entered on a day the entry rule didn't allow", "a14week": "a second id on the ticker in one week", "a14cap": "more ids on the ticker than the cap",
       "a14window": "adjusted on a non-window day", "cap": "risk above the Journal's cap", "stop": "held past the hard stop", "time": "held past the time stop",
       "adjust": "more adjustments than the card allows", "gate": "calendar entered outside its gates", "limits": "the account was over your limits at entry"}

_log = logging.getLogger(__name__)  # not "log": the decision-log function below has that name


# from: OD desk/process.py:26 (_stamp)
def _stamp(now=None):
    return (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc).isoformat(timespec="seconds")


# from: OD desk/process.py:54 (_closes; bars_daily is C4's table, read only when present)
def _closes(db):
    if not db.has_table("bars_daily"):
        return []
    return [(r["date"], r["c"]) for r in db.query("SELECT date, c FROM bars_daily WHERE symbol='^GSPC' AND c>0 AND date>='1990-01-01' ORDER BY date")]


# from: OD desk/recorder.py:28 (session_date)
def session_date(now=None):
    """Trading session the data belongs to: weekends and pre-open map to the prior weekday."""
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(ET)
    d = now.date()
    if now.weekday() < 5 and (now.hour, now.minute) < (9, 30):
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


# from: OD desk/process.py:31 (outcome)
def outcome(worst):
    return "rough" if worst <= ROUGH else "quiet" if worst > QUIET else "normal"


# from: OD desk/process.py:35 (app_call)
def app_call(risk):
    """The desk's own read, from the readiness bar's odds of a 5% drop: under 17% quiet, 23% or more rough."""
    return None if risk is None else "rough" if risk >= 23 else "quiet" if risk < 17 else "normal"


# from: OD desk/process.py:40 (save_call)
def save_call(db, mine=None, risk=None, now=None, closes=None):
    """Today's read (US session date). Yours can change until the session is over; the desk's is written beside it from the same moment."""
    if mine is not None and mine not in CALLS:
        return {"error": f"A call is one of: {', '.join(CALLS)}."}
    d = session_date(now).isoformat()
    row = (db.query("SELECT * FROM market_calls WHERE date=?", (d,)) or [{}])[0]
    mine, app = mine or row.get("mine"), app_call(risk) or row.get("app")
    if not mine and not app:
        return calls(db, now, closes)
    db.write("INSERT OR REPLACE INTO market_calls VALUES (?,?,?,?,?)", (d, mine, app, risk if risk is not None else row.get("risk"), _stamp()))
    return calls(db, now, closes)


# from: OD desk/process.py:58 (calls)
def calls(db, now=None, closes=None):
    """Every call with what the week then did, and the score: yours, the desk's, and always saying 'quiet' (the commonest week)."""
    px = closes if closes is not None else _closes(db)
    at = {d: i for i, (d, _) in enumerate(px)}
    rows, score = [], {"n": 0, "mine": 0, "mine_n": 0, "app": 0, "app_n": 0, "quiet": 0}
    for r in db.query("SELECT * FROM market_calls ORDER BY date"):
        i, out, worst, seen = at.get(r["date"]), None, None, 0
        if i is not None:
            nxt = [c for _, c in px[i + 1:i + 1 + AHEAD]]
            seen = len(nxt)
            worst = round(100 * (min(nxt) / px[i][1] - 1), 2) if nxt else None
            if seen == AHEAD or (worst is not None and worst <= ROUGH):  # a rough week is known as soon as it happens
                out = outcome(worst)
        if out:
            score["n"] += 1
            score["quiet"] += out == "quiet"
            for k in ("mine", "app"):
                if r[k]:
                    score[k + "_n"] += 1
                    score[k] += r[k] == out
        rows.append({"date": r["date"], "mine": r["mine"], "app": r["app"], "worst": worst, "seen": seen, "outcome": out})
    today = session_date(now).isoformat()
    cur = next((r for r in rows if r["date"] == today), None) or {}
    w = [100 * (min(c for _, c in px[i + 1:i + 1 + AHEAD]) / px[i][1] - 1) for i in range(len(px) - AHEAD)]
    base = {k: round(100 * sum(1 for x in w if outcome(x) == k) / len(w)) for k in CALLS} if w else None
    return {"today": today, "mine": cur.get("mine"), "app": cur.get("app"), "rows": rows[::-1], "score": score, "base": base,
            "defs": {"ahead": AHEAD, "quiet": QUIET, "rough": ROUGH}}


# from: OD desk/process.py:89 (snap_day)
def snap_day(db, limits, now=None):
    """Which accounts were over the user's cap or stress limit this session (desk/risk.py limits), kept so a later entry can be read against it."""
    try:
        db.write("INSERT OR REPLACE INTO process_day VALUES (?,?,?)", (session_date(now).isoformat(), json.dumps(sorted(a["label"] for a in limits or [] if a.get("over"))), _stamp()))
    except Exception:
        pass  # a read-only copy or a locked file: the Risk grid still loads


# from: OD desk/process.py:98 (snap_sizes)
def snap_sizes(db, ready, now=None):
    """The readiness bar's size per strategy this session ({"A14 SPX": "Half size", ...}), kept so a midweek entry can be read against it.
    The last read of the session stands: entries are made in its last hour."""
    try:
        sizes = {x["name"]: x["size"] for x in (ready or {}).get("strategies") or []}
        if sizes:
            db.write("INSERT OR REPLACE INTO process_sizes VALUES (?,?,?)", (session_date(now).isoformat(), json.dumps(sizes), _stamp()))
    except Exception:  # noqa: BLE001 - the day's size record is then missing (shown as missing), but say why (BUG-12)
        _log.warning("process_sizes not recorded", exc_info=True)


# from: OD desk/process.py:110 (size_on)
def size_on(db, date, name):
    try:
        r = db.query("SELECT sizes FROM process_sizes WHERE date=?", (date,))
    except Exception:
        return None
    return json.loads(r[0]["sizes"]).get(name) if r else None


# from: OD desk/process.py:118 (over_on)
def over_on(db, date):
    r = db.query("SELECT over FROM process_day WHERE date=?", (date,))
    return set(json.loads(r[0]["over"])) if r else None


# from: OD desk/process.py:124 (log)
def log(db, J, since=None):
    """One line per decision (twins in two accounts together): as planned, or how it differed. Built from the Journal's own checks on
    the fills, counting only rules that existed at the time, plus the book limits from FROM. Nothing is typed."""
    notes = {r["trade_key"]: r["note"] for r in db.query("SELECT trade_key, note FROM journal_notes")}
    start = since or min(J.get("rules_from", {}).values() or [FROM])
    by = {}
    for r in J.get("book", []):
        if (r["exit_us"] or r["entry_us"]) < start and not r["open"]:
            continue
        failed = [c[0] for c in r.get("checks") or [] if c[2] and not c[1]]
        live = sum(1 for c in r.get("checks") or [] if c[2])
        if r["entry_us"] >= FROM:
            over = over_on(db, r["entry_us"])
            if over is not None:
                live += 1
                if r["acct"] in over:
                    failed.append("limits")
        d = by.setdefault(r["decision"], {"decision": r["decision"], "name": r["name"], "ticker": r["ticker"], "strategy": r["strategy"], "entry": r["entry_us"],
                                          "exit": r["exit_us"], "open": r["open"], "accts": [], "key": r["key"], "failed": [], "checks": 0})
        d["accts"].append(r["acct"])
        d["open"] = d["open"] or r["open"]
        d["checks"] = max(d["checks"], live)
        d["failed"] += [f for f in failed if f not in d["failed"]]
        d["note"] = d.get("note") or notes.get(r["key"])
    rows = sorted((d for d in by.values() if d["checks"]), key=lambda d: max(d["entry"], d["exit"] or ""), reverse=True)
    for d in rows:
        d["planned"] = not d["failed"]
        d["why"] = [WHY.get(f, f) for f in d["failed"]]
    n = len(rows)
    return {"rows": rows, "n": n, "planned": sum(d["planned"] for d in rows), "since": start}


# from: OD desk/process.py:160 (drawdown)
def drawdown(W):
    """Each account's fall from its own peak, on weekly NAV change with deposits and withdrawals taken out (accounts.weekly)."""
    out = {}
    for a in W.get("accounts", []):
        idx, peak, series, worst = 100.0, 100.0, [], 0.0
        for w in reversed(W["weeks"]):
            p = (w["acct"].get(a["id"]) or {}).get("pct")
            if p is None:
                continue
            idx *= 1 + p / 100
            peak = max(peak, idx)
            dd = 100 * (idx / peak - 1)
            worst = min(worst, dd)
            series.append({"d": w["week"], "v": round(dd, 2)})
        if series:
            out[a["label"]] = {"now": series[-1]["v"], "worst": round(worst, 2), "series": series, "weeks": len(series)}
    return out


FALL_OLD = 5     # sessions without a new account value after which "inside" is no longer said


def fall_lines(dd, cfg, asof=None, today=None):
    """Each account's fall from peak beside the level he typed for it (risk.limits key "fall"): {label: {now, worst, weeks, since, asof,
    level, pending, state}}. state: off (he set none), ok, over, or unknown (the last account value is too old to call it inside).
    Information only: nothing is blocked, closed or sized by it. The level is his; no backtest stands behind any number."""
    today, out = today or clock.us_date(), {}
    for a, d in dd.items():
        level, at = value_for(cfg["values"], "fall", a), (asof or {}).get(a)
        old = at is None or calendar.trading_days_between(dt.date.fromisoformat(at), today) > FALL_OLD
        state = "off" if level is None else "over" if -d["now"] >= level else "unknown" if old else "ok"
        wait = next((p for p in cfg["pending"] if p["key"] in (f"fall@{a}", "fall")), None)
        out[a] = {"now": d["now"], "worst": d["worst"], "weeks": d["weeks"], "since": d["series"][0]["d"], "asof": at, "old": old, "level": level, "state": state,
                  "pending": wait and {"new": wait["new"], "effective": wait["effective"]}}
    return out


def _config_flows(settings):
    """settings pnl.cash_flows use aliases ({date, account: MGN, amount}); stored rows use IDs (same mapping as api/pnl.py)."""
    ids = {k: str(v) for k, v in (settings.get("accounts") or {}).items()}
    return [{**f, "date": str(f.get("date")), "account": ids.get(f.get("account"), f.get("account"))}
            for f in (settings.get("pnl") or {}).get("cash_flows") or []]


def weekly_from_db(db, settings=None, weeks=260):
    """accounts.weekly's shape ({accounts, weeks}) from C2's P&L history, or None when there is no NAV history.

    Uses pnl.history.grid, so deposits, withdrawals and transfers (Flex flows plus settings pnl.cash_flows) are taken out of each
    week's change, and every account is an alias ("MGN", "Account 1"): an IBKR account ID never leaves this function.
    """
    if not db.has_table("account_daily"):
        return None
    from trading_hub.pnl import history
    from trading_hub.positions.service import Aliases
    settings = settings or {}
    ids = [r["account"] for r in db.query("SELECT DISTINCT account FROM account_daily")]
    alias = Aliases(settings.get("accounts"), ids)
    g = history.grid(history.Store(db.con, db.lock), alias, _config_flows(settings), weeks=weeks)
    if not g["accounts"]:
        return None
    out = [{"week": w["key"], "acct": {a: {"pct": c["pct"]} for a, c in w["acct"].items()}} for w in g["weeks"]]
    asof: dict = {}      # the last day each account's value was stored
    for w in g["weeks"]:
        for a, c in w["acct"].items():
            if c["daily"]:
                asof[a] = max(asof.get(a, ""), c["daily"][-1]["date"])
    return {"accounts": [{"id": a, "label": a} for a in g["accounts"]], "weeks": out, "asof": asof}


# from: OD desk/process.py:181 (payload; journal, weekly NAV and limits injected)
def payload(db, J, W=None, limits=None, risk=None, now=None, closes=None):
    c = save_call(db, None, risk, now, closes) if risk is not None else calls(db, now, closes)
    try:
        lg = log(db, J)
    except Exception as e:  # noqa: BLE001  shown, not hidden
        lg = {"error": f"Log unavailable: {e}", "rows": [], "n": 0, "planned": 0}
    dd = drawdown(W) if W else {"status": "missing", "why": "no NAV history yet (account_daily)"}
    v = limits or {}
    return {"calls": c, "log": lg, "drawdown": dd,
            "limits": {"cap_pct": loosest(v.get("cap:A14")), "limit_pct": loosest(v.get("stress")), "caps": {k: loosest(x) for k, x in v.items()}} if limits else None,
            "from": FROM}
