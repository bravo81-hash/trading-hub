"""Match ONE transactions to IBKR statement fills, and price each ONE trade from the broker side.  (B8)

# from: TWS Matcher trade_attribution.py (proof of concept, "not yet deployed").
# Changes: ONE groups map to accounts through settings (one_accounts -> alias
# -> IBKR ID) and results carry aliases, not IDs or ONE group names; trades in
# unmapped ONE groups are left out and counted; leg times use the configured
# ONE time zone.

Only a group with one clear answer is allocated: same account, contract, side
and quantity inside the time window, and no other ONE trade competing for
those fills. Price is compared after allocation, never used to pick a match,
so ONE price drift stays visible. Anything ambiguous or unmatched is listed
with its reason. Statement line numbers are provenance, not execution IDs:
never write them into the fill journal.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from trading_hub.positions.one_reader import normalize_account_name, parse_osi

from .broker_statement import economic_key, instruments, period_end, trades
from .one_performance import ONE_TZ, local_time, number

ROOT_UNDERLYING = {"SPXW": "SPX", "RUTW": "RUT"}


def attribute(detail: dict, statements: list[dict], one_to_id: dict, alias, tolerance_seconds: int = 120,
              tz: str = ONE_TZ) -> dict:
    """``detail``: read_report() of a ONE Detail export. ``one_to_id``: ONE group name -> IBKR account ID."""
    mapping = {normalize_account_name(k): v for k, v in one_to_id.items() if v}
    groups: dict[tuple, list] = defaultdict(list)
    invalid = []
    for i, leg in enumerate(detail["legs"]):
        broker = mapping.get(leg["account"])
        osi, stamp = parse_osi(leg.get("Symbol") or ""), local_time(leg.get("Date"), tz)
        expiry, qty, side = local_time(leg.get("Expiry"), tz), number(leg.get("Qty")), leg.get("Transaction")
        if not broker:
            continue  # a ONE group with no account in settings: counted below, never guessed
        if (not osi or not stamp or not expiry or qty is None or qty <= 0
                or number(leg.get("Price")) is None or side not in ("Buy", "Sell")):
            invalid.append(i)
            continue
        root, _, right, strike = osi
        key = economic_key(leg.get("Underlying") or ROOT_UNDERLYING.get(root, root), expiry.strftime("%Y%m%d"), strike, right)
        groups[(broker, leg["account"], leg["trade_id"], key, stamp, 1 if side == "Buy" else -1)].append((i, leg))

    # Commits and partials seconds apart can belong to one trade: merge an owner's
    # connected time windows before matching. Different trade IDs stay competing owners.
    by_owner: dict[tuple, list] = defaultdict(list)
    for k in groups:
        by_owner[k[:4] + (k[5],)].append(k)
    merged: dict[tuple, list] = {}
    for keys in by_owner.values():
        cluster, last = None, None
        for k in sorted(keys, key=lambda k: k[4]):
            if last is None or (k[4] - last).total_seconds() > 2 * tolerance_seconds:
                cluster = k
                merged[cluster] = []
            merged[cluster].extend(groups[k])
            last = k[4]
    groups = merged
    times = {k: [local_time(leg["Date"], tz) for _, leg in rows] for k, rows in groups.items()}

    def in_window(row, group):
        return min(abs((row["time"] - t).total_seconds()) for t in times[group]) <= tolerance_seconds

    indexed: dict[tuple, list] = defaultdict(list)
    for s in statements:
        for r in trades(s):
            if r["key"] and r["quantity"]:
                indexed[(r["account"], r["key"], 1 if r["quantity"] > 0 else -1)].append(r)
    owners: dict[tuple, list] = defaultdict(list)
    for k in groups:
        owners[(k[0], k[3], k[5])].append(k)

    allocations, missing, consumed = [], [], set()
    for k, legs in sorted(groups.items(), key=lambda kv: kv[0][4]):
        broker, one_account, trade_id, identity, stamp, sign = k
        qty = sum(number(leg["Qty"]) for _, leg in legs)
        cands = [r for r in indexed[(broker, identity, sign)] if in_window(r, k) and (broker, r["line"]) not in consumed]
        competing = [o for o in owners[(broker, identity, sign)] if o != k and any(in_window(r, o) for r in cands)]
        reason = None
        if not cands:
            reason = "No broker order within time window"
        elif competing:
            reason = "Competing ONE transaction groups in the time window"
        elif len({r["conId"] for r in cands}) != 1:
            reason = "Ambiguous AM/PM contract identity"
        elif abs(sum(abs(r["quantity"]) for r in cands) - qty) > 1e-8:
            reason = "Broker and ONE quantities differ in the time window"
        elif any(r["proceeds"] is None or r["commission"] is None or r["price"] is None for r in cands):
            reason = "Missing native proceeds, price or commission"
        base = {"account": alias(broker), "_broker": broker, "_one": one_account, "trade_id": trade_id,
                "key": identity, "time": stamp.isoformat(), "qty": sign * qty, "one_rows": [i for i, _ in legs]}
        if reason:
            missing.append({**base, "reason": reason, "broker_candidate_lines": [r["line"] for r in cands]})
            continue
        broker_price = sum(abs(r["quantity"]) * r["price"] for r in cands) / qty
        one_price = sum(number(leg["Qty"]) * number(leg.get("Price")) for _, leg in legs) / qty
        allocations.append({**base, "conId": cands[0]["conId"], "symbol": cands[0]["symbol"],
                            "currency": cands[0]["currency"], "broker_price": broker_price, "one_price": one_price,
                            "price_delta": one_price - broker_price,
                            "proceeds": sum(r["proceeds"] for r in cands), "commission": sum(r["commission"] for r in cands),
                            "broker_codes": sorted({c for r in cands for c in (r["code"] or "").split(";") if c}),
                            "broker_lines": [r["line"] for r in cands]})
        consumed.update((broker, r["line"]) for r in cands)

    by_trade: dict[tuple, list] = defaultdict(list)
    missing_by: dict[tuple, list] = defaultdict(list)
    invalid_by: dict[tuple, list] = defaultdict(list)
    for r in allocations:
        by_trade[(r["_one"], r["trade_id"])].append(r)
    for r in missing:
        missing_by[(r["_one"], r["trade_id"])].append(r)
    for i in invalid:
        leg = detail["legs"][i]
        invalid_by[(leg["account"], leg["trade_id"])].append(i)

    # Statement-end close per contract, from the newest statement holding it. With an
    # undated period and two different closes there is no telling which is current: no mark.
    found: dict[tuple, list] = defaultdict(list)
    for s in statements:
        info = instruments(s)
        for row in s["sections"].get("Open Positions", []):
            c = info.get(row.get("Symbol"))
            price = number(row.get("Close Price"))
            if row.get("DataDiscriminator") == "Summary" and c and price is not None:
                found[(s["account"], c["conId"])].append((period_end(s), price, c["multiplier"]))
    marks = {}
    for k, seen in found.items():
        if all(end is not None for end, _, _ in seen):
            marks[k] = max(seen, key=lambda x: x[0])[1:]
        elif len({(p, m) for _, p, m in seen}) == 1:
            marks[k] = seen[0][1:]
    dup_ids = {k for k, n in Counter((t["account"], t["trade_id"]) for t in detail["trades"]).items() if n > 1}

    results, unmapped = [], 0
    for t in detail["trades"]:
        broker = mapping.get(t["account"])
        if not broker:
            unmapped += 1
            continue
        k = (t["account"], t["trade_id"])
        rows = by_trade[k]
        net: dict[str, float] = defaultdict(float)
        for r in rows:
            net[r["conId"]] += r["qty"]
        held = {c: q for c, q in net.items() if abs(q) > 1e-8}
        reason = None
        if k in dup_ids:
            reason = "Duplicate ONE trade ID: its transactions can't be told apart"
        elif missing_by[k] or invalid_by[k] or not rows:
            reason = "Incomplete or ambiguous transaction allocation"
        elif any({"A", "Ex"} & set(r["broker_codes"]) for r in rows):
            reason = "Assignment/exercise cash flow needs separate settlement reconciliation"
        elif t["status"].lower() == "closed" and held:
            reason = "Closed trade leaves broker-allocated quantity; settlement/assignment review needed"
        elif any((broker, c) not in marks for c in held):
            reason = "Missing current broker mark"
        elif any(marks[(broker, c)][1] is None for c in held):
            reason = "Missing contract multiplier"
        elif len({r["currency"] for r in rows}) > 1:
            reason = "Multiple currencies need separate valuation"
        cash = sum(r["proceeds"] + r["commission"] for r in rows)
        value = None if reason else sum(q * marks[(broker, c)][0] * marks[(broker, c)][1] for c, q in held.items())
        pnl = None if reason else cash + value
        results.append({"account": alias(broker), "trade_id": t["trade_id"], "trade_name": t["trade_name"],
                        "ticker": t["underlying"], "status": t["status"], "one_pnl": t["pnl"],
                        "allocation_status": "unavailable" if reason else "matched_statement", "reason": reason,
                        "allocated_groups": len(rows), "missing_groups": len(missing_by[k]),
                        "invalid_rows": len(invalid_by[k]), "broker_lifetime_pnl": pnl,
                        "broker_cash_pnl": cash if rows else None, "broker_market_value": value,
                        "model_difference": t["pnl"] - pnl if pnl is not None and t["pnl"] is not None else None})

    def public(rows):
        return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]

    return {"allocations": public(allocations), "unmatched": public(missing), "invalid_one_rows": invalid,
            "trade_results": results, "unmapped_one_trades": unmapped,
            "broker_allocated_rows": len(consumed), "one_allocated_rows": sum(len(r["one_rows"]) for r in allocations),
            "basis": "statement fills and statement-end marks; ONE model P&L shown alongside"}
