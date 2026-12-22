"""ONE import file: today's IBKR fills as a Flex-format CSV for ONE.  (A9; BUG-1, BUG-3, BUG-14, BUG-15)

# from: TWS Matcher flex_export.py (project-folder copy). Changes: the
# execution journal is passed in and returned (the caller keeps it in SQLite)
# instead of a JSON file; BUG-1 fixed (journal age uses ``now``); the time zone
# is a setting (positions.flex_timezone); no CLI, and import_store.py writes the files.

ONE still needs its manual "link trades into positions" step after import,
but the typing is gone.

Format ONE imports (decoded from Bhavik's ONEImportTest.csv):
    DateTime,Buy/Sell,AssetClass,Symbol,Quantity,TradePrice,IBCommission,
    UnderlyingSymbol,NetCash
  - DateTime  = "YYYYMMDD,HHMMSS" in ONE's local time zone
  - Symbol    = OSI: root(6, space-padded)+yymmdd+C/P+strike*1000(8)
  - Quantity  = signed (BUY +, SELL -)
  - NetCash   = -(signedQty * price * multiplier) + commission

One file per IBKR account (ONE imports per account). An account whose position
changes are not fully explained by the fills it has is POSSIBLY_INCOMPLETE.
"""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import canonical as canonical_engine

DEFAULT_TZ = "Australia/Sydney"          # ONE runs in local time (same rules as Melbourne); as live TM
TRADING_TZ = ZoneInfo("America/New_York")

HEADER = ["DateTime", "Buy/Sell", "AssetClass", "Symbol", "Quantity",
          "TradePrice", "IBCommission", "UnderlyingSymbol", "NetCash"]

COMPLETE = "COMPLETE"
POSSIBLY_INCOMPLETE = "POSSIBLY_INCOMPLETE"
JOURNAL_VERSION = 2


# Index roots that are AM-settled 3rd-Friday MONTHLIES: IBKR reports the
# last-trade day (Thursday); the OSI/expiration date ONE wants is the Friday.
# (The W-suffixed classes SPXW/RUTW and QQQ/SPY are PM-settled: last-trade ==
# expiration, so no shift.)
AM_MONTHLY_ROOTS = {"SPX", "RUT", "NDX", "DJX", "OEX", "XSP"}


# from: live TWS Matcher flex_export.py actual_expiry / osi_symbol (18 Dec).
def actual_expiry(tradingClass: str, expiry: str) -> str:
    """IBKR last-trade date -> real expiration for AM-settled monthlies: the
    next weekday.  Usually Thursday -> Friday, but when the Friday is a market
    holiday the whole cycle moves a day earlier (Jun-2027 SPX: last trade Wed
    16th, expiration Thu 17th, Juneteenth observed Fri 18th).  Everything
    else passes through unchanged."""
    if tradingClass in AM_MONTHLY_ROOTS and len(str(expiry)) == 8:
        try:
            d = datetime.strptime(expiry, "%Y%m%d")
        except ValueError:
            return expiry
        d += timedelta(days=1)
        while d.weekday() >= 5:
            d += timedelta(days=1)
        return d.strftime("%Y%m%d")
    return expiry


def osi_symbol(tradingClass: str, expiry: str, right: str, strike: float,
               local_symbol: str | None = None) -> str:
    """SPXW, 20260702, P, 7350 -> 'SPXW  260702P07350000' (uses real expiration).

    IBKR's localSymbol for an option already is this OSI symbol, built from
    the exchange's real expiration date, so it wins whenever it agrees with
    the contract's root, right and strike (ONE rejected 'SPX 270616C07750000'
    for the Juneteenth-shifted Jun-2027 monthly).  The derived date is the fallback.
    """
    root = tradingClass.ljust(6)              # 6-char, space-padded
    strike8 = f"{int(round(strike * 1000)):08d}"
    local = str(local_symbol or "")
    if (len(local) == 21 and local[:6] == root and local[6:12].isdigit()
            and local[12] == right and local[13:] == strike8):
        return local
    yymmdd = actual_expiry(tradingClass, expiry)[2:8]
    return f"{root}{yymmdd}{right}{strike8}"


def fmt_datetime(t: str, tz=None) -> str:
    """'2026-06-23 20:08:11+00:00' (UTC) -> local-tz '20260624,060811'.
    ONE/IBKR-Flex use LOCAL time, so convert from the fill's UTC before writing."""
    s = str(t)
    dt = None
    for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s.split(".")[0], fmt)
            break
        except ValueError:
            continue
    if dt is None:
        return s
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if tz is not None:
        dt = dt.astimezone(tz)
    return dt.strftime("%Y%m%d,%H%M%S")


def is_option_leg(f: dict) -> bool:
    if f.get("secType") not in (None, "OPT"):     # exclude STK, BAG/COMB
        return False
    return f.get("right") in ("C", "P") and f.get("strike") and f.get("expiry")


def _option_key(item: dict) -> tuple | None:
    """Economic option identity used to validate fills against position moves."""
    if not is_option_leg(item):
        return None
    account = str(item.get("account") or "").strip()
    if not account:
        return None
    return (
        account,
        str(item.get("tradingClass") or item.get("underlying") or ""),
        str(item.get("expiry") or ""),
        float(item.get("strike") or 0),
        str(item.get("right") or ""),
    )


def _key_text(key: tuple) -> str:
    return json.dumps(list(key), separators=(",", ":"))


def _key_tuple(value: str) -> tuple:
    account, trading_class, expiry, strike, right = json.loads(value)
    return account, trading_class, expiry, float(strike), right


def _signed_fill_qty(fill: dict) -> float:
    shares = abs(float(fill.get("shares") or 0))
    return shares if fill.get("side") == "BOT" else -shares


def fill_identity(fill: dict) -> str:
    """Stable execution identity; execId is authoritative when supplied."""
    exec_id = str(fill.get("execId") or "").strip()
    if exec_id:
        return f"exec:{str(fill.get('account') or '').strip()}:{exec_id}"
    fallback = [
        fill.get("account"), fill.get("time"), fill.get("permId"),
        fill.get("orderId"), fill.get("tradingClass"), fill.get("expiry"),
        fill.get("strike"), fill.get("right"), fill.get("side"),
        fill.get("shares"), fill.get("price"),
    ]
    return "fallback:" + json.dumps(
        fallback, separators=(",", ":"), default=str)


def _parse_fill_time(value) -> datetime | None:
    s = str(value or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        try:
            dt = datetime.strptime(s.split(".")[0], "%Y-%m-%d %H:%M:%S%z")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _trading_date(snapshot: dict, now: datetime | None = None) -> str:
    if now is None:
        try:
            now = datetime.fromisoformat(str(snapshot.get("captured_at") or ""))
        except ValueError:
            now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(TRADING_TZ).date().isoformat()


def _position_map(legs: list[dict]) -> dict[str, float]:
    positions: dict[str, float] = defaultdict(float)
    for leg in legs or []:
        key = _option_key(leg)
        if key:
            positions[_key_text(key)] += float(leg.get("qty") or 0)
    return {key: qty for key, qty in positions.items() if abs(qty) > 1e-9}


def _fill_map(fills: list[dict]) -> dict[str, float]:
    quantities: dict[str, float] = defaultdict(float)
    for fill in fills or []:
        key = _option_key(fill)
        if key:
            quantities[_key_text(key)] += _signed_fill_qty(fill)
    return dict(quantities)


def is_advisor_master(account) -> bool:
    """IBKR Financial Advisor master IDs start with F and hold no positions."""
    return str(account or "").strip().upper().startswith("F")


def drop_covered_master_fills(others: list[dict], master_fills: list[dict]):
    """Drop advisor-master fills that the client accounts' own fills already cover.

    # from: live TWS Matcher flex_export.py drop_covered_master_fills (2 Dec).
    A session connected when IBKR allocates the order receives each client's
    execution as well as the master's, so the master copy is a duplicate. The
    client copies can carry a different price and time (IBKR re-books them at
    the order's average price at the end of the day: 1 Dec RUT butterfly,
    master 19.13/19.14/19.15, clients 19.13875), so the match is by contract
    and side. Live TM drops the master's fills when the clients' shares reach
    at least the master's (clients can over-cover: an allocation plus a later
    client-only fill, or the original executions plus the re-booking). Here
    only client fills that look like the same allocation count towards that:
    price inside the master's price range and not earlier than the master's
    first fill (Codex on #9). Otherwise the master keeps them (and the file
    stays POSSIBLY_INCOMPLETE unless allocation explains them).
    Returns ``(others, remaining_master_fills)``.
    """
    def side_key(f):
        return _option_key(f)[1:] + (f.get("side"),)

    masters: dict[tuple, list[dict]] = defaultdict(list)
    for f in master_fills:
        masters[side_key(f)].append(f)
    clients: dict[tuple, list[dict]] = defaultdict(list)
    for f in others:
        if _option_key(f) and not is_advisor_master(f.get("account")):
            clients[side_key(f)].append(f)

    def shares(rows):
        return sum(abs(float(r.get("shares") or 0)) for r in rows)

    covered = set()
    for k, ms in masters.items():
        lo = min(float(m.get("price") or 0) for m in ms) - 1e-6
        hi = max(float(m.get("price") or 0) for m in ms) + 1e-6
        first = min((t for t in (_parse_fill_time(m.get("time")) for m in ms) if t), default=None)
        if first is None:
            continue
        def same_allocation(c):
            t = _parse_fill_time(c.get("time"))
            return t is not None and t >= first and lo <= float(c.get("price") or 0) <= hi

        same_alloc = [c for c in clients.get(k) or [] if same_allocation(c)]
        q = shares(ms)
        if q > 0 and shares(same_alloc) >= q - 1e-9:
            covered.add(k)
    return others, [f for f in master_fills if side_key(f) not in covered]


def _share_remainder(group: list[dict], others: list[dict], clients: dict,
                     master: str, contract: tuple) -> list[dict]:
    """Book what the clients' own executions leave of a master order.

    TWS may report one client's allocation and not the other's (21 Dec 2026
    RUT butterflies: SMSF arrived, the margin account did not), and partial
    fills of 1 cannot be split whole between two accounts. IBKR books each
    client at the order's average price, so each remaining client gets one row
    at the average of what is left. Returns [] unless the clients' unexplained
    position changes equal the uncovered master quantity exactly.
    """
    if len({f.get("side") for f in group}) != 1:
        return []
    prices = [float(f.get("price") or 0) for f in group]
    times = [t for t in (_parse_fill_time(f.get("time")) for f in group) if t]
    if not times:
        return []

    def is_copy(f: dict) -> bool:
        key, when = _option_key(f), _parse_fill_time(f.get("time"))
        return bool(key and key[1:] == contract and f.get("side") == group[0].get("side")
                    and not is_advisor_master(key[0]) and when and when >= min(times)
                    and min(prices) - 1e-6 <= float(f.get("price") or 0) <= max(prices) + 1e-6)

    def shares(rows: list[dict]) -> float:
        return sum(abs(float(f.get("shares") or 0)) for f in rows)

    def value(rows: list[dict]) -> float:
        return sum(abs(float(f.get("shares") or 0)) * float(f.get("price") or 0) for f in rows)

    copies = [f for f in others if is_copy(f)]
    total = shares(group)
    left = total - shares(copies)
    wanted = {account: abs(qty) for account, qty in clients.items()}
    if (left <= 1e-9 or abs(sum(wanted.values()) - left) > 1e-9
            or any(abs(n - round(n)) > 1e-9 for n in wanted.values())):
        return []
    price = round((value(group) - value(copies)) / left, 6)
    if not min(prices) - 1e-6 <= price <= max(prices) + 1e-6:
        return []
    commissions = [f.get("commission") for f in group]
    last = max(group, key=lambda f: (str(f.get("time") or ""), str(f.get("execId") or "")))
    exec_id = str(last.get("execId") or "").strip()
    return [{
        **last,
        "account": account,
        "shares": float(round(n)),
        "price": price,
        "commission": (None if any(c is None for c in commissions) else
                       sum(float(c) for c in commissions) * n / total),
        "execId": f"{exec_id}/{account}/avg" if exec_id else "",
        "allocated_from": master,
    } for account, n in sorted(wanted.items())]


def allocate_advisor_fills(fills: list[dict], baseline: dict,
                           positions: dict) -> list[dict]:
    """Move fills booked to an advisor master onto its client accounts.

    TWS reports an advisor (F...) order's executions under the master; a
    fresh API session never sees the client allocations, while the positions
    land in the client accounts.  Left alone, the master's ONE file
    holds every fill and the client files are empty.  A master's fills for a
    contract are split only when the client accounts' unexplained position
    changes for that contract add up exactly to them, and every share splits
    whole, or when they equal what the clients' own reported executions leave
    over (_share_remainder); otherwise they stay on the master, which keeps it
    flagged POSSIBLY_INCOMPLETE.
    """
    master_fills = [f for f in fills
                    if _option_key(f) and is_advisor_master(f.get("account"))]
    if not master_fills:
        return fills
    others = [f for f in fills if not any(f is m for m in master_fills)]

    others, master_fills = drop_covered_master_fills(others, master_fills)
    if not master_fills:
        return others

    other_qty = _fill_map(others)
    unexplained: dict[tuple, dict[str, float]] = defaultdict(dict)
    for key_text in set(baseline) | set(positions) | set(other_qty):
        key = _key_tuple(key_text)
        if is_advisor_master(key[0]):
            continue
        moved = (float(positions.get(key_text, 0)) -
                 float(baseline.get(key_text, 0)) -
                 float(other_qty.get(key_text, 0)))
        if abs(moved) > 1e-9:
            unexplained[key[1:]][key[0]] = moved

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for fill in master_fills:
        key = _option_key(fill)
        groups[(key[0],) + key[1:]].append(fill)

    traded: dict[tuple, int] = defaultdict(int)     # how many masters traded each contract on each side
    for (_, *contract), group in groups.items():
        traded[tuple(contract), sum(_signed_fill_qty(f) for f in group) > 0] += 1

    allocated = list(others)
    for (master, *contract), group in groups.items():
        total = sum(_signed_fill_qty(f) for f in group)
        if traded[tuple(contract), total > 0] > 1:
            # nothing says which client belongs to which master, and both would claim the same shares (23 Dec 2026)
            allocated.extend(group)
            continue
        clients = {account: qty
                   for account, qty in unexplained.get(tuple(contract), {}).items()
                   if qty * total > 0}
        split = []
        if clients and abs(sum(clients.values()) - total) <= 1e-9:
            for fill in group:
                shares = abs(float(fill.get("shares") or 0))
                parts = {account: shares * qty / total
                         for account, qty in clients.items()}
                if any(abs(n - round(n)) > 1e-9 or round(n) <= 0
                       for n in parts.values()):
                    split = []
                    break
                for account, n in sorted(parts.items()):
                    n = round(n)
                    commission = fill.get("commission")
                    exec_id = str(fill.get("execId") or "").strip()
                    split.append({
                        **fill,
                        "account": account,
                        "shares": float(n),
                        "commission": (None if commission is None else
                                       float(commission) * n / shares),
                        "execId": f"{exec_id}/{account}" if exec_id else "",
                        "allocated_from": master,
                    })
        if not split and clients:
            split = _share_remainder(group, others, clients, master, tuple(contract))
        allocated.extend(split or group)
    return allocated


def update_execution_journal(ibkr_snapshot: dict, journal: dict | None = None,
                             now: datetime | None = None):
    """Persist and validate the current US trading day's option executions.

    ``journal`` is the state this returned last time (or None). Returns
    ``(snapshot_with_merged_fills, completeness_by_account, new_journal)``; the
    caller stores ``new_journal``. The
    baseline is the prior session's ending positions when available; on first
    use it is inferred from current positions less the full-day executions TWS
    supplied. Later position changes without matching executions are therefore
    visible and block a normal ONE import file.
    """
    trade_date = _trading_date(ibkr_snapshot, now)
    state = journal if isinstance(journal, dict) else {}
    if state.get("version") != JOURNAL_VERSION:
        state = {}
    current_positions = _position_map(ibkr_snapshot.get("legs", []))
    raw_fills = ibkr_snapshot.get("fills_today", []) or []

    captured = []
    unassigned = []
    passthrough_fills = []
    for fill in raw_fills:
        if not is_option_leg(fill):
            passthrough_fills.append(fill)
            continue
        fill_dt = _parse_fill_time(fill.get("time"))
        if (fill_dt and
                fill_dt.astimezone(TRADING_TZ).date().isoformat() != trade_date):
            continue
        if not str(fill.get("account") or "").strip():
            unassigned.append(fill)
            continue
        captured.append(fill)

    if state.get("trade_date") == trade_date:
        stored_fills = state.get("fills") or {}
        stored_unassigned = state.get("unassigned_fills") or {}
        baseline = state.get("baseline_positions") or {}
        baseline_source = state.get("baseline_source") or "persisted"
    else:
        stored_fills = {}
        stored_unassigned = {}
        previous_positions = state.get("positions") or {}
        previous_updated = state.get("updated_at")
        use_previous = bool(previous_positions and previous_updated)
        if use_previous:
            try:
                updated = datetime.fromisoformat(previous_updated)
                age = (now or datetime.now(timezone.utc)) - updated  # BUG-1
                use_previous = age <= timedelta(days=7)
            except (TypeError, ValueError):
                use_previous = False
        baseline = dict(previous_positions) if use_previous else {}
        baseline_source = (
            "previous_session" if use_previous else "inferred_first_capture")

    for fill in captured:
        identity = fill_identity(fill)
        old = stored_fills.get(identity)
        # A later callback often adds commission. Keep the richer version
        # without creating a duplicate execution.
        if (old and old.get("commission") is not None and
                fill.get("commission") is None):
            fill = {**fill, 'commission': old['commission']}
        stored_fills[identity] = fill
    for fill in unassigned:
        stored_unassigned[fill_identity(fill)] = fill

    # The journal keeps every execution version it has seen (an audit
    # trail); a correction supersedes its original and a 0-share correction
    # cancels it, so only the effective executions count from here on.
    merged_fills, cancelled = canonical_engine.apply_execution_corrections(
        list(stored_fills.values()))
    merged_fills.sort(key=lambda row: str(row.get("time") or ""))
    fill_quantities = _fill_map(merged_fills)

    if baseline_source == "inferred_first_capture":
        keys = set(current_positions) | set(fill_quantities)
        baseline = {
            key: current_positions.get(key, 0.0) - fill_quantities.get(key, 0.0)
            for key in keys
            if abs(current_positions.get(key, 0.0) -
                   fill_quantities.get(key, 0.0)) > 1e-9
        }
        baseline_source = "inferred_baseline"

    merged_fills = allocate_advisor_fills(merged_fills, baseline,
                                          current_positions)
    merged_fills.sort(key=lambda row: str(row.get("time") or ""))
    fill_quantities = _fill_map(merged_fills)

    discrepancies: dict[str, list[dict]] = defaultdict(list)
    keys = set(baseline) | set(fill_quantities) | set(current_positions)
    for key_text in keys:
        expected = (float(baseline.get(key_text, 0)) +
                    float(fill_quantities.get(key_text, 0)))
        actual = float(current_positions.get(key_text, 0))
        if abs(expected - actual) <= 1e-9:
            continue
        account, trading_class, expiry, strike, right = _key_tuple(key_text)
        discrepancies[account].append({
            "instrument": f"{trading_class} {expiry} {strike:g}{right}",
            "expected_qty": expected,
            "position_qty": actual,
            "unexplained_qty": actual - expected,
        })

    accounts = {
        str(account) for account in (ibkr_snapshot.get("managed_accounts") or [])
        if str(account).strip()
    }
    accounts.update(_key_tuple(key)[0] for key in current_positions)
    accounts.update(str(fill.get("account")) for fill in merged_fills
                    if str(fill.get("account") or "").strip())
    completeness = {}
    unassigned_ids = sorted(stored_unassigned)
    unassigned_issue = ({
        "instrument": "option execution without destination account",
        "execution_ids": unassigned_ids,
    } if unassigned_ids else None)
    for account in sorted(accounts):
        issues = list(discrepancies.get(account, []))
        if unassigned_issue:
            issues.append(unassigned_issue)
        completeness[account] = {
            "status": POSSIBLY_INCOMPLETE if issues else COMPLETE,
            "trade_date": trade_date,
            "fill_count": sum(1 for fill in merged_fills
                              if str(fill.get("account")) == account),
            "baseline_source": baseline_source,
            "discrepancies": issues,
            # BUG-15: IBKR reports commission a moment after the fill. Until it
            # does, that row's NetCash leaves the commission out. Shown as a
            # warning, not a block: the next cycle (seconds later) fills it in.
            "commission_pending": sum(
                1 for fill in merged_fills
                if str(fill.get("account")) == account
                and fill.get("commission") is None),
        }
    if unassigned_ids:
        completeness["UNASSIGNED"] = {
            "status": POSSIBLY_INCOMPLETE,
            "trade_date": trade_date,
            "fill_count": len(unassigned_ids),
            "baseline_source": baseline_source,
            "discrepancies": [unassigned_issue],
        }

    state = {
        "version": JOURNAL_VERSION,
        "trade_date": trade_date,
        "updated_at": (now or datetime.now(timezone.utc)).isoformat(),
        "baseline_source": baseline_source,
        "baseline_positions": baseline,
        "positions": current_positions,
        "fills": stored_fills,
        "unassigned_fills": stored_unassigned,
        "completeness": completeness,
    }
    passthrough_fills, cancelled_other = canonical_engine.apply_execution_corrections(
        passthrough_fills)
    combined = {}
    for fill in merged_fills + list(stored_unassigned.values()) + passthrough_fills:
        combined[fill_identity(fill)] = fill
    all_fills = sorted(combined.values(), key=lambda row: str(row.get("time") or ""))
    gone = {}
    for fill in (cancelled + cancelled_other +
                 list(ibkr_snapshot.get("cancelled_fills") or [])):
        gone[fill_identity(fill)] = fill
    return {**ibkr_snapshot, "fills_today": all_fills,
            "cancelled_fills": sorted(gone.values(),
                                      key=lambda row: str(row.get("time") or ""))}, completeness, state


def _num(x: float, places: int = 6) -> str:
    """Plain decimal without float noise or rounding to 6 significant digits.

    # from: live TWS Matcher flex_export.py _num. ``:g`` wrote 19.13875 as
    # 19.1388 and NetCash 12345.67 as 12345.7.
    """
    s = f"{round(float(x), places):.{places}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def fill_to_row(f: dict, tz=None) -> list:
    shares = abs(float(f["shares"]))
    signed = shares if f["side"] == "BOT" else -shares
    price = float(f["price"])
    mult = float(f.get("multiplier") or 100.0)
    commission = f.get("commission")
    comm = float(commission) if commission is not None else 0.0
    net_cash = -(signed * price * mult) + comm
    return [
        fmt_datetime(f["time"], tz),
        "BUY" if signed > 0 else "SELL",
        "OPT",
        osi_symbol(f["tradingClass"], f["expiry"], f["right"], float(f["strike"]),
                   f.get("localSymbol")),
        _num(signed),
        _num(price),
        ("" if commission is None else _num(comm)),
        f["underlying"],
        _num(net_cash, 2),
    ]


def _resolve_tz(tz_name):
    try:
        return ZoneInfo(tz_name or DEFAULT_TZ)
    except Exception:
        return ZoneInfo(DEFAULT_TZ)


def generate(ibkr_snapshot: dict, tz_name: str = None):
    """Returns ({account: [rows]}, skipped). Times are written in tz_name so ONE
    (local time) reads the right trade date."""
    tz = _resolve_tz(tz_name)
    by_acct: dict = defaultdict(list)
    skipped = 0
    for f in ibkr_snapshot.get("fills_today", []):
        if not is_option_leg(f) or not str(f.get("account") or "").strip():
            skipped += 1
            continue
        by_acct[f["account"]].append(fill_to_row(f, tz))
    return by_acct, skipped


def to_csv(rows: list[list]) -> str:
    """One account's rows as the CSV text ONE imports."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(HEADER)
    w.writerows(rows)
    return buf.getvalue()


def file_name(account_label: str, trade_date: str, status: str) -> str:
    """A file that may be missing fills says so in its name, so it can't be imported by mistake."""
    stem = f"ONE_import_{account_label}_{trade_date.replace('-', '')}"
    return f"{stem}_POSSIBLY_INCOMPLETE.csv" if status == POSSIBLY_INCOMPLETE else f"{stem}.csv"
