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


def check_core(account: str, snap, now: datetime) -> dict:
    """Step 1's checks for one account, from the decision snapshot (trading_hub/snapshot.py): its readiness, its
    VIX/VIX3M and VIX9D/VIX gates and its family sizes are the very objects the header and Index read."""
    from trading_hub.api import desk, market, positions, risk_trades
    from trading_hub.index import service as IS
    from trading_hub.risk import inputs
    from trading_hub.system import dataline
    st = state.get()
    accounts = st.settings.get("accounts", {}) or {}
    tws = st.tws.status.public(accounts) if st.tws else None
    reg = _safe(market.get_regime)
    rd = snap.readiness if isinstance(snap.readiness, dict) else {"missing": True, "error": "no readiness"}
    heads = _safe(desk.get_heads)
    lim = _safe(risk_trades.get_limits)
    pos = _safe(positions.get_positions)
    ts_g, soft_g, front_g = (snap.gates or {}).get("ts"), (snap.gates or {}).get("soft"), (snap.gates or {}).get("front")
    w = window(now)
    checks = [
        C.connection(tws, st.fresh.all(now), w["open"], dataline.readings(st, now)), C.recon(pos, (inputs.current(st) or {}).get("record"), w["open"]), C.big_move(reg), C.regime(reg),
        C.readiness(rd), C.ts_check(ts_g, soft_g),
        C.gate("front", "VIX9D / VIX", front_g, "A14 only"), C.events(heads, rd), C.limits(lim, account),
    ]
    size = rd.get("size") if not rd.get("missing") else None
    fams = snap.families
    v = C.verdict(checks, size, w["open"], fams)
    store = IS.store_of(st)
    return {"window": w, "verdict": v, "checks": checks, "families": fams,
            "strategies": (rd.get("strategies") if not rd.get("missing") else None) or [],
            "charts": _safe(charts, store)}


def check_payload(account: str = "All", now: datetime | None = None) -> dict:
    """Step 1. The verdict is the snapshot's final one (it counts only structures whose card passes)."""
    from trading_hub import snapshot
    st = state.get()
    snap = snapshot.get(st, now)
    d = snapshot.for_account(st, account, now, snap)
    c = d["check"]
    w = window(now)
    v = d["verdict"]
    if w["open"]:
        b = _safe(book_now, account)
        book = b if isinstance(b, dict) and b.get("status") == "ok" else None
        _safe(L.start, st.con, st.lock, v, book, now)
    return {**c, "window": w, "verdict": v,
            "cards": [{k: x.get(k) for k in ("id", "label", "state", "why", "size", "engine", "warn", "warn_tone")} for x in d["cards"]],
            "gates_now": d.get("gates_now"),
            "snapshot": snap.meta(), "vol": snap.vol, "day": L.day_row(st.con, st.lock, L.today(now))}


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


def enter_payload(account: str = "All", now: datetime | None = None) -> dict:
    """Step 3: one best structure per strategy, marked pass / wait / fail with the reason. The same card objects Index
    Trades shows above its list (snapshot.for_account)."""
    from trading_hub import snapshot
    st = state.get()
    snap = snapshot.get(st, now)
    d = snapshot.for_account(st, account, now, snap)
    b = d["board"]
    base = {"verdict": d["verdict"], "snapshot": snap.meta(), "vol": snap.vol, "families": snap.families}
    if b.get("status") != "ok":
        return {**base, "status": "missing", "why": b.get("why") or b.get("error") or "no candidates", "cards": d["cards"]}
    return {**base, "status": "ok", "cards": d["cards"], "chain_ts": b.get("chain_ts"), "context": b.get("context"),
            "why_not_bwb": b.get("why_not_bwb"), "basis": b.get("basis"), "rejected": b.get("rejected") or []}


FAM_OF = {"a14": "a14", "f49": "f49", "fly": "fly", "put_bwb": "put_bwb", "cal": "cal"}

# 13 Dec (sync audit #1): FLY's own verdict per family. The map said "No - skip", the Index card "Put BWB · Quarter" and
# Session "no entries": the engine's answer now rides on the snapshot's families and cards as "engine".
ENGINE_OF = {"fly": ("fly",), "put_bwb": ("put_bwb",), "cal": ("put_cal", "call_cal")}
_ENGINE_RANK = {"yes": 3, "marginal": 2, "no": 1}
ENGINE_STATE = {"yes": "ok", "marginal": "wait", "no": "skip"}
_ENGINE_WORD = {"ok": "yes", "wait": "marginal", "skip": "skip", "missing": "missing"}


def _short(x, n: int = 140) -> str | None:
    if x is None:
        return None
    s = " ".join(str(x).split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def engine_of(verdicts: dict | None, family: str) -> dict | None:
    """{source, state: ok | wait | skip | missing, decision, label, why, text, key, by_key} for a FLY-run family, else
    None (A14, F49 have no engine verdict). Calendars: the better of the put and call calendar scans."""
    keys = ENGINE_OF.get(family)
    if not keys:
        return None
    vs = [(k, (verdicts or {}).get(k)) for k in keys]
    vs = [(k, v) for k, v in vs if isinstance(v, dict)]

    def dec(v):
        return None if v.get("status") == "missing" else v.get("decision")
    if not vs:
        return {"source": "FLY", "state": "missing", "decision": None, "label": None, "why": "FLY scan not run",
                "text": "FLY verdict missing · scan not run", "key": None, "by_key": {}}
    k, v = max(vs, key=lambda kv: _ENGINE_RANK.get(dec(kv[1]), 0))
    d = dec(v)
    reasons = list(v.get("reasons") or [])
    if not reasons and v.get("why"):
        reasons = [v["why"]] if isinstance(v["why"], str) else list(v["why"])[:1]
    why = _short(reasons[0]) if reasons else None
    state = ENGINE_STATE.get(d, "missing")
    return {"source": "FLY", "state": state, "decision": d, "label": v.get("label"), "why": why,
            "text": f"FLY says {_ENGINE_WORD[state]}" + (f" · {why}" if why else ""), "key": k,
            "by_key": {kk: {"decision": dec(vv), "label": vv.get("label")} for kk, vv in vs}}


def with_engine(fams: list[dict] | None, verdicts: dict | None) -> list[dict]:
    """The snapshot's families, each FLY-run one carrying "engine" (its size and state are unchanged)."""
    return [{**f, "engine": engine_of(verdicts, f.get("family"))} if f.get("family") in ENGINE_OF else dict(f)
            for f in fams or []]


def family_size(fams: list[dict] | None, group: str, sym: str | None) -> dict | None:
    """The family's session size (check.families), per index for A14 and calendars. One size per structure everywhere."""
    f = next((x for x in fams or [] if x.get("family") == FAM_OF.get(group)), None)
    if f is None:
        return None
    if sym and (f.get("by_sym") or {}).get(sym):
        return {**f, **f["by_sym"][sym]}
    return f


def cards_for(b: dict, verdict: dict | None, fams: list[dict] | None, readiness: dict | None, paused: tuple = ()) -> list[dict]:
    rows = (b.get("rows") or []) if isinstance(b, dict) else []
    sizes = {s["name"]: s for s in ((readiness or {}).get("strategies") or []) if isinstance(s, dict) and s.get("name")}
    chain = b.get("chain_ts") if isinstance(b, dict) else None
    return [card(c, rows, verdict, sizes, fams, chain_ts=chain) for c in CARDS if c["group"] not in paused]


def final_verdict(base: dict, cards: list[dict], live: bool) -> dict:
    """The day's one verdict: the Check's (data, connection, limits, families) narrowed to the structures whose card
    passes. 11 Dec: Session said "GO · F49, put BWB, fly only" over a put BWB card that said FAIL."""
    would = [c for c in cards if c.get("would_pass")]
    if base.get("state") == "closed":
        if not would:
            return {**base, "why": "On the last session's readings no structure passes its gates; check again in market hours.", "open": []}
        return {**base, "why": "On the last session's readings: " + ", ".join(f"{c['label']} ({(c.get('size') or '').lower()})" for c in would)
                + " would pass; check again in market hours.", "open": [c["id"] for c in would]}
    if base.get("state") != "go":
        return {**base, "open": []}
    passing = [c for c in cards if c.get("state") == "pass"]
    if not passing:
        stop = [c for c in cards if c.get("row")]
        return {"state": "no_entries", "tone": "a", "label": "No entry · nothing passes its gates",
                "why": "; ".join(f"{c['label']}: {c['why']}" for c in stop[:3])
                or (NO_CHAIN if any(c.get("why") == NO_CHAIN for c in cards) else "no candidate on the chain"),
                "size": None, "open": []}
    best = max(passing, key=lambda c: C.STEPS.index(c["size"]) if c.get("size") in C.STEPS else -1)
    names = ", ".join(c["label"] + (f" ({c['size'].lower()})" if c.get("size") else "") for c in passing)
    return {"state": "go", "tone": "g" if all(c.get("size") == C.FULL for c in passing) else "a",
            "label": "GO · " + ", ".join(c["label"] for c in passing), "size": best.get("size"),
            "why": f"Passes: {names}. Every other structure is stopped or waiting (see its card).", "open": [c["id"] for c in passing]}


CHAIN_GROUPS = ("a14", "f49")   # cards built from the index chain (Fetch chains); the others come from FLY's scans
NO_CHAIN = "no quotes read yet: press Refresh"


def card(c: dict, rows: list[dict], verdict: dict | None, sizes: dict, fams: list[dict] | None = None,
         chain_ts: str | None = "?") -> dict:
    """The best row of a strategy and its state. Order of reasons: none, stale, clash, a failing gate, an unknown gate,
    the family's size says stand aside (or isn't known), the day's checks say no entries; else pass at the family's size."""
    cand = [r for r in rows if r.get("group") == c["group"] and (c["sym"] is None or r.get("sym") == c["sym"])]
    best = next((r for r in cand if not r.get("stale")), cand[0] if cand else None)
    out = {**{k: c[k] for k in ("id", "label", "group")}, "row": best, "n": len(cand), "would_pass": False,
           "engine": (family_size(fams, c["group"], c["sym"]) or {}).get("engine")}
    if best is None:
        # 13 Dec (sync audit #8): with no index chain there is nothing to find a candidate on; say so
        why = NO_CHAIN if c["group"] in CHAIN_GROUPS and not chain_ts else "no candidate on the chain"
        return {**out, "state": "none", "why": why}
    fam = family_size(fams, c["group"], c["sym"] or best.get("sym"))
    size = (fam or {}).get("size")
    notes = []
    if c["size_of"]:
        name = c["size_of"] if c["group"] == "a14" else f"{c['size_of']} {best.get('sym')}"
        notes = (sizes.get(name) or {}).get("notes") or []
    out["size"] = size
    out["warn"], out["warn_tone"] = (fam or {}).get("warn"), (fam or {}).get("warn_tone")
    bad = [g for g in best.get("gates") or [] if g.get("ok") is False]
    unknown = [g for g in best.get("gates") or [] if g.get("ok") is None and not g.get("warn") and not g.get("only_warns")]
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
    if fam is None or fam.get("state") == C.MISSING or size is None:
        return {**out, "state": "wait", "why": f"Size not known: {(fam or {}).get('why') or 'readiness not computed'}"}
    if size == C.STAND_ASIDE:
        return {**out, "state": "fail", "why": f"Size: stand aside · {fam.get('why')}" + (f" · {notes[0]}" if notes else "")}
    if fam.get("watch"):
        aside = fam.get("would") in (None, C.STAND_ASIDE)
        return {**out, "state": "watch", "why": f"{fam.get('why')}. " + (f"Today: {fam.get('gates_why')}" if aside else f"Its gates pass today ({str(fam['would']).lower()})")}
    if out["warn_tone"] == "r":      # a red mark is no pass: still offered, and Send asks for the same tick as a failed gate
        return {**out, "state": "fail", "why": out["warn"]}
    out["would_pass"] = True
    if (verdict or {}).get("state") != "go":
        return {**out, "state": "wait", "why": (verdict or {}).get("label") or "Check step not passed"}
    return {**out, "state": "pass", "why": f"{sum(1 for g in best.get('gates') or [] if g.get('ok'))} gates pass · score {best.get('score')}",
            "notes": notes}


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
    return {"today": day, "entries": entries, "tickets": tk, "ends": ends, "day": d, "book_start": (d or {}).get("book_start"),
            "book_now": b if isinstance(b, dict) and b.get("status") == "ok" else None,
            "staging_enabled": bool((st.settings.get("staging") or {}).get("enabled", False))}
