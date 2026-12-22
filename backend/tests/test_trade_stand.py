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


def checks(r):
    return {c["id"]: c for c in r["checks"]}


def test_zebra_counts_past_rolls_in_the_breakeven():
    r = TS.stand(trade(leg(2, 100, "C", "2027-02-19", 12, 10), leg(-1, 110, "C", "2027-02-19", 4, 3), spot=104, one_pnl=-500), 104.0, NOW)
    assert r["kind"] == "zebra" and r["dte"] == 63 and r["realised"] == -500
    assert r["pnl"] == pytest.approx(-500 + 2 * 100 * -2 + 100)
    assert r["breakeven_open"] == [pytest.approx(110)]          # 2 x 10 = the 20.00 debit
    assert r["breakeven"] == [pytest.approx(115)]               # 5.00 a share lost before: one share's delta above the short strike
    assert r["state"] == "ok"


def test_zebra_time_and_long_strike_rules_fire():
    soon = TS.stand(trade(leg(2, 100, "C", "2027-01-15", 12, 10), leg(-1, 110, "C", "2027-01-15", 4, 3)), 104.0, NOW)
    assert checks(soon)["time"]["state"] == "soon"              # 28 days
    late = TS.stand(trade(leg(2, 100, "C", "2027-01-08", 12, 10), leg(-1, 110, "C", "2027-01-08", 4, 3)), 99.0, NOW)
    assert checks(late)["time"]["state"] == "fired" and checks(late)["strike"]["state"] == "ok"
    low = TS.stand(trade(leg(2, 100, "C", "2027-02-19", 12, 10), leg(-1, 110, "C", "2027-02-19", 4, 3)), 99.0, NOW)
    assert checks(low)["strike"]["state"] == low["state"] == "fired"


def test_call_spread_takes_half_of_the_maximum():
    def at(lo, sh):
        return checks(TS.stand(trade(leg(2, 100, "C", "2027-02-19", 6, lo), leg(-2, 110, "C", "2027-02-19", 2, sh)), 105.0, NOW))["profit"]
    assert at(9, 2)["state"] == "fired" and "50%" in at(9, 2)["text"]      # +3.00 of a possible 6.00
    assert at(8.8, 2)["state"] == "ok"


def test_short_put_rules_and_the_roll_that_lost():
    r = TS.stand(trade(leg(-1, 165, "P", "2027-06-17", 41, 33), spot=140, one_pnl=-2700), 140.0, NOW)
    c = checks(r)
    assert c["strike"]["state"] == "fired" and c["profit"]["state"] == "ok" and c["time"]["state"] == "ok"
    assert r["pnl"] == pytest.approx(-2700 + 800) and r["breakeven"] == [pytest.approx(151)] and r["breakeven_open"] == [pytest.approx(124)]
    won = checks(TS.stand(trade(leg(-1, 90, "P", "2027-02-19", 2, 1)), 100.0, NOW))
    assert won["profit"]["state"] == "fired" and won["strike"]["state"] == "ok"
    lost = checks(TS.stand(trade(leg(-1, 90, "P", "2027-02-19", 2, 5)), 92.0, NOW))
    assert "2.5x its credit" in lost["profit"]["text"]


def test_diagonal_roll_and_campaign_rules():
    def at(short_mid, exp="2027-01-29", long_mid=25.0, spot=100.0, **kw):
        return TS.stand(trade(leg(1, 80, "C", "2027-12-17", 24, long_mid), leg(-1, 105, "C", exp, 3, short_mid), spot=spot, **kw), 100.0, NOW)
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
    model = TS.stand(trade(leg(1, 100, "C", "2027-02-19", 6, 9, src="IB model"), leg(-1, 110, "C", "2027-02-19", 2, 2)), 105.0, NOW)
    assert model["pnl"] is None and "two-sided" in model["why"] and checks(model)["profit"]["state"] == "missing"
    rolled = TS.stand(trade(z[0], {**z[1], "mark": None}), 104.0, NOW)
    assert rolled["pnl"] is None and rolled["breakeven"] is None and rolled["state"] == "missing" and "last roll" in rolled["why"]
    closed = TS.stand(trade(*z, one_pnl=None, realized_missing=True), 104.0, NOW)
    assert closed["pnl"] is None and closed["breakeven"] is None and closed["realised"] is None
    no_iv = TS.stand(trade(leg(1, 80, "C", "2027-12-17", 24, 25, iv=None), leg(-1, 105, "C", "2027-01-29", 3, 2)), 100.0, NOW)
    assert no_iv["breakeven"] is None                            # never priced on the 20% default
    odd = TS.stand(trade(leg(1, 100, "C", "2027-02-19", 6, 7)), 105.0, NOW)
    assert odd["kind"] == "other" and odd["state"] == "missing" and odd["pnl"] == 100


def test_demo_marks_and_other_tickers_are_left_out():
    t = trade(leg(-1, 90, "P", "2027-02-19", 2, 1))
    assert TS.by_ticker({"trades": [t], "demo": True}, {"XYZ": 100.0}, NOW) == {}
    assert TS.by_ticker({"trades": [t]}, {"ABC": 100.0}, NOW) == {}
    assert len(TS.by_ticker({"trades": [t]}, {"XYZ": 100.0}, NOW)["XYZ"]) == 1


def test_held_plans_carry_trades_without_changing_the_status():
    pos = {"status": "ok", "agg": {"XYZ": {"structures": ["cash-secured put"], "bias": "Short put exposure"}}, "rows": []}
    t = trade(leg(-1, 90, "P", "2027-02-19", 2, 1))
    out = exits.held_plans(pos, None, None, None, now=NOW, inputs={"trades": [t], "as_of": NOW.isoformat()})
    plain = exits.held_plans(pos, None, None, None, now=NOW)
    assert out["rows"][0]["status"] == plain["rows"][0]["status"] and out["counts"]["rules"] == 1 and out["trades_why"] is None
    assert plain["rows"][0]["trades"] == [] and plain["trades_why"]
