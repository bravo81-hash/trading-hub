"""Best and worst so far (24 Dec 2026, I9, an idea from OptionNet Explorer): the highest and the lowest P&L an open trade has had since entry.
The readings the hub takes every few minutes in the session are the real ones; days before it kept them are the replay's daily closes, and
the page says which it is. A price between two readings is never guessed at."""
from __future__ import annotations

from datetime import datetime, timedelta

from trading_hub.core import calendar, clock
from trading_hub.core.db import migration
from trading_hub.review.journal import mark_key

from .marks import in_session

OPENING = timedelta(minutes=15)       # the first quotes of a day are too wide to call a mid a price

migration("trade_range:1", """
CREATE TABLE IF NOT EXISTS trade_range (
    date       TEXT NOT NULL,           -- US session date
    trade_key  TEXT NOT NULL,           -- journal key, as in trade_marks
    hi REAL NOT NULL, hi_at TEXT NOT NULL,
    lo REAL NOT NULL, lo_at TEXT NOT NULL,
    PRIMARY KEY (date, trade_key)
)
""")


def counts(now: datetime) -> bool:
    """Whether a price of now may be a best or a worst: the regular session, past its first minutes. Overnight option prices are nobody's."""
    start = calendar.session_open(clock.us_date(now))
    return in_session(now) and not (start and now < start + OPENING)


def save(db, trades: list[dict] | None, now: datetime) -> int:
    """Widen today's range of each open trade by its P&L now. Only a reading with a live price for every leg counts."""
    from trading_hub.risk import model as M  # noqa: N812
    if not counts(now):
        return 0
    rows, at = [], clock.now_et(now).isoformat(timespec="seconds")
    for t in trades or []:
        legs = t.get("legs") or []
        if not legs or any((x.get("mark") or {}).get("mid") is None or (x["mark"].get("quote") or "live") != "live" or x["mark"].get("src") not in (None, M.MID_SRC) for x in legs):
            continue
        p = M.prep(t, now)
        if p.get("priced") and M.ok(p.get("pnl_now")):
            v = round(p["pnl_now"], 2)
            rows.append((clock.us_date(now).isoformat(), mark_key(t.get("one_key") or str(t["id"])), v, at, v, at))
    if rows:
        db.write("""INSERT INTO trade_range VALUES (?,?,?,?,?,?) ON CONFLICT(date, trade_key) DO UPDATE SET
            hi_at = CASE WHEN excluded.hi > hi THEN excluded.hi_at ELSE hi_at END, hi = MAX(hi, excluded.hi),
            lo_at = CASE WHEN excluded.lo < lo THEN excluded.lo_at ELSE lo_at END, lo = MIN(lo, excluded.lo)""", rows, many=True)
    return len(rows)


def load(db) -> dict[str, list[dict]]:
    """{trade key: [{date, hi, hi_at, lo, lo_at}], oldest first}."""
    out: dict[str, list[dict]] = {}
    for r in db.query("SELECT date, trade_key, hi, hi_at, lo, lo_at FROM trade_range ORDER BY date"):
        out.setdefault(r["trade_key"], []).append({k: r[k] for k in ("date", "hi", "hi_at", "lo", "lo_at")})
    return out


def view(days: list[dict], seen: list[dict], pnl: float | None, now: datetime, since: str | None = None, live: bool = True) -> dict | None:
    """{best, worst: {usd, date, at, src}, up, days}: `src` "seen" is a reading of the session, "close" a day's kept or real close, "model" a
    day the replay worked out. The P&L now joins them in the session and on live prices (`live`) only (24 Dec 2026: one read overnight stood as a best). None before
    there is anything to compare."""
    pts = [(d["pnl"], d["d"], None, "model" if d["src"] == "model" else "close") for d in days if d.get("pnl") is not None and d["src"] != "real"]
    today = clock.us_date(now).isoformat()
    for r in seen:
        if since and r["date"] < since:           # the same group and number used for an older trade
            continue
        pts += [(r["hi"], r["date"], r["hi_at"], "seen"), (r["lo"], r["date"], r["lo_at"], "seen")]
    # the last day of an open trade's replay is the P&L now under another name ("real"), so it meets the same rule here
    if pnl is not None and (counts(now) and live or not pts and not seen):
        pts.append((pnl, today, None, "now"))
    if not pts:
        return None
    say = lambda p: {"usd": round(p[0], 2), "date": p[1], "at": p[2], "src": p[3]}  # noqa: E731
    closes = [d["pnl"] for d in days if d.get("pnl") is not None]
    return {"best": say(max(pts, key=lambda p: p[0])), "worst": say(min(pts, key=lambda p: p[0])), "up": sum(1 for v in closes if v > 0), "days": len(closes)}
