# Ported from TWS Matcher one_reader.py (A3, A5 ghost/unsettled trades).
"""Read ONE's Summary or Detail Report CSV into the canonical leg schema (A3).

ONE's own database is encrypted, so the report export is the integration point; it also
carries ONE's recorded per-share price (AvgOpenPrice), the drift signal reconciliation
hunts. Keeps open legs, signs qty (Buy +, Sell -), parses the OSI symbol (SPX vs SPXW),
and nets legs by (account, tradingClass, listed expiry, strike, right) with a
qty-weighted price. ONE's listed expiry is used, not the OSI one (see match_expiry).
Also finds ghost trades and expired-but-unsettled trades (A5).
"""

from __future__ import annotations

import csv
import glob
import logging
import os
import re
from collections import defaultdict
from datetime import date, datetime, timezone

from trading_hub.core import clock

from . import settlement as market_metrics

log = logging.getLogger(__name__)

# OSI: root letters, optional pad spaces, 6-digit yymmdd, C/P, 8-digit strike*1000
OSI_RE = re.compile(r"^([A-Z]+)\s*(\d{6})([CP])(\d{8})$")
ACCOUNT_ORDER_PREFIX_RE = re.compile(r"^\s*\d+\.\s*")

# Equity-index options are all x100; keep a map in case ONE ever lists others.
DEFAULT_MULTIPLIER = 100.0

DEFAULT_EXPORT_DIRS = [
    os.path.join(os.path.expanduser("~"), "Downloads"),
    os.path.join(os.path.expanduser("~"), "Documents"),   # ONE exports here
]
EXPORT_GLOBS = ("*ONESummaryReport*.csv", "*ONEDetailReport*.csv")


def _f(x, default=0.0):
    try:
        return float(str(x).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def _parse_dmy(s: str):
    """ONE's D/M/YYYY date (e.g. '17/07/2026', or '17/07/2026 9:41 AM' in newer exports) -> 'YYYYMMDD', or None.

    Only the date part is read: newer ONE exports add a time of day after it.
    """
    s = (s or "").strip().split(" ")[0]
    if not s:
        return None
    try:
        return datetime.strptime(s, "%d/%m/%Y").strftime("%Y%m%d")
    except ValueError:
        return None


def is_expired(expiry: str | None, as_of: date | None = None) -> bool:
    """Return whether an option expiry is before the current US trading date.

    Expiry-day positions remain visible until that date has ended.  Using the
    New York calendar also avoids hiding them early when the service runs from
    Australia.
    """
    if not expiry:
        return False
    try:
        expiry_date = datetime.strptime(str(expiry), "%Y%m%d").date()
    except ValueError:
        return False
    trading_date = as_of or clock.us_date()
    return expiry_date < trading_date


def match_expiry(leg: dict) -> str | None:
    """The expiry a ONE leg should be reconciled on.

    ONE carries two dates per leg: the one encoded in the OSI symbol, and the
    ``Expiry`` column (``expiry_listed``) which is the real expiration.  The OSI
    date runs a day late on most legs -- AM-settled monthlies encode the
    Saturday, PM weeklies the Saturday after the Friday close -- so netting on
    it forced a wide fuzzy-match window against IBKR's last-trade date.  The
    listed expiry is the accurate one; fall back to the symbol only if ONE left
    the column blank.
    """
    return leg.get("expiry_listed") or leg.get("expiry")


def normalize_account_name(name: str | None) -> str:
    """Remove ONE's optional report-order prefix (for example ``1.SMSF``).

    ONE adds these numeric prefixes when a report is grouped/sorted by Account.
    They are presentation metadata, not part of the configured account name.
    """
    return ACCOUNT_ORDER_PREFIX_RE.sub("", str(name or "").strip())


def parse_osi(symbol: str):
    """'SPXW  260702P07400000' -> (tradingClass, expiry YYYYMMDD, right, strike)."""
    m = OSI_RE.match(symbol.strip())
    if not m:
        return None
    root, yymmdd, right, strike8 = m.groups()
    expiry = "20" + yymmdd                      # 260702 -> 20260702
    strike = int(strike8) / 1000.0
    return root, expiry, right, strike


def _row_kind(row: list[str]) -> str:
    """Classify a raw CSV row: 'leg', 'trade', 'group', or 'other'.

    LEG rows have 2 leading empty cells; TRADE rows have 1 leading empty cell
    then a non-empty account; group lines are a lone account name."""
    if len(row) >= 3 and row[0] == "" and row[1] == "" and row[2].strip():
        return "leg"
    if len(row) >= 2 and row[0] == "" and row[1].strip():
        return "trade"
    if len(row) >= 1 and row[0].strip() and all(c.strip() == "" for c in row[1:]):
        return "group"
    return "other"


# Default LEG column indices (the standard ONE export order). Overridden per file
# by the leg header row when present, so column reordering in ONE can't break us.
DEFAULT_LEG_COLS = {
    "Account": 2, "TradeId": 3, "Transaction": 5, "Qty": 6, "Symbol": 7,
    "Expiry": 8, "Underlying": 11, "AvgOpenPrice": 12, "CloseDate": 14,
}


def parse_leg_row(row: list[str], cols: dict | None = None,
                  as_of: date | None = None) -> dict | None:
    cols = cols or DEFAULT_LEG_COLS

    def g(name):
        i = cols.get(name)
        return row[i] if (i is not None and i < len(row)) else ""

    account = normalize_account_name(g("Account"))
    trade_id = g("TradeId").strip()
    txn = g("Transaction").strip().lower()
    qty = _f(g("Qty"))
    symbol = g("Symbol").strip()
    expiry_listed = _parse_dmy(g("Expiry").strip())   # ONE's actual expiration (Fri)
    underlying = g("Underlying").strip()
    # Summary reports expose AvgOpenPrice. Detail reports expose each fill as
    # Price; those transactions are collapsed to the remaining open position
    # by _collapse_detail_transactions().
    avg_open = _f(g("AvgOpenPrice") or g("Price"))
    # a blank or unreadable price stays 0.0 for reconciliation (as TM did) but is flagged so Risk shows the trade's
    # P&L as missing instead of costing the leg at zero (Codex on #17)
    price_missing = _f(g("AvgOpenPrice") or g("Price"), None) is None
    close_date = g("CloseDate").strip()

    if not symbol or qty == 0:
        return None
    parsed = parse_osi(symbol)
    if not parsed:
        log.warning("ONE report: unparseable symbol %r", symbol)
        return None
    trading_class, expiry, right, strike = parsed

    signed = qty if txn == "buy" else -qty
    # Prefer ONE's listed expiry because an AM-settled monthly OSI symbol can
    # carry the following Saturday.  ONE may leave an expired leg marked open;
    # it is no longer an economic position and must not become ONE_ONLY.
    expired = is_expired(expiry_listed or expiry, as_of)
    is_open = close_date == "" and not expired
    # ONE never books an expiry for you.  A leg past its expiration that still
    # carries no CloseDate is not a position any more -- keeping it out of
    # net_positions is right -- but ONE's P&L for that trade stays wrong until
    # it is settled, so track it for find_unsettled_trades().
    unsettled = expired and close_date == ""

    return {
        "account": account,
        "trade_id": trade_id,
        "underlying": underlying or trading_class,
        "tradingClass": trading_class,
        "expiry": expiry,                    # from OSI symbol (Sat for AM monthlies)
        "expiry_listed": expiry_listed,      # ONE's actual expiration date (Fri)
        "strike": strike,
        "right": right,
        "multiplier": DEFAULT_MULTIPLIER,
        "qty": signed,
        "open_price": avg_open,              # ONE's recorded per-share commit price
        "comm": _f(g("Commission")),         # this fill's (Detail) or this leg's opening (Summary) commission
        **({"open_price_missing": True} if price_missing else {}),
        "is_open": is_open,
        "is_expired": expired,
        "unsettled_in_one": unsettled,
        "symbol": symbol,
    }


def _collapse_detail_transactions(legs: list[dict]) -> list[dict]:
    """Turn Detail Report transaction history into current open legs.

    ONE's Detail Report contains every buy/sell belonging to each still-open
    trade, including transactions that closed earlier legs. Maintain a moving
    average for additions and preserve it for reductions; fully closed legs
    disappear. This produces the same shape downstream code expects from a
    Summary Report. Every leg of a trade that had a reducing transaction carries
    ``closed_tx`` (how many), so Risk knows P&L was realised that the open legs
    don't show (Codex on #17); a trade without one carries no key.

    Every open leg also carries ``realized``: the trade's P&L so far from its reducing fills at the moving
    average cost, less every commission in the report for that trade (US$, x100). With the open legs at that
    same average cost, realized + unrealised is the trade's total P&L, ONE's own figure. A trade with an
    unreadable fill price carries ``realized_missing`` instead.
    """
    buckets = {}
    reduced: dict = {}
    realized: dict = {}
    bad: set = set()
    for lg in legs:
        key = (lg["account"], lg["trade_id"], lg["tradingClass"],
               lg["expiry"], lg["strike"], lg["right"])
        b = buckets.get(key)
        delta = lg["qty"]
        if b is None:
            b = {"qty": 0.0, "avg": 0.0, "leg": lg.copy()}
            buckets[key] = b

        old_qty = b["qty"]
        new_qty = old_qty + delta
        tk = (lg["account"], lg["trade_id"])
        realized[tk] = realized.get(tk, 0.0) - (lg.get("comm") or 0.0)
        if lg.get("open_price_missing"):
            bad.add(tk)
        if abs(old_qty) >= 1e-9 and old_qty * delta < 0:
            closing = -old_qty if abs(delta) > abs(old_qty) else delta  # the part of this fill that reduces
            realized[tk] += -closing * (lg["open_price"] - b["avg"]) * lg.get("multiplier", DEFAULT_MULTIPLIER)
        if abs(old_qty) < 1e-9 or old_qty * delta > 0:
            total = abs(old_qty) + abs(delta)
            b["avg"] = ((abs(old_qty) * b["avg"] +
                         abs(delta) * lg["open_price"]) / total
                        if total else 0.0)
        elif abs(delta) > abs(old_qty):
            # The transaction crossed through flat and opened the other side.
            b["avg"] = lg["open_price"]
        if abs(old_qty) >= 1e-9 and old_qty * delta < 0:
            tk = (lg["account"], lg["trade_id"])
            reduced[tk] = reduced.get(tk, 0) + 1
        # A partial reduction leaves the remaining position's entry unchanged.
        b["qty"] = new_qty
        b["leg"] = {**b["leg"], "trade_name": lg.get("trade_name")}
        if lg.get("open_price_missing"):
            b["leg"]["open_price_missing"] = True

    out = []
    for b in buckets.values():
        if abs(b["qty"]) < 1e-9:
            continue
        lg = b["leg"]
        lg["qty"] = b["qty"]
        lg["open_price"] = round(b["avg"], 4)
        lg["is_open"] = True
        tk = (lg["account"], lg["trade_id"])
        if reduced.get(tk):
            lg["closed_tx"] = reduced[tk]
        if tk in bad:
            lg["realized_missing"] = True
        else:
            lg["realized"] = round(realized.get(tk, 0.0), 2)
        out.append(lg)
    return out


def _is_leg_header(row):
    return "Symbol" in row and "Transaction" in row and "Qty" in row


def _is_trade_header(row):
    return "TradeName" in row and "TradeId" in row and "Symbol" not in row


def parse_trade_row(row: list[str], cols: dict | None) -> dict:
    """A TRADE summary row -> its header fields (name, status, risk, ids)."""
    cols = cols or {}

    def g(name, default=""):
        i = cols.get(name)
        return row[i].strip() if (i is not None and i < len(row)) else default

    # ONE labels this column per the report's Margin dropdown; under the
    # "Max Absolute Risk" setting it is the trade's worst-case exposure.
    margin_col = next((c for c in ("Margin", "MaxAbsRisk", "Max Abs Risk")
                       if c in cols), None)
    return {
        "account": normalize_account_name(g("Account")),
        "trade_id": g("TradeId"),
        "trade_name": g("TradeName"),
        "status": g("Status"),
        "underlying": g("Underlying"),
        "expiration": _parse_dmy(g("Expiration")),
        "open_date": g("OpenDate"),
        "margin": _f(row[cols[margin_col]]) if margin_col else None,
        "has_margin_column": margin_col is not None,
        # ONE's commissions so far and its own P&L at export time (None when the column is absent or blank)
        "comms": _f(g("Comms"), None) if "Comms" in cols else None,
        "one_report_pnl": _f(g("PnL"), None) if "PnL" in cols else None,
    }


def read_summary_report(path: str, collect_trades: list | None = None,
                        as_of: date | None = None):
    """Parse a ONE report into leg dicts.

    Pass a list as ``collect_trades`` to also receive the TRADE-level summary
    rows; they carry the per-trade risk figure that find_ghost_trades() needs
    and which the leg rows do not expose.
    """
    legs = []
    current_name = None          # TradeName from the most recent TRADE data row
    leg_cols = None              # name->index map from the leg header row
    trade_cols = None            # name->index map from the trade header row
    trade_name_idx = 5           # fallback (old layout); set from trade header
    detail_mode = False
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        for row in reader:
            if not row:
                continue
            # header rows define column positions (ONE lets you reorder columns)
            if _is_leg_header(row):
                leg_cols = {name: i for i, name in enumerate(row) if name}
                detail_mode = "Price" in leg_cols and "AvgOpenPrice" not in leg_cols
                continue
            if _is_trade_header(row):
                trade_cols = {name: i for i, name in enumerate(row) if name}
                trade_name_idx = trade_cols.get("TradeName", trade_name_idx)
                continue
            kind = _row_kind(row)
            if kind == "trade":
                current_name = (row[trade_name_idx].strip()
                                if len(row) > trade_name_idx else "") or None
                if collect_trades is not None:
                    collect_trades.append(parse_trade_row(row, trade_cols))
            elif kind == "leg":
                leg = parse_leg_row(row, leg_cols, as_of)
                if leg:
                    leg["trade_name"] = current_name   # the combo name
                    legs.append(leg)
    return _collapse_detail_transactions(legs) if detail_mode else legs


def net_positions(legs: list[dict]) -> list[dict]:
    """Net OPEN legs by economic identity into canonical position rows."""
    buckets: dict[tuple, dict] = {}
    for lg in legs:
        if not lg["is_open"]:
            continue
        key = (lg["account"], lg["tradingClass"], match_expiry(lg),
               lg["strike"], lg["right"])
        b = buckets.setdefault(key, {
            "account": lg["account"],
            "underlying": lg["underlying"],
            "tradingClass": lg["tradingClass"],
            "expiry": match_expiry(lg),
            "expiry_osi": lg["expiry"],
            "strike": lg["strike"],
            "right": lg["right"],
            "multiplier": lg["multiplier"],
            "qty": 0.0,
            "_px_num": 0.0,      # sum |qty| * price  -> qty-weighted avg
            "_px_den": 0.0,
            "trade_ids": set(),
        })
        b["qty"] += lg["qty"]
        b["_px_num"] += abs(lg["qty"]) * lg["open_price"]
        b["_px_den"] += abs(lg["qty"])
        b["trade_ids"].add(lg["trade_id"])

    out = []
    for b in buckets.values():
        if abs(b["qty"]) < 1e-9:             # fully flattened -> not a position
            continue
        avg = b["_px_num"] / b["_px_den"] if b["_px_den"] else 0.0
        out.append({
            "account": b["account"],
            "underlying": b["underlying"],
            "tradingClass": b["tradingClass"],
            "expiry": b["expiry"],              # ONE's real expiration date
            "expiry_osi": b["expiry_osi"],      # as encoded in the OSI symbol
            "strike": b["strike"],
            "right": b["right"],
            "multiplier": b["multiplier"],
            "qty": b["qty"],
            "avg_price": round(avg, 4),
            "source": "ONE",
            "trade_ids": sorted(b["trade_ids"]),
        })
    out.sort(key=lambda r: (r["account"], r["underlying"], r["expiry"],
                            r["strike"], r["right"]))
    return out


def _pretty_expiry(e):
    return f"{e[:4]}-{e[4:6]}-{e[6:]}" if e and len(e) == 8 else e


def find_default_csv(search_dirs=None) -> str | None:
    """Newest supported ONE report in the export folders, or None.

    from: TM one_reader.py find_default_csv. TM fell back to a bundled sample; here a
    missing export stays missing, so the page says so instead of reconciling old data.
    """
    dirs = search_dirs or DEFAULT_EXPORT_DIRS
    hits = []
    for d in dirs:
        for pattern in EXPORT_GLOBS:
            hits += glob.glob(os.path.join(os.path.expanduser(d), pattern))
    return max(hits, key=os.path.getmtime) if hits else None


def extract_one_trades(legs: list[dict]) -> list[dict]:
    """Group open ONE legs by (account, trade_id) to reconstruct active ONE trades."""
    grouped = defaultdict(list)
    for lg in legs:
        if lg.get("is_open"):
            grouped[(lg["account"], lg.get("trade_id"))].append(lg)

    trades = []
    for (acct, tid), tlegs in grouped.items():
        name = next((l.get("trade_name") for l in tlegs if l.get("trade_name")),
                    None) or (f"Trade #{tid}" if tid else "Open Trade")
        und = next((l.get("underlying") for l in tlegs if l.get("underlying")),
                   tlegs[0].get("tradingClass"))
        trades.append({
            "account": acct,
            "trade_id": tid,
            "trade_name": name,
            "underlying": und,
            "legs": tlegs,
        })
    return trades


def find_ghost_trades(trade_rows: list[dict], legs: list[dict]) -> list[dict]:
    """ONE trades that report as Open but were never made into a position.

    A Flex import writes transactions first and materialises a position in the
    wizard's "link trades into positions" step.  If that step is left
    incomplete, the trade still shows in the Reports/Trade Log views -- so its
    legs land in this reader and reconcile fine -- while ONE holds no position
    for it.  Such a trade cannot be selected in the Analysis window, so its legs
    can never be adjusted, and ONE models no risk for it.

    The tell is a zero risk figure on a trade that still holds open legs: no
    real position has zero worst-case exposure.  A missing trade name is
    corroborating (the wizard names a trade when it creates the position) but
    is too weak on its own -- a hand-built trade may simply be unnamed.
    """
    open_legs = defaultdict(list)
    for lg in legs:
        if lg.get("is_open"):
            open_legs[(lg["account"], lg.get("trade_id"))].append(lg)

    ghosts = []
    for t in trade_rows:
        # Without the risk column there is nothing to test; stay silent rather
        # than flag every trade in the export.
        if not t.get("has_margin_column") or t.get("margin") is None:
            continue
        if str(t.get("status", "")).lower() != "open":
            continue
        tlegs = open_legs.get((t["account"], t["trade_id"]), [])
        if not tlegs or abs(t["margin"]) > 1e-9:
            continue
        reasons = ["ONE models no risk for it (Max Abs Risk = 0)"]
        if not t["trade_name"]:
            reasons.append("it has no trade name")
        ghosts.append({
            "account": t["account"],
            "trade_id": t["trade_id"],
            "trade_name": t["trade_name"] or f"(unnamed trade #{t['trade_id']})",
            "underlying": t["underlying"],
            "expiration": t["expiration"],
            "open_date": t["open_date"],
            "margin": t["margin"],
            "leg_count": len(tlegs),
            "reasons": reasons,
            "legs": [{
                "tradingClass": l["tradingClass"], "expiry": match_expiry(l),
                "strike": l["strike"], "right": l["right"],
                "qty": l["qty"], "open_price": l["open_price"],
            } for l in sorted(tlegs, key=lambda x: (x["strike"], x["right"]))],
        })
    ghosts.sort(key=lambda g: (g["account"], g["trade_id"]))
    return ghosts


def find_unsettled_trades(legs: list[dict]) -> list[dict]:
    """ONE trades holding legs that expired but were never settled.

    IBKR drops an expired option from positions, and this reader stops treating
    it as open, so the leg quietly leaves the reconciliation on the day after
    expiry -- both sides go silent and every account reads MATCH.  ONE, though,
    only books the expiry when the user does, so the trade's realised P&L stays
    wrong, by the whole value of the legs, indefinitely.

    ``pnl_if_worthless`` is what ONE will realise if the legs are settled at
    zero.  That is the common case but not the only one: a leg that finished in
    the money was exercised or assigned and has to be settled at its intrinsic
    value instead, so the figure is a reference, not an instruction.
    """
    grouped = defaultdict(list)
    for lg in legs:
        if lg.get("unsettled_in_one"):
            grouped[(lg["account"], lg.get("trade_id"))].append(lg)

    out = []
    for (acct, tid), tlegs in grouped.items():
        name = next((l.get("trade_name") for l in tlegs if l.get("trade_name")),
                    None) or (f"Trade #{tid}" if tid else "Open Trade")
        pnl = sum(-l["qty"] * l["open_price"] * (l.get("multiplier") or
                                                 DEFAULT_MULTIPLIER)
                  for l in tlegs)
        out.append({
            "account": acct,
            "trade_id": tid,
            "trade_name": name,
            "underlying": next((l.get("underlying") for l in tlegs
                                if l.get("underlying")), None),
            "expiry": min(l.get("expiry_listed") or l["expiry"] for l in tlegs),
            "pnl_if_worthless": round(pnl, 2),
            "legs": [{
                "tradingClass": l["tradingClass"],
                "expiry": match_expiry(l), "strike": l["strike"],
                "right": l["right"], "qty": l["qty"],
                "open_price": l["open_price"],
                "multiplier": l.get("multiplier") or DEFAULT_MULTIPLIER,
            } for l in sorted(tlegs, key=lambda x: (x["right"], x["strike"]))],
        })
    out.sort(key=lambda t: (t["expiry"], t["account"], str(t["trade_id"])))
    return out


def apply_settlement(trades: list[dict], closes: dict) -> list[dict]:
    """Price unsettled expiries against the print that actually settled them.

    ``closes`` is ``market_metrics.collect_settlement_closes()`` output. Each
    leg gains ``settle_price`` -- the value to type into ONE, which is the leg's
    intrinsic value against the settlement print and 0 only if it finished out
    of the money -- and each trade gains ``pnl_settled``, the realised P&L that
    follows from those values.

    ``pnl_if_worthless`` and the settled figure agree more often than they
    deserve to, because a balanced condor's intrinsics cancel; they part company
    the moment the print lands inside the structure, which is exactly when
    guessing zero costs real money. Trades whose print could not be fetched are
    left untouched and every renderer falls back to the worthless case.
    """
    for t in trades or []:
        legs = t.get("legs") or []
        rec = closes.get((str(t.get("underlying") or "").upper(),
                          str(t.get("expiry"))))
        if not rec or not legs:
            continue
        klass = next((l.get("tradingClass") for l in legs
                      if l.get("tradingClass")), None)
        basis = market_metrics.settlement_basis(klass, t.get("underlying"))
        px = rec.get(basis)
        if px is None:
            continue

        net = 0.0
        for l in legs:
            strike = l.get("strike")
            if strike is None:
                continue
            intrinsic = (max(0.0, px - strike) if l.get("right") == "C"
                         else max(0.0, strike - px))
            l["settle_price"] = round(intrinsic, 2)
            l["itm"] = l["settle_price"] > 0
            net += (l["settle_price"] * l["qty"]
                    * (l.get("multiplier") or DEFAULT_MULTIPLIER))

        cash = market_metrics.is_cash_settled(klass, t.get("underlying"))
        t["settlement"] = {
            "price": px,
            "basis": basis,
            "bar_date": rec.get("bar_date"),
            # an AM settlement is the SOQ, not the index's own open
            "approximate": basis == "open",
            "provisional": bool(rec.get("provisional")),
            "cash_settled": cash,
            "assigned_shares": (not cash) and any(l.get("itm") for l in legs),
            "itm_legs": sum(1 for l in legs if l.get("itm")),
        }
        t["net_settlement"] = round(net, 2)
        t["pnl_settled"] = round(t["pnl_if_worthless"] + net, 2)
    return trades


def settlement_note(trade: dict) -> str:
    """One line naming the print each settle price was struck against."""
    st = trade.get("settlement") or {}
    kind = "open (SOQ proxy)" if st.get("basis") == "open" else "close"
    bits = [f"{trade.get('underlying')} settled {st.get('price'):,.2f} "
            f"-- {_pretty_expiry(st.get('bar_date'))} {kind}",
            f"{st.get('itm_legs', 0)} of {len(trade.get('legs') or [])} legs ITM"]
    if trade.get("net_settlement") is not None:
        bits.append(f"net settlement {trade['net_settlement']:+,.2f}")
    if st.get("approximate"):
        bits.append("AM-settled: verify against the official SET/RLS print")
    if st.get("provisional"):
        bits.append("session still open, provisional")
    if st.get("assigned_shares"):
        bits.append("physically settled: ITM legs deliver shares")
    return "  |  ".join(bits)


def settled_pnl(trade: dict) -> float:
    """Realised P&L for an unsettled expiry: priced if we have the print."""
    v = trade.get("pnl_settled")
    return v if v is not None else trade.get("pnl_if_worthless", 0.0)


def build_one_snapshot(path: str, as_of: date | None = None) -> dict:
    """Read a ONE Summary/Detail Report CSV -> canonical ONE snapshot dict.

    ``as_of`` is the US trading date used to decide expiry (tests pin it).
    """
    trade_rows = []
    legs = read_summary_report(path, collect_trades=trade_rows, as_of=as_of)
    positions = net_positions(legs)
    trades = extract_one_trades(legs)
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "source": "ONE/SummaryReport",
        "source_file": path,
        "source_mtime": os.path.getmtime(path) if os.path.exists(path) else None,
        "accounts": sorted({p["account"] for p in positions}),
        "positions": positions,
        "trades": trades,
        "ghost_trades": find_ghost_trades(trade_rows, legs),
        "unsettled_trades": find_unsettled_trades(legs),
        "raw_legs": legs,
    }


