"""Where a Stage ticket's prices come from, read from what the hub itself has saved, never from the request (23 Dec 2026).

A screen says "live chain" from its own row, and a request can say anything. So the server looks every leg up again: in the
SPX/RUT and FLY chains for Index, in the last Find ideas run, ticker check or Manage reading for Stocks, in IBKR's marks for a close.
`tickets.price_problem` refuses a new trade on the answer; a close is only warned about. Read-only: no order code here.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub import hedge_ticket
from trading_hub.core import calendar, clock, quotes
from trading_hub.index import conflicts as clash

UNSAID = "TWS didn't say whether this quote is live"
NONE = "none"      # no real quote for every leg: never staged as a new trade


def _exp(e) -> str:
    return str(e or "").replace("-", "")[:8]


def _when(ts: str | None) -> str:
    return clock.et_and_melbourne(ts)["et"] if ts else "at an unknown time"


def _legs(body: dict, sym: str) -> list[tuple]:
    """(class, settlement date, right, strike) for every leg, in the ticket's order."""
    out = []
    for lg in (lg for c in body.get("combos") or [] for lg in c.get("legs") or []):
        cls = str(lg.get("tradingClass") or sym).upper()
        out.append((cls, clash.settle_expiry(cls, _exp(lg["expiry"])), str(lg["right"]).upper()[:1], round(float(lg["strike"]), 2)))
    return out


def _say(k: tuple) -> str:
    if not k[2]:
        return k[0]          # a future or a share
    return f"{k[3]:g}{k[2]} {k[1][:4]}-{k[1][4:6]}-{k[1][6:]}"


def _closed(ts: str | None) -> bool:
    """An index chain read while index options did not trade: wide night quotes, not the session's last ones (BUG-241, BUG-243)."""
    return bool(ts) and not calendar.is_rth(datetime.fromisoformat(ts), index_options=True)


def _found(source: str, ts: str | None, name: str, keys: list[tuple], quoted: dict, closed: bool = False) -> dict:
    """The record kept on the ticket. `weak`: legs without a bid and an ask, so the mid behind the limit is a guess. `closed`: see `_closed`."""
    rows = [quoted[k] for k in keys]
    late = [quotes.not_live(r) or (None if quotes.data_type(r) else UNSAID) if source == "tws" else None for r in rows]
    shut, weak = not calendar.is_rth(clock.now_et(), index_options=True), []
    for k, r, w in zip(keys, rows, late):
        if not quotes.two_sided(r.get("bid"), r.get("ask")):
            weak.append(f"{_say(k)}: no bid and ask")
        elif closed:
            weak.append(f"{_say(k)}: quoted with the market closed")
        elif w and not (shut and w == "frozen"):       # after the close TWS's frozen quote is the last one there was
            weak.append(f"{_say(k)}: {w}" if w == UNSAID else f"{_say(k)}: {w} quote")
    said = f"{name} read {_when(ts)}" + (", with the market closed" if closed else ", the last quotes before the close" if shut and "frozen" in late else "")
    return {"source": source, "ts": ts, "text": said, "legs": [{f: r.get(f) for f in ("bid", "ask", "mid")} for r in rows], "weak": weak}


def _newest(hits: list[dict], none: str) -> dict:
    return max(hits, key=lambda h: h["ts"] or "", default=None) or {"source": NONE, "ts": None, "text": none, "legs": [], "weak": []}


def _iso(ts) -> str | None:
    """ET with its offset, so two times can be compared as text. None when it can't be read."""
    try:
        t = datetime.fromisoformat(str(ts))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=clock.ET)).astimezone(clock.ET).isoformat(timespec="seconds")


def _index(st, sym: str, keys: list[tuple]) -> dict:
    from trading_hub.index import a14, board
    from trading_hub.index import service as S
    from trading_hub.index.fly import live
    store, hits = S.store_of(st), []
    blob = a14.load_chain(store)
    rows = ((blob or {}).get("symbols") or {}).get(sym, {}).get("rows") or []
    chains = [(a14.sym_ts(blob, sym), rows)]
    if sym == "SPX":
        for strat in ("fly", "put_bwb", *board.CAL):
            for mode in ("MGN", "SMSF"):
                b = live.load(store, strat, mode) or {}
                chains.append((b.get("ts"), [r for part in (b.get("chains") or {}).values() for r in part]))
    for ts, rows in chains:
        quoted = {(str(r.get("trading_class") or r.get("tradingClass") or sym).upper(), _exp(r["expiry"]), r["right"], round(float(r["strike"]), 2)): r
                  for r in rows}
        if keys and all(k in quoted for k in keys):
            hits.append({**_found("tws", at := _iso(ts), "TWS chain", keys, quoted, _closed(at)), "max_min": clock.QUOTE_MAX_MIN})
    hits += _modeled(st, sym, keys)
    return _newest(hits, "the hub has no TWS quotes for these legs (model prices, or no chain fetched yet)")


def _stock(st, sym: str, keys: list[tuple]) -> dict:
    box = st.extras.get("stocks") or {}
    out, hits = box.get("structurer") or {}, []
    rows = [(r, None) for r in (box.get("quick") or {}).values()] + [(r, out.get("at_iso")) for r in out.get("rows") or []]
    for r, run_at in rows:
        if str((r.get("cs") or {}).get("ticker") or "").upper().replace("-", ".") != sym:
            continue
        chain = r.get("chain") or {}
        # a row saved before 23 Dec 2026 has no fetch time of its own, only its run's
        src, ts = str(chain.get("source") or ""), _iso(chain.get("fetched_at") or run_at)
        quoted = {(sym, _exp(lg["expiry"]), lg["right"], round(float(lg["strike"]), 2)): lg for c in r.get("top") or [] for lg in (c or {}).get("legs") or []}
        if not keys or any(k not in quoted for k in keys):
            continue
        quoted = {k: {**lg, "mdt": chain.get("mdt")} for k, lg in quoted.items()}
        kind = "tws" if src.startswith("TWS") else "yahoo" if src.startswith("Yahoo") else "demo"
        hits.append(_found(kind, ts, {"tws": "TWS chain", "yahoo": "Yahoo chain (delayed: check the limit in TWS)", "demo": "Demo prices"}[kind], keys, quoted))
    for c in (box.get("rolls") or {}).values():      # the strikes read for one held trade (stocks/roll_chain.py)
        if str(c.get("ticker") or "").upper().replace("-", ".") != sym:
            continue
        quoted = {(sym, _exp(e), right, round(float(k), 2)): q for (e, k, right), q in c["quotes"].items()}
        if keys and all(k in quoted and quoted[k]["mid"] is not None for k in keys):
            kind = c["source"]
            hits.append(_found(kind, _iso(c["fetched_at"]), {"tws": "TWS chain", "yahoo": "Yahoo chain (delayed: check the limit in TWS)", "demo": "Demo prices"}[kind], keys, quoted))
    hits += _modeled(st, sym, keys)
    return _newest(hits, f"the hub has no quotes for these {sym} legs: check the ticker or run Find ideas again")


NAMES = {"tws": "TWS chain", "yahoo": "Yahoo chain (delayed: check the limit in TWS)", "demo": "Demo prices"}


def _modeled(st, sym: str, keys: list[tuple]) -> list[dict]:
    """The modeler's reading of this ticker (modeler/chain.py). Its prices are read a few at a time, so the oldest leg is the
    time of them all."""
    c = ((st.extras.get("stocks") or {}).get("models") or {}).get(sym)
    if not c or not keys:
        return []
    quoted = {(str(q["cls"] or sym).upper(), _exp(e), right, round(float(k), 2)): q for (e, k, right), q in list(c["quotes"].items())}
    if any(k not in quoted or quoted[k]["mid"] is None for k in keys):
        return []
    oldest = min((_iso(quoted[k]["ts"]) for k in keys), key=lambda t: datetime.fromisoformat(t))
    return [{**_found(c["source"], oldest, NAMES[c["source"]], keys, quoted), "max_min": clock.QUOTE_MAX_MIN}]


def _plain(st, sym: str, keys: list[tuple]) -> dict:
    """The future or share of a hedge, as hedge_ticket read it last."""
    q = (st.extras.get("hedge_quotes") or {}).get(sym)
    if not q or not keys or any(k != (sym, q["expiry"], "", 0.0) for k in keys):
        return _newest([], f"the hub has no price for {sym}: open the hedge again")
    name = "Yahoo price (about 15 minutes late: check the limit in TWS)" if q["source"] == "yahoo" else NAMES[q["source"]].replace("chain", "price")
    return {**_found(q["source"], _iso(q["ts"]), name, keys, {keys[0]: q}), "max_min": clock.QUOTE_MAX_MIN}


def _marks(st, sym: str, account: str, keys: list[tuple]) -> dict:
    """A close is priced at the marks of what you hold. Every leg that isn't on a bid/ask mid is named with what it is on."""
    from trading_hub.risk import inputs
    from trading_hub.risk.model import MID_SRC
    book = inputs.current(st) or {}
    held: dict = {}
    for t in book.get("trades") or []:
        if str(t.get("account") or "").upper() != account:
            continue
        for lg in t.get("legs") or []:
            cls = str(lg.get("root") or t.get("underlying") or "").upper()
            held.setdefault((cls, clash.settle_expiry(cls, _exp(lg["expiry"])), lg["right"], round(float(lg["strike"]), 2)), lg.get("mark") or {})
    weak = []
    for k in keys:
        m = held.get(k)
        if not m or m.get("mid") is None:
            weak.append(f"{_say(k)}: no price")
        elif m.get("src") != MID_SRC:
            weak.append(f"{_say(k)}: {m.get('src') or 'unknown source'}")
        elif m.get("quote") != "live":
            weak.append(f"{_say(k)}: {m.get('quote') or 'not live'}")
    ts = _iso(book.get("as_of"))
    return {"source": "demo" if book.get("demo") else "marks" if held else NONE, "ts": ts, "text": f"IBKR marks read {_when(ts)}" if held else "no marks for these legs",
            "legs": [{"mid": (held.get(k) or {}).get("mid")} for k in keys], "weak": weak}


def look_up(st, body: dict) -> dict:
    """{source: tws | yahoo | demo | marks | none, ts, text, legs: [{bid, ask, mid}], weak: ["leg: why"]}, plus `max_min` on index
    quotes: the age every screen stops trusting them at. A request whose legs can't be read is `none`; `tickets.create` says what is wrong with them."""
    sym = str(body.get("symbol") or "").strip().upper()
    try:
        keys = _legs(body, sym)
    except (KeyError, TypeError, ValueError, AttributeError):
        return _newest([], "the legs can't be read")
    if body.get("closing") is True:
        return _marks(st, sym, str(body.get("account") or "").strip().upper(), keys)
    if body.get("source") == "hedge":
        return _plain(st, sym, keys)
    return _index(st, sym, keys) if body.get("source") == "index" else _stock(st, sym, keys)
