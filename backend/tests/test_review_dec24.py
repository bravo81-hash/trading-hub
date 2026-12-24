"""24 Dec 2026: the Gemini and Meta Muse reviews of PRs 144 to 156. One test per point that held up."""
from datetime import datetime

import pytest

from test_exits import FLY, PUT, bag, read, single
from test_stage import FLAT, NOW, ON, con, fixed_clock  # noqa: F401  the fixtures
from test_stage_roll import FAR, LONG, NEAR, L, body, held
from trading_hub import ticket_prices, tickets
from trading_hub.core import clock
from trading_hub.risk import exits, feed

OPEN, SHUT = datetime(2026, 12, 3, 15, 0, tzinfo=clock.ET), datetime(2026, 12, 3, 19, 0, tzinfo=clock.ET)


# ---------------------------------------------------------------- F1 old quotes
@pytest.mark.parametrize("at,mdt,weak", [(OPEN, 1, None), (OPEN, 2, "frozen"), (OPEN, 3, "delayed"), (SHUT, 2, None), (SHUT, 4, "delayed and frozen")])
def test_a_late_tws_quote_is_named_and_never_reads_as_live(monkeypatch, at, mdt, weak):
    monkeypatch.setattr(clock, "now_et", lambda now=None: now or at)
    k = ("XYZ", "20270115", "P", 95.0)
    for row in ({"mdt": mdt}, {"source": f"ib_mdt{mdt}"}):
        got = ticket_prices._found("tws", at.isoformat(), "TWS chain", [k], {k: {"bid": 1.0, "ask": 1.1, "mid": 1.05, **row}})
        assert got["weak"] == ([] if weak is None else [f"95P 2027-01-15: {weak} quote"])
        assert ("last quotes before the close" in got["text"]) == (at is SHUT and mdt == 2)


def test_the_modelers_and_the_roll_pages_quotes_keep_how_late_they_were(monkeypatch):
    monkeypatch.setattr(clock, "now_et", lambda now=None: now or OPEN)
    q = {"bid": 1.0, "ask": 1.1, "mid": 1.05, "live": False, "mdt": 3, "cls": "XYZ", "ts": OPEN.isoformat()}
    st = type("S", (), {"extras": {"stocks": {"models": {"XYZ": {"source": "tws", "quotes": {("2027-01-15", 95.0, "P"): q}}}}}})()
    got = ticket_prices.look_up(st, {"source": "stocks", "symbol": "XYZ", "combos": [{"legs": [{"qty": -1, "right": "P", "strike": 95, "expiry": "2027-01-15"}]}]})
    assert got["source"] == "tws" and got["weak"] == ["95P 2027-01-15: delayed quote"]


# ---------------------------------------------------------------- F2 exit orders
def day_trade(expiry, tid="d", qty=1.0):
    return {"id": tid, "name": tid, "account": "MGN", "underlying": "SPX", "legs": [{"qty": qty, "strike": 6500.0, "right": "P", "expiry": expiry, "root": "SPXW", "open_price": 5.0}]}


def order(expiry, units=1, root="SPXW", **kw):
    return {"account": "MGN", "symbol": "SPX", "side": "SELL", "type": "LMT", "price": 9.0, "trigger": None, "units": units, "tif": "GTC", "until": None, "working": True, "when": [],
            "legs": [{"qty": -1, "root": root, "expiry": expiry, "strike": 6500.0, "right": "P"}], **kw}


def test_tomorrows_order_is_no_cover_for_todays_trade():
    by, loose = exits.match([order("20261209")], [day_trade("2026-12-08")])
    assert not by and len(loose) == 1
    by, _ = exits.match([order("20261208")], [day_trade("2026-12-08")])
    assert exits.cover(by["d"]) == "target"


def test_a_monthly_is_matched_under_every_date_it_goes_by():
    t = {**day_trade("2027-01-16"), "legs": [{**day_trade("2027-01-16")["legs"][0], "root": "SPX"}]}
    for e in ("20270114", "20270115", "20270116"):
        assert exits.match([order(e, root="SPX")], [t])[0]["d"][0]["full"]


def test_selling_more_than_he_holds_is_not_a_full_exit():
    o, = exits.match([order("20261208", units=2)], [day_trade("2026-12-08")])[0]["d"]
    assert o["opens"] and not o["full"] and o["usd"] is None and exits.cover([o]) == "part"


def test_one_order_covers_two_trades_only_when_it_is_large_enough():
    two = [day_trade("2026-12-08", "a"), day_trade("2026-12-08", "b")]
    by, _ = exits.match([order("20261208")], two)
    assert [exits.cover(by[i]) for i in "ab"] == ["target", "none"] and by["a"][0]["also"] == ["b"]
    by, _ = exits.match([order("20261208", units=2)], two)
    assert [exits.cover(by[i]) for i in "ab"] == ["target", "target"] and [by[i][0]["units"] for i in "ab"] == [1, 1] and by["a"][0]["usd"] == by["b"][0]["usd"]
    by, _ = exits.match([order("20261208"), order("20261208", price=8.0)], two)
    assert [exits.cover(by[i]) for i in "ab"] == ["target", "target"]


def test_a_one_leg_never_takes_the_neighbouring_expirys_price():
    leg = {"tradingClass": "SPXW", "right": "P", "strike": 6500, "expiry": "20261209"}
    mark = {"account": "MGN", "tradingClass": "SPXW", "right": "P", "strike": 6500.0, "expiry": "20261208"}
    assert feed._match(leg, "MGN", [mark]) is None
    assert feed._match({**leg, "expiry": "20261208"}, "MGN", [mark]) is mark
    am = {**mark, "tradingClass": "SPX", "expiry": "20270114"}
    assert feed._match({**leg, "tradingClass": "SPX", "expiry": "20270116", "expiry_listed": "20270115"}, "MGN", [am]) is am


# ---------------------------------------------------------------- F4 uncovered calls
def sell(qty=-1, lots=1, account="MGN", expiry=NEAR):
    return {**body(L(qty, 110, expiry), lots=lots, limit=-1.0), "rolling": False, "account": account, "name": "Sell one more call"}


ZEBRA = held(L(2, 90, NEAR), L(-1, 100, NEAR))


def test_one_more_call_is_covered_and_fifty_are_not(con):  # noqa: F811
    assert tickets.create(con, ON, sell(), NOW, ZEBRA)["status"] == "new"
    with pytest.raises(tickets.TicketError, match="49 short calls with no long call"):
        tickets.create(con, ON, sell(lots=50), NOW, ZEBRA)


def test_two_tickets_cannot_lean_on_the_same_long_call(con):  # noqa: F811
    t = tickets.create(con, ON, sell(), NOW, ZEBRA)
    tickets.confirm(con, ON, t["id"], "XYZ", True, NOW, ZEBRA)
    with pytest.raises(tickets.TicketError, match="1 short call with no long call"):
        tickets.create(con, ON, {**sell(), "name": "again", "combos": [{"name": "x", "legs": [L(-1, 115)], "limit": -0.5}]}, NOW, ZEBRA)


def test_shares_cover_a_call_and_a_plain_naked_one_is_a_warning_in_mgn_only():
    combos = sell()["combos"]
    shares = {**FLAT, "legs": [{"account": "MGN", "secType": "STK", "underlying": "XYZ", "tradingClass": "XYZ", "qty": 100.0, "right": None, "strike": None, "expiry": None}]}
    assert tickets.bare_calls(ON, "MGN", "XYZ", combos, 1, shares) is None
    assert tickets.bare_calls(ON, "MGN", "XYZ", combos, 2, shares)[0] == "stop"
    assert tickets.bare_calls(ON, "MGN", "XYZ", combos, 1, FLAT)[0] == "warn"
    assert tickets.bare_calls(ON, "SMSF", "XYZ", combos, 1, {**FLAT, "accounts": ["SMSF"]})[0] == "stop"
    assert tickets.bare_calls(ON, "MGN", "XYZ", combos, 1, None)[0] == "missing"
    assert tickets.bare_calls(ON, "MGN", "XYZ", [{"legs": [L(1, 90, LONG), L(-1, 110, FAR)]}], 5, None) is None


# ---------------------------------------------------------------- F5 rolls and the caps
def P(qty, k, e=NEAR):  # noqa: N802
    return L(qty, k, e, "P")


@pytest.mark.parametrize("new,old,cost,adds", [
    ([P(-1, 100, FAR), P(1, 80, FAR)], [P(-1, 100), P(1, 95)], 0.0, 1500),          # five wide to twenty wide
    ([P(-1, 100, FAR), P(1, 95, FAR)], [P(-1, 100), P(1, 95)], -60.0, 0),           # same width, for a credit
    ([P(-1, 100, FAR), P(1, 95, FAR)], [P(-1, 100), P(1, 95)], 200.0, 200),         # the same, paid for
    ([P(-1, 120, FAR)], [P(-1, 100)], 0.0, 2000),                                   # a short put twenty higher
    ([L(-1, 105, FAR)], [L(-1, 102)], -150.0, 0),                                   # a diagonal's call, up and out for a credit
    ([L(-1, 95, FAR)], [L(-1, 102)], 0.0, 700),                                     # and down: seven more to give away
])
def test_a_roll_counts_what_it_adds(new, old, cost, adds):
    assert tickets.roll_adds(new, old, cost) == pytest.approx(adds)
