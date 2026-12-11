"""FLY market inputs on the hub: SPX/VIX history from C4's store, expiry helpers and the model chain.

from: FLY market.py. Yahoo and the bundled CSVs are gone: history is C4's index tables, and a missing
series is an error the page shows (never a default VIX). The model chain is FLY's DEMO chain, used only
when no TWS chain was fetched, and every row is labelled `model`.
"""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from trading_hub.core import clock
from trading_hub.core.pricing import VolTerm, option_metrics

ET = clock.ET
MEL = ZoneInfo("Australia/Melbourne")


def today_et() -> date:
    return clock.us_date()


def now_labels(now: datetime | None = None) -> tuple[str, str]:
    et = clock.now_et(now)
    mel = et.astimezone(MEL)

    def _fmt(dt, zone):
        return dt.strftime(f"%a {dt.day} %b %Y, %H:%M {zone}")

    return _fmt(et, "ET"), _fmt(mel, "Melbourne")


@dataclass
class MarketSnapshot:
    spx: pd.DataFrame
    vix: pd.Series
    vix9d: pd.Series
    vix3m: pd.Series
    vix6m: pd.Series
    r: float
    q: float
    as_of: str
    source: str
    notes: list[str] = field(default_factory=list)
    live_spot: float | None = None  # hub: the chain's index price when a TWS chain was fetched

    @property
    def spot(self) -> float:
        if self.live_spot:
            return float(self.live_spot)
        return float(self.spx["Close"].iloc[-1])

    @property
    def term(self) -> VolTerm:
        def last(s):
            return float(s.dropna().iloc[-1]) if s is not None and len(s.dropna()) else None
        # hub: no 18.0 default; snapshot_from_store refuses a missing VIX
        return VolTerm(vix=last(self.vix), vix9d=last(self.vix9d), vix3m=last(self.vix3m), vix6m=last(self.vix6m))


def snapshot_from_store(store, settings: dict, live_spot: float | None = None, V: dict | None = None) -> MarketSnapshot:
    """SPX bars (^GSPC) and the VIX family from C4's tables. Raises LookupError when SPX or VIX is missing.
    ``V``: the decision snapshot's vol_now reading; read here only when a caller has none (a chain landing mid-build
    must not give FLY a different reading from the board it is part of)."""
    spx = store.bars("^GSPC")
    if len(spx) < 210:
        raise LookupError("SPX daily history (^GSPC, 210+ days) is not loaded yet: run the Market refresh")
    spx = spx.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
    vix = store.dseries("VIX")
    if not len(vix):
        raise LookupError("VIX history is not loaded yet: run the Market refresh")
    p = settings.get("pricing") or {}
    vix9d, vix3m = store.dseries("VIX9D"), store.dseries("VIX3M")
    source, notes = "C4 index history", []
    V = V if V is not None else _vol_now(store)
    if V and V.get("src") == "live":
        # 11 Dec 2026 (one verdict): FLY's regime and conditions read today's live VIX levels, the same reading every gate,
        # the header and the Rule cards use (index.board.vol_now), not the last CBOE close (a day behind after the bell).
        day = pd.Timestamp(clock.us_date())
        vix, vix3m = _with_today(vix, day, V["vix"]), _with_today(vix3m, day, V["vix3m"])
        if V.get("front_src") == "live":
            vix9d = _with_today(vix9d, day, V["vix9d"])
        source, notes = "C4 index history + live VIX levels (index chain)", [f"VIX levels live from the index chain ({V.get('asof')})"]
    return MarketSnapshot(spx=spx, vix=vix, vix9d=vix9d, vix3m=vix3m,
                          vix6m=store.dseries("VIX6M"), r=float(p.get("r", 0.04)), q=float(p.get("q", 0.013)),
                          as_of=spx.index[-1].date().isoformat(), source=source, live_spot=live_spot, notes=notes)


def _vol_now(store) -> dict | None:
    from trading_hub.index import board
    try:
        return board.vol_now(store)
    except Exception:  # noqa: BLE001 - a store without the chain meta (tests): closes only
        return None


def _with_today(s: pd.Series, day: pd.Timestamp, v: float) -> pd.Series:
    """The daily series with today's live reading as its last point (replacing a same-day value)."""
    s = s[s.index < day] if len(s) else s
    return pd.concat([s, pd.Series([float(v)], index=pd.DatetimeIndex([day]))])


def third_friday(year: int, month: int) -> date:
    cal = calendar.Calendar(firstweekday=calendar.MONDAY)
    fridays = [d for d in cal.itermonthdates(year, month) if d.month == month and d.weekday() == 4]
    return fridays[2]


def third_friday_week(d: date) -> tuple[date, date]:
    """Monday and Friday of the week that contains the 3rd Friday of d's month."""
    tf = third_friday(d.year, d.month)
    monday = tf - timedelta(days=tf.weekday())  # Friday weekday is 4
    return monday, tf


def in_third_friday_week(d: date) -> bool:
    """True if d falls in the Mon–Fri week of that month's 3rd Friday.

    This is how we match an IB last-trade date to the monthly, including
    holiday weeks when the 3rd Friday itself is closed and IB dates the
    AM-settled SPX monthly on the Thursday (or another weekday) of that week.
    """
    monday, tf = third_friday_week(d)
    return monday <= d <= tf


def is_monthly_expiry(exp, trading_class: str | None = None) -> bool:
    """True for the AM-settled standard SPX monthly.

    Rules:
    - Trading class SPX is the monthly, whatever weekday IB reports, as long
      as the date is in the 3rd-Friday week of that month (Thursday, Friday,
      or a rarer mid-week last-trade day).
    - Trading class SPXW is the PM-settled weekly, even when its date is a
      3rd Friday — it is *not* a monthly.
    - With no class, accept a 3rd Friday or the Thursday of that week
      (IB's usual holiday-week dating).
    """
    if hasattr(exp, "year"):
        d = exp
    else:
        d = datetime.strptime(str(exp), "%Y%m%d").date()
    tc = (trading_class or "").upper()
    if tc == "SPXW":
        return False
    if tc == "SPX":
        return in_third_friday_week(d)
    # Unknown class: 3rd Friday, or Thursday before it.
    return in_third_friday_week(d) and d.weekday() in (3, 4)


def all_fridays(start: date, end: date) -> list[date]:
    d = start + timedelta(days=(4 - start.weekday()) % 7)
    out = []
    while d <= end:
        out.append(d)
        d += timedelta(days=7)
    return out


def monthly_expiries(start: date, months: int = 14) -> list[date]:
    out = []
    y, m = start.year, start.month
    for _ in range(months):
        tf = third_friday(y, m)
        if tf >= start:
            out.append(tf)
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def pick_expiries(today: date, targets: list[int], prefer_monthly: bool = True) -> dict[int, tuple[str, int, date, str]]:
    """Map target DTE → (yyyymmdd, actual_dte, date, kind).

    kind is 'monthly' (3rd Friday, traditional SPX AM) or 'weekly' (other Friday).
    """
    monthlies = monthly_expiries(today + timedelta(days=1), 16)
    fridays = all_fridays(today + timedelta(days=1), today + timedelta(days=250))
    result = {}
    for t in targets:
        def score(d: date, monthly: bool) -> tuple[int, int]:
            # Prefer closer DTE; if prefer_monthly, a monthly within 10 days wins ties
            dist = abs((d - today).days - t)
            penalty = 0 if (monthly or not prefer_monthly) else (0 if dist <= 4 else 5)
            return (dist + penalty, dist)

        best_m = min(monthlies, key=lambda d: abs((d - today).days - t)) if monthlies else None
        best_w = min(fridays, key=lambda d: abs((d - today).days - t)) if fridays else None
        if prefer_monthly and best_m is not None and abs((best_m - today).days - t) <= abs((best_w - today).days - t) + 10:
            chosen, kind = best_m, "monthly"
        else:
            # If weekly is meaningfully closer, use it
            if best_w is not None and (best_m is None or abs((best_w - today).days - t) < abs((best_m - today).days - t) - 4):
                # if the weekly IS a monthly, tag monthly
                kind = "monthly" if best_w in monthlies else "weekly"
                chosen = best_w
            else:
                chosen, kind = best_m, "monthly"
        dte = (chosen - today).days
        result[t] = (chosen.strftime("%Y%m%d"), dte, chosen, kind)
    return result


def expiry_fmt(exp: str) -> str:
    d = datetime.strptime(exp, "%Y%m%d")
    return d.strftime("%d %b %Y")


# ---------------------------------------------------------------------------
# Synthetic option chain (DEMO)
# ---------------------------------------------------------------------------

def _strike_grid(spot: float, lo_pct: float, hi_pct: float, step: int) -> list[float]:
    lo = math.floor(spot * lo_pct / step) * step
    hi = math.ceil(spot * hi_pct / step) * step
    return [float(k) for k in range(int(lo), int(hi) + step, step)]


def synthetic_chain(
    spot: float,
    expiry: str,
    dte: int,
    right: str,
    term: VolTerm,
    r: float,
    q: float,
    settings: dict,
    trading_class: str = "SPX",
) -> pd.DataFrame:
    """Black-Scholes chain with the VIX-based skew approximation."""
    band = settings["spot_put_band"] if right.upper().startswith("P") else settings["spot_call_band"]
    # Widen puts so a 25–50 pt BWB lower wing is always on the grid.
    from .structures import strike_multiple as _strike_multiple
    step = _strike_multiple(settings)
    strikes = _strike_grid(spot, band[0], band[1], step)
    skew = settings["pricing"]
    rows = []
    for k in strikes:
        m = option_metrics(spot, k, dte, right, term, r, q, skew_params=skew)
        # Synthetic conId: stable hash-like integer for display / tests (never sent to TWS)
        fake_con = int(f"{1 if right.upper()[0]=='C' else 2}{expiry}{int(k):05d}")
        rows.append({
            "conId": fake_con,
            "expiry": expiry,
            "tradingClass": trading_class,
            "exchange": "CBOE",
            "strike": k,
            "right": right.upper()[0],
            "bid": max(0.05, m["mid"] - 0.15),
            "ask": m["mid"] + 0.15,
            "mid": m["mid"],
            "delta": m["delta"],
            "theta": m["theta"],
            "vega": m["vega"],
            "gamma": m["gamma"],
            "iv": m["iv"],
            "dte": dte,
            "source": "model",
        })
    return pd.DataFrame(rows).sort_values("strike").reset_index(drop=True)
