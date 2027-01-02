"""One place to decide what to do with an open trade (24 Dec 2026): the list, and one trade's hold / roll / close screen.

Read-only. The trades and their entry prices are the ONE report's, their marks IBKR's (`risk.inputs`); the strikes and
expiries a stock trade could be rolled to are read from TWS when he opens it (`stocks/roll_chain.py`), else from Yahoo.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query

from trading_hub import state
from trading_hub.core import calendar, clock, respcache, security
from trading_hub.risk import inputs, plans
from trading_hub.risk import model as M  # noqa: N812
from trading_hub.stocks import exits, roll, roll_chain
from trading_hub.stocks import held_checks as HC  # noqa: N812
from trading_hub.stocks import options_data as OD  # noqa: N812
from trading_hub.stocks import service as SV  # noqa: N812
from trading_hub.stocks import trade_stand as TS  # noqa: N812

router = APIRouter(prefix="/api/manage", tags=["manage"])
log = logging.getLogger(__name__)
HELD_S = 60     # how long the held stocks' exit lines are reused between two trades he opens
READ_S = 45     # TWS gets this long for one trade's prices, then Yahoo is asked
_locks: dict[str, asyncio.Lock] = {}
DO = {"roll": ("a", "Roll", 1), "close": ("r", "Close", 0), "hold": ("g", "Hold", 4), "look": ("n", "Look", 3)}
PLAN = {"exit": ("r", 0), "close": ("r", 0), "decide": ("a", 1), "review": ("a", 2), "marks": ("n", 3), "slow": ("b", 3), "hold": ("g", 4)}


def _data(st) -> dict | None:
    try:
        return inputs.current(st)
    except (OSError, ValueError) as exc:
        raise HTTPException(500, f"risk inputs unreadable: {exc}") from exc


def _now(data: dict) -> datetime:
    return datetime.fromisoformat(data["as_of"]) if data.get("demo") and data.get("as_of") else clock.now_et()


def _is_index(t: dict) -> bool:
    return str(t.get("underlying") or "").upper() in M.AM_ROOTS


def _held(st, data: dict) -> dict[str, dict]:
    """{ticker: its exit-line row}, from the same call Book > Exit plans shows. Kept until something the hub reads changes."""
    kept, stamp = st.extras.get("manage_held"), (respcache.generation(), id(data))
    if kept and kept[0] == stamp and time.monotonic() - kept[1] < HELD_S:
        return kept[2]
    from trading_hub.index.service import store_of
    S = SV.settings_for(st.settings)
    box = st.extras.setdefault("stocks", {})
    pos = SV.held_positions(S, st.extras.get("positions"))
    res = exits.held_plans(pos, box.get("scan"), S, store_of(st), risk=st.extras.get("risk"), structurer=box.get("structurer"), inputs=data)
    rows = {TS.norm(r["ticker"]): r for r in res.get("rows") or []}
    st.extras["manage_held"] = (stamp, time.monotonic(), rows)
    return rows


def _stand(t: dict, held: dict, data: dict, now: datetime) -> tuple[dict, str | None]:
    """(where the trade stands, its stock's exit status)."""
    row = held.get(TS.norm(t.get("underlying"))) or {}
    hit = next((x for x in row.get("trades") or [] if x.get("id") == t.get("id")), None)
    return hit or TS.stand(t, None, now, data.get("as_of")), row.get("status")


PLAN_DO = {"exit": "close", "close": "close", "hold": "hold", "slow": "hold"}


def _plans(st, data: dict, now: datetime, only: str | None = None) -> dict[str, dict]:
    """{trade id: its row of Book > Exit plans}: an index trade is judged by its own card, never by the stock rules."""
    trades = [t for t in data["trades"] if only in (None, str(t.get("id")))]
    return {str(p["id"]): p for p in plans.plans(trades, now, plans.PlanStore(st.con, st.lock).all(), data.get("stats"))}


def _row(t: dict, now: datetime) -> dict:
    p = M.prep(t, now)
    first = min(x["exp_at"] for x in p["legs"])
    # a P&L with a leg counted at its open price is not one: the list leaves it empty
    good = p.get("priced") and p.get("basis") != "partial"
    return {"expired": max(x["exp_at"] for x in p["legs"]) < now,
            "id": t.get("id"), "name": t.get("name"), "account": t.get("account"), "underlying": t.get("underlying"), "strategy": t.get("strategy"),
            "expiry": first.date().isoformat(), "dte": M.dte_of(first, now), "expiries": sorted({x["expiry"] for x in p["legs"]}),
            "pnl": round(p["pnl_now"], 0) if good else None, "pnl_pct": round(p["total_pct"], 1) if good and M.ok(p.get("total_pct")) else None,
            "why_no_pnl": None if good else p.get("unpriced_why") or "a leg has no price"}


def _gap(plan: dict | None, r: dict) -> str | None:
    """What of an index trade's own exits could not be checked, or None: no card, no verified P&L, or no daily close to read."""
    if not plan:
        return r["why_no_pnl"] or "no exit card for this trade"
    return plan["why"] if plan["act"] == "marks" or "not checked" in plan["why"] else None


def rows_of(st, data: dict, only: str | None = None) -> list[dict]:
    """Every open trade with what its own rules say to do, most urgent first. `due`: a rule fired (a roll that is only near is not due).
    `gap`: what could not be checked, so "nothing fired" is not the same as fine."""
    now, held = _now(data), _held(st, data)
    by_plan = _plans(st, data, now, only)
    rows = []
    for t in data["trades"]:
        if not t.get("legs") or only not in (None, str(t.get("id"))):
            continue
        r = _row(t, now)
        if _is_index(t):
            pl = by_plan.get(str(t.get("id")))
            tone, rank = PLAN.get(pl["plan"]["act"], ("n", 3)) if pl else ("n", 3)
            r |= {"due": rank == 0, "gap": _gap(pl and pl["plan"], r)}
            r |= {"kind": "index", "shape": t.get("strategy") or "no card", "key": pl and pl["key"],
                  "do": {"tone": tone, "label": pl["plan"]["label"] if pl else "Look", "why": pl["plan"]["why"] if pl else r["why_no_pnl"] or "no exit card for this trade", "rank": rank}}
        else:
            s, status = _stand(t, held, data, now)
            a = roll.advise(roll.kind_of(t), s, status, None)
            tone, label, rank = DO[a["action"]]
            r |= {"due": a["action"] in ("close", "roll") and any(c["state"] == "fired" for c in s["checks"]) or rank == 0,
                  "gap": next((c["text"] for c in s["checks"] if c["state"] == "missing"), None)}
            r |= {"kind": roll.kind_of(t), "shape": s["shape"], "key": None, "do": {"tone": tone, "label": label, "why": f"{a['title']}. {a['why']}", "rank": rank}}
        if r["expired"]:
            r["do"] = {"tone": "n", "label": "Expired", "why": plans.GONE, "rank": 3}
        rows.append(r)
    return sorted(rows, key=lambda r: (r["do"]["rank"], r["dte"], str(r["name"])))


@router.get("")
def get_list() -> dict:
    """Every open trade, index and stock, with what its own rules say to do."""
    st = state.get()
    data = _data(st)
    if not data:
        return {"status": "missing", "why": "no option prices yet: connect TWS and refresh", "trades": []}
    return SV.jsonable({"status": "ok", "trades": rows_of(st, data), "as_of": data.get("as_of"), "demo": bool(data.get("demo"))})


def _find(data: dict | None, tid: str) -> dict:
    t = next((x for x in (data or {}).get("trades") or [] if str(x.get("id")) == tid), None)
    if t is None:
        raise HTTPException(404, "this trade is not open any more")
    return t


def _chain(st, t: dict) -> dict | None:
    """The last reading for this trade, or None when it was made for other legs (he rolled since, and exported ONE)."""
    c = ((st.extras.get("stocks") or {}).get("rolls") or {}).get(str(t.get("id")))
    if c and all(roll_chain.key(x["expiry"], x["strike"], x["right"]) in c["quotes"] for x in t["legs"]):
        return c
    return None


def _due(chain: dict | None, now: datetime) -> bool:
    """Read again? Never read, minutes old in the session, or from before the last close."""
    if chain is None:
        return True
    if chain["source"] == "demo":
        return False
    if calendar.is_rth(now):
        return roll_chain.age_min(chain, now) > roll_chain.FRESH_MIN
    return clock.chain_age(chain["fetched_at"], now)["stale"]


def _events(st, ticker: str) -> dict:
    box = st.extras.setdefault("stocks", {})
    if OD._is_fund(ticker, SV.settings_for(st.settings)):       # a fund never reports; its dividend still counts
        return {**((box.get("roll_events") or {}).get(ticker) or {}), "earnings": None, "earnings_unknown": False}
    return (box.get("roll_events") or {}).get(ticker) or HC.events_from_structurer(box.get("structurer")).get(ticker.upper()) or {"earnings_unknown": True}


def _moving(st, data: dict, tid: str) -> dict:
    """The trade on the prices streaming now (C30), or as the book has it."""
    from trading_hub.live import book
    return _find({"trades": book.trades(data, st.extras.get("live"), [tid], clock.now_et())[0]}, tid)


def _view(st, data: dict, t: dict) -> dict:
    now = _now(data)
    chain = None if _is_index(t) else _chain(st, t)
    s, status = _stand(t, {} if _is_index(t) else _held(st, data), data, now)
    b = roll.board(t, chain, s, status, _events(st, TS.norm(t.get("underlying"))), now)
    lots = math.gcd(*(int(abs(x["qty"])) for x in t["legs"])) or 1
    if _is_index(t) and (pl := _plans(st, data, now, str(t.get("id"))).get(str(t.get("id")))):
        p = pl["plan"]
        b["advice"] = {"action": PLAN_DO.get(p["act"], "look"), "title": p["label"], "why": p["why"], "tag": roll.TAG}
        b["plan"] = {k: p.get(k) for k in ("tp", "decide", "stop", "dte", "time_dte", "how", "lv", "at", "custom")} | {"key": pl["key"]}
    return SV.jsonable({"status": "ok", **_row(t, now), **b, "stand": s, "stock_status": status, "lots": lots, "demo": bool(data.get("demo")), "as_of": data.get("as_of"),
                        "read_due": b["rollable"] and _due(chain, now), "age_min": roll_chain.age_min(chain, now)})


@router.get("/{tid}")
def get_one(tid: str, live: bool = False) -> dict:
    """The board of one trade. `live`: its money on the prices streaming now; what to do stays the verdict of the last whole reading, as in the list."""
    st = state.get()
    data = _data(st)
    return _view(st, data, _moving(st, data, tid) if live else _find(data, tid))


@router.get("/{tid}/graph")
def get_graph(tid: str, strike: float | None = None, expiry: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), live: bool = False,
              days: float = Query(0, ge=0, le=400), dv: float = Query(0, ge=-30, le=60)) -> dict:
    """{before, after}: five lines from today to expiry each; `after` once a strike and an expiry are picked. `live`: on the prices streaming now (C30). `days`, `dv`: the sliders beside it (C31), in days and points of volatility."""
    st = state.get()
    data = _data(st)
    t = _moving(st, data, tid) if live else _find(data, tid)
    return SV.jsonable(roll.graphs(t, None if _is_index(t) else _chain(st, t), strike, expiry, _now(data), days, dv / 100))


def _iv(t: dict) -> float:
    ivs = [v for x in t["legs"] if M.ok(v := (x.get("mark") or {}).get("iv")) and 0.03 < v < 3]
    return sum(ivs) / len(ivs) if ivs else 0.35      # only chooses which strikes to read, never prices anything


async def _read(st, data: dict, t: dict) -> dict:
    from trading_hub.stocks import data as D
    S, kind, ticker, now = SV.settings_for(st.settings), roll.kind_of(t), TS.norm(t["underlying"]), _now(data)
    if data.get("demo"):
        return roll_chain.demo(ticker, kind, t["legs"], t.get("spot") or t["legs"][0]["strike"], _iv(t), S, now)
    why = "TWS is not connected"
    if D.reader_from_state(st, asyncio.get_running_loop()) is not None:
        try:
            return await asyncio.wait_for(roll_chain.read_tws(st.tws, ticker, kind, t["legs"], _iv(t), S), READ_S)
        except Exception as exc:  # noqa: BLE001 - Yahoo is asked next, and the screen says why
            log.warning("roll prices for %s from TWS failed", ticker, exc_info=True)
            why = f"TWS did not answer ({type(exc).__name__})" if isinstance(exc, asyncio.TimeoutError) else f"TWS: {exc}"
    try:
        return {**await asyncio.to_thread(roll_chain.read_yahoo, ticker, kind, t["legs"], _iv(t), S), "why_not_tws": why}
    except Exception as exc:  # noqa: BLE001 - both sources failed: the page says so instead of showing an empty table
        log.warning("roll prices for %s from Yahoo failed", ticker, exc_info=True)
        raise HTTPException(502, f"No option prices for {ticker}. {why}. Yahoo: {type(exc).__name__}") from exc


async def _read_events(st, ticker: str) -> None:
    """Earnings and ex-dividend dates, once a day per ticker (Yahoo). Unknown stays unknown."""
    box, today = st.extras.setdefault("stocks", {}), clock.us_date().isoformat()
    kept = box.setdefault("roll_events", {})
    if (kept.get(ticker) or {}).get("day") == today:
        return
    S = SV.settings_for(st.settings)
    known = HC.events_from_structurer(box.get("structurer")).get(ticker.upper()) or {}

    def look() -> dict:
        ch: dict = {"notes": [], "earnings": known.get("earnings")}
        try:
            OD.fill_earnings(ch, ticker, S)
        except Exception:  # noqa: BLE001 - unknown is what the screen then says
            ch["earnings_unknown"] = True
        OD.fill_dividend(ch, ticker, S)
        return ch
    ch = await asyncio.to_thread(look)
    kept[ticker] = {"earnings": ch.get("earnings"), "earnings_unknown": bool(ch.get("earnings_unknown")), "dividend": ch.get("dividend"),
                    "day": None if ch.get("earnings_unknown") else today}     # an unknown date is asked for again next time


@router.post("/{tid}/read", dependencies=[Depends(security.require_token)])
async def post_read(tid: str, force: bool = False) -> dict:
    """Read the strikes and expiries this stock trade could be rolled to. Opening the same trade twice joins one reading."""
    st = state.get()
    data = _data(st)
    t = _find(data, tid)
    if roll.kind_of(t) not in roll.ROLLABLE:
        raise HTTPException(409, "The hub has no roll table for this shape")
    async with _locks.setdefault(tid, asyncio.Lock()):
        if force or _due(_chain(st, t), _now(data)):
            jobs = [_read(st, data, t)] + ([] if data.get("demo") else [_read_events(st, TS.norm(t["underlying"]))])
            chain = (await asyncio.gather(*jobs))[0]
            st.extras.setdefault("stocks", {}).setdefault("rolls", {})[tid] = chain
    return await asyncio.to_thread(_view, st, data, _moving(st, data, tid))
