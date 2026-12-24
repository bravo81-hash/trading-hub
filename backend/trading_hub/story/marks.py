"""Each open trade's last priced reading of the day, leg by leg: what "since the last close" is measured from."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from trading_hub.core import calendar, clock
from trading_hub.review.journal import mark_key

from .events import Contract


def contract_of(leg: dict, underlying: str | None) -> Contract:
    return Contract(leg.get("root") or underlying or "", str(leg["expiry"])[:10], float(leg["strike"]), leg["right"])


SETTLES = timedelta(minutes=15)       # index options trade on for a while after the close


def in_session(at: datetime) -> bool:
    """A price of the regular session. Index options quote all night too, and those prices are nobody's close (BUG-80)."""
    d = clock.us_date(at)
    start, end = calendar.session_open(d), calendar.session_close(d)
    return bool(start and end and start <= at <= end + SETTLES)


def save(db, trades: list[dict] | None, now: datetime) -> int:
    """Later readings in a session replace earlier ones. A trade with a leg or a price missing is left out: half a reading would
    put a move in the wrong place."""
    if not in_session(now):
        return 0
    rows = []
    for t in trades or []:
        legs = t.get("legs") or []
        if not legs or not t.get("spot") or any((x.get("mark") or {}).get("mid") is None for x in legs):
            continue
        # 24 Dec 2026: only a price of now is a reading of today; yesterday's close shown in the morning is not
        if any((x["mark"].get("quote") or "live") != "live" for x in legs):
            continue
        out = [[c.root, c.expiry, c.strike, c.right, x["qty"], x["mark"]["mid"]] for x in legs for c in (contract_of(x, t.get("underlying")),)]
        rows.append((clock.us_date(now).isoformat(), mark_key(t.get("one_key") or str(t["id"])), clock.now_et(now).isoformat(timespec="seconds"), float(t["spot"]), json.dumps(out)))
    if rows:
        db.write("INSERT OR REPLACE INTO trade_marks VALUES (?,?,?,?,?)", rows, many=True)
    return len(rows)


def load(db) -> dict[str, list[dict]]:
    """{trade key: [{date, at, spot, mids: {contract: mid}}], oldest first}."""
    out: dict[str, list[dict]] = {}
    for r in db.query("SELECT date, trade_key, at, spot, legs FROM trade_marks ORDER BY date"):
        if not in_session(datetime.fromisoformat(r["at"])):       # kept overnight before 24 Dec 2026
            continue
        mids = {Contract(root, e, float(k), right): mid for root, e, k, right, _q, mid in json.loads(r["legs"])}
        out.setdefault(r["trade_key"], []).append({"date": r["date"], "at": datetime.fromisoformat(r["at"]), "spot": r["spot"], "mids": mids})
    return out
