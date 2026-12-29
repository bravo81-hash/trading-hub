"""29 Dec 2026, the reviews of PRs 189 and 191: orders on their way fill one by one (BUG-186, 187), and a thin TWS reading is never fresh (BUG-190)."""
import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from test_hedge_ticket import body, refused, shares
from test_stage import NOW, ON, con, fixed_clock  # noqa: F401  the fixtures
from test_stage_roll import FAR, LONG, NEAR, L, held

from trading_hub import state, tickets
from trading_hub.api import risk as api


def leg(qty, strike, expiry="20270115"):
    return {"qty": qty, "right": "C", "strike": float(strike), "expiry": expiry, "tradingClass": "SPY"}


def ticket(name, *combos, **kw):
    """Each of `combos` is (limit, legs): an order of its own."""
    return {"source": "stocks", "symbol": "SPY", "account": "SMSF", "name": name, "strategy": "x", "quantity": 1,
            "combos": [{"name": f"{name} {i}", "limit": lim, "legs": list(legs)} for i, (lim, *legs) in enumerate(combos)], **kw}


def own(n, *legs):
    s = shares("SPY", n)
    return {**s, "legs": [*s["legs"], *({"account": "SMSF", "underlying": "SPY", "secType": "OPT", **x} for x in legs)]}


def send(con, b, pos):  # noqa: F811
    t = tickets.create(con, ON, b, NOW, pos)
    return tickets.confirm(con, ON, t["id"], "SPY", True, NOW, pos)["id"]


def test_a_sale_and_a_purchase_in_two_orders_of_one_ticket_do_not_cover_each_other(con):  # noqa: F811
    """BUG-186: together they looked like a spread, so the call that leans on the shares was not seen."""
    pos = own(100)
    first = send(con, ticket("two orders", (-3.0, leg(-1, 700)), (2.0, leg(1, 690))), pos)
    assert "100 stand behind its 1 short call" in refused(con, body("SPY", -1, 670.0, 100, "SMSF"), pos)
    assert "1 short call with no long call or shares behind" in refused(con, ticket("one more", (-2.0, leg(-1, 720))), pos)
    tickets.cancel(con, first)
    send(con, ticket("one order", (1.0, leg(-1, 700), leg(1, 690))), pos)              # a real spread leans on nothing
    assert refused(con, body("SPY", -1, 670.0, 100, "SMSF"), pos) is None


def test_a_close_counts_the_calls_on_their_way_that_lean_on_the_same_shares(con):  # noqa: F811
    """BUG-187: 100 shares ended up behind two sold calls."""
    pos = own(100, leg(1, 690), leg(-1, 700))
    call = tickets.create(con, ON, ticket("covered call", (-1.0, leg(-1, 720))), NOW, pos)
    close = ticket("sell the long one", (-9.0, leg(-1, 690)), closing=True)
    waiting = tickets.create(con, ON, close, NOW, pos)["id"]                             # a new trade he hasn't confirmed can't hold up a close
    tickets.confirm(con, ON, call["id"], "SPY", True, NOW, pos)
    with pytest.raises(tickets.TicketError, match="would leave 1 short call with no long call or shares behind"):
        tickets.confirm(con, ON, waiting, "SPY", True, NOW, pos)
    tickets.cancel(con, waiting)
    assert refused(con, ticket("both at once", (-2.0, leg(-1, 690), leg(1, 700)), closing=True), pos) is None


def test_a_spread_being_closed_as_one_order_leaves_the_shares_free(con):  # noqa: F811
    pos = own(100, leg(1, 690), leg(-1, 700))
    send(con, ticket("close", (-2.0, leg(-1, 690), leg(1, 700)), closing=True), pos)
    assert refused(con, body("SPY", -1, 670.0, 100, "SMSF"), pos) is None


def on_way(i, *legs, order=0, closing=False, rolling=False, status="confirmed"):
    return {"id": i, "status": status, "symbol": "XYZ", "source": "stocks", "closing": closing, "rolling": rolling,
            "legs": [{**x, "order": order, "left": float(abs(x["qty"]))} for x in legs]}


def test_a_roll_does_not_lean_on_a_call_another_ticket_sells():
    """BUG-187: the far call that the new short needs was on its way out."""
    pos, roll = held(L(1, 85, FAR), L(1, 90, LONG), L(-1, 102, NEAR)), [{"legs": [{**L(1, 102, NEAR), "off": True}, L(-1, 105, "20270219")]}]
    assert tickets.roll_check(ON, "MGN", "XYZ", roll, 1, pos, [])["rolling"]
    with pytest.raises(tickets.TicketError, match="no long call behind it"):
        tickets.roll_check(ON, "MGN", "XYZ", roll, 1, pos, [on_way(7, L(-1, 90, LONG), closing=True)])


def test_every_mix_of_filled_and_not_is_tried_and_many_orders_still_get_an_answer():
    pos = held(L(2, 85, LONG))
    sell_one = [{"legs": [L(-1, 110, FAR)]}]
    out = [on_way(i, L(-1, 85, LONG), closing=True) for i in (1, 2)]
    assert tickets.bare_calls(ON, "MGN", "XYZ", sell_one, 1, pos, out[:1]) is None                                   # one of the two is left
    assert tickets.bare_calls(ON, "MGN", "XYZ", sell_one, 1, pos, out)[1].startswith("1 short call with no long call")
    many = [on_way(i, L(1, 60 + i, LONG)) for i in range(3, 12)]
    assert tickets.bare_calls(ON, "MGN", "XYZ", sell_one, 1, pos, [*out, *many])[1].startswith("1 short call")         # bought calls may never fill
    chk = NS(held=[])
    assert len(tickets._outcomes(chk.held, many[:6], "XYZ")) == 64 and len(tickets._outcomes(chk.held, many, "XYZ")) == 2


# ---------------------------------------------------------------- BUG-190
def reading(minute, n, of=30):
    return {"captured_at": f"2026-12-28T20:{minute:02d}:00+00:00", "_feed": {"marks": [{"spot": 1.0 if i < n else None} for i in range(of)]}}


def run(monkeypatch, *readings):
    """What each reading in turn does: (the one shown after it, the sources last said to be failed)."""
    said, out, left = {}, [], list(readings)
    st = NS(extras={}, settings={}, con=None, lock=None, tws=NS(ib=object(), status=NS(connected=True, last_error=None)),
            fresh=NS(failed=lambda k, why, **kw: said.update({k: why}), ok=lambda k, *a, **kw: said.pop(k, None)))

    async def cycle(*a):
        return left.pop(0)
    monkeypatch.setattr(state, "get", lambda: st)
    monkeypatch.setattr(api.service, "run_cycle", cycle)
    monkeypatch.setattr(api, "_busy", asyncio.Lock())
    monkeypatch.setattr(api.feed, "feed", lambda st, *a: (st.fresh.ok("risk_marks"), {"trades": []})[1])
    monkeypatch.setattr(api.review_store, "from_state", lambda st: None)
    monkeypatch.setattr(api.journal, "snapshot_open", lambda *a: None)
    monkeypatch.setattr(api.marks, "save", lambda *a: None)
    monkeypatch.setattr(api.extremes, "save", lambda *a: None)
    from trading_hub import snapshot
    monkeypatch.setattr(snapshot, "bump_input", lambda *a: None)
    for _ in readings:
        try:
            asyncio.run(api.check_now())
        except api.Thin:
            pass
        out.append((sum(m["spot"] is not None for m in st.extras["risk"]["_feed"]["marks"]) if st.extras.get("risk") else None, set(said)))
    return out


BOTH = {"ibkr_risk", "risk_marks"}


def test_a_feed_that_dies_bit_by_bit_is_held_against_the_fullest_reading(monkeypatch):
    """30 prices, 16, 8, 4: each was at least half of the one before, so all were taken as fresh."""
    got = run(monkeypatch, reading(0, 30), reading(5, 16), reading(10, 8), reading(14, 4), reading(16, 4), reading(17, 30))
    assert got == [(30, set()), (16, set()), (16, BOTH), (16, BOTH), (16, BOTH), (30, set())]


def test_after_a_quarter_of_an_hour_a_thin_one_is_shown_but_never_as_fresh(monkeypatch):
    assert run(monkeypatch, reading(0, 30), reading(16, 1), reading(18, 1), reading(20, 30)) == [(30, set()), (1, BOTH), (1, BOTH), (30, set())]


def test_the_first_reading_after_a_start_is_shown_but_not_as_fresh_when_it_is_thin(monkeypatch):
    assert run(monkeypatch, reading(0, 14), reading(1, 15)) == [(14, BOTH), (15, set())]
    assert run(monkeypatch, {**reading(0, 0), "_feed": {"marks": []}}) == [(0, set())]       # nothing held is no thin reading


def test_a_new_one_report_does_not_make_a_thin_reading_fresh(monkeypatch):
    said = {}
    st = NS(extras={"risk": reading(0, 10)}, fresh=NS(failed=lambda k, why, **kw: said.update({k: why}), ok=lambda k, *a, **kw: said.pop(k, None)))
    monkeypatch.setattr(api.feed, "feed", lambda st, *a: (st.fresh.ok("risk_marks"), {"trades": []})[1])
    from trading_hub import snapshot
    monkeypatch.setattr(snapshot, "bump_input", lambda *a: None)
    asyncio.run(api.retell(st))
    assert "only 10 of 30" in said["risk_marks"]


def test_the_note_on_the_fullest_reading_stays_inside():
    assert "_best" not in json.dumps(api.service.public({"a": 1, "_best": {"share": 1.0}}))
