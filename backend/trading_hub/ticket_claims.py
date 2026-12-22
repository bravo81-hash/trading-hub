"""What tickets already on their way have a claim on (23 Dec 2026, third review).

A contract can be closed once, and a dollar can stand behind one put. Every check used to look at its own ticket alone, so
two tickets could both close the last contract (the second one opens a short) or both count on the same cash. This reads
the ticket table only: no order code here, and it decides nothing. `tickets` refuses on the answer.
"""
from __future__ import annotations

import json
from datetime import datetime

from trading_hub.core import clock

GONE = ("cancelled", "dropped", "part_off")   # what is left of this order will never trade


def _part(res: dict, k: int, combo: dict, lots: int, since: datetime | None, at: str | None) -> list[dict]:
    """One combo's legs with `left`: contracts that can still trade, plus those that filled after the reading in `since`
    (positions, or funds) was taken, because that reading doesn't know about them yet."""
    state = (res.get("orders") or [])[k:k + 1]
    state = state[0] if state else None
    fills = res.get("fills") or {}
    done = (fills.get("legs") or [])[k:k + 1]
    when = fills.get("at") or at
    unseen = since is None or when is None or since < datetime.fromisoformat(when)
    out = []
    for i, lg in enumerate(combo["legs"]):
        total = abs(int(lg["qty"])) * lots
        filled = float(total) if state == "filled" else min(float(done[0][i]) if done and done[0] else 0.0, total)
        out.append({**lg, "left": (0.0 if state in GONE else total - filled) + (filled if unseen else 0.0)})
    return out


def _time(ts) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None


def on_the_way(con, account: str, since=None, skip: int | None = None, new: bool = True, now: datetime | None = None) -> list[dict]:
    """[{id, status, closing, source, symbol, legs: [{qty, right, strike, expiry, tradingClass, left}]}]: every other ticket
    of this account that is or can still become an order. Orders are for the day, so only today's staged tickets count, and
    of a failed one only the combos that reached TWS. `new`: also count tickets not confirmed yet."""
    day, since_t = clock.us_date(now).isoformat(), _time(since) if since else None
    rows = con.execute("SELECT id, status, closing, source, symbol, quantity, combos, staged, result FROM stage_tickets WHERE account=? AND id IS NOT ? "
                       "AND (status IN ('new', 'confirmed', 'staging') OR (status IN ('staged', 'failed') AND staged >= ?)) ORDER BY id", (account, skip, day))
    out = []
    for r in rows.fetchall():
        if r["status"] == "new" and not new:
            continue
        res, combos = json.loads(r["result"] or "{}"), json.loads(r["combos"])
        if r["status"] == "failed":
            combos = combos[:int(res["staged"]) if res.get("staged") is not None else len(res.get("orders") or [])]
        legs = [lg for k, c in enumerate(combos) for lg in _part(res, k, c, int(r["quantity"]), since_t, r["staged"]) if lg["left"] > 0]
        if legs:
            out.append({**{k: r[k] for k in ("id", "status", "source", "symbol")}, "closing": bool(r["closing"]), "legs": legs})
    return out


WHERE = {"new": "not confirmed yet", "confirmed": "on its way to TWS", "staging": "on its way to TWS"}


def names(rows: list[dict]) -> str:
    """"ticket #12 (sent to TWS)": which ones, and where to look."""
    said = [f"#{r['id']} ({WHERE.get(r['status'], 'sent to TWS')})" for r in rows]
    return f"ticket{'s' if len(said) > 1 else ''} {', '.join(said)}"
