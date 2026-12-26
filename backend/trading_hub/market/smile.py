"""E7 the volatility page (27 Dec 2026): SPX and RUT volatility by strike, how skewed it is over time, and today against the recorded days.

Everything comes from the surface recorder's own quotes (`surface`), one snapshot a session since 9 October 2026. It describes; it is not a
signal: nine readings like these were tested on the index trades and none added anything steady (docs/research/volatility-response.md).

A strike is given as % from the forward, and each day is read at the same time to expiry, so days can be laid on top of each other.
"""
from __future__ import annotations

import json
from datetime import date, datetime

import numpy as np

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

from . import oldsurface

XS = tuple(range(-14, 7))        # strikes, % from the forward
TENORS = (14, 30, 45, 60, 90)
OFF_MIN = 75                     # taken further than this from the close: shown, but not part of "usual"
MIN_USUAL = 15                   # days before a range is called usual
BACK = ((1, "Session before"), (5, "A week before"), (21, "A month before"))
MEASURES = {"skew": "Put skew", "tail": "Far puts", "call": "Call side", "atm": "At the money"}


def taken_off_hours(ts: str, day: str) -> bool:
    """True when the snapshot wasn't taken around that day's close: the old app also ran at night, on thin quotes."""
    d = date.fromisoformat(day)
    close = datetime.combine(d, nyse.close_time(d) or nyse.RTH_CLOSE, clock.ET)
    return abs((datetime.fromisoformat(ts) - close).total_seconds()) > OFF_MIN * 60


def _at(rows: list[tuple], tenor: int) -> list[float | None]:
    """Volatility (points) at each of XS for one snapshot's quotes [(expiry, dte, strike, iv, fwd)]: straight lines between strikes, total
    variance between the two expiries around `tenor`. Outside what was quoted there is no value."""
    by: dict[str, list[tuple]] = {}
    for r in rows:
        by.setdefault(r[0], []).append(r)
    fit = []
    for q in by.values():
        pts: dict[float, list[float]] = {}
        for _e, _d, k, iv, fwd in q:
            pts.setdefault(100 * (k / fwd - 1), []).append(iv)
        if len(pts) >= 4:
            x = sorted(pts)
            fit.append((float(q[0][1]), np.interp(XS, x, [sum(pts[i]) / len(pts[i]) for i in x], left=np.nan, right=np.nan)))
    fit.sort(key=lambda f: f[0])
    exact = next((f for f in fit if f[0] == tenor), None)
    lo, hi = next((f for f in reversed(fit) if f[0] < tenor), None), next((f for f in fit if f[0] > tenor), None)
    if exact:
        iv = exact[1]
    elif lo and hi and lo[0] > 0:
        w = (tenor - lo[0]) / (hi[0] - lo[0])
        iv = np.sqrt((1 - w) * lo[1] ** 2 * lo[0] / tenor + w * hi[1] ** 2 * hi[0] / tenor)
    else:
        return [None] * len(XS)
    return [None if v != v else round(100 * float(v), 2) for v in iv]


def _share(all_: list[float], v: float | None) -> int | None:
    """How many of the usual days were lower, in %."""
    return None if v is None or len(all_) < MIN_USUAL else round(100 * sum(x < v for x in all_) / len(all_))


def page(store, symbol: str = "SPX", tenor: int = 45) -> dict:
    snaps = store.query("SELECT id, ts, date, spot, note FROM snaps WHERE symbol=? AND id IN (SELECT MAX(id) FROM snaps GROUP BY symbol, date) ORDER BY date", (symbol,))
    if not snaps:
        return {"symbol": symbol, "tenor": tenor, "why": "no option quotes recorded yet: the hub records them at 15:40 ET each session", "days": 0}
    marks = ",".join("?" * len(snaps))
    rows: dict[int, list[tuple]] = {}
    with store.lock:
        for sid, *q in store.con.execute(f"SELECT snap_id, expiry, dte, strike, iv, fwd FROM quotes WHERE snap_id IN ({marks}) AND iv > 0 AND fwd > 0 AND dte > 0", [s["id"] for s in snaps]):
            rows.setdefault(sid, []).append(tuple(q))
    ten = {r["date"]: r for r in store.query("SELECT date, atm_iv, p25_iv, p10_iv, c25_iv FROM tenor_daily WHERE symbol=? AND tenor=?", (symbol, tenor))}
    gap = lambda a, b: None if a is None or b is None else round(100 * (a - b), 2)  # noqa: E731
    days = []
    for s in snaps:
        t = ten.get(s["date"]) or {}
        days.append({"date": s["date"], "off": taken_off_hours(s["ts"], s["date"]), "old": s["note"] == oldsurface.NOTE, "spot": s["spot"], "iv": _at(rows.get(s["id"], []), tenor),
                     "skew": gap(t.get("p25_iv"), t.get("atm_iv")), "tail": gap(t.get("p10_iv"), t.get("p25_iv")), "call": gap(t.get("atm_iv"), t.get("c25_iv")),
                     "atm": gap(t.get("atm_iv"), 0.0)})
    # a snapshot from hours after the bell is thin and late: the newest one taken around a close is "today"
    n = next((i for i in range(len(days) - 1, -1, -1) if not days[i]["off"]), len(days) - 1)
    now, usual = days[n], [d for d in days[:n] if not d["off"]]
    band = []
    for i in range(len(XS)):
        v = [d["iv"][i] for d in usual if d["iv"][i] is not None]
        band.append([round(float(x), 2) for x in np.quantile(v, (.1, .5, .9))] if len(v) >= MIN_USUAL else None)
    # "a week before" means five sessions, not five recordings: the days in between may be missing
    at = {d["date"]: d for d in days}
    past = []
    for back, label in BACK:
        d = date.fromisoformat(now["date"])
        for _ in range(back):
            d = nyse.previous_trading_day(d)
        got = at.get(d.isoformat())
        past.append({"label": label, "date": d.isoformat(), "iv": got["iv"] if got else None, "spot": got["spot"] if got else None, "off": bool(got and got["off"])})
    read = {}
    for k in MEASURES:
        v = [d[k] for d in usual if d[k] is not None]
        read[k] = {"now": now[k], "usual": round(float(np.median(v)), 2) if len(v) >= MIN_USUAL else None, "above": _share(v, now[k])}
    old = json.loads(store.get_meta(oldsurface.DONE) or "{}")
    return {"symbol": symbol, "tenor": tenor, "tenors": list(TENORS), "x": list(XS), "today": {k: now[k] for k in ("date", "off", "spot", "iv")}, "taken": snaps[n]["ts"], "late": [d["date"] for d in days[n + 1:]], "past": past, "band": band,
            "read": read, "hist": [{k: d[k] for k in ("date", "off", "old", "spot", *MEASURES)} for d in days], "days": len(days), "usual_days": len(usual), "imported": len(old.get("days") or [])}
