"""11 Dec 2026 (Bhavik): System → Data sources. Every data source the hub reads, with its provider, when it
was last refreshed (ET and Melbourne), the date its data is for (`as_of`), a plain status and the update step that
refreshes it. Progress comes from the update runner (system.update): overall done/total plus each step's own share.

Status words: fresh · "N sessions behind" (daily data older than the last finished session) · stale (older than the
source's own limit in the session) · never (never fetched) · optional (a manual tool, never needed) · failed · waiting.
"""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime

from trading_hub.core import clock

PROVIDERS = ("TWS", "Yahoo", "CBOE", "Flex", "File", "Web")

# id, label, provider, refresh step (None = refreshed by its own loop), freshness name (None = the step's last run only),
# what it feeds (tooltip)
ROWS: list[tuple[str, str, str, str | None, str | None, str]] = [
    ("tws", "TWS connection", "TWS", None, "tws", "Read-only client 50 heartbeat · every TWS source"),
    ("ibkr_positions", "Positions", "TWS", "positions", "ibkr_positions", "Positions, Desk, reconciliation"),
    ("one_report", "ONE report", "File", "positions", "one_report", "ONE Summary/Detail export · Positions ↔ ONE"),
    ("ibkr_risk", "Greeks & margin", "TWS", "risk", "ibkr_risk", "Risk, Desk"),
    ("risk_marks", "Option marks", "TWS", "risk", "risk_marks", "Risk marks, P&L"),
    ("ibkr_pnl", "Today's P&L / NAV", "TWS", "pnl", "ibkr_pnl", "Book → P&L"),
    ("ibkr_flex", "IBKR statements", "Flex", "flex", "ibkr_flex", "P&L history, deposits"),
    ("index_chain", "Index chain SPX · RUT · VIX", "TWS", "index_chain", "index_chain", "Index A14, F49, board, live VIX gates"),
    ("fly_chains", "FLY chains", "TWS", "fly_chains", None, "Index FLY cards, What fits today"),
    ("held_chains", "Held stocks' chains", "TWS", "held_chains", "yahoo_chains", "Book → Stocks held, Chains chip"),
    ("expected", "Expected moves", "TWS", "expected", None, "Ideas → Market → Expected moves"),
    ("stocks_bars", "Stock candles & Ideas", "TWS", "find", "stocks_bars", "Ideas → Stocks → Ideas, ticker drawer candles"),
    ("yahoo", "Index & VIX closes", "Yahoo", "market", "yahoo", "Market, regime strip, readiness, 200-day"),
    ("cboe", "CBOE indexes", "CBOE", "market", "cboe", "VIX term structure, SKEW, closes"),
    ("breadth", "Breadth", "Yahoo", "market", "breadth", "Ideas → Market → Breadth, heads-up"),
    ("members", "Index members", "Web", "market", "members", "Breadth universe"),
    ("macro", "Macro bars", "Yahoo", "macro", None, "Ideas → Market → Macro ETFs"),
    ("heads", "Heads-up", "Web", "heads", None, "Today → Book and events: events, futures, leaders"),
    ("forexfactory", "Forex Factory calendar", "Web", "market", "forexfactory", "Economic calendar"),
    ("tradingview_cal", "TradingView calendar", "Web", "market", "tradingview_cal", "Economic calendar"),
    ("fed_fomc", "Fed FOMC dates", "Web", "market", "fed_fomc", "Event gates"),
    ("iv_sweep", "Stock IV sweep", "Yahoo", None, "iv_sweep", "IV rank / percentile (runs by itself after the close)"),
    ("ishares", "iShares IWM holdings", "Web", None, "ishares", "Russell universe (weekly)"),
    ("recorder", "Surface recorder", "TWS", None, "recorder", "Vol surface history"),
    ("signal_log", "Signal log", "File", None, "signal_log", "Review → Signal log"),
    ("stooq", "Stooq", "Web", None, "stooq", "Fallback closes"),
    ("review_backtest", "Backtest (model)", "File", None, "review_backtest", "Review → Backtest (manual)"),
]
OPTIONAL = {"review_backtest", "signal_log", "stooq"}   # manual tools and the keyless backup source: never fetched reads "optional" even before their module registers
DAILY = {"yahoo", "cboe", "stocks_bars", "breadth", "macro"}   # daily data: judged by sessions behind
CBOE_CORE = ("VIX", "VIX3M", "VIX9D")
# 13 Dec (sync audit #2): the "Index & VIX closes" row is judged by these only. MAX(date) over bars_daily let a
# 24/7 symbol (BTC-USD) stamp it "Sat 12 Dec · fresh" while VIX stopped on 9 Dec.
YAHOO_CORE = ("SPX", "RUT", "VIX", "VIX3M", "VIX9D")
YAHOO_AS_OF_SQL = ("SELECT MIN(d) AS d FROM (SELECT MAX(date) AS d FROM index_daily "
                   f"WHERE symbol IN ({', '.join(repr(x) for x in YAHOO_CORE)}) GROUP BY symbol)")
INTRADAY = {"stocks_bars"}   # 11 Dec: daily bars that must include today's forming bar during the session   # the CBOE series readiness and the gates read


def _max_date(st, sql: str) -> str | None:
    try:
        from trading_hub.api.market import store
        r = store().query(sql)
        v = r[0][next(iter(r[0]))] if r else None
        return str(v)[:10] if v else None
    except Exception:  # noqa: BLE001 - an as-of we can't read is shown as unknown, never as fresh
        return None


def _as_of(st, rid: str, fr: dict | None) -> str | None:
    if rid == "stocks_bars":
        lb = ((st.extras.get("stocks") or {}).get("scan") or {}).get("last_bar")
        if lb:
            return str(lb)[:10]
    if rid == "yahoo":
        return _max_date(st, YAHOO_AS_OF_SQL) or (fr or {}).get("as_of")
    if rid == "cboe":
        # index_daily also holds Yahoo's SPX/RUT/NDX/DJI closes, computed breadth and (11 Dec) Yahoo's provisional VIX
        # closes until CBOE posts: judge CBOE by what its own files brought (cboe_through), the core series furthest behind.
        try:
            from trading_hub.api.market import store
            s = store()
            th = [s.get_meta(f"cboe_through:{x}") for x in CBOE_CORE]
            if all(th):
                return min(str(x)[:10] for x in th)
        except Exception:  # noqa: BLE001
            pass
        return _max_date(st, "SELECT MIN(d) AS d FROM (SELECT MAX(date) AS d FROM index_daily "
                             f"WHERE symbol IN ({', '.join(repr(x) for x in CBOE_CORE)}) GROUP BY symbol)") or (fr or {}).get("as_of")
    return (fr or {}).get("as_of")


def _step_last(key: str | None) -> dict | None:
    if not key:
        return None
    from trading_hub.system import update
    try:
        raw = update._meta_store().get_meta(update.STEP_META + key)
        return json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001
        return None


def _status(rid: str, fr: dict | None, last: dict | None, as_of: str | None, now: datetime | None) -> dict:
    f_state = (fr or {}).get("state")
    if f_state == "failed" or ((last or {}).get("state") == "failed" and not (fr or {}).get("last_ok")):
        return {"state": "failed", "text": "failed", "tone": "bad", "why": (fr or {}).get("error") or (last or {}).get("detail")}
    if f_state == "pending":
        return {"state": "waiting", "text": "waiting", "tone": "warn", "why": (fr or {}).get("note")}
    if f_state == "optional" and not last:
        return {"state": "optional", "text": "optional", "tone": "dim", "why": "a manual tool; never needed"}
    # A row with its own freshness record is judged by it alone: a shared step (market feeds seven sources) that ran
    # "done" says nothing about a sub-source that never wrote (review of #90). Only step-only rows fall back to the step.
    own = fr is not None
    if not (fr or {}).get("last_ok") and (own or not (last and last.get("state") in ("done", "partial"))):
        return {"state": "never", "text": "never", "tone": "bad", "why": "never refreshed on this hub"}
    t = clock.now_et(now)
    if rid in INTRADAY and as_of and clock.session_phase(t) in ("open", "last_hour") and as_of[:10] < clock.us_date(t).isoformat():
        # 11 Dec: in market hours these must hold today's forming bar; yesterday's close is not fresh then
        return {"state": "behind", "behind": 0, "text": "no bar for today", "tone": "warn",
                "why": f"newest bar is {as_of[:10]}; in market hours the scan should hold today's forming bar"}
    if as_of and (rid in DAILY or len(as_of) == 10):
        n = clock.sessions_behind(as_of, now)
        if n and n > 0:
            return {"state": "behind", "behind": n, "text": f"{n} session{'s' if n > 1 else ''} behind", "tone": "warn",
                    "why": f"newest data is {as_of}; the last finished session is later"}
    if f_state == "stale":
        return {"state": "stale", "text": "stale", "tone": "warn", "why": "older than this source's limit in the session"}
    if (last or {}).get("state") == "partial":
        return {"state": "fresh", "text": "partial", "tone": "warn", "why": last.get("detail")}
    return {"state": "fresh", "text": "fresh", "tone": "ok", "why": None}


def step_progress(s: dict, now_mono: float | None = None) -> float | None:
    """One running step's share done, 0..1. Find ideas reports its own; others estimate from the step's last run time
    (capped at 95% until the step ends). None when there is nothing to go on (the bar shows as indeterminate)."""
    if s.get("state") in ("done", "partial", "failed", "skipped"):
        return 1.0
    if s.get("state") != "running":
        return 0.0
    if s.get("key") == "find":
        try:
            from trading_hub.api import stocks
            j = stocks.job_view()
            if j.get("state") == "running" and j.get("pct") is not None:
                return round(float(j["pct"]), 3)
        except Exception:  # noqa: BLE001
            pass
    t0, typ = s.get("t0"), (s.get("typical") or 0)
    if t0 is None or typ <= 0:
        return None
    return round(min(0.95, ((now_mono or time.monotonic()) - t0) / typ), 3)


def progress(status: dict) -> dict:
    steps = status.get("steps") or []
    per = {s["key"]: step_progress(s) for s in steps}
    total = len(steps)
    done = sum(1 for s in steps if s.get("state") not in ("waiting", "running"))
    frac = (sum(p if p is not None else 0.5 for p in per.values()) / total) if total else 0.0
    cur = next((s for s in steps if s.get("state") == "running"), None)
    return {"running": bool(status.get("running")), "done": done, "total": total, "pct": round(frac, 3),
            "current": cur["key"] if cur else None, "current_label": cur["label"] if cur else None, "steps": per,
            "source": status.get("source"), "started": status.get("started"), "finished": status.get("finished")}


def rows(st, now: datetime | None = None) -> list[dict]:
    from trading_hub.system import update
    labels = {k: lab for k, lab, *_ in update.STEPS}
    fresh = {r["source"]: r for r in st.fresh.all(now)}
    run = {s["key"]: s for s in (update.status.get("steps") or [])} if update.status.get("running") else {}
    out = []
    seen = set()
    for rid, label, prov, step, fname, feeds in ROWS:
        fr = fresh.get(fname) if fname else None
        if fname and fr is None:
            fr = {"state": "optional" if rid in OPTIONAL else "missing"}
        seen.add(fname)
        last = _step_last(step)
        step_at = (last or {}).get("at") if (last or {}).get("state") in ("done", "partial") else None
        when = (fr or {}).get("last_ok") if fname else step_at   # own record only; step time for step-only rows
        as_of = _as_of(st, rid, fr)
        live = run.get(step) if step else None
        out.append({
            "id": rid, "label": label, "provider": prov, "step": step, "step_label": labels.get(step), "feeds": feeds,
            "last": clock.et_and_melbourne(when), "as_of": as_of, "status": _status(rid, fr, last, as_of, now),
            "detail": (fr or {}).get("detail") if fr else (last or {}).get("detail"),
            "last_step": last, "refreshing": bool(live and live.get("state") in ("waiting", "running")),
            "step_state": (live or {}).get("state"), "pct": step_progress(live) if live else None,
        })
    for name, fr in fresh.items():   # anything registered later still shows (never hidden)
        if name in seen:
            continue
        out.append({"id": name, "label": fr.get("label") or name, "provider": "Web", "step": None, "step_label": None,
                    "feeds": "", "last": clock.et_and_melbourne(fr.get("last_ok")), "as_of": fr.get("as_of"),
                    "status": _status(name, fr, None, fr.get("as_of"), now), "detail": fr.get("detail"),
                    "last_step": None, "refreshing": False, "step_state": None, "pct": None})
    return out


def view_by_fresh(st, now: datetime | None = None) -> dict[str, dict]:
    """13 Dec (sync audit #3): {freshness source name: Data sources status} for the small chips, which read
    /api/freshness (ok / stale / failed only) and so stayed green while Data sources said '2 sessions behind'."""
    names = {rid: fname for rid, _l, _p, _s, fname, _f in ROWS}
    out: dict[str, dict] = {}
    for r in rows(st, now):
        key = names.get(r["id"], r["id"])
        if not key or key in out:
            continue
        s = r.get("status") or {}
        out[key] = {"state": s.get("state"), "text": s.get("text"), "tone": s.get("tone"), "behind": s.get("behind"),
                    "why": s.get("why"), "as_of": r.get("as_of"), "source_id": r["id"], "label": r.get("label")}
    return out


def payload(st, now: datetime | None = None) -> dict:
    from trading_hub.system import update
    rs = rows(st, now)
    counts: dict[str, int] = {}
    for r in rs:
        counts[r["status"]["state"]] = counts.get(r["status"]["state"], 0) + 1
    auto = update.auto_words(st)
    nxt = update.next_auto(st) if auto["timer"] else None
    from trading_hub.core import calendar as nyse
    return {"sources": rs, "counts": counts, "progress": progress(update.status),
            "now": clock.et_and_melbourne(datetime.now(UTC)), "last_session": nyse.last_completed_session(now).isoformat(),
            "auto": auto, "next_auto": clock.et_and_melbourne(nxt) if nxt else None, "session": clock.session_phase(now)}


def step_of(source_id: str) -> str | None:
    """The update step that refreshes a source; KeyError for an unknown source."""
    for rid, _l, _p, step, _f, _x in ROWS:
        if rid == source_id:
            return step
    raise KeyError(source_id)
