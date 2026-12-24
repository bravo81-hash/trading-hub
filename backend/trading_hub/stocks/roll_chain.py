"""The option prices behind one roll decision (24 Dec 2026).

Find ideas reads about a dozen strikes per expiry, picked by delta, so the very call he was short was often not among them
and the roll page had nothing to say. This reads one held trade: its own legs, always, and the strikes and expiries it could
be rolled to. TWS over the shared read-only connection, else Yahoo's delayed chain; both say which. Read-only: no orders.
"""
from __future__ import annotations

from datetime import date

from trading_hub.core import calendar, clock

from . import options_data as OD  # noqa: N812
from .options_math import bs_price

# Days to expiry worth looking at, and the deltas whose strikes are read, per shape (judgement; the cards' own bands sit inside)
DAYS = {"diagonal": (7, 60), "short_put": (14, 60), "put_spread": (14, 60), "zebra": (45, 110), "call_spread": (45, 110)}
DELTAS = {"diagonal": (.80, .72, .65, .58, .50, .42, .35, .28, .22, .16), "short_put": (.50, .42, .35, .30, .25, .20, .15, .10),
          "put_spread": (.45, .37, .30, .25, .20, .15), "zebra": (.85, .78, .70, .62, .55, .48, .40), "call_spread": (.75, .67, .60, .52, .45, .37)}
MAX_EXPIRIES = 6
LONG_GAP = 7        # the long call must outlive the new short call by at least this many days
FRESH_MIN = 3       # minutes in the session after which the screen reads the prices again


def key(expiry, strike, right) -> tuple[str, float, str]:
    e = str(expiry).replace("-", "")[:8]
    return f"{e[:4]}-{e[4:6]}-{e[6:]}", round(float(strike), 3), str(right).upper()[:1]


def pick_expiries(listed: list[str], kind: str, short_exp: str, long_exp: str | None, today: date) -> list[str]:
    """Up to MAX_EXPIRIES later expiries (ISO): the monthlies first, since they trade best, then the nearest others."""
    lo, hi = DAYS[kind]
    out = []
    for e in sorted({key(x, 0, "C")[0] for x in listed}):
        d = date.fromisoformat(e)
        if e > short_exp and lo <= (d - today).days <= hi and (long_exp is None or (date.fromisoformat(long_exp) - d).days >= LONG_GAP):
            out.append(e)
    monthly = [e for e in out if (d := date.fromisoformat(e)) == calendar.monthly_settlement(d.year, d.month)]
    keep = set(monthly[:MAX_EXPIRIES])
    for e in out:
        if len(keep) >= MAX_EXPIRIES:
            break
        keep.add(e)
    return sorted(keep)


def pick_strikes(listed: list[float], kind: str, spot: float, iv: float, dte: int, always: list[float], width: float | None) -> list[float]:
    """The listed strikes nearest the shape's deltas, round ones first (they exist on every expiry), with `always` in it.
    `width`: a spread's other leg is read too, so the same width can be sold again."""
    right_is_put = kind in ("short_put", "put_spread")
    ks = sorted({float(k) for k in listed})
    if not ks:
        return sorted(set(always))
    out = {float(k) for k in always}
    for d in DELTAS[kind]:
        want = OD._strike_for_delta(spot, 1 - d if right_is_put else d, iv, max(dte, 1) / 365, 0.04)
        near = [k for k in ks if abs(k - want) <= 0.012 * spot] or [min(ks, key=lambda k: abs(k - want))]
        k = min(near, key=lambda x: (OD._roundness(x), abs(x - want)))
        out.add(k)
        if width:
            out.add(min(ks, key=lambda x: abs(x - (k - width if right_is_put else k + width))))
    return sorted(out)


def _quote(bid, ask, last, iv, delta, right, k, spot, dte, live: bool, settings: dict) -> dict:
    greeks = {"iv": iv, "delta": delta} if delta is not None else None
    r = OD.norm_row(k, bid, ask, last, right, spot, dte, settings, iv_hint=iv, greeks=greeks)
    return {"bid": r["bid"] if r["two_sided"] else None, "ask": r["ask"] if r["two_sided"] else None,
            "mid": r["mid"] if r["two_sided"] else None, "iv": r["iv"], "delta": r["delta"], "live": live}


def _shell(ticker: str, spot: float, source: str, now) -> dict:
    return {"ticker": ticker, "spot": round(float(spot), 4), "source": source, "expiries": [], "strikes": [], "quotes": {},
            "fetched_at": clock.now_et(now).isoformat(timespec="seconds")}


def _plan(kind: str, legs: list[dict], listed_e: list[str], today: date) -> tuple[list[str], str]:
    """(expiries to read, the right they are for). Every leg he holds is read whatever this says."""
    short = next(x for x in legs if x["qty"] < 0)
    long_exp = next((x["expiry"] for x in legs if x["qty"] > 0), None) if kind == "diagonal" else None
    return pick_expiries(listed_e, kind, short["expiry"], long_exp, today), short["right"]


def _ask(kind: str, legs: list[dict], expiries: list[str], listed_k: list[float], spot: float, iv: float, today: date) -> list[float]:
    short = next(x for x in legs if x["qty"] < 0)
    width = abs(short["strike"] - next(x["strike"] for x in legs if x["qty"] > 0)) if kind in ("put_spread", "call_spread") else None
    dte = (date.fromisoformat(expiries[len(expiries) // 2]) - today).days if expiries else 30
    floor = next(x["strike"] for x in legs if x["qty"] > 0) if kind == "diagonal" else 0.0     # a diagonal's short sits above its long
    return [k for k in pick_strikes(listed_k, kind, spot, iv, dte, [short["strike"]], width) if k > floor]


async def read_tws(tws, ticker: str, kind: str, legs: list[dict], iv: float, settings: dict, now=None) -> dict:
    """Live quotes and IBKR's own delta and volatility. Raises when TWS can't answer; the caller falls back to Yahoo."""
    from trading_hub.market.chain import TwsChain
    c = TwsChain(tws)
    sym, today = ticker.replace("-", " ").replace(".", " "), clock.us_date(now)
    spot, params = await c.index_spot_and_params(sym, "SMART")
    plain = sym.replace(" ", "")
    mine = [p for p in params if p["trading_class"] == plain] or params     # an adjusted class (2PANW) is another contract
    if not mine:
        raise LookupError(f"TWS lists no options for {ticker}")
    par = max(mine, key=lambda p: len(p["expirations"]))
    expiries, right = _plan(kind, legs, par["expirations"], today)
    strikes = _ask(kind, legs, expiries, par["strikes"], spot, iv, today)
    cls = par["trading_class"]
    grid = [(e.replace("-", ""), k, right, cls) for e in expiries for k in strikes]
    grid += [g for x in legs if (g := (x["expiry"].replace("-", ""), float(x["strike"]), x["right"], cls)) not in grid]
    rows = await c.quotes(sym, grid)
    out = _shell(ticker, spot, "tws", now)
    live = bool(c.live.get(sym))
    for r in rows:
        k = key(r["expiry"], r["strike"], r["right"])
        dte = (date.fromisoformat(k[0]) - today).days
        out["quotes"][k] = {**_quote(r["bid"], r["ask"], None, r["ib_iv"], r["delta"], k[2], k[1], spot, dte, live and r.get("mdt") in (1, None), settings), "mdt": r.get("mdt")}
    if not any(q["mid"] is not None for q in out["quotes"].values()):
        raise RuntimeError("TWS sent no bid and ask for any of these options")
    return {**out, "expiries": expiries, "strikes": strikes}


def read_yahoo(ticker: str, kind: str, legs: list[dict], iv: float, settings: dict, now=None, yf_module=None) -> dict:
    """The same from Yahoo: free, about 15 minutes late."""
    if yf_module is None:
        import yfinance as yf_module  # noqa: WPS433
    tk, today = yf_module.Ticker(ticker.replace(".", "-")), clock.us_date(now)
    spot = OD._num(tk.fast_info["last_price"])
    if not spot:
        raise ValueError(f"{ticker}: no price from Yahoo")
    expiries, right = _plan(kind, legs, list(tk.options or []), today)
    chains = {e: tk.option_chain(e) for e in sorted({*expiries, *(x["expiry"] for x in legs)}) if e in set(tk.options or [])}
    side = {e: (c.calls if right == "C" else c.puts).to_dict("records") for e, c in chains.items()}
    strikes = _ask(kind, legs, expiries, [r["strike"] for e in expiries for r in side.get(e, [])], spot, iv, today)
    out, want = _shell(ticker, spot, "yahoo", now), {key(x["expiry"], x["strike"], x["right"]) for x in legs}
    for e, rows in side.items():
        for r in rows:
            k = key(e, r["strike"], right)
            if (e in expiries and k[1] in strikes) or k in want:
                out["quotes"][k] = _quote(r.get("bid"), r.get("ask"), r.get("lastPrice"), r.get("impliedVolatility"), None, right, k[1], spot,
                                          (date.fromisoformat(e) - today).days, False, settings)
    return {**out, "expiries": expiries, "strikes": strikes}


def demo(ticker: str, kind: str, legs: list[dict], spot: float, iv: float, settings: dict, now=None) -> dict:
    """Model prices for the demo book, labelled as such: never staged."""
    from datetime import timedelta
    today = clock.us_date(now)
    fridays = [(today + timedelta(days=i)).isoformat() for i in range(120) if (today + timedelta(days=i)).weekday() == 4]
    step = 1.0 if spot < 100 else 2.5 if spot < 250 else 5.0 if spot < 600 else 10.0
    listed = [round(step * i, 2) for i in range(int(0.6 * spot / step), int(1.4 * spot / step) + 1)]
    expiries, right = _plan(kind, legs, fridays, today)
    strikes = _ask(kind, legs, expiries, listed, spot, iv, today)
    out = _shell(ticker, spot, "demo", now)
    for k in {*(key(e, s, right) for e in expiries for s in strikes), *(key(x["expiry"], x["strike"], x["right"]) for x in legs)}:
        dte = max((date.fromisoformat(k[0]) - today).days, 0)
        vol = iv * (1 + 0.35 * max(0.0, 1 - k[1] / spot))
        px = bs_price(spot, k[1], max(dte, 0.5) / 365, 0.04, vol, k[2])
        half = max(0.02, 0.012 * px)
        out["quotes"][k] = _quote(max(round(px - half, 2), 0.01), round(px + half, 2), None, vol, None, k[2], k[1], spot, dte, False, settings)
    return {**out, "expiries": expiries, "strikes": strikes}


def age_min(chain: dict | None, now=None) -> float | None:
    from datetime import datetime
    if not chain:
        return None
    return (clock.now_et(now) - datetime.fromisoformat(chain["fetched_at"])).total_seconds() / 60
