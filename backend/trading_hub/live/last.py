"""The newest price the hub has of SPX, RUT and VIX when they don't stream (BUG-212), and when it is from. Read-only, for the page's top line.

After the close the daily series can be a day behind until its next refresh, while TWS was read at the bell. So every reading competes: the last
streamed price, the index quotes, the spot behind his own options, and the daily close. The newest wins; each says its time."""
from __future__ import annotations

from datetime import datetime

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

SYMS = ("SPX", "RUT", "VIX")


def _day(at: datetime, sym: str) -> tuple[datetime, bool]:
    """(the market moment a reading shows, whether that is a session's close): out of hours a price is the last session's. Not so the VIX before the
    open: Cboe works it out from 3:15 AM New York, so that one keeps its own time (BUG-227)."""
    t = clock.now_et(at)
    if sym == "VIX" and nyse.is_trading_day(t.date()) and "03:15" <= f"{t:%H:%M}" < "09:30":
        return t, False
    return (t, False) if nyse.is_rth(t) else (nyse.session_close(nyse.last_completed_session(t)), True)


def _time(x) -> datetime | None:
    try:
        return x if isinstance(x, datetime) else datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None


def readings(sym: str, series, quotes: dict, blob: dict | None, data: dict | None) -> list[tuple[float, datetime, str]]:
    """Every price of this index with a time, the most exact source first: for one and the same moment the first one counts."""
    out: list[tuple] = []
    if len(series):
        end = nyse.session_close(datetime.fromisoformat(str(series.index[-1])[:10]).date())
        out.append((float(series.iloc[-1]), end, "daily close"))
    if q := quotes.get(sym):
        out.append((q["px"], q["at"], "TWS"))
    if blob and sym == "VIX":
        from trading_hub.index import board
        if (v := (blob.get("vol") or {}).get("VIX")) and not board._not_todays(blob, "VIX"):
            out.append((float(v), blob.get("ts"), "index quotes"))
    elif blob:
        from trading_hub.index import a14
        out.append((((blob.get("symbols") or {}).get(sym) or {}).get("spot"), a14.sym_ts(blob, sym), "index quotes"))
    if data and not data.get("demo"):
        out += [(t["spot"], data.get("as_of"), "your options' own prices") for t in data.get("trades") or [] if t.get("underlying") == sym and t.get("spot")][:1]
    return [(float(p), t, src) for p, at, src in out if p and p > 0 and (t := _time(at)) is not None]


def newest(sym: str, series, quotes: dict, blob: dict | None, data: dict | None, now: datetime | None = None) -> dict | None:
    """{px, chg_pct, at, close, source}: `close` is the session (a date) when it is that session's last price. None: no price with a time."""
    now, best = clock.now_et(now), None
    series = series.dropna()
    for px, at, src in readings(sym, series, quotes, blob, data):
        if clock.now_et(at) > now:       # a time ahead of the clock is no time
            continue
        moment, shut = _day(at, sym)
        if best is None or moment > best[1]:
            best = (px, moment, shut, src)
    if best is None:
        return None
    px, moment, shut, src = best
    before = nyse.previous_trading_day(moment.date()).isoformat()
    prev = next((float(v) for d, v in reversed(list(series.items())[-5:]) if str(d)[:10] == before), None)      # another day's close would make a wrong change
    return {"px": px, "chg_pct": 100 * (px / prev - 1) if prev else None, "at": moment.isoformat(), "close": moment.date().isoformat() if shut else None, "source": src}


def all_of(st, now: datetime | None = None) -> dict[str, dict | None]:
    from trading_hub.index import a14
    from trading_hub.index import service as S
    from trading_hub.risk import inputs
    store, feed = S.store_of(st), st.extras.get("live")
    try:
        blob = a14.load_chain(store)
    except Exception:  # noqa: BLE001  unreadable quotes: the others still count
        blob = None
    data = inputs.current(st)
    return {s: newest(s, store.series(s), feed.quotes if feed else {}, blob, data, now) for s in SYMS}
