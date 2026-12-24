"""C17: the orders waiting in TWS, matched to the open trades they would close. Read only."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from trading_hub.positions import orders
from trading_hub.risk import exits

LEGS = [{"conId": 1, "tradingClass": "SPXW", "expiry": "20270115", "strike": 6500.0, "right": "P"}, {"conId": 2, "tradingClass": "SPXW", "expiry": "20270115", "strike": 6400.0, "right": "P"},
        {"conId": 3, "tradingClass": "CSCO", "expiry": "20261218", "strike": 75.0, "right": "P"}]


def bag(action, legs, price=None, kind="LMT", units=1, status="Submitted", **o):
    return NS(contract=NS(secType="BAG", symbol="SPX", conId=0, comboLegs=[NS(conId=c, ratio=r, action=a) for c, r, a in legs]),
              order=NS(**{"action": action, "orderType": kind, "lmtPrice": price if price is not None else 1.7976931348623157e308, "auxPrice": 1.7976931348623157e308,
                          "totalQuantity": units, "account": "U1", "tif": "GTC", "conditions": [], **o}), orderStatus=NS(status=status, filled=0, remaining=units))


def single(action, con, price, units=1, **o):
    t = bag(action, [], price, units=units, **o)
    t.contract = NS(secType="OPT", symbol="CSCO", conId=con, tradingClass="CSCO", lastTradeDateOrContractMonth="20261218", strike=75.0, right="P")
    return t


def read(*trades):
    class IB:
        async def reqAllOpenOrdersAsync(self):
            return list(trades)
    return asyncio.run(orders.read(IB(), LEGS, lambda a: {"U1": "MGN"}.get(a, "")))["orders"]


FLY = {"id": "a", "name": "fly", "account": "MGN", "underlying": "SPX", "one_pnl": 100.0, "legs": [
    {"qty": 2.0, "strike": 6500.0, "right": "P", "expiry": "2027-01-16", "root": "SPXW", "open_price": 50.0}, {"qty": -2.0, "strike": 6400.0, "right": "P", "expiry": "2027-01-16", "root": "SPXW", "open_price": 30.0}]}
PUT = {"id": "b", "name": "put", "account": "MGN", "underlying": "CSCO", "legs": [{"qty": -2.0, "strike": 75.0, "right": "P", "expiry": "2026-12-18", "root": "CSCO", "open_price": 1.5}]}
CLOSE = [(1, 1, "BUY"), (2, 1, "SELL")]      # as bought: the order sells the bag


def test_a_closing_combo_finds_its_trade_and_says_what_it_would_make():
    by, loose = exits.match(read(bag("SELL", CLOSE, 25.0, units=2)), [FLY, PUT])
    o, = by["a"]
    assert not loose and o["full"] and o["role"] == "target" and o["tif"] == "GTC"
    assert o["usd"] == pytest.approx(100 + 25 * 200 - (2 * 5000 - 2 * 3000) - 4 * exits.COMM_SIDE)
    assert exits.cover(by["a"]) == "target"


def test_one_lot_of_two_is_part_of_it_and_a_stop_beside_the_target_makes_both():
    by, _ = exits.match(read(bag("SELL", CLOSE, 25.0)), [FLY])
    assert by["a"][0]["closes"] == 0.5 and by["a"][0]["usd"] is None and exits.cover(by["a"]) == "part"
    by, _ = exits.match(read(single("BUY", 3, 0.5, units=2), single("BUY", 3, None, units=2, orderType="STP", auxPrice=4.0)), [PUT])
    assert exits.cover(by["b"]) == "both" and [round(o["usd"]) for o in by["b"]] == [197, -503]


def test_a_roll_an_opening_order_and_another_account_close_nothing_whole():
    roll = bag("BUY", [(3, 1, "BUY"), (99, 1, "SELL")], -0.4, units=2)
    by, loose = exits.match(read(roll), [PUT])
    assert by["b"][0]["opens"] and not by["b"][0]["full"] and exits.cover(by["b"]) == "part" and not loose
    by, loose = exits.match(read(single("SELL", 3, 2.0), single("BUY", 3, 0.5, units=2, account="U2")), [PUT])
    assert not by and len(loose) == 2 and "U2" not in str(loose)


def test_an_order_not_working_yet_covers_nothing_and_finished_ones_are_gone():
    got = read(single("BUY", 3, 0.5, units=2, status="Inactive"), single("BUY", 3, 0.5, units=2, status="Filled"))
    by, _ = exits.match(got, [PUT])
    assert len(got) == 1 and exits.cover(by["b"]) == "none"


def test_a_condition_is_told_in_words():
    o, = read(single("BUY", 3, None, units=2, orderType="MKT", conditions=[NS(condType=1, isMore=False, price=5880.0), NS(condType=3, isMore=True, time="20261210 15:30:00 US/Eastern")]))
    assert o["when"] == ["price at or below 5,880", "after 10 Dec 15:30"]
    assert exits.role(o) == "condition"


def test_no_answer_is_never_no_orders():
    class IB:
        async def reqAllOpenOrdersAsync(self):
            raise RuntimeError("busy")
    got = asyncio.run(orders.read(IB(), LEGS, str))
    assert got["status"] == "failed" and "busy" in got["why"]
