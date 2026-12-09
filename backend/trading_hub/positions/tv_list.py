"""Open-position underlyings as a TradingView watchlist file (read-only export).

After each positions cycle the hub writes data/tradingview/positions.txt in TradingView's import format
(one symbol per line, "###ALIAS" section headers). Account aliases only, never account IDs. A daily scheduled
Claude run copies it into the "Hub · Positions" watchlist; the file can also be imported by hand.
Index underlyings get their TradingView prefix; stocks and ETFs are written bare (TradingView resolves them).
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from trading_hub import config

log = logging.getLogger(__name__)
INDEX = {"SPX": "TVC:SPX", "SPXW": "TVC:SPX", "XSP": "CBOE:XSP", "RUT": "TVC:RUT", "RUTW": "TVC:RUT", "MRUT": "TVC:RUT",
         "NDX": "TVC:NDX", "NDXP": "TVC:NDX", "VIX": "TVC:VIX", "VIXW": "TVC:VIX", "DJX": "TVC:DJI"}
SKIP_SECTYPES = {"CASH", "BOND", "FUND"}
# non-US listings get their TradingView exchange prefix, so a bare ticker never resolves to a US namesake
NON_US = {"AUD": "ASX", "CAD": "TSX", "GBP": "LSE", "EUR": "XETR", "HKD": "HKEX", "JPY": "TSE"}


def build(legs: list[dict]) -> str:
    by_acct: dict[str, set[str]] = {}
    for lg in legs or []:
        qty = lg.get("qty", lg.get("position"))   # canonical legs carry "qty" (BUG fixed 9 Dec: read "position" only)
        if not qty or str(lg.get("secType") or "").upper() in SKIP_SECTYPES:
            continue
        u = str(lg.get("underlying") or lg.get("symbol") or "").strip().upper()
        if not u:
            continue
        sym = INDEX.get(u) or u.replace(" ", ".")
        pre = NON_US.get(str(lg.get("currency") or "USD").upper())
        if pre and u not in INDEX:
            sym = f"{pre}:{sym}"   # ASX:EVN (Evolution Mining), never NYSE EVN (a muni fund)
        by_acct.setdefault(str(lg.get("account") or "Other"), set()).add(sym)
    out = []
    for acct in sorted(by_acct):
        out.append(f"###{acct}")
        out += sorted(by_acct[acct])
    return "\n".join(out) + ("\n" if out else "")


FLAT_AFTER_H = 6   # a book IBKR keeps confirming flat for this long empties the list (Grok, review of #76)
_flat_since: list[float | None] = [None]   # first confirmed-flat cycle since the hub started (or since the last legs)


def write(legs: list[dict], root: Path | None = None, confirmed: bool = False, now: float | None = None) -> Path | None:
    """Best effort: a failure here must never break the positions cycle.

    An empty result is normally not written: with TWS down or legs not loaded yet the cycle sees no legs, and an
    empty file would make the daily sync wipe the watchlist. The last good file is kept instead. But a genuinely
    flat book must not keep old symbols forever: once IBKR has answered cycles (`confirmed`: accounts known, no
    errors) with no legs for FLAT_AFTER_H in a row, in this hub run, the empty list is written. The clock restarts
    with the hub, so a cycle at start-up before the legs load can never clear it.
    """
    try:
        text = build(legs)
        t = now if now is not None else time.time()
        p = (root or config.root()) / "data" / "tradingview" / "positions.txt"
        if text:
            _flat_since[0] = None
        else:
            if confirmed and _flat_since[0] is None:
                _flat_since[0] = t
            flat_h = (t - _flat_since[0]) / 3600 if confirmed and _flat_since[0] is not None else 0.0
            if flat_h < FLAT_AFTER_H or not p.exists() or not p.stat().st_size:
                log.info("TradingView positions list: no open legs this cycle, keeping the last file")
                return None
            log.info("TradingView positions list: book confirmed flat for %.1f h, clearing the list", flat_h)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(p)
        return p
    except Exception:  # noqa: BLE001
        log.exception("TradingView positions list not written")
        return None
