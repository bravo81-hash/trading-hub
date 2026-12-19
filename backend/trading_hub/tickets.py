"""Stage tickets (J1, hub side): what Index sends to Stage, and the confirm step. No order code here.

A ticket is a row in `stage_tickets`: the combos to stage (legs by class, expiry, strike and right; a signed
limit per combo, + debit / − credit), lots and the account alias. Index (`source: index`, SPX/RUT on Cboe) and,
since 16 Dec 2026, Stocks (`source: stocks`, single-stock/ETF options routed SMART) create one.
It becomes `confirmed` only when staging is switched on, the box is ticked and the symbol is typed. The
staging process (trading_hub.staging, client 77, its own process) picks up confirmed tickets, places them
with transmit=False and writes back `staged` or `failed`. The hub never imports the staging package.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from trading_hub.core import clock, db, smsf
from trading_hub.core.tws import port_mode
from trading_hub.index import conflicts as clash

db.migration("stage:1", """
CREATE TABLE IF NOT EXISTS stage_tickets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created     TEXT NOT NULL,
    source      TEXT NOT NULL,
    strategy    TEXT,
    account     TEXT NOT NULL,
    symbol      TEXT NOT NULL,
    name        TEXT NOT NULL,
    quantity    INTEGER NOT NULL,
    combos      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'new',
    confirmed   TEXT,
    staged      TEXT,
    result      TEXT,
    note        TEXT
);
CREATE TABLE IF NOT EXISTS stage_heartbeat (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    ts          TEXT NOT NULL,
    connected   INTEGER NOT NULL,
    port        INTEGER,
    detail      TEXT
)
""")

SYMBOLS = {"SPX": {"SPX", "SPXW"}, "RUT": {"RUT", "RUTW"}}
STATUSES = ("new", "confirmed", "staging", "staged", "failed", "cancelled")
SOURCES = ("index", "stocks")
# Stocks tickets: a plain US ticker (BRK.B style allowed); cash-settled indexes go through Index, never SMART.
STOCK_TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}(\.[A-Z])?$")
NOT_STOCKS = {"SPX", "SPXW", "RUT", "RUTW", "NDX", "NDXP", "XSP", "VIX", "DJX", "OEX", "XEO", "MRUT"}
MAX_LOTS = 50
HEARTBEAT_S = 30


class TicketError(ValueError):
    """A ticket that can't be created or confirmed; the message says why."""


def enabled(settings: dict | None) -> bool:
    return bool(((settings or {}).get("staging") or {}).get("enabled", False))


def classes_for(source: str, symbol: str) -> set[str]:
    """Option trading classes a ticket's legs may use: SPX/SPXW (or RUT/RUTW) for Index, the ticker for Stocks."""
    return SYMBOLS[symbol] if source == "index" else {symbol}


def check_symbol(source: str, symbol: str) -> None:
    if source == "index":
        if symbol not in SYMBOLS:
            raise TicketError("Index stages SPX or RUT combos only")
    elif not STOCK_TICKER.match(symbol) or symbol in NOT_STOCKS:
        raise TicketError(f"{symbol or 'no ticker'}: Stocks stages single-stock or ETF options only")


def _leg(lg: dict, symbol: str, classes: set[str]) -> dict:
    try:
        out = {"qty": int(lg["qty"]), "right": str(lg["right"]).upper()[:1], "strike": float(lg["strike"]),
               "expiry": str(lg["expiry"]).replace("-", "")[:8], "tradingClass": str(lg.get("tradingClass") or symbol).upper()}
    except (KeyError, TypeError, ValueError) as e:
        raise TicketError(f"bad leg {lg!r}: {e}") from e
    if out["qty"] == 0 or out["right"] not in ("C", "P") or out["strike"] <= 0 or len(out["expiry"]) != 8:
        raise TicketError(f"bad leg {lg!r}")
    if out["tradingClass"] not in classes:
        raise TicketError(f"leg class {out['tradingClass']} is not a {symbol} option")
    if lg.get("conId"):
        out["conId"] = int(lg["conId"])
    return out


def _combo(c: dict, symbol: str, classes: set[str]) -> dict:
    legs = [_leg(lg, symbol, classes) for lg in c.get("legs") or []]
    if not legs:
        raise TicketError("a combo needs legs")
    if len(legs) > 4:
        raise TicketError(f"{c.get('name') or 'combo'} has {len(legs)} legs (max 4 per combo): "
                          "split 5-leg strategies into 2 combos (Put fly + Call calendar/diagonal)")
    seen = set()
    for lg in legs:   # 18 Dec 2026: MU "-1 900C / +2 900C" reached TWS as a BAG with one conId twice (error 6079)
        k = (lg["tradingClass"], lg["expiry"], lg["strike"], lg["right"])
        if k in seen:
            raise TicketError(f"{c.get('name') or 'combo'}: two legs are the same contract ({lg['tradingClass']} "
                              f"{lg['expiry']} {lg['strike']:g}{lg['right']}), so they would cancel or repeat: not staged")
        seen.add(k)
    lim = c.get("limit")
    if lim is None or not isinstance(lim, (int, float)) or lim != lim:
        raise TicketError(f"{c.get('name') or 'combo'}: set a limit price (+ debit, − credit)")
    if len(legs) == 1 and (legs[0]["qty"] > 0) != (lim > 0):  # one leg is sent as a plain option order
        raise TicketError(f"{c.get('name') or 'combo'}: a bought option is a debit (+), a sold one a credit (−)")
    return {"name": str(c.get("name") or "Combo")[:80], "legs": legs, "limit": round(float(lim), 2)}


def clash_check(settings: dict | None, account: str, symbol: str, combos: list[dict], positions: dict | None) -> dict:
    """A13 on the server: the ticket's legs against the account's IBKR positions and the avoid list.
    Raises TicketError on a blocking clash (opposite side, avoid list, or same side with `index.skip_same_side`)."""
    chk = clash.position_check(positions, settings, account, symbol)
    found = clash.find_conflicts([lg for c in combos for lg in c["legs"]], chk,
                                 bool(clash.cfg(settings).get("skip_same_side", False)))
    blocking = [c for c in found if c.blocking]
    if blocking:
        raise TicketError("leg clash, not staged: " + "; ".join(c.text for c in blocking[:3]))
    return {"status": chk.status, "scope": chk.scope, "summary": chk.summary, "flags": [c.text for c in found]}


def create(con, settings: dict, body: dict, now: datetime | None = None, positions: dict | None = None) -> dict:
    """A new ticket from Index or Stocks. Checks the SMSF rules for the account (core/smsf.guard) and the A13 leg clash against
    that account's IBKR positions (`positions` = the C1 cycle) up front. A clash is refused (422), whatever the UI showed."""
    if body.get("source") not in SOURCES:
        raise TicketError("only Index or Stocks can send a candidate to Stage")
    source = body["source"]
    symbol = str(body.get("symbol") or "").strip().upper()
    check_symbol(source, symbol)
    qty = body.get("quantity")
    if not isinstance(qty, int) or not 1 <= qty <= MAX_LOTS:
        raise TicketError(f"lots must be a whole number from 1 to {MAX_LOTS}")
    account = str(body.get("account") or "").upper()
    if not account or account == "ALL":
        raise TicketError("pick one account (alias) in the top bar before staging")
    combos = [_combo(c, symbol, classes_for(source, symbol)) for c in body.get("combos") or []]
    if not combos:
        raise TicketError("a ticket needs at least one combo")
    try:
        smsf.guard(account, symbol, [lg for c in combos for lg in c["legs"]], settings, today=clock.us_date(now))
    except ValueError as e:
        raise TicketError(str(e)) from e
    check = clash_check(settings, account, symbol, combos, positions)
    cur = con.execute(
        "INSERT INTO stage_tickets (created, source, strategy, account, symbol, name, quantity, combos, note) VALUES (?,?,?,?,?,?,?,?,?)",
        (clock.now_et(now).isoformat(timespec="seconds"), body["source"], body.get("strategy"), account, symbol,
         str(body.get("name") or f"{source.title()} candidate")[:120], qty, json.dumps(combos), body.get("note")))
    con.commit()
    return {**get(con, cur.lastrowid), "clash_check": check}


def _row(r) -> dict:
    d = dict(r)
    d["combos"] = json.loads(d["combos"])
    d["result"] = json.loads(d["result"]) if d.get("result") else None
    return d


def get(con, tid: int) -> dict:
    r = con.execute("SELECT * FROM stage_tickets WHERE id=?", (tid,)).fetchone()
    if r is None:
        raise KeyError(tid)
    return _row(r)


def listing(con, limit: int = 50) -> list[dict]:
    return [_row(r) for r in con.execute("SELECT * FROM stage_tickets ORDER BY id DESC LIMIT ?", (limit,))]


def confirm(con, settings: dict, tid: int, typed: str, ticked: bool, now: datetime | None = None) -> dict:
    """new → confirmed, only with staging on, the box ticked and the symbol typed exactly."""
    t = get(con, tid)
    if not enabled(settings):
        raise TicketError("staging is switched off (staging.enabled: false)")
    if t["status"] != "new":
        raise TicketError(f"ticket is {t['status']}, not new")
    if not ticked:
        raise TicketError("tick the box to confirm")
    if (typed or "").strip().upper() != t["symbol"]:
        raise TicketError(f"type {t['symbol']} to confirm")
    try:  # re-checked at confirm: the account's rules may have changed since the ticket was made
        smsf.guard(t["account"], t["symbol"], [lg for c in t["combos"] for lg in c["legs"]], settings, today=clock.us_date(now))
    except ValueError as e:
        raise TicketError(str(e)) from e
    con.execute("UPDATE stage_tickets SET status='confirmed', confirmed=? WHERE id=? AND status='new'",
                (clock.now_et(now).isoformat(timespec="seconds"), tid))
    con.commit()
    return get(con, tid)


def cancel(con, tid: int) -> dict:
    t = get(con, tid)
    if t["status"] not in ("new", "confirmed"):
        raise TicketError(f"ticket is {t['status']}: cancel staged orders in TWS")
    cur = con.execute("UPDATE stage_tickets SET status='cancelled' WHERE id=? AND status IN ('new','confirmed')", (tid,))
    con.commit()
    if cur.rowcount == 0:  # the staging process claimed it between the read and the update
        raise TicketError("ticket is being staged now: cancel it in TWS if needed")
    return get(con, tid)


def status(con, settings: dict, now: datetime | None = None) -> dict:
    """Staging on/off, paper/live from the port, and whether the staging process is alive."""
    tws = (settings or {}).get("tws") or {}
    hb = con.execute("SELECT * FROM stage_heartbeat WHERE id=1").fetchone()
    alive = False
    if hb is not None:
        age = (clock.now_et(now) - datetime.fromisoformat(hb["ts"])).total_seconds()
        alive = age <= 3 * HEARTBEAT_S
    return {"enabled": enabled(settings), "port": tws.get("port"), "mode": port_mode(tws.get("port")),
            "client_id": tws.get("staging_client_id", 77), "process": {
                "alive": alive, "connected": bool(hb["connected"]) if hb is not None and alive else False,
                "last_seen": hb["ts"] if hb is not None else None, "detail": hb["detail"] if hb is not None else None}}
