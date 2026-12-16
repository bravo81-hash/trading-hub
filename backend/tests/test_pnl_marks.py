"""16 Dec 2026: the hub's trade P&L swung hundreds of dollars between refreshes and away from ONE's (Do today showed
1.MAR/APR.130/160 at +$696 and "Close: target"; live bid/ask mids put it near −$410). Cause: legs were marked at IB's
model price (tick 106 optPrice), not the market, and commissions were left out. Legs are now marked at the bid/ask
mid, commissions count, and a trade with a leg off a market quote gets "Check P&L", never a P&L-driven action."""
import copy
from types import SimpleNamespace as NS

from test_lifecycle_rules import BOOK, NOW
from test_risk_feed import ONE_MAP, ROWS, one_trades

from trading_hub.positions import one_reader
from trading_hub.risk import feed, plans
from trading_hub.risk.model import prep


def _pos(strike, qty=-2.0):
    c = NS(conId=int(strike), secType="OPT", symbol="SPX", tradingClass="SPXW", lastTradeDateOrContractMonth="20260821",
           strike=strike, right="P", multiplier="100")
    return NS(account="U1111111", contract=c, position=qty)


def _g(**k):
    return {"opt_price": 30.0, "iv": 0.3, "greeks_source": "ib", "market_data_type": 1, "und_price": 6380.0, **k}


def _marks(g):
    return feed.ibkr_marks([_pos(6400.0)], {6400: g}, {}, lambda a: "MGN")[0]


def test_leg_is_marked_at_the_bid_ask_mid_not_ibs_model_price():
    m = _marks(_g(bid=24.0, ask=25.0))
    assert m["mid"] == 24.5 and m["price_src"] == "bid/ask mid"


def test_no_two_sided_quote_falls_back_to_the_model_and_says_so():
    for bid, ask in ((None, 25.0), (-1.0, 25.0), (24.0, 0.0), (26.0, 25.0)):
        m = _marks(_g(bid=bid, ask=ask))
        assert m["mid"] == 30.0 and m["price_src"] == "IB model"
    assert _marks(_g(greeks_source="prior_close_estimate"))["price_src"] == "prior close"
    assert feed.market_mid(0.0, 0.1) == 0.05  # a zero bid is a real quote (far OTM)


def test_commissions_count_in_the_pnl():
    leg_marks = [{"account": "MGN", "tradingClass": "SPXW", "underlying": "SPX", "expiry": "20260821", "right": "P",
                  "strike": s, "qty": q, "mid": m, "quote": "live", "price_src": "bid/ask mid", "iv": 0.3, "spot": 6380.0}
                 for s, q, m in ((6400.0, -2.0, 25.0), (6300.0, 2.0, 12.0))]
    rows = [{**ROWS[0], "comms": 5.4}]
    t = feed.build(one_trades()[:1], rows, leg_marks, ONE_MAP, {}, NOW)["trades"][0]
    assert t["one_pnl"] == -5.4
    p = prep(t, NOW)
    # -2 x (25 - 30) x 100 + 2 x (12 - 10) x 100 - 5.40
    assert round(p["pnl_now"], 2) == 1394.6
    # no Comms column: the legs' own commissions
    tr = one_trades()[:1]
    tr[0]["legs"] = [{**lg, "comm": 1.5} for lg in tr[0]["legs"]]
    assert feed.build(tr, ROWS, leg_marks, ONE_MAP, {}, NOW)["trades"][0]["one_pnl"] == -3.0


def test_one_trade_row_carries_comms_and_its_pnl():
    cols = {n: i for i, n in enumerate(["", "Account", "TradeId", "TradeName", "Margin", "Comms", "PnL"])}
    r = one_reader.parse_trade_row(["", "3.ALLANTIS", "215", "x", "9,558.20", "16.20", "-16.20"], cols)
    assert r["comms"] == 16.2 and r["one_report_pnl"] == -16.2
    assert one_reader.parse_trade_row(["", "A", "1", "x", "10"], {n: i for i, n in enumerate(["", "Account", "TradeId", "TradeName", "Margin"])})["comms"] is None


def _trade(src):
    t = copy.deepcopy(BOOK["trades"][0])
    for lg in t["legs"]:
        if isinstance(lg.get("mark"), dict):
            lg["mark"]["src"] = "bid/ask mid"
    t["legs"][0]["mark"]["src"] = src
    p = prep(t, NOW)
    p["total_pct"] = 7.5
    p["ivts_close"] = {"value": 0.9, "date": "2026-10-02"}
    return p


def test_target_close_fires_only_on_market_quotes():
    assert plans.plan_of(_trade("bid/ask mid"), NOW)["act"] == "close"
    pl = plans.plan_of(_trade("IB model"), NOW)
    assert pl["act"] == "marks" and pl["label"] == "Check P&L" and pl["unverified"] and not pl["partial"]
    assert "IB model" in pl["why"] and "not verified" in pl["why"]


def test_marks_without_a_source_label_are_not_judged():
    t = prep(copy.deepcopy(BOOK["trades"][0]), NOW)
    assert t["unquoted"] == []
