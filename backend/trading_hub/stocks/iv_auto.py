"""v2.4.1: once-a-day automatic Yahoo IV sweep, run from inside the app.

The trading PC is usually switched off a few minutes after the US close (sometimes before it), so a Windows
scheduled task after the close would rarely fire. Instead, whenever the app is open between 10:00 and 16:00 ET
(02:00-08:00 AEDT in the southern summer; the zoneinfo clock handles both DST changes) on an NYSE trading day and
today's Yahoo sweep is not complete, a background thread sweeps the options universe:

- rate limited: a pause between tickers (2 s), exponential back-off after an exception (Yahoo throttling), and a
  full pause while an Options Structurer / finalist run or a manual sweep is fetching chains (v2.4.2, re-review H);
- resumable: every ticker's IV is saved as soon as it is fetched (iv_hist, family 'Yahoo'). Only tickers with NO
  USABLE CHAIN are recorded in iv_sweep_fail for that date; exceptions that survive the retries and momentary one-sided
  ATM quotes stay missing, so a later start or rerun retries them (v2.4.2, re-review F);
- early closes: on NYSE 13:00 ET days the window ends at 13:00, and no IV is saved from quotes taken after the close
  (v2.4.2, re-review G).

Read-only market data (yfinance); nothing is ever sent to a broker. The CLI flag --iv-sweep still works.
"""

from __future__ import annotations

import threading
import time as _time
from contextlib import contextmanager
from datetime import date, datetime, time

import pandas as pd

from .timeutil import MEL, now_et
from .weekly import close_time, holidays

_LOCK = threading.RLock()
_STATE: dict = {"thread": None, "day": None, "running": False, "done": 0, "total": 0, "error": None, "finished_at": None}
_BUSY = {"n": 0}
OPEN = time(9, 30)


# from: pv scanner/iv_auto.py:38
@contextmanager
def options_run():
    """v2.4.2 (re-review H): shared flag. While any Options Structurer / finalist run or manual IV sweep is inside this
    block, the background sweep waits instead of fetching chains at the same time."""
    with _LOCK:
        _BUSY["n"] += 1
    try:
        yield
    finally:
        with _LOCK:
            _BUSY["n"] -= 1


# from: pv scanner/iv_auto.py:50
def options_busy() -> bool:
    return _BUSY["n"] > 0


# from: pv scanner/iv_auto.py:54
def no_usable_chain(reason) -> bool:
    """Only these results are recorded as failed for the day (re-review F)."""
    r = str(reason or "")
    return r.startswith("no usable chain") or r == "no expiries"


# from: pv scanner/iv_auto.py:60
def cfg(settings: dict) -> dict:
    return settings.get("iv_sweep") or {}


# from: pv scanner/iv_auto.py:64
def enabled(settings: dict) -> bool:
    return bool(cfg(settings).get("auto", True))


# from: pv scanner/iv_auto.py:68
def window(settings: dict) -> tuple[time, time]:
    c = cfg(settings)
    a = datetime.strptime(str(c.get("start_et", "10:00")), "%H:%M").time()
    b = datetime.strptime(str(c.get("end_et", "16:00")), "%H:%M").time()
    return a, b


# from: pv scanner/iv_auto.py:75
def is_trading_day(d: date) -> bool:
    ts = pd.Timestamp(d).normalize()
    return ts.weekday() < 5 and ts not in holidays()


# from: pv scanner/iv_auto.py:80
def window_end(settings: dict, d) -> time:
    """The configured end, cut to the NYSE close on early-close days (13:00 ET)."""
    return min(window(settings)[1], close_time(d))


# from: pv scanner/iv_auto.py:85
def in_window(settings: dict, now: datetime | None = None) -> bool:
    n = now_et(now)
    a = window(settings)[0]
    return is_trading_day(n.date()) and a <= n.time() < window_end(settings, n.date())


# from: pv scanner/iv_auto.py:91
def quotes_live(day: str, now: datetime | None = None) -> bool:
    """True while `day`'s session is open, so a fetched quote is from that session (not after the close).
    v2.4.3: the same session clock as the chains' after-hours flag (timeutil.is_session_open)."""
    from .timeutil import is_session_open
    n = now_et(now)
    return n.strftime("%Y-%m-%d") == day and is_session_open(n)


# from: pv scanner/iv_auto.py:99
def poll_interval(settings: dict, demo: bool = False, now: datetime | None = None, running: bool = False) -> int | None:
    """v2.4.3: seconds between the status-chip fragment's self-refreshes, so the start at 10:00 ET and the cool-down
    retry fire without a page touch. 15 s while a sweep runs; 60 s on a trading day until the window ends; else never."""
    if demo or not enabled(settings):
        return None
    if running:
        return 15
    n = now_et(now)
    if not is_trading_day(n.date()) or n.time() >= window_end(settings, n.date()):
        return None
    return int(cfg(settings).get("poll_s", 60))


# from: pv scanner/iv_auto.py:112
def tick(settings: dict, bundle: dict | None = None, demo: bool = False, now: datetime | None = None, **kw) -> dict:
    """v2.4.3: one lightweight check from the chip fragment: kick the sweep if it is due (inside the window, nothing
    running, cool-down over), else just report the status. Outside the window it never starts anything."""
    if demo or not enabled(settings):
        return status(settings, bundle, now=now, demo=demo)
    if in_window(settings, now):
        return maybe_start(settings, bundle, now=now, **kw)
    return status(settings, bundle, now=now)


# from: pv scanner/iv_auto.py:122
def sweep_day(now: datetime | None = None) -> str:
    """The ET calendar date the sweep is filed under."""
    return now_et(now).strftime("%Y-%m-%d")


# from: pv scanner/iv_auto.py:127
def window_text(settings: dict, now: datetime | None = None) -> str:
    """'10:00-16:00 ET = 02:00-08:00 AEDT' for today's date (DST-aware in both zones)."""
    n = now_et(now)
    a, b = window(settings)[0], window_end(settings, n.date())
    ta, tb = (n.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0) for t in (a, b))
    ma, mb = ta.astimezone(MEL), tb.astimezone(MEL)
    return f"{a:%H:%M}-{b:%H:%M} ET = {ma:%H:%M}-{mb:%H:%M} {ma.tzname()}"


# from: pv scanner/iv_auto.py:136
def universe(settings: dict, bundle: dict | None = None) -> tuple[list[str], dict, dict]:
    """Options universe (shipped lists + index ETFs) plus today's PV long candidates; HV20/HV60 and the last close
    from the scan's bars where available (the fetch gets its own spot otherwise)."""
    from .options_math import hist_vol
    from .universe import options_universe
    tickers = list(options_universe(settings))
    picks = (bundle or {}).get("picks")
    if cfg(settings).get("include_pv_longs", True) and picks is not None and not picks.empty and "side" in picks:
        tickers += [t for t in picks.loc[picks["side"] == "LONG", "ticker"] if t not in tickers]
    hv, spots = {}, {}
    for t, val in ((bundle or {}).get("analysed") or {}).items():
        if t not in tickers:
            continue
        f = val[0] if isinstance(val, tuple) else val
        try:
            c = f["Close"].astype(float).values
            hv[t] = (hist_vol(c, 20), hist_vol(c, 60))
            spots[t] = float(c[-1])
        except Exception:
            pass
    return [t.upper() for t in tickers], hv, spots


# from: pv scanner/iv_auto.py:159
def _con(settings: dict):
    from .store import connect
    return connect(settings)     # iv_hist + iv_sweep_fail come from the stocks:1 migration


# from: pv scanner/iv_auto.py:166
def progress(settings: dict, day: str, tickers: list[str]) -> dict:
    """What is already finished for `day`: saved Yahoo rows plus tickers recorded as having no usable chain."""
    con = _con(settings)
    saved = {r[0] for r in con.execute("SELECT ticker FROM iv_hist WHERE date=? AND family='Yahoo'", (day,))}
    failed = {r[0] for r in con.execute("SELECT ticker FROM iv_sweep_fail WHERE date=?", (day,))}
    con.close()
    want = list(dict.fromkeys(t.upper() for t in tickers))
    s = [t for t in want if t in saved]
    f = [t for t in want if t in failed and t not in saved]
    missing = [t for t in want if t not in saved and t not in failed]
    return {"day": day, "total": len(want), "saved": len(s), "failed": len(f), "done": len(s) + len(f), "missing": missing}


# from: pv scanner/iv_auto.py:179
def _record_fail(settings: dict, day: str, ticker: str, reason: str) -> None:
    con = _con(settings)
    with con:
        con.execute("INSERT OR REPLACE INTO iv_sweep_fail VALUES (?,?,?)", (day, ticker.upper(), reason[:120]))
    con.close()


# from: pv scanner/iv_auto.py:186
def run_sweep(settings: dict, day: str, tickers: list[str], hv: dict | None = None, spots: dict | None = None,
              fetch=None, sleep=_time.sleep, should_stop=None, on_step=None, clock=None) -> dict:
    """Sweep the tickers still missing for `day`, one at a time, rate limited. Safe to interrupt at any point.
    `clock` returns the current time (tests use a mock clock); quotes fetched outside `day`'s session are not saved."""
    from . import options_data as OD
    c = cfg(settings)
    pause = float(c.get("pause_s", 2.0))
    retries = int(c.get("retries", 2))
    backoff0 = float(c.get("backoff_s", 5.0))
    busy_poll = float(c.get("busy_poll_s", 5.0))
    fetch = fetch or OD.yahoo_atm_iv
    tick = clock or (lambda: None)
    p = progress(settings, day, tickers)
    saved = failed = retry_later = waited = 0
    stopped = False
    for t in p["missing"]:
        while options_busy() and not (should_stop and should_stop()):      # H: let the options run have Yahoo
            sleep(busy_poll)
            waited += 1
        if should_stop and should_stop():
            stopped = True
            break
        iv = src = None
        for k in range(retries + 1):
            try:
                iv, src = fetch(t, settings, (spots or {}).get(t))
                break
            except Exception as e:  # throttled or network: back off, then retry
                src = f"error {type(e).__name__}"
                if k < retries:
                    sleep(min(60.0, backoff0 * 2 ** k))
        if not quotes_live(day, tick()):                                    # G: never save after-the-close quotes
            stopped = True
            break
        if iv is not None:
            h20, h60 = (hv or {}).get(t) or (None, None)
            OD.save_iv(settings, day, t, iv, h20, h60, src)
            saved += 1
        elif no_usable_chain(src):                                          # F: only a chain-less ticker is "done"
            _record_fail(settings, day, t, str(src))
            failed += 1
        else:                                                               # F: throttled / one-sided: retry later
            retry_later += 1
        if on_step:
            on_step(t)
        if pause:
            sleep(pause)
    return {"saved": saved, "failed": failed, "retry_later": retry_later, "stopped": stopped, "busy_waits": waited,
            **{k: v for k, v in progress(settings, day, tickers).items() if k != "missing"}}


# from: pv scanner/iv_auto.py:237
def maybe_start(settings: dict, bundle: dict | None = None, now: datetime | None = None, demo: bool = False,
                fetch=None, sleep=_time.sleep, clock=None, start_thread: bool = True, on_done=None) -> dict:
    """Start today's sweep in a background thread if it is due. Returns status() either way.
    `clock` (a callable returning the current datetime) lets tests drive the window check inside the thread."""
    if demo or not enabled(settings):
        return status(settings, bundle, now=now, demo=demo)
    tickers, hv, spots = universe(settings, bundle)
    day = sweep_day(now)
    with _LOCK:
        th = _STATE.get("thread")
        busy = th is not None and th.is_alive()
        fin = _STATE.get("finished_at")
        cool = float(cfg(settings).get("retry_after_s", 600))
        cooling = fin is not None and _STATE.get("day") == day and (_time.monotonic() - fin) < cool
        if not busy and not cooling and in_window(settings, now):
            p = progress(settings, day, tickers)
            if p["missing"]:
                _STATE.update(day=day, running=True, total=p["total"], done=p["done"], error=None)

                def _step(_t):
                    with _LOCK:
                        _STATE["done"] += 1

                def _work():
                    try:
                        r = run_sweep(settings, day, tickers, hv, spots, fetch=fetch, sleep=sleep, on_step=_step,
                                      should_stop=lambda: not in_window(settings, (clock or (lambda: None))()), clock=clock)
                        if on_done:   # 11 Dec: the automatic sweep records its freshness too (the chip said "never")
                            on_done(r, None)
                    except Exception as e:  # never break the app
                        _STATE["error"] = type(e).__name__
                        if on_done:
                            on_done(None, e)
                    finally:
                        _STATE["running"] = False
                        _STATE["finished_at"] = _time.monotonic()   # transient misses retry after retry_after_s

                if start_thread:
                    th = threading.Thread(target=_work, name="pv-iv-sweep", daemon=True)
                    _STATE["thread"] = th
                    th.start()
                else:
                    _work()
    return status(settings, bundle, now=now, tickers=tickers)


# from: pv scanner/iv_auto.py:279
def status(settings: dict, bundle: dict | None = None, now: datetime | None = None, demo: bool = False,
           tickers: list[str] | None = None) -> dict:
    """{'state': off|done|running|pending|partial|no-session, 'done', 'total', 'text', 'tip'} for the status chip."""
    if demo or not enabled(settings):
        return {"state": "off", "done": 0, "total": 0, "text": "IV sweep: off",
                "tip": "Demo data" if demo else "settings.yaml → iv_sweep.auto is off; the 📈 IV sweep button and the CLI still work."}
    tickers = tickers if tickers is not None else universe(settings, bundle)[0]
    day = sweep_day(now)
    wtxt = window_text(settings, now)
    p = progress(settings, day, tickers)
    tip = f"Yahoo ATM IV for {p['total']} names on {day} (ET): {p['saved']} saved, {p['failed']} with no usable chain. " \
          f"Runs by itself when the app is open {wtxt} on trading days."
    with _LOCK:
        running = bool(_STATE.get("running")) and _STATE.get("day") == day
        if running:
            d = max(p["done"], _STATE.get("done", 0))
            return {"state": "running", "done": d, "total": p["total"], "text": f"IV sweep: running {d}/{p['total']}", "tip": tip}
        err = _STATE.get("error") if _STATE.get("day") == day else None
    if not is_trading_day(now_et(now).date()):
        return {"state": "no-session", "done": p["done"], "total": p["total"], "text": "IV sweep: no session today", "tip": tip}
    if p["total"] and not p["missing"]:
        return {"state": "done", "done": p["done"], "total": p["total"], "text": f"IV sweep: done {p['done']}/{p['total']}",
                "tip": tip}
    b = window_end(settings, now_et(now).date())
    if now_et(now).time() >= b or p["done"]:
        return {"state": "partial", "done": p["done"], "total": p["total"],
                "text": f"IV sweep: partial {p['done']}/{p['total']}" + (f" ({err})" if err else ""), "tip": tip}
    return {"state": "pending", "done": p["done"], "total": p["total"], "text": "IV sweep: pending", "tip": tip}
