"""Feeds the signal and fill log (review/signals.py). Once a minute, on data the hub already has: a new index chain, the
positions cycle, today's tickets. Find ideas calls `on_ideas` itself. In the last 15 minutes of the session, once a day,
it asks TWS (read-only connection) for quotes on the paper trades still open, and runs the bounce check.

Every step fails on its own: the reason goes to the log and to the "Signal log" freshness chip, and nothing else stops."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta

from trading_hub.core import calendar, clock

from . import signals as SG
from . import store

log = logging.getLogger(__name__)
EVERY_S = 60
MARK_BEFORE_CLOSE = timedelta(minutes=15)
MARK_MAX_S = 180.0   # the daily quotes share TWS's line limit with everything else in the last 15 minutes
BOUNCE_DTE = (21, 45)
_seen: dict = {}     # what each step last worked on, so an unchanged chain or fill list costs nothing
_failing: set = set()


def _failed(st, step: str, e: BaseException) -> None:
    log.error("signal log: %s failed", step, exc_info=e)
    _failing.add(step)
    try:
        st.fresh.failed(SG.SOURCE, f"{step}: {type(e).__name__}: {e}")
    except Exception:  # noqa: BLE001 - e.g. the database itself is read-only: the log line above is all there is
        log.exception("signal log: failure could not be recorded")


def _ok(st, step: str) -> None:
    """The chip turns good again only when no step is still failing."""
    _failing.discard(step)
    if not _failing:
        st.fresh.ok(SG.SOURCE)


def on_ideas(st, out: dict | None) -> None:
    """A finished Find ideas run (live only)."""
    from trading_hub import snapshot
    try:
        at = (out or {}).get("at_iso")
        SG.log_stocks(store.from_state(st), out, datetime.fromisoformat(at) if at else clock.now_et(), snapshot.get(st).marks)
        _ok(st, "stock ideas")
    except Exception as e:  # noqa: BLE001
        _failed(st, "stock ideas", e)


def index_step(st, now: datetime) -> None:
    from trading_hub import snapshot
    if not SG.in_session(now):
        return
    k = snapshot.key(st, now)[2:4]      # the index chain's and the FLY chains' fetch times
    if not k[0] and not any(k[1]) or _seen.get("index") == k:
        return
    a = snapshot.for_account(st, None, now)
    SG.log_index(store.from_state(st), a["board"], a["families"], now)
    _seen["index"] = k
    _ok(st, "index ideas")


def fills_step(st, now: datetime) -> None:
    from trading_hub import tickets
    db = store.from_state(st)
    if db.has_table("stage_tickets"):
        with db.lock:
            rows = tickets.listing(st.con)
        SG.log_tickets(db, rows, now)
    pos = st.extras.get("positions")
    k = (pos or {}).get("captured_at")
    if k and _seen.get("fills") != k:
        SG.match_fills(db, pos, now)
        _seen["fills"] = k
    _ok(st, "fills")


def mark_due(st, now: datetime) -> bool:
    close = calendar.session_close(clock.us_date(now))
    return (close is not None and close - MARK_BEFORE_CLOSE <= now < close and _seen.get("marked") != clock.us_date(now)
            and st.tws is not None and st.tws.ib is not None and st.tws.status.connected)


async def mark_step(st, now: datetime, chain=None, bounce_view=None) -> dict:
    """The day's quotes for every open paper trade: indexes first, then the names marked longest ago. What doesn't fit in
    MARK_MAX_S is counted and waits for tomorrow."""
    from trading_hub.index import board
    from trading_hub.index import service as S
    from trading_hub.market.chain import TwsChain
    db, t0, today = store.from_state(st), time.monotonic(), clock.us_date(now).isoformat()
    chain = chain or TwsChain(st.tws)
    view = bounce_view if bounce_view is not None else await _bounce()
    rsi2 = {r["ticker"]: next((t["value"] for t in r.get("tests") or [] if t["key"] == "rsi2"), None)
            for r in view.get("rows") or [] if r.get("live_bar")}    # yesterday's RSI must not close a trade today
    done_today = {r["signal_id"]: r["day"] for r in db.query("SELECT signal_id, MAX(day) AS day FROM signal_events WHERE kind='mark' GROUP BY signal_id")}
    groups: dict = {}
    for s in SG.open_tracked(db):
        if s["day"] < today and done_today.get(s["id"]) != today:
            groups.setdefault(s["sym"], []).append(s)
    order = sorted(groups, key=lambda y: (y not in board.SYMS,
                                          min(done_today.get(s["id"], s["day"]) for s in groups[y]), y))
    left, errors = 0, []
    vix, vix3m = (await chain.live_level("VIX"), await chain.live_level("VIX3M")) if order else (None, None)
    term = round(vix / vix3m, 4) if vix and vix3m else None      # read now: a reading of hours ago must not close a trade
    for sym in order:
        if time.monotonic() - t0 > MARK_MAX_S:
            left += len(groups[sym])
            continue
        try:
            grid = list(dict.fromkeys(SG.tws_leg(lg) for s in groups[sym] for lg in s["legs"]))
            rows = {(q["expiry"], float(q["strike"]), q["right"], q["trading_class"]): q for q in await chain.quotes(sym, grid)}
            spot = await chain.live_level(sym)
            for s in groups[sym]:
                SG.mark(db, s, rows, now, spot=spot, term=term, rsi2=rsi2.get(sym), settled=_settled(st, s, today))
        except Exception as e:  # noqa: BLE001 - one name must not cost the others their mark
            log.exception("signal log: no mark for %s", sym)
            errors.append(f"{sym}: {type(e).__name__}: {e}")
    for r in view.get("rows") or []:
        if r.get("action") == "enter" and r.get("live_bar"):
            try:
                await _log_bounce(db, chain, r, view, now)
            except Exception as e:  # noqa: BLE001
                log.exception("signal log: bounce entry %s", r["ticker"])
                errors.append(f"bounce {r['ticker']}: {type(e).__name__}: {e}")
    if errors or left:
        raise RuntimeError("; ".join(errors[:3] + ([f"{left} paper trades not marked in time"] if left else [])))
    return {"names": len(order)}


def _settled(st, s: dict, today: str) -> float | None:
    """The price an expired paper trade settled at: the finished close of its last day. On that day itself there is none yet."""
    from trading_hub.index import board
    from trading_hub.index import service as S
    end = SG._d(s["first_exp"]).isoformat()
    if end >= today:
        return None
    if s["sym"] in board.SYMS:
        px = S.store_of(st).dseries(s["sym"])
        return float(px[end]) if end in px.index else None
    from trading_hub.stocks import exits
    from trading_hub.stocks import service as SV
    box = st.extras.get("stocks") or {}
    df = exits.bars_for(s["sym"], None if (box.get("scan") or {}).get("demo") else box.get("scan"), SV.settings_for(st.settings), S.store_of(st))
    if df is None or end not in df.index or (df.index[-1].date().isoformat() == end and (df.attrs.get("before_close") or not df.attrs.get("dated"))):
        return None
    return float(df["Close"][end])


async def _bounce() -> dict:
    from trading_hub.api import stocks
    try:
        return await stocks.get_bounce(live=True)
    except Exception:  # noqa: BLE001 - the bounce check has its own screen for errors; the marks still run
        log.exception("signal log: bounce check failed")
        return {}


async def _log_bounce(db, chain, r: dict, view: dict, now: datetime) -> None:
    """A bounce signal on today's forming bar, as a spread that is really listed: the expiry nearest 30 days, the strikes
    nearest the plan's. The screen's own price is a model; this row holds the real bid and ask."""
    sym, plan = r["ticker"], r.get("plan")
    if not plan:
        return
    today, rules = clock.us_date(now), view["rules"]
    spot, params = await chain.option_params_for(sym)
    exps = [(abs((SG._d(e) - today).days - rules["dte"]), e) for e in params if BOUNCE_DTE[0] <= (SG._d(e) - today).days <= BOUNCE_DTE[1]]
    if not exps:
        raise LookupError("no listed expiry 21 to 45 days out")
    cls, strikes, exp = params[min(exps)[1]]
    lo, hi = (min(strikes, key=lambda x: abs(x - plan[k])) for k in ("long_strike", "short_strike"))
    if lo >= hi:
        raise LookupError("no two listed strikes near the plan's")
    q = {float(x["strike"]): x for x in await chain.quotes(sym, [(exp, lo, "C", cls), (exp, hi, "C", cls)])}
    legs = [{"qty": n, "right": "C", "strike": k, "expiry": exp, "tradingClass": cls, "bid": (q.get(k) or {}).get("bid"),
             "ask": (q.get(k) or {}).get("ask"), "mdt": (q.get(k) or {}).get("mdt")} for n, k in ((1, float(lo)), (-1, float(hi)))]
    norm = [SG.norm_leg(lg, sym) for lg in legs]
    debit = SG.value(norm, "mid")
    SG.add(db, source="bounce", rule="bounce", sym=sym, name=f"Oversold bounce · {sym} {lo:g}/{hi:g}C", legs=legs, state="passes", take=True, track=True,
           entry={"max_loss": debit, "max_profit": None if debit is None else round((hi - lo) * SG.MULT - debit, 2), "model": round(plan["debit"] * SG.MULT, 2)},
           exits={"card": "Bounce", "rsi_out": rules["rsi_out"], "max_hold": rules["max_hold"]},
           inputs={"label": "Oversold bounce", "spot": spot, "tests": [{k: t.get(k) for k in ("key", "value", "limit", "pass")} for t in r["tests"]]}, now=now)


async def tick(st, now: datetime | None = None) -> None:
    now = clock.now_et(now)
    for step, fn in (("index ideas", index_step), ("fills", fills_step)):
        try:
            await asyncio.to_thread(fn, st, now)
        except Exception as e:  # noqa: BLE001
            _failed(st, step, e)
    if mark_due(st, now):
        _seen["marked"] = clock.us_date(now)     # one pass a day: a slow or failing TWS isn't asked again before the close
        try:
            await mark_step(st, now)
            _ok(st, "daily quotes")
        except Exception as e:  # noqa: BLE001
            _failed(st, "daily quotes", e)


async def loop(st) -> None:
    while True:
        await asyncio.sleep(EVERY_S)
        try:
            await tick(st)
        except Exception:  # noqa: BLE001 - keep the loop alive
            log.exception("signal log tick failed")
