"""Today's P&L per account and ticker, plus the NAV capture.  (B1, B2)

# from: options-desk desk/accounts.py collect() -- the headline method Bhavik
# picked (PROPOSALS: "today's P&L, OD method headline, IBKR check column").
# Changes: async ib_async calls; holiday-aware session date (core.calendar);
# the OD "marks" override (qty x TWS mid) is not ported -- values come from
# reqPnLSingle.value only; the fill journal is C1's (not re-stored here);
# results use account aliases.

Headline, per contract: value now - value at the last session's close + cash
from today's fills (commission included), converted to base currency with
IBKR's own ExchangeRate. IBKR's per-contract and per-account daily P&L ride
along as a check: outside the session it can report nonsense (OD saw +$22k on
a Sunday), and summed over days it overstated growth about threefold.
"""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, time
from typing import Any

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.core.tws import answer
from trading_hub.positions import canonical, flex_export
from trading_hub.positions.settlement import _num

from .history import FLEX, Store

PNL_WAIT_S = 3
VALUE_WAIT_S = 9
CHUNK = 60


def session_date(now: datetime) -> str:
    """The session the data belongs to: weekends, holidays and pre-open map to the previous session."""
    et = clock.now_et(now)
    d = et.date()
    opened = nyse.session_open(d)
    if opened is None or et < opened:
        d = nyse.previous_trading_day(d)
    return d.isoformat()


def close_capture(session: str) -> str:
    """UTC time from which a capture holds the session's closing marks: 15 minutes after the close, when index options stop too
    (16:15 ET, 13:15 on an early close; it waited for 16:15 on those days as well until 25 Dec 2026)."""
    d = datetime.fromisoformat(session).date()
    end = nyse.session_close(d, index_options=True) or datetime.combine(d, time(16, 15), clock.ET)
    return end.astimezone(UTC).isoformat(timespec="seconds")


def balances(values, accounts) -> tuple[dict, dict, dict]:
    """NAV and base currency per account, and IBKR's ExchangeRate (base per USD)."""
    nav, cur, usd = {}, {}, {}
    for v in values:
        if getattr(v, "modelCode", ""):
            continue
        if (v.tag or "").removeprefix("$LEDGER-") == "ExchangeRate" and v.currency == "USD" and _num(v.value):
            usd[v.account] = _num(v.value)
        if v.tag == "NetLiquidation" and v.account in accounts and v.currency not in ("", "BASE"):
            nav[v.account], cur[v.account] = _num(v.value), v.currency
    return nav, cur, usd


def masters_fills(fills: list, positions: list, store: Store, sdate: str) -> tuple[list[dict], set[int]]:
    """An order for both accounts is reported under the advisor's own account, often without the clients' copies (BUG-211). Returns the rows that
    belong to the clients, split as ONE's import files split them, and the contracts whose split isn't certain: those have no P&L for the day."""
    rows = canonical.apply_execution_corrections(canonical.fills_to_dicts(fills))[0]
    if not any(flex_export.is_advisor_master(r["account"]) for r in rows):
        return [], set()
    journal = json.loads((store.q("SELECT value FROM positions_kv WHERE key='flex_journal'") or [{}])[0].get("value") or "{}")
    before = journal.get("baseline_positions") or {} if journal.get("trade_date") == sdate else {}      # another day's says nothing
    now = flex_export._position_map([canonical.normalize_position(p) for p in positions])
    got = flex_export.allocate_advisor_fills(rows, before, now)
    loose = set()
    for r in got:
        if flex_export.is_advisor_master(r["account"]):
            same = [x for x in rows if x["conId"] == r["conId"] and x["side"] == r["side"]]
            total = lambda own: sum(x["shares"] for x in same if flex_export.is_advisor_master(x["account"]) == own)  # noqa: E731
            if flex_export.is_option_leg(r) or total(False) < total(True) - 1e-9:      # shares: only the clients' own copies can say
                loose.add(r["conId"])
    return [r for r in got if r.get("allocated_from")], loose


async def collect(ib: Any, store: Store, alias, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    sdate = session_date(now)
    positions = list(await answer(ib.reqPositionsAsync(), "positions"))
    accounts = sorted({p.account for p in positions} | set(ib.managedAccounts() or []))
    accounts = [a for a in accounts if a and not str(a).startswith("F")]  # the FA master only repeats its clients
    nav, cur, usd_rate = balances(ib.accountValues(), accounts)

    subs = {a: ib.reqPnL(a, "") for a in accounts}
    try:
        await asyncio.sleep(PNL_WAIT_S)
        ibkr_acct = {a: {"daily": _num(p.dailyPnL), "unrealized": _num(p.unrealizedPnL), "realized": _num(p.realizedPnL)}
                     for a, p in subs.items()}
    finally:
        for a in subs:
            ib.cancelPnL(a, "")

    await answer(ib.reqExecutionsAsync(), "today's fills")
    fills = list(ib.fills())

    con: dict[tuple, dict] = {}
    for p in positions:
        if p.account in accounts and p.position:
            c = p.contract
            con[(p.account, c.conId)] = {"symbol": c.symbol, "open": True, "qty": float(p.position), "cur": c.currency}
    cash: dict[tuple, float] = {}
    fill_qty: dict[tuple, float] = {}
    # a combo's own row repeats its legs
    fills = [f for f in fills if f.contract.secType != "BAG" and f.execution.time
             and session_date(f.execution.time if f.execution.time.tzinfo else f.execution.time.replace(tzinfo=UTC)) == sdate]
    split, loose = masters_fills(fills, positions, store, sdate) if any(flex_export.is_advisor_master(f.execution.acctNumber) for f in fills) else ([], set())
    for r in split:
        k, sign = (r["account"], r["conId"]), -1.0 if r["side"] == "BOT" else 1.0
        con.setdefault(k, {"symbol": r["underlying"], "open": False, "qty": 0.0, "cur": r["currency"]})
        cash[k] = cash.get(k, 0.0) + sign * r["shares"] * r["price"] * r["multiplier"] - float(r["commission"] or 0.0)
        fill_qty[k] = fill_qty.get(k, 0.0) - sign * r["shares"]
    for f in fills:
        e, c = f.execution, f.contract
        k = (e.acctNumber, c.conId)
        if k[0] not in accounts:
            continue
        con.setdefault(k, {"symbol": c.symbol, "open": False, "qty": 0.0, "cur": c.currency})
        mult = _num(c.multiplier) or 1.0
        sign = -1.0 if e.side == "BOT" else 1.0
        cr = f.commissionReport
        comm = cr.commission if cr and getattr(cr, "execId", "") and _num(cr.commission) is not None else 0.0
        shares, price = float(e.shares), float(e.price)  # ib_async 2+ gives shares as Decimal
        cash[k] = cash.get(k, 0.0) + sign * shares * price * mult - float(comm)
        fill_qty[k] = fill_qty.get(k, 0.0) - sign * shares

    prev_date = (store.q("SELECT MAX(date) d FROM contract_values WHERE date<?", (sdate,)) or [{}])[0].get("d")
    prev = {(r["account"], r["con_id"]): r for r in
            store.q("SELECT * FROM contract_values WHERE date=?", (prev_date,))} if prev_date else {}
    for k, r in prev.items():  # held at the last close, gone now with no fill today (expired / assigned):
        # value 0 now, and IBKR still reports its daily P&L (TM's day universe kept these too)
        # A row stored at 0 is a contract that closed that session: retired, not re-added.
        if k not in con and k[0] in accounts and r["value"] != 0:
            con[k] = {"symbol": r["symbol"], "open": False, "qty": 0.0, "cur": r["currency"]}

    values: dict[tuple, float | None] = {}
    ibkr_con: dict[tuple, float | None] = {}
    keys = list(con)
    for i in range(0, len(keys), CHUNK):
        batch = keys[i:i + CHUNK]
        ps = {k: ib.reqPnLSingle(k[0], "", k[1]) for k in batch}
        try:
            for _ in range(int(VALUE_WAIT_S / 0.3) or 1):  # a partial capture skews the day: wait for every open value
                await asyncio.sleep(0.3 if VALUE_WAIT_S else 0)
                if all(_num(p.value) is not None for k, p in ps.items() if con[k]["open"]):
                    break
            for k, p in ps.items():
                values[k] = _num(p.value) if con[k]["open"] else 0.0
                ibkr_con[k] = _num(p.dailyPnL)
        finally:
            for k in batch:
                ib.cancelPnLSingle(k[0], "", k[1])

    stamp = now.isoformat(timespec="seconds")
    # IBKR's ExchangeRate is base currency per USD: an AUD-based account gives USD per AUD = 1 / rate
    aud = next((usd_rate[a] for a in accounts if cur.get(a) == "AUD" and usd_rate.get(a)), None)
    if aud:
        store.w("INSERT OR REPLACE INTO fx_daily VALUES (?,?,?)", (sdate, "AUDUSD", 1.0 / aud))
    store.w("DELETE FROM contract_values WHERE date=? AND updated<?", (sdate, close_capture(sdate)))
    store.w("INSERT OR IGNORE INTO contract_values VALUES (?,?,?,?,?,?,?)",
            [(sdate, k[0], k[1], con[k]["symbol"], v, con[k]["cur"], stamp)
             for k, v in values.items() if v is not None], many=True)
    # Closed and expired contracts are stored at 0 for this session (Codex on #14): otherwise,
    # on a day with nothing else to store, the next run would pick up the older date as the
    # last close and count the same close again.
    by_ticker: dict[str, dict] = {}
    for k, info in con.items():
        t = by_ticker.setdefault(alias(k[0]), {}).setdefault(info["symbol"], {
            "daily": 0.0 if prev_date else None, "ibkr": 0.0, "ibkr_missing": 0,
            "contracts": 0, "missing": 0, "open": 0, "closed": 0, "currency": info.get("cur")})
        t["contracts"] += 1
        t["open" if info["open"] else "closed"] += 1
        if ibkr_con.get(k) is None:
            t["ibkr_missing"] += 1
        else:
            t["ibkr"] += ibkr_con[k]
        v = values.get(k)
        opened_today = k in fill_qty and abs(fill_qty[k] - info["qty"]) < 1e-9
        if v is None or k[1] in loose or (prev_date is not None and k not in prev and not opened_today):
            # no value now, a fill nobody can give to an account, or no value at the last close and not opened today:
            # comparing with nothing would book its whole value as profit
            t["missing"] += 1
        elif prev_date is not None:
            usd = (info.get("cur") or "USD") == "USD"
            rate = (usd_rate.get(k[0]) or next(iter(usd_rate.values()), None)) if usd else 1.0
            if rate is None:
                t["missing"] += 1  # no IBKR exchange rate: no conversion is guessed
            else:
                t["daily"] += (v - (prev[k]["value"] if k in prev else 0.0) + cash.get(k, 0.0)) * rate
    for rows in by_ticker.values():
        for t in rows.values():
            if t["missing"]:
                t["daily"] = None
            if t["ibkr_missing"]:
                t["ibkr"] = None

    # Today's row. Written only during or after a US session: IBKR's daily P&L resets
    # overnight, so a weekend or pre-open reading must not overwrite a finished day.
    et = clock.now_et(now)
    in_session = et.date().isoformat() == sdate
    if in_session:
        store.w("INSERT OR REPLACE INTO account_daily VALUES (?,?,?,?,?,?,?)",
                [(sdate, a, nav[a], ibkr_acct.get(a, {}).get("daily"), cur.get(a), "trading-hub", stamp)
                 for a in accounts if nav.get(a) is not None], many=True)
        if prev_date and prev_date == nyse.previous_trading_day(et.date()).isoformat():  # an older close would book two days on one
            store.w("DELETE FROM ticker_daily WHERE date=?", (sdate,))
            store.w("INSERT INTO ticker_daily VALUES (?,?,?,?)",
                    [(sdate, a, sym, t["daily"]) for a in accounts for sym, t in by_ticker.get(alias(a), {}).items()], many=True)
    else:
        # Overnight IBKR keeps settling the closing marks: refresh that session's NAV
        # (never its IBKR daily figure). A session missed entirely gets its closing NAV now.
        store.w(f"UPDATE account_daily SET nav=?, updated=? WHERE date=? AND account=? AND source<>'{FLEX}'",
                [(nav[a], stamp, sdate, a) for a in accounts if nav.get(a) is not None], many=True)
        store.w("INSERT OR IGNORE INTO account_daily VALUES (?,?,?,?,?,?,?)",
                [(sdate, a, nav[a], None, cur.get(a), "trading-hub (after-hours)", stamp)
                 for a in accounts if nav.get(a) is not None], many=True)

    prior = store.last_close_nav(sdate)
    out = {}
    for a in accounts:
        rows = by_ticker.get(alias(a), {})
        headline = None if not prev_date or any(t["daily"] is None for t in rows.values()) \
            else sum(t["daily"] for t in rows.values())
        p = prior.get(a)
        out[alias(a)] = {
            "nav": nav.get(a), "currency": cur.get(a),
            "nav_change": nav[a] - p["nav"] if nav.get(a) is not None and p and p["nav"] else None,
            "prior_nav": p["nav"] if p else None, "prior_date": p["date"] if p else None,
            "pnl_by_ticker_total": headline,
            "ibkr_daily": ibkr_acct.get(a, {}).get("daily"), "ibkr_unrealized": ibkr_acct.get(a, {}).get("unrealized"),
            "ibkr_realized": ibkr_acct.get(a, {}).get("realized"),
            "by_ticker": dict(sorted(rows.items(), key=lambda kv: -abs(kv[1]["daily"] or 0))),
        }
    return {"captured_at": now.isoformat(), "session": sdate, "marks_since": prev_date,
            "in_session": in_session, "usd_rate_known": bool(usd_rate), "accounts": out}
