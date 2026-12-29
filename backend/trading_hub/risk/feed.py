"""Live inputs for the C3 views: ONE's open trades priced with IBKR's marks.

ONE gives the grouping (trade ID, name, account, entry prices, margin, open date); IBKR is the
source of truth for what each leg is worth now (model price and IV from tick 106, else the
position value from reqPnLSingle) and for the underlying's price. A ONE leg with no matching
IBKR position keeps no mark, so the model shows that trade as partially priced, never at zero.
Account IDs stop here: trades and margins are keyed by alias.
"""
from __future__ import annotations

import math
import os
import re
from datetime import datetime, time, timedelta, timezone
from typing import Any

from trading_hub.core import clock
from trading_hub.positions import one_reader
from trading_hub.positions.reconcile import resolve_one_account

from . import live_book
from .model import MID_SRC, ok

STRATS = [  # from: OD desk/trades.py:13 (label, patterns matched against group + name, upper-case)
    ("TimeEdge", [r"\bTE\b", r"TIMEEDGE", r"TIME EDGE", r"DUALCAL", r"DUALDIAG", r"DUALDIAL"]),
    ("TimeZone", [r"\bTZ\b", r"TIMEZONE", r"TIME ZONE"]),
    ("Triple Cal", [r"TRIPLE", r"TRIPPLE"]),
    ("Flyagonal", [r"FLYAGONAL", r"FLYDIAG"]),
    ("F49", [r"\bF49\b"]),
    ("A14", [r"\bA14\b"]),
    ("HV7", [r"\bHV7\b"]),
    ("Allantis", [r"ALLANTIS"]),
    ("IF", [r"\bIF\b", r"SPX - IF"]),
    ("Batman", [r"BATMAN"]),
    ("M200", [r"M200"]),
    ("Earnings", [r"EARNINGS", r"^ER "]),
    ("Put BWB", [r"\bBWB\b", r"PUT ?BWB"]),  # the FLY app's put BWB (A14 names match A14 first)
    # stock structures: named so the tables don't show "—"; none has an index card, so no plan is invented for them
    ("ZEBRA", [r"\bZEBRA\b"]), ("PMCC", [r"\bPMCC\b"]), ("CSP", [r"\bCSP\b"]), ("DCS", [r"\bDCS\b"]), ("BCS", [r"\bBCS\b"]),
]


def ibkr_marks(positions, greeks: dict, pnl: dict, alias) -> list[dict]:
    """One row per open IBKR option position: alias, contract key, qty, mark (mid, iv) and spot."""
    out = []
    for p in positions:
        c = p.contract
        if c.secType != "OPT" or not p.position:
            continue
        g = greeks.get(c.conId) or {}
        mult = float(c.multiplier or 100) or 100.0
        mid, src = price_of(g)
        quote = _quote(g) if ok(mid) else None
        if not ok(mid):
            mv = (pnl.get((p.account, c.conId)) or {}).get("market_value")
            mid = mv / (float(p.position) * mult) if ok(mv) else None
            quote = src = "position value" if ok(mid) else None
        out.append({"account": alias(p.account), "tradingClass": c.tradingClass or c.symbol,
                    "underlying": c.symbol, "expiry": c.lastTradeDateOrContractMonth, "right": c.right,
                    "strike": float(c.strike), "qty": float(p.position),
                    "mid": mid if ok(mid) and mid >= 0 else None, "quote": quote, "price_src": src if ok(mid) else None,
                    # an after-hours IV estimated from the close is not TWS's model IV: the views label
                    # a leg's IV "TWS", so it falls back to the expiry average / default instead
                    "iv": g.get("iv") if ok(g.get("iv")) and g.get("greeks_source") == "ib" else None,
                    "spot": g.get("und_price") if ok(g.get("und_price")) and g["und_price"] > 0 else None})
    return out


def price_of(g: dict) -> tuple[float | None, str]:
    """(an option's price, where it came from): halfway bid and ask, else IB's model price, labelled as one."""
    mid = market_mid(g.get("bid"), g.get("ask"))
    if ok(mid):
        return mid, MID_SRC
    return g.get("opt_price"), "prior close" if g.get("greeks_source") == "prior_close_estimate" else "IB model"


INDEX_FUTURES = {"ES": "SPX", "MES": "SPX", "RTY": "RUT", "M2K": "RUT"}   # priced at their index: the future sits within about 1% of it


def shares(positions, pnl: dict, alias) -> list[dict]:
    """Shares and futures as IBKR holds them, with the share price from the position's value."""
    out = []
    for p in positions:
        c, qty = p.contract, float(p.position)
        mult = float(c.multiplier or 1) or 1.0
        mv = (pnl.get((p.account, c.conId)) or {}).get("market_value")
        out.append({"account": alias(p.account), "symbol": c.symbol, "kind": c.secType, "qty": qty, "mult": mult, "currency": (c.currency or "USD").upper(),
                    "px": abs(mv / (qty * mult)) if ok(mv) and mv and c.secType == "STK" else None})
    return out


def holdings(rows: list[dict], spots: dict) -> tuple[list[dict], list[dict]]:
    """(shares and index futures in US$, the ones left out and why). `spots`: {ticker: price}, for a future and a share IBKR gave no value for."""
    held, out = [], []
    for r in rows:
        u, fut = INDEX_FUTURES.get(r["symbol"], r["symbol"]), r["kind"] == "FUT"
        name = f"{r['qty']:+,.0f} {r['symbol']} {'futures' if fut else 'shares'}".replace("-", "−")
        px = r["px"] if ok(r["px"]) else spots.get(u)
        other = "a future the hub can't tie to SPX or RUT" if fut and r["symbol"] not in INDEX_FUTURES else f"priced in {r['currency']}" if r["currency"] != "USD" else None
        if r["kind"] not in ("STK", "FUT"):
            # an option on an index future moves with the S&P, so without it a hedge size would be wrong; a bond doesn't
            what = {"FOP": "options on futures", "BOND": "bonds", "FUND": "fund units"}.get(r["kind"], r["kind"])
            out.append({"id": f"held:{r['account']}:{r['symbol']}:{r['kind']}", "name": f"{r['qty']:+,.0f} {r['symbol']} {what}".replace("-", "−"), "account": r["account"],
                        "why": f"the hub doesn't price {what}", "size": r["kind"] == "FOP" and r["symbol"] in INDEX_FUTURES})
            continue
        why = other or (None if ok(px) and px > 0 else "no price")
        if why:
            out.append({"id": f"held:{r['account']}:{r['symbol']}", "name": name, "account": r["account"], "why": why, "size": not other})      # size: it belongs in the S&P figures and is missing from them
        else:
            held.append({"id": f"held:{r['account']}:{r['symbol']}:{r['kind']}", "name": name, "account": r["account"], "underlying": u, "kind": r["kind"], "qty": r["qty"], "px": px, "usd": r["qty"] * r["mult"] * px})
    return held, out


def market_mid(bid, ask) -> float | None:
    """The bid/ask midpoint (what options-desk marked a leg at); None without a usable two-sided quote.
    IB's model price (tick 106 optPrice) is a theoretical value and can sit dollars away from the market on deep
    ITM SPX legs: marking with it swung a trade's P&L by hundreds of dollars between refreshes (16 Dec 2026)."""
    if not (ok(bid) and ok(ask)) or bid < 0 or ask <= 0 or ask < bid:
        return None
    return (bid + ask) / 2


def _quote(g: dict) -> str:
    """Where a mark came from: "live" only for TWS's live model price; a prior-close estimate or a
    delayed/frozen quote is labelled as such so the views never call it live."""
    if g.get("greeks_source") == "prior_close_estimate":
        return "prior close"
    if g.get("market_data_type") == 1:
        return "live"
    return {2: "frozen", 3: "delayed", 4: "delayed frozen"}.get(g.get("market_data_type"), "not live")


def usd_rates(values) -> dict:
    """{account: IBKR's ExchangeRate for USD} = account currency per US$ (base-currency totals only).
    TWS sends it as "$LEDGER-ExchangeRate" (seen live, ib_async 3.0); the bare tag is accepted too."""
    out = {}
    for v in values:
        if (v.tag or "").removeprefix("$LEDGER-") == "ExchangeRate" and (v.currency or "").upper() == "USD" and not getattr(v, "modelCode", ""):
            try:
                r = float(v.value)
            except (TypeError, ValueError):
                continue
            if r > 0:
                out[v.account] = r
    return out


def _strategy(group: str | None, name: str | None) -> str | None:
    """The strategy card a ONE trade belongs to, from its group and name; None when nothing matches."""
    text = f"{group or ''} | {name or ''}".upper().replace(".", " ")
    return next((label for label, pats in STRATS if any(re.search(p, text) for p in pats)), None)


def _match(leg: dict, alias: str, marks: list[dict]) -> dict | None:
    """The IBKR position behind a ONE leg: the same class, right, strike and settlement day (the two date a monthly differently)."""
    from trading_hub.index import conflicts as clash
    cls = leg["tradingClass"]
    day = clash.contract_day(cls, leg.get("expiry_listed") or leg.get("expiry"))
    return next((m for m in marks if (m["account"], m["tradingClass"], m["right"], m["strike"]) == (alias, cls, leg["right"], float(leg["strike"]))
                 and clash.contract_day(cls, m["expiry"]) == day), None)


def _opened(raw: str | None, one_tz: str | None = None) -> str | None:
    """ONE's open time as an ET datetime, or None.

    Newer exports write "D/M/YYYY h:mm AM/PM" in the computer's local time (positions.flex_timezone, Sydney rules):
    converted to New York, so a Friday-morning Melbourne fill is Thursday's US session. A bare D/M/YYYY is taken
    as that US date's 09:30 open."""
    from zoneinfo import ZoneInfo

    from trading_hub.positions.flex_export import DEFAULT_TZ
    txt = (raw or "").strip()
    for fmt in ("%d/%m/%Y %I:%M %p", "%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S"):
        try:
            local = datetime.strptime(txt, fmt).replace(tzinfo=ZoneInfo(one_tz or DEFAULT_TZ))
        except ValueError:
            continue
        return local.astimezone(clock.ET).isoformat()
    d = one_reader._parse_dmy(txt)
    if not d:
        return None
    day = datetime.strptime(d, "%Y%m%d").replace(tzinfo=clock.ET).date()
    return datetime.combine(day, time(9, 30), tzinfo=clock.ET).isoformat()


def build(one_trades: list[dict], trade_rows: list[dict], marks: list[dict], account_map: dict,
          balances: dict, now: datetime, one_legs: list[dict] = (), usd_rates: dict | None = None,
          one_tz: str | None = None, fills: list[dict] = (), tickets: list[dict] = ()) -> dict:
    """The `risk.inputs` dict. ONE's trades are first brought to what IBKR holds now (live_book.follow), so a trade he closed or
    opened since the report counts as it is; `fills` are IBKR's, by alias, and `tickets` the hub's own, for a new trade's name. ``balances`` is {alias: account_values row}; ``one_legs`` all ONE legs;
    ``usd_rates`` {alias: account currency per US$} from IBKR (a non-USD account without one keeps no rate).

    `one_pnl` is the P&L already realised: commissions paid and closed legs. ONE's Summary Report doesn't break
    closed legs out, so for a trade with no closed leg it is minus the commissions (the trade's Comms, else its
    legs' Commission); otherwise the trade is flagged `realized_missing`. A Detail Report
    carries every fill, so there it is the realised P&L of the reducing fills less all commissions
    (one_reader `realized`) and the trade is priced."""
    heads = {(r["account"], r["trade_id"]): r for r in trade_rows}
    closed: dict[tuple, int] = {}
    closed_tx: dict[tuple, int] = {}
    realized: dict[tuple, float] = {}
    for lg in one_legs:
        k = (lg["account"], lg.get("trade_id"))
        if lg.get("is_open") and "realized" in lg:
            realized[k] = lg["realized"]
        if not lg.get("is_open"):
            closed[k] = closed.get(k, 0) + 1
        elif lg.get("closed_tx"):  # Detail Report: reducing transactions folded into the open legs (one_reader)
            closed_tx[k] = lg["closed_tx"]
    for k, n in closed_tx.items():
        closed[k] = closed.get(k, 0) + n
    trades, unmapped, unmatched = [], set(), 0
    live = live_book.follow(one_trades, marks, list(fills), lambda a: resolve_one_account(a, account_map), now)
    behind: dict[str, dict] = {a: {"gone": 0} for a in live["unsure"]}      # {account: {gone: ONE legs IBKR doesn't show, and no fill or full reading explains it}}
    # the same stock's price from any other option IBKR marked in this reading, for a trade whose own legs all have a value
    # but brought no stock price (BUG-77). A leg IBKR doesn't show leaves the trade unpriced, as before
    spot_of = {m["underlying"]: m["spot"] for m in sorted(marks, key=lambda m: m["quote"] == "live") if m["spot"] is not None and m.get("underlying")}
    for t in live["trades"]:
        alias = resolve_one_account(t["account"], account_map)
        if not alias:
            unmapped.add(t["account"])
            continue
        head = heads.get((t["account"], t["trade_id"])) or {}
        legs, spots = [], []
        for lg in t["legs"]:
            m = _match(lg, alias, marks)
            if m is None:
                unmatched += 1
                if alias in live["unsure"]:
                    behind[alias]["gone"] += 1
            elif m["spot"] is not None:
                spots.append(m["spot"])
            legs.append({"qty": lg["qty"], "strike": lg["strike"], "right": lg["right"],
                         "expiry": lg.get("expiry_listed") or lg["expiry"], "root": lg["tradingClass"],
                         "open_price": None if lg.get("open_price_missing") else lg.get("open_price"),
                         "mark": live_book.mark_of(m) if m else None, **({} if m else {"gone": True})})
        margin = head.get("margin")
        n_closed = closed.get((t["account"], t["trade_id"]), 0)
        real = realized.get((t["account"], t["trade_id"]))
        if real is None and not n_closed:
            # nothing closed yet: the P&L so far is the commissions paid, as in ONE's own figure
            comms = head.get("comms")
            if not ok(comms):
                comms = t["live"]["paid"] if t.get("live") else sum(lg.get("comm") or 0.0 for lg in t["legs"])
            real = -abs(comms or 0.0)
        now_ = t.get("live")
        if now_:        # changed since the report: what the closed part made, from its fills
            n_closed += now_["closed"]
            real = None if real is None or now_["unknown"] else real + now_["made"] - now_["comm"]
            same = ok(margin) and margin > 0 and now_["kept"] is not None
            margin = margin * now_["kept"] if same else _most({"legs": legs, "one_pnl": min(real or 0.0, 0.0), "realized_missing": real is None})      # BUG-177: another shape is another margin, and not known without what the closed part lost
        trades.append({"id": f"{alias}:{t['trade_id']}", "trade_id": t["trade_id"], "name": t["trade_name"],
                       "account": alias, "underlying": t["underlying"],
                       "strategy": _strategy(t["account"], t["trade_name"]),  # None: no card applies (counted below)
                       "spot": spots[0] if spots else spot_of.get(t["underlying"]) if legs and all(x["mark"] and ok(x["mark"]["mid"]) for x in legs) else None,
                       "margin": margin if ok(margin) and margin > 0 else None,
                       "opened": _opened(head.get("open_date"), one_tz), "legs": legs,
                       "one_key": f"{t['account']}#{t['trade_id']}",  # the Review journal's key for this trade
                       "one_pnl": real,
                       "realized_missing": bool(n_closed) and real is None, "closed_legs": n_closed,
                       **({"changed": True, **({"shared": True} if now_["guess"] else {})} if now_ else {})})
    extra, taken = [], {t["id"] for t in trades}
    for g in live["new"]:
        spot = next((x["mark"]["spot"] for x in g["legs"].values() if x["mark"]["spot"] is not None), None)
        t = live_book.as_trade(g, spot if spot is not None else spot_of.get(g["underlying"]), taken, _ticket(g, tickets))
        t["margin"] = _most(t)
        (trades if g["seen"] else extra).append(t)      # opened since the report: a trade like any other. Older ones ONE never had: in the totals only
    margins = {a: {"nav": b.get("NetLiquidation"), "excess": b.get("ExcessLiquidity"),
                   "available": b.get("AvailableFunds"), "maint": b.get("MaintMarginReq"),
                   "currency": b.get("currency"), "rate": _rate(b.get("currency"), (usd_rates or {}).get(a))}
               for a, b in balances.items()}
    return {"as_of": now.isoformat(), "source": "IBKR marks + ONE trades", "trades": trades, "extra": extra, "margins": margins, "record": live["record"],
            "unmatched_legs": unmatched, "behind": behind, "unmapped_one_accounts": sorted(unmapped),
            "unclassified_trades": sum(1 for t in trades if t["strategy"] is None)}


def _ticket(g: dict, tickets: list[dict]) -> dict | None:
    """The hub's own ticket a new trade was sent with: the same account, contracts and proportions, in TWS within the day before the fill (its orders
    are good for the day). It knows the strategy; IBKR doesn't. A ticket he cancelled, or one of last month's, names nothing (BUG-181)."""
    if g["at"] is None:
        return None
    want = _shape({k: x["qty"] for (k, _up), x in g["legs"].items()})
    for x in tickets:
        if str(x.get("account") or "").upper() != g["account"].upper() or x.get("closing") or x.get("status") not in ("staging", "staged"):
            continue
        try:
            if not timedelta(0) <= g["at"] - datetime.fromisoformat(x["created"]) <= timedelta(days=1):
                continue
            got: dict = {}
            for lg in (lg for c in x["combos"] for lg in c["legs"] if lg.get("right") in ("C", "P")):
                k = live_book.contract(g["account"], lg["tradingClass"], lg["right"], lg["strike"], lg["expiry"])
                got[k] = got.get(k, 0.0) + lg["qty"]
        except (KeyError, TypeError, ValueError):
            continue
        if _shape(got) == want:
            from .badday import _card
            return {"name": x.get("name"), "strategy": _card(x.get("strategy"))}
    return None


def _shape(legs: dict) -> dict:
    """{contract: quantity} for one lot, so 3 lots of a ticket are still that ticket."""
    legs = {k: q for k, q in legs.items() if q}
    unit = min((abs(q) for q in legs.values()), default=1)
    return {k: round(q / unit, 6) for k, q in legs.items()}


def _most(t: dict) -> float | None:
    """ONE's margin is the most a trade can lose. Until ONE has the trade as it is now the hub works that out, where one expiry and a floor make it a fact.
    None otherwise: `badday` then goes by what it can lose, and the plan's % of margin is not known."""
    from .limits import id_worst
    from trading_hub.index import conflicts as clash
    if len({clash.contract_day(lg["root"], str(lg["expiry"]).replace("-", "")) for lg in t["legs"]}) != 1:      # ONE and IBKR write, and for a monthly date, the same day differently
        return None
    w = id_worst(t)
    return -w if w is not None and math.isfinite(w) and w < 0 else None


def _rate(currency: str | None, ibkr: float | None) -> float | None:
    if (currency or "").upper() == "USD":
        return 1.0
    return ibkr if ok(ibkr) and ibkr > 0 else None


def read_one(settings: dict, as_of) -> tuple[list[dict], list[dict], list[dict]] | None:
    """(open ONE trades, trade header rows, every leg) from the newest report, or None when there is none."""
    from trading_hub.positions.service import config
    path = one_reader.find_default_csv(config(settings)["one_export_dirs"])
    if not path:
        return None
    rows: list[dict] = []
    legs = one_reader.read_summary_report(path, collect_trades=rows, as_of=as_of)
    return one_reader.extract_one_trades(legs), rows, legs


def one_saved(settings: dict) -> str | None:
    """When the newest ONE report was saved, as the positions read writes it (`one.modified_at`)."""
    from trading_hub.positions.service import config
    path = one_reader.find_default_csv(config(settings)["one_export_dirs"])
    try:
        return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc).isoformat() if path else None
    except OSError:
        return None


def fills_of(st: Any) -> list[dict]:
    """The fills of today and of the last days, by alias, as the positions read last saw them."""
    res = st.extras.get("positions") or {}
    return [*(res.get("_fills_earlier") or []), *(res.get("_fills_now") or res.get("fills_today") or [])]


def _tickets(st: Any) -> list[dict]:
    from trading_hub import tickets
    try:
        with st.lock:
            return tickets.listing(st.con)
    except Exception:  # noqa: BLE001  without them a new trade only lacks its strategy's name
        return []


def feed(st: Any, cycle: dict, now: datetime) -> dict | None:
    """Build and store the inputs from a risk cycle's private `_feed` part. None when ONE is missing."""
    from . import inputs
    raw = cycle.get("_feed")
    saved = one_saved(st.settings) if raw else None      # before it is read: a report saved in between is then the newer one, never taken for this one
    one = read_one(st.settings, clock.us_date(now)) if raw else None
    if not one:
        return None
    from trading_hub.positions.service import config
    data = build(one[0], one[1], raw["marks"], config(st.settings)["account_map"], raw["balances"], now, one[2],
                 raw.get("usd_rates"), config(st.settings)["flex_timezone"], fills_of(st), _tickets(st))
    data["one_at"] = saved
    closes = index_closes(st, {t["underlying"] for t in data["trades"]} | {"SPX", "VIX", "VIX3M"}, now)
    # VIX/VIX3M at the last close, for the cards' term-structure rules (both closes from the same session, else missing)
    v, v3 = closes.get("VIX") or {}, closes.get("VIX3M") or {}
    ivts = ({"value": v["price"] / v3["price"], "date": v["date"][:10]}
            if ok(v.get("price")) and ok(v3.get("price")) and v3["price"] > 0 and v.get("date") == v3.get("date") else None)
    data["ivts_close"] = ivts
    for t in data["trades"]:
        if t["underlying"] in closes:
            t["index_close"] = closes[t["underlying"]]
        t["ivts_close"] = ivts
    # the what-if sigma grid and overnight ±2σ: SPX from IBKR's mark on an SPX leg, else the last daily close;
    # VIX is the last daily close (C4's index history). Missing stays missing.
    live_spx = next((t["spot"] for t in data["trades"] if t["underlying"] == "SPX" and ok(t["spot"])), None)
    data["spx"] = live_spx if ok(live_spx) else (closes.get("SPX") or {}).get("price")
    data["spx_source"] = "IBKR mark" if ok(live_spx) else ((closes.get("SPX") or {}).get("date") and f"daily close {closes['SPX']['date']}")
    data["vix"] = (closes.get("VIX") or {}).get("price")
    data["vix_source"] = (closes.get("VIX") or {}).get("date") and f"daily close {closes['VIX']['date']}"
    spots = {t["underlying"]: t["spot"] for t in [*data["trades"], *data["extra"]] if ok(t["spot"])}
    data["held"], data["held_out"] = holdings(raw.get("held") or [], {**{s: c["price"] for s, c in closes.items() if ok(c.get("price"))}, **spots, **({"SPX": data["spx"]} if ok(data["spx"]) else {})})
    # sticky-moneyness gaps slide each leg along C4's latest recorded smile; without one the gap view says so
    data["smiles"] = recorded_smiles(st, {t["underlying"] for t in data["trades"]} | {"SPX"})     # SPX always: the hedges are priced from it, held or not
    data["carry"] = recorded_carry(st)
    data["futures"], data["futures_why"] = live_futures(st, now)
    return inputs.set_inputs(st, data)


def recorded_smiles(st: Any, symbols) -> dict:
    """{symbol: {"YYYYMMDD": [[strikes], [ivs]]}} from C4's latest recorded surface (OTM quotes with an IV)."""
    from trading_hub.market.store import Store
    out: dict = {}
    try:
        store = Store(st.con, st.lock)
        for s in symbols:
            snap = store.query("SELECT id FROM snaps WHERE symbol=? ORDER BY date DESC, id DESC LIMIT 1", (s,))
            if not snap:
                continue
            by: dict = {}
            for r in store.query("SELECT expiry, strike, iv FROM quotes WHERE snap_id=? AND iv IS NOT NULL ORDER BY expiry, strike",
                                 (snap[0]["id"],)):
                ks, ivs = by.setdefault(str(r["expiry"])[:8], ([], []))
                if not ks or r["strike"] != ks[-1]:
                    ks.append(float(r["strike"]))
                    ivs.append(float(r["iv"]))
            out[s] = {e: [ks, ivs] for e, (ks, ivs) in by.items() if len(ks) >= 5}
    except Exception:  # noqa: BLE001  no recorded surface: legs keep their own IV and the gap view says so
        return out
    return {s: v for s, v in out.items() if v}


def recorded_carry(st: Any, symbol: str = "SPX") -> dict:
    """{"YYYYMMDD": how far that expiry's forward stands over the index, as a yearly rate} on the day `recorded_smiles` comes from. The recorded
    volatilities belong to that forward, so a price made from the index alone is wrong (BUG-170)."""
    from trading_hub.market.store import Store
    try:
        rows = Store(st.con, st.lock).query("SELECT q.expiry, MAX(q.dte) AS dte, MAX(q.fwd) AS fwd, s.spot FROM quotes q JOIN snaps s ON s.id = q.snap_id WHERE s.id = "
                                            "(SELECT id FROM snaps WHERE symbol=? ORDER BY date DESC, id DESC LIMIT 1) AND q.fwd > 0 AND s.spot > 0 AND q.dte >= 1 GROUP BY q.expiry", (symbol,))
    except Exception:  # noqa: BLE001  no recorded surface: there is no volatility to price from either
        return {}
    return {str(r["expiry"])[:8]: 365 * math.log(r["fwd"] / r["spot"]) / r["dte"] for r in rows}


def smile_day(st: Any, symbol: str) -> str | None:
    """The day `recorded_smiles` took this symbol's volatility from."""
    from trading_hub.market.store import Store
    try:
        got = Store(st.con, st.lock).query("SELECT date FROM snaps WHERE symbol=? ORDER BY date DESC, id DESC LIMIT 1", (symbol,))
    except Exception:  # noqa: BLE001  no recorded surface: there is no volatility to date either
        return None
    return str(got[0]["date"])[:10] if got else None


def index_closes(st: Any, symbols, now: datetime | None = None) -> dict:
    """{symbol: {price, date, source}}: the latest daily close in C4's index history (F49's close-below-shorts
    exit). A symbol with no history, or whose last close is older than the session before the last completed one
    (Market data not refreshed), is left out, so the plan reports that rule as unchecked and SPX/VIX stay missing."""
    from trading_hub.core import calendar as nyse
    from trading_hub.market.store import Store
    oldest = nyse.previous_trading_day(nyse.last_completed_session(now)).isoformat() if now else None
    out = {}
    try:
        store = Store(st.con, st.lock)
        for s in symbols:
            ser = store.series(s).dropna()
            if len(ser) and (oldest is None or str(ser.index[-1])[:10] >= oldest):
                out[s] = {"price": float(ser.iloc[-1]), "date": str(ser.index[-1]), "source": "daily close, index history"}
    except Exception:  # noqa: BLE001  no history: the rule stays unchecked, never passed
        return out
    return out


FUTURES_MAX_AGE_MIN = 30


def live_futures(st: Any, now: datetime) -> tuple[dict | None, str | None]:
    """ES/NQ/RTY % since the cash close from the Desk heads-up (C8, desk/heads.py), for the gap what-if's
    "Futures now" row. Older than 30 minutes, or none, stays missing with the reason."""
    try:
        from trading_hub.desk import heads
        from trading_hub.market.store import Store
        g = heads.gaps_now(Store(st.con, st.lock))
    except Exception:  # noqa: BLE001  no heads-up store: missing, with why
        return None, "futures feed unavailable"
    if not g.get("ts") or not g.get("chg"):
        return None, "no futures reading yet: the Desk heads-up fetches ES / NQ / RTY"
    try:
        age = (now - datetime.fromisoformat(g["ts"].replace("Z", "+00:00"))).total_seconds() / 60
    except (TypeError, ValueError):  # an unreadable or naive stamp: the age is unknown, so the reading is not used
        return None, "futures reading has no usable time stamp"
    if age > FUTURES_MAX_AGE_MIN:
        return None, f"futures reading is {age:.0f} minutes old"
    return g, None
