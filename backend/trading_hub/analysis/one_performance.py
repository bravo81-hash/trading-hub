"""ONE trade performance diagnostics from ONE Summary/Detail exports.  (B7)

# from: TWS Matcher performance_analysis.py.
# Changes: months are arguments, not hard-coded Aug/Sep 2026; ONE groups map to
# aliases through settings (positions.one_accounts), never to account IDs; a
# missing commission, margin or P&L leaves its total missing instead of adding
# 0; a missing Status no longer crashes; the NAV month boundaries are dropped
# (the monthly P&L grid, B4, does this with deposits taken out); the
# two-month comparison from analysis/sql_queries.py is added as month_compare.

A ONE trade's P&L is ONE's recorded/model value. The lifetime P&L of trades
closed in a month is not that month's P&L: trades span months and open
positions move too. Account performance comes from IBKR (the P&L tab, Flex).
"""
from __future__ import annotations

import csv
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from trading_hub.core.clock import ET
from trading_hub.positions.one_reader import normalize_account_name

ONE_TZ = "Australia/Sydney"  # ONE stamps local time (same rules as Melbourne); positions.flex_timezone

FAMILIES = ("A14", "HV7", "TZ", "X4", "SPY NO-TOUCH", "BF", "BWB", "BCS", "ZEBRA", "ALLANTIS",
            "TIMEEDGE", "TIMEZONE")


def number(raw) -> float | None:
    """A finite float, or None. '' / 'nan' / 'inf' are missing, never 0."""
    try:
        v = float(str(raw).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def local_time(raw, tz: str = ONE_TZ) -> datetime | None:
    """ONE's D/M/YYYY [time] in its local zone, timezone-aware."""
    for fmt in ("%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y %I:%M %p", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(raw).strip(), fmt).replace(tzinfo=ZoneInfo(tz))
        except (ValueError, TypeError):
            pass
    return None


def us_month(t: datetime | None) -> str | None:
    return t.astimezone(ET).strftime("%Y-%m") if t else None


def read_report(path: str | Path, tz: str = ONE_TZ) -> dict:
    """Trade summaries and raw legs from a ONE report, closed trades included.

    Header rows are read wherever they appear, so ONE reordering its columns
    doesn't shift values.
    """
    trades, legs, trade_cols, leg_cols, current = [], [], None, None, None
    meta: dict = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.reader(fh):
            if not row:
                continue
            if row[0].startswith("Date/Time:"):
                meta["captured_at"] = local_time(row[0].split(":", 1)[1], tz)
            if row[0].startswith("Filter:"):
                meta["filter"] = row[0].split(":", 1)[1].strip()
            if "TradeName" in row and "TradeId" in row and "Symbol" not in row:
                trade_cols = {n: i for i, n in enumerate(row) if n}
                continue
            if "Symbol" in row and "Qty" in row and "Transaction" in row:
                leg_cols = {n: i for i, n in enumerate(row) if n}
                continue
            if len(row) > 2 and row[0] == "" and row[1] == "" and row[2] and leg_cols:
                v = {n: row[i] if i < len(row) else "" for n, i in leg_cols.items()}
                v.update(account=normalize_account_name(v.get("Account")), trade_id=v.get("TradeId"),
                         trade_name=current.get("trade_name") if current else None, pnl=number(v.get("PnL")))
                legs.append(v)
            elif len(row) > 1 and row[0] == "" and row[1] and trade_cols:
                v = {n: row[i] if i < len(row) else "" for n, i in trade_cols.items()}
                margin = next((v[k] for k in ("Margin", "MaxAbsRisk", "Max Abs Risk") if k in v), None)
                current = {
                    "account": normalize_account_name(v.get("Account")), "trade_id": v.get("TradeId"),
                    "trade_name": v.get("TradeName"), "underlying": v.get("Underlying"),
                    "status": (v.get("Status") or "").strip(),
                    "open_time": local_time(v.get("OpenDate"), tz), "close_time": local_time(v.get("CloseDate"), tz),
                    "pnl": number(v.get("PnL")), "pnl_pct": number(v.get("PnLperc")), "margin": number(margin),
                    "comms": number(v.get("Comms")), "days_in_trade": number(v.get("DaysInTrade")),
                }
                trades.append(current)
    return {"metadata": meta, "trades": trades, "legs": legs}


def family(name) -> str:
    """Only explicitly named families (a whole token in the trade name); never guessed from shape."""
    name = str(name or "").upper()
    hits = [f for f in FAMILIES if re.search(r"(?<![A-Z0-9])" + re.escape(f) + r"(?![A-Z0-9])", name)]
    return "+".join(hits) if hits else "Unclassified"


def _closed(t: dict) -> bool:
    return t["status"].lower() == "closed" and t["close_time"] is not None


def _total(rows: list[dict], key: str) -> float | None:
    """Sum, or None when any row is missing the value."""
    vals = [r[key] for r in rows]
    return None if any(v is None for v in vals) else sum(vals)


def _cohort(rows: list[dict], month: str) -> dict:
    pnl = _total(rows, "pnl")
    return {"count": len(rows), "lifetime_pnl": pnl,
            "average_pnl": pnl / len(rows) if pnl is not None and rows else None,
            "commission": _total(rows, "comms"),
            "winners": sum((t["pnl"] or 0) > 0 for t in rows), "losers": sum((t["pnl"] or 0) < 0 for t in rows),
            "missing_pnl": sum(t["pnl"] is None for t in rows),
            "carried_from_earlier_month": sum(1 for t in rows if t["open_time"] and us_month(t["open_time"]) < month)}


def _public(t: dict, alias: str) -> dict:
    return {"account": alias, "trade_id": t["trade_id"], "trade_name": t["trade_name"], "ticker": t["underlying"],
            "family": family(t["trade_name"]), "pnl": t["pnl"], "margin": t["margin"], "comms": t["comms"],
            "opened_us": t["open_time"].astimezone(ET).isoformat() if t["open_time"] else None,
            "closed_us": t["close_time"].astimezone(ET).isoformat() if t["close_time"] else None}


def profile(exports: Iterable[str | Path], one_accounts: dict, months: Iterable[str] = (),
            tz: str = ONE_TZ, worst: int = 10) -> dict:
    """Diagnostics over ONE exports (oldest first; the last is the current view).

    ``one_accounts``: ONE group name -> alias (settings positions.one_accounts).
    ``months``: 'YYYY-MM' US close months for the cohorts; default the last two with closes.
    """
    exports = [Path(p) for p in exports]
    if not exports:
        raise ValueError("no ONE export given")
    to_alias: Callable[[str], str | None] = {normalize_account_name(k): v for k, v in one_accounts.items()}.get
    reports = [(p, read_report(p, tz)) for p in exports]
    latest = reports[-1][1]
    trades = [t for t in latest["trades"] if to_alias(t["account"])]
    unmapped = Counter(t["account"] for t in latest["trades"] if not to_alias(t["account"]))
    dupes = Counter((to_alias(t["account"]), t["trade_id"]) for t in trades)
    months = sorted(set(months)) or sorted({us_month(t["close_time"]) for t in trades if _closed(t)})[-2:]

    by_month: dict[tuple, list] = defaultdict(list)
    cohorts: dict[tuple, list] = defaultdict(list)
    worst_rows: dict[str, list] = defaultdict(list)
    pct_qa = []
    for t in trades:
        a = to_alias(t["account"])
        if t["pnl"] is not None and t["margin"] and t["pnl_pct"] is not None:
            calc = t["pnl"] / t["margin"] * 100
            if abs(calc - t["pnl_pct"]) > 0.011:
                pct_qa.append({"account": a, "trade_id": t["trade_id"], "export_pct": t["pnl_pct"], "calculated_pct": calc})
        if not _closed(t):
            continue
        m = us_month(t["close_time"])
        by_month[(a, m, t["underlying"])].append(t)
        if m in months:
            worst_rows[m].append(_public(t, a))
            cohorts[(a, m, "All closed trades")].append(t)
            if t["underlying"] in ("SPX", "RUT"):
                cohorts[(a, m, "SPX + RUT")].append(t)
            cohorts[(a, m, family(t["trade_name"]))].append(t)

    out_cohorts = [{"account": a, "month": m, "group": g, **_cohort(rows, m)} for (a, m, g), rows in sorted(cohorts.items())]
    compare = []
    if len(months) >= 2:
        m0, m1 = months[-2], months[-1]
        idx = {(c["account"], c["month"], c["group"]): c for c in out_cohorts}
        for a, g in sorted({(c["account"], c["group"]) for c in out_cohorts}):
            p, c = idx.get((a, m0, g)), idx.get((a, m1, g))
            if not (p and c) or p["average_pnl"] is None or c["average_pnl"] is None:
                continue
            compare.append({"account": a, "group": g, "from": m0, "to": m1,
                            "count_effect": (c["count"] - p["count"]) * p["average_pnl"],
                            "average_effect": c["count"] * (c["average_pnl"] - p["average_pnl"]),
                            "net_difference": c["lifetime_pnl"] - p["lifetime_pnl"]})

    snapshots = []
    for p, data in reports:
        sums: dict[str, dict] = {}
        for t in data["trades"]:
            a = to_alias(t["account"])
            if a:
                s = sums.setdefault(a, {"pnl": 0.0, "count": 0, "missing": 0})
                s["count"] += 1
                if t["pnl"] is None:
                    s["missing"] += 1
                else:
                    s["pnl"] += t["pnl"]
        for s in sums.values():
            if s["missing"]:
                s["pnl"] = None
        cap = data["metadata"].get("captured_at")
        snapshots.append({"source": p.name, "captured_us": cap.astimezone(ET).isoformat() if cap else None,
                          "filter": data["metadata"].get("filter"), "accounts": sums})

    shared: dict[tuple, set] = defaultdict(set)
    for leg in latest["legs"]:
        a = to_alias(leg["account"])
        if a and not leg.get("CloseDate"):
            shared[(a, re.sub(r"\s+", "", leg.get("Symbol") or ""))].add(leg["trade_id"])

    return {
        "source": exports[-1].name, "months": months,
        "captured_us": snapshots[-1]["captured_us"], "filter": latest["metadata"].get("filter"),
        "trade_count": len(trades), "leg_count": len(latest["legs"]),
        "unmapped_one_groups": len(unmapped),  # names stay private; map them in positions.one_accounts
        "duplicate_trade_ids": [{"account": a, "trade_id": i} for (a, i), n in dupes.items() if n > 1],
        "trades_by_account": dict(Counter(to_alias(t["account"]) for t in trades)),
        "closed_by_month": [{"account": a, "month": m, "ticker": tk, **_cohort(rows, m),
                             "model_margin": _total(rows, "margin")}
                            for (a, m, tk), rows in sorted(by_month.items())],
        "cohorts": out_cohorts, "month_compare": compare,
        "worst_closed": {m: sorted(r, key=lambda x: x["pnl"] if x["pnl"] is not None else math.inf)[:worst]
                         for m, r in sorted(worst_rows.items())},
        "pct_qa": pct_qa,
        "shared_open_contracts": [{"account": a, "symbol": s, "trade_ids": sorted(ids)}
                                  for (a, s), ids in sorted(shared.items()) if len(ids) > 1],
        "snapshots": snapshots,
        "snapshot_bridge": _bridge(reports, to_alias, months[-1] if months else None),
        "basis": "ONE model P&L (heuristic); IBKR statements are the record",
    }


def _bridge(reports, to_alias, month) -> list[dict]:
    """First vs last export captured in ``month``: ONE's model P&L change over that window.

    A model mark change over the observed window, not a broker month return.
    Trades that appear or disappear are listed apart, not netted in.
    """
    seen = [(p, d) for p, d in reports if us_month(d["metadata"].get("captured_at")) == month]
    if len(seen) < 2:
        return []
    (p0, d0), (p1, d1) = seen[0], seen[-1]

    def index(d):
        out: dict[str, dict] = defaultdict(lambda: defaultdict(list))
        for t in d["trades"]:
            a = to_alias(t["account"])
            if a:
                out[a][t["trade_id"]].append(t)
        return out

    first, last = index(d0), index(d1)
    rows = []
    for a in sorted(set(first) | set(last)):
        # A trade ID used twice can't be paired across snapshots: listed, not compared.
        dup = sorted({i for side in (first.get(a, {}), last.get(a, {})) for i, ts in side.items() if len(ts) > 1})
        f = {i: ts[0] for i, ts in first.get(a, {}).items() if i not in dup}
        la = {i: ts[0] for i, ts in last.get(a, {}).items() if i not in dup}
        common, added, removed = f.keys() & la.keys(), la.keys() - f.keys(), f.keys() - la.keys()
        deltas = [{"trade_id": k, "trade_name": la[k]["trade_name"], "ticker": la[k]["underlying"],
                   "change": la[k]["pnl"] - f[k]["pnl"]}
                  for k in common if f[k]["pnl"] is not None and la[k]["pnl"] is not None]
        rows.append({
            "account": a, "start_source": p0.name, "end_source": p1.name,
            "start_us": d0["metadata"]["captured_at"].astimezone(ET).isoformat(),
            "end_us": d1["metadata"]["captured_at"].astimezone(ET).isoformat(),
            "common_trades": len(common), "compared": len(deltas), "new_trades": len(added), "removed_trades": len(removed),
            "duplicate_trade_ids": dup,
            "common_model_pnl_change": sum(r["change"] for r in deltas)
            if len(deltas) == len(common) and not dup else None,
            "new_trade_model_pnl": _total([la[k] for k in added], "pnl"),
            "removed_trade_model_pnl": _total([f[k] for k in removed], "pnl"),
            "closed_trade_revisions": [{"trade_id": k, "before": f[k]["pnl"], "after": la[k]["pnl"]}
                                       for k in sorted(common) if f[k]["status"].lower() == "closed"
                                       and f[k]["pnl"] != la[k]["pnl"]],
            "ranked_changes": sorted(deltas, key=lambda r: r["change"]),
        })
    return rows
