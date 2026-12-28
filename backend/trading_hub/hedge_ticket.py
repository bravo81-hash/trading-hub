"""Hedges on Stage (C27, 29 Dec 2026, Bhavik: "for hedges, I need staging, too").

Two kinds of hedge go to Stage from the Hedge finder and Exposure & hedge:
- Options. SPX from ten XSP up (source `index`), else SPY (source `stocks`): the tickets every other trade uses, with strategy "hedge".
  Their legs are looked up in the option chain first, so a strike or an expiry that isn't listed is moved to the nearest one, and he is told.
- MES and ES futures, SPY and SH shares: source `hedge`, one leg {qty: 1 or -1, sec: "FUT" | "STK", expiry: "YYYYMM" | ""}, sized by the
  ticket's quantity. The contract month is worked out here, never taken from the request.
Prices are read here on their own and kept in `st.extras["hedge_quotes"]`; `ticket_prices` looks them up again for the check and the ticket.
Read-only: no order code here. The staging process places the ticket, transmit off, as for every other one.
"""
from __future__ import annotations

import asyncio
import calendar as cal
import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from trading_hub.core import clock, smsf
from trading_hub.core.lines import Lines
from trading_hub.core.tws import answer

log = logging.getLogger(__name__)
STRATEGY = "hedge"
WAIT_S = 8.0            # longest wait for a bid and an ask
ROLL_DAYS = 7           # in its last week the next quarter is used


@dataclass(frozen=True)
class Plain:
    """A hedge that is no option. `mult`: US$ per point, `tick`: the step its price moves in, `most`: the largest ticket."""
    sec: str
    exchange: str
    mult: float
    tick: float
    most: int
    many: str


PLAIN = {"MES": Plain("FUT", "CME", 5.0, 0.25, 50, "MES futures"), "ES": Plain("FUT", "CME", 50.0, 0.25, 20, "ES futures"),
         "SPY": Plain("STK", "SMART", 1.0, 0.01, 10_000, "SPY shares"), "SH": Plain("STK", "SMART", 1.0, 0.01, 10_000, "SH shares")}


def quarter(today: date) -> str:
    """The quarterly future to use, YYYYMM: the front one, or the next in the week it expires. The page's `hedge.ts quarter` says the same."""
    y, m = today.year, today.month
    while True:
        if m % 3 == 0:
            third = 15 + (4 - date(y, m, 15).weekday()) % 7
            if (date(y, m, third) - today).days > ROLL_DAYS:
                return f"{y}{m:02d}"
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)


def month_name(expiry: str) -> str:
    return f"{cal.month_abbr[int(expiry[4:6])].upper()} {expiry[:4]}"


def leg(symbol: str, side: int, today: date) -> dict:
    p = PLAIN[symbol]
    return {"qty": side, "sec": p.sec, "right": "", "strike": 0.0, "expiry": quarter(today) if p.sec == "FUT" else "", "tradingClass": symbol}


def say(leg_: dict, n: int, limit: float | None = None) -> str:
    sym = leg_["tradingClass"]
    return f"{'BUY' if leg_['qty'] > 0 else 'SELL'} {n:,} {sym}{' ' + month_name(leg_['expiry']) if leg_['expiry'] else ''}" + (f" at {abs(limit):,.2f}" if limit is not None else "")


def is_hedge(t: dict) -> bool:
    """Any hedge, options too: it takes risk off, so the entry verdict and the trade cards have nothing to say about it. The name alone isn't
    enough for options (BUG-166): each order also has to look like one, or a sold strangle called "hedge" would skip them all."""
    if t.get("source") == "hedge":
        return True
    combos = t.get("combos") or []
    return str(t.get("strategy") or "").lower() == STRATEGY and bool(combos) and all(_pays_in_a_big_move(c.get("legs") or []) for c in combos)


def _pays_in_a_big_move(legs: list[dict]) -> bool:
    """All puts or all calls of one expiry, worth something when the market goes far their way: every shape the Hedge finder offers. A sold
    option, a credit spread, a strangle and a calendar are not."""
    try:
        if len({(str(x["right"]).upper()[:1], str(x["expiry"])) for x in legs}) != 1:
            return False
        n, k = sum(float(x["qty"]) for x in legs), sum(float(x["qty"]) * float(x["strike"]) for x in legs)
    except (KeyError, TypeError, ValueError):
        return False
    return k > 0 and n >= 0 if str(legs[0]["right"]).upper()[:1] == "P" else n > 0 or (n == 0 and k < 0)


def on_tick(px: float | None, tick: float) -> float | None:
    return None if px is None else round(round(px / tick) * tick, 2)


def held_row(symbol: str, side: int, px: float | None) -> dict | None:
    """One unit of it the way the book holds shares and futures (risk/feed.holdings), for the book before and after."""
    p = PLAIN[symbol]
    if not px:
        return None
    return {"id": "ticket", "name": symbol, "account": "x", "underlying": "SPX" if p.sec == "FUT" else symbol, "kind": p.sec, "qty": side, "px": px, "usd": side * p.mult * px}


def takes(account: str, symbol: str, side: int, px: float | None) -> tuple[float | None, str]:
    """(US$ one unit takes from the account, how). In the SMSF a share is paid in full."""
    from trading_hub.risk import exposure
    p = PLAIN[symbol]
    if p.sec == "FUT":
        return exposure.MARGIN["MES"] * p.mult / PLAIN["MES"].mult, f"IBKR's overnight margin, {exposure.MARGIN['asof']}"
    if not px:
        return None, "no price for it"
    if smsf.is_smsf(account) and side < 0:
        return 0.0, "it sells what the account holds"
    if smsf.is_smsf(account) or side > 0:
        return px, "its price"
    return px * exposure.SHARE_MARGIN, "what must stand behind shares sold short"


# ------------------------------------------------------------------ prices
async def read(st: Any, symbol: str, now: datetime) -> dict:
    """The price of the hedge itself, now: TWS, else Yahoo (late, and it says so). Kept for ticket_prices."""
    from trading_hub.risk import inputs
    from trading_hub.stocks import data as D  # noqa: N812
    lg, book = leg(symbol, 1, clock.us_date(now)), inputs.current(st) or {}
    if book.get("demo"):
        spx = book.get("spx") or 6000.0
        px = on_tick(spx if PLAIN[symbol].sec == "FUT" else spx / 10 if symbol == "SPY" else 36.0, PLAIN[symbol].tick)
        q = {"bid": px, "ask": px, "mid": px, "source": "demo"}
    else:
        q, why = None, "TWS is not connected"
        if D.reader_from_state(st, asyncio.get_running_loop()) is not None:
            try:
                q = await _tws(st.tws.ib, symbol, lg["expiry"])
                why = "TWS sent no bid and ask"
            except Exception as exc:  # noqa: BLE001 - Yahoo is asked next, and the screen says why
                log.warning("hedge: %s from TWS failed", symbol, exc_info=True)
                why = f"TWS: {exc}"
        if q is None or q["mid"] is None:
            q = await asyncio.to_thread(_yahoo, symbol, lg["expiry"])
            if q is None:
                raise LookupError(f"No price for {symbol}. {why}, and Yahoo had none either")
    q = {**q, "ts": clock.now_et(now).isoformat(timespec="seconds"), "expiry": lg["expiry"]}
    st.extras.setdefault("hedge_quotes", {})[symbol] = q
    return q


async def _tws(ib: Any, symbol: str, expiry: str) -> dict:
    from ib_async import Future, Stock

    from trading_hub.core import quotes
    p = PLAIN[symbol]
    c = Future(symbol, expiry, p.exchange, currency="USD") if p.sec == "FUT" else Stock(symbol, p.exchange, "USD")
    await answer(ib.qualifyContractsAsync(c), symbol)
    if not c.conId:
        raise LookupError(f"TWS doesn't know {symbol} {expiry}".strip())
    ib.reqMarketDataType(2)      # live in session, the last quote otherwise
    with Lines(ib) as lines:
        t, waited = lines.stream(c), 0.0
        while waited < WAIT_S and not (quotes.two_sided(t.bid, t.ask) and t.marketDataType is not None):
            await asyncio.sleep(0.2)
            waited += 0.2
        good = quotes.two_sided(t.bid, t.ask)
        return {"bid": float(t.bid) if good else None, "ask": float(t.ask) if good else None, "mid": on_tick((t.bid + t.ask) / 2, p.tick) if good else None,
                "mdt": t.marketDataType, "source": "tws"}


def _yahoo(symbol: str, expiry: str) -> dict | None:
    """The last price, some 15 minutes late: no bid and ask, so the ticket asks him to look at the limit."""
    import yfinance as yf
    name = f"{symbol}{'HMUZ'[int(expiry[4:6]) // 3 - 1]}{expiry[2:4]}.CME" if expiry else symbol
    try:
        px = float(yf.Ticker(name).fast_info["last_price"])
    except Exception:  # noqa: BLE001 - the caller says there is no price
        log.warning("hedge: %s from Yahoo failed", name, exc_info=True)
        return None
    return {"bid": None, "ask": None, "mid": on_tick(px, PLAIN[symbol].tick), "source": "yahoo"} if px == px and px > 0 else None


def nearest(listed: dict, legs: list[dict], today: date) -> tuple[list[dict], list[str]]:
    """The hedge's legs on contracts the chain lists: (legs, what was moved). `listed`: modeler/chain's {expiry: {cls, strikes}}."""
    out, moved = [], []
    for x in legs:
        want = date.fromisoformat(str(x["expiry"]))
        ahead = [e for e in listed if date.fromisoformat(e) > today]
        if not ahead:
            raise LookupError("no expiry ahead is listed")
        e = min(ahead, key=lambda d: (abs((date.fromisoformat(d) - want).days), d))
        if abs((date.fromisoformat(e) - want).days) > 7:
            raise LookupError(f"nothing listed within a week of {x['expiry']}")
        if e != x["expiry"] and (say_ := f"expiry {x['expiry']} is not listed: {e} used") not in moved:
            moved.append(say_)
        out.append({**x, "expiry": e, "tradingClass": listed[e]["cls"]})
    return out, moved


def on_strikes(listed: dict, legs: list[dict], spot: float) -> tuple[list[dict], list[str]]:
    """Each leg on the nearest strike its expiry lists. Two legs on one strike, or one far off, is no longer the hedge he picked."""
    out, moved = [], []
    for x in legs:
        ks = listed[x["expiry"]]["strikes"]
        k = min(ks, key=lambda s: abs(s - x["strike"])) if ks else None
        if k is None or abs(k - x["strike"]) > 0.02 * spot:
            raise LookupError(f"no strike near {x['strike']:g} is listed for {x['expiry']}")
        if k != x["strike"]:
            moved.append(f"strike {x['strike']:g} is not listed: {k:g} used")
        out.append({**x, "strike": k})
    if len({(x["expiry"], x["strike"], x["right"]) for x in out}) < len(out):
        raise LookupError("two legs land on the same strike there")
    return out, moved
