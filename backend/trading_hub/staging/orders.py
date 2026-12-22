"""Combo orders (J1). from: FLY orders.py, generalised from FLY structures to Stage ticket combos.

transmit is ALWAYS False: no function here accepts a transmit flag. A combo is always BUY with its legs as
defined; the limit is signed (+ debit, − credit), as TWS quotes a combo. Never SELL a combo whose legs are the
position you want: IB reverses every leg on a SELL, which stages the opposite trade. SPX and RUT combos route
to CBOE, never SMART. Single-stock and ETF options (Stocks, 16 Dec 2026) route SMART. A one-leg ticket is
staged as a plain option order (BUY for a debit, SELL for a credit at the limit's size), not a one-leg BAG.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

SYMBOLS = {"SPX": ("SPX", "SPXW"), "RUT": ("RUT", "RUTW")}
STOCK_TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}(\.[A-Z])?$")
CASH_INDEXES = {"NDX", "NDXP", "XSP", "VIX", "DJX", "OEX", "XEO", "MRUT"}


def ib_symbol(symbol: str) -> str:
    """TWS spells share classes with a space (BRK B), the hub with a dot (BRK.B)."""
    return symbol.replace(".", " ")


def route_for(symbol: str) -> str:
    """CBOE for SPX/RUT, SMART for a single stock or ETF; anything else is refused."""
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
        route = route_for(self.symbol)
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
            raise ValueError("one leg: a bought option needs a debit (+) limit, a sold one a credit (−), never zero")

    @property
    def single(self) -> bool:
        return len(self.legs) == 1

    def as_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        legs = ", ".join(f"{lg.action} {lg.ratio}x {lg.strike:g}{lg.right} {lg.expiry} {lg.tradingClass}" for lg in self.legs)
        kind = "debit" if self.limit_price >= 0 else "credit"
        if self.single:
            lg = self.legs[0]
            return (f"{self.name}: {lg.action} {self.quantity * lg.ratio} {self.symbol} {lg.strike:g}{lg.right} {lg.expiry} on "
                    f"{self.exchange} @ {abs(self.limit_price):.2f} ({kind}) | not transmitted")
        return f"{self.name}: BUY {self.quantity} {self.symbol} BAG on {self.exchange} @ {self.limit_price:.2f} ({kind}) | not transmitted | {legs}"


def _gcd_ratio(qtys: list[int]) -> int:
    from math import gcd
    g = 0
    for q in qtys:
        g = gcd(g, abs(q))
    return g or 1


def spec_for(combo: dict, symbol: str, lots: int, con_ids: dict, account: str, ref: str = "") -> BagOrderSpec:
    """A ticket combo → BagOrderSpec. Leg ratios are reduced (1:2:1), the lot count multiplies the order.
    ``con_ids`` maps (class, expiry, strike, right) → the conId TWS gave for that leg; a leg without one is refused."""
    g = _gcd_ratio([lg["qty"] for lg in combo["legs"]])
    route = route_for(symbol)
    legs = []
    for lg in combo["legs"]:
        key = (lg["tradingClass"], lg["expiry"], float(lg["strike"]), lg["right"])
        legs.append(ComboLegSpec(conId=int(con_ids.get(key) or 0), ratio=abs(lg["qty"]) // g,
                                 action="BUY" if lg["qty"] > 0 else "SELL", exchange=route, tradingClass=lg["tradingClass"],
                                 strike=float(lg["strike"]), right=lg["right"], expiry=lg["expiry"]))
    # the ticket's limit is for the legs as listed; per combo unit it is divided by the ratio gcd
    total, unit = float(combo["limit"]), round(float(combo["limit"]) / g, 2) + 0.0   # + 0.0: never "-0.0"
    if total and not unit:
        raise ValueError(f"{combo['name']}: {total:+.2f} for {g} units is under a cent each: not staged")
    return BagOrderSpec(name=combo["name"], symbol=symbol, legs=legs, quantity=lots * g,
                        limit_price=unit, account=account, exchange=route, ref=ref)


def _ib():
    from ib_async import ComboLeg, Contract, LimitOrder
    return Contract, ComboLeg, LimitOrder


def to_ib(spec: BagOrderSpec):
    """(Contract, LimitOrder): the order is built with transmit=False and set to False again before use."""
    Contract, ComboLeg, LimitOrder = _ib()  # noqa: N806
    if spec.single:  # one leg: the option itself, BUY for a debit, SELL for a credit, at the limit's size
        lg = spec.legs[0]
        opt = Contract(conId=lg.conId, symbol=ib_symbol(spec.symbol), secType="OPT", currency=spec.currency, exchange=spec.exchange)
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


def already_open(ib, ref: str) -> bool:
    """True when an order with this reference is already in TWS from this session (never placed twice)."""
    trades = getattr(ib, "openTrades", list)()
    return bool(ref) and any(getattr(t.order, "orderRef", "") == ref for t in trades)


def outcome(trade) -> tuple[str, str]:
    """("rejected" | "accepted" | "waiting", TWS's words) for a placed order.

    ib_async starts every order at PendingSubmit itself, so that alone says nothing. TWS reports an order back (openOrder,
    a permId or another status) only once it is transmitted: IBKR's guide says an untransmitted one "can't be viewed"
    from the API. So "waiting" is the normal answer for a staged order (all four tickets of 22 Dec 2026), not a fault. An error that ends the order sets it to Cancelled; warnings
    (order still live) set ValidationError. Inactive counts as a rejection only with an error beside it."""
    st = getattr(trade, "orderStatus", None)
    status = str(getattr(st, "status", "") or "")
    said = "; ".join(str(e.message) for e in getattr(trade, "log", None) or [] if getattr(e, "errorCode", 0))
    if status in ("Cancelled", "ApiCancelled") or (status == "Inactive" and said):
        return "rejected", said or status
    if (status not in ("", "PendingSubmit", "ValidationError") or getattr(st, "permId", 0)
            or getattr(trade, "serverOrder", None) is not None):
        return "accepted", said or status
    return "waiting", said or status


def _filled(fills: list, lots: int, combo: dict) -> bool | None:
    """Whether the executions of one combo cover all of it: True, False (some), None (none). TWS reports a combo as the bag
    itself and as each of its legs; either one is enough."""
    from math import gcd
    qtys = [abs(int(lg["qty"])) for lg in combo["legs"]]
    if not fills:
        return None
    bag = [float(f.execution.cumQty or 0) for f in fills if f.contract.secType == "BAG"]
    if bag and max(bag) >= lots * gcd(*qtys):
        return True
    legs: dict[int, float] = {}
    for f in fills:
        if f.contract.secType != "BAG":
            legs[f.contract.conId] = max(legs.get(f.contract.conId, 0.0), float(f.execution.cumQty or 0))
    return sum(legs.values()) >= lots * sum(qtys)


def progress(trade, fills: list, lots: int, combo: dict) -> str | None:
    """What became of one staged combo: filled · part · cancelled · working · waiting (for Transmit). None when this
    connection knows nothing about it (staged before a restart, and no fill today). Reads only."""
    done = _filled(fills, lots, combo)
    if done:
        return "filled"
    if trade is not None and str(trade.orderStatus.status) == "Filled":
        return "filled"
    if done is False:   # also when the rest was cancelled: what did fill must stay in sight
        return "part"
    if trade is None:
        return None
    return {"rejected": "cancelled", "accepted": "working", "waiting": "waiting"}[outcome(trade)[0]]
