"""What an alert is judged on, the look once a minute, and the message when one comes true (N17).

A ticker's price is read from TWS once a minute while an alert needs it (one data line each, given back at once). A trade's P&L, delta and
option deltas come from the reading Book shows, every 5 minutes. Both are judged only in the US session. Nothing here can place an order:
an alert that comes true tells him, and the change he planned waits for him to open it."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from trading_hub import state
from trading_hub.core import clock, quotes
from trading_hub.core.lines import Lines
from trading_hub.core.tws import answer
from trading_hub.modeler import chain as C  # noqa: N812
from trading_hub.modeler import figures as F  # noqa: N812
from trading_hub.risk import greeklines, metrics, plans
from trading_hub.risk import model as M  # noqa: N812

from . import rules
from .store import Store

log = logging.getLogger(__name__)
EVERY_S, WAIT_S = 60, 6.0
BOOK_AGE, SPOT_AGE = timedelta(minutes=15), timedelta(minutes=3)
MOST_TICKERS = 20                       # data lines at once
SESSION = ("open", "last_hour")
_CONTRACTS: dict[str, object] = {}
status: dict = {"last_look": None, "why": None}


def store_of(st) -> Store:
    return Store(st.con, st.lock)


def _book(st) -> dict | None:
    from trading_hub.api import manage as MG  # noqa: N812
    return MG._data(st)


def book_now(data: dict | None) -> datetime:
    from trading_hub.api import manage as MG  # noqa: N812
    return MG._now(data) if data else clock.now_et()


def find(data: dict | None, key: str | None) -> dict | None:
    return next((t for t in (data or {}).get("trades") or [] if t.get("legs") and plans.trade_key(t) == key), None) if key else None


def legs_of(t: dict) -> list:
    """The contracts of a trade, to see later whether he changed it."""
    return sorted([x["expiry"], float(x["strike"]), x["right"], float(x["qty"])] for x in t.get("legs") or [])


# ------------------------------------------------------------------ the values
def of_trade(t: dict, data: dict, now: datetime, live: bool = True) -> dict:
    """{key: {v, at, why}} of a trade he holds. `live`: only what may be judged; without it, what there is to show in the editor."""
    p, at = M.prep(t, now), data.get("as_of")
    old = None if data.get("demo") else clock.reading_old(at, BOOK_AGE, now)
    why = f"the reading {old}" if old and live else None
    out, legs = {}, p["legs"]
    first = min(x["exp_at"] for x in legs)
    out["dte"] = {"v": M.dte_of(first, now), "at": None}
    spot = t.get("spot")
    if why or not M.ok(spot):
        gone = {"v": None, "at": at, "why": why or "no price for the ticker"}
        return {**out, **{k: gone for k in ("price", "pnl", "delta")}}
    out["price"] = {"v": spot, "at": at}
    blind = p.get("unpriced_why") if not p["priced"] else "a leg has no price" if p["basis"] == "partial" else f"no bid and ask for {p['unquoted'][0]}" if live and p["unquoted"] else None
    out["pnl"] = {"v": None if blind else p["pnl_now"], "at": at, "why": blind}
    guess = next((x for x in legs if x["iv_src"] == "default 20%"), None)
    if guess:
        no = {"v": None, "at": at, "why": f"no volatility for the {rules.leg_words(guess)}"}
        out["delta"] = no
    else:
        out["delta"] = {"v": _delta(legs, spot, now), "at": at}
    for x in legs:
        c = {"kind": "leg", "leg": {k: x[k] for k in ("expiry", "strike", "right")}}
        out[rules.key_of(c)] = {"v": None, "at": at, "why": "no volatility for this option"} if x["iv_src"] != "TWS" else {"v": 100 * abs(_delta([{**x, "qty": 1}], spot, now)) / M.MULT, "at": at}
    return out


def _delta(legs: list[dict], spot: float, now: datetime) -> float:
    return greeklines.lines(legs, [spot], spot, [0], now)[0]["delta"][0]


def values(st, a: dict, data: dict | None, now: datetime, live: bool = True) -> dict:
    """Everything this alert's conditions can be read from now. The price is the newest of the two readings."""
    t = find(data, a["trade_key"])
    out = of_trade(t, data, now, live) if t else {}
    got = (st.extras.get("own_spots") or {}).get(a["symbol"])
    if got and got.get("v") is not None and now - datetime.fromisoformat(got["at"]) <= SPOT_AGE and (out.get("price", {}).get("v") is None or got["at"] >= str(out["price"]["at"])):
        out["price"] = got
    elif out.get("price", {}).get("v") is None:
        out["price"] = {"v": None, "why": (got or {}).get("why") or out.get("price", {}).get("why") or "its price has not been read yet"}
    return out


def marks(t: dict, now: datetime) -> list[dict]:
    """Prices worth an alert: every strike, and where the trade breaks even at its first expiry."""
    out = [{"price": x["strike"], "label": f"{'Short' if x['qty'] < 0 else 'Long'} {'call' if x['right'] == 'C' else 'put'}", "kind": "short" if x["qty"] < 0 else "long"} for x in t["legs"]]
    try:
        part, _ = F.held_part(t, now)
        out += [{"price": round(b, 2), "label": "Breakeven", "kind": "be"} for b in (F.outcome([part], part.first, t["spot"])["breakevens"] if part else [])]
    except (KeyError, TypeError, ValueError):
        pass
    seen: dict = {}
    for m in sorted(out, key=lambda m: (m["price"], m["kind"] != "short")):
        seen.setdefault((m["price"], m["kind"] == "be"), m)
    return list(seen.values())


# ------------------------------------------------------------------ prices once a minute
def wanted(alerts: list[dict]) -> list[str]:
    return sorted({a["symbol"] for a in alerts if any(c["kind"] == "price" for c in a["clauses"])})


async def read_spots(ib, symbols: list[str], now: datetime | None = None) -> dict[str, dict]:
    """{symbol: {v, at, why}} from TWS. Only a live price counts: yesterday's close or a delayed one says why it doesn't."""
    from trading_hub.stocks.options_data import _spot_ready, _wait_filled, underlying_price
    out, subs = {}, []
    ib.reqMarketDataType(2)
    with Lines(ib) as lines:
        for sym in symbols[:MOST_TICKERS]:
            try:
                c = _CONTRACTS.get(sym)
                if c is None:
                    c = metrics._underlying(sym.replace(".", " "))
                    if not await answer(ib.qualifyContractsAsync(c), sym) or not c.conId:
                        out[sym] = {"v": None, "why": "TWS doesn't know this ticker"}
                        continue
                    _CONTRACTS[sym] = c
                # a snapshot is this call's own: it never ends a stream the board or the risk cycle has open on the same ticker, and TWS closes it itself
                subs.append((sym, lines.snapshot(c)))
            except Exception as exc:  # noqa: BLE001 - one ticker must not stop the others
                log.warning("own alerts: %s not read: %s", sym, exc)
                out[sym] = {"v": None, "why": "TWS did not answer"}
        await _wait_filled([t for _, t in subs], WAIT_S, _spot_ready)
    at = clock.now_et(now).isoformat()
    for sym, t in subs:
        got, kind = underlying_price(t), getattr(t, "marketDataType", None)
        why = ("TWS sent no price" if got is None or got[1] == "TWS previous close" else
               f"TWS sends this price {quotes.NOT_LIVE[kind]}, not live" if kind in quotes.NOT_LIVE else
               "TWS didn't say whether this price is live" if kind != 1 else
               # the last trade of a quiet stock can be hours old: it counts only between today's bid and ask. An index has neither.
               "only a last trade, with no bid and ask around it" if got[1] == "TWS last trade" and getattr(_CONTRACTS[sym], "secType", "") != "IND"
               and not (quotes.two_sided(t.bid, t.ask) and t.bid <= got[0] <= t.ask) else None)
        out[sym] = {"v": None, "why": why} if why else {"v": got[0], "at": at}
    for sym in symbols[MOST_TICKERS:]:
        out[sym] = {"v": None, "why": f"only {MOST_TICKERS} tickers are followed at once"}
    return out


# ------------------------------------------------------------------ the look
def look(st, now: datetime | None = None) -> list[dict]:
    """Judge every alert that is on, once. Returns the ones that came true."""
    data = _book(st)
    if data and data.get("demo"):
        return []
    now, s, out = clock.now_et(now), store_of(st), []
    session = clock.session_phase(now) in SESSION
    for a in s.all(False, "on"):
        t = find(data, a["trade_key"])
        if a["trade_key"] and data and t is None:
            continue                    # closed, or not in ONE's report: the page says so
        if any(c["kind"] in rules.LIVE for c in a["clauses"]) and not session:
            if a["since"]:
                s.count(a["id"], None, None)
            continue
        vals = values(st, a, data, now)
        got = [rules.judge(c, vals, now) for c in a["clauses"]]
        n = rules.step(a["clauses"], got, a["hold"], _at(a["since"]), _at(a["seen"]), now)
        if n["met"]:
            if s.came_true(a["id"], now, [g["text"] for g in got]):
                out.append(s.get(a["id"]))
        elif (n["since"], n["seen"]) != (_at(a["since"]), _at(a["seen"])):
            s.count(a["id"], n["since"], n["seen"])
    return out


def _at(x: str | None) -> datetime | None:
    return datetime.fromisoformat(x) if x else None


def message_of(a: dict, t: dict | None) -> dict:
    """What the phone says: the condition, what it read, and that a change is ready."""
    said = "; ".join(a["met"] or [])
    plan = f"You planned: {a['plan']['name']}. It is ready on the PC." if a["plan"] else ""
    return {"id": a["id"], "trade": str(t["id"]) if t else None, "title": f"{a['trade_name'] or a['symbol']}: {rules.sentence(a['clauses'], a['symbol'])}"[:160],
            "text": " ".join(x for x in (f"{said[:1].upper()}{said[1:]}." if said else "", plan, a["note"] or "") if x)[:400], "any_time": a["any_time"]}


# ------------------------------------------------------------------ what the page shows
def shown(st, a: dict, data: dict | None, now: datetime) -> dict:
    t = find(data, a["trade_key"])
    gone = bool(a["trade_key"] and data and t is None)
    vals = {} if gone else values(st, a, data, now, live=False)
    judged = [rules.judge(c, vals, now) for c in a["clauses"]]
    iv = _iv(t) if t else (((st.extras.get("stocks") or {}).get("models") or {}).get(a["symbol"]) or {}).get("iv")
    return {**{k: a[k] for k in ("id", "symbol", "account", "trade_name", "clauses", "hold", "any_time", "note", "status", "since", "met_at", "met", "created")},
            "trade": str(t["id"]) if t else None, "gone": gone, "say": rules.sentence(a["clauses"], a["symbol"]),
            "rows": [{**c, "say": rules.words(c, a["symbol"]), **g} for c, g in zip(a["clauses"], judged)],
            "plan": a["plan"] and {**{k: a["plan"].get(k) for k in ("name", "lots", "legs")}, "changed": bool(t and a["plan"].get("base") is not None and a["plan"]["base"] != legs_of(t))},
            "spot": (vals.get("price") or {}).get("v"), "iv": iv, "marks": marks(t, now) if t and M.ok(t.get("spot")) else []}


def came_true(st) -> int:
    """How many wait for him: the count on the Book tab."""
    return len(store_of(st).all(bool((_book(st) or {}).get("demo")), "met"))


def _iv(t: dict) -> float | None:
    ivs = [v for x in t["legs"] if M.ok(v := (x.get("mark") or {}).get("iv")) and 0.03 < v < 3]
    return sum(ivs) / len(ivs) if ivs else None


def view(st) -> dict:
    from trading_hub.phone import alerts as PA  # noqa: N812
    from trading_hub.phone.service import cfg as phone_cfg
    data = _book(st)
    now, demo = book_now(data), bool((data or {}).get("demo"))
    c = PA.cfg()
    phone = "off" if not phone_cfg()["enabled"] or not c["on"] else "none" if not PA.phones() else "muted" if not c["own"] else "on"
    order = {"met": 0, "on": 1, "off": 2, "done": 3}
    rows = sorted((shown(st, a, data, now) for a in store_of(st).all(demo)), key=lambda a: (order[a["status"]], -a["id"]))
    return {"status": "ok", "alerts": rows, "demo": demo, "today": clock.us_date(now).isoformat(), "session": clock.session_phase(now) in SESSION, "look": dict(status), "phone": {"state": phone, "from": c["from"], "to": c["to"]}}


# ------------------------------------------------------------------ the loop
async def once(st) -> None:
    from trading_hub.phone import alerts as PA  # noqa: N812
    on = await asyncio.to_thread(store_of(st).all, False, "on")
    now = clock.now_et()
    if on:
        need, ib = wanted(on), st.tws.ib if st.tws and st.tws.status.connected else None
        status["why"] = None
        if need and clock.session_phase(now) in SESSION:
            if ib is None:
                status["why"] = "TWS is not connected"
            else:
                st.extras["own_spots"] = await asyncio.wait_for(read_spots(ib, need), 30)
        for a in await asyncio.to_thread(look, st):
            await asyncio.to_thread(PA.own_note, message_of(a, find(_book(st), a["trade_key"])))
        status["last_look"] = clock.now_et().isoformat(timespec="seconds")
    await asyncio.to_thread(PA.own_send)


async def loop() -> None:
    await asyncio.sleep(90)
    await asyncio.to_thread(store_of(state.get()).sweep)
    while True:
        try:
            await once(state.get())
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the loop must keep going
            log.exception("own alerts: round failed")
        await asyncio.sleep(EVERY_S)
