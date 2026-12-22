"""Front/back IV ratio for held time spreads (calendars, diagonals, a fly + calendar). 8 Dec 2026, Bhavik.

Why: a calendar is short the front month and long the back month, so its vega is not one number. What moves it is
how the two months' IV move against each other: front IV falling faster than back IV helps a long calendar, front IV
rising faster hurts it even when "IV is up" (NavigationTrading, "Calendar vs Butterfly", Dec 2026). The hub showed
this at entry (Ideas → Index → Calendars: front/back IV, contango, forward vol) but not for a trade you already hold.

For each held trade with short options in a nearer expiry and long options in a later one:
  front IV  = qty-weighted IV of the front-month shorts, back IV = of the back-month longs (same right preferred);
  ratio     = front IV / back IV;
  history   = the same strikes and expiries read off the daily surface the hub records at 15:40 ET (SPX and RUT),
              one point per recorded session since the trade opened; "now" from the live leg marks;
  change    = ratio now less the ratio at the first recorded session on or after entry.
A reverse (short) calendar is long the front, so the reading flips. Heuristic: this reads the trade's position, it is
not a backtested signal, and the history exists only for symbols and days the recorder captured.
"""
from __future__ import annotations

import math
from datetime import date, datetime

FLAT = 0.02            # ratio moves smaller than this read as "flat"
RECORDED = ("SPX", "RUT")


def _exp(e: str) -> str:
    return str(e).replace("-", "")[:8]


def _iv_pts(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or x <= 0:
        return None
    return x * 100 if x < 3 else x   # stored as a fraction (0.18) or points (18)


def split(trade: dict) -> dict | None:
    """The front shorts and back longs of a time spread, or None when the trade isn't one."""
    legs = [lg for lg in trade.get("legs") or [] if lg.get("right") in ("C", "P") and lg.get("expiry") and lg.get("qty")]
    exps = sorted({_exp(lg["expiry"]) for lg in legs})
    if len(exps) < 2:
        return None
    shorts = [lg for lg in legs if lg["qty"] < 0]
    longs = [lg for lg in legs if lg["qty"] > 0]
    if not shorts or not longs:
        return None
    s_front = min(_exp(lg["expiry"]) for lg in shorts)
    l_front = min(_exp(lg["expiry"]) for lg in longs)
    kind = "long" if s_front < max(_exp(lg["expiry"]) for lg in longs) else "short"
    if kind == "long":   # short the front, long a later month (calendar, diagonal, fly + calendar)
        front = [lg for lg in shorts if _exp(lg["expiry"]) == s_front]
        later = [lg for lg in longs if _exp(lg["expiry"]) > s_front]
    else:                # reverse calendar: long the front, short a later month
        front = [lg for lg in longs if _exp(lg["expiry"]) == l_front]
        later = [lg for lg in shorts if _exp(lg["expiry"]) > l_front]
    if not later:
        return None
    back_exp = max({_exp(lg["expiry"]) for lg in later}, key=lambda e: sum(abs(lg["qty"]) for lg in later if _exp(lg["expiry"]) == e))
    back = [lg for lg in later if _exp(lg["expiry"]) == back_exp]
    rights = {lg["right"] for lg in front}
    same = [lg for lg in back if lg["right"] in rights]
    return {"kind": kind, "front": front, "back": same or back, "front_exp": _exp(front[0]["expiry"]), "back_exp": back_exp}


def _wavg(pairs: list[tuple[float, float]]) -> float | None:
    w = sum(q for _, q in pairs)
    return sum(v * q for v, q in pairs) / w if w else None


def _live_iv(legs: list[dict]) -> float | None:
    vals = [(_iv_pts((lg.get("mark") or {}).get("iv")), abs(lg["qty"])) for lg in legs]
    if any(v is None for v, _ in vals):
        return None
    return _wavg(vals)


def _strike(legs: list[dict]) -> float:
    return _wavg([(float(lg["strike"]), abs(lg["qty"])) for lg in legs]) or float(legs[0]["strike"])


def _smile_iv(points: list[tuple[float, float]], k: float) -> float | None:
    """IV at strike k from (strike, iv) points: linear inside, none outside (no extrapolation)."""
    pts = sorted(points)
    if not pts or k < pts[0][0] or k > pts[-1][0]:
        return None
    for (k0, v0), (k1, v1) in zip(pts, pts[1:]):
        if k0 <= k <= k1:
            return v0 if k1 == k0 else v0 + (v1 - v0) * (k - k0) / (k1 - k0)
    return pts[0][1] if pts[0][0] == k else None


def surface_iv(snap_rows: list[dict], snap_date: str, expiry: str, k: float, right: str) -> float | None:
    """IV (vol points) at (expiry, strike) on one recorded day. A held expiry the recorder skipped is interpolated in
    total variance between the recorded expiries either side; nothing outside them."""
    by_exp: dict[str, list[tuple[float, float]]] = {}
    for r in snap_rows:
        iv = _iv_pts(r.get("iv"))
        if iv is None or r.get("right") != right:
            continue
        by_exp.setdefault(str(r["expiry"]), []).append((float(r["strike"]), iv))
    d0 = datetime.strptime(snap_date, "%Y-%m-%d").date()

    def t(e: str) -> float:
        return max((datetime.strptime(e, "%Y%m%d").date() - d0).days, 0) / 365.0

    if expiry in by_exp:
        return _smile_iv(by_exp[expiry], k)
    te = t(expiry)
    if te <= 0:
        return None
    below = [e for e in by_exp if e < expiry]
    above = [e for e in by_exp if e > expiry]
    if not below or not above:
        return None
    e0, e1 = max(below), min(above)
    v0, v1 = _smile_iv(by_exp[e0], k), _smile_iv(by_exp[e1], k)
    t0, t1 = t(e0), t(e1)
    if v0 is None or v1 is None or t1 <= t0:
        return None
    w0, w1 = (v0 / 100) ** 2 * t0, (v1 / 100) ** 2 * t1
    w = w0 + (w1 - w0) * (te - t0) / (t1 - t0)
    return math.sqrt(w / te) * 100 if w > 0 else None


def _side_iv(rows, day, legs, expiry) -> float | None:
    vals = [(surface_iv(rows, day, expiry, float(lg["strike"]), lg["right"]), abs(lg["qty"])) for lg in legs]
    if any(v is None for v, _ in vals):
        return None
    return _wavg(vals)


def history(store, symbol: str, sp: dict, since: str | None, until: str | None = None) -> tuple[list[dict], int]:
    """One point per recorded session from `since` (YYYY-MM-DD) to the front expiry. Returns (points, days skipped)."""
    if symbol not in RECORDED:
        return [], 0
    stop = until or f"{sp['front_exp'][:4]}-{sp['front_exp'][4:6]}-{sp['front_exp'][6:]}"
    snaps = store.query("SELECT id, date FROM snaps WHERE symbol=? AND date>=? AND date<=? ORDER BY date",
                        (symbol, since or "0000-00-00", stop))
    out, skipped = [], 0
    for s in snaps:
        rows = store.query("SELECT expiry, strike, right, iv FROM quotes WHERE snap_id=?", (s["id"],))
        f = _side_iv(rows, s["date"], sp["front"], sp["front_exp"])
        b = _side_iv(rows, s["date"], sp["back"], sp["back_exp"])
        if f is None or b is None:
            skipped += 1
            continue
        out.append({"date": s["date"], "front": round(f, 2), "back": round(b, 2), "ratio": round(f / b, 4)})
    return out, skipped


def _day(v) -> str | None:
    if not v:
        return None
    if isinstance(v, (datetime, date)):
        return v.isoformat()[:10]
    return str(v)[:10]


def read(trade: dict, store, today: str | None = None) -> dict | None:
    """The ratio reading for one trade, or None when it isn't a time spread."""
    sp = split(trade)
    if sp is None:
        return None
    sym = str(trade.get("underlying") or "").upper()
    opened = _day(trade.get("opened"))
    pts, skipped = history(store, sym, sp, opened) if store is not None else ([], 0)
    f_now, b_now = _live_iv(sp["front"]), _live_iv(sp["back"])
    now = None
    if f_now is not None and b_now:
        now = {"date": today, "front": round(f_now, 2), "back": round(b_now, 2), "ratio": round(f_now / b_now, 4), "live": True}
    elif pts:
        now = {**pts[-1], "live": False}
    entry = pts[0] if pts else None
    change = state = None
    if now and entry:
        change = round(now["ratio"] - entry["ratio"], 4)
        good = change < 0 if sp["kind"] == "long" else change > 0
        state = "flat" if abs(change) < FLAT else ("helping" if good else "hurting")
    why = None
    if not pts:
        why = (f"no recorded {sym} surface since entry: the recorder keeps SPX and RUT only" if sym not in RECORDED
               else "no recorded surface since entry covers these strikes and expiries yet")
    elif entry and opened and entry["date"] > opened:
        why = f"entry reading is the first recorded session after the open ({entry['date']}), not the fill"
    return {
        "id": trade.get("id"), "name": trade.get("name"), "account": trade.get("account"), "underlying": sym,
        "kind": sp["kind"], "opened": opened,
        "front": {"expiry": sp["front_exp"], "strike": round(_strike(sp["front"]), 1), "rights": sorted({lg["right"] for lg in sp["front"]})},
        "back": {"expiry": sp["back_exp"], "strike": round(_strike(sp["back"]), 1), "rights": sorted({lg["right"] for lg in sp["back"]})},
        "now": now, "entry": entry, "change": change, "state": state, "points": pts, "skipped": skipped, "why": why,
        "reading": ("Long calendar: a falling ratio means the front month you sold is losing IV faster than the back "
                    "month you bought. That helps; a rising ratio hurts, even if overall IV is up."
                    if sp["kind"] == "long" else
                    "Reverse calendar: you own the front month, so a rising ratio helps and a falling one hurts."),
        "heuristic": True,
    }


def all_trades(data: dict | None, store, account: str | None = None, today: str | None = None) -> list[dict]:
    out = []
    for t in (data or {}).get("trades") or []:
        if account and t.get("account") != account:
            continue
        r = read(t, store, today)
        if r is not None:
            out.append(r)
    out.sort(key=lambda r: ({"hurting": 0, "flat": 1, "helping": 2, None: 3}[r["state"]], r["name"] or ""))
    return out
