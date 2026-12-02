"""C3 live inputs: ONE's trades priced with the risk cycle's IBKR marks (risk/feed.py)."""
import asyncio

import pytest
from test_risk import NOW, SETTINGS, book, no_waits  # noqa: F401  (fixture)

from trading_hub.risk import feed, inputs, service
from trading_hub.risk.model import prep

ONE_MAP = {"Margin": "MGN", "Super": "SMSF"}


def one_leg(qty, strike, right, tc="SPXW", expiry="20260821", price=30.0):
    return {"tradingClass": tc, "underlying": "SPX", "expiry": expiry, "expiry_listed": expiry, "right": right,
            "strike": strike, "qty": qty, "open_price": price}


def one_trades():
    return [{"account": "Margin", "trade_id": "41", "trade_name": "SPX put", "underlying": "SPX",
             "legs": [one_leg(-2, 6400.0, "P"), one_leg(2, 6300.0, "P", price=10.0)]},
            {"account": "Unknown group", "trade_id": "9", "trade_name": "x", "underlying": "SPX", "legs": []}]


ROWS = [{"account": "Margin", "trade_id": "41", "margin": 18000.0, "open_date": "03/08/2026"}]


def cycle():
    return asyncio.run(service.run_cycle(book(), SETTINGS, None, now=NOW))


def test_cycle_keeps_marks_private_and_aliased():
    res = cycle()
    assert "U1111111" not in repr(res["_feed"])
    assert "_feed" not in service.public(res)
    m = next(r for r in res["_feed"]["marks"] if r["tradingClass"] == "SPXW")
    assert m["account"] == "MGN" and m["mid"] == 25.0 and m["iv"] == 0.3 and m["spot"] == 6380.0
    tsla = next(r for r in res["_feed"]["marks"] if r["underlying"] == "TSLA")
    assert tsla["mid"] == pytest.approx(12.0) and tsla["iv"] is None  # no model quote: position value / (qty x 100)


def test_one_trades_get_ibkr_marks_and_unmatched_legs_stay_unpriced():
    raw = cycle()["_feed"]
    data = feed.build(one_trades(), ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW)
    assert data["unmapped_one_accounts"] == ["Unknown group"] and data["unmatched_legs"] == 1
    t = data["trades"][0]
    assert t["id"] == "MGN:41" and t["account"] == "MGN" and t["spot"] == 6380.0 and t["margin"] == 18000.0
    assert t["opened"].startswith("2026-08-03T09:30:00-04:00")
    assert t["legs"][0]["mark"] == {"mid": 25.0, "iv": 0.3} and t["legs"][1]["mark"] is None
    assert data["margins"]["MGN"]["nav"] == 500000.0
    v = inputs.validate(data)
    p = prep(v["trades"][0], NOW)
    assert p["priced"] and not p["marked"] and p["basis"] == "partial"


def test_saturday_osi_expiry_matches_the_friday_contract():
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    tr[0]["legs"] = [{**one_leg(-2, 6400.0, "P"), "expiry": "20260822", "expiry_listed": None}]
    t = feed.build(tr, ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW)["trades"][0]
    assert t["legs"][0]["mark"]["mid"] == 25.0


def test_no_one_report_feeds_nothing(monkeypatch):
    monkeypatch.setattr(feed, "read_one", lambda *a: None)
    st = type("S", (), {"settings": SETTINGS, "extras": {}})()
    assert feed.feed(st, cycle(), NOW) is None and "risk_inputs" not in st.extras


def test_trade_with_closed_legs_is_unpriced_not_counted_from_zero():
    from trading_hub.risk import limits
    raw = cycle()["_feed"]
    closed = [{**one_leg(1, 6500.0, "P"), "account": "Margin", "trade_id": "41", "is_open": False}]
    t = feed.build(one_trades(), ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW, closed)["trades"][0]
    assert t["realized_missing"] and t["one_pnl"] is None and t["closed_legs"] == 1
    v = inputs.validate({"trades": [t]})["trades"][0]
    assert prep(v, NOW)["priced"] is False and limits.id_worst(v) is None
    fresh = feed.build(one_trades(), ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW)["trades"][0]
    assert fresh["one_pnl"] == 0.0 and not fresh["realized_missing"]
