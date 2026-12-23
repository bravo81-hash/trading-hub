"""Fills of the last days, so a trade made while the hub was off can still be matched to its idea (I6, 23 Dec 2026).

The execution journal holds today only. Here each US trading day keeps the hub's own final list. A day the hub didn't see to
its end is taken from TWS, but only for as long as TWS still lists that day's executions: usually until midnight, longer
when TWS's Trade Log is set to show more days. Accounts are aliases, order and execution IDs are left out."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

from trading_hub.core import clock

from . import canonical, flex_export

KEY = "fill_history"
KEEP_DAYS = 10     # calendar days: covers the five sessions a fill may follow its idea by, plus holidays
IDS = ("execId", "permId", "orderId")


def _sizes(fills: list[dict]) -> dict[tuple, float]:
    out: dict[tuple, float] = defaultdict(float)
    for f in fills:
        out[(f.get("account"), f.get("side"), f.get("tradingClass"), f.get("expiry"), f.get("strike"), f.get("right"))] += abs(float(f.get("shares") or 0))
    return out


def _covers(new: list[dict], old: list[dict]) -> bool:
    have = _sizes(new)
    return all(have.get(k, 0.0) >= q - 1e-9 for k, q in _sizes(old).items())


def _clean(fills: list[dict], alias=None) -> list[dict]:
    return [{**{k: v for k, v in f.items() if k not in IDS}, **({"account": alias(f.get("account"))} if alias else {})} for f in fills]


def update(kv, *, today: date, fills_today: list[dict], tws_fills: list[dict], alias, captured_at: str) -> list[dict]:
    """Store this cycle's view and return every kept fill from before today. `fills_today` already carries aliases,
    `tws_fills` is what TWS sent, any day."""
    first = (today - timedelta(days=KEEP_DAYS)).isoformat()
    was = kv.get(KEY) or {}
    book = {d: x for d, x in was.items() if first <= d <= today.isoformat()}
    if fills_today:
        book[today.isoformat()] = {"seen": captured_at, "fills": _clean(fills_today)}
    by_day: dict[str, list[dict]] = defaultdict(list)
    for f in tws_fills or []:
        t = flex_export._parse_fill_time(f.get("time")) if flex_export._option_key(f) else None
        if t and first <= clock.us_date(t).isoformat() < today.isoformat():
            by_day[clock.us_date(t).isoformat()].append(f)
    for day, rows in by_day.items():
        have = book.get(day)
        if have and max(flex_export._parse_fill_time(f["time"]) for f in rows) <= datetime.fromisoformat(have["seen"]):
            continue                 # the hub saw the whole day
        rows = canonical.apply_execution_corrections(rows)[0]
        masters = [f for f in rows if flex_export.is_advisor_master(f["account"])]
        others, left = flex_export.drop_covered_master_fills([f for f in rows if not flex_export.is_advisor_master(f["account"])], masters)
        new = _clean(others + left, alias)
        if not have or _covers(new, have["fills"]):      # TWS may list less than the hub already saw: never less than before
            book[day] = {"seen": captured_at, "fills": new}
    if book != was:
        kv.put(KEY, book)
    return [f for d in sorted(book) if d < today.isoformat() for f in book[d]["fills"]]
