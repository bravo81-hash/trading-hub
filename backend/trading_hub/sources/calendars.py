"""K6: Forex Factory (this week) and TradingView (about 100 days) economic calendars, and the Fed's
FOMC meeting page. Fetch + parse only; merging and the KNOWN schedule live in market.econ."""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

from trading_hub.core import clock, freshness
from trading_hub.sources import Getter, SourceError, fetch_text

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
TV_URL = "https://economic-calendar.tradingview.com/events"
FED_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"

freshness.register("forexfactory", "Forex Factory", 2 * 60, market_hours_only=False)
freshness.register("tradingview_cal", "TradingView calendar", 3 * 24 * 60, market_hours_only=False)
freshness.register("fed_fomc", "Fed FOMC page", 30 * 24 * 60, market_hours_only=False)

# from: OD desk/market.py:381
RELEASES = [("FOMC", ("fed interest rate decision", "federal funds rate")),
            ("Payrolls", ("non farm payrolls", "nonfarm payrolls", "non-farm employment")),
            ("CPI", ("inflation rate", "core inflation rate", "cpi")), ("PCE", ("pce price index",)),
            ("GDP", ("gdp growth rate", "gdp q/q"))]
NOT_RELEASE = ("minutes", "expectations", "nowcast", "forecast")
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


# from: OD desk/market.py:335
def zulu(d: datetime) -> str:
    return d.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# from: OD desk/market.py:388
def release_kind(title: str) -> str | None:
    t = title.lower()
    if any(w in t for w in NOT_RELEASE):
        return None
    return next((k for k, words in RELEASES if any(t.startswith(w) or f" {w}" in t for w in words)), None)


# from: OD desk/market.py:395
def parse_releases(rows: list[dict]) -> list[dict]:
    """TradingView rows to one entry per release and day: {date, kind, title}, sorted."""
    seen, out = set(), []
    for e in rows:
        kind = release_kind(e.get("title") or "")
        day = (e.get("date") or "")[:10]
        if kind and day and (day, kind) not in seen:
            seen.add((day, kind))
            out.append({"date": day, "kind": kind, "title": e["title"]})
    return sorted(out, key=lambda r: (r["date"], r["kind"]))


# from: OD desk/market.py:407
def parse_tv_events(rows: list[dict]) -> list[dict]:
    out = []
    for e in rows:
        if (e.get("importance") or 0) >= 0 and e.get("title") and e.get("date"):
            out.append({"date": zulu(datetime.fromisoformat(e["date"].replace("Z", "+00:00"))), "title": e["title"],
                        "importance": 1 if (e.get("importance") or 0) >= 1 else 0, "kind": release_kind(e["title"]),
                        "source": "tv", "forecast": e.get("forecast"), "previous": e.get("previous"),
                        "actual": e.get("actual"), "period": e.get("period") or ""})
    return out


# from: OD desk/market.py:310 (_forex_factory, parsing part)
def parse_ff(text: str) -> tuple[list[dict], str | None]:
    """FF weekly JSON -> (US high/medium rows, last day the feed covers)."""
    try:
        events = json.loads(text) if text else []
    except ValueError as e:
        raise SourceError("Forex Factory: not JSON") from e
    rows, seen = [], set()
    for e in events:
        if e.get("country") != "USD" or e.get("impact") not in ("High", "Medium"):
            continue
        k = (e["title"], e["date"])
        if k in seen:
            continue
        seen.add(k)
        rows.append({"date": zulu(datetime.fromisoformat(e["date"])), "title": e["title"],
                     "importance": 1 if e["impact"] == "High" else 0, "kind": release_kind(e["title"]), "source": "ff",
                     "forecast": e.get("forecast") or None, "previous": e.get("previous") or None,
                     "actual": e.get("actual") or None, "period": ""})
    return rows, (max(e["date"] for e in events)[:10] if events else None)


# from: OD desk/market.py:410
def parse_fomc(html: str) -> list[str]:
    """Decision days from the Fed's meeting calendar page: the last day of each meeting."""
    year, out = None, []
    pattern = r"(\d{4}) FOMC Meetings|fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<"
    for y, month, days in re.findall(pattern, html, re.DOTALL):
        if y:
            year = int(y)
            continue
        m, d = MONTHS.get(re.split(r"[/-]", month.strip())[-1][:3].lower()), re.findall(r"\d+", days)
        if year and m and d:
            out.append(f"{year}-{m:02d}-{int(d[-1]):02d}")
    return sorted(set(out))


def fetch_ff(get: Getter | None = None) -> str:
    return fetch_text(FF_URL, get)


# from: OD desk/market.py:424 (_fetch_tv)
def fetch_tv(get: Getter | None = None, now: datetime | None = None) -> list[dict]:
    t = clock.now_et(now).astimezone(UTC)
    frm, to = t.strftime("%Y-%m-%dT00:00:00.000Z"), (t + timedelta(days=100)).strftime("%Y-%m-%dT00:00:00.000Z")
    text = fetch_text(TV_URL, get, params={"from": frm, "to": to, "countries": "US"},
                      headers={"Origin": "https://www.tradingview.com", "Referer": "https://www.tradingview.com/"})
    try:
        feed = json.loads(text).get("result") or []
    except ValueError as e:
        raise SourceError("TradingView calendar: not JSON") from e
    if not feed:
        raise SourceError("TradingView calendar: empty feed")
    return feed


def fetch_fomc(get: Getter | None = None) -> list[str]:
    days = parse_fomc(fetch_text(FED_URL, get))
    if not days:
        raise SourceError("Fed page: no meetings found")
    return days
