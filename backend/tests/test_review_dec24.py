"""24 Dec 2026: the Gemini and Meta Muse reviews of PRs 144 to 156. One test per point that held up."""
from datetime import date, datetime, timedelta

import pytest

import test_stress as ST
import test_trade_plan as TP
from test_exits import FLY, PUT, bag, read, single
from test_finder import BY, look
from test_modeler import NOW as MNOW, book  # noqa: F401  a fixture
from test_stage import FLAT, NOW, ON, con, fixed_clock  # noqa: F401  the fixtures
from test_stage_roll import FAR, LONG, NEAR, L, body, held
from trading_hub import state, ticket_prices, tickets
from trading_hub.api import ahead, modeler as MA
from trading_hub.core import clock
from trading_hub.modeler import figures as F, finder as FD, look as LK, shapes as S
from trading_hub.phone import alerts
from trading_hub.risk import badday, exits, feed, inputs, limits, model as M, stress
from trading_hub.story import extremes, split as SP
from trading_hub.story.events import Contract, Fill
from trading_hub.tradeplan import rules, service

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


# ---------------------------------------------------------------- F6 the model lets go of what it misses
STAMP = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)


def opened(tid, legs, und="SPX", spot=6500.0, **kw):
    return inputs.validate({"trades": [{"id": tid, "name": tid, "account": "MGN", "underlying": und, "strategy": None, "spot": spot, "one_pnl": 0.0, "margin": 1000.0, "legs": [
        {"qty": q, "strike": k, "right": r, "expiry": e, "root": "SPXW", "open_price": o, "mark": {"mid": m, "iv": iv, "quote": "live", "src": "bid/ask mid"}} for q, k, r, e, o, m, iv in legs], **kw}]})["trades"][0]


def test_at_expiry_only_the_strikes_and_the_cost_count_however_far_the_model_is_off():
    """Muse F6: a fly marked $300 over the model showed a best case $300 too low, or too high, at its own expiry."""
    e = "2026-12-31"
    t = M.prep(opened("fly", [(1, 6450, "C", e, 60.0, 130.0, .10), (-2, 6500, "C", e, 40.0, 95.0, .10), (1, 6550, "C", e, 30.0, 70.0, .10)]), STAMP)
    end, cost = t["legs"][0]["exp_at"], 100 * (60 - 80 + 30)
    assert abs(sum(x["gap"] for x in t["legs"])) > 50                                    # the model really is off
    assert M.pnl_at(t, 6500.0, STAMP) == pytest.approx(t["pnl_now"], abs=.01)              # today's line still starts at his P&L
    assert M.pnl_at(t, 6500.0, end) == pytest.approx(5000 - cost, abs=.5)
    assert M.pnl_at(t, 7500.0, end) == pytest.approx(-cost, abs=.5)


def test_a_later_leg_keeps_its_own_miss_after_the_first_has_expired():
    t = M.prep(opened("cal", [(-1, 6500, "C", "2026-12-11", 50.0, 60.0, .12), (1, 6500, "C", "2027-01-15", 90.0, 140.0, .12)]), STAMP)
    near, far = t["legs"]
    left = M.let_go(t["legs"], t["at0"], near["exp_at"]) - near["gap"]
    assert 0 < abs(left) < abs(far["gap"]) and left * far["gap"] > 0
    assert M.let_go(t["legs"], t["at0"], far["exp_at"]) == pytest.approx(near["gap"] + far["gap"])


def test_a_diagonal_ties_up_at_least_what_it_costs():
    two = [{"expiry": "2026-12-18", "right": "C", "qty": -1, "strike": 105}, {"expiry": "2027-06-18", "right": "C", "qty": 1, "strike": 85}]
    assert F.capital(two, -900.0, 1800.0)[0] == 1800 and F.capital(two, -2000.0, 1800.0)[0] == 2000
    assert F.capital([{**x, "expiry": "2026-12-18"} for x in two], -900.0, 1800.0)[0] == 900


def test_the_slider_says_what_a_low_volatility_really_gave_up():
    lg = {"expiry": "2026-12-18", "vol": .04, "exp_at": datetime(2026, 12, 18, 16, 0, tzinfo=clock.ET)}
    assert M.shift_by_expiry([lg], -.10, STAMP) == [{"expiry": "2026-12-18", "pts": -3.0}]


# ---------------------------------------------------------------- F3 the finder
def test_the_finders_lots_hold_the_cost_of_getting_in():
    _, x = look(110.0, risk=1000.0)
    assert x["rows"]
    for r in x["rows"].values():
        assert r["at_risk"] < r["max_loss"] < 0 and -r["at_risk"] <= 1000 + r["lots"]           # each lot is rounded to a dollar


def test_a_strike_read_this_morning_is_no_price_now():
    ch, x = look(110.0)
    k = next((lg["expiry"], float(lg["strike"]), lg["right"]) for r in x["rows"].values() for lg in r["legs"])
    ch["source"] = "tws"
    ch["quotes"][k]["ts"] = (MNOW.replace(hour=9, minute=40)).isoformat()
    near, later = FD.expiries(ch, BY, MNOW)
    again = FD.find(ch, 110.0, BY, 1000.0, near, later, MNOW)
    assert k not in {(lg["expiry"], float(lg["strike"]), lg["right"]) for r in again["rows"].values() for lg in r["legs"]}


# ---------------------------------------------------------------- F12 the modeler
def test_a_shape_stretched_out_of_proportion_gets_no_card():
    z = [{"qty": 2, "strike": 95.0, "right": "C", "expiry": "2027-01-15"}, {"qty": -1, "strike": 101.0, "right": "C", "expiry": "2027-01-15"}]
    assert S.strategy_of("XYZ", z, "zebra", 100.0) == "zebra"
    z[1]["strike"] = 140.0
    assert S.strategy_of("XYZ", z, "zebra", 100.0) == "custom"
    bwb = lambda far: [{"qty": q, "strike": k, "right": "P", "expiry": "2027-01-15"} for q, k in ((1, 6500.0), (-2, 6450.0), (1, far))]  # noqa: E731
    assert S.strategy_of("SPX", bwb(6300.0), "a14") == "a14" and S.strategy_of("SPX", bwb(5000.0), "a14") == "custom"


def test_earnings_before_the_sold_option_ends_take_the_mark_off():
    out = {"fits": {"csp": 1, "bull_call": 2}, "marks": {}, "basis": None}
    day = STAMP.date()
    got = LK.earnings(out, {"earnings": "2026-12-10"}, {"csp": "2026-12-18", "bull_call": "2026-12-18"}, day)
    assert list(got["fits"]) == ["bull_call"] and got["marks"]["csp"]["short"] == "Earnings first" and got["unsure"] is None
    assert list(LK.earnings(out, {"earnings": "2027-01-20"}, {"csp": "2026-12-18", "bull_call": "2026-12-18"}, day)["fits"]) == ["csp", "bull_call"]
    dark = LK.earnings(out, {"earnings": None}, {"csp": "2026-12-18", "bull_call": "2026-12-18"}, day)
    assert "csp" in dark["fits"] and "isn't known" in dark["unsure"]


def test_a_change_of_more_than_four_legs_is_not_offered_as_one_order(book):
    held_ = [{"qty": -1, "strike": 105, "right": "C", "expiry": "2026-12-18"}]
    more = [{"qty": 1, "strike": 105, "right": "C", "expiry": "2026-12-18"}]
    ch = {"ticker": "XYZ", "quotes": {}}
    extra = [{"qty": q, "strike": k, "right": "C", "expiry": "2027-01-15"} for q, k in ((-1, 110), (1, 115), (-1, 120), (1, 125))]
    assert "at most 4" in MA._order(ch, more + extra, held_)["why"]
    assert MA._order(ch, more + extra[:1], held_).get("why") is None


# ---------------------------------------------------------------- F7 plans and odds
def test_no_profit_and_no_floor_are_said_not_filled_in():
    p = TP.plan([TP.leg(-1, 110, "C", TP.JAN, 2.0), TP.leg(1, 90, "C", "2027-06-18", 1.0)], und="SPX")      # whatever the shape: no invented lines
    assert all(r["usd"] is None or r["usd"] >= 1 for r in p["exits"] if r["kind"] == "target")
    ids = {r["id"] for r in rules._general_rules(date(2027, 1, 15), {}, {"target_usd": None, "stop_usd": None, "time_dte": 21}, True, True)}
    assert {"notarget", "nostop"} <= ids
    assert not {"notarget", "nostop"} & {r["id"] for r in rules._general_rules(date(2027, 1, 15), {}, {"target_usd": 200, "stop_usd": -300, "time_dte": 21}, True, True)}


def test_a_limit_away_from_the_mid_is_behind_from_the_first_minute():
    b = {"combos": [{"limit": 3.2, "legs": [{"qty": 1}, {"qty": -1}]}]}
    assert service._limit_gap(b, [{"mid": 5.0}, {"mid": 2.0}]) == pytest.approx(.2)
    assert service._limit_gap(b, [{"mid": 5.0}, {"mid": None}]) == 0 and service._limit_gap({"combos": [{"legs": [{"qty": 1}]}]}, [{"mid": 5.0}]) == 0


# ---------------------------------------------------------------- F8 the stress test
def test_a_trade_on_a_stand_in_volatility_is_named():
    fine, blind = ST.trade("fine", [ST.leg(-1, 95, "P")]), ST.trade("blind", [ST.leg(-1, 95, "P", iv=None)])
    g = stress.grid(ST.book(fine, blind), ST.NOW, margins=ST.MARGINS)
    soft = {t["id"]: t["soft"] for t in g["trades"]}
    assert soft["fine"] is None and "no volatility of their own" in soft["blind"]


# ---------------------------------------------------------------- F9 the story
def test_an_index_monthly_settles_on_the_open_which_the_hub_doesnt_have():
    c = lambda k: Contract("SPX", "2026-11-20", k, "P")  # noqa: E731
    closes = {"2026-11-19": 6500.0, "2026-11-20": 6400.0}
    assert c(5900.0).am and SP.settled_at(c(5900.0), closes) == 6500.0          # clearly worth nothing on both days
    assert SP.settled_at(c(6450.0), closes) is None and SP.settled_at(c(6350.0), closes) is None
    assert SP.settled_at(Contract("SPXW", "2026-11-20", 6450.0, "P"), closes) == pytest.approx(6400.0)


def test_an_option_changed_by_a_split_is_refused():
    f = lambda root: [Fill(STAMP, Contract(root, "2027-01-15", 100.0, "P"), -1, 4.0)]  # noqa: E731
    assert SP.adjusted(f("XYZ1")) == "XYZ1" and SP.adjusted(f("XYZ")) is None


def test_ideas_of_yesterday_never_stand_beside_an_empty_book(monkeypatch):
    monkeypatch.setattr(inputs, "current", lambda st: {"trades": [], "demo": True, "as_of": STAMP.isoformat()})
    kept = {"at": STAMP, "demo": True, "trades": {"MGN#1": {"at": STAMP.isoformat(), "ideas": [], "legs": None}}}
    monkeypatch.setitem(state.get().extras, "ahead", kept)
    assert ahead.view(state.get()).get("trades") == {}


# ---------------------------------------------------------------- F10 phone alerts
def test_a_late_price_neither_fires_nor_clears_a_money_line():
    row = lambda: {"id": "a", "plan": {"rules": [{"id": "stop", "kind": "stop", "state": "fired"}, {"id": "time", "kind": "time", "state": "fired"}]}}  # noqa: E731
    mark = lambda **kw: [{"id": "a", "legs": [{"mark": {"src": "bid/ask mid", "quote": "live", **kw}}]}]  # noqa: E731
    states = lambda b: [r["state"] for r in alerts.unsure([row()], b)[0]["plan"]["rules"]]  # noqa: E731
    assert states(mark()) == ["fired", "fired"]
    assert states(mark(quote="delayed")) == states(mark(src="model")) == ["missing", "fired"]
    # BUG-133: a roll judged on the time value left, and "too slow", are price lines as well; a roll by its date is not
    more = lambda q: [r["state"] for r in alerts.unsure([{"id": "a", "plan": {"rules": [{"id": "r", "kind": "roll", "state": "fired", "basis": b} for b in ("marks", "days")]  # noqa: E731
                                                                              + [{"id": "p", "kind": "pace", "state": "fired"}]}}], mark(quote=q))[0]["plan"]["rules"]]
    assert more("live") == ["fired"] * 3 and more("delayed") == ["missing", "fired", "missing"]


def test_prices_from_the_future_are_not_judged_on(monkeypatch):
    monkeypatch.setattr(alerts, "phones", lambda: ["one"])
    c = {"on": True}
    assert "check this PC's clock" in alerts._why_not(c, {"as_of": (STAMP + timedelta(hours=1)).isoformat(), "trades": [1]}, STAMP)


# ---------------------------------------------------------------- F11 limits
@pytest.fixture
def lm():
    st = state.get()
    wipe = lambda: [st.con.execute(f"DELETE FROM {t}") for t in ("risk_limit_changes", "risk_limit_trial")] and st.con.commit()  # noqa: E731
    wipe()
    yield limits.Limits(st.con, st.lock, {"accounts": {"MGN": {}, "SMSF": {}}, "risk": {"limits": {"stress": 10, "move": 5}}})
    wipe()


@pytest.mark.parametrize("flip", [False, True])
def test_one_accounts_limit_survives_being_kept_with_the_one_for_all(lm, flip):
    new = {"stress": 9, "stress@SMSF": 5}
    lm.keep(dict(reversed(new.items())) if flip else new, STAMP)
    v = lm.current(STAMP)["values"]
    assert limits.value_for(v, "stress", "SMSF") == 5 and limits.value_for(v, "stress", "MGN") == 9


def test_a_limit_for_an_account_he_doesnt_have_is_refused_and_nothing_is_kept(lm):
    assert "Unknown account" in lm.save("stress@Nope", 5, STAMP)["error"]
    assert "Unknown account" in lm.keep({"stress": 9, "stress@Nope": 5}, STAMP)["error"]
    assert limits.value_for(lm.current(STAMP)["values"], "stress", "MGN") == 10


# ---------------------------------------------------------------- F5 through the page
def test_a_wider_roll_that_is_already_on_its_way_takes_room_under_the_caps(con, monkeypatch):  # noqa: F811
    from trading_hub.api import stage
    st, tag = state.get(), "20270115"
    hold = held(L(-1, 100, NEAR, "P"), L(1, 95, NEAR, "P"))
    monkeypatch.setattr(st, "con", con)
    t = tickets.create(con, ON, body(L(1, 100, NEAR, "P"), L(-1, 95, NEAR, "P"), L(-1, 100, tag, "P"), L(1, 80, tag, "P"), limit=-1.0), NOW, hold)
    tickets.confirm(con, ON, t["id"], "XYZ", True, NOW, hold)
    monkeypatch.setitem(st.extras, "positions", hold)
    monkeypatch.setattr(clock, "now_et", lambda now=None: now or NOW)
    (tid, _, usd), = stage._waiting(st, {"trades": []}, "MGN")
    assert tid == t["id"] and usd == pytest.approx(1400)                 # fifteen wider, less the $100 it brings in


# ================================================================ the second review, of PR 157
@pytest.mark.parametrize("sym", ["SPX", "XYZ"])
def test_the_look_works_for_an_index_and_a_stock(book, monkeypatch, sym):  # noqa: F811
    monkeypatch.setattr(LK, "index", lambda *a: {"state": None, "facts": [], "fits": {"a14": 1}, "marks": {}, "basis": None})
    monkeypatch.setattr(MA, "_aside", lambda *a: {})
    got = MA._look(state.get(), {"ticker": sym, "source": "demo", "spot": 100.0, "iv": .3, "listed": {}, "strips": {}, "quotes": {}}, MNOW)
    assert got["bars"] and "fits" in got


def test_calls_bought_in_another_order_cover_nothing():
    """Each combo is its own order: the sale can fill while the purchase never does."""
    two = [{"legs": [L(-1, 110, FAR)]}, {"legs": [L(1, 90, LONG)]}]
    assert tickets.bare_calls(ON, "SMSF", "XYZ", two, 1, {**FLAT, "accounts": ["SMSF"]})[0] == "stop"
    assert tickets.bare_calls(ON, "MGN", "XYZ", [{"legs": [L(-1, 110, FAR), L(1, 90, LONG)]}], 1, FLAT) is None


@pytest.mark.parametrize("rolling", [False, True])
def test_a_long_call_already_being_sold_covers_nothing(rolling):
    going = {"id": 9, "symbol": "XYZ", "closing": True, "rolling": rolling, "legs": [{**L(-1, 85, LONG), "left": 1.0}]}
    hold, sell_one = held(L(1, 85, LONG)), [{"legs": [L(-1, 110, FAR)]}]
    assert tickets.bare_calls(ON, "MGN", "XYZ", sell_one, 1, hold, []) is None
    assert tickets.bare_calls(ON, "MGN", "XYZ", sell_one, 1, hold, [going])[1].startswith("1 short call with no long call")


@pytest.mark.parametrize("qty", [-1000, 1.5])
def test_a_leg_is_a_whole_number_of_contracts_and_not_a_thousand(qty):
    with pytest.raises(tickets.TicketError, match="whole number of contracts"):
        tickets._leg(L(qty, 110), "XYZ", {"XYZ"})


def test_a_quote_tws_said_nothing_about_is_named(monkeypatch):
    monkeypatch.setattr(clock, "now_et", lambda now=None: now or OPEN)
    k = ("XYZ", "20270115", "P", 95.0)
    said = lambda **row: ticket_prices._found("tws", OPEN.isoformat(), "TWS chain", [k], {k: {"bid": 1.0, "ask": 1.1, "mid": 1.05, **row}})["weak"]  # noqa: E731
    assert said() == ["95P 2027-01-15: TWS didn't say whether this quote is live"] and said(mdt=1) == said(source="ib_mdt1") == []


def test_the_pages_figure_never_caps_a_loss_that_has_no_cap():
    from trading_hub.api import stage
    b = {"combos": [{"legs": [L(-1, 110, FAR)]}]}
    assert stage._worst(b, {"legs": [{"mid": 1.0}]}) == stage._worst(b, {"legs": []}) == float("inf")
    row, = badday.headroom([], None, float("inf"), 100_000.0, "MGN", {"trade": 3}, None, MNOW, None, 5)
    assert row["lot"] is None and row["why"] == "nothing caps its loss"


def test_a_call_bought_in_another_order_caps_no_loss():
    """The third review, 25 Dec: the size line added the orders up, the cover line judged each on its own."""
    from trading_hub.api import stage
    two = {"combos": [{"legs": [L(-1, 110, FAR)]}, {"legs": [L(1, 120, FAR)]}]}
    assert stage._worst(two, {"legs": [{"mid": 2.0}, {"mid": 1.0}]}) == float("inf")
    assert stage._worst({"combos": [{"legs": [L(-1, 110, FAR), L(1, 120, FAR)]}]}, {"legs": [{"mid": 2.0}, {"mid": 1.0}]}) == 900.0


def test_orders_that_can_fill_alone_add_their_losses_up():
    """27 Dec 2026: a put spread and a call spread sent as two orders were counted as if only one side could lose."""
    from trading_hub.api import stage
    P = lambda q, k: {**L(q, k, FAR), "right": "P"}  # noqa: E731
    C = lambda q, k: {**L(q, k, FAR), "right": "C"}  # noqa: E731
    puts, calls, mids = [P(-1, 95), P(1, 85)], [C(-1, 105), C(1, 115)], [2.0, 1.0, 2.0, 1.0]
    two, one = {"symbol": "XYZ", "combos": [{"legs": puts}, {"legs": calls}]}, {"symbol": "XYZ", "combos": [{"legs": puts + calls}]}
    prices = {"legs": [{"mid": m} for m in mids]}
    assert stage._worst(two, prices) == 1800.0 and stage._worst(one, prices) == 800.0
    bad = lambda b: badday._orders_bad(badday.of_ticket(b, mids, 100.0, MNOW), None)  # noqa: E731
    assert bad(two)[0] == pytest.approx(1800) and "2 orders" in bad(two)[1] and bad(one)[0] == pytest.approx(800)
    bare = badday.of_ticket({"symbol": "XYZ", "combos": [{"legs": [C(-1, 110)]}, {"legs": [C(1, 120)]}]}, [2.0, 1.0], 100.0, MNOW)
    row, = badday.headroom([], bare, None, 100_000.0, "MGN", {"trade": 3}, None, MNOW, None, 5)
    assert row["lot"] is None and row["why"] == "nothing caps its loss"


def test_the_size_line_gets_the_loss_of_each_order_on_its_own():
    """BUG-149: the limits row added the orders up, the Size line above it still said what the page made of the legs together."""
    from trading_hub.api import stage
    call = lambda q, k: {"legs": [L(q, k, FAR)]}  # noqa: E731
    mids = {"legs": [{"mid": 2.0}, {"mid": 1.0}]}
    assert stage._said({"combos": [call(-1, 110), call(1, 120)]}, mids) == {"usd": None, "open": True, "orders": 2}
    assert stage._said({"combos": [{"legs": [L(-1, 110, FAR), L(1, 120, FAR)]}]}, mids) == {"usd": 900.0, "open": False, "orders": 1}
    assert stage._said({"combos": [{"legs": [L(-1, 110, FAR), L(1, 120, FAR)]}]}, {"legs": []}) == {"usd": None, "open": False, "orders": 1}
    assert stage._said({"combos": [{"legs": [{"qty": 1}]}]}, mids) == {"usd": None, "open": False, "orders": 1}       # not known, and never the page's own figure instead


def test_a_big_move_counts_only_the_orders_that_lose_on_it():
    P, C = (lambda q, k: {**L(q, k, FAR), "right": "P"}), (lambda q, k: {**L(q, k, FAR), "right": "C"})
    t = badday.of_ticket({"symbol": "XYZ", "combos": [{"legs": [P(-1, 95)]}, {"legs": [C(-1, 105)]}]}, [2.0, 2.0], 100.0, MNOW)
    puts, calls = (badday.moves(o, MNOW, None, 5) for o in t["orders"])
    got = badday._orders_moves(t, MNOW, None, 5)
    assert got["day"][0] == pytest.approx(puts["day"][0] + min(calls["day"][0], 0)) and puts["day"][0] < 0 < calls["day"][0] and got["crash"][0] <= badday.moves(t, MNOW, None, 5)["crash"][0] + 1e-6


def test_a_ticket_on_its_way_counts_each_of_its_orders(con, monkeypatch):  # noqa: F811
    from trading_hub.api import stage
    st, tag = state.get(), "20270115"
    leg_ = lambda q, k, r, cost: ([{"expiry": tag, "strike": k, "right": r, "qty": q, "left": 1}], cost)  # noqa: E731
    row = {"id": 7, "symbol": "NVDA", "strategy": "x", "closing": False, "rolling": False, "legs": [], "cost": 0.0}
    monkeypatch.setattr(st, "con", con)
    said = lambda *orders: (monkeypatch.setattr(tickets, "others", lambda *a, **k: [{**row, "orders": list(orders)}]), stage._waiting(st, {"trades": []}, "MGN")[0][2])[1]  # noqa: E731
    assert said(leg_(-1, 100, "P", -200.0), leg_(1, 95, "P", 100.0)) == pytest.approx(9800 + 100)       # the bought put may not fill
    assert said(leg_(-1, 110, "C", -200.0), leg_(1, 120, "C", 100.0)) == float("inf")


def test_the_pages_figure_doesnt_stand_in_for_legs_without_a_price():
    row, = badday.headroom([], None, None, 100_000.0, "MGN", {"trade": 3}, None, MNOW, None, 5)
    assert row["lot"] is None and "no price on every leg" in row["why"]


def test_a_type_tws_never_gave_is_not_read_out_of_the_source():
    from trading_hub.core import quotes
    assert quotes.data_type({"source": "ib_mdt2", "mdt": None}) is None and quotes.data_type({"source": "ib_mdt2"}) == 2


def test_a_looker_limit_for_all_leaves_the_tighter_one_for_one_account(lm):
    lm.keep({"stress": 20, "stress@SMSF": 5}, STAMP)
    for day, mgn in ((0, 10), (1, 20)):
        v = lm.current(STAMP + timedelta(days=day))["values"]
        assert (limits.value_for(v, "stress", "MGN"), limits.value_for(v, "stress", "SMSF")) == (mgn, 5)


def test_the_finder_risks_at_least_what_a_diagonal_costs():
    _, x = look(110.0)
    later = [r for r in x["rows"].values() if r["later"]]
    assert later and all(-r["at_risk"] >= r["cost"] for r in later)


def test_an_alert_from_the_night_waits_for_a_live_price_to_confirm_it(monkeypatch):
    from trading_hub.api import manage, plan
    row = {"id": "a", "name": "a", "pnl": -300.0, "plan": {"rules": [{"id": "stop", "kind": "stop", "state": "fired", "now": "x"}]}}
    trade = {"id": "a", "legs": [{"mark": {"src": "bid/ask mid", "quote": "delayed"}}]}
    data = {"as_of": STAMP.isoformat(), "demo": False, "trades": [trade]}
    said = []
    for name, f in {"cfg": lambda: {"on": True, "from": "00:00", "to": "00:00", "target": True, "stop": True, "date": True, "own": True}, "phones": lambda: ["one"], "say": lambda m: said.append(m) or 1,
                    "note_down": lambda *a: None, "waiting": lambda: [{"trade": "a", "rule": "stop", "day": "2026-11-30", "grp": "stop", "title": "a: stop reached", "text": "old"}]}.items():
        monkeypatch.setattr(alerts, name, f)
    monkeypatch.setattr(manage, "_data", lambda st: data)
    monkeypatch.setattr(plan, "get_all", lambda: {"trades": [row]})
    alerts._SEEN["stamp"] = None
    assert alerts.check(STAMP)["sent"] == 0 and not said and "live price" in alerts.status["why"]
    trade["legs"][0]["mark"]["quote"], alerts._SEEN["stamp"] = "live", None
    assert alerts.check(STAMP)["sent"] == 1 and said
    alerts._SEEN["stamp"] = None


def test_an_own_alert_he_put_away_is_not_sent_any_more(monkeypatch):
    monkeypatch.setattr(alerts, "cfg", lambda: {"on": True, "own": True, "from": "06:00", "to": "22:00"})
    monkeypatch.setattr(alerts, "phones", lambda: ["one"])
    st, a = state.get(), {"id": 991, "any_time": False, "trade": None, "title": "t", "text": "x"}
    kept = lambda: st.con.execute("SELECT day, text FROM phone_alerts WHERE rule LIKE 'own:991%' AND sent IS NULL").fetchall()  # noqa: E731
    alerts.own_note(a, STAMP)
    alerts.own_note({**a, "any_time": True, "text": "y"}, STAMP + timedelta(days=1))
    assert [r[1] for r in kept()] == ["y"]                    # one message, the newest
    alerts.own_drop(991)
    assert not kept()


@pytest.mark.parametrize("when,live,best", [(datetime(2026, 12, 1, 20, 0, tzinfo=clock.ET), True, 180.0), (STAMP, False, 180.0), (STAMP, True, 250.0)])
def test_a_price_of_the_evening_or_a_late_one_is_no_best_through_the_replay_either(when, live, best):
    days = [{"d": "2026-11-20", "pnl": 180.0, "src": "model"}, {"d": "2026-12-01", "pnl": 250.0, "src": "real"}]
    assert extremes.view(days, [], 250.0, when, "2026-11-02", live)["best"]["usd"] == best
