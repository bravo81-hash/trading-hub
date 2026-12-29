"""Alerts on the phone (N16, 24 Dec 2026): when an open trade reaches its target, its stop or its exit date, inside the hours he chose.

The rules and their state are the trade plan's own (`api/plan.get_all`), so an alert never says anything the Book doesn't. An alert that comes up
outside his hours waits, and goes out when they start only if it is still true then. Nothing is judged on old prices or on the demo book.
Needs this PC, the hub and TWS running: with any of them off there is no alert, and the phone shows how old its copy is."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import UTC, datetime, time, timedelta

from trading_hub import state
from trading_hub.core import clock, db
from trading_hub.core.tws import nap
from trading_hub.risk.model import MID_SRC

from . import push

log = logging.getLogger(__name__)
db.migration("phone:3", """
CREATE TABLE IF NOT EXISTS phone_push (id TEXT PRIMARY KEY, body TEXT NOT NULL, added TEXT NOT NULL, last_ok TEXT, last_error TEXT);
CREATE TABLE IF NOT EXISTS phone_alert_cfg (id INTEGER PRIMARY KEY CHECK (id = 1), body TEXT NOT NULL, changed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS phone_alerts (
  trade TEXT NOT NULL, rule TEXT NOT NULL, day TEXT NOT NULL, grp TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL,
  at TEXT NOT NULL, sent TEXT, cleared TEXT, PRIMARY KEY (trade, rule, day))
""")

DEFAULT = {"on": False, "from": "06:00", "to": "22:00", "target": True, "stop": True, "date": True, "own": True, "dip": True}
GROUP = {"target": "target", "stop": "stop", "close": "stop", "market": "stop", "chart": "stop", "decide": "stop",
         "time": "date", "roll": "date", "event": "date", "pace": "date"}
SAY = {"target": "take profit", "stop": "stop reached", "close": "exit line reached", "market": "exit, the market changed", "chart": "exit line reached", "decide": "decide now",
       "time": "time is up", "roll": "roll the short option", "event": "event coming", "pace": "too slow, close it"}
FIRST = {"stop": 0, "date": 1, "target": 2}
MAX_AGE, NEAR_CLOSE = timedelta(minutes=15), timedelta(minutes=20)      # prices are read every 5 minutes in the session
AHEAD = timedelta(minutes=5)
LINES = 4                       # trades named in one message
KEEP_DAYS = 60
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
status: dict = {"last_check": None, "why": None, "last_sent": None, "last_error": None}
_SEEN: dict = {"stamp": None}


def _db():
    from .service import _db as ready
    return ready()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ------------------------------------------------------------------ what he chose
def cfg() -> dict:
    st = _db()
    with st.lock:
        row = st.con.execute("SELECT body, changed FROM phone_alert_cfg WHERE id=1").fetchone()
    return {**DEFAULT, **(json.loads(row[0]) if row else {}), "changed": row[1] if row else None}


def save(new: dict, changed: str | None = None) -> dict:
    """His switches and hours. Raises ValueError for a time that isn't one."""
    out = {k: cfg()[k] for k in DEFAULT}
    for k in ("on", "target", "stop", "date", "own", "dip"):
        if k in new:
            out[k] = bool(new[k])
    for k in ("from", "to"):
        if k in new:
            if not HHMM.match(str(new[k])):
                raise ValueError("a time looks like 06:30")
            out[k] = str(new[k])
    st = _db()
    with st.lock:
        st.con.execute("INSERT INTO phone_alert_cfg(id, body, changed) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body, changed=excluded.changed", (json.dumps(out), changed or _now()))
        st.con.commit()
    _SEEN["stamp"] = None           # judged again at once, with the new switches
    return cfg()


def in_hours(c: dict, now: datetime) -> bool:
    """Melbourne time. A window over midnight works too; the same time twice means all day."""
    a, b, t = time.fromisoformat(c["from"]), time.fromisoformat(c["to"]), now.astimezone(clock.MELBOURNE).time()
    return a == b or (a <= t < b if a < b else t >= a or t < b)


def _id(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()[:16]


def phones() -> list[dict]:
    st = _db()
    with st.lock:
        rows = st.con.execute("SELECT id, body, added, last_ok, last_error FROM phone_push ORDER BY added").fetchall()
    return [{"id": r[0], "sub": json.loads(r[1]), "added": r[2], "last_ok": r[3], "last_error": r[4]} for r in rows]


def forget(pid: str | None = None) -> None:
    """One phone's address, or with None every one (the pairing was renewed: a lost phone must go quiet)."""
    st = _db()
    with st.lock:
        st.con.execute("DELETE FROM phone_push WHERE ? IS NULL OR id=?", (pid, pid))
        st.con.commit()


def take(note: dict) -> bool:
    """A phone's own alert settings, sent like a note: {cfg, sub}. It can switch alerts and nothing else. False: not readable, thrown away."""
    try:
        got = json.loads(str(note.get("text") or ""))
        sub = push.clean(got["sub"]) if got.get("sub") else None
        made = datetime.fromisoformat(str(note.get("created")).replace("Z", "+00:00"))
        if made.tzinfo is None:
            return False
        made = min(made.astimezone(UTC), datetime.now(UTC)).isoformat(timespec="seconds")
        last = cfg()["changed"]
        if isinstance(got.get("cfg"), dict) and (last is None or made >= last):     # an older note never undoes a newer choice
            save(got["cfg"], made)
    except (ValueError, TypeError, KeyError, AttributeError):
        log.warning("phone alerts: a message from the phone can't be read")
        return False
    if sub:
        new = _id(sub["endpoint"]) not in {p["id"] for p in phones()}
        st = _db()
        with st.lock:
            st.con.execute("INSERT INTO phone_push(id, body, added) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body, last_error=NULL", (_id(sub["endpoint"]), json.dumps(sub), _now()))
            st.con.commit()
        c = cfg()
        if new and c["on"]:
            say({"title": "Alerts are on", "body": f"You'll hear from the hub between {c['from']} and {c['to']}, Melbourne time.", "tag": "hub-on"})
    return True


# ------------------------------------------------------------------ what is worth one
MONEY = ("target", "stop", "decide", "pace")      # and any rule judged on option prices (`basis`), as a roll by time value is


def unsure(trades: list[dict], book: list[dict]) -> list[dict]:
    """The rows with their profit and loss lines taken as unknown where a leg's price isn't a live one: a late or worked-out price fires
    nothing, and clears nothing."""
    late = {str(t.get("id")) for t in book for x in t.get("legs") or []
            if ((x.get("mark") or {}).get("quote") or "live") != "live" or (x.get("mark") or {}).get("src") not in (None, MID_SRC)}
    return [t if str(t["id"]) not in late or not t.get("plan") else {**t, "plan": {**t["plan"], "rules": [
        {**r, "state": "missing"} if r.get("kind") in MONEY or r.get("basis") == "marks" else r for r in t["plan"].get("rules") or []]}} for t in trades]


def reached(trades: list[dict], c: dict) -> dict[tuple[str, str], dict]:
    """{(trade, rule): alert} for every rule that is reached now and that he wants to hear about."""
    out = {}
    for t in trades:
        for r in (t.get("plan") or {}).get("rules") or []:
            g = GROUP.get(r.get("kind"))
            if r.get("state") == "fired" and g and c[g]:
                pnl = t.get("pnl")
                money = None if pnl is None else f"{'+' if pnl >= 0 else '−'}${abs(pnl):,.0f} now"
                why = str(r.get("now") or r.get("title") or "")
                out[str(t["id"]), str(r["id"])] = {"trade": str(t["id"]), "rule": str(r["id"]), "grp": g, "title": f"{t.get('name') or t['id']}: {SAY[r['kind']]}",
                                                   "text": ". ".join(x for x in (None if money and money in why else money, why) if x)}
    return out


def note_down(trades: list[dict], c: dict, today: str) -> None:
    """Write down what is newly reached. A rule is told once; it is news again only on a later day, after it had stopped being true."""
    now, live = _now(), reached(trades, c)
    known = {(str(t["id"]), str(r["id"])) for t in trades for r in (t.get("plan") or {}).get("rules") or [] if r.get("state") != "missing"}
    ids = {str(t["id"]) for t in trades}
    st = _db()
    with st.lock:
        for trade, rule in st.con.execute("SELECT trade, rule FROM phone_alerts WHERE cleared IS NULL AND grp NOT IN ('own','dip')").fetchall():
            # a price that is missing for a while clears nothing; a trade that is closed or a rule that went away does
            if (trade, rule) not in live and ((trade, rule) in known or trade not in ids):
                st.con.execute("UPDATE phone_alerts SET cleared=? WHERE trade=? AND rule=? AND cleared IS NULL", (now, trade, rule))
        held = {(r[0], r[1]) for r in st.con.execute("SELECT trade, rule FROM phone_alerts WHERE cleared IS NULL OR (day=? AND sent IS NOT NULL)", (today,))}
        for k, a in live.items():
            if k not in held:
                st.con.execute("INSERT OR REPLACE INTO phone_alerts(trade, rule, day, grp, title, text, at) VALUES(?,?,?,?,?,?,?)", (*k, today, a["grp"], a["title"], a["text"], now))
            else:                   # still waiting for his hours: the figures of now, not of the night
                st.con.execute("UPDATE phone_alerts SET text=? WHERE trade=? AND rule=? AND cleared IS NULL AND sent IS NULL", (a["text"], *k))
        st.con.execute("DELETE FROM phone_alerts WHERE at < ?", ((datetime.now(UTC) - timedelta(days=KEEP_DAYS)).isoformat(),))
        st.con.commit()


def waiting() -> list[dict]:
    st = _db()
    with st.lock:
        rows = st.con.execute("SELECT trade, rule, day, grp, title, text FROM phone_alerts WHERE sent IS NULL AND cleared IS NULL AND grp NOT IN ('own','dip')").fetchall()
    return sorted((dict(zip(("trade", "rule", "day", "grp", "title", "text"), r)) for r in rows), key=lambda a: (FIRST[a["grp"]], a["title"]))


def recent(n: int = 20) -> list[dict]:
    st = _db()
    with st.lock:
        rows = st.con.execute("SELECT trade, grp, title, text, at, sent, cleared FROM phone_alerts ORDER BY at DESC, title LIMIT ?", (n,)).fetchall()
    return [dict(zip(("trade", "grp", "title", "text", "at", "sent", "cleared"), r)) for r in rows]


def message(xs: list[dict]) -> dict:
    """One message for everything that came up together, the stops first."""
    if len(xs) == 1:
        a = xs[0]
        return {"title": a["title"], "body": a["text"], "tag": f"hub-{a['trade']}-{a['rule']}", "trade": a["trade"]}
    n = len({a["trade"] for a in xs})
    more = len(xs) - LINES
    return {"title": f"{n} trades need you" if n > 1 else xs[0]["title"].split(":")[0], "tag": "hub-many",
            "body": "\n".join([a["title"] if n > 1 else f"{a['title'].split(': ', 1)[-1]}. {a['text']}" for a in xs[:LINES]] + ([f"and {more} more"] if more > 0 else [])),
            **({} if n > 1 else {"trade": xs[0]["trade"]})}


# ------------------------------------------------------------------ sending
def say(msg: dict) -> int:
    """To every phone that asked. Returns how many took it."""
    from trading_hub.system.scrub import scrubber

    from .service import cfg as phone_cfg
    st, ok = _db(), 0
    msg = scrubber(st.settings)(msg)            # as in the phone copy: account numbers never leave the PC, sealed or not
    for p in phones():
        err = None
        try:
            push.send(p["sub"], msg, phone_cfg()["app_url"])
            ok += 1
        except push.Gone:
            forget(p["id"])
            err = "a phone took its permission back"
        except Exception as e:  # noqa: BLE001 - one phone that can't be reached must not stop the other
            err = f"{type(e).__name__}: {e}"[:200] if not isinstance(e, RuntimeError) else str(e)[:200]
            log.warning("phone alerts: not sent: %s", err)
        with st.lock:
            st.con.execute("UPDATE phone_push SET last_ok=COALESCE(?, last_ok), last_error=? WHERE id=?", (None if err else _now(), err, p["id"]))
            st.con.commit()
        status["last_error"] = err
    if ok:
        status["last_sent"] = _now()
    return ok


# ------------------------------------------------------------------ his own conditions (own_alerts/service.py judges them)
OWN_WAITS = timedelta(hours=24)


def own_drop(aid: int) -> None:
    """He put the alert away, changed it or deleted it: what still waits to be sent about it goes too."""
    st = _db()
    with st.lock:
        st.con.execute("DELETE FROM phone_alerts WHERE grp='own' AND sent IS NULL AND rule IN (?,?)", (f"own:{aid}", f"own:{aid}:any"))
        st.con.commit()


def own_note(a: dict, now: datetime | None = None) -> None:
    """One of his own alerts came true: write it down to be sent. With alerts off or no phone there is nothing to send, now or later."""
    c = cfg()
    if not (c["on"] and c["own"] and phones()):
        return
    st, rule = _db(), f"own:{a['id']}{':any' if a['any_time'] else ''}"
    own_drop(a["id"])           # the same alert, true again: one message, the newest
    with st.lock:
        st.con.execute("INSERT OR REPLACE INTO phone_alerts(trade, rule, day, grp, title, text, at) VALUES(?,?,?,'own',?,?,?)",
                       (a["trade"] or rule, rule, clock.us_date(clock.now_et(now)).isoformat(), a["title"], a["text"],
                        clock.now_et(now).astimezone(UTC).isoformat(timespec="seconds")))
        st.con.commit()


def own_send(now: datetime | None = None) -> int:
    """Send his own alerts that wait: at once inside his hours or when he said any time, else when his hours start. What was true then is news
    then too, so unlike a plan's rule it is not dropped when it stops being true."""
    c, now, st = cfg(), clock.now_et(now), _db()
    if not (c["on"] and c["own"] and phones()):
        return 0
    with st.lock:
        rows = st.con.execute("SELECT trade, rule, day, title, text, at FROM phone_alerts WHERE sent IS NULL AND cleared IS NULL AND grp='own' ORDER BY at").fetchall()
    xs = [dict(zip(("trade", "rule", "day", "title", "text", "at"), r)) for r in rows]
    xs = [a for a in xs if (a["rule"].endswith(":any") or in_hours(c, now)) and now - datetime.fromisoformat(a["at"]) < OWN_WAITS]
    if not xs:
        return 0
    m = message(xs) if len(xs) == 1 else {"title": f"{len(xs)} of your own alerts came true", "body": "\n".join([a["title"] for a in xs[:LINES]] + ([f"and {len(xs) - LINES} more"] if len(xs) > LINES else [])), "tag": "hub-own"}
    if str(m.get("trade") or "").startswith("own:"):      # a ticker he holds nothing in: there is no trade to open
        m.pop("trade")
    if not say(m):
        return 0
    with st.lock:
        st.con.executemany("UPDATE phone_alerts SET sent=? WHERE trade=? AND rule=? AND day=?", [(_now(), a["trade"], a["rule"], a["day"]) for a in xs])
        st.con.commit()
    return len(xs)


# ------------------------------------------------------------------ index dips (stocks/dips.py): once a day, after the US close
DIP_RETRY = timedelta(minutes=15)       # then twice as long each time, up to DIP_SLOW
DIP_SLOW = timedelta(hours=4)
DIP_SAY = {"buy": "buy at the next open", "add": "buy the second half at the next open", "sell": "sell at the next open"}
_DIP: dict = {"day": None, "asked": None, "for": None, "tries": 0}


def dip_note(view: dict, now: datetime) -> bool:
    """Write down what the last finished day asks for: one line per ETF and day. One not sent yet follows the newest answer
    (another count, another action, or nothing to do); one already sent stays, and nothing contradicts it. True once every
    ETF had an answer, so the day needs no second look."""
    rows, st = view.get("rows") or [], _db()
    for r in rows:
        act = r.get("action")
        if r.get("status") != "ok" and r.get("ticker"):         # it can't be judged any more: a buy not sent yet is held back until it can. A reminder to sell stays
            with st.lock:
                st.con.execute("DELETE FROM phone_alerts WHERE trade=? AND rule IN ('dip:buy', 'dip:add') AND sent IS NULL AND cleared IS NULL", (f"dip:{r['ticker']}",))
                st.con.commit()
        if r.get("status") != "ok" or r.get("passed"):
            continue
        trade, day = f"dip:{r['ticker']}", r["as_of"]
        with st.lock:
            if st.con.execute("SELECT 1 FROM phone_alerts WHERE trade=? AND day=? AND sent IS NOT NULL", (trade, day)).fetchone():
                continue
            st.con.execute("DELETE FROM phone_alerts WHERE trade=? AND day=? AND sent IS NULL", (trade, day))
            if act in DIP_SAY:
                when = str((r.get("due") or {}).get("mel") or "").removesuffix(" MEL")
                n = " · ".join(f"{a['name']} {a['n']}" for a in r.get("accounts") or [] if a.get("n"))
                text = f"Market order before {when}, Melbourne time." + (f" Shares: {n}." if n else "") + (" Only if you hold it from the dip." if act == "sell" else "")
                st.con.execute("INSERT INTO phone_alerts(trade, rule, day, grp, title, text, at) VALUES(?,?,?,'dip',?,?,?)",
                               (trade, f"dip:{act}", day, f"{r['ticker']}: {DIP_SAY[act]}", text, now.astimezone(UTC).isoformat(timespec="seconds")))
            st.con.commit()
    return bool(rows) and all(r.get("status") == "ok" for r in rows)


def dip_send(now: datetime) -> int:
    """Send them in his hours, and never after the open they are for."""
    from trading_hub.core import calendar as nyse
    c, st = cfg(), _db()
    if not (c["on"] and c["dip"] and phones()):
        return 0
    with st.lock:
        rows = st.con.execute("SELECT trade, rule, day, title, text FROM phone_alerts WHERE sent IS NULL AND cleared IS NULL AND grp='dip' ORDER BY title").fetchall()
    xs = [dict(zip(("trade", "rule", "day", "title", "text"), r)) for r in rows]
    gone = [a for a in xs if now >= nyse.session_open(nyse.next_trading_day(datetime.fromisoformat(a["day"]).date()))]
    xs = [a for a in xs if a not in gone]
    sent = 0
    if xs and in_hours(c, now):
        m = message(xs) if len(xs) == 1 else {"title": f"{len(xs)} index dip orders", "body": "\n".join([a["title"] for a in xs] + [xs[0]["text"].split(".")[0] + "."]), "tag": "hub-dip"}
        m.pop("trade", None)            # the dips are not a trade in the Book
        sent = len(xs) if say(m) else 0
    with st.lock:
        for col, some in (("cleared", gone), ("sent", xs if sent else [])):
            st.con.executemany(f"UPDATE phone_alerts SET {col}=? WHERE trade=? AND rule=? AND day=?", [(_now(), a["trade"], a["rule"], a["day"]) for a in some])
        st.con.commit()
    return sent


async def dip_round(now: datetime | None = None) -> int:
    from trading_hub.api import stocks
    from trading_hub.core import calendar as nyse
    from trading_hub.core.bars import SETTLE
    now, c = clock.now_et(now), cfg()
    if not (c["on"] and c["dip"] and await asyncio.to_thread(phones)):
        return 0
    day = nyse.last_completed_session(now)
    if _DIP["for"] != day:
        _DIP.update({"for": day, "tries": 0, "asked": None})
    wait = min(DIP_RETRY * 2 ** max(0, min(_DIP["tries"], 5) - 1), DIP_SLOW)
    settled = now >= nyse.session_close(day) + timedelta(seconds=SETTLE)
    if settled and now < nyse.session_open(nyse.next_trading_day(day)) and _DIP["day"] != day and (_DIP["asked"] is None or now - _DIP["asked"] >= wait):
        _DIP.update(asked=now, tries=_DIP["tries"] + 1)
        view = (await stocks.get_bounce(live=True)).get("dips") or {}
        if await asyncio.to_thread(dip_note, view, now):
            _DIP["day"] = day
    return await asyncio.to_thread(dip_send, now)


def _why_not(c: dict, data: dict | None, now: datetime) -> str | None:
    if not c["on"]:
        return "switched off"
    if not phones():
        return "no phone has asked for them yet"
    if not data:
        return "no option prices yet"
    if data.get("demo"):
        return "the hub is showing its demo book"
    if data.get("as_of") and clock.now_et(datetime.fromisoformat(data["as_of"])) > now + AHEAD:
        return "the last prices carry a time that hasn't come yet: check this PC's clock"
    old = clock.reading_old(data.get("as_of"), MAX_AGE, now, NEAR_CLOSE)
    return f"the last prices are too old to judge on: the reading {old}" if old else None


def check(now: datetime | None = None) -> dict:
    """One round: judge the newest prices once, then send what waits if it is his time of day."""
    from trading_hub.api import manage as MG  # noqa: N812
    from trading_hub.api import plan as PL  # noqa: N812
    now, st = clock.now_et(now), state.get()
    c, data = cfg(), MG._data(st)
    status.update(last_check=_now(), why=_why_not(c, data, now))
    if status["why"]:
        return {"sent": 0, "why": status["why"]}
    stamp = (data.get("as_of"), clock.us_date(now))
    if stamp != _SEEN["stamp"]:
        got = PL.get_all()
        trades = unsure(got.get("trades") or [], data.get("trades") or [])
        note_down(trades, c, clock.us_date(now).isoformat())
        _SEEN.update(stamp=stamp, true=set(reached(trades, c)))
    held = [a for a in waiting() if c[a["grp"]]]
    xs = [a for a in held if (a["trade"], a["rule"]) in _SEEN["true"]]        # one from the night that no live price confirms now is not sent
    if not xs:
        if held:
            status["why"] = f"{len(held)} waiting for a live price"
        return {"sent": 0, "why": status["why"]}
    if not in_hours(c, now):
        status["why"] = f"{len(xs)} waiting for {c['from']}"
        return {"sent": 0, "why": status["why"]}
    if not say(message(xs)):
        return {"sent": 0, "why": status["last_error"]}
    db_ = _db()
    with db_.lock:
        db_.con.executemany("UPDATE phone_alerts SET sent=? WHERE trade=? AND rule=? AND day=?", [(_now(), a["trade"], a["rule"], a["day"]) for a in xs])
        db_.con.commit()
    return {"sent": len(xs), "why": None}


def view() -> dict:
    """For System > Phone and for the phone's own page. The phones' addresses stay here."""
    return {"cfg": cfg(), "phones": [{k: p[k] for k in ("id", "added", "last_ok", "last_error")} for p in phones()], "recent": recent(), "status": dict(status)}


async def loop() -> None:
    from .service import cfg as phone_cfg
    await asyncio.sleep(120)
    wait = 60
    while True:
        try:
            if phone_cfg()["enabled"]:
                try:
                    await dip_round()
                except Exception:  # noqa: BLE001 - a dip that can't be read must not hold up the stops
                    log.exception("phone alerts: index dips not read")
                r = await asyncio.to_thread(check)
                wait = min(wait * 2, 900) if r["why"] and r["why"] == status["last_error"] else 60        # a push service that is down is asked less and less often
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the loop must keep going
            log.exception("phone alerts: round failed")
        await nap(wait)
