"""C3 live inputs: ONE's trades priced with the risk cycle's IBKR marks (risk/feed.py)."""
import math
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


def test_the_held_shares_are_every_accounts_and_never_an_option():
    """BUG-125: the loop over the accounts reused the name, so the last account's options went out as shares of the index."""
    from types import SimpleNamespace as NS
    ib = book()                                               # the last account holds an option; the shares sit in the first
    ib._pos.append(NS(account="U1111111", position=100.0, avgCost=0.0, contract=NS(conId=7, symbol="SPY", secType="STK", currency="USD", multiplier="", exchange="", tradingClass="SPY")))
    got = asyncio.run(service.run_cycle(ib, SETTINGS, None, now=NOW))["_feed"]["held"]
    assert [(r["symbol"], r["kind"], r["qty"], r["account"]) for r in got] == [("SPY", "STK", 100.0, "MGN")]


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
    assert t["legs"][0]["mark"] == {"mid": 25.0, "iv": 0.3, "quote": "live", "src": "IB model"} and t["legs"][1]["mark"] is None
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


def test_strategy_from_one_name_and_unclassified_count():
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    data = feed.build(tr, ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW)
    assert data["trades"][0]["strategy"] is None and data["unclassified_trades"] == 1
    tr[0]["trade_name"] = "MGN.SPX.A14-PBWB.0731 - 2 LOTS"
    data = feed.build(tr, ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW)
    assert data["trades"][0]["strategy"] == "A14" and data["unclassified_trades"] == 0
    assert feed._strategy("Margin", "SPX F49 tent") == "F49" and feed._strategy("TE.SPX", "x") == "TimeEdge"


def test_usd_rate_from_ibkr_never_assumed_parity():
    from types import SimpleNamespace as NS
    vals = [NS(tag="ExchangeRate", currency="USD", value="1.52", account="U1", modelCode=""),
            NS(tag="$LEDGER-ExchangeRate", currency="USD", value="1.51", account="U2", modelCode=""),
            NS(tag="$LEDGER-ExchangeRate", currency="AUD", value="1.00", account="U2", modelCode=""),
            NS(tag="ExchangeRate", currency="USD", value="1.6", account="U1", modelCode="M1"),
            NS(tag="ExchangeRate", currency="EUR", value="0.9", account="U1", modelCode="")]
    assert feed.usd_rates(vals) == {"U1": 1.52, "U2": 1.51}  # TWS live sends "$LEDGER-ExchangeRate"
    bal = {"MGN": {"NetLiquidation": 1e5, "currency": "USD"}, "SMSF": {"NetLiquidation": 2e5, "currency": "AUD"},
           "X": {"NetLiquidation": 3e5, "currency": "AUD"}}
    m = feed.build([], [], [], ONE_MAP, bal, NOW, usd_rates={"SMSF": 1.52})["margins"]
    assert m["MGN"]["rate"] == 1.0 and m["SMSF"]["rate"] == 1.52 and m["X"]["rate"] is None


def test_what_if_leaves_nav_pct_missing_without_a_rate():
    from trading_hub.risk import graph
    raw = cycle()["_feed"]
    tr = feed.build(one_trades()[:1], ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW)["trades"]
    v = inputs.validate({"trades": tr})["trades"]
    out = graph.what_if(v, NOW, 18.0, 6380.0, margins={"MGN": {"nav": 1e5, "excess": 5e4, "currency": "AUD", "rate": None}})
    row = out["accounts"][0]
    assert row["rate_missing"] and row["nav_pct"] is None and row["excess_after"] is None
    out = graph.what_if(v, NOW, 18.0, 6380.0, margins={"MGN": {"nav": 1e5, "excess": 5e4, "currency": "USD"}})
    assert out["accounts"][0]["nav_pct"] is not None


def test_unpriced_gap_book_is_missing_not_zero():
    from trading_hub.risk import gap
    t = inputs.validate({"trades": [{**feed.build(one_trades()[:1], ROWS, [], ONE_MAP, {}, NOW)["trades"][0]}]})["trades"]
    out = gap.gap_grid(t, NOW)
    assert out["status"] == "missing" and out["unpriced"] == 1


def test_prior_close_and_delayed_marks_are_a_snapshot_not_live():
    assert feed._quote({"greeks_source": "prior_close_estimate"}) == "prior close"
    assert feed._quote({"greeks_source": "ib", "market_data_type": 3}) == "delayed"
    assert feed._quote({"greeks_source": "ib", "market_data_type": 1}) == "live"
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    tr[0]["legs"] = tr[0]["legs"][:1]
    data = feed.build(tr, ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW)
    data["trades"][0]["legs"][0]["mark"]["quote"] = "prior close"
    p = prep(inputs.validate(data)["trades"][0], NOW)
    assert p["marked"] and p["basis"] == "snapshot" and p["quotes"] == ["prior close"]


def test_f49_hold_says_the_close_was_not_checked():
    from trading_hub.risk import plans
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    tr[0]["trade_name"] = "F49 Aug"
    t = prep(inputs.validate(feed.build(tr, ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW))["trades"][0], NOW)
    assert t["strategy"] == "F49"
    assert plans.plan_of(t, NOW)["close_unchecked"] is True
    t["index_close"] = {"price": 6500.0, "date": "2026-08-20", "source": "daily close"}
    assert plans.plan_of(t, NOW)["close_unchecked"] is False


def test_a_report_behind_ibkr_says_so_instead_of_blaming_volatility():
    """BUG-71: legs closed at IBKR but still open in the ONE report read "no live volatility"; contracts opened since were left out unsaid."""
    from trading_hub.risk import gap, limits
    from trading_hub.session import check as C
    raw = cycle()["_feed"]
    look = lambda marks: feed.build(one_trades()[:1], ROWS, marks, ONE_MAP, raw["balances"], NOW)  # noqa: E731
    legs = one_trades()[:1][0]["legs"]
    acct = "MGN"
    mine = [{"account": acct, "tradingClass": x["tradingClass"], "underlying": "SPX", "expiry": x.get("expiry_listed") or x["expiry"], "right": x["right"],
             "strike": float(x["strike"]), "qty": float(x["qty"]), "mid": 20.0, "quote": "live", "price_src": None, "iv": 0.2, "spot": 7000.0} for x in legs]

    def judged(marks):
        data = inputs.validate(look(marks))
        a = next(a for a in limits.evaluate(data["trades"], data["margins"], gap.gap_grid(data["trades"], NOW), {"stress": 90}, 5.0, data["behind"]) if a["label"] == acct)
        return a, C.limits({"status": "ok", "accounts": [a]}, acct)
    a, c = judged(mine[1:])                                   # one leg closed at IBKR
    assert a["checked"] is False and "1 option leg IBKR no longer holds" in a["reason"] and "volatility" not in a["reason"]
    assert c["state"] == C.MISSING and "export it again" in c["sub"]
    a, c = judged([*mine, {**mine[0], "strike": 1234.0}])      # one opened since the report
    assert "option contract" in a["left_out"] and a["ibkr_gone"] == 0
    assert c["state"] != C.OK and "export it again" in c["sub"]
    a, _ = judged(mine)
    assert a["ibkr_gone"] == 0


def test_unpriced_account_keeps_a_row_and_is_unchecked():
    from trading_hub.risk import gap, limits
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    tr[0]["legs"] = tr[0]["legs"][:1]
    other = {**tr[0], "account": "Super", "trade_id": "7", "legs": [one_leg(-1, 5000.0, "P", expiry="20261218")]}
    data = inputs.validate(feed.build(tr + [other], ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW))
    g = gap.gap_grid(data["trades"], NOW)
    rows = {a["label"]: a for a in g["accounts"]}
    assert rows["SMSF"]["cells"] is None and rows["SMSF"]["unpriced"] == 1
    lim = {a["label"]: a for a in limits.evaluate(data["trades"], data["margins"], g, {})}
    assert lim["SMSF"]["checked"] is False


def test_unpriced_trades_are_listed_by_plans_not_dropped():
    from trading_hub.risk import plans
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    other = {**tr[0], "trade_id": "8", "legs": [one_leg(-1, 5000.0, "P", expiry="20261218")]}
    data = inputs.validate(feed.build(tr + [other], ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW))
    data["trades"][1]["spot"] = None
    u = plans.unpriced(data["trades"], NOW)
    assert [x["id"] for x in u] == ["MGN:8"] and u[0]["why"]


def test_recorded_smiles_and_stated_futures(tmp_path):
    from types import SimpleNamespace
    import threading
    from trading_hub.core import db
    from trading_hub.market.store import Store
    con = db.open_db(":memory:")
    st = SimpleNamespace(con=con, lock=threading.RLock())
    s = Store(con, st.lock)
    sid = s.write("INSERT INTO snaps (symbol, ts, date, spot, n_quotes, note) VALUES (?,?,?,?,?,?)", ("SPX", "t", "2026-08-20", 6400, 6, ""))
    s.write("INSERT INTO quotes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(sid, "20260918", 29, k, "P", 1, 1, 1, 0.2 + (6400 - k) / 20000, -0.3, None, None, None, None, 6400) for k in range(6000, 6600, 100)], many=True)
    sm = feed.recorded_smiles(st, {"SPX", "RUT"})
    assert list(sm) == ["SPX"] and len(sm["SPX"]["20260918"][0]) == 6
    assert feed.recorded_smiles(SimpleNamespace(con=None, lock=threading.RLock()), {"SPX"}) == {}
    assert feed.recorded_carry(st) == {"20260918": 0.0} and feed.recorded_carry(SimpleNamespace(con=None, lock=threading.RLock())) == {}
    s.write("UPDATE quotes SET fwd=6400*1.005", ())
    assert feed.recorded_carry(st)["20260918"] == pytest.approx(365 * math.log(1.005) / 29)


def test_a_reading_that_lost_most_prices_does_not_replace_the_last_one(monkeypatch):
    """BUG-169, 28 Dec 2026: TWS lost its link in the middle of a reading, and one priced trade of 29 stood in for the book, on the phone too."""
    import asyncio
    from types import SimpleNamespace as NS
    from trading_hub import state
    from trading_hub.api import risk as api
    read = lambda at, n: {"captured_at": f"2026-12-28T20:{at}:00+00:00", "_feed": {"marks": [{"spot": 1.0 if i < n else None} for i in range(30)]}}  # noqa: E731
    good = read("30", 30)
    assert "only 1 of 30" in api._thin(good, read("35", 1)) and api._thin(good, read("35", 14)) and not api._thin(good, read("35", 15))
    assert not api._thin(good, read("46", 1))                       # nothing better came for a quarter of an hour: say what there is
    assert not api._thin(None, read("35", 1)) and not api._thin({"captured_at": good["captured_at"]}, read("35", 1))
    assert not api._thin(read("30", 0), read("35", 0)) and not api._thin(good, {**read("35", 0), "_feed": {"marks": []}})      # none before, or nothing held now
    bad = {}
    st = NS(extras={"risk": good}, settings={}, con=None, lock=None, tws=NS(ib=object(), status=NS(connected=True, last_error=None)), fresh=NS(failed=lambda k, why: bad.update({k: why}), ok=lambda *a: bad.update(ok=1)))

    async def cycle(*a):
        return read("35", 1)
    monkeypatch.setattr(state, "get", lambda: st)
    monkeypatch.setattr(api.service, "run_cycle", cycle)
    monkeypatch.setattr(api, "_busy", asyncio.Lock())
    with pytest.raises(api.Thin):
        asyncio.run(api.check_now())
    assert st.extras["risk"] is good and set(bad) == {"ibkr_risk", "risk_marks"}


def test_partial_book_figures_stay_missing_or_partial():
    from trading_hub.risk import capital, graph
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    other = {**tr[0], "trade_id": "8", "legs": [one_leg(-1, 5000.0, "P", expiry="20261218")]}
    data = inputs.validate(feed.build(tr + [other], ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW))
    bm = graph.book_move(data["trades"], NOW)
    assert bm["day_chg"] is None and bm["day_chg_missing"] >= 1  # unknown for one trade: unknown for the book
    assert capital.capital_use(data["trades"], NOW)["book_pace"] is not None
    for t in data["trades"]:
        t["margin"] = None
    cap = capital.capital_use(data["trades"], NOW)
    assert cap["book_pace"] is None and cap["pace_missing"] == ["MGN:41"]  # no margin anywhere: missing, never 0


def test_stale_index_closes_are_left_out():
    import threading
    from datetime import datetime
    from types import SimpleNamespace

    from trading_hub.core import clock, db
    from trading_hub.market.store import Store
    con = db.open_db(":memory:")
    st = SimpleNamespace(con=con, lock=threading.RLock())
    Store(con, st.lock).put_index([("SPX", "2026-11-20", 6500.0), ("VIX", "2026-12-01", 15.0)])
    now = datetime(2026, 12, 2, 18, 0, tzinfo=clock.ET)  # last completed session 2 Dec; 1 Dec still counts
    got = feed.index_closes(st, {"SPX", "VIX"}, now)
    assert "SPX" not in got and got["VIX"]["price"] == 15.0


def test_mixed_book_what_if_and_gap_say_partial():
    from trading_hub.risk import gap, graph
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    other = {**tr[0], "trade_id": "8", "legs": [one_leg(-1, 5000.0, "P", expiry="20261218")]}
    data = inputs.validate(feed.build(tr + [other], ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW))
    w = graph.what_if(data["trades"], NOW, 18.0, 6400.0, margins=data["margins"])
    assert w["status"] == "ok" and w["partial"] and w["accounts"][0]["unpriced"] == 1
    g = gap.gap_grid(data["trades"], NOW)
    assert g["unpriced_total"] == 1 and g["n_trades"] == 1


def test_detail_report_reductions_mark_realized_missing_and_no_margin_is_listed():
    """Codex round 6 on #17: a Detail Report folds closing fills into the open legs; a priced trade without margin
    has no plan and must still be listed as missing."""
    from trading_hub.positions import one_reader
    from trading_hub.risk import plans
    tx = [{**one_leg(-2, 6500.0, "P"), "account": "Margin", "trade_id": "41", "open_price": 10.0},
          {**one_leg(1, 6500.0, "P"), "account": "Margin", "trade_id": "41", "open_price": 4.0}]
    legs = one_reader._collapse_detail_transactions(tx)
    assert len(legs) == 1 and legs[0]["qty"] == -1 and legs[0]["closed_tx"] == 1
    raw = cycle()["_feed"]
    t = feed.build(one_trades(), ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW, legs)["trades"][0]
    # sold 2 at 10, bought 1 back at 4: +$600 realised at the average cost (LIFECYCLE.md: adjusted trades get priced)
    assert not t["realized_missing"] and t["one_pnl"] == pytest.approx(600.0) and t["closed_legs"] == 1
    assert t["one_key"] == "Margin#41"
    bad = [tx[0], {**tx[1], "open_price": 0.0, "open_price_missing": True}]
    t = feed.build(one_trades(), ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW,
                   one_reader._collapse_detail_transactions(bad))["trades"][0]
    assert t["realized_missing"] and t["one_pnl"] is None
    assert "closed_tx" not in one_reader._collapse_detail_transactions(tx[:1])[0]
    tr = one_trades()[:1]
    tr[0]["trade_name"] = "MGN.SPX.A14-PBWB.0731 - 2 LOTS"
    data = inputs.validate(feed.build(tr, ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW))
    data["trades"][0]["margin"] = None
    assert plans.plans(data["trades"], NOW) == []
    u = plans.unpriced(data["trades"], NOW)
    assert [x["id"] for x in u] == [data["trades"][0]["id"]] and "margin" in u[0]["why"]


def test_blank_one_entry_price_leaves_the_trade_unpriced():
    """Codex round 7 on #17: a blank AvgOpenPrice/Price is flagged, not costed at zero."""
    from trading_hub.risk import plans
    raw = cycle()["_feed"]
    tr = one_trades()[:1]
    data = feed.build(tr, ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW)
    assert all(lg["open_price"] is not None for lg in data["trades"][0]["legs"])
    tr[0]["legs"][0] = {**tr[0]["legs"][0], "open_price": 0.0, "open_price_missing": True}
    data = inputs.validate(feed.build(tr, ROWS, raw["marks"], ONE_MAP, raw["balances"], NOW))
    t = prep(data["trades"][0], NOW)
    assert t["priced"] is False and "entry price" in t["unpriced_why"]
    assert "entry price" in plans.unpriced(data["trades"], NOW)[0]["why"]


def test_one_open_date_with_a_time_of_day_still_gives_the_entry_date():
    # newer ONE exports write OpenDate as "D/M/YYYY h:mm AM/PM"; the date part is day-first
    from trading_hub.positions import one_reader
    from trading_hub.risk import feed
    assert one_reader._parse_dmy("4/12/2026 9:41 AM") == "20261204"
    assert one_reader._parse_dmy("17/07/2026") == "20260717"
    assert one_reader._parse_dmy("not a date") is None
    assert feed._opened("4/12/2026 3:05 PM").startswith("2026-12-03T23:05")  # Sydney time -> New York


def test_one_open_time_is_local_and_becomes_the_us_session_it_belongs_to():
    from trading_hub.risk import feed
    # Fri 4 Dec 9:41 AM Sydney = Thu 3 Dec 5:41 PM New York
    assert feed._opened("4/12/2026 9:41 AM").startswith("2026-12-03T17:41")
    assert feed._opened("4/12/2026 9:41 AM", "America/New_York").startswith("2026-12-04T09:41")
    assert feed._opened("4/12/2026").startswith("2026-12-04T09:30")


def test_a_one_leg_trade_without_a_quote_takes_the_stock_price_from_its_neighbours():
    """BUG-77 (24 Dec): a short put TWS sent nothing for read "no underlying price" while two other trades on the stock had it."""
    def mark(strike, right, spot, quote):
        return {"account": "MGN", "tradingClass": "XYZ", "underlying": "XYZ", "expiry": "20270618", "right": right, "strike": strike, "qty": -1.0, "mid": 5.0, "quote": quote, "price_src": None, "iv": None, "spot": spot}
    one = [{**t, "underlying": "XYZ", "legs": [one_leg(-1, 90.0, "P", tc="XYZ", expiry="20270618", price=6.0)]} for t in one_trades()[:1]]
    build = lambda marks: feed.build(one, [], marks, ONE_MAP, {}, NOW)["trades"][0]["spot"]  # noqa: E731
    put = mark(90.0, "P", None, "position value")
    assert build([put, mark(100.0, "C", 101.0, "prior close"), mark(110.0, "C", 102.0, "live")]) == 102.0
    assert build([put, {**mark(100.0, "C", 50.0, "live"), "underlying": "ABC"}]) is None      # another stock's price is not his
    assert build([mark(100.0, "C", 101.0, "live")]) is None      # IBKR doesn't show the put at all
