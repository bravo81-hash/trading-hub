"""A made-up ONE Detail Report whose fills follow the demo index prices, so a replay and a split have something true to show. Not market
data and nobody's trades; every answer made from it says demo."""
from __future__ import annotations

import csv
import os
import tempfile
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from trading_hub.core import calendar, clock
from trading_hub.review import demo as RD

from .events import Contract
from .split import worth, years

NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)
TZ = "Australia/Sydney"
_KEPT: dict = {}


def closes(sym: str) -> dict[str, float]:
    if "h" not in _KEPT:
        _KEPT["h"] = RD.index_history(end="2026-12-01")
    return _KEPT["h"].get(sym, {}).to_dict() if sym in _KEPT["h"] else {}


def _spot(sym: str, d: date) -> float:
    while (v := closes(sym).get(d.isoformat())) is None:
        d -= timedelta(days=1)
    return v


def vol(sym: str, c: Contract, d: date) -> float:
    """The demo's volatility: its VIX that day, a little more for puts below the price."""
    s = _spot(sym, d)
    return max(0.05, _spot("VIX", d) / 100 * (1.22 if sym == "RUT" else 1.0) + 0.35 * max(0.0, 1 - c.strike / s) - 0.12 * max(0.0, c.strike / s - 1))


def mid(sym: str, c: Contract, at: datetime) -> float:
    d = clock.us_date(at)
    return round(max(0.05, worth(c, _spot(sym, d), years(c, at), vol(sym, c, d))) * 20) / 20


def _friday(d: date) -> date:
    d += timedelta(days=(4 - d.weekday()) % 7)
    return d if calendar.is_trading_day(d) else calendar.previous_trading_day(d)


def _trades() -> list[dict]:
    """[{id, sym, name, margin, steps: [(day, [(qty, strike, right, expiry)])]}]: a tent moved once, calendars, and two still on."""
    out, n = [], 300
    d = date(2026, 6, 12)
    while d < date(2026, 11, 20):
        n += 1
        sym = "RUT" if n % 3 == 0 else "SPX"
        step = 10 if sym == "RUT" else 25
        s = round(_spot(sym, d) / step) * step
        if n % 2:
            e = _friday(d + timedelta(days=77))
            legs = [(1, s, "P", e), (-2, s - 4 * step, "P", e), (1, s - 10 * step, "P", e)]
            steps = [(d, legs)]
            d1 = _friday(d + timedelta(days=21))
            if n % 4 == 1 and d1 < date(2026, 12, 1):       # one move of the short strikes on the way
                steps.append((d1, [(2, s - 4 * step, "P", e), (-2, s - 5 * step, "P", e)]))
                legs = [(1, s, "P", e), (-2, s - 5 * step, "P", e), (1, s - 10 * step, "P", e)]
            out.append({"id": n, "sym": sym, "name": f"{sym} A14 {e:%b} 1 LOT", "margin": 3500.0 if sym == "SPX" else 1600.0, "steps": steps, "last": legs, "out": _friday(d + timedelta(days=42))})
        else:
            e0, e1 = _friday(d + timedelta(days=14)), _friday(d + timedelta(days=35))
            legs = [(-1, s, "P", e0), (1, s, "P", e1)]
            out.append({"id": n, "sym": sym, "name": f"{sym} TE {e0:%b} 1 LOT", "margin": 4200.0 if sym == "SPX" else 1900.0, "steps": [(d, legs)], "last": legs, "out": _friday(d + timedelta(days=9))})
        d += timedelta(days=7)
    return out


def path() -> str:
    """The report, written once per run."""
    p = _KEPT.get("path")
    if p and os.path.exists(p):
        return p
    p = os.path.join(tempfile.mkdtemp(prefix="hub-story-demo-"), "demo-ONEDetailReport.csv")
    syd = lambda t: t.astimezone(ZoneInfo(TZ)).strftime("%d/%m/%Y %I:%M:%S %p")  # noqa: E731
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["", "Account", "Status", "Underlying", "Expiration", "TradeType", "TradeId", "TradeName", "OpenDate", "CloseDate", "DaysToExpiration", "DaysInTrade", "Margin", "Comms", "PnL", "PnLperc"])
        w.writerow(["", "", "Account", "TradeId", "Date", "Transaction", "Qty", "Symbol", "Expiry", "Type", "Description", "Underlying", "Price", "Commission"])
        for t in _trades():
            rows, cash, comm = [], 0.0, 0.0
            done = t["out"] < date(2026, 12, 1)
            plan = [*t["steps"], *([(t["out"], [(-q, k, r, e) for q, k, r, e in t["last"]])] if done else [])]
            for d, legs in plan:
                at = datetime.combine(d, time(15, 40), tzinfo=clock.ET)
                for q, k, r, e in legs:
                    root = t["sym"] + "W"
                    px = mid(t["sym"], Contract(root, e.isoformat(), float(k), r), at)
                    cash -= q * px * 100
                    comm += 1.36 * abs(q)
                    rows.append(["", "", RD.DEMO_GROUP, str(t["id"]), syd(at), "Buy" if q > 0 else "Sell", abs(q), f"{root:<6}{e:%y%m%d}{r}{int(k * 1000):08d}", e.strftime("%d/%m/%Y"),
                                 "Put" if r == "P" else "Call", "", t["sym"], px, 1.36 * abs(q)])
            first, last = plan[0][0], plan[-1][0]
            pnl = round(cash - comm, 2) if done else ""
            w.writerow(["", RD.DEMO_GROUP, "Closed" if done else "Open", t["sym"], min(x[3] for x in t["steps"][0][1]).strftime("%d/%m/%Y"), "Custom", str(t["id"]), t["name"],
                        syd(datetime.combine(first, time(15, 40), tzinfo=clock.ET)), syd(datetime.combine(last, time(15, 40), tzinfo=clock.ET)) if done else "", 0, (last - first).days, t["margin"], round(comm, 2), pnl, ""])
            w.writerows(rows)
    _KEPT["path"] = p
    return p


def kept() -> dict[str, list[dict]]:
    """What the hub would have kept at the last close, for the trades still on."""
    at = datetime(2026, 11, 30, 15, 55, tzinfo=clock.ET)
    return {t["one_key"]: [{"date": "2026-11-30", "at": at, "spot": _spot(t["underlying"], at.date()),
                            "mids": {c: mid(t["underlying"], c, at) for x in t["legs"] for c in (Contract(x["root"], x["expiry"], x["strike"], x["right"]),)}}] for t in book()}


def book() -> list[dict]:
    """The trades still on, priced now, in the shape of the risk feed (risk/inputs.py)."""
    out = []
    for t in _trades():
        if t["out"] < date(2026, 12, 1):
            continue
        legs = [{"qty": q, "strike": float(k), "right": r, "expiry": e.isoformat(), "root": t["sym"] + "W", "open_price": None,
                 "mark": {"mid": mid(t["sym"], Contract(t["sym"] + "W", e.isoformat(), float(k), r), NOW), "quote": "live"}} for q, k, r, e in t["last"]]
        out.append({"id": f"MGN:{t['id']}", "one_key": f"{RD.DEMO_GROUP}#{t['id']}", "name": t["name"], "account": "MGN", "underlying": t["sym"], "spot": _spot(t["sym"], date(2026, 12, 1)), "legs": legs})
    return out
