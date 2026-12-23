"""Where a held stock option trade stands: P&L and breakeven with past rolls in, and the hub's exit rules on live marks."""
from __future__ import annotations

from datetime import datetime

import pytest

from trading_hub.core import clock
from trading_hub.risk.inputs import validate
from trading_hub.stocks import exits, trade_stand as TS

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=clock.ET)
MID = "bid/ask mid"


def leg(qty, strike, right, expiry, opened, mid, src=MID, iv=0.35):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": "XYZ", "open_price": opened,
            "mark": {"mid": mid, "iv": iv, "quote": "live", "src": src}}


def trade(*legs, spot=100.0, one_pnl=0.0, margin=1000.0, **kw):
    t = {"id": "SMSF:1", "name": "test", "account": "SMSF", "underlying": "XYZ", "strategy": None, "spot": spot, "margin": margin,
         "one_pnl": one_pnl, "legs": list(legs), **kw}
    return validate({"trades": [t]})["trades"][0]


def at_close(x, day="2026-12-17", kind="close"):
    return {"close": x, "date": day, "kind": kind}


def stand(t, close, now=NOW, as_of=NOW):
    return TS.stand(t, at_close(close) if isinstance(close, float) else close, now, as_of)


def checks(r):
    return {c["id"]: c for c in r["checks"]}


def test_zebra_counts_past_rolls_in_the_breakeven():
    r = stand(trade(leg(2, 100, "C", "2027-02-19", 12, 10), leg(-1, 110, "C", "2027-02-19", 4, 3), spot=104, one_pnl=-500), 104.0, NOW)
    assert r["kind"] == "zebra" and r["dte"] == 63 and r["realised"] == -500
    assert r["pnl"] == pytest.approx(-500 + 2 * 100 * -2 + 100)
    assert r["breakeven_open"] == [pytest.approx(110)]          # 2 x 10 = the 20.00 debit
    assert r["breakeven"] == [pytest.approx(115)]               # 5.00 a share lost before: one share's delta above the short strike
    assert r["state"] == "ok"


def test_zebra_time_and_long_strike_rules_fire():
    soon = stand(trade(leg(2, 100, "C", "2027-01-15", 12, 10), leg(-1, 110, "C", "2027-01-15", 4, 3)), 104.0, NOW)
    assert checks(soon)["time"]["state"] == "soon"              # 28 days
    late = stand(trade(leg(2, 100, "C", "2027-01-08", 12, 10), leg(-1, 110, "C", "2027-01-08", 4, 3)), 99.0, NOW)
    assert checks(late)["time"]["state"] == "fired" and "strike" not in checks(late)      # the time exit is the rule now
    low = stand(trade(leg(2, 100, "C", "2027-02-19", 12, 10), leg(-1, 110, "C", "2027-02-19", 4, 3)), 99.0, NOW)
    assert checks(low)["strike"]["state"] == low["state"] == "fired"


def test_call_spread_takes_half_of_the_maximum():
    def at(lo, sh):
        return checks(stand(trade(leg(2, 100, "C", "2027-02-19", 6, lo), leg(-2, 110, "C", "2027-02-19", 2, sh)), 105.0, NOW))["profit"]
    assert at(9, 2)["state"] == "fired" and "50%" in at(9, 2)["text"]      # +3.00 of a possible 6.00
    assert at(8.8, 2)["state"] == "ok"


def test_short_put_rules_and_the_roll_that_lost():
    r = stand(trade(leg(-1, 165, "P", "2027-06-17", 41, 33), spot=140, one_pnl=-2700), 140.0, NOW)
    c = checks(r)
    assert c["strike"]["state"] == "fired" and c["profit"]["state"] == "ok" and c["time"]["state"] == "ok"
    assert r["pnl"] == pytest.approx(-2700 + 800) and r["breakeven"] == [pytest.approx(151)] and r["breakeven_open"] == [pytest.approx(124)]
    won = checks(stand(trade(leg(-1, 90, "P", "2027-02-19", 2, 1)), 100.0, NOW))
    assert won["profit"]["state"] == "fired" and won["strike"]["state"] == "ok"
    lost = checks(stand(trade(leg(-1, 90, "P", "2027-02-19", 2, 5)), 92.0, NOW))
    assert "2.5x its credit" in lost["profit"]["text"]


def test_diagonal_roll_and_campaign_rules():
    def at(short_mid, exp="2027-01-29", long_mid=25.0, spot=100.0, **kw):
        return stand(trade(leg(1, 80, "C", "2027-12-17", 24, long_mid), leg(-1, 105, "C", exp, 3, short_mid), spot=spot, **kw), 100.0, NOW)
    assert checks(at(2.0))["roll"]["state"] == "ok"
    assert checks(at(0.5))["roll"]["state"] == "soon" and checks(at(0.2))["roll"]["state"] == "fired"
    assert checks(at(2.0, exp="2026-12-24"))["roll"]["state"] == "soon"     # 6 days
    assert checks(at(2.0, exp="2026-12-23"))["roll"]["state"] == "fired"    # 5 days
    # in the money now: what it was sold for may have held intrinsic value, so it asks for a look and no more
    assert checks(at(5.1, spot=110.0))["roll"]["state"] == "soon"
    assert checks(at(2.0, long_mid=36))["campaign"]["state"] == "fired"
    assert checks(at(2.0, one_pnl=-1000))["campaign"]["state"] == "fired" and checks(at(2.0))["campaign"]["state"] == "ok"
    r = at(2.0)
    assert r["long_dte"] == 364 and r["breakeven_model"] and r["breakeven"]
    assert checks(at(2.0, spot=None))["roll"]["state"] == "missing"         # time value needs the live price


def test_missing_data_is_missing_never_fine():
    z = (leg(2, 100, "C", "2027-02-19", 12, 10), leg(-1, 110, "C", "2027-02-19", 4, 3))
    model = stand(trade(leg(1, 100, "C", "2027-02-19", 6, 9, src="IB model"), leg(-1, 110, "C", "2027-02-19", 2, 2)), 105.0, NOW)
    assert model["pnl"] is None and "two-sided" in model["why"] and checks(model)["profit"]["state"] == "missing"
    rolled = stand(trade(z[0], {**z[1], "mark": None}), 104.0, NOW)
    assert rolled["pnl"] is None and rolled["breakeven"] is None and rolled["state"] == "missing" and "last roll" in rolled["why"]
    closed = stand(trade(*z, one_pnl=None, realized_missing=True), 104.0, NOW)
    assert closed["pnl"] is None and closed["breakeven"] is None and closed["realised"] is None
    no_iv = stand(trade(leg(1, 80, "C", "2027-12-17", 24, 25, iv=None), leg(-1, 105, "C", "2027-01-29", 3, 2)), 100.0, NOW)
    assert no_iv["breakeven"] is None                            # never priced on the 20% default
    odd = stand(trade(leg(1, 100, "C", "2027-02-19", 6, 7)), 105.0, NOW)
    assert odd["kind"] == "other" and odd["state"] == "missing" and odd["pnl"] == 100


def test_demo_marks_and_other_tickers_are_left_out():
    t = trade(leg(-1, 90, "P", "2027-02-19", 2, 1))
    assert TS.by_ticker({"trades": [t], "demo": True}, {"XYZ": at_close(100.0)}, NOW) == {}
    assert TS.by_ticker({"trades": [t]}, {"ABC": at_close(100.0)}, NOW) == {}
    assert len(TS.by_ticker({"trades": [t]}, {"XYZ": at_close(100.0)}, NOW)["XYZ"]) == 1


def test_held_plans_carry_trades_without_changing_the_status():
    pos = {"status": "ok", "agg": {"XYZ": {"structures": ["cash-secured put"], "bias": "Short put exposure"}}, "rows": []}
    t = trade(leg(-1, 90, "P", "2027-02-19", 2, 1))
    out = exits.held_plans(pos, None, None, None, now=NOW, inputs={"trades": [t], "as_of": NOW.isoformat()})
    plain = exits.held_plans(pos, None, None, None, now=NOW)
    assert out["rows"][0]["status"] == plain["rows"][0]["status"] and out["counts"]["rules"] == 1 and out["trades_why"] is None
    assert plain["rows"][0]["trades"] == [] and plain["trades_why"]


# ------------------------------------------------------------------ 23 Dec 2026, third review, brief 6 and Gemini 2
PUT = lambda mid=1.0, opened=2.0, **kw: trade(leg(-1, 90, "P", "2027-02-19", opened, mid), **kw)  # noqa: E731


def test_a_rule_about_closes_never_fires_on_the_price_now():
    r = checks(stand(PUT(spot=85.0), None))["strike"]
    assert r["state"] == "soon" and "Trading at 85" in r["text"] and "isn't known" in r["text"]
    night = datetime(2026, 12, 18, 20, 0, tzinfo=clock.ET)
    r = checks(stand(PUT(spot=85.0), None, night, night))["strike"]
    assert r["state"] == "missing" and "No daily close" in r["text"]
    r = checks(stand(PUT(spot=85.0), 95.0))["strike"]                       # an intraday dip: a warning with the last close beside it
    assert r["state"] == "soon" and "Last close 95 on 17 Dec" in r["text"]
    r = checks(stand(PUT(spot=95.0), 88.5))["strike"]
    assert r["state"] == "fired" and "Closed at 88.5 on 17 Dec" in r["text"]


def test_an_old_or_early_close_is_not_the_close():
    r = checks(stand(PUT(), at_close(85.0, "2026-12-15")))["strike"]
    assert r["state"] == "missing" and "from 15 Dec, 2 sessions old" in r["text"]
    r = checks(stand(PUT(), at_close(85.0, kind="early")))["strike"]
    assert r["state"] == "soon" and "saved before the close" in r["text"]
    r = checks(stand(PUT(), at_close(95.0, kind="undated")))["strike"]
    assert r["state"] == "missing" and "No 17 Dec close yet" in r["text"]


def test_todays_forming_bar_is_not_a_finished_close():
    import pandas as pd

    from trading_hub.stocks import data as D
    df = pd.DataFrame({"Close": [95.0, 85.0]}, index=pd.to_datetime(["2026-12-17", "2026-12-18"]))
    df.attrs.update(before_close=False, dated=True)
    assert exits.last_close(df, NOW) == at_close(95.0) and D.close_kind(df, NOW) == "forming"
    assert exits.last_close(df, datetime(2026, 12, 18, 20, 0, tzinfo=clock.ET)) == at_close(85.0, "2026-12-18")


def test_profit_rules_wait_for_option_prices_that_are_not_old():
    from datetime import timedelta
    for as_of, why in ((NOW - timedelta(minutes=150), "150 minutes old"), (None, "has no time on it")):
        r = stand(PUT(), 95.0, as_of=as_of)
        assert checks(r)["profit"]["state"] == "missing" and why in checks(r)["profit"]["text"] and why in r["old"]
        assert checks(r)["time"]["state"] == "ok" and r["pnl"] == 100        # the figure stays, with its age beside it
    d = trade(leg(1, 80, "C", "2027-12-17", 24, 36), leg(-1, 105, "C", "2027-01-29", 3, 0.1), spot=110.0)
    c = checks(stand(d, 100.0, as_of=NOW - timedelta(hours=3)))
    assert c["roll"]["state"] == c["campaign"]["state"] == "missing"
    night = datetime(2026, 12, 18, 21, 0, tzinfo=clock.ET)
    assert stand(PUT(), 95.0, night, datetime(2026, 12, 18, 15, 55, tzinfo=clock.ET))["old"] is None      # the closing prices
    assert "before the last close" in stand(PUT(), 95.0, night, NOW)["old"]


def test_prices_tws_has_frozen_are_old_while_the_market_trades():
    t = PUT()
    t["legs"][0]["mark"]["quote"] = "frozen"
    r = stand(t, 95.0)
    assert "frozen" in r["old"] and checks(r)["profit"]["state"] == "missing"
    night = datetime(2026, 12, 18, 21, 0, tzinfo=clock.ET)
    assert stand(t, 95.0, night, night)["old"] is None                        # after the close that is what a price is


def test_a_profit_rule_counts_what_past_rolls_lost():
    r = checks(stand(PUT(one_pnl=-300), 95.0))["profit"]                     # credit 2, mid 1: +100 on the open leg
    assert r["state"] == "soon" and "not on the trade" in r["text"] and "past rolls −$300, whole trade −$200" in r["text"]
    assert checks(stand(PUT(one_pnl=-3), 95.0))["profit"]["state"] == "fired"    # commissions are not a past roll
    assert checks(stand(PUT(0.2, one_pnl=-60), 95.0))["profit"]["state"] == "fired"      # 180 - 60 is still over half
    r = checks(stand(PUT(1.5, one_pnl=400), 95.0))["profit"]
    assert r["state"] == "ok" and "current legs only" in r["text"]            # an old win doesn't close the put that is open now
    r = checks(stand(PUT(one_pnl=None, realized_missing=True), 95.0))["profit"]
    assert r["state"] == "soon" and "isn't in the ONE report" in r["text"]
    s = checks(stand(trade(leg(2, 100, "C", "2027-02-19", 6, 9), leg(-2, 110, "C", "2027-02-19", 2, 2), one_pnl=-900), 105.0))["profit"]
    assert s["state"] == "soon" and "whole trade −$300" in s["text"]


def test_a_breakeven_that_does_not_exist_says_what_there_is():
    r = stand(PUT(one_pnl=-3000), 95.0)
    assert r["breakeven"] == [] and r["breakeven_none"]["short"] == "none" and "the best is −$2,800" in r["breakeven_none"]["text"]
    r = stand(PUT(one_pnl=12000), 95.0)
    assert r["breakeven_none"]["short"] == "any price"
    far = stand(trade(leg(2, 100, "C", "2027-02-19", 12, 10), leg(-1, 110, "C", "2027-02-19", 4, 3), one_pnl=-30000), 104.0)
    assert far["breakeven_none"]["short"] == "above 275"
    assert stand(PUT(), 95.0)["breakeven_none"] is None


def test_a_wing_that_is_flat_at_zero_is_one_breakeven_not_hundreds():
    legs = (leg(-1, 100, "P", "2027-02-19", 3, 2), leg(1, 90, "P", "2027-02-19", 1, 0.5))
    assert stand(trade(*legs, one_pnl=-200), 105.0)["breakeven"] == [pytest.approx(100, abs=0.02)]
    assert stand(trade(*legs, one_pnl=800), 105.0)["breakeven"] == [pytest.approx(90, abs=0.02)]
    assert stand(trade(*legs), 105.0)["breakeven"] == [pytest.approx(98, abs=0.02)]


def test_a_shape_that_changed_since_entry_is_not_called_unknown():
    odd = [leg(1, 100, "C", "2027-02-19", 6, 7)]
    assert "changed since entry" in checks(stand(trade(*odd, closed_legs=2), 105.0))["shape"]["text"]
    assert "no exit rule" in checks(stand(trade(*odd), 105.0))["shape"]["text"]
