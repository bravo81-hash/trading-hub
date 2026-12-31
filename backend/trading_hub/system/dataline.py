"""The data line (23 Dec 2026): one answer to "is what I'm looking at fresh?", the same on every screen.

Each row is one thing a decision reads: when it was read, whether that is still good, and which refresh fixes it. The page
picks the rows its screen uses and turns `at` into "4 min ago" itself, so the ages keep counting between polls. The rules
are the ones that already decide: the freshness limits, `clock.quote_age` for option quotes, sessions behind for daily closes.

State: ok · old · failed · missing (never read) · updating. A row is never "ok" because nothing is known about it.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

log = logging.getLogger(__name__)
OK, OLD, FAILED, MISSING, UPDATING = "ok", "old", "failed", "missing", "updating"
FRESH_ROWS = [  # id, label, freshness source, update steps that read it again
    ("positions", "Positions", "ibkr_positions", ["positions"]),
    ("marks", "Your option prices", "risk_marks", ["risk"]),
    ("greeks", "Greeks and margin", "ibkr_risk", ["risk"]),
    ("pnl", "Today's P&L", "ibkr_pnl", ["pnl"]),
]

OWN = {r[0] for r in FRESH_ROWS}
NEAR_CLOSE = timedelta(minutes=20)      # his trades are read every 5 minutes: one read this shortly before the bell is the session's


TIMED = ("positions", "marks", "greeks", "spx", "rut", "vix", "fly")      # what Go / no-go reads from TWS


def _row(rid: str, label: str, state: str, at: str | None = None, why: str | None = None, steps: list[str] | None = None, **more) -> dict:
    return {"id": rid, "label": label, "state": state, "at": at, "why": why, "steps": steps or [], **more}


def _fresh(st, rid: str, label: str, source: str, steps: list[str], now: datetime) -> dict:
    f = st.fresh.status(source, now)
    state = {"ok": OK, "stale": OLD, "pending": UPDATING, "failed": FAILED}.get(f["state"], MISSING)
    why = f["error"] or f.get("note") or {MISSING: "not read yet", OLD: "TWS has not been read for a while"}.get(state)
    if state == OK and rid in OWN and not clock.nyse.is_rth(now) and (old := clock.reading_old(f["last_ok"], NEAR_CLOSE, now, NEAR_CLOSE)):
        state, why = OLD, f"the last reading {old}: TWS was not open since"      # BUG-191: what he sees now is that reading, and the line called it the last session's
    return _row(rid, label, state, f["last_ok"], why, steps)


def _quotes(rid: str, label: str, ts: str | None, steps: list[str], now: datetime) -> dict:
    age = clock.quote_age(ts, now)
    state = MISSING if not ts else OLD if age["stale"] else OK
    return _row(rid, label, state, ts, "not fetched yet" if not ts else age["why"], steps)


def _vix(st, store, blob, now: datetime) -> dict:
    """VIX, VIX9D and VIX3M come with the index quotes. Without them the gates run on the last daily close, which is right
    before the open and old once the market trades."""
    from trading_hub.index import board
    steps = ["index_chain"]
    v = board.vol_now(store, blob, now)
    if v.get("src") == "live":
        return {**_quotes("vix", "VIX", v["asof"], steps, now), "live": v.get("said") == "live"}
    if not v.get("asof"):
        return _row("vix", "VIX", MISSING, None, "no VIX reading", steps)
    trading = clock.session_phase(now) in ("open", "last_hour")
    behind = clock.sessions_behind(v["asof"], now) or 0
    unlive = trading and any(board._not_todays(blob, k) for k in ("VIX", "VIX3M")) and not clock.chain_age(blob.get("ts"), now)["stale"]
    why = "TWS sent no live VIX, so the gates are on yesterday's close" if unlive else "the gates are on yesterday's close until the quotes are read" if trading else f"{behind} session(s) behind" if behind else None
    return _row("vix", "VIX", OLD if trading or behind else OK, None, why, steps if trading else ["market"], close=str(v["asof"])[:10])


def _closes(st, now: datetime) -> dict:
    """The daily series behind the regime, big-move and readiness checks: right when they hold the last finished session."""
    from trading_hub.system import sources
    d = sources._max_date(st, sources.YAHOO_AS_OF_SQL)
    behind = clock.sessions_behind(d, now) if d else None
    if behind is None:
        return _row("closes", "Daily signals", MISSING, None, "no daily closes loaded", ["market"])
    return _row("closes", "Daily signals", OLD if behind > 0 else OK, None, f"{behind} session{'s' if behind > 1 else ''} behind" if behind > 0 else None,
                ["market"], close=d)


def _fly(st, store, now: datetime) -> dict:
    """FLY's own chains (fly, put BWB, any calendars switched on): as old as the oldest one."""
    from trading_hub.index import board
    from trading_hub.index import service as S
    acct = "SMSF" if S.account_mode(st, None) == "SMSF" else "MGN"
    ts = [store.get_meta(f"fly_chain_ts:{s}:{acct}") or None for s in board.fly_strategies(st.settings)]
    if not ts or not all(ts):
        return _row("fly", "FLY quotes", MISSING, None, "not fetched yet" if not any(ts) else "some FLY chains were never fetched", ["fly_chains"])
    return _quotes("fly", "FLY quotes", min(ts, key=datetime.fromisoformat), ["fly_chains"], now)


def _ideas(st, now: datetime) -> dict:
    from trading_hub.api.stocks import built_freshness
    box = st.extras.get("stocks") or {}
    built = (box.get("structurer") or {}).get("at_iso")
    if not box.get("scan"):
        return _row("ideas", "Stock ideas", MISSING, None, "Find ideas has not run yet", ["find"])
    f = built_freshness(built, bool(box.get("restored")), now, last_bar=(box.get("scan") or {}).get("last_bar"))
    return _row("ideas", "Stock ideas", OLD if f["stale"] else OK, built, f"built before {f['expects']}" if f["stale"] else None, ["find"])


def _verdict(st, now: datetime) -> dict:
    """The one verdict, built from the rows above. `updating`: something changed and the new one is being worked out."""
    from trading_hub import snapshot
    cur = snapshot.current()
    if cur is None:
        return _row("verdict", "Verdict", UPDATING, None, "being worked out")
    fresh = cur.key == snapshot.key(st, now)
    return _row("verdict", "Verdict", OK if fresh else UPDATING, cur.built, None if fresh else "something changed: being worked out again", snapshot=cur.id)


def _one(st, live: bool) -> dict:
    """ONE's export against what IBKR holds (BUG-173). What an old export stops is said by the limits check, so it has to be said
    here too. `at` is when the export was made, `record` how many trades he still has to write down in ONE."""
    from trading_hub.risk import inputs, live_book
    rid, label, steps = "one", "ONE report", ["positions", "risk"]
    res = st.extras.get("positions")
    if not res:
        return _row(rid, label, MISSING, None, "not read yet", steps)
    if not res.get("one"):
        return _row(rid, label, FAILED, None, res.get("one_error") or "no ONE report", steps)
    seen, data = res["one"].get("modified_at"), inputs.current(st)
    if not data or data.get("demo") or "behind" not in data:
        return _row(rid, label, MISSING, None, "not compared with what IBKR holds yet", steps)
    # what follows comes from the report the book was built from, so its time does too. The positions read can have seen another one (BUG-182)
    at = data.get("one_at") or seen
    if seen and datetime.fromisoformat(seen) > datetime.fromisoformat(at):
        return _row(rid, label, MISSING, at, "a newer report is saved, and the limits still stand on the one before it", steps)
    said = [f"{a}: IBKR shows none of {d['gone']} option legs in it, and no fill that closed them" for a, d in sorted((data["behind"] or {}).items()) if d.get("gone")]
    if said:
        return _row(rid, label, OLD, at, f"{'; '.join(said)}. The positions may not have been read in full", steps)
    # C28: what he traded since is counted from IBKR. In the session that is a note for after the close, not a fault
    todo = data.get("record") or []
    if not todo:
        return _row(rid, label, OK, at, None, steps, record=0)
    later = live and all(r["today"] for r in todo)
    return _row(rid, label, OK if later else OLD, at, f"{live_book.words(todo)}. {'The hub already counts what IBKR holds' if later else 'Record it in ONE and export again; the hub already counts what IBKR holds'}", steps, record=len(todo))


def readings(st, now: datetime) -> list[dict]:
    """The TWS readings behind Go / no-go: the same rows and times as the line on top (BUG-174)."""
    return [r for r in payload(st, now)["rows"] if r["id"] in TIMED]


def _safe(rid: str, label: str, fn, *a) -> dict:
    try:
        return fn(*a)
    except Exception as e:  # noqa: BLE001 - one unreadable source is a missing row, never a silent ok
        return _row(rid, label, MISSING, None, f"could not be read: {type(e).__name__}: {e}"[:160])


def _tws(st) -> dict:
    s = st.tws.status if st.tws else None
    up = bool(s and s.connected)
    return _row("tws", "TWS", OK if up else FAILED, None, None if up else str(getattr(s, "last_error", None) or "not connected"))


def _prep(st, now: datetime) -> dict | None:
    from trading_hub.system import prep
    try:
        return prep.status(st, now)
    except Exception:  # noqa: BLE001 - the rows say what is old anyway
        log.exception("whether everything was read ahead is not known")
        return None


def payload(st, now: datetime | None = None) -> dict:
    from trading_hub.api import index as index_api
    from trading_hub.index import a14
    from trading_hub.index import service as S
    from trading_hub.system import update
    now = clock.now_et(now)
    store = S.store_of(st)
    try:
        blob = a14.load_chain(store)
    except Exception:  # noqa: BLE001
        blob = None
    rows = [_tws(st), *(_safe(rid, lab, _fresh, st, rid, lab, src, steps, now) for rid, lab, src, steps in FRESH_ROWS)]
    rows.insert(2, _safe("one", "ONE report", _one, st, clock.session_phase(now) in ("open", "last_hour")))
    rows += [_safe(s.lower(), f"{s} quotes", _quotes, s.lower(), f"{s} quotes", a14.sym_ts(blob, s), ["index_chain"], now) for s in index_api.SYMS]
    rows += [_safe("vix", "VIX", _vix, st, store, blob, now), _safe("closes", "Daily signals", _closes, st, now),
             _safe("fly", "FLY quotes", _fly, st, store, now), _safe("held", "Held stocks' options", _fresh, st, "held", "Held stocks' options",
                                                                      "yahoo_chains", ["held_chains"], now),
             _safe("ideas", "Stock ideas", _ideas, st, now), _safe("verdict", "Verdict", _verdict, st, now)]
    phase = clock.session_phase(now)
    live = phase in ("open", "last_hour")
    return {"now": now.isoformat(timespec="seconds"), "phase": phase, "live": live,
            "session": (clock.us_date(now) if live or phase == "post" else nyse.last_completed_session(now)).isoformat(),
            "rows": rows, "quote_max_min": clock.QUOTE_MAX_MIN, "reading": index_api.reading() or None,
            "auto": update.auto_words(st), "prep": _prep(st, now)}
