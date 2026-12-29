"""Combo orders (J1). from: FLY orders.py, generalised from FLY structures to Stage ticket combos.

transmit is ALWAYS False: no function here accepts a transmit flag. A combo is always BUY with its legs as
defined; the limit is signed (+ debit, − credit), as TWS quotes a combo. Never SELL a combo whose legs are the
position you want: IB reverses every leg on a SELL, which stages the opposite trade. SPX and RUT combos route
to CBOE, never SMART. Single-stock and ETF options (Stocks, 16 Dec 2026) route SMART. A one-leg ticket is
staged as a plain option order (BUY for a debit, SELL for a credit at the limit's size), not a one-leg BAG.
A hedge (29 Dec 2026) can be one leg of index futures or fund shares: PLAIN lists the only ones allowed, sent the same plain way.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

SYMBOLS = {"SPX": ("SPX", "SPXW"), "RUT": ("RUT", "RUTW")}
STOCK_TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}(\.[A-Z])?$")
CASH_INDEXES = {"NDX", "NDXP", "XSP", "VIX", "DJX", "OEX", "XEO", "MRUT"}


PLAIN = {"MES": ("FUT", "CME"), "ES": ("FUT", "CME"), "SPY": ("STK", "SMART"), "SH": ("STK", "SMART")}     # hedges that are no option


def ib_symbol(symbol: str) -> str:
    """TWS spells share classes with a space (BRK B), the hub with a dot (BRK.B)."""
    return symbol.replace(".", " ")


def route_for(symbol: str, sec: str = "OPT") -> str:
    """CBOE for SPX/RUT options, SMART for those of a single stock or ETF, and the one place each hedge in PLAIN trades; anything else is refused."""
    if sec != "OPT":
        if PLAIN.get(symbol, (None,))[0] != sec:
            raise ValueError(f"Stage can't send {symbol!r} as {sec}: only {', '.join(PLAIN)}")
        return PLAIN[symbol][1]
    if symbol in SYMBOLS:
        return "CBOE"
    if STOCK_TICKER.match(symbol or "") and symbol not in CASH_INDEXES and symbol not in ("SPXW", "RUTW"):
        return "SMART"
    raise ValueError(f"Stage can't route {symbol!r}: SPX/RUT on CBOE or a stock/ETF ticker on SMART only")


@dataclass
class ComboLegSpec:
    conId: int
    ratio: int
    action: str          # BUY or SELL
    exchange: str = "CBOE"
    openClose: int = 0
    tradingClass: str = "SPX"
    strike: float = 0.0
    right: str = ""
    expiry: str = ""
    secType: str = "OPT"      # OPT, or FUT / STK for the one leg of a hedge


@dataclass
class BagOrderSpec:
    name: str
    symbol: str
    legs: list[ComboLegSpec]
    quantity: int
    limit_price: float    # + debit, − credit
    sec_type: str = "BAG"
    exchange: str = "CBOE"
    currency: str = "USD"
    order_action: str = "BUY"
    tif: str = "DAY"
    ref: str = ""         # orderRef: which hub ticket and combo this is, shown in TWS
    account: str = ""     # the IBKR account the order is for; never left to TWS's default

    def __post_init__(self):
        kinds = {lg.secType for lg in self.legs} or {"OPT"}
        if kinds != {"OPT"} and len(self.legs) != 1:
            raise ValueError("a future or a share goes out on its own, never in a combo")
        route = route_for(self.symbol, next(iter(kinds)))
        if self.exchange != route or self.sec_type != "BAG":
            raise ValueError(f"a {self.symbol} order goes to {route}, not {self.exchange}")
        if self.order_action != "BUY":
            raise ValueError("combo must be BUY with legs as defined (a SELL reverses every leg)")
        if not isinstance(self.quantity, int) or self.quantity <= 0:
            raise ValueError("quantity must be a positive whole number")
        if not self.legs:
            raise ValueError("a combo needs legs")
        if not self.account:
            raise ValueError("an order needs its account (TWS would otherwise use its default account)")
        if self.tif not in ("DAY", "GTC"):
            raise ValueError(f"an order is for the day or stands until cancelled, not {self.tif!r}")
        for lg in self.legs:
            if lg.exchange != route or lg.ratio <= 0 or lg.action not in ("BUY", "SELL"):
                raise ValueError(f"bad combo leg {lg}")
            if not lg.conId:
                raise ValueError("each leg needs a qualified conId")
            if lg.tradingClass not in SYMBOLS.get(self.symbol, (self.symbol,)):
                raise ValueError(f"{lg.tradingClass} is not a {self.symbol} option")
        ids = [lg.conId for lg in self.legs]
        if len(set(ids)) != len(ids):   # TWS rejects a BAG that lists one contract twice (error 6079)
            raise ValueError(f"{self.name}: two combo legs are the same contract (duplicate conId): not staged")
        keys = [(lg.tradingClass, lg.expiry, float(lg.strike), lg.right) for lg in self.legs if lg.expiry]
        if len(set(keys)) != len(keys):
            raise ValueError(f"{self.name}: two combo legs are the same contract (expiry, strike, right): not staged")
        if len(self.legs) == 1 and (self.limit_price == 0 or (self.legs[0].action == "BUY") != (self.limit_price > 0)):
            raise ValueError("one leg: a buy needs a plus (debit) limit, a sale a minus (credit), never zero")

    @property
    def single(self) -> bool:
        return len(self.legs) == 1

    def as_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        legs = ", ".join(f"{lg.action} {lg.ratio}x {lg.strike:g}{lg.right} {lg.expiry} {lg.tradingClass}" for lg in self.legs)
        kind = "debit" if self.limit_price >= 0 else "credit"
        stands = ", GTC: stands until cancelled" if self.tif == "GTC" else ""
        if self.single:
            lg = self.legs[0]
            if lg.secType != "OPT":
                return (f"{self.name}: {lg.action} {self.quantity * lg.ratio} {self.symbol} {lg.secType}{' ' + lg.expiry if lg.expiry else ''} on {self.exchange} "
                        f"@ {abs(self.limit_price):.2f} | not transmitted")
            return (f"{self.name}: {lg.action} {self.quantity * lg.ratio} {self.symbol} {lg.strike:g}{lg.right} {lg.expiry} on "
                    f"{self.exchange} @ {abs(self.limit_price):.2f} ({kind}){stands} | not transmitted")
        return f"{self.name}: BUY {self.quantity} {self.symbol} BAG on {self.exchange} @ {self.limit_price:.2f} ({kind}){stands} | not transmitted | {legs}"


def _gcd_ratio(qtys: list[int]) -> int:
    from math import gcd
    g = 0
    for q in qtys:
        g = gcd(g, abs(q))
    return g or 1


def spec_for(combo: dict, symbol: str, lots: int, con_ids: dict, account: str, ref: str = "", tif: str = "DAY") -> BagOrderSpec:
    """A ticket combo → BagOrderSpec. Leg ratios are reduced (1:2:1), the lot count multiplies the order.
    ``con_ids`` maps (class, expiry, strike, right) → the conId TWS gave for that leg; a leg without one is refused."""
    g = _gcd_ratio([lg["qty"] for lg in combo["legs"]])
    route = route_for(symbol, combo["legs"][0].get("sec") or "OPT")
    legs = []
    for lg in combo["legs"]:
        key = (lg["tradingClass"], lg["expiry"], float(lg["strike"]), lg["right"])
        legs.append(ComboLegSpec(conId=int(con_ids.get(key) or 0), ratio=abs(lg["qty"]) // g,
                                 action="BUY" if lg["qty"] > 0 else "SELL", exchange=route, tradingClass=lg["tradingClass"],
                                 strike=float(lg["strike"]), right=lg["right"], expiry=lg["expiry"], secType=lg.get("sec") or "OPT"))
    # the ticket's limit is for the legs as listed; per combo unit it is divided by the ratio gcd
    total, unit = float(combo["limit"]), round(float(combo["limit"]) / g, 2) + 0.0   # + 0.0: never "-0.0"
    if total and not unit:
        raise ValueError(f"{combo['name']}: {total:+.2f} for {g} units is under a cent each: not staged")
    return BagOrderSpec(name=combo["name"], symbol=symbol, legs=legs, quantity=lots * g,
                        limit_price=unit, account=account, exchange=route, ref=ref, tif=tif)


def _ib():
    from ib_async import ComboLeg, Contract, LimitOrder
    return Contract, ComboLeg, LimitOrder


def to_ib(spec: BagOrderSpec):
    """(Contract, LimitOrder): the order is built with transmit=False and set to False again before use."""
    Contract, ComboLeg, LimitOrder = _ib()  # noqa: N806
    if spec.single:  # one leg: the option (or the hedge's future or shares) itself, BUY for a debit, SELL for a credit, at the limit's size
        lg = spec.legs[0]
        opt = Contract(conId=lg.conId, symbol=ib_symbol(spec.symbol), secType=lg.secType, currency=spec.currency, exchange=spec.exchange)
        order = LimitOrder(lg.action, spec.quantity * lg.ratio, abs(spec.limit_price), tif=spec.tif, transmit=False)
        order.transmit = False
        order.account = spec.account
        order.orderRef = spec.ref
        return opt, order
    bag = Contract(symbol=ib_symbol(spec.symbol), secType="BAG", currency=spec.currency, exchange=spec.exchange)
    bag.comboLegs = [ComboLeg(conId=lg.conId, ratio=lg.ratio, action=lg.action, exchange=lg.exchange,
                              openClose=lg.openClose) for lg in spec.legs]
    order = LimitOrder(spec.order_action, spec.quantity, spec.limit_price, tif=spec.tif, transmit=False)
    order.transmit = False
    order.account = spec.account
    order.orderRef = spec.ref
    return bag, order


def place(ib, spec: BagOrderSpec):
    """Send one combo, untransmitted. Returns ib_async's Trade; `outcome` reads what TWS made of it."""
    bag, order = to_ib(spec)
    if order.transmit is not False:
        raise RuntimeError("safety abort: order is not transmit=False")
    return ib.placeOrder(bag, order)


def already_open(ib, spec: BagOrderSpec):
    """This very order when it is already in TWS from this session (never placed twice), or None. A reference alone doesn't
    say it is: ticket numbers start again with a new database, so the same name can belong to another trade. That is an
    error, and nothing is sent: two live orders under one name could not be told apart afterwards."""
    t = next((t for t in getattr(ib, "openTrades", list)() if spec.ref and getattr(t.order, "orderRef", "") == spec.ref), None)
    if t is None:
        return None

    def shape(contract, order) -> tuple:
        legs = [(contract.conId, 1, "")] if contract.secType != "BAG" else [(lg.conId, lg.ratio, lg.action) for lg in contract.comboLegs or []]
        return str(order.account or ""), str(order.action), str(order.orderType), str(order.tif or "DAY"), float(order.totalQuantity), round(float(order.lmtPrice), 4), sorted((int(c), int(n), str(a)) for c, n, a in legs)

    if shape(t.contract, t.order) != shape(*to_ib(spec)):
        raise ValueError(f"TWS already holds a different order called {spec.ref} (another account, contract, size, limit or order type): look at it in TWS, then make this ticket again")
    return t


def outcome(trade) -> tuple[str, str]:
    """("rejected" | "accepted" | "waiting", TWS's words) for a placed order.

    ib_async starts every order at PendingSubmit itself, so that alone says nothing. TWS reports an order back (openOrder,
    a permId or another status) only once it is transmitted: IBKR's guide says an untransmitted one "can't be viewed"
    from the API. So "waiting" is the normal answer for a staged order (all four tickets of 22 Dec 2026), not a fault, and
    not proof that TWS has it either. An error that ends the order sets it to Cancelled; warnings (order still live) set
    ValidationError. Inactive counts as a rejection only with an error beside it."""
    st = getattr(trade, "orderStatus", None)
    status = str(getattr(st, "status", "") or "")
    said = "; ".join(str(e.message) for e in getattr(trade, "log", None) or [] if getattr(e, "errorCode", 0))
    if status in ("Cancelled", "ApiCancelled") or (status == "Inactive" and said):
        return "rejected", said or status
    if (status not in ("", "PendingSubmit", "ValidationError") or getattr(st, "permId", 0)
            or getattr(trade, "serverOrder", None) is not None):
        return "accepted", said or status
    return "waiting", said or status


def filled_legs(fills: list, lots: float, combo: dict, con_ids: list[int] | None = None) -> list[float]:
    """Contracts filled of each leg, in the combo's leg order. TWS reports a combo as the bag itself and as each of its
    legs; the larger of the two counts. `con_ids`: which contract each leg went out as; without it a leg's own executions
    are shared out in order, which is right for a combo that fills whole."""
    from math import gcd
    qtys = [abs(int(lg["qty"])) for lg in combo["legs"]]
    g = gcd(*qtys)
    units = max([float(f.execution.cumQty or 0) for f in fills if f.contract.secType == "BAG"], default=0.0)
    seen: dict[int, float] = {}
    for f in fills:
        if f.contract.secType != "BAG":
            seen[f.contract.conId] = max(seen.get(f.contract.conId, 0.0), float(f.execution.cumQty or 0))
    if con_ids:
        by_leg = [seen.get(c, 0.0) for c in con_ids]
    else:
        left, by_leg = sum(seen.values()), []
        for q in qtys:
            by_leg.append(min(left, float(q * lots)))
            left -= by_leg[-1]
    return [min(max(units * q / g, x), float(q * lots)) for q, x in zip(qtys, by_leg, strict=True)]


def real_lots(trade, fills: list, lots: float, combo: dict, con_ids: list[int] | None = None) -> float:
    """The lots this combo is really for. He can change an order's size in TWS before he transmits it: on 23 Dec 2026 a
    ticket for 1 filled at 2, and the hub went on counting 1 (BUG-70). The order's own size when this connection has it,
    else `lots` (what was last known), and never less than what filled."""
    from math import ceil, gcd
    qtys = [abs(int(lg["qty"])) for lg in combo["legs"]]
    g = gcd(*qtys)
    size = float(getattr(trade.order, "totalQuantity", 0) or 0) / g if trade is not None else 0.0
    done = [float(f.execution.cumQty or 0) / g for f in fills if f.contract.secType == "BAG"]
    for c, q in zip(con_ids or [], qtys, strict=False):
        done += [float(f.execution.cumQty or 0) / q for f in fills if f.contract.secType != "BAG" and f.contract.conId == c]
    most = max(done, default=0.0)
    size = size or float(lots)
    return size if size >= most - 1e-9 else float(ceil(most - 1e-9))


def is_ours(contract, account: str, ours: str | None, con_ids: list[int] | None) -> bool:
    """Whether an order or a fill with our reference is really this combo: the account it was confirmed for and the
    contracts that were sent. A reference alone can be left over from another database or another day."""
    if ours and account and account != ours:
        return False
    ids = {int(x) for x in con_ids or []}
    if not ids:             # sent before the hub kept them
        return True
    legs = {int(lg.conId) for lg in getattr(contract, "comboLegs", None) or []}
    if contract.secType == "BAG":
        return not legs or legs == ids       # an execution of the bag itself lists no legs
    return int(contract.conId or 0) in ids


def progress(trade, done: list[float], lots: float, combo: dict) -> str | None:
    """What became of one staged combo. `done`: filled_legs. Reads only.
    sent_unseen  TWS has said nothing about it. Normal while transmit is off, so it proves nothing: he has to look
    waiting      TWS reported it and it isn't working yet
    working · filled · cancelled
    part         some filled, the rest can still fill · part_off: some filled, the rest was cancelled
    None         this connection knows nothing about it (staged before a restart, and no fill today)"""
    full = [abs(int(lg["qty"])) * lots for lg in combo["legs"]]
    status = str(trade.orderStatus.status) if trade is not None else ""
    if status == "Filled" or all(d >= f for d, f in zip(done, full, strict=True)):
        return "filled"
    seen = None if trade is None else outcome(trade)[0]
    if any(done):   # what did fill must stay in sight, whatever became of the rest
        return "part_off" if seen == "rejected" else "part"
    if seen is None:
        return None
    if seen == "accepted":
        return "waiting" if status in ("", "PendingSubmit", "ValidationError", "Inactive") else "working"
    return {"rejected": "cancelled", "waiting": "sent_unseen"}[seen]
