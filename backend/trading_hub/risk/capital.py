"""C9 capital use: margin and days tied up by entry DTE, the book's pace from here (theta ÷ margin),
and the slow trades whose margin earns least. Benchmarks per entry-DTE bucket come from your closed
A14s (C7 Review journal) when given; without them the column is missing, never zero."""
from __future__ import annotations

from datetime import datetime

from .graph import _book
from .model import greeks, ok

BUCKETS = ((0, 21, "≤21"), (22, 45, "22–45"), (46, 70, "46–70"), (71, 9999, "71+"))  # from: od web/risk.js:141
DEFAULT_SPEED = {"target": 0.4, "slow": 0.2, "source": "default"}  # from: od web/risk.js:143 (% of margin a day)


def bucket_of(d) -> str | None:
    # from: od web/risk.js:142
    if not ok(d):
        return None
    return next((lab for lo, hi, lab in BUCKETS if lo <= d <= hi), None)


def pace_of(t: dict, now: datetime, stats: dict | None = None) -> dict:
    """Adds pace_now (theta $/day ÷ margin, %), usual_hold, overstay, slow_here/slow_so_far, speed, gap_day."""
    # from: od web/risk.js:145 (paceOf)
    sp = (stats or {}).get("speed") or DEFAULT_SPEED
    m = t.get("margin")
    t["pace_now"] = 100 * greeks(t, now)["theta"] / m if ok(m) and m else None
    b = ((stats or {}).get("by_dte") or {}).get(bucket_of(t.get("entry_dte")))
    t["usual_hold"] = b["dit"] if b else None
    dit = t.get("dit_now") or 0
    t["overstay"] = ok(t["usual_hold"]) and ok(t.get("dit_now")) and t["dit_now"] > 1.25 * t["usual_hold"]
    t["slow_here"] = ok(t["pace_now"]) and t["pace_now"] < sp["slow"]
    t["slow_so_far"] = ok(t.get("per_day")) and dit >= 21 and t["per_day"] < sp["slow"]
    if not ok(t["pace_now"]):
        t["speed"] = None
    elif t["slow_here"] or t["slow_so_far"]:
        t["speed"] = "slow"
    elif t["pace_now"] >= sp["target"] and not (ok(t.get("per_day")) and dit >= 21 and t["per_day"] < sp["target"]):
        t["speed"] = "fast"
    else:
        t["speed"] = "ok"
    pd = t["per_day"] if ok(t.get("per_day")) else -1e9
    best = max(t["pace_now"] if ok(t["pace_now"]) else -1e9, pd if dit >= 21 else -1e9)
    t["gap_day"] = m * max(sp["target"] - best, 0) / 100 if ok(m) and m and ok(t["pace_now"]) else None
    return t


def capital_use(trades: list[dict], now: datetime, stats: dict | None = None, account: str | None = None) -> dict:
    """C9: headline tiles, the entry-DTE table and the slow list (top 10 by gap to target)."""
    # from: od web/risk.js:159 (capitalView)
    T, skipped = _book(trades, now, account)
    for t in T:
        pace_of(t, now, stats)
    sp = (stats or {}).get("speed") or DEFAULT_SPEED
    bench = (stats or {}).get("by_dte") or {}
    mg_raw = sum(t.get("margin") or 0 for t in T)
    mg_all = mg_raw or 1
    theta_all = sum(t["pace_now"] * (t.get("margin") or 0) / 100 for t in T if ok(t["pace_now"]))
    # the pace covers only trades with a known pace and a positive margin: none known is missing, some is partial
    mg_paced = sum(t["margin"] for t in T if ok(t["pace_now"]) and ok(t.get("margin")) and t["margin"] > 0)
    no_pace = [t["id"] for t in T if not (ok(t["pace_now"]) and ok(t.get("margin")) and t["margin"] > 0)]
    # a trade priced with some legs unmarked counts those legs' P&L as nothing: its P&L is partial
    part = [t["id"] for t in T if t.get("basis") == "partial"]
    slow_t = [t for t in T if t["speed"] == "slow"]
    slow_mg = sum(t.get("margin") or 0 for t in slow_t)
    rows = []
    for lo, hi, lab in BUCKETS:
        tt = [t for t in T if ok(t.get("entry_dte")) and lo <= t["entry_dte"] <= hi]
        if not tt:
            continue
        mg = sum(t.get("margin") or 0 for t in tt)
        pnl = sum(t.get("pnl_now") or 0 for t in tt)
        dd = sum(t.get("dollar_day") or 0 for t in tt)
        th = sum(t["pace_now"] * (t.get("margin") or 0) / 100 for t in tt if ok(t["pace_now"]))
        b = bench.get(lab)
        rows.append({"bucket": lab, "n": len(tt), "margin": mg, "share": mg / mg_all, "pnl": pnl,
                     "return_pct": 100 * pnl / mg if mg else None,
                     "avg_days": sum(max(t.get("dit_now") or 0, 1) for t in tt) / len(tt),
                     "per_day_so_far": 100 * dd / mg if mg else None, "pace_now": 100 * th / mg if mg else None,
                     "benchmark": b})
    slow = sorted((t for t in slow_t if t.get("margin")), key=lambda t: -(t["gap_day"] or 0))[:10]
    return {"status": "ok" if T else "missing", "model": True, "speed": sp,
            "book_pace": 100 * theta_all / mg_paced if mg_paced else None, "pace_missing": no_pace,
            "partial_marks": part, "theta_day": theta_all, "margin": mg_raw,
            "slow_margin": slow_mg, "slow_share": slow_mg / mg_all, "slow_n": len(slow_t),
            "gap_day": sum(max(t["gap_day"] or 0, 0) for t in T), "buckets": rows,
            "slow": [{k: t.get(k) for k in ("id", "name", "account", "entry_dte", "entered", "margin", "dit_now", "usual_hold", "overstay",
                                            "total_pct", "per_day", "pace_now", "gap_day", "slow_here", "slow_so_far")}
                     | {"theta_day": t["pace_now"] * t["margin"] / 100 if ok(t["pace_now"]) else None} for t in slow],
            "by_account": _by(T, "account"), "by_ticker": _by(T, "underlying"), "by_strategy": _by(T, "strategy"),
            "by_expiry": _by(T, "first_expiry"), "skipped": skipped}


def _by(T: list[dict], key: str) -> list[dict]:
    """Margin and model worst case grouped by one field (account, ticker, strategy, first expiry)."""
    out: dict = {}
    for t in T:
        k = t["first_exp"].date().isoformat() if key == "first_expiry" else (t.get(key) or "Other")
        a = out.setdefault(k, {"key": k, "n": 0, "margin": 0.0, "pnl": 0.0, "theta_day": 0.0})
        a["n"] += 1
        a["margin"] += t.get("margin") or 0.0
        a["pnl"] += t.get("pnl_now") or 0.0
        a["theta_day"] += t["pace_now"] * (t.get("margin") or 0) / 100 if ok(t.get("pace_now")) else 0.0
    tot = sum(a["margin"] for a in out.values()) or 1
    return sorted(({**a, "share": a["margin"] / tot} for a in out.values()), key=lambda a: -a["margin"])
