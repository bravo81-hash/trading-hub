"""The options the modeler works on: one ticker, a few expiries, and any contract he asks for after that.

TWS over the shared read-only connection, else Yahoo's delayed chain, else (demo book) model prices; the reading says which.
A whole TWS chain is thousands of lines and the account has about a hundred, so only the strikes worth looking at are read:
13 per expiry, spread over the deltas, for the expiry in use, plus every leg he picks himself. Read-only: no order code here.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from trading_hub.core import calendar, clock
from trading_hub.stocks import options_data as OD  # noqa: N812
from trading_hub.stocks.options_math import bs_price
from trading_hub.stocks.roll_chain import _quote, key

INDEXES = ("SPX", "RUT")
DELTAS = (.95, .88, .80, .72, .65, .58, .50, .42, .34, .27, .20, .13, .06)     # call deltas; a put at the same strike is one less
OPEN_AT = {"index": (49, 77), "stock": (35, 70)}                              # days to expiry read as soon as a ticker is typed
REACH = (0.45, 1.8)      # listed strikes worth offering, as a share of the price
FRESH_MIN = 3            # minutes in the session after which prices in use are read again
RATE = 0.04


def is_index(ticker: str) -> bool:
    return ticker in INDEXES


def norm(ticker) -> str:
    """The ticker the way tickets name it (BRK.B), with an index's weekly class folded into the index."""
    t = str(ticker or "").strip().upper().replace("-", ".").replace(" ", ".")
    return {"SPXW": "SPX", "RUTW": "RUT"}.get(t, t)


def shell(ticker: str, spot: float, source: str, listed: dict, now: datetime, live: bool = False) -> dict:
    """`listed`: {expiry: {cls, ib, strikes}}. `quotes`: {(expiry, strike, right): quote with its own time}. `strips`: the
    expiries whose usual strikes have been read."""
    return {"ticker": ticker, "spot": round(float(spot), 4), "live": live, "source": source, "listed": listed, "quotes": {}, "strips": {},
            "iv": None, "fetched_at": clock.now_et(now).isoformat(timespec="seconds")}


def dte(expiry: str, today: date) -> int:
    return (date.fromisoformat(expiry) - today).days


def monthly(expiry: str) -> bool:
    d = date.fromisoformat(expiry)
    return d == calendar.monthly_settlement(d.year, d.month)


def pick_expiry(listed, lo: int, hi: int, aim: int, today: date, after: str | None = None, friday: bool = False) -> str | None:
    """The listed expiry nearest `aim` days inside [lo, hi], a monthly first when one is there (they trade best). `friday`:
    the index rule wants the nearest Friday instead, monthly or not."""
    out = [e for e in listed if lo <= dte(e, today) <= hi and (after is None or e > after)]
    if friday:
        out = [e for e in out if date.fromisoformat(e).weekday() == 4] or out
        return min(out, key=lambda e: abs(dte(e, today) - aim), default=None)
    return min(out, key=lambda e: (not monthly(e), abs(dte(e, today) - aim)), default=None)


def near(listed, days: int, today: date) -> str | None:
    """The listed expiry nearest `days` from today, preferring a monthly within ten days of it."""
    ahead = [e for e in listed if dte(e, today) > 0]
    close = [e for e in ahead if monthly(e) and abs(dte(e, today) - days) <= 10]
    return min(close or ahead, key=lambda e: abs(dte(e, today) - days), default=None)


def strip(strikes, spot: float, iv: float, days: int) -> list[float]:
    """The listed strikes nearest DELTAS at this volatility, round ones first: they are the ones that trade."""
    ks = sorted({float(k) for k in strikes})
    out = set()
    for d in DELTAS if ks else ():
        want = OD._strike_for_delta(spot, d, iv, max(days, 1) / 365, RATE)
        close = [k for k in ks if abs(k - want) <= 0.006 * spot] or [min(ks, key=lambda k: abs(k - want))]
        out.add(min(close, key=lambda k: (OD._roundness(k), abs(k - want))))
    return sorted(out)


def _stamp(q: dict, cls: str, now: datetime) -> dict:
    return {**q, "cls": cls, "ts": clock.now_et(now).isoformat(timespec="seconds")}


def missing(chain: dict, wants) -> list[tuple]:
    """The contracts asked for that this reading has never looked up. One TWS had no price for counts as looked up."""
    return [w for w in dict.fromkeys(wants) if w not in chain["quotes"]]


def old(chain: dict, wants, now: datetime) -> list[tuple]:
    """The contracts whose price should be read again: minutes old while the market is open, else from before the last close."""
    if chain["source"] == "demo":
        return []
    out, rth = [], calendar.is_rth(now, index_options=is_index(chain["ticker"]))
    for w in dict.fromkeys(wants):
        q = chain["quotes"].get(w)
        if q is None:
            continue
        age = (clock.now_et(now) - datetime.fromisoformat(q["ts"])).total_seconds() / 60
        if (age > FRESH_MIN) if rth else clock.chain_age(q["ts"], now)["stale"]:
            out.append(w)
    return out


def wants_of(chain: dict, expiry: str, now: datetime) -> list[tuple]:
    """Both rights of one expiry's usual strikes."""
    got = chain["listed"][expiry]
    ks = chain["strips"].get(expiry) or strip(got["strikes"], chain["spot"], chain["iv"] or 0.3, dte(expiry, clock.us_date(now)))
    return [key(expiry, k, r) for k in ks for r in ("C", "P")]


def atm_iv(chain: dict, expiry: str) -> float | None:
    """The volatility the at-the-money call and put of an expiry are priced at, as this reading has it."""
    rows = [(abs(k - chain["spot"]), q["iv"]) for (e, k, _), q in chain["quotes"].items() if e == expiry and q["iv"] and q["mid"] is not None]
    if not rows:
        return None
    best = min(d for d, _ in rows)
    vals = [iv for d, iv in rows if d == best]
    return sum(vals) / len(vals)


# ------------------------------------------------------------------ TWS
async def open_tws(tws, ticker: str, settings: dict, now: datetime) -> dict:
    """The price, every listed expiry and strike, and the first volatility. Raises when TWS can't answer."""
    from trading_hub.market.chain import TwsChain
    c, sym = TwsChain(tws), ticker.replace(".", " ")
    if is_index(ticker):
        spot, params = await c.option_params_for(sym)
        listed = {key(e, 0, "C")[0]: {"cls": cls, "ib": ib, "strikes": ks} for e, (cls, ks, ib) in params.items()}
    else:
        spot, params = await c.index_spot_and_params(sym, "SMART")
        plain = sym.replace(" ", "")
        mine = [p for p in params if p["trading_class"] == plain]       # an adjusted class (2PANW) is another contract
        listed = {key(e, 0, "C")[0]: {"cls": p["trading_class"], "ib": e, "strikes": sorted(p["strikes"])} for p in mine for e in p["expirations"]}
    if not spot:
        raise LookupError(f"no price for {ticker}")
    listed = _reachable(listed, spot, now)
    if not listed:
        raise LookupError(f"TWS lists no options for {ticker}")
    out = shell(ticker, spot, "tws", listed, now, bool(c.live.get(sym)))
    first = near(listed, OPEN_AT["index" if is_index(ticker) else "stock"][0], clock.us_date(now))
    k = min(listed[first]["strikes"], key=lambda x: (abs(x - spot) > 0.01 * spot, OD._roundness(x), abs(x - spot)))
    await add_tws(tws, out, [key(first, k, "C"), key(first, k, "P")], settings, now, again=False)
    out["iv"] = atm_iv(out, first)
    return out


async def add_tws(tws, chain: dict, wants: list[tuple], settings: dict, now: datetime, again: bool = True) -> None:
    """Read these contracts into the chain. `again`: read the price of the stock or index again too, so both are of one moment."""
    from trading_hub.market.chain import TwsChain
    c, sym, today = TwsChain(tws), chain["ticker"].replace(".", " "), clock.us_date(now)
    if again and (px := await c.level(sym)):
        chain.update(spot=round(float(px), 4), live=bool(c.live.get(sym)), fetched_at=clock.now_et(now).isoformat(timespec="seconds"))
    ask, back = [], {}
    for e, k, r in wants:
        if (got := chain["listed"].get(e)) is None:
            chain["quotes"][(e, k, r)] = _stamp(_none(), "", now)
            continue
        ask.append((got["ib"], k, r, got["cls"]))
        back[(got["ib"], got["cls"])] = e
    rows = await c.quotes(sym, ask) if ask else []
    for r in rows:
        e = back.get((r["expiry"], r["trading_class"])) or key(r["expiry"], 0, "C")[0]
        k = key(e, r["strike"], r["right"])
        q = _quote(r["bid"], r["ask"], None, r["ib_iv"], r["delta"], k[2], k[1], chain["spot"], dte(e, today), chain["live"] and r.get("mdt") in (1, None), settings)
        chain["quotes"][k] = _stamp({**q, "mdt": r.get("mdt")}, r["trading_class"], now)
    for w in wants:        # asked for and not answered: TWS has no such contract
        chain["quotes"].setdefault(w, _stamp(_none(), (chain["listed"].get(w[0]) or {}).get("cls", ""), now))


def _none() -> dict:
    return {"bid": None, "ask": None, "mid": None, "iv": None, "delta": None, "live": False}


def _reachable(listed: dict, spot: float, now: datetime) -> dict:
    today, out = clock.us_date(now), {}
    for e, v in sorted(listed.items()):
        ks = [k for k in v["strikes"] if REACH[0] * spot <= k <= REACH[1] * spot]
        if ks and dte(e, today) >= 0:
            out[e] = {**v, "strikes": ks}
    return out


# ------------------------------------------------------------------ Yahoo
def open_yahoo(ticker: str, now: datetime, yf_module=None) -> dict:
    """Price and expiries, about 15 minutes late. An expiry's strikes come with its prices (add_yahoo)."""
    tk = _ticker(ticker, yf_module)
    spot = OD._num(tk.fast_info["last_price"])
    if not spot:
        raise LookupError(f"{ticker}: no price from Yahoo")
    today = clock.us_date(now)
    listed = {e: {"cls": ticker if not is_index(ticker) or monthly(e) else f"{ticker}W", "ib": e.replace("-", ""), "strikes": []}
              for e in (tk.options or []) if dte(e, today) >= 0}
    if not listed:
        raise LookupError(f"Yahoo lists no options for {ticker}")
    out = shell(ticker, spot, "yahoo", listed, now)
    first = near(listed, OPEN_AT["index" if is_index(ticker) else "stock"][0], today)
    add_yahoo(out, [first], {}, now, yf_module, again=False)
    out["iv"] = atm_iv(out, first)
    return out


def _ticker(ticker: str, yf_module):
    if yf_module is None:
        import yfinance as yf_module  # noqa: WPS433
    return yf_module.Ticker(OD.YAHOO_INDEX.get(ticker) or ticker.replace(".", "-"))


def add_yahoo(chain: dict, expiries: list[str], settings: dict, now: datetime, yf_module=None, again: bool = True) -> None:
    """Every strike of these expiries: Yahoo sends an expiry whole. `again`: read the price of the stock or index again too, so options of
    the afternoon are never set against the morning's price."""
    tk, today = _ticker(chain["ticker"], yf_module), clock.us_date(now)
    if again:
        if not (px := OD._num(tk.fast_info["last_price"])):
            raise LookupError(f"{chain['ticker']}: no price from Yahoo")
        chain.update(spot=px, fetched_at=clock.now_et(now).isoformat(timespec="seconds"))
    spot = chain["spot"]
    for e in expiries:
        got = chain["listed"].get(e)
        if got is None:
            continue
        oc, ks = tk.option_chain(e), set()
        for right, frame in (("C", oc.calls), ("P", oc.puts)):
            for r in frame.to_dict("records"):
                k = float(r["strike"])
                if not REACH[0] * spot <= k <= REACH[1] * spot or not _class_is(r.get("contractSymbol"), got["cls"]):
                    continue
                ks.add(k)
                q = _quote(r.get("bid"), r.get("ask"), r.get("lastPrice"), r.get("impliedVolatility"), None, right, k, spot, dte(e, today), False, settings)
                chain["quotes"][key(e, k, right)] = _stamp(q, got["cls"], now)
        got["strikes"] = sorted(ks)


def _class_is(symbol, cls: str) -> bool:
    """Yahoo mixes SPX and SPXW on one date: 'SPXW261218C05000000' starts with its class, then six digits."""
    s = str(symbol or "")
    return not s or s[:-15] == cls.replace(".", "") or len(s) < 16


# ------------------------------------------------------------------ demo
def open_demo(ticker: str, spot: float, iv: float, now: datetime) -> dict:
    today = clock.us_date(now)
    days = [today + timedelta(days=i) for i in range(1, 560)]
    fridays = [d for d in days if d.weekday() == 4 and ((d - today).days < 75 or calendar.third_friday(d.year, d.month) == d)]
    step = 25.0 if ticker == "SPX" else 10.0 if ticker == "RUT" else 1.0 if spot < 100 else 2.5 if spot < 250 else 5.0 if spot < 600 else 10.0
    ks = [round(step * i, 2) for i in range(math.ceil(REACH[0] * spot / step), int(REACH[1] * spot / step) + 1)]
    listed = {}
    for d in fridays:
        e = calendar.monthly_settlement(d.year, d.month) if calendar.third_friday(d.year, d.month) == d else d
        listed[e.isoformat()] = {"cls": ticker if not is_index(ticker) or monthly(e.isoformat()) else f"{ticker}W", "ib": f"{e:%Y%m%d}", "strikes": ks}
    return {**shell(ticker, spot, "demo", listed, now), "iv": iv}


def add_demo(chain: dict, wants: list[tuple], settings: dict, now: datetime) -> None:
    today, spot, iv = clock.us_date(now), chain["spot"], chain["iv"]
    for e, k, r in wants:
        days = max(dte(e, today), 0)
        vol = iv * (1 + 0.6 * max(0.0, 1 - k / spot) - 0.15 * max(0.0, k / spot - 1))
        px = bs_price(spot, k, max(days, 0.5) / 365, RATE, vol, r)
        half = max(0.02, 0.012 * px)
        q = _quote(max(round(px - half, 2), 0.01), round(px + half, 2), None, vol, None, r, k, spot, days, False, settings)
        chain["quotes"][(e, k, r)] = _stamp(q, (chain["listed"].get(e) or {}).get("cls", chain["ticker"]), now)
