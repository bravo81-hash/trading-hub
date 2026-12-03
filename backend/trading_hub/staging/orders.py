"""Combo orders for Cboe (J1). from: FLY orders.py, generalised from FLY structures to Stage ticket combos.

transmit is ALWAYS False: no function here accepts a transmit flag. A combo is always BUY with its legs as
defined; the limit is signed (+ debit, − credit), as TWS quotes a combo. Never SELL a combo whose legs are the
position you want: IB reverses every leg on a SELL, which stages the opposite trade. SPX and RUT combos route
to CBOE, never SMART.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

SYMBOLS = {"SPX": ("SPX", "SPXW"), "RUT": ("RUT", "RUTW")}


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
    account: str = ""     # the IBKR account the order is for; never left to TWS's default

    def __post_init__(self):
        if self.symbol not in SYMBOLS:
            raise ValueError("Stage builds SPX or RUT combos only")
        if self.exchange != "CBOE" or self.sec_type != "BAG":
            raise ValueError("an index BAG goes to CBOE, not SMART")
        if self.order_action != "BUY":
            raise ValueError("combo must be BUY with legs as defined (a SELL reverses every leg)")
        if not isinstance(self.quantity, int) or self.quantity <= 0:
            raise ValueError("quantity must be a positive whole number")
        if not self.legs:
            raise ValueError("a combo needs legs")
        if not self.account:
            raise ValueError("an order needs its account (TWS would otherwise use its default account)")
        for lg in self.legs:
            if lg.exchange != "CBOE" or lg.ratio <= 0 or lg.action not in ("BUY", "SELL"):
                raise ValueError(f"bad combo leg {lg}")
            if not lg.conId:
                raise ValueError("each leg needs a qualified conId")
            if lg.tradingClass not in SYMBOLS[self.symbol]:
                raise ValueError(f"{lg.tradingClass} is not a {self.symbol} option")

    def as_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        legs = ", ".join(f"{lg.action} {lg.ratio}x {lg.strike:g}{lg.right} {lg.expiry} {lg.tradingClass}" for lg in self.legs)
        kind = "debit" if self.limit_price >= 0 else "credit"
        return f"{self.name}: BUY {self.quantity} {self.symbol} BAG on CBOE @ {self.limit_price:.2f} ({kind}) | not transmitted | {legs}"


def _gcd_ratio(qtys: list[int]) -> int:
    from math import gcd
    g = 0
    for q in qtys:
        g = gcd(g, abs(q))
    return g or 1


def spec_for(combo: dict, symbol: str, lots: int, con_ids: dict, account: str) -> BagOrderSpec:
    """A ticket combo → BagOrderSpec. Leg ratios are reduced (1:2:1), the lot count multiplies the order.
    ``con_ids`` maps (class, expiry, strike, right) → qualified conId."""
    g = _gcd_ratio([lg["qty"] for lg in combo["legs"]])
    legs = []
    for lg in combo["legs"]:
        key = (lg["tradingClass"], lg["expiry"], float(lg["strike"]), lg["right"])
        legs.append(ComboLegSpec(conId=int(con_ids.get(key) or lg.get("conId") or 0), ratio=abs(lg["qty"]) // g,
                                 action="BUY" if lg["qty"] > 0 else "SELL", tradingClass=lg["tradingClass"],
                                 strike=float(lg["strike"]), right=lg["right"], expiry=lg["expiry"]))
    # the ticket's limit is for the legs as listed; per combo unit it is divided by the ratio gcd
    return BagOrderSpec(name=combo["name"], symbol=symbol, legs=legs, quantity=lots * g,
                        limit_price=round(float(combo["limit"]) / g, 2), account=account)


def _ib():
    from ib_async import ComboLeg, Contract, LimitOrder
    return Contract, ComboLeg, LimitOrder


def to_ib(spec: BagOrderSpec):
    """(Contract, LimitOrder): the order is built with transmit=False and set to False again before use."""
    Contract, ComboLeg, LimitOrder = _ib()  # noqa: N806
    bag = Contract(symbol=spec.symbol, secType="BAG", currency=spec.currency, exchange=spec.exchange)
    bag.comboLegs = [ComboLeg(conId=lg.conId, ratio=lg.ratio, action=lg.action, exchange=lg.exchange,
                              openClose=lg.openClose) for lg in spec.legs]
    order = LimitOrder(spec.order_action, spec.quantity, spec.limit_price, tif=spec.tif, transmit=False)
    order.transmit = False
    order.account = spec.account
    return bag, order


def place(ib, spec: BagOrderSpec) -> str:
    """Place one combo, untransmitted. Returns the confirmation text with TWS's order id."""
    bag, order = to_ib(spec)
    if order.transmit is not False:
        raise RuntimeError("safety abort: order is not transmit=False")
    trade = ib.placeOrder(bag, order)
    oid = getattr(getattr(trade, "order", None), "orderId", "?")
    return f"STAGED (not transmitted) {spec.summary()} | TWS orderId {oid}"
