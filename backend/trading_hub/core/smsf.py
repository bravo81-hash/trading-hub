"""SMSF (cash account) rules: one module for the Index scanners (C5), Stocks (C6) and Stage (C10).

Merged from PV `scanner/options_structures.py:smsf_tag` and FLY `strategies.py` / `orders.py`:

* A call time spread is a short call that expires before a long call (call calendar / diagonal).
  - On a cash-settled index (SPX, RUT, ...): **Blocked**. Both apps agree: IBKR rejects it.
  - On a single stock or ETF: **Allowed** (PV v2.4.5; Bhavik had INSM ~115/24 DTE accepted and a long-dated
    SPY ITM diagonal verified by IBKR's order preview, 26 Nov 2026), unless the setting
    ``options.smsf_far_dated_diagonals: block`` is on and the long leg is past ``smsf_max_diagonal_dte``.
* Put calendars / diagonals (short front put, long later put) are allowed (FLY).
* The bear iron reversal (same-expiry 4-leg combo) is **Check**: IBKR's order preview
  is the final word. FLY's same-expiry put fly + call vertical stays Allowed (FLY stages it in the SMSF).

Validated: the cash-index block (IBKR rejections in both apps). Heuristic: the single-stock allowance rests on
two order previews, not on a written IBKR rule.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Iterable

CASH_INDEXES = ("SPX", "RUT", "XSP", "NDX", "VIX", "DJX", "OEX", "XEO", "MRUT", "NANOS")
# index option trading classes that settle on the same index. Explicit, because a prefix test would catch
# ETFs such as SPXL, SPXU or VIXY, which are physically settled
CASH_CLASSES = ("SPXW", "SPXPM", "RUTW", "NDXP", "VIXW", "XSPW", "MRUTW")
CHECK_KINDS = frozenset({"bear_ir"})

ALLOWED, BLOCKED, CHECK = "Allowed", "Blocked", "Check"

CASH_INDEX_NOTE = ("SMSF: IBKR rejects call calendars/diagonals on cash-settled index options in the cash account "
                   "(the short call expires before the long call). Put calendars/diagonals are allowed.")


def _opts(settings: dict | None) -> dict:
    return ((settings or {}).get("options") or {}) if isinstance(settings, dict) else {}


def cash_indexes(settings: dict | None = None) -> set[str]:
    return {str(x).upper() for x in (_opts(settings).get("smsf_cash_indexes") or CASH_INDEXES)}


def is_cash_index(symbol: str, settings: dict | None = None) -> bool:
    """True for a cash-settled index or one of its trading classes (SPXW, RUTW, NDXP, VIXW...)."""
    s = str(symbol or "").upper()
    cash = cash_indexes(settings)
    return s in cash or s in CASH_CLASSES


def _ord(expiry) -> int | None:
    if isinstance(expiry, datetime):
        return expiry.date().toordinal()
    if isinstance(expiry, date):
        return expiry.toordinal()
    s = str(expiry or "").replace("-", "")[:8]
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:8])).toordinal()
    except ValueError:
        return None


def call_time_spreads(legs: Iterable[dict]) -> list[tuple[dict, dict]]:
    """(short call, long call) pairs where the short expires strictly before the long."""
    legs = list(legs)
    calls = [lg for lg in legs if str(lg.get("right", "")).upper()[:1] == "C"]
    out = []
    for sh in (lg for lg in calls if float(lg.get("qty") or 0) < 0):
        for ln in (lg for lg in calls if float(lg.get("qty") or 0) > 0):
            a, b = _ord(sh.get("expiry")), _ord(ln.get("expiry"))
            if a is not None and b is not None and a < b:
                out.append((sh, ln))
    return out


def check(underlying: str, legs: Iterable[dict], settings: dict | None = None, kind: str | None = None,
          today: date | None = None) -> dict:
    """{"status": Allowed | Blocked | Check, "note": str} for this structure in the SMSF.

    ``legs``: dicts with qty (signed), right (P/C), expiry (YYYYMMDD, ISO or date) and optionally dte.
    ``today`` (ET date) is used for the long leg's DTE when a leg has no ``dte``."""
    legs = list(legs)
    pairs = call_time_spreads(legs)
    if pairs:
        if is_cash_index(underlying, settings):
            return {"status": BLOCKED, "note": CASH_INDEX_NOTE}
        o = _opts(settings)
        max_dte = int(o.get("smsf_max_diagonal_dte", 180))
        rule = str(o.get("smsf_far_dated_diagonals", "allow")).lower()
        long_dte = _long_dte(pairs, today)
        if rule == "block" and long_dte is not None and long_dte > max_dte:
            return {"status": BLOCKED, "note": (f"SMSF: far-dated (>{max_dte} DTE) call time spreads blocked by your "
                                                "setting (options.smsf_far_dated_diagonals: block).")}
        if rule == "block" and long_dte is None:
            return {"status": CHECK, "note": "SMSF: the long call's DTE is unknown, so the far-dated rule can't be checked."}
        dte_bit = f"long leg {long_dte} DTE; " if long_dte is not None else ""
        return {"status": ALLOWED, "note": (f"SMSF: single-stock / ETF call diagonals are allowed ({dte_bit}INSM ~115/24 DTE "
                                            "accepted; SPY long-dated ITM diagonal verified, 26 Nov 2026). IBKR's order "
                                            "preview is the final word.")}
    if kind in CHECK_KINDS:
        return {"status": CHECK, "note": ("SMSF: confirm IBKR accepts this same-expiry 4-leg combo "
                                          "(its order preview is the final word).")}
    return {"status": ALLOWED, "note": "Defined-risk verticals, flies, put calendars and long options: fine in both accounts."}


def _long_dte(pairs, today: date | None) -> int | None:
    vals = []
    for _sh, ln in pairs:
        if ln.get("dte") is not None:
            vals.append(int(ln["dte"]))
        elif today is not None and _ord(ln.get("expiry")) is not None:
            vals.append(_ord(ln.get("expiry")) - today.toordinal())
    return max(vals) if vals else None


def guard(account_mode: str, underlying: str, legs: Iterable[dict], settings: dict | None = None,
          today: date | None = None) -> None:
    """Raise ValueError when the SMSF may not hold these legs (staging uses this; a no-op for MGN)."""
    if not is_smsf(account_mode):
        return
    res = check(underlying, legs, settings, today=today)
    if res["status"] == BLOCKED:
        raise ValueError(res["note"])


def alias(account: str | None) -> str:
    """An account name as every rule compares it: " smsf " and "SMSF" are one account, and pick one set of rules."""
    return str(account or "").strip().upper()


def is_smsf(account_mode: str | None) -> bool:
    return alias(account_mode) == "SMSF"
