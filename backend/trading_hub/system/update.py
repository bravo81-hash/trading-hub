"""N3 / A14: "Update all" and the background timer. Ported from OD desk/updater.py.

One step at a time, TWS steps first, so the hub never pulls two big requests at once. TWS steps are skipped (and say so)
while TWS is not connected. The TWS cycles in positions/risk/P&L still run on their own short timers in market hours;
this adds the web sources (market data, heads-up, Flex) on the `scheduler.open_min` / `closed_min` clock and one
"Check now" button for everything. Each step's failure is recorded and shown: nothing is hidden (BUG-12).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

from trading_hub import state
from trading_hub.core import clock
from trading_hub.market import store as _market_store  # noqa: F401  registers market_meta, where the last run is kept

from . import prep

log = logging.getLogger(__name__)
META = "system:update_last"

STEPS = [  # key, label, what it feeds, needs TWS
    ("positions", "Positions and reconciliation", "TWS · Positions, Desk", True),
    ("risk", "Risk marks and Greeks", "TWS · Risk, Desk", True),
    ("pnl", "Today's P&L and NAV", "TWS · Risk → P&L", True),
    ("market", "Market data, breadth, CBOE, calendar", "Web · Market, Index, Desk", False),
    ("heads", "Heads-up: events, futures, leaders", "Web · Desk → Heads-up", False),
    ("flex", "IBKR statements (Flex)", "IBKR Flex · P&L history, deposits", False),
    ("index_chain", "Index chain (SPX, RUT, VIX)", "TWS · Index A14, F49, board", True),
    ("held_chains", "Held stocks' option chains", "TWS · Book → Stocks held, Chains chip", True),  # ~4 min, 14 names; 9 Dec: before FLY (10+ min)
    ("fly_chains", "FLY chains (fly, put BWB, calendars)", "TWS · Index FLY cards, What fits today", True),
    ("macro", "Macro bars", "Web · Ideas → Market → Macro ETFs", False),
    ("leaders", "Leaders (strongest stocks)", "Web · Ideas → Stocks → Leaders", False),   # a minute, once a week or after a month-end
    ("expected", "Expected moves (ATM straddles)", "TWS · Ideas → Market → Expected moves", True),  # a few minutes
    ("find", "Stocks: Find ideas (scan + structures)", "TWS · Ideas → Stocks → Ideas", True),   # last: ~18 min
]

# 8 Dec 2026: "Refresh all" scopes. Quick = what changes during a session (about a minute or two); Everything adds the
# slow builds (expected moves ~4 min, Find ideas ~18 min). Per-tab Refresh buttons pass their own steps.
SCOPES = {
    "quick": ["positions", "risk", "pnl", "market", "heads", "flex", "index_chain", "held_chains", "fly_chains"],
    "all": [k for k, *_ in STEPS],
    "legacy": ["positions", "risk", "pnl", "market", "heads", "flex", "expected"],   # the old "Update all"
    # 11 Dec 2026 (freshness audit): what the hub refreshes by itself on start, on first TWS connect and after the close.
    # Find ideas joins it only when the ideas' last bar is behind the last finished session (full_keys).
    "startup": ["positions", "risk", "pnl", "market", "heads", "flex", "index_chain", "held_chains", "fly_chains", "macro", "leaders"],
}
STEP_META = "system:step_last:"   # + step key: {"at", "state", "detail", "secs"} of that step's last run (Data sources)
CLOSE_RUN_MIN = 5                 # the after-the-close refresh: this many minutes after the bell (16:05 ET; 13:05 early)
BOOT_WAIT_S = 90                  # on start, wait this long for TWS before refreshing without it
TAB_STEPS = {  # each tab's own Refresh button: only what feeds it
    "positions": ["positions"],
    "risk": ["risk", "pnl", "flex"],
    "market": ["market", "heads"],
    "index": ["index_chain", "fly_chains"],
    "stocks": ["find"],
    "held": ["positions", "held_chains"],
    "macro": ["macro"],
}


def steps_for(scope: str | None = None, steps: list[str] | None = None) -> list[str]:
    """The step keys to run, in STEPS order. Unknown names raise ValueError (the route answers 422)."""
    known = [k for k, *_ in STEPS]
    if steps:
        bad = [k for k in steps if k not in known]
        if bad:
            raise ValueError(f"unknown step(s): {', '.join(bad)}")
        return [k for k in known if k in steps]
    if scope and scope in TAB_STEPS:
        return [k for k in known if k in TAB_STEPS[scope]]
    if scope not in (None, *SCOPES):
        raise ValueError(f"unknown scope {scope!r}: use quick, all, or a tab ({', '.join(TAB_STEPS)})")
    return SCOPES[scope or "legacy"]

_TWS_KEYS = {k for k, *_, t in STEPS if t}
_lock = asyncio.Lock()
status: dict = {"running": False, "source": None, "scope": None, "step": None, "started": None, "finished": None,
                "steps": []}


def cfg(settings: dict) -> dict:
    c = settings.get("scheduler") or {}
    return {"enabled": bool(c.get("enabled", True)), "open_min": int(c.get("open_min", 15)),
            "closed_min": int(c.get("closed_min", 60))}


def legacy_auto(settings: dict | None) -> bool:
    """18 Dec 2026 (three workspaces): the automatic refreshes on start, on the first TWS connect, after the close and
    on the timer (and the Index chain auto-loop) are OFF unless settings say workspaces.legacy_auto_refresh: true.
    They queued TWS chain steps for minutes while Bhavik waited in his last-hour window. Manual Refresh buttons and
    POST /api/system/update are unchanged. Only the scheduler loop reads this; auto_plan() itself is unchanged."""
    return bool(((settings or {}).get("workspaces") or {}).get("legacy_auto_refresh", False))


def _tws_up(st) -> bool:
    return bool(st.tws and st.tws.status.connected and st.tws.ib is not None)


def _market_gaps(r: dict, bad: list[str]) -> str:
    """Which names have no new bars, by name; a source that failed as a whole, by its own."""
    names = list(dict.fromkeys(t for k in bad for t in r[k].get("missing") or []))
    whole = [k for k in bad if not r[k].get("missing")]
    say = [f"no new bars for {', '.join(names[:8])}" + (f" and {len(names) - 8} more" if len(names) > 8 else "")] if names else []
    return "; ".join(say + ([f"not refreshed: {', '.join(whole)}"] if whole else []))


async def _run_step(key: str) -> dict:
    """One step. Returns {detail} or raises; HTTPException carries the plain reason."""
    from trading_hub.api import desk, market, pnl, positions, risk
    from trading_hub.desk import heads
    from trading_hub.market import service as msvc
    if key == "positions":
        r = await positions.check_now()
        return {"detail": "" if r.get("one") else (r.get("one_error") or "no ONE report")}
    if key == "risk":
        await risk.check_now()
        return {}
    if key == "pnl":
        await pnl.check_now()
        return {}
    if key == "expected":
        r = await market.post_expected()
        bad = sorted(k for k, v in (r.get("symbols") or {}).items() if v.get("error"))
        return {"partial": f"no expected move for {', '.join(bad)}"} if bad else {}
    if key == "market":
        st = state.get()
        r = await asyncio.to_thread(msvc.refresh_all, market.store(), st.fresh, breadth=True)
        bad = sorted(k for k, v in (r or {}).items() if isinstance(v, dict) and v.get("error"))
        good = [k for k, v in (r or {}).items() if isinstance(v, dict) and not v.get("error")]
        if bad:
            return {"failed" if not good else "partial": _market_gaps(r, bad)}
        return {}
    if key == "heads":
        r = await asyncio.to_thread(heads.refresh, desk.store(), None, True)
        return {"partial": f"not refreshed: {', '.join(r['failed'])}"} if r.get("failed") else {}
    if key == "index_chain":
        from trading_hub.api import index
        if why := index.kept_index():
            return {"skipped": why}
        r = await index.refresh_index_chain()
        return {"partial": "; ".join(r["missing"])} if r.get("missing") else {"detail": f"{len(r.get('symbols') or {})} symbols"}
    if key == "fly_chains":
        from trading_hub.api import index
        from trading_hub.index import board
        bad, strats = [], board.fly_strategies(state.get().settings)   # not the paused calendars' chains
        whys = [index.kept_fly(s) for s in strats]
        if strats and all(whys):
            return {"skipped": whys[0]}
        for strat in strats:   # one after another on the read-only connection
            try:
                await index.refresh_fly_chain(strat)
            except HTTPException as e:
                bad.append(f"{strat}: {e.detail}"[:80])
        if len(bad) == len(strats):
            raise RuntimeError("; ".join(bad))
        return {"partial": "; ".join(bad)} if bad else {}
    if key == "macro":
        from trading_hub.api import stocks
        r = await stocks.post_macro_refresh()
        if r.get("status") != "ok":
            raise RuntimeError("no macro bars: " + "; ".join(f"{k}: {v}" for k, v in list((r.get("failed") or {}).items())[:3]))
        return {"partial": f"{len(r['failed'])} name(s) failed"} if r.get("failed") else {"detail": f"{r.get('got')} names"}
    if key == "leaders":
        from trading_hub.api import stocks
        r = await stocks.post_leaders_refresh(only_if_due=True)
        return {"skipped": r["skipped"]} if r.get("skipped") else {"detail": f"{r['got']} of {r['asked']} stocks ranked"}
    if key == "held_chains":
        from trading_hub.api import stocks
        r = await stocks.refresh_held_chains(_acct())
        if r.get("skipped"):
            return {"skipped": r["skipped"]}
        if not r.get("n"):
            raise RuntimeError("no held chain read: " + ("; ".join(r.get("errors") or [])[:160] or "no reason given"))
        return ({"partial": f"{r['n']} of {r['of']} names; " + "; ".join(r["errors"])[:140]} if r.get("errors")
                else {"detail": f"{r['n']} names"})
    if key == "find":
        # 8 Dec 2026: Find ideas (~18 min) starts and the update moves on. It used to hold "Refresh all" busy for the
        # whole run; Ideas shows the run's own progress, and a failure turns the Ideas page and the Chains chip red.
        from trading_hub.api import stocks
        await stocks.post_find(stocks.FindIn(account=_acct()))
        j = stocks.job_view()
        mins = round((j.get("typical_s") or 1050) / 60)
        return {"detail": f"started on the hub, about {mins} min; Ideas → Stocks → Ideas shows its progress"}
    if key == "flex":
        from trading_hub.core import calendar as nyse
        from trading_hub.pnl import flex
        st, now = state.get(), datetime.now(UTC)
        why = flex.skip_reason(pnl._store(st), st.settings, now, nyse.last_completed_session(now).isoformat())
        if why:
            return {"skipped": why}
        r = await pnl.flex_now()
        if r.get("pending"):  # IBKR still building it: not a failure, the loop asks again later
            return {"skipped": r["detail"]}
        if r.get("error"):
            raise RuntimeError(r["error"])
        return {"detail": r.get("detail") or ""}
    raise KeyError(key)


def _acct() -> str:
    return "SMSF" if str(status.get("account") or st_account(state.get())).upper().startswith("SMSF") else "MGN"


def st_account(st) -> str:
    return str(((st.settings.get("app") or {}).get("default_account")) or "MGN")


def enqueue(keys: list[str]) -> list[str]:
    """9 Dec 2026: a refresh asked for while an update runs joins it instead of being dropped. Steps still waiting in
    the running update move to the front of its queue; steps not in it are added and run before it finishes.
    Returns the keys queued (steps already running or done are left alone)."""
    if not status["running"]:
        return []
    queued = []
    have = {s["key"]: s for s in status["steps"]}
    for k, lab, f, t in STEPS:
        if k not in keys:
            continue
        s = have.get(k)
        if s is None:
            status["steps"].append({"key": k, "label": lab, "feeds": f, "tws": t, "state": "waiting", "asked": True})
            queued.append(k)
        elif s["state"] == "waiting":
            s["asked"] = True
            queued.append(k)
    return queued


async def run(source: str = "manual", only: list[str] | None = None, runner=None, scope: str | None = None,
              account: str | None = None) -> bool:
    """Run the chosen steps. TWS steps go one at a time (one read-only connection); web steps run alongside them,
    in parallel with each other. False when an update is already running."""
    if _lock.locked():
        return False
    runner = runner or _run_step
    keys = only if only else steps_for(scope)
    async with _lock:
        st = state.get()
        now = datetime.now(UTC)
        status.update(account=account, running=True, source=source, scope=scope or ("custom" if only else "legacy"),
                      started=now.isoformat(timespec="seconds"), finished=None,
                      steps=[{"key": k, "label": lab, "feeds": f, "tws": t, "state": "waiting"}
                             for k, lab, f, t in STEPS if k in keys])
        tws = {k for k, *_, t in STEPS if t}

        async def one(s: dict) -> None:
            if s["key"] in tws and not _tws_up(st):
                s.update(state="skipped", detail="TWS is not connected: start TWS, then update again")
                return
            s["state"] = "running"
            status["step"] = s["key"]
            t0 = time.monotonic()
            s["t0"] = t0   # 11 Dec: Data sources progress bars (elapsed against the step's last run time)
            try:
                prev = json.loads(_meta_store().get_meta(STEP_META + s["key"]) or "null") or {}
                s["typical"] = float(prev.get("secs") or 0) or None
            except Exception:  # noqa: BLE001
                s["typical"] = None
            try:
                r = await runner(s["key"]) or {}
                st_ = next((k for k in ("failed", "partial", "skipped") if r.get(k)), "done")
                s.update(state=st_, detail=r.get(st_) or r.get("detail") or "")
            except HTTPException as e:
                s.update(state="failed", detail=str(e.detail)[:200])
            except Exception as e:  # noqa: BLE001 - shown on the page, step by step (BUG-12)
                log.exception("update step %s failed", s["key"])
                s.update(state="failed", detail=f"{type(e).__name__}: {e}"[:200])
            s["secs"] = round(time.monotonic() - t0, 1)
            s["at"] = datetime.now(UTC).isoformat(timespec="seconds")
            try:   # 11 Dec: each step's last run, for Settings → Data sources
                _meta_store().set_meta(STEP_META + s["key"], json.dumps({k: s.get(k) for k in ("at", "state", "detail", "secs")}))
            except Exception:  # noqa: BLE001 - bookkeeping never fails a step
                log.debug("step meta not saved", exc_info=True)
            (log.warning if s["state"] == "failed" else log.info)("update step %s: %s %s (%.0fs)", s["key"], s["state"],
                                                                   s.get("detail") or "", s["secs"])

        first_web = [s for s in status["steps"] if s["key"] not in tws]

        async def tws_chain() -> None:
            # one TWS step at a time; a step someone asked for while this runs (enqueue) goes next. Steps added by
            # enqueue that need no TWS also run here, so nothing queued is left waiting when the update ends.
            while True:
                todo = [s for s in status["steps"] if s["state"] == "waiting" and (s["key"] in tws or s not in first_web)]
                if not todo:
                    return
                await one(next((s for s in todo if s.get("asked")), todo[0]))

        try:
            await asyncio.gather(tws_chain(), *(one(s) for s in first_web))
            # 10 Dec: a step queued after the TWS chain had emptied (web steps still running) would be dropped
            await tws_chain()
        finally:
            status.update(running=False, step=None, finished=datetime.now(UTC).isoformat(timespec="seconds"))
            status.pop("sub", None)
            _meta_store().set_meta(META, json.dumps({k: status[k] for k in ("finished", "source", "scope", "steps")}))
    return True


def _meta_store():
    from trading_hub.api.market import store
    return store()


def _last(st) -> dict | None:
    raw = _meta_store().get_meta(META)
    return json.loads(raw) if raw else None


def next_auto(st, now: datetime | None = None) -> datetime | None:
    """When the next automatic update is due; any finished update (clicked or automatic) resets the clock."""
    c = cfg(st.settings)
    if not c["enabled"]:
        return None
    now = now or datetime.now(UTC)
    every = timedelta(minutes=c["open_min"] if clock.session_phase(now) in ("open", "last_hour") else c["closed_min"])
    last = _last(st) or {}
    fin = status["finished"] or last.get("finished")
    steps = status["steps"] or last.get("steps") or []
    if fin and _tws_up(st) and any(s.get("key") in _TWS_KEYS and s.get("state") == "skipped" and "TWS is not connected" in str(s.get("detail") or "") for s in steps):
        return now  # the last update ran before TWS was up: update as soon as it connects, not an hour later
    if _tws_up(st) and not status["finished"] and (st.extras.get("risk") or {"_kept": True}).get("_kept"):
        return now  # the hub just started (the last run is from before the restart): nothing read yet, only what was kept
    return datetime.fromisoformat(fin) + every if fin else now


def ideas_behind(st, now: datetime | None = None) -> bool:
    """True when Ideas → Stocks → Ideas is missing or its newest candle is behind the last finished session (11 Dec: on 10 Dec
    ASO's drawer showed the 9 Dec close all day: Find ideas had run once at 05:32 ET and nothing ran it again)."""
    from trading_hub.api.stocks import built_freshness
    box = st.extras.get("stocks") or {}
    if not box.get("scan"):
        return True
    f = built_freshness((box.get("structurer") or {}).get("at_iso"), bool(box.get("restored")), now,
                        last_bar=(box.get("scan") or {}).get("last_bar"))
    return bool(f["stale"])


def full_keys(st, now: datetime | None = None) -> list[str]:
    """The automatic full refresh: closes (CBOE / Yahoo), macro, market, index / held / FLY chains, plus Find ideas when
    the ideas are behind (and nothing is already building them)."""
    keys = list(SCOPES["startup"])
    try:
        from trading_hub.api import stocks
        running = bool(stocks.job_view().get("state") == "running")
    except Exception:  # noqa: BLE001
        running = False
    if not running and ideas_behind(st, now):
        keys.append("find")
    return [k for k, *_ in STEPS if k in keys]


_auto: dict = {"booted": None, "boot_done": False, "tws_full": False, "close_day": None, "find_try": None}
INTRADAY_FIRST_MIN = 15     # the first in-session Find ideas: this long after the open (today's bar has formed a little)
INTRADAY_EVERY_MIN = 120    # then again when the build is this old (settings: stocks.intraday_refresh_min)


def ideas_intraday_due(st, now: datetime | None = None) -> bool:
    """11 Dec 2026 (one verdict): in market hours Ideas → Stocks → Ideas must be built on today's forming bar. XLE showed the
    10 Dec candle all through the 11 Dec session: Find ideas only ran before the open and after the close. Due when the
    session has run INTRADAY_FIRST_MIN minutes and the ideas lack today's bar or were built INTRADAY_EVERY_MIN+ ago;
    never while a build runs, and at most once an hour if a run fails to bring today's bar."""
    from trading_hub.api.stocks import built_freshness
    now = now or datetime.now(UTC)
    t = clock.now_et(now)
    if clock.session_phase(t) not in ("open", "last_hour"):
        return False
    if (t - datetime.combine(t.date(), clock.RTH_OPEN, tzinfo=clock.ET)) < timedelta(minutes=INTRADAY_FIRST_MIN):
        return False
    last_try = _auto.get("find_try")
    if last_try and (now - last_try) < timedelta(minutes=60):
        return False
    try:
        from trading_hub.api import stocks
        if stocks.job_view().get("state") == "running":
            return False
    except Exception:  # noqa: BLE001
        return False
    box = st.extras.get("stocks") or {}
    built = (box.get("structurer") or {}).get("at_iso")
    f = built_freshness(built, bool(box.get("restored")), now, last_bar=(box.get("scan") or {}).get("last_bar"))
    if f["stale"] or not built:
        return True
    every = float((((st.settings or {}).get("stocks") or {}).get("intraday_refresh_min")) or INTRADAY_EVERY_MIN)
    try:
        return (t - datetime.fromisoformat(built)) >= timedelta(minutes=every)
    except ValueError:
        return True


def auto_plan(st, now: datetime | None = None) -> tuple[str, list[str] | None] | None:
    """11 Dec 2026: what the timer should run now, if anything. (source, step keys; None = the timer's usual set).
    - start: a full refresh as soon as TWS connects, or after BOOT_WAIT_S without it (web sources first);
    - first TWS connect after a start without TWS: the full refresh again, so the TWS steps run;
    - after the close (CLOSE_RUN_MIN past the bell) on a trading day, once: the full refresh with today's closes;
    - otherwise the usual timer (`next_auto`)."""
    now = now or datetime.now(UTC)
    if not cfg(st.settings)["enabled"]:
        return None
    t = clock.now_et(now)
    if _auto["booted"] is None:
        _auto["booted"] = now
    up = _tws_up(st)
    if not _auto["boot_done"]:
        if not up and (now - _auto["booted"]).total_seconds() < BOOT_WAIT_S:
            return None
        _auto.update(boot_done=True, tws_full=up)
        if _after_close(t):
            _auto["close_day"] = t.date()     # a start after the bell already has today's closes
        return "startup", full_keys(st, now)
    if up and not _auto["tws_full"]:
        _auto["tws_full"] = True
        return "tws-connect", full_keys(st, now)
    if _after_close(t) and _auto["close_day"] != t.date():
        _auto["close_day"] = t.date()
        return "after-close", full_keys(st, now)
    if up and ideas_intraday_due(st, now):
        _auto["find_try"] = now
        return "ideas-intraday", ["find"]
    nxt = next_auto(st, now)
    if nxt and now >= nxt:
        return "auto", None
    return None


def _after_close(t: datetime) -> bool:
    c = clock.close_time(t.date())
    if c is None:
        return False
    bell = datetime.combine(t.date(), c, tzinfo=clock.ET) + timedelta(minutes=CLOSE_RUN_MIN)
    return t >= bell


_pos: dict = {"up": False, "runs": 0, "last": None}


def positions_only_plan(st) -> tuple[str, list[str]] | None:
    """Default mode: ("startup-positions" | "tws-connect-positions", ["positions", "risk"]) on the first tick with TWS up and on
    every reconnect; None otherwise. Never plans chain, FLY, held-chain or idea steps."""
    up = _tws_up(st)
    was = _pos["up"]
    _pos["up"] = up
    if up and not was:
        src = "startup-positions" if _pos["runs"] == 0 else "tws-connect-positions"
        _pos["runs"] += 1
        return src, ["positions", "risk"]   # risk = option marks + Greeks: fills risk_inputs for the Manage views
    return None


LEADERS_RETRY_S = 6 * 3600     # a ranking that failed is tried again after this long
LEADERS_CLEAR = timedelta(minutes=30)   # no download this close to the open
_leaders_try: dict = {"at": None}


def leaders_plan(now: datetime | None = None) -> tuple[str, list[str]] | None:
    """Default mode: ("leaders-weekly", ["leaders"]) when a pick day has passed or the saved ranking is six days old (web
    only, a minute or two). Never from half an hour before the US open to the close, so it can't slow the hub down in trading.
    A failed try waits LEADERS_RETRY_S; a restart of the hub may try sooner. Any trouble here is logged and never stops the loop."""
    from trading_hub.stocks import leaders
    now = now or datetime.now(UTC)
    t = clock.now_et(now)
    try:
        if (clock.session_phase(now) in ("open", "last_hour") or clock.session_phase(now + LEADERS_CLEAR) == "open"
                or (_leaders_try["at"] and (now - _leaders_try["at"]).total_seconds() < LEADERS_RETRY_S) or not leaders.due(t)):
            return None
    except Exception:  # noqa: BLE001 - a bad file must not hold up the updates that matter
        log.exception("leaders: can't tell whether a ranking is due")
        return None
    _leaders_try["at"] = now
    return "leaders-weekly", ["leaders"]


async def loop() -> None:
    """Checks every 15 s (the first minutes) then once a minute whether an automatic update is due (auto_plan)."""
    while True:
        try:
            st = state.get()
            if legacy_auto(st.settings):
                plan = auto_plan(st) if not _lock.locked() else None
            else:
                # Option A (18 Dec 2026): slow chain steps stay off, but the fast read-only positions cycle runs once
                # on startup and again each time TWS (re)connects, so positions, risk and clash checks are live.
                # N22 (31 Dec 2026): and once a session everything is read before the last hour, so he never waits for it there.
                plan = (positions_only_plan(st) or prep.plan(st) or leaders_plan()) if not _lock.locked() else None
            if plan:
                src, keys = plan
                if keys is None:
                    await run(src)
                else:
                    await run(src, only=keys, scope=src)
            if message := prep.message(st):
                await asyncio.to_thread(prep.send, message)
        except Exception:  # noqa: BLE001 - logged; the next minute tries again
            log.exception("scheduler tick failed")
        await asyncio.sleep(15 if not _auto["boot_done"] else 60)


def auto_words(st) -> dict:
    """What updates without being asked, in plain words. The full timer is off since 18 Dec 2026 unless
    workspaces.legacy_auto_refresh is on; the pages kept promising a "next automatic" update that never came."""
    from trading_hub.api import index
    if legacy_auto(st.settings) and cfg(st.settings)["enabled"]:
        return {"timer": True, "text": "Everything updates on the timer, and when you press Refresh."}
    last = index.auto_cfg(st.settings)["last_hour"]
    return {"timer": False, "text": "Positions, risk and P&L update by themselves while TWS is connected."
            + (" So do SPX, RUT and VIX quotes in the last hour." if last else "") + (" Everything else is read once a session, to be ready ahead of time, and when you press Refresh." if prep.cfg(st.settings)["on"] else " Everything else waits for Refresh.") + " Leaders ranks itself once a week."}


def payload(st) -> dict:
    base = dict(status)
    if not base["steps"]:
        last = _last(st) or {}
        base.update(finished=last.get("finished"), source=last.get("source"), steps=last.get("steps") or [])
    done = sum(1 for s in base["steps"] if s.get("state") not in ("waiting", "running"))
    from trading_hub.system import sources
    base["progress"] = {**sources.progress(base), "done": done, "total": len(base["steps"])}
    base["scopes"] = {k: v for k, v in SCOPES.items() if k not in ("legacy", "startup")}
    base["tab_steps"] = TAB_STEPS
    built = ((st.extras.get("stocks") or {}).get("structurer") or {}).get("at_iso")
    base["find_built"] = built   # "Everything" nudges with how old the Ideas build is
    auto = auto_words(st)
    nxt = next_auto(st) if auto["timer"] else None
    return {**base, "every": cfg(st.settings), "auto": auto, "next_auto": nxt.isoformat(timespec="seconds") if nxt else None,
            "session": clock.session_phase()}
