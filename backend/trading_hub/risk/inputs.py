"""What the C3 views price from: open trades with leg marks, spots, account margin, VIX/SPX, futures
and the recorded smile. One dict, set by whoever reads the marks (`set_inputs`), or loaded from a
synthetic file named in settings (`risk.demo_inputs`, for screenshots and demo mode). Missing until
then: every route says "missing", never an empty or zero book.

Shape (all optional except trades):
  {"as_of": iso-aware, "source": str,
   "trades": [{"id", "trade_id", "name", "account" (alias), "underlying", "strategy", "spot", "margin",
               "one_pnl", "one_key" (journal key), "realized_missing", "opened" (iso-aware), "entry_spot", "full_pnl", "full_at", "last_pnl",
               "new_since_close", "adjustments", "index_close": {price, date, source}, "ivts_close": {value, date} (VIX/VIX3M),
               "legs": [{"qty", "strike", "right", "expiry" (YYYY-MM-DD), "root", "am_settled"?,
                         "open_price", "mark": {"mid", "iv", "quote", "src"}, "gone"? (IBKR no longer holds it)}]}],
             (mark.src: "bid/ask mid", "IB model", "prior close" or "position value"; one_pnl = realised P&L less commissions)
             (new: opened since the ONE report, not in it yet; changed: brought to what IBKR holds now, `shared` when it is a guess which of two trades it was)
   "extra": [trades as above: options IBKR holds that the ONE report never had, one per account and ticker],
   "record": [{account, what, name, today, guess}] to write down in ONE (live_book.py), "behind": {alias: {gone}} what can't be explained, "one_at": when the ONE report behind all this was saved,
   "held": [{"id", "name", "account", "underlying", "kind" ("STK"/"FUT"), "qty", "px", "usd"}], "held_out": [{"name", "account", "why"}],
   "margins": {alias: {nav, excess, available, maint, currency, rate}},
   "vix": float, "spx": float, "futures": {"chg": {"SPX": %, "RUT": %}, "ts": iso},
   "smiles": {underlying: {"YYYYMMDD": [[strikes], [ivs]]}}, "stats": {"speed": {...}, "by_dte": {...}}}
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

from trading_hub import config
from trading_hub.core import clock

from .model import normalise

log = logging.getLogger(__name__)
ACCOUNT_ID = re.compile(r"\b(?:DU|DF|U|F)\d{5,}\b")  # IBKR account numbers: never past this point


def validate(data: dict) -> dict:
    """Normalise trades and refuse anything that looks like a raw account ID."""
    if not isinstance(data, dict) or not isinstance(data.get("trades"), list):
        raise ValueError("risk inputs need a list of trades")
    blob = json.dumps(data, default=str)
    if ACCOUNT_ID.search(blob):
        raise ValueError("risk inputs carry what looks like an IBKR account ID: map it to an alias first")
    return {**data, "trades": [normalise(t) for t in data["trades"]], "extra": [normalise(t) for t in data.get("extra") or []]}


def everything(data: dict) -> list[dict]:
    """Every option trade he holds: ONE's as they are now, the ones opened since, and what ONE never had."""
    return [*data["trades"], *(data.get("extra") or [])]


def _own_plans(st, data: dict) -> None:
    """His own plan values on each trade (tradeplan/store.py). An extra: the marks never wait for it."""
    try:
        from trading_hub.tradeplan import store
        store.attach(st, data)
    except Exception:  # noqa: BLE001
        log.warning("trade plans not attached", exc_info=True)


def unpriced(data: dict) -> tuple[int, int]:
    """(option legs IBKR holds that came without a price, all of them)."""
    marks = [lg["mark"] for t in [*data["trades"], *(data.get("extra") or [])] for lg in t.get("legs") or [] if isinstance(lg.get("mark"), dict)]
    return sum(m.get("mid") is None for m in marks), len(marks)


def sparse(data: dict | None) -> str | None:
    """Why a read that came back mostly empty is no read (BUG-171: TWS had lost IBKR, 86 of 87 legs had no price and the line said ok)."""
    none, n = unpriced(data) if data else (0, 0)
    return f"TWS sent no price for {none} of {n} option legs: read again" if none * 2 > n else None


def set_inputs(st, data: dict) -> dict:
    """Store new inputs for every C3 view and mark the marks source fresh, or failed when most prices are missing."""
    v = validate(data)
    _own_plans(st, v)
    st.extras["risk_inputs"] = v
    why = sparse(v)
    if why:
        st.fresh.failed("risk_marks", why)
    else:
        st.fresh.ok("risk_marks", v.get("source"))
    return v


OLD_DAYS = 4     # as long as the phone lets a kept reading stand in: a long weekend


def _aged(v: dict) -> dict:
    """With TWS closed for longer than a long weekend the book still shows, but no target or stop is called on its prices: they count as not verified,
    like a leg without a bid and ask, and say which day they are from (BUG-191)."""
    if v.get("demo") or v.get("aged"):
        return v
    try:
        at = clock.now_et(datetime.fromisoformat(v["as_of"]))
    except (KeyError, TypeError, ValueError):
        return v
    if clock.now_et() - at > timedelta(days=OLD_DAYS):
        v["aged"] = True
        for t in everything(v):
            for lg in t.get("legs") or []:
                if isinstance(lg.get("mark"), dict) and lg["mark"].get("mid") is not None:
                    lg["mark"] |= {"src": f"price of {at:%a} {at.day} {at:%b}", "quote": "last reading"}
    return v


def current(st) -> dict | None:
    """The inputs in use, or None (missing). A demo file is read once and labelled as such."""
    v = st.extras.get("risk_inputs")
    if v is not None:
        return _aged(v)
    path = ((st.settings.get("risk") or {}).get("demo_inputs"))
    if not path:
        return None
    p = Path(path).expanduser()
    p = p if p.is_absolute() else config.root() / p
    v = validate(json.loads(p.read_text(encoding="utf-8")))
    v["source"] = f"demo: {p.name}"
    v["demo"] = True
    # demo marks are synthetic: label them so no view calls them live (Grok's 6 Dec audit: "marks live" with TWS off)
    for t in v["trades"]:
        for lg in t.get("legs") or []:
            if isinstance(lg.get("mark"), dict) and lg["mark"].get("quote") in (None, "live"):
                lg["mark"]["quote"] = "demo"
    _own_plans(st, v)
    st.extras["risk_inputs"] = v
    return v
