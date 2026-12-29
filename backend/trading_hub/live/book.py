"""His trades priced with the live feed (C30). A trade's options are taken together or not at all: half of them new and half five minutes
old make a P&L that never was. What the feed doesn't have stays as the book has it, with the book's own time."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from trading_hub.risk import model as M  # noqa: N812
from trading_hub.risk.feed import _quote, price_of

from .feed import Feed, option_key

NOW_S = 3.0          # read this recently = live
OLD_S = 120.0        # older than this the book's own reading is used
APART_S = 30.0       # the options of one trade read further apart than this don't make one P&L
SPOT_OFF = 0.01      # the ticker's own price is used while it is this near to the one TWS priced the options with


def _legs(t: dict, options: dict, now: datetime) -> list[dict] | None:
    """The live reading behind each option of a trade, or None when one is missing or too old."""
    got = [options.get(option_key(lg.get("root") or t["underlying"], lg["right"], lg["strike"], lg["expiry"])) for lg in t.get("legs") or []]
    if not got or any(g is None or lg.get("gone") for g, lg in zip(got, t["legs"])):
        return None
    ats = [g["at"] for g in got]
    if now - min(ats) > timedelta(seconds=OLD_S) or max(ats) - min(ats) > timedelta(seconds=APART_S):
        return None
    return got


def _mark(g: dict, was: dict | None) -> dict:
    mid, src = price_of(g)
    iv = g.get("iv")
    return {"mid": mid if M.ok(mid) and mid >= 0 else None, "iv": iv if M.ok(iv) else (was or {}).get("iv"), "quote": _quote(g), "src": src}


def spot(t: dict, got: list[dict], quotes: dict, now: datetime) -> float | None:
    """The ticker's streamed price, so that every trade on it and the line on top say the same; else the one TWS priced the options with."""
    und = next((g["und_price"] for g in sorted(got, key=lambda g: g["at"], reverse=True) if M.ok(g.get("und_price")) and g["und_price"] > 0), None)
    q = quotes.get(t["underlying"])
    if q and now - q["at"] <= timedelta(seconds=NOW_S) and (und is None or abs(q["px"] / und - 1) <= SPOT_OFF):
        return q["px"]
    return und if und is not None else t.get("spot")


def priced(t: dict, feed: Feed, as_of: str | None, now: datetime) -> tuple[dict, datetime | None]:
    """(the trade with live prices, when the oldest of them was read), or the trade as the book has it and None."""
    got = _legs(t, feed.options, now)
    if got is None:
        return t, None
    at = min(g["at"] for g in got)
    if as_of and at < datetime.fromisoformat(as_of):
        return t, None
    legs = [{**lg, "mark": _mark(g, lg.get("mark"))} for lg, g in zip(t["legs"], got)]
    if any(lg["mark"]["mid"] is None for lg in legs):
        return t, None
    return {**t, "spot": spot(t, got, feed.quotes, now), "legs": legs}, at


def is_live(at: datetime | None, now: datetime) -> bool:
    return at is not None and now - at <= timedelta(seconds=NOW_S)


_kept: dict[str, tuple[Any, dict]] = {}


def row(t: dict, feed: Feed, as_of: str | None, now: datetime) -> dict:
    """One trade's figures for the tables: the same sums as the risk graph's own."""
    new, at = priced(t, feed, as_of, now)
    stamp = (id(t), at, new.get("spot") if at else None, now.replace(second=0, microsecond=0))
    had = _kept.get(str(t.get("id")))
    if had is None or had[0] != stamp:
        p = M.prep(new, now)
        good = p["priced"] and p["basis"] != "partial"
        g = M.greeks(p, now) if p["priced"] else {}
        had = _kept[str(t.get("id"))] = (stamp, {"spot": p.get("spot"), "pnl": round(p["pnl_now"], 2) if good else None, "pct": p.get("total_pct") if good else None,
                                                 **{k: g.get(k) for k in ("delta", "gamma", "theta", "vega", "dollar_delta_1pct")}})
    return {**had[1], "at": at.isoformat() if at else as_of, "live": is_live(at, now)}


def rows(data: dict, feed: Feed, now: datetime) -> dict[str, dict]:
    out = {str(t["id"]): row(t, feed, data.get("as_of"), now) for t in data["trades"]}
    for i in [i for i in _kept if i not in out]:
        _kept.pop(i, None)
    return out


def trades(data: dict, feed: Feed | None, ids, now: datetime) -> tuple[list[dict], dict]:
    """(the book's trades with the ones in `ids` on live prices, {live, at} of those): `at` is the oldest price among them."""
    if feed is None or data.get("demo"):
        return data["trades"], {}
    want, out, ats = set(ids), [], []
    for t in data["trades"]:
        if str(t.get("id")) in want:
            t, at = priced(t, feed, data.get("as_of"), now)
            ats.append(at)
        out.append(t)
    if not ats or any(at is None for at in ats):
        return out, {"live": False, "live_at": data.get("as_of")}
    return out, {"live": is_live(min(ats), now), "live_at": min(ats).isoformat()}


def marks(data: dict, old: list[dict], feed: Feed, now: datetime) -> tuple[list[dict], datetime | None]:
    """IBKR's marks of the last whole read, with the options of every trade the feed has read since brought up to date. The time is that of the oldest
    price among them, None when some are still from the whole read. An option in a trade that can't be renewed as a whole keeps its old mark."""
    from trading_hub.risk import inputs
    as_of = datetime.fromisoformat(data["as_of"]) if data.get("as_of") else None
    new: dict[tuple, dict] = {}
    held_back: set[tuple] = set()
    for t in inputs.everything(data):
        keys = [option_key(lg.get("root") or t["underlying"], lg["right"], lg["strike"], lg["expiry"]) for lg in t["legs"]]
        got = _legs(t, feed.options, now)
        if got is None or (as_of and min(g["at"] for g in got) < as_of):
            held_back |= set(keys)
        else:
            new |= dict(zip(keys, got))
    out, ats = [], []
    for m in old:
        k = option_key(m["tradingClass"], m["right"], m["strike"], m["expiry"])
        g = new.get(k) if k not in held_back else None
        mk = _mark(g, m) if g else None
        if not mk or mk["mid"] is None:
            out.append(m)
            continue
        und = g.get("und_price")
        ats.append(g["at"])
        out.append({**m, "mid": mk["mid"], "iv": mk["iv"], "quote": mk["quote"], "price_src": mk["src"], "spot": und if M.ok(und) and und > 0 else m["spot"]})
    return out, (min(ats) if ats and len(ats) == len(old) else None)

