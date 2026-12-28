"""One open trade as the Risk grid sees it, and the repricing every C3 view shares.

Input is a plain dict per trade (see `normalise`): legs with signed qty, strike, right, expiry
date, open price and the leg's mark (mid, IV), plus the trade's spot, ONE margin and ONE P&L.
Account IDs never get here: `account` is an alias (MGN, SMSF).
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.core.pricing import bs_price, implied_vol

from . import volmove

MULT = 100
YEAR_S = 365 * 86400.0
DAY = timedelta(days=1)
AM_ROOTS = {"SPX", "RUT", "NDX"}  # from: od desk/risk.py:26 (standard monthlies settle at the open)
REF_DAYS = 30.0  # a volatility shift is in points of 30-day volatility
RUT_BETA = 1.2  # from: od desk/risk.py:415 (the Risk grid's default)


MID_SRC = "bid/ask mid"  # risk/feed.py: a leg marked at the market's bid/ask midpoint


def ok(x) -> bool:
    """JS `ok()`: a real, finite number."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _aware(x) -> datetime | None:
    if x is None or isinstance(x, datetime):
        dtv = x
    else:
        dtv = datetime.fromisoformat(str(x))
    if dtv is not None and dtv.tzinfo is None:
        raise ValueError("naive datetime: pass a timezone-aware time (ISO with offset)")
    return dtv


def _date(x) -> date:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    s = str(x).strip()
    return date(int(s[:4]), int(s[4:6]), int(s[6:8])) if len(s) == 8 and s.isdigit() else date.fromisoformat(s[:10])


def am_settled(root: str | None, expiry: date) -> bool:
    """AM-settled: an SPX/RUT/NDX standard monthly (third Friday, or the day before when it is a holiday; root without
    the W)."""
    # from: od desk/risk.py:686
    r = (root or "").upper()
    return r in AM_ROOTS and expiry in (nyse.third_friday(expiry.year, expiry.month),
                                        nyse.monthly_settlement(expiry.year, expiry.month))


def normalise(t: dict) -> dict:
    """Validate one trade dict and add each leg's expiry moment (aware, BUG-6 safe)."""
    out = {**t, "legs": []}
    out.setdefault("strategy", None)
    out.setdefault("account", "—")
    for lg in t.get("legs") or []:
        exp = _date(lg["expiry"])
        root = lg.get("root") or t.get("underlying")
        am = lg["am_settled"] if "am_settled" in lg else am_settled(root, exp)
        right = str(lg["right"]).upper()[:1]
        if right not in ("C", "P"):
            raise ValueError(f"leg right must be C or P, got {lg['right']!r}")
        out["legs"].append({**lg, "qty": float(lg["qty"]), "strike": float(lg["strike"]), "right": right,
                            "expiry": exp.isoformat(), "am_settled": am,
                            "exp_at": nyse.expiry_datetime(exp, am_settled=am)})
    for k in ("opened", "full_at"):
        if out.get(k):
            out[k] = _aware(out[k]).isoformat()
    return out


def index_vol(iv: float, spot: float, strike: float, right: str, years: float, carry: float | None) -> float:
    """A volatility recorded against the forward, as the one that gives the same price from the index itself, which is how every trade here is priced
    (no rates, no dividends). `carry`: feed.recorded_carry of its expiry; without one the volatility is used as it is."""
    if not carry or years <= 0:
        return iv
    px = bs_price(spot * math.exp(carry * years), strike, years, 0.0, 0.0, iv, right)
    return implied_vol(px, spot, strike, years, 0.0, 0.0, right) or iv


def _etday(x: datetime) -> date:
    return clock.us_date(x)


def dte_of(when: datetime, now: datetime) -> int:
    """Calendar days between US dates (like OptionStrat), never negative."""
    # from: od web/risk.js:109
    return max(0, (_etday(when) - _etday(now)).days)


def prep(t: dict, now: datetime) -> dict:
    """Per-leg vol fallback and the trade's P&L state, on `now` (aware).

    A leg without a usable IV takes its expiry's average, then 20%. `basis` says whether the
    P&L is from live marks ("live"), marks that are not live (prior close, delayed, frozen: "snapshot"), this session's last fully priced total ("full") or has
    unpriced legs counted at their open price ("partial").
    """
    # from: od web/risk.js:21 (prep) and od desk/risk.py:430 (_legs)
    now = _aware(now)
    t = normalise(t) if not t.get("legs") or "exp_at" not in t["legs"][0] else dict(t)
    # entry date (US Eastern) and days in trade: set for every trade, priced or not
    opened = _aware(t.get("opened"))
    t["entered"] = _etday(opened).isoformat() if opened else None
    t["dit_now"] = math.floor((now.timestamp() - opened.timestamp()) / 86400) if opened else t.get("dit")
    by_exp: dict[str, list[float]] = {}
    for lg in t["legs"]:
        iv = (lg.get("mark") or {}).get("iv")
        if ok(iv) and 0.01 < iv < 3:
            by_exp.setdefault(lg["expiry"], []).append(iv)
    legs = []
    for lg in t["legs"]:
        mk = lg.get("mark") or {}
        iv, alt = mk.get("iv"), by_exp.get(lg["expiry"])
        vol = iv if ok(iv) and 0.01 < iv < 3 else (sum(alt) / len(alt) if alt else 0.2)
        legs.append({**lg, "vol": vol, "mid": mk.get("mid") if ok(mk.get("mid")) else None,
                     "iv_src": "TWS" if ok(iv) and 0.01 < iv < 3 else ("expiry average" if alt else "default 20%")})
    t["legs"] = legs
    no_entry = any(lg.get("open_price") is None for lg in legs)
    if not legs or not ok(t.get("spot")) or t.get("realized_missing") or no_entry:
        # realized_missing: the trade has closed legs whose P&L the inputs don't carry (feed.py),
        # so its P&L and worst case can't be stated: unpriced, never counted from zero
        why = ("no legs" if not legs else "no underlying price" if not ok(t.get("spot"))
               else f"{t.get('closed_legs') or 'some'} closed leg(s): realised P&L not in the ONE report"
               if t.get("realized_missing") else "a leg has no entry price in the ONE report")
        t.update(priced=False, model0=None, pnl_now=None, basis="partial", marked=False, unpriced_why=why)
        return t
    t["priced"] = True
    t["first_exp"] = min(lg["exp_at"] for lg in legs)
    t["last_exp"] = max(lg["exp_at"] for lg in legs)
    t["model0"] = value(t, t["spot"], now, 0.0)
    t["unreal"] = sum(0.0 if lg["mid"] is None else lg["qty"] * MULT * (lg["mid"] - (lg.get("open_price") or 0.0))
                      for lg in legs)
    t["marked"] = all(lg["mid"] is not None for lg in legs)
    # legs priced without a two-sided market quote (IB's model price, the position value or a prior close): the
    # P&L can sit hundreds of dollars off ONE's (16 Dec 2026: IB's model price on deep ITM SPX puts), so the
    # plans won't fire a P&L-driven action on it. Marks with no source label (demo, older inputs) are not judged.
    t["unquoted"] = [f"{lg['strike']:g}{lg['right']} {(lg.get('mark') or {}).get('src')}" for lg in legs
                     if lg["mid"] is not None and (lg.get("mark") or {}).get("src") not in (None, MID_SRC)]
    quotes = {(lg.get("mark") or {}).get("quote") for lg in legs} - {None, "live"}
    t["quotes"] = sorted(quotes)
    # every leg priced, but some from a prior close / delayed / frozen quote: a snapshot, not live
    t["basis"] = ("snapshot" if quotes else "live") if t["marked"] else ("full" if ok(t.get("full_pnl")) else "partial")
    t["pnl_now"] = t["full_pnl"] if t["basis"] == "full" else (t.get("one_pnl") or 0.0) + t["unreal"]
    last = t.get("last_pnl")
    t["day_chg"] = (None if not t["marked"] else t["pnl_now"] - last if ok(last)
                    else t["pnl_now"] if t.get("new_since_close") else None)
    _gaps(t, now)
    m = t.get("margin")
    t["total_pct"] = 100 * t["pnl_now"] / m if ok(m) and m else None
    t["day_pct"] = 100 * t["day_chg"] / m if ok(m) and m and ok(t["day_chg"]) else None
    held = max(t["dit_now"] or 0, 1)
    t["per_day"] = t["total_pct"] / held if ok(t["total_pct"]) else None
    t["dollar_day"] = t["pnl_now"] / held if ok(t["pnl_now"]) else None
    t["entry_dte"] = (_etday(t["first_exp"]) - _etday(opened)).days if opened else None
    t["beta"] = t.get("beta") or (RUT_BETA if t.get("underlying") == "RUT" else 1.0)
    return t


def _gaps(t: dict, now: datetime) -> None:
    """What the model misses on each leg today: its mark less its model price, in US$ (`gap`). It is gone when that leg expires, since
    there only the strike counts; until 24 Dec 2026 it was carried along and moved a fly's best case by as much (Muse review)."""
    t["at0"] = now.timestamp()
    for lg in t["legs"]:
        mark = lg["mid"] if lg["mid"] is not None else lg.get("open_price") or 0.0       # an unpriced leg is counted at its open price
        lg["gap"] = lg["qty"] * MULT * mark - value(t, t["spot"], now, legs=[lg])
    if t["basis"] == "full":            # the P&L is a whole figure of earlier: what it differs by is spread over the legs
        miss = t["pnl_now"] - (t.get("one_pnl") or 0.0) - t["unreal"]
        for lg in t["legs"]:
            lg["gap"] += miss / len(t["legs"])


def let_go(legs: list[dict], at0: float, at: datetime) -> float:
    """US$ of the legs' `gap` that is gone by `at`: evenly over each leg's own life."""
    out = 0.0
    for lg in legs:
        if lg.get("gap"):
            end = lg["exp_at"].timestamp()
            out += lg["gap"] * min(max((at.timestamp() - at0) / max(end - at0, 1.0), 0.0), 1.0)
    return out


def reach(left_s: float) -> float:
    """`weight` of an option with `left_s` seconds to go."""
    x = REF_DAYS * 86400 / max(left_s, 86400)
    return x ** (1 / 2 if x <= 1 else 1 / 3)


def weight(exp_at: datetime, at: datetime) -> float:
    """How many points an expiry's volatility moves when 30-day volatility moves one: the one set of weights behind weighted vega (C20).
    From 30 days up the square root of 30 over the days left, as Ron Bertino weights vega. Under 30 days his rule gives too much, so there it
    is the cube root: on the hub's 51 recorded days (Oct to Dec 2026, SPX) 7 days moved 1.6 times and 14 days 1.3 times, the rule says 2.1 and
    1.5, the cube root 1.6 and 1.3. Fitted on those few days, so heuristic; RUT past 60 days moved less. No option counts as nearer than a day."""
    return reach(exp_at.timestamp() - at.timestamp())


def follow(legs: list[dict], underlying: str | None, spot: float) -> list[dict]:
    """The legs with volatility that moves with the price, as measured on the index (`volmove.usual`): up as it falls, down as it rises. Only
    for the indexes that were measured; any other legs come back as they are."""
    return [{**lg, "from": float(spot)} for lg in legs] if underlying in volmove.MEASURED else legs


def held(legs: list[dict]) -> list[dict]:
    """The legs with their volatility standing still again: a Greek is what one thing does while the others are held."""
    return [{k: v for k, v in lg.items() if k != "from"} for lg in legs]


def vol_at(lg: dict, spot, at: datetime):
    """A leg's volatility with the price at `spot` (one or an array) on `at`: its own, unless `follow` tied it to the price."""
    return lg["vol"] if lg.get("from") is None else lg["vol"] + volmove.usual(spot / lg["from"] - 1) * weight(lg["exp_at"], at)


def shifted(legs: list[dict], dv: float, now: datetime) -> list[dict]:
    """The legs with their volatility moved by `dv` points of 30-day volatility, each by its own `reach`."""
    return [{**lg, "vol": max(0.01, lg["vol"] + dv * reach(lg["exp_at"].timestamp() - now.timestamp()))} for lg in legs] if dv else legs


def shift_by_expiry(legs: list[dict], dv: float, now: datetime) -> list[dict]:
    """What a volatility slider really adds, in points, expiry by expiry: [{expiry, pts}], nearest first. No option goes under 1%, so a low
    one takes less of a fall than asked; the average of the expiry's options is given."""
    got: dict[str, list[float]] = {}
    for a, b in zip(legs, shifted(legs, dv, now)):
        got.setdefault(a["expiry"], []).append(b["vol"] - a["vol"])
    return [{"expiry": e, "pts": round(100 * sum(v) / len(v), 1)} for e, v in sorted(got.items())] if dv else []


def value(t: dict, spot: float, at: datetime, dv: float = 0.0, legs: list | None = None) -> float:
    """Model value (US$) of the open legs at `spot` on `at`, each leg's vol shifted by `dv`.

    Time is measured on absolute timestamps: two datetimes sharing the ET ZoneInfo subtract as wall
    clock in Python, which is an hour off across a DST change (an October `at`, a November expiry)."""
    # from: od web/risk.js:50 (value) == od desk/risk.py:446 (_value)
    return sum(lg["qty"] * MULT * bs_price(spot, lg["strike"], max(0.0, (lg["exp_at"].timestamp() - at.timestamp()) / YEAR_S),
                                           0.0, 0.0, max(0.01, float(vol_at(lg, spot, at)) + dv), lg["right"])
               for lg in (legs or t["legs"]))


def pnl_at(t: dict, spot: float, at: datetime, dv: float = 0.0) -> float:
    """Total trade P&L if spot were `spot` on `at`: today's P&L plus the model change. At a leg's expiry it is exact: strikes and cost."""
    # from: od web/risk.js:53, less what the model missed (`_gaps`)
    return t["pnl_now"] + value(t, spot, at, dv) - t["model0"] - let_go(t["legs"], t["at0"], at)


def greeks(t: dict, now: datetime) -> dict:
    """Book-style Greeks of one trade by finite differences (US$): per point, per day, per vol point."""
    # from: od web/risk.js:54
    from .greeklines import at_spot      # second degree and weighted vega (C20); it is built on this module
    s, h = t["spot"], t["spot"] * 0.001
    t = {**t, "legs": held(t["legs"])}
    v0, up, dn = value(t, s, now), value(t, s + h, now), value(t, s - h, now)
    return {"delta": (up - dn) / (2 * h), "gamma": (up - 2 * v0 + dn) / (h * h),
            "theta": value(t, s, now + DAY) - v0, "vega": value(t, s, now, 0.01) - v0,
            "dollar_delta_1pct": (up - dn) / (2 * h) * s * 0.01, **at_spot(t["legs"], s, now)}


def spread(t_legs: list[dict], spot: float, end: datetime, now: datetime) -> float | None:
    """One standard deviation of the price by `end`, in points, from the volatility of the options that expire then, nearest the price."""
    legs = [lg for lg in t_legs if lg["exp_at"] == end] or t_legs
    left = end.timestamp() - now.timestamp()
    return spot * min(legs, key=lambda lg: abs(lg["strike"] - spot))["vol"] * math.sqrt(left / YEAR_S) if legs and left > 0 else None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
