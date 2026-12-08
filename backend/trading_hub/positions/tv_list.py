"""Open-position underlyings as a TradingView watchlist file (read-only export).

After each positions cycle the hub writes data/tradingview/positions.txt in TradingView's import format
(one symbol per line, "###ALIAS" section headers). Account aliases only, never account IDs. A daily scheduled
Claude run copies it into the "Hub · Positions" watchlist; the file can also be imported by hand.
Index underlyings get their TradingView prefix; stocks and ETFs are written bare (TradingView resolves them).
"""
from __future__ import annotations

import logging
from pathlib import Path

from trading_hub import config

log = logging.getLogger(__name__)
INDEX = {"SPX": "TVC:SPX", "SPXW": "TVC:SPX", "XSP": "CBOE:XSP", "RUT": "TVC:RUT", "RUTW": "TVC:RUT", "MRUT": "TVC:RUT",
         "NDX": "TVC:NDX", "NDXP": "TVC:NDX", "VIX": "TVC:VIX", "VIXW": "TVC:VIX", "DJX": "TVC:DJI"}
SKIP_SECTYPES = {"CASH", "BOND", "FUND"}


def build(legs: list[dict]) -> str:
    by_acct: dict[str, set[str]] = {}
    for lg in legs or []:
        if not lg.get("position") or str(lg.get("secType") or "").upper() in SKIP_SECTYPES:
            continue
        u = str(lg.get("underlying") or lg.get("symbol") or "").strip().upper()
        if not u:
            continue
        sym = INDEX.get(u) or u.replace(" ", ".")
        by_acct.setdefault(str(lg.get("account") or "Other"), set()).add(sym)
    out = []
    for acct in sorted(by_acct):
        out.append(f"###{acct}")
        out += sorted(by_acct[acct])
    return "\n".join(out) + ("\n" if out else "")


def write(legs: list[dict], root: Path | None = None) -> Path | None:
    """Best effort: a failure here must never break the positions cycle.

    An empty result is never written: with TWS down or legs not loaded yet the cycle sees no legs, and an
    empty file would make the daily sync wipe the watchlist. The last good file is kept instead.
    """
    try:
        text = build(legs)
        if not text:
            log.info("TradingView positions list: no open legs this cycle, keeping the last file")
            return None
        p = (root or config.root()) / "data" / "tradingview" / "positions.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(p)
        return p
    except Exception:  # noqa: BLE001
        log.exception("TradingView positions list not written")
        return None
