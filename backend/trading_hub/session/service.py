"""Session (last-hour workflow): gathers what each step needs from the other tabs' routes and the session log.

Step 1 Check (`check_payload`), step 2 Manage and step 4 Stage & wrap (`payload`), step 3 Enter (`enter_payload`,
separate because the Index board is the slow part). Read-only: no order code; Stage tickets stay in Index/Stage.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import pandas as pd

from trading_hub import state
from trading_hub.core import clock
from trading_hub.session import check as C
from trading_hub.session import store as L

log = logging.getLogger(__name__)

# Step 3 cards: one best structure per strategy, in this order. A14 is split by symbol (its rules differ per index).
CARDS = [
    {"id": "a14-SPX", "label": "A14 put BWB · SPX", "group": "a14", "sym": "SPX", "size_of": "A14 SPX"},
    {"id": "a14-RUT", "label": "A14 put BWB · RUT", "group": "a14", "sym": "RUT", "size_of": "A14 RUT"},
    {"id": "f49", "label": "F49 put fly", "group": "f49", "sym": None, "size_of": None},
    {"id": "fly", "label": "Fly + call diagonal", "group": "fly", "sym": None, "size_of": None},
    {"id": "put_bwb", "label": "Put BWB", "group": "put_bwb", "sym": None, "size_of": None},
    {"id": "cal", "label": "Calendars", "group": "cal", "sym": None, "size_of": "Calendar"},
]


def _safe(fn, *a, **kw):
    """Each source on its own: one failing never hides the others; its failure shows as missing."""
    try:
        return fn(*a, **kw)
    except Exception as e:  # noqa: BLE001 - shown as a missing check with the reason
        log.warning("session input %s failed: %s", getattr(fn, "__name__", fn), e)
        return {"missing": True, "error": f"{type(e).__name__}: {e}"}


def window(now: datetime | None = None) -> dict:
    t = clock.now_et(now)
    d = t.date()
    close, start = clock.close_time(d), clock.last_hour_start(d)
    phase = clock.session_phase(t)
    out = {"phase": phase, "et": t.strftime("%H:%M"), "melbourne": t.astimezone(clock.MELBOURNE).strftime("%H:%M"),
           "open": phase in ("open", "last_hour"), "last_hour": phase == "last_hour", "start": start.strftime("%H:%M") if start else None,
           "close": close.strftime("%H:%M") if close else None, "minutes_left": None, "minutes_to_start": None, "elapsed": None}
    if close and start:
        c, s = datetime.combine(d, close, tzinfo=clock.ET), datetime.combine(d, start, tzinfo=clock.ET)
        o = datetime.combine(d, clock.RTH_OPEN, tzinfo=clock.ET)
        out["close_mel"] = c.astimezone(clock.MELBOURNE).strftime("%H:%M")
        if t < s:
            out["minutes_to_start"] = int((s - t) / timedelta(minutes=1))
        if o <= t < c:  # any time in market hours: a session can be run at the open or midday too (Bhavik 5 Dec)
            out["minutes_left"] = int((c - t) / timedelta(minutes=1))
            out["elapsed"] = round((t - o) / (c - o), 3)
    return out


def _series(store, sym: str, n: int = 60) -> pd.Series:
    try:
        return store.dseries(sym).iloc[-n:]
    except Exception:  # noqa: BLE001 - no history: the chart says so
        return pd.Series(dtype=float)


def _pts(s: pd.Series, digits: int = 3) -> list[list]:
    return [[i.strftime("%Y-%m-%d"), round(float(v), digits)] for i, v in s.items() if pd.notna(v)]


def charts(store) -> dict:
    """Daily closes for step 1's pictures: SPX with a ±1 week VIX-implied band, the two ratio gates, the VIX curve."""
    try:
        bars = store.bars("^GSPC")
        spx = bars["c"].dropna().iloc[-60:] if len(bars) else pd.Series(dtype=float)
    except Exception:  # noqa: BLE001 - no SPX bars: the chart says so
        spx = pd.Series(dtype=float)
    v, v3, v9, v6 = (_series(store, s, 80) for s in ("VIX", "VIX3M", "VIX9D", "VIX6M"))
    ivts = (v / v3).dropna().iloc[-40:] if len(v) and len(v3) else pd.Series(dtype=float)
    front = (v9 / v).dropna().iloc[-40:] if len(v9) and len(v) else pd.Series(dtype=float)
    band = None
    if len(spx) and len(v):
        last, iv = float(spx.iloc[-1]), float(v.iloc[-1]) / 100
        sd = last * iv * (5 / 252) ** 0.5
        band = {"spot": round(last, 2), "sd_week": round(sd, 1), "vix": round(iv * 100, 2)}
    curve = {}
    for lab, s in (("VIX9D", v9), ("VIX", v), ("VIX3M", v3), ("VIX6M", v6)):
        curve[lab] = {"now": round(float(s.iloc[-1]), 2) if len(s) else None, "ago": round(float(s.iloc[-6]), 2) if len(s) >= 6 else None}
    from trading_hub.index import board
    return {"spx": _pts(spx, 2), "band": band, "ivts": _pts(ivts), "front": _pts(front), "curve": curve,
            "ts_max": board.TS_MAX, "front_max": board.FRONT_MAX,
            "basis": "daily closes (CBOE / Yahoo), not intraday"}


def _vol_gates():
    from trading_hub.index import a14, board
    from trading_hub.index import service as S
    st = state.get()
    store = S.store_of(st)
    blob = a14.load_chain(store)
    ts = board._ts_gate(store, blob, "a14")  # the board's own gates, so the Check and the cards never disagree
    soft = board._ts_gate(store, blob, "f49")  # F49 / put BWB / fly: amber 0.90-1.00, blocked at 1.00
    front = next((g for g in board._a14_vol_gates(store, blob) if g["name"] == "VIX9D/VIX"), None)
    return ts, soft, front, store


def check_payload(account: str = "All", now: datetime | None = None) -> dict:
    from trading_hub.api import desk, market, positions, risk_trades
    st = state.get()
    accounts = st.settings.get("accounts", {}) or {}
    tws = st.tws.status.public(accounts) if st.tws else None
    reg = _safe(market.get_regime)
    rd = _safe(market.get_readiness)
    heads = _safe(desk.get_heads)
    lim = _safe(risk_trades.get_limits)
    pos = _safe(positions.get_positions)
    vg = _safe(_vol_gates)
    ts_g, soft_g, front_g, store = vg if isinstance(vg, tuple) else (None, None, None, None)
    w = window(now)
    checks = [
        C.connection(tws, st.fresh.all(now), w["open"]), C.recon(pos), C.big_move(reg), C.regime(reg),
        C.readiness(rd), C.ts_check(ts_g, soft_g),
        C.gate("front", "VIX9D / VIX", front_g, "A14 only"), C.events(heads, rd), C.limits(lim, account),
    ]
    size = rd.get("size") if isinstance(rd, dict) and not rd.get("missing") else None
    fams = C.families(rd if isinstance(rd, dict) and not rd.get("missing") else None, ts_g, soft_g, front_g)
    v = C.verdict(checks, size, w["open"], fams)
    book = None
    if w["open"]:
        b = _safe(book_now, account)
        book = b if isinstance(b, dict) and b.get("status") == "ok" else None
        _safe(L.start, st.con, st.lock, v, book, now)
    return {"window": w, "verdict": v, "checks": checks, "families": fams,
            "strategies": (rd.get("strategies") if isinstance(rd, dict) else None) or [],
            "charts": _safe(charts, store) if store is not None else {"missing": True, "error": "no market store"},
            "day": L.day_row(st.con, st.lock, L.today(now))}


def book_now(account: str = "All") -> dict:
    from trading_hub.api import risk_trades
    b = risk_trades.get_book(days=0, dv=0, rng=10, account=None if account == "All" else account, beta=None, horizon=1)
    if b.get("status") != "ok":
        return {"status": "missing", "why": b.get("why") or "no option marks yet"}
    return {"status": "ok", "delta_1pct": b.get("delta_1pct"), "theta": b.get("theta"), "vega": b.get("vega"),
            "pnl_now": b.get("pnl_now"), "xs": b.get("xs"), "today": (b.get("total") or {}).get("today")}


def manage_payload(account: str = "All", now: datetime | None = None) -> dict:
    """Step 2: trades whose plan says act today (exit, close, decide, review), most urgent first, with the log's word."""
    from trading_hub.api import desk, risk_trades
    st = state.get()
    p = _safe(risk_trades.get_plans)
    if p.get("status") != "ok":
        return {"status": "missing", "why": p.get("why") or p.get("error") or "no option marks yet", "due": [], "hold": []}
    text = _safe(desk.get_tws_text)
    by_key = {r["key"]: r for r in (text.get("rows") or [])} if isinstance(text, dict) else {}
    logged = {e["key"]: e for e in L.entries(st.con, st.lock, L.today(now)) if e["kind"] == "manage"}
    rows = [r for r in p.get("plans") or [] if account == "All" or r.get("account") == account]
    due, hold = [], []
    for r in rows:
        x = {**r, "tws": by_key.get(r.get("key")), "log": logged.get(r.get("key"))}
        (due if r["plan"].get("pri", 9) <= 2 or x["log"] else hold).append(x)
    return {"status": "ok", "due": due, "hold": hold, "unpriced": p.get("unpriced") or [], "demo": p.get("demo", False),
            "marks": p.get("freshness"), "as_of": p.get("as_of")}


def enter_payload(account: str = "All", verdict: dict | None = None, strategies: list[dict] | None = None) -> dict:
    """Step 3: one best structure per strategy from the Index board, marked pass / wait / fail with the reason."""
    from trading_hub.index import board
    st = state.get()
    b = _safe(board.build, st, None if account == "All" else account)
    if b.get("status") != "ok":
        return {"status": "missing", "why": b.get("why") or b.get("error") or "no candidates", "cards": []}
    rows = b.get("rows") or []
    sizes = {s["name"]: s for s in strategies or []}
    return {"status": "ok", "cards": [card(c, rows, verdict, sizes) for c in CARDS], "chain_ts": b.get("chain_ts"),
            "context": b.get("context"), "why_not_bwb": b.get("why_not_bwb"), "basis": b.get("basis")}


def card(c: dict, rows: list[dict], verdict: dict | None, sizes: dict) -> dict:
    """The best row of a strategy and its state. Order of reasons: none, stale, clash, a failing gate, an unknown gate,
    readiness says stand aside, the day's verdict says no entries; else pass at the readiness size."""
    cand = [r for r in rows if r.get("group") == c["group"] and (c["sym"] is None or r.get("sym") == c["sym"])]
    best = next((r for r in cand if not r.get("stale")), cand[0] if cand else None)
    out = {**{k: c[k] for k in ("id", "label", "group")}, "row": best, "n": len(cand)}
    if best is None:
        return {**out, "state": "none", "why": "no candidate on the chain"}
    size = None
    if c["size_of"]:
        name = c["size_of"] if c["group"] == "a14" else f"{c['size_of']} {best.get('sym')}"
        s = sizes.get(name)
        size = s.get("size") if s else None
        notes = (s or {}).get("notes") or []
    else:
        notes = []
    size = size or (verdict or {}).get("size")
    bad = [g for g in best.get("gates") or [] if g.get("ok") is False]
    unknown = [g for g in best.get("gates") or [] if g.get("ok") is None and not g.get("warn") and g.get("name") != "SKEW index"]
    if best.get("stale"):
        return {**out, "state": "wait", "why": f"Not rated: {best.get('stale_short') or best.get('stale_why')}"}
    if best.get("blocked"):
        conf = (best.get("conflicts") or [{}])[0]
        return {**out, "state": "fail", "why": "Clashes with an open position" + (f": {conf.get('why') or conf.get('name')}" if conf else "")}
    if bad:
        g = bad[0]
        v = g.get("value")
        return {**out, "state": "fail", "why": f"Gate fails: {g['name']}" + (f" {v}" if v is not None else "") + (f" ({g.get('rule')})" if g.get("rule") else "")}
    if unknown:
        return {**out, "state": "wait", "why": f"Gate not known: {unknown[0]['name']}"}
    if size == C.STAND_ASIDE:
        return {**out, "state": "wait", "why": "Readiness: stand aside" + (f" · {notes[0]}" if notes else ""), "size": size}
    if (verdict or {}).get("state") != "go":
        return {**out, "state": "wait", "why": (verdict or {}).get("label") or "Check step not passed", "size": size}
    return {**out, "state": "pass", "why": f"{sum(1 for g in best.get('gates') or [] if g.get('ok'))} gates pass · score {best.get('score')}",
            "size": size, "notes": notes}


def wrap_payload(account: str = "All", now: datetime | None = None) -> dict:
    """Step 4: the day's log, today's Stage tickets, the end checks and the book now vs when the session started."""
    from trading_hub import tickets
    st = state.get()
    day = L.today(now)
    entries = L.entries(st.con, st.lock, day)
    try:
        tk = [t for t in tickets.listing(st.con) if str(t.get("created", ""))[:10] == day]
    except Exception:  # noqa: BLE001
        tk = []
    m = manage_payload(account, now)
    due = m.get("due") or []
    open_due = [d["name"] for d in due if not d.get("log") or d["log"]["status"] == "open"]
    to_place = [e["label"] for e in entries if e["kind"] == "entry" and e["status"] == "to_place"]
    from trading_hub.api import positions
    chk = C.recon(_safe(positions.get_positions))
    ends = [
        {"label": "Every due trade done or skipped with a note", "state": "missing" if m.get("status") != "ok" else ("ok" if not open_due else "warn"),
         "value": None if m.get("status") != "ok" else f"{len(due) - len(open_due)} of {len(due)}", "why": ", ".join(open_due) or None},
        {"label": "Every entry placed in TWS or dropped", "state": "ok" if not to_place else "warn",
         "value": f"{len(to_place)} to place" if to_place else "none open", "why": ", ".join(to_place) or None},
        {"label": "IBKR ↔ ONE after the fills", "state": chk["state"], "value": chk["value"], "why": chk["sub"]},
        {"label": "New trades named in ONE with their card name", "state": "ok" if not any(e["kind"] == "entry" and e["status"] == "placed" for e in entries) else "warn",
         "value": "check in ONE" if any(e["kind"] == "entry" and e["status"] == "placed" for e in entries) else "no new trade", "why": None},
    ]
    d = L.day_row(st.con, st.lock, day)
    b = _safe(book_now, account)
    return {"entries": entries, "tickets": tk, "ends": ends, "day": d, "book_start": (d or {}).get("book_start"),
            "book_now": b if isinstance(b, dict) and b.get("status") == "ok" else None,
            "staging_enabled": bool((st.settings.get("staging") or {}).get("enabled", False))}
