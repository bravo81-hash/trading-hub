"""D6 economic calendar: Forex Factory for its week, TradingView after it, the official schedules in
KNOWN wherever neither has the event; long-range release dates for the "events before expiry" checks.

Feeds are fetched by refresh() (sources.calendars) and cached in market_meta; reads never touch the
network. BUG-4 fixed: releases_past() counts from the US/ET date (core.clock.us_date), not the laptop's.
"""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta, timezone

from trading_hub.core import clock
from trading_hub.sources import calendars as cal
from trading_hub.sources import report

ET, MELB = clock.ET, clock.MELBOURNE

# from: OD desk/market.py:270 - official schedules (bls.gov, federalreserve.gov, read 2026-11-01). Extend yearly.
KNOWN = {
    "CPI": ("08:30", "CPI (schedule)", ["2026-11-10", "2026-12-10", "2027-01-13", "2027-02-11", "2027-03-10", "2027-04-13", "2027-05-12",
                                        "2027-06-10", "2027-07-14", "2027-08-11", "2027-09-14", "2027-10-14", "2027-11-10", "2027-12-10"]),
    "Payrolls": ("08:30", "Nonfarm payrolls (schedule)", ["2026-11-06", "2026-12-04", "2027-01-08", "2027-02-05", "2027-03-05", "2027-04-02", "2027-05-07",
                                                          "2027-06-04", "2027-07-02", "2027-08-06", "2027-09-03", "2027-10-08", "2027-11-05", "2027-12-03"]),
    "FOMC": ("14:00", "FOMC decision (schedule)", ["2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15",
                                                   "2027-10-27", "2027-12-08"]),
    "Election": ("19:00", "US midterm election", ["2026-11-03"]),
}


def _ts(store, k):
    v = store.get_meta(k)
    return datetime.fromisoformat(v) if v else None


# from: OD desk/market.py:339
def two_zones(when) -> str:
    """'Tue 3 Nov 7:00 PM ET · Wed 11:00 AM Melb': the US date and time, then the same moment in Melbourne."""
    t = datetime.fromisoformat(when.replace("Z", "+00:00")) if isinstance(when, str) else when
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    us, melb = t.astimezone(ET), t.astimezone(MELB)

    def hm(x):
        return f"{x.hour % 12 or 12}:{x.minute:02d} {'AM' if x.hour < 12 else 'PM'}"
    return f"{us:%a} {us.day} {us:%b} {hm(us)} ET · {melb:%a} {hm(melb)} Melb"


# from: OD desk/market.py:348
def known_events(store) -> list[dict]:
    rows = []
    fed = json.loads(store.get_meta("fed:fomc") or "[]")
    for kind, (at, title, days) in KNOWN.items():
        for day in sorted(set(days) | set(fed if kind == "FOMC" else ())):
            h, m = (int(x) for x in at.split(":"))
            when = datetime.combine(datetime.fromisoformat(day).date(), time(h, m), ET)
            rows.append({"date": cal.zulu(when), "title": title, "importance": 1, "kind": kind, "source": "schedule",
                         "forecast": None, "previous": None, "actual": None, "period": ""})
    return rows


# from: OD desk/market.py:359
def known_to() -> str | None:
    return min((max(days) for kind, (_, _, days) in KNOWN.items() if kind != "Election"), default=None)


def refresh(store, fresh=None, get=None, now=None) -> list[str]:
    """Fetch FF, TradingView and the Fed page; a failure keeps the last good copy. Returns what failed."""
    t = clock.now_et(now).isoformat(timespec="seconds")
    bad = []
    try:
        text = report(fresh, "forexfactory", lambda: cal.fetch_ff(get))
        cal.parse_ff(text)
        store.set_meta("ff:thisweek", text)
        store.set_meta("ff:thisweek:ts", t)
    except Exception as e:
        bad.append(f"Forex Factory: {type(e).__name__}")
    try:
        feed = report(fresh, "tradingview_cal", lambda: cal.fetch_tv(get, now))
        rows = cal.parse_releases(feed)
        store.set_meta("tv:releases", json.dumps({"rows": rows, "to": max(e["date"] for e in feed)[:10]}))
        store.set_meta("tv:releases:ts", t)
        store.set_meta("tv:events", json.dumps(cal.parse_tv_events(feed)))
        store.set_meta("tv:events:ts", t)
    except Exception as e:
        bad.append(f"TradingView: {type(e).__name__}")
    try:
        store.set_meta("fed:fomc", json.dumps(report(fresh, "fed_fomc", lambda: cal.fetch_fomc(get))))
    except Exception as e:
        bad.append(f"Fed: {type(e).__name__}")
    return bad


# from: OD desk/market.py:338 (_merged)
def merged(store, now=None):
    ff_text = store.get_meta("ff:thisweek")
    try:
        ff, ff_to = cal.parse_ff(ff_text) if ff_text else ([], None)
    except Exception:
        ff, ff_to = [], None
    tv = json.loads(store.get_meta("tv:events") or "[]")
    tv = [r for r in tv if (not ff_to or r["date"][:10] > ff_to) and "election" not in r["title"].lower()]
    rows = ff + tv
    have = {(r["date"][:10], r.get("kind")) for r in rows}
    rows += [r for r in known_events(store) if (r["date"][:10], r["kind"]) not in have]
    ts = _ts(store, "tv:events:ts")
    tv_on = bool(tv) and bool(ts) and ts > clock.now_et(now) - timedelta(days=3)
    tv_to = max((r["date"][:10] for r in tv), default=None) if tv_on else None
    return sorted(rows, key=lambda r: r["date"]), max(filter(None, (ff_to, tv_to)), default=None)


# from: OD desk/market.py:375 (calendar)
def calendar(store, date_from=None, date_to=None, widen=True, now=None) -> dict:
    rows, live_to = merged(store, now)
    today = clock.now_et(now).astimezone(timezone.utc).date()  # event times are UTC, as in OD
    lo = datetime.fromisoformat(date_from).date() if date_from else None
    hi = datetime.fromisoformat(date_to).date() if date_to else None
    near = (hi or today + timedelta(days=45)).isoformat()
    rows = [r for r in rows if r["source"] != "schedule" or r["date"][:10] <= near]
    out = [r for r in rows if (not lo or r["date"][:10] >= lo.isoformat()) and (not hi or r["date"][:10] <= hi.isoformat())]
    want = (hi or today + timedelta(days=7)).isoformat()
    state = "unavailable" if not live_to or live_to < today.isoformat() else "ok" if live_to >= want else "partial"
    note = {"unavailable": "Calendar feed unavailable: showing the known schedule only (CPI, payrolls, FOMC, elections).",
            "partial": f"Calendar feeds reach {live_to}: after that, the known schedule only (CPI, payrolls, FOMC, elections).",
            "ok": ""}[state]
    if widen and not out and (lo or hi):
        res = calendar(store, now=now)
        res["note"] = note or "Nothing in this window: showing the rest of the feed."
        return res
    for r in out:
        r["zones"] = two_zones(r["date"])
    return {"result": out, "status": "ok", "feed": state, "live_to": live_to, "note": note, "known_to": known_to()}


# from: OD desk/market.py:460
def releases(store, now=None) -> dict:
    raw, ts = store.get_meta("tv:releases"), _ts(store, "tv:releases:ts")
    tv = json.loads(raw) if raw else {"rows": [], "to": None}
    rows = {(r["date"], r["kind"]): r for r in tv["rows"]}
    for d in json.loads(store.get_meta("fed:fomc") or "[]"):
        rows[(d, "FOMC")] = {"date": d, "kind": "FOMC", "title": "FOMC decision"}
    age = (clock.now_et(now) - ts).days if ts else 99
    return {"ok": age <= 7, "rows": sorted(rows.values(), key=lambda r: (r["date"], r["kind"])),
            "ts": ts.isoformat() if ts else None, "to": tv["to"]}


# from: OD desk/market.py:471 (BUG-4 fixed)
def releases_past(rel: dict, expiry: str, now=None) -> dict:
    """What an expiry (ISO date) runs past from today (US/ET) on. `beyond`: past the known releases, so an
    empty list is not a clean window; `events` is None when the dates are unavailable."""
    if not rel["ok"]:
        return {"events": None, "beyond": True}
    today = clock.us_date(now).isoformat()  # BUG-4: OD used date.today() (Melbourne: already tomorrow in the US session)
    return {"events": [r for r in rel["rows"] if today <= r["date"] <= expiry], "beyond": expiry > (rel["to"] or "")}


# from: OD desk/readiness.py:111 (_events) and :124 (_feed_note)
BIG = ("CPI", "FOMC", "Federal Funds", "Fed Chair", "Non-Farm", "Nonfarm", "PCE", "GDP", "Powell")
BIG_KINDS = ("CPI", "FOMC", "Payrolls", "PCE", "GDP")
NOT_BIG = ("GDPNow", "Productivity")


def big_events(store, now=None) -> tuple[list[dict], dict]:
    """High-impact US releases in the next 3 days, and what the feed is worth."""
    t = clock.now_et(now).astimezone(timezone.utc)
    try:
        c = calendar(store, t.date().isoformat(), (t.date() + timedelta(days=3)).isoformat(), widen=False, now=now)
    except Exception:
        return [], {"state": "unavailable", "note": "Calendar feed unavailable."}
    nowz = t.isoformat(timespec="seconds").replace("+00:00", "Z")
    ev = [e for e in c["result"] if e["date"] >= nowz and not any(k.lower() in e.get("title", "").lower() for k in NOT_BIG)
          and (e.get("kind") in BIG_KINDS or any(k.lower() in e.get("title", "").lower() for k in BIG))]
    return ev, {"state": c["feed"], "note": c.get("note") or ""}
