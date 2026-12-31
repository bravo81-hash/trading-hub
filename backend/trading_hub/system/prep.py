"""Everything read and ready one hour before the close (N22, 31 Dec 2026).

He sleeps while TWS and the hub run on the Mac, logs in on the PC about an hour before the US close, and doesn't want to press Refresh and wait for the
stock scan then. So on every trading day the hub reads all of it by itself, so that it is finished by then: the slow parts first, the option quotes
last, because those count as current for 30 minutes only. Times go by the New York close (holidays and the 13:00 closes too), so neither country's
daylight saving moves it.

What was read is known from each step's own record in the database, which goes along when the hub moves to the other computer: the hub there sees that
all is done and starts nothing. A step that failed, or found TWS logged out, is tried again until half an hour before the close; one that got only part of it once more, if there is time, and the pages name what it lacks."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

log = logging.getLogger(__name__)
WEB = ("market", "heads", "flex", "macro")            # macro before the scan: both write the price files
SLOW = ("held_chains", "expected")
QUOTES = ("positions", "risk", "pnl", "index_chain", "fly_chains")
TYPICAL = {"held_chains": 240.0, "expected": 240.0, "fly_chains": 420.0, "index_chain": 90.0, "risk": 60.0, "positions": 20.0, "pnl": 20.0}
NAMES = {"market": "market data", "heads": "events", "flex": "IBKR statements", "macro": "macro funds", "find": "stock ideas", "held_chains": "held stocks' options",
         "expected": "expected moves", "positions": "positions", "risk": "your option prices", "pnl": "today's P&L", "index_chain": "SPX and RUT quotes", "fly_chains": "FLY quotes"}
READY_MIN = 60                          # before the close
END = timedelta(minutes=30)             # before the close: nothing new starts after this, the rest of the session is his
FIND_END = timedelta(minutes=45)
RETRY = timedelta(minutes=5)
TRIES = {"find": 2}                     # the others 3 times
TOP_UP = timedelta(minutes=30)          # this long after `ready` the quotes are kept current while he hasn't logged in yet
TOP_AGE = {"fly_chains": timedelta(minutes=18), "held_chains": timedelta(minutes=40)}
TELL_AFTER = timedelta(minutes=5)
TOLD, TIMES = "system:prep_told", "system:prep_times"
_mem: dict = {"day": None, "tries": {}, "place": None}


def cfg(settings: dict | None) -> dict:
    c = (settings or {}).get("prep") or {}
    return {"on": bool(c.get("on", True)), "ready_min": max(30, min(180, int(c.get("ready_min", READY_MIN))))}


def _last(key: str) -> dict:
    from trading_hub.system import update
    try:
        return json.loads(update._meta_store().get_meta(update.STEP_META + key) or "null") or {}
    except Exception:  # noqa: BLE001 - not known when: read it again
        return {}


def _secs(key: str) -> float:
    got = _last(key)
    return max(float(got.get("secs") or 0), 5.0) if got.get("state") in ("done", "partial") else TYPICAL.get(key, 60.0)


def window(st, day: date) -> dict | None:
    """When this session's reading starts, when the quotes are read, when all is ready, and when nothing new starts any more. None: no session."""
    bell = nyse.session_close(day)
    if bell is None:
        return None
    from trading_hub.api import stocks
    ready = bell - timedelta(minutes=cfg(st.settings)["ready_min"])
    quotes = ready - timedelta(seconds=min(1800.0, max(300.0, 1.3 * sum(map(_secs, QUOTES)) + 180)))
    slow = 1.3 * (sum(stocks._stage_secs().values()) + sum(map(_secs, SLOW))) + 180
    start = max(quotes - timedelta(seconds=min(7200.0, max(1800.0, slow))), nyse.session_open(day) + timedelta(minutes=15))
    w = {"day": day, "start": start, "quotes": max(quotes, start), "ready": ready, "end": bell - END, "bell": bell}
    kept = _kept_times()        # once begun the times stand: how long today's steps took must not move them, or what was read counts as too early
    return {**w, **{k: _time(kept[k]) for k in ("start", "quotes")}} if kept.get("ready") == ready.isoformat() else w


def _kept_times() -> dict:
    from trading_hub.system import update
    try:
        return json.loads(update._meta_store().get_meta(TIMES) or "null") or {}
    except ValueError:
        return {}


def _time(at) -> datetime | None:
    try:
        return clock.now_et(datetime.fromisoformat(at))
    except (TypeError, ValueError):
        return None


def _read(st, key: str, w: dict) -> tuple[datetime | None, str | None]:
    """(when it was read for this session, why it wasn't). A step that had nothing to do counts as read."""
    if key == "find":
        box, job = st.extras.get("stocks") or {}, _job()
        at = _time((box.get("structurer") or {}).get("at_iso"))
        if at and at >= w["start"] and box.get("scan") and not box["scan"].get("demo"):
            return at, None
        return None, "still being read" if job.get("state") == "running" else str(job.get("error") or "")[:120] or None
    got = _last(key)
    at = _time(got.get("at"))
    if at is None or at < (w["quotes"] if key in QUOTES else w["start"]):
        return None, None
    why = str(got.get("detail") or "")
    if got.get("state") in ("done", "partial") or got.get("state") == "skipped" and "TWS is not connected" not in why:
        return at, None
    return None, "TWS was not connected" if got.get("state") == "skipped" else why[:120] or "it failed"


def _gap(key: str) -> str | None:
    """What a step that was read lacks. None: nothing."""
    got = _last(key) if key != "find" else {}
    return (str(got.get("detail") or "")[:160] or "part of it") if got.get("state") == "partial" else None


def _job() -> dict:
    from trading_hub.api import stocks
    return stocks.job_view()


def _today(now: datetime) -> None:
    if _mem["day"] != now.date():
        _mem.update(day=now.date(), tries={}, place=None)


def plan(st, now: datetime | None = None) -> tuple[str, list[str]] | None:
    """What to read next, if anything, for `update.loop`. One group at a time, so a Refresh he presses never waits for all of it."""
    from trading_hub.system import update
    now = clock.now_et(now)
    if not cfg(st.settings)["on"] or (st.settings.get("risk") or {}).get("demo_inputs") or not (w := window(st, now.date())) or not w["start"] <= now < w["end"]:
        return None
    _today(now)
    if _kept_times().get("ready") != w["ready"].isoformat():
        update._meta_store().set_meta(TIMES, json.dumps({k: w[k].isoformat() for k in ("start", "quotes", "ready")}))
    up, finding, late = update._tws_up(st), _job().get("state") == "running", now >= w["quotes"]
    groups = [QUOTES, WEB, SLOW, ("find",)] if late else [WEB, ("find",), SLOW]
    if finding:         # the scan holds the price files and reads the held stocks itself
        groups = [QUOTES] if late else []

    def due(k: str) -> bool:
        if _read(st, k, w)[0] or k in update._TWS_KEYS and not up or k == "find" and now >= w["bell"] - FIND_END:
            return False
        n, at = _mem["tries"].get(k, (0, None))
        return n < TRIES.get(k, 3) and (at is None or now - at >= RETRY)
    for g in groups:
        if keys := [k for k in g if due(k)]:
            for k in keys:
                _mem["tries"][k] = (_mem["tries"].get(k, (0, None))[0] + 1, now)
            if g is QUOTES:
                _mem["place"] = st.tws.status.place if up else None
                _mem["quotes"] = up and now < w["ready"]        # later than that he is here himself
            return "before-close", keys
        if g == ("find",) and not late and not _read(st, "find", w)[0] and up and _mem["tries"].get("find", (0, None))[0] < TRIES["find"]:
            return None         # a failed scan waits for its second try; the option chains come after it
    # Read in part: once more, when it can't hold up the quotes or run past the hour
    until = w["ready"] if late else w["quotes"]
    for k in () if finding else (*WEB, *SLOW, *(QUOTES if late else ())):
        at, _ = _read(st, k, w)
        if at and _gap(k) and "gap:" + k not in _mem["tries"] and now - at >= RETRY and now + timedelta(seconds=_secs(k)) <= until and (up or k not in update._TWS_KEYS):
            _mem["tries"]["gap:" + k] = (1, now)
            return "before-close", [k]
    # He isn't here yet: the option quotes would be old by the time he is. Not once TWS is open somewhere else, or after half an hour
    if up and not finding and _mem.get("quotes") and _mem["place"] == st.tws.status.place and w["ready"] <= now < min(w["ready"] + TOP_UP, w["end"]):
        for k, age in TOP_AGE.items():
            at, tried = _time(_last(k).get("at")), _mem["tries"].get("top:" + k, (0, None))[1]
            if (at is None or now - at >= age) and (tried is None or now - tried >= age):
                _mem["tries"]["top:" + k] = (1, now)
                return "before-close", [k]
    return None


def _clock(t: datetime) -> str:
    m = t.astimezone(clock.MELBOURNE)
    return f"{m.hour % 12 or 12}:{m:%M %p}"


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def status(st, now: datetime | None = None) -> dict:
    """For the pages and the phone, in one sentence. phase: off, waiting, reading, ready, part (something is missing)."""
    now = clock.now_et(now)
    if not cfg(st.settings)["on"]:
        return {"phase": "off", "tone": "n", "text": "Nothing is read ahead of the last hour: that is switched off in Settings.", "missing": []}
    w = window(st, now.date())
    if not w or now < w["start"] or now >= w["bell"]:
        d = now.date()
        while not w or w["start"] <= now:
            d += timedelta(days=1)
            w = window(st, d)
        return {"phase": "waiting", "tone": "n", "ready_by": w["ready"].isoformat(), "missing": [],
                "text": f"Everything is read by itself and ready by {_clock(w['ready'])} on {w['ready'].astimezone(clock.MELBOURNE):%A}, Melbourne time."}
    got = {k: _read(st, k, w) for k in (*WEB, "find", *SLOW, *QUOTES)}
    left, by = [k for k, (at, _) in got.items() if at is None], _clock(w["ready"])
    base = {"ready_by": w["ready"].isoformat(), "missing": [{"key": k, "label": NAMES[k], "why": got[k][1]} for k in left]}
    if not left:
        at = max(at for at, _ in got.values())
        gaps = [{"key": k, "label": NAMES[k], "why": g} for k in got if (g := _gap(k))]
        if gaps:
            return {**base, "gaps": gaps, "phase": "ready", "tone": "a", "text": f"Read by {_clock(at)}, Melbourne time, with gaps. " + " ".join(f"{g['label'][0].upper() + g['label'][1:]}: {g['why']}." for g in gaps)}
        return {**base, "phase": "ready", "tone": "g", "text": f"Everything was read by {_clock(at)}, Melbourne time."}
    from trading_hub.system import update
    why = [x for x in dict.fromkeys(got[k][1] for k in left) if x]
    if not update._tws_up(st) and any(k in update._TWS_KEYS for k in left):
        why = ["TWS is not connected"] + [x for x in why if x != "TWS was not connected"]
    if now < w["ready"]:
        return {**base, "phase": "reading", "tone": "a" if why and why != ["still being read"] else "n",
                "text": f"Getting everything ready for {by}: {len(got) - len(left)} of {len(got)} read." + (f" {why[0]}." if why and why != ["still being read"] else "")}
    return {**base, "phase": "part", "tone": "a", "text": f"Not ready at {by}: {_and([NAMES[k] for k in left])}." + (f" {'; '.join(why[:2])}." if why else "")}


def message(st, now: datetime | None = None) -> dict | None:
    """What his phone should be told: something isn't ready. Once a day, inside his alert hours. Read here, on the loop, and sent by `send`: the
    database may be closed under a thread that is still reading it when the hub stops."""
    from trading_hub.phone import alerts, service
    from trading_hub.system import update
    now = clock.now_et(now)
    if not cfg(st.settings)["on"] or not (w := window(st, now.date())) or not w["ready"] + TELL_AFTER <= now < w["bell"]:
        return None
    s = status(st, now)
    if s["phase"] != "part" or update._meta_store().get_meta(TOLD) == now.date().isoformat() or not service.cfg()["enabled"]:
        return None
    c = alerts.cfg()
    if not c["on"] or not alerts.in_hours(c, now):
        return None
    return {"day": now.date().isoformat(), "say": {"title": "The hub isn't ready for your last hour", "body": s["text"], "tag": "hub-prep"}}


def send(m: dict) -> bool:
    """Returns whether it went out; tried again a minute later if not."""
    from trading_hub.phone import alerts
    from trading_hub.system import update
    if not alerts.say(m["say"]):
        return False
    update._meta_store().set_meta(TOLD, m["day"])
    return True
