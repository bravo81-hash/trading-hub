"""core/quotes.py: what counts as a quote, and an idea restated at the bid/ask (22 Dec 2026)."""
from types import SimpleNamespace as NS

import pytest

from trading_hub.core import quotes as Q
from trading_hub.market import chain
from trading_hub.stocks import options_data as OD


def leg(qty, strike, bid, ask, right="C", expiry="20270115", **kw):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "bid": bid, "ask": ask, **kw}


@pytest.mark.parametrize("bid,ask,want", [(1.0, 1.2, 1.1), (0.0, 0.1, 0.05), (10.0, 9.0, None), (None, 1.0, None),
                                          (1.0, None, None), (0.0, 0.0, None), (float("nan"), 1.0, None)])
def test_mid_is_missing_not_guessed(bid, ask, want):
    assert Q.mid(bid, ask) == (None if want is None else pytest.approx(want))


def test_debit_spread_at_the_bid_ask():
    """100/110 call spread, long 1.80/2.20, short 0.60/1.00: 1.20 at mid, 1.60 crossing."""
    f = Q.at_fill([leg(1, 100, 1.8, 2.2), leg(-1, 110, 0.6, 1.0)], 120, 120, 880, exp_pnl=30)
    assert (f["cost"], f["slip"], f["max_loss"], f["max_profit"], f["exp_pnl"]) == (160, 40, 160, 840, -10)
    assert f["breakevens"] == [101.6]


def test_credit_spread_at_the_bid_ask_takes_in_less_and_risks_more():
    f = Q.at_fill([leg(-1, 100, 2.0, 2.4, "P"), leg(1, 90, 0.8, 1.2, "P")], -120, 880, 120)
    assert (f["cost"], f["max_loss"], f["max_profit"], f["breakevens"]) == (-80, 920, 80, [99.2])


@pytest.mark.parametrize("bad,why", [(leg(-1, 110, 5.0, 4.0), "no usable bid and ask"), (leg(-1, 110, 0.0, 0.0), "no usable"),
                                     (leg(-1, 110, 1.0, 1.3, source="model"), "model price"), (leg(-1, 110, 1.0, 1.3, stale=True), "no usable")])
def test_one_bad_leg_means_no_bid_ask_figure(bad, why):
    f = Q.at_fill([leg(1, 100, 1.8, 2.2), bad], 120, 120)
    assert set(f) == {"why"} and why in f["why"] and "110C" in f["why"]


def test_two_expiries_have_no_exact_breakeven():
    assert Q.at_fill([leg(-1, 100, 2.0, 2.2), leg(1, 100, 4.0, 4.4, expiry="20270219")], 210, 210)["breakevens"] is None


def test_a_crossed_index_quote_is_dropped_from_the_chain():
    c = NS(lastTradeDateOrContractMonth="20270115", strike=6000.0, right="P", conId=1, tradingClass="SPXW")
    g = NS(impliedVol=0.2, gamma=0.0, vega=1.0, theta=-1.0, delta=-0.4)
    row = chain._row(c, NS(bid=10.0, ask=9.0, modelGreeks=g))
    assert row["mid"] is None and row["bid"] is None and not chain._usable(row)
    assert chain._row(c, NS(bid=9.0, ask=10.0, modelGreeks=g))["mid"] == 9.5


def test_an_ask_alone_is_not_half_a_price():
    row = OD.norm_row(100, 0, 3.0, None, "C", 100, 30, {})
    assert row["mid"] is None and row["stale"]
    assert OD.norm_row(100, 0, 3.0, 1.4, "C", 100, 30, {})["mid"] == 1.4     # the last trade still counts, marked stale
