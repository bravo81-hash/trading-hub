"""Read IBKR Activity Statement CSVs (sectioned) without mistaking totals for fills.  (B8)

# from: TWS Matcher broker_history.py, analysis/broker_diagnostic.py and the
# NAV-bridge control in analysis/enrich_broker_report.py.
# Changes: the statement's time zone is accepted when its notes say Australian
# Eastern Standard or Daylight Time (TM only knew the Standard wording, so a
# summer statement could not be read); an option row with no strike or right
# gets no contract key instead of crashing; a missing commission, realized P&L
# or MTM leaves that month's total missing instead of adding 0.

Statements are read-only inputs. Values stay in their native currency. Rows
are grouped by US session date, so the statement's own time zone must be
confirmed from its notes first; it is never guessed.
"""
from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from trading_hub.core.clock import ET

from .one_performance import number

SYDNEY = ZoneInfo("Australia/Sydney")
_AEST = re.compile(r"Australian Eastern (Standard|Daylight) Time")
OPTIONS = "Equity and Index Options"


def read_statement(path: str | Path) -> dict:
    headers: dict[str, list] = {}
    sections: dict[str, list] = defaultdict(list)
    with Path(path).open(encoding="utf-8-sig", newline="") as fh:
        for line, row in enumerate(csv.reader(fh), 1):
            if len(row) < 2:
                continue
            section, kind = row[:2]
            if kind == "Header":
                headers[section] = row[2:]  # a section can change its columns part-way
            elif kind == "Data" and section in headers:
                v = {k: row[i + 2] if i + 2 < len(row) else "" for i, k in enumerate(headers[section]) if k}
                v["_line"] = line
                sections[section].append(v)
    info = {r.get("Field Name"): r.get("Field Value") for r in sections["Account Information"]}
    meta = {r.get("Field Name"): r.get("Field Value") for r in sections["Statement"]}
    nav = {r.get("Field Name"): number(r.get("Field Value")) for r in sections["Change in NAV"]}
    twr = next((r["Time Weighted Rate of Return"] for r in sections["Net Asset Value"]
                if r.get("Time Weighted Rate of Return")), None)
    notes = " ".join(r.get("Note", "") for r in sections["Notes/Legal Notes"])
    return {"path": str(path), "account": info.get("Account"), "currency": info.get("Base Currency"),
            "title": meta.get("Title"), "period": meta.get("Period"), "twr": twr, "nav_bridge": nav,
            "sydney_times_verified": bool(_AEST.search(notes)), "sections": dict(sections)}


def period_end(statement: dict) -> date | None:
    """Last day of the statement period ('January 1, 2026 - October 2, 2026'), or None."""
    end = str(statement.get("period") or "").split(" - ")[-1].strip()
    try:
        return datetime.strptime(end, "%B %d, %Y").replace(tzinfo=SYDNEY).date()
    except ValueError:
        return None


def statement_time(raw: str, sydney_verified: bool) -> datetime:
    if not sydney_verified:
        raise ValueError("statement time zone not confirmed in its notes: not guessing the US date")
    return datetime.strptime(raw, "%Y-%m-%d, %H:%M:%S").replace(tzinfo=SYDNEY)


def economic_key(underlying, expiry, strike, right) -> tuple | None:
    """(underlying, YYYYMMDD, strike, 'C'/'P'), or None when a piece is missing."""
    k = number(strike)
    r = str(right or "").strip().upper()[:1]
    if not underlying or not expiry or k is None or r not in ("C", "P"):
        return None
    return (underlying, expiry, k, r)


def instruments(statement: dict) -> dict:
    """Contract info by Symbol, and also by Description: Trades use the description, metadata the OSI symbol."""
    out = {}
    for r in statement["sections"].get("Financial Instrument Information", []):
        if not r.get("Symbol") or not r.get("Conid"):
            continue
        key = None  # an option's multiplier must come from the statement: missing stays missing
        if r.get("Asset Category") == OPTIONS:
            key = economic_key(r.get("Underlying"), (r.get("Expiry") or "")[:10].replace("-", ""),
                               r.get("Strike"), r.get("Type"))
        c = {"symbol": r["Symbol"], "conId": r["Conid"], "key": key, "multiplier": number(r.get("Multiplier")) or (None if key else 1),
             "underlying": r.get("Underlying") or r["Symbol"], "category": r.get("Asset Category")}
        out[r["Symbol"]] = c
        if r.get("Description"):
            out[r["Description"]] = c
    return out


def trades(statement: dict) -> list[dict]:
    """Order rows only (not subtotals or totals), with US time and the broker contract."""
    info = instruments(statement)
    out = []
    for r in statement["sections"].get("Trades", []):
        if r.get("DataDiscriminator") != "Order" or not r.get("Date/Time"):
            continue
        t = statement_time(r["Date/Time"], statement["sydney_times_verified"])
        c = info.get(r["Symbol"]) or {}
        out.append({"account": statement["account"], "symbol": r["Symbol"], "currency": r.get("Currency"),
                    "category": r.get("Asset Category"), "time": t, "time_us": t.astimezone(ET),
                    "key": c.get("key"), "conId": c.get("conId"), "underlying": c.get("underlying"),
                    "quantity": number(r.get("Quantity")), "price": number(r.get("T. Price")),
                    "proceeds": number(r.get("Proceeds")), "commission": number(r.get("Comm/Fee")),
                    "realized_pnl": number(r.get("Realized P/L")), "trade_day_mtm": number(r.get("MTM P/L")),
                    "code": r.get("Code"), "line": r["_line"]})
    return out


def nav_bridge_check(statement: dict) -> dict:
    """Starting value + every change line should equal the ending value; the residual says whether it does."""
    b = statement["nav_bridge"]
    start, end = b.get("Starting Value"), b.get("Ending Value")
    parts = [v for k, v in b.items() if k not in ("Starting Value", "Ending Value")]
    if start is None or end is None or any(v is None for v in parts):
        return {"start": start, "end": end, "deposits": b.get("Deposits & Withdrawals"), "residual": None, "reconciles": None}
    residual = start + sum(parts) - end
    return {"start": start, "end": end, "deposits": b.get("Deposits & Withdrawals"),
            "residual": residual, "reconciles": abs(residual) < 1e-5}


def summary(statement: dict, alias, since_month: str = "") -> dict:
    """One statement: NAV bridge, TWR, fill counts and per-month totals by currency, category and ticker."""
    rows = trades(statement)
    groups: dict[tuple, list] = defaultdict(list)
    for r in rows:
        m = r["time_us"].strftime("%Y-%m")
        if m >= since_month:
            groups[(m, r["currency"], r["category"], r["underlying"])].append(r)

    def total(rs, k):
        vals = [x[k] for x in rs]
        return None if any(v is None for v in vals) else sum(vals)

    return {"file": Path(statement["path"]).name, "account": alias(statement["account"]),
            "currency": statement["currency"], "title": statement["title"], "period": statement["period"],
            "twr": statement["twr"], "nav_bridge": nav_bridge_check(statement),
            "timezone_verified": statement["sydney_times_verified"], "fills": len(rows),
            "by_category": dict(Counter(r["category"] for r in rows)),
            "unmapped_symbols": sorted({r["symbol"] for r in rows if not r["conId"]}),
            "monthly": [{"month": m, "currency": cur, "category": cat, "ticker": tk, "order_rows": len(rs),
                         "contracts": total([{"q": abs(x["quantity"]) if x["quantity"] is not None else None}
                                             for x in rs], "q"),
                         "realized_pnl": total(rs, "realized_pnl"), "commission": total(rs, "commission"),
                         "trade_day_mtm": total(rs, "trade_day_mtm")}
                        for (m, cur, cat, tk), rs in sorted(groups.items())]}
