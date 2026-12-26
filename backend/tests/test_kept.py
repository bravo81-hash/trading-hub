"""How well he closes (I10): the most a trade could have made, the share he kept, and what holding on would have made."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import calendar, clock
from trading_hub.story import kept
from trading_hub.story.events import Contract, Fill

client = TestClient(app, base_url="http://localhost:8800")
NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)
OCT, NOV, JAN = "2026-10-16", "2026-11-20", "2027-01-15"
P100, P90 = Contract("XYZ", OCT, 100.0, "P"), Contract("XYZ", OCT, 90.0, "P")


def at(m, d, h=11):
    return datetime(2026, m, d, h, tzinfo=clock.ET)


def closed(*fills, pnl=None, price=104.0, vol=.3, key="t", is_open=False):
    days = calendar.trading_days(at(9, 1).date(), NOW.date())
    head = {"key": key, "name": key, "ticker": "XYZ", "account": "MGN", "strategy": "Other", "from": None, "to": fills[-1].at.date().isoformat() if fills else None, "expiries": []}
    return NS(key=key, fills=list(fills), one_pnl=pnl, is_open=is_open, closes={d.isoformat(): price for d in days}, vols=NS(at=lambda c, when: vol), head=lambda: head, why=lambda: {"pnl": pnl})


SPREAD = (Fill(at(9, 16), P100, -1, 3.0), Fill(at(9, 16), P90, 1, 1.0))


def test_a_sold_spread_can_make_its_credit_and_kept_is_the_share_of_it():
    m = kept.measure(closed(*SPREAD, Fill(at(10, 1), P100, 1, 1.4), Fill(at(10, 1), P90, -1, .4), pnl=100.0), NOW)
    assert m["max"] == pytest.approx(200) and not m["approx"] and m["kept"] == pytest.approx(.5)
    assert (m["life"], m["days"], m["expired"]) == (30, 15, False) and m["used"] == pytest.approx(.5, abs=.01)
    assert m["stay"] == pytest.approx(200) and not m["stay_approx"]                          # it ended over 100: the whole credit


def test_holding_on_is_settled_at_the_price_of_the_expiry_day():
    t = closed(*SPREAD, Fill(at(10, 1), P100, 1, 1.4), Fill(at(10, 1), P90, -1, .4), pnl=100.0, price=93.0)
    assert kept.measure(t, NOW)["stay"] == pytest.approx(200 - 700)
    t.closes.pop(OCT)
    m = kept.measure(t, NOW)
    assert m["stay"] is None and "expiry day" in m["stay_why"] and m["kept"] == pytest.approx(.5)


def test_commissions_and_an_adjustment_move_the_most_it_could_make():
    fills = (*SPREAD, Fill(at(9, 23), P100, -1, 4.0, 1.0), Fill(at(9, 23), P90, 1, 1.5, 1.0), Fill(at(10, 1), P100, 2, 1.4), Fill(at(10, 1), P90, -2, .4))
    assert kept.measure(closed(*fills, pnl=250.0), NOW)["max"] == pytest.approx(200 + 250 - 2)


def test_a_trade_held_to_its_end_has_no_other_ending():
    m = kept.measure(closed(*SPREAD, pnl=200.0), NOW)
    assert m["expired"] and m["used"] == 1 and m["kept"] == pytest.approx(1) and m["stay"] is None


def test_a_calendar_is_approximate_and_has_no_holding_figure():
    far = Contract("XYZ", NOV, 100.0, "P")
    t = closed(Fill(at(9, 16), P100, -1, 3.0), Fill(at(9, 16), far, 1, 4.5), Fill(at(10, 7), P100, 1, 1.0), Fill(at(10, 7), far, -1, 3.0), pnl=50.0)
    m = kept.measure(t, NOW)
    assert m["approx"] and 100 < m["max"] < 400 and m["kept"] == pytest.approx(50 / m["max"]) and m["stay"] is None and "two expiries" in m["stay_why"]
    t.vols = NS(at=lambda c, when: None)
    assert kept.measure(t, NOW)["max"] is None and "volatility" in kept.measure(t, NOW)["why"]


def test_a_trade_part_of_which_expired_on_the_way_has_no_share():
    """What came after the first expiry isn't in the sums, so a share of the most it could have made would be invented."""
    far = Contract("XYZ", NOV, 100.0, "P")
    m = kept.measure(closed(Fill(at(9, 16), P100, -1, 3.0), Fill(at(9, 16), far, 1, 4.5), Fill(at(11, 4), far, -1, 3.0), pnl=150.0), NOW)
    assert m["max"] is m["kept"] is m["used"] is m["stay"] is None and m["why"] == m["stay_why"] == "part of it expired on the way" and m["days"] == 49


def test_no_figure_where_there_is_none_to_give():
    call = Contract("XYZ", OCT, 100.0, "C")
    m = kept.measure(closed(Fill(at(9, 16), call, 1, 3.0), Fill(at(10, 1), call, -1, 5.0), pnl=200.0), NOW)
    assert m["max"] is None and m["kept"] is None and "without limit" in m["why"] and m["stay"] == pytest.approx(100)
    late = Contract("XYZ", JAN, 100.0, "P")
    m = kept.measure(closed(Fill(at(9, 16), late, -1, 3.0), Fill(at(10, 1), late, 1, 2.0), pnl=100.0), NOW)
    assert m["kept"] == pytest.approx(1 / 3) and m["stay"] is None and "hasn't come" in m["stay_why"]


def test_open_trades_stay_out_and_an_odd_one_never_hides_the_rest():
    good = closed(*SPREAD, Fill(at(10, 1), P100, 1, 1.4), Fill(at(10, 1), P90, -1, .4), pnl=100.0, key="good")
    odd = closed(*SPREAD, Fill(at(10, 2), P100, 1, 1.4), Fill(at(10, 2), P90, -1, .4), pnl=5.0, key="odd")
    odd.closes = None
    got = kept.rows([good, odd, closed(*SPREAD, is_open=True, key="open")], NOW)
    assert [r["key"] for r in got] == ["odd", "good"] and got[0]["max"] is None and got[0]["why"] and got[1]["kept"] == pytest.approx(.5)


def test_the_route_gives_the_demo_trades():
    r = client.get("/api/story/closing?demo=true").json()
    assert r["status"] == "ok" and len(r["trades"]) > 5
    for t in r["trades"]:
        assert (t["kept"] is None) == (t["max"] is None) or t["pnl"] is None
        assert t["max"] is not None or t["why"]
        assert t["kept"] is None or t["kept"] <= 1.0001 or t["approx"]
