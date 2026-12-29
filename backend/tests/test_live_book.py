"""C28: Bhavik writes his trades down in ONE after the close, so in the session the hub counts what IBKR holds (risk/live_book.py)."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from trading_hub.api import risk as risk_api
from trading_hub.core import clock
from trading_hub.risk import badday, feed, gap, inputs, limits, live_book, model
from trading_hub.session import check as C

NOW = datetime(2026, 12, 29, 15, 20, tzinfo=clock.ET)
MAP = {"Margin": "MGN", "Super": "SMSF"}
NAV = {"MGN": {"NetLiquidation": 500_000.0, "currency": "USD"}}


def leg(qty, strike, price=10.0, expiry="20270219", right="P"):
    return {"tradingClass": "SPXW", "underlying": "SPX", "expiry": expiry, "expiry_listed": expiry, "right": right, "strike": strike, "qty": qty, "open_price": price, "comm": 1.0}


def one(tid, name, *legs, group="Margin"):
    return {"account": group, "trade_id": tid, "trade_name": name, "underlying": "SPX", "legs": list(legs)}


def held(*rows, account="MGN", expiry="20270219"):
    """IBKR's holdings: (quantity, strike, price now)."""
    return [{"account": account, "tradingClass": "SPXW", "underlying": "SPX", "expiry": expiry, "right": "P", "strike": float(k), "qty": float(q), "mid": px, "quote": "live",
             "price_src": None, "iv": 0.2, "spot": 6900.0} for q, k, px in rows]


def fill(qty, strike, price, order, day="2026-12-29", account="MGN", at="19:30:00", **more):
    return {"account": account, "tradingClass": "SPXW", "underlying": "SPX", "expiry": "20270219", "right": "P", "strike": float(strike), "side": "BOT" if qty > 0 else "SLD",
            "shares": abs(qty), "price": price, "commission": 1.0 * abs(qty), "time": f"{day}T{at}+00:00", "permId": order, **more}


SPREAD = one("1", "A14 Feb", leg(-2, 6500, 30.0), leg(2, 6300, 18.0))
OTHER = one("2", "Other", leg(-1, 6000, 9.0), leg(1, 5800, 6.0), leg(1, 5000, 1.0))
OTHER_HELD = [(-1, 6000, 8.0), (1, 5800, 5.0), (1, 5000, 1.0)]
HEADS = [{"account": "Margin", "trade_id": "1", "margin": 37_600.0, "comms": 4.0}, {"account": "Margin", "trade_id": "2", "margin": 19_700.0}]


def book(marks, fills=(), trades=(SPREAD, OTHER), tickets=()):
    return inputs.validate(feed.build(list(trades), HEADS, marks, MAP, NAV, NOW, fills=list(fills), tickets=list(tickets)))


def room(data):
    """The Limits room card for MGN, and the verdict with nothing else in the way."""
    every = inputs.everything(data)
    acct = next(a for a in limits.evaluate(every, data["margins"], gap.gap_grid(every, NOW), {"stress": 90}, 5.0, data["behind"]) if a["label"] == "MGN")
    card = C.limits({"status": "ok", "accounts": [acct]}, "MGN")
    return acct, card, C.verdict([card], "Full size")


def by_name(data):
    return {t["name"]: t for t in data["trades"]}


def strikes(t):
    return sorted((lg["strike"], lg["qty"]) for lg in t["legs"])


def test_a_trade_closed_today_is_out_of_the_book_and_stops_nothing():
    d = book(held(*OTHER_HELD), [fill(2, 6500, 20.0, 7), fill(-2, 6300, 11.0, 7)])
    assert list(by_name(d)) == ["Other"] and d["behind"] == {} and d["unmatched_legs"] == 0
    assert d["record"] == [{"account": "MGN", "what": "closed", "name": "A14 Feb", "today": True, "guess": False}]
    acct, card, verdict = room(d)
    assert acct["checked"] and card["state"] == C.OK and "Not known" not in verdict["why"]
    assert live_book.words(d["record"]) == "MGN: closed A14 Feb"


def test_a_new_trade_counts_at_once_with_the_name_of_the_ticket_it_was_sent_with():
    new = [(-3, 6400, 25.0), (3, 6200, 15.0)]
    fills = [fill(-3, 6400, 26.0, 9), fill(3, 6200, 15.0, 9)]
    ticket = {"account": "MGN", "status": "staged", "created": "2026-12-29T14:10:00-05:00", "name": "SPX A14", "strategy": "a14", "combos": [{"legs": [{"tradingClass": "SPXW", "right": "P", "strike": k, "expiry": "20270219", "qty": q} for q, k in ((-1, 6400), (1, 6200))]}]}
    base = room(book(held((-2, 6500, 28.0), (2, 6300, 17.0), *OTHER_HELD)))[0]
    d = book(held((-2, 6500, 28.0), (2, 6300, 17.0), *OTHER_HELD, *new), fills, tickets=[ticket])
    t = next(x for x in d["trades"] if x.get("new"))
    assert (t["name"], t["strategy"], t["account"], t["trade_id"]) == ("SPX A14, not in ONE yet", "A14", "MGN", None)
    assert [lg["open_price"] for lg in t["legs"]] == [26.0, 15.0] and t["one_pnl"] == -6.0
    assert t["margin"] == pytest.approx((200 - 11) * 300 + 6)      # the most it can lose, until ONE has its margin
    acct, card, _ = room(d)
    assert acct["checked"] and acct["left_out"] is None and not acct["over"]
    # BUG-176: 12% of the account in one A14 against his 7.5% is amber, says that it stops nothing, and leaves the verdict alone
    assert card["state"] == C.WARN and "it stops no new trade" in card["sub"] and C.verdict([card], "Full size")["state"] != "no_entries"
    assert acct["stress"]["down"] < base["stress"]["down"]          # and it takes room straight away
    # BUG-181: a ticket he cancelled, one from last week, one made after the fill, or one of another shape names nothing
    odd = {**ticket, "combos": [{"legs": [ticket["combos"][0]["legs"][0], {**ticket["combos"][0]["legs"][1], "qty": 2}]}]}
    for other in ({**ticket, "status": "cancelled"}, {**ticket, "created": "2026-12-21T14:10:00-05:00"}, {**ticket, "created": "2026-12-29T15:00:00-05:00"}, odd):
        assert book(held(*OTHER_HELD, *new), fills, (OTHER,), [other])["trades"][-1]["strategy"] is None
    assert d["record"][0]["what"] == "opened" and book(held((-2, 6500, 28.0), (2, 6300, 17.0), *OTHER_HELD, *new), fills)["trades"][-1]["name"] == "SPX options, not in ONE yet"


def test_a_roll_in_one_order_stays_the_same_trade():
    d = book(held((-2, 6400, 22.0), (2, 6300, 17.0), *OTHER_HELD), [fill(2, 6500, 20.0, 5), fill(-2, 6400, 24.0, 5)])
    t = by_name(d)["A14 Feb"]
    assert strikes(t) == [(6300.0, 2), (6400.0, -2.0)] and t["id"] == "MGN:1" and t["changed"] and not any(x.get("new") for x in d["trades"])
    assert t["one_pnl"] == pytest.approx(-4.0 + (30.0 - 20.0) * 200 - 4.0)      # what the closed leg made, less both commissions
    assert [(r["what"], r["name"]) for r in d["record"]] == [("rolled", "A14 Feb")]
    assert room(d)[1]["state"] == C.OK


def test_a_roll_in_two_orders_is_a_part_closed_trade_and_a_new_one():
    d = book(held((-2, 6400, 22.0), (2, 6300, 17.0), *OTHER_HELD), [fill(2, 6500, 20.0, 5), fill(-2, 6400, 24.0, 6)])
    assert strikes(by_name(d)["A14 Feb"]) == [(6300.0, 2)] and strikes(next(x for x in d["trades"] if x.get("new"))) == [(6400.0, -2.0)]
    assert [r["what"] for r in d["record"]] == ["reduced", "opened"]


def test_a_partial_close_leaves_what_is_left_with_its_result_so_far():
    d = book(held((-1, 6500, 28.0), (1, 6300, 17.0), *OTHER_HELD), [fill(1, 6500, 20.0, 5), fill(-1, 6300, 11.0, 5)])
    t = by_name(d)["A14 Feb"]
    assert strikes(t) == [(6300.0, 1.0), (6500.0, -1.0)] and t["margin"] == 18_800.0
    assert t["one_pnl"] == pytest.approx(-4.0 + (30 - 20) * 100 + (11 - 18) * 100 - 2.0) and not t["realized_missing"]
    assert d["record"][0]["what"] == "reduced" and room(d)[1]["state"] == C.OK


def test_a_leg_two_trades_share_goes_to_the_one_the_order_closed():
    a, b = one("1", "First", leg(-2, 6500), leg(2, 6300)), one("2", "Second", leg(-2, 6500), leg(2, 6100))
    d = book(held((-2, 6500, 9.0), (2, 6300, 6.0)), [fill(2, 6500, 9.0, 5), fill(-2, 6100, 4.0, 5)], (a, b))
    assert list(by_name(d)) == ["First"] and strikes(by_name(d)["First"]) == [(6300.0, 2), (6500.0, -2)] and not d["record"][0]["guess"]


def test_twin_trades_are_a_guess_that_is_said_and_the_account_is_right():
    a, b = one("1", "First", leg(-2, 6500), leg(2, 6300)), one("2", "Twin", leg(-2, 6500), leg(2, 6300))
    d = book(held((-2, 6500, 9.0), (2, 6300, 6.0), *OTHER_HELD), [fill(2, 6500, 9.0, 5), fill(-2, 6300, 6.0, 5)], (a, b, OTHER))
    assert len(d["trades"]) == 2 and sum(lg["qty"] for t in d["trades"] for lg in t["legs"] if lg["strike"] == 6500) == -2
    assert d["record"][0]["guess"] and "or its twin" in live_book.words(d["record"])


def test_a_read_that_lost_most_of_the_account_never_empties_the_book():
    """No fills, and more options missing than left: the positions weren't read in full. Room is not known, as before."""
    d = book(held((1, 5000, 1.0)))
    acct, card, verdict = room(d)
    assert len(d["trades"]) == 2 and d["behind"] == {"MGN": {"gone": 4}} and d["record"] == []
    assert not acct["checked"] and "no fill that closed them" in acct["reason"] and card["state"] == C.MISSING
    assert verdict["why"].startswith("Not known yet: Limits room (IBKR's positions not read in full).")


def test_what_he_did_on_an_earlier_day_counts_too_but_is_not_todays_note():
    closed = [fill(2, 6500, 20.0, 7, day="2026-12-28"), fill(-2, 6300, 11.0, 7, day="2026-12-28")]
    assert book(held(*OTHER_HELD), closed)["record"] == [{"account": "MGN", "what": "closed", "name": "A14 Feb", "today": False, "guess": False}]
    d = book(held(*OTHER_HELD))      # expired or closed last week: no fill any more, and the account still shows more than that
    assert list(by_name(d)) == ["Other"] and d["behind"] == {} and d["record"][0]["today"] is False
    d = book(held((-2, 6500, 28.0), (2, 6300, 17.0), *OTHER_HELD, (1, 4000, .5)))      # never in ONE, no fill: in the totals only
    assert [t["name"] for t in d["extra"]] == ["SPX options not in ONE"] and d["record"][0]["what"] == "older" and room(d)[0]["checked"]


def test_a_trade_that_grew_or_changed_shape_never_keeps_its_old_margin():
    """BUG-177: 1 lot made 11 kept the margin of 1, so its share of the budget and of the limit for one trade was a tenth of the truth."""
    small = one("1", "A14 Feb", leg(-1, 6500, 30.0), leg(1, 6300, 18.0))
    more = [fill(-10, 6500, 30.0, 5), fill(10, 6300, 18.0, 5)]
    d = book(held((-11, 6500, 28.0), (11, 6300, 17.0), *OTHER_HELD), more, (small, OTHER))
    assert by_name(d)["A14 Feb"]["margin"] == 11 * 37_600 and by_name(d)["A14 Feb"]["changed"]
    # rolled 100 points nearer: what the trade can lose now, with the loss of the closed leg
    d = book(held((-2, 6600, 33.0), (2, 6300, 17.0), *OTHER_HELD), [fill(2, 6500, 40.0, 5), fill(-2, 6600, 45.0, 5)])
    t = by_name(d)["A14 Feb"]
    assert t["one_pnl"] == pytest.approx(-4.0 - 2_000 - 4.0) and t["margin"] == pytest.approx((300 - 45 + 18) * 200 + 2_008) and t["margin"] > 37_600
    iso = one("1", "A14 Feb", *({**lg, "expiry_listed": "2027-02-19"} for lg in SPREAD["legs"]))          # ONE's way of writing the same day
    again = book(held((-2, 6600, 33.0), (2, 6300, 17.0), *OTHER_HELD), [fill(2, 6500, 40.0, 5), fill(-2, 6600, 45.0, 5)], (iso, OTHER))
    assert by_name(again)["A14 Feb"]["margin"] == t["margin"]
    # what a closed leg made is no credit: the legs he holds can still lose this
    d = book(held((-2, 6400, 22.0), (2, 6300, 17.0), *OTHER_HELD), [fill(2, 6500, 20.0, 5), fill(-2, 6400, 24.0, 5)])
    assert by_name(d)["A14 Feb"]["margin"] == pytest.approx((100 - 24 + 18) * 200)
    # without the price the closed leg went for, what it lost is not known, and neither is the margin
    d = book(held((-2, 6600, 33.0), (2, 6300, 17.0), *OTHER_HELD), [fill(2, 6500, None, 5), fill(-2, 6600, 45.0, 5)])
    t = by_name(d)["A14 Feb"]
    assert t["realized_missing"] and t["margin"] is None and badday.bad_result(model.prep(t, NOW)) == (None, "what its closed part made isn't known")
    # only one side cut back, and a second expiry: no longer ONE's figure, and in two expiries not a known one
    assert by_name(book(held((-2, 6500, 28.0), (1, 6300, 17.0), *OTHER_HELD), [fill(-1, 6300, 17.0, 5)]))["A14 Feb"]["margin"] > 600_000
    later = [{**m, "expiry": "20270319"} for m in held((-2, 6400, 30.0))]
    d = book([*held((2, 6300, 17.0), *OTHER_HELD), *later], [fill(2, 6500, 20.0, 5), fill(-2, 6400, 32.0, 5, expiry="20270319")])
    t = by_name(d)["A14 Feb"]
    assert len(t["legs"]) == 2 and t["margin"] is None and badday.bad_result(model.prep(t, NOW))[0] is not None


def test_an_option_without_a_fill_or_a_price_costs_nothing_known():
    """BUG-178: it was counted as bought for nothing, so the most it could lose read $0."""
    d = book(held(*OTHER_HELD, (1, 6700, None)), trades=(OTHER,))
    assert d["extra"][0]["legs"][0]["open_price"] is None
    acct, card, _ = room(d)
    assert "leave it out" in acct["left_out"] and card["state"] == C.WARN


def test_fills_that_come_late_reach_the_book(monkeypatch):
    """BUG-180: the holdings were already right, so nothing told the book, and a new trade stood as one ONE never had until the next reading."""
    import asyncio
    st = SimpleNamespace(settings={}, extras={"positions": {"captured_at": "2026-12-29T15:20:00-05:00", "legs": held(*OTHER_HELD)}, "risk": {"captured_at": "2026-12-29T15:20:00-05:00", "_feed": {"marks": held(*OTHER_HELD)}}})
    monkeypatch.setattr(risk_api, "_with", None)
    monkeypatch.setattr(risk_api.feed, "feed", lambda *a: None)
    assert not risk_api.late_fills(st)                      # no book yet
    asyncio.run(risk_api._book(st, st.extras["risk"], NOW))
    assert not risk_api.late_fills(st)
    for n in (1, 2):                                        # the second one just like the first
        st.extras["positions"]["_fills_now"] = [fill(1, 6500, 20.0, 7)] * n
        assert risk_api.late_fills(st)
        asyncio.run(risk_api._book(st, st.extras["risk"], NOW))
    st.extras["positions"]["_fills_now"] = [fill(2, 6500, 20.0, 7)]
    assert risk_api.late_fills(st)
    asyncio.run(risk_api._book(st, st.extras["risk"], NOW))
    assert not risk_api.late_fills(st)                      # told once
    st.extras["positions"] |= {"_fills_now": [], "legs": held(*OTHER_HELD)[:1]}
    assert not risk_api.late_fills(st)                      # other holdings: that is a new reading's job (`moved`)


def test_a_closed_part_without_a_price_leaves_the_result_unknown_and_the_room_known():
    d = book(held((-1, 6500, 28.0), (1, 6300, 17.0), *OTHER_HELD), [fill(1, 6500, None, 5), fill(-1, 6300, 11.0, 5)])
    assert by_name(d)["A14 Feb"]["realized_missing"]                 # never counted from zero
    assert strikes(by_name(d)["A14 Feb"]) == [(6300.0, 1.0), (6500.0, -1.0)]


def test_go_no_go_says_what_to_record_after_the_close():
    todo = [{"account": "MGN", "what": "closed", "name": "A14 Feb", "today": True, "guess": False}]
    pos = lambda status, ghosts=(): {"result": {"recon": {"accounts": {"MGN": [{"actionable": True, "status": status}] * 4}, "ghost_trades": list(ghosts)}}}  # noqa: E731
    got = C.recon(pos("ONE_ONLY"), todo, True)
    assert (got["state"], got["value"]) == (C.OK, "1 to record after the close") and "closed A14 Feb" in got["sub"]
    for other in (C.recon(pos("ONE_ONLY"), todo, False), C.recon(pos("ONE_ONLY"), [{**todo[0], "today": False}], True), C.recon(pos("PRICE_MISMATCH"), todo, True), C.recon(pos("ONE_ONLY", [1]), todo, True)):
        assert other["state"] == C.WARN


def test_the_book_is_read_again_soon_after_a_trade_and_once(monkeypatch):
    marks = held(*OTHER_HELD)
    ex = {"positions": {"captured_at": "2026-12-29T15:20:00-05:00", "legs": marks}, "risk": {"captured_at": "2026-12-29T15:18:00-05:00", "_feed": {"marks": marks}}}
    st = SimpleNamespace(extras=ex)
    monkeypatch.setattr(risk_api, "_seen", None)
    assert not risk_api.moved(st)
    ex["positions"]["legs"] = marks[:2]
    assert risk_api._early(st)
    monkeypatch.setattr(risk_api, "_seen", risk_api._options(marks[:2]))
    assert risk_api.moved(st) and not risk_api._early(st)            # one the book can't take in doesn't make it read all day
    ex["positions"]["captured_at"] = "2026-12-29T15:17:00-05:00"      # older than the book: the book knows better
    assert not risk_api.moved(st)


def test_a_report_saved_after_the_close_is_taken_in_at_once(monkeypatch, tmp_path):
    """29 Dec 2026: he had recorded his trades, "IBKR ↔ ONE" said matched, and Limits still named the legs of the report before it."""
    import asyncio
    import os

    from trading_hub.api import positions as api
    marked = []
    st, told = SimpleNamespace(settings={}, fresh=SimpleNamespace(ok=lambda *a, now: marked.append(now)), extras={"risk": {"captured_at": "2026-12-29T21:04:00+00:00", "_feed": {"marks": []}}}), []
    monkeypatch.setattr(risk_api.feed, "feed", lambda s, res, now: told.append(now) or {"trades": [], "source": "x"})
    monkeypatch.setattr("trading_hub.snapshot.bump_input", lambda *a: None)
    asyncio.run(risk_api.retell(st))
    assert marked == told and told[0].isoformat() == "2026-12-29T16:04:00-05:00"        # the prices keep their own time: they don't turn fresh
    asyncio.run(risk_api.retell(SimpleNamespace(settings={}, extras={})))      # nothing read yet: nothing to tell
    assert len(told) == 1
    path = tmp_path / "one.xlsx"
    path.write_text("a")
    did, up = [], [True]

    async def check():
        did.append("read")
        if up[0] == "fails":
            raise RuntimeError("no answer")

    could = [False, True]

    async def again(_st):
        did.append("told")
        return could.pop(0)

    def turn():
        did.clear()
        try:
            asyncio.run(api._turn(st))
        except RuntimeError:
            pass
        return list(did)
    for k, v in (("_looked", None), ("_told", None), ("cycle_due", lambda: False), ("_ib", lambda s: up[0] or None), ("check_now", check)):
        monkeypatch.setattr(api, k, v)
    monkeypatch.setattr(risk_api, "retell", again)
    monkeypatch.setattr(api.one_reader, "find_default_csv", lambda dirs: str(path))
    assert turn() == ["read"] and turn() == []               # also the one that was there when the hub started
    os.utime(path, (1, 1))
    assert turn() == ["read"] and turn() == []
    # BUG-179: a report saved while TWS is closed was marked as seen and never read
    os.utime(path, (2, 2))
    up[0] = False
    assert turn() == ["told"] and turn() == ["told"] and turn() == []        # the book at once, from the last prices; again when the file couldn't be read
    up[0] = "fails"
    assert turn() == ["read"] and turn() == ["read"]         # and the comparison once TWS answers, however often it takes
    up[0] = True
    assert turn() == ["read"] and turn() == []


def test_a_blocked_account_gives_the_reason_that_blocks_it():
    """BUG-176: SMSF was closed to new trades for its bad day, and the card named an A14 id over the 7.5% rule, which only warns."""
    data = book(held((-2, 6500, 28.0), (2, 6300, 17.0), *OTHER_HELD))
    every = [{**t, "strategy": "A14"} for t in data["trades"]]
    a = limits.evaluate(every, data["margins"], gap.gap_grid(every, NOW), {"stress": .1, "id:A14": .1}, 5.0)[0]
    assert "worst case" in a["alerts"][0] and a["over"] and [x[:8] for x in a["stops"]] == ["a 5% day"]
    card = C.limits({"status": "ok", "accounts": [a]}, "MGN")
    assert card["blocks"] and card["sub"].startswith("a 5% day")
