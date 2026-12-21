"""Leg clash (A13) before the old FLY app retires: "All" checks every account, and Stage refuses a clash on the server."""
from datetime import datetime

import pytest

from trading_hub import tickets
from trading_hub.core import clock, db
from trading_hub.index import conflicts
from trading_hub.index import service as S

NOW = datetime(2026, 12, 2, 15, 0, tzinfo=clock.ET)
ON = {"staging": {"enabled": True}, "accounts": {"MGN": "DU1234567"}}


def held(account, qty=-2, strike=6575, right="P"):
    return {"account": account, "tradingClass": "SPX", "underlying": "SPX", "right": right, "strike": strike,
            "expiry": "20270115", "qty": qty}


POS = {"legs": [held("MGN", qty=1, strike=7000), held("SMSF", qty=2), held("Borg", qty=1, strike=6300)]}


def body(account="MGN", qty=-2):
    legs = [{"qty": 1, "right": "P", "strike": 6725, "expiry": "20270115", "tradingClass": "SPX"},
            {"qty": qty, "right": "P", "strike": 6575, "expiry": "20270115", "tradingClass": "SPX"},
            {"qty": 1, "right": "P", "strike": 6375, "expiry": "20270115", "tradingClass": "SPX"}]
    return {"source": "index", "symbol": "SPX", "account": account, "name": "BWB", "strategy": "fly", "quantity": 1,
            "combos": [{"name": "Put fly", "legs": legs, "limit": 5.2}]}


@pytest.fixture
def con():
    c = db.open_db(":memory:")
    yield c
    c.close()


def test_all_or_nothing_picked_checks_every_account():
    for a in (None, "", "All", "ALL", "all"):
        assert S.clash_scope(a) is None
    assert S.clash_scope("smsf") == "SMSF"
    every = conflicts.position_check(POS, {}, S.clash_scope("All"), "SPX")
    assert every.status == "live" and every.scope == "all accounts"
    assert sorted(h.account for h in every.held) == ["Borg", "MGN", "SMSF"]
    # the alias match ignores case: "BORG" from the picker still finds the "Borg" legs
    assert [h.account for h in conflicts.position_check(POS, {}, "BORG", "SPX").held] == ["Borg"]


def test_a_clash_in_another_account_shows_when_all_is_picked():
    legs = body()["combos"][0]["legs"]
    in_all = conflicts.find_conflicts(legs, conflicts.position_check(POS, {}, None, "SPX"))
    assert any(c.blocking and "SMSF" in c.held for c in in_all)   # short 6575P vs the SMSF's long 2
    assert not conflicts.find_conflicts(legs, conflicts.position_check(POS, {}, "MGN", "SPX"))


def test_stage_refuses_a_clashing_ticket(con):
    with pytest.raises(tickets.TicketError, match="leg clash"):
        tickets.create(con, ON, body(account="SMSF"), NOW, positions=POS)
    with pytest.raises(tickets.TicketError, match="avoid list"):
        tickets.create(con, {**ON, "index": {"avoid": ["SPX 20270115 6725P"]}}, body(), NOW, positions={"legs": []})
    assert not con.execute("SELECT COUNT(*) FROM stage_tickets").fetchone()[0]


def test_stage_takes_a_clean_ticket_and_says_what_it_checked(con):
    t = tickets.create(con, ON, body(), NOW, positions=POS)       # MGN holds nothing on these legs
    assert t["status"] == "new" and t["clash_check"]["status"] == "live" and t["clash_check"]["scope"] == "account MGN"
    same = tickets.create(con, ON, body(account="SMSF", qty=2) | {"combos": [{"name": "x", "limit": 1.0, "legs": [
        {"qty": 1, "right": "P", "strike": 6575, "expiry": "20270115", "tradingClass": "SPX"}]}]}, NOW, positions=POS)
    assert same["clash_check"]["flags"]                            # adding to the same side is a flag, not a block
    # no positions read: shown as not checked, never as "no clash"
    t2 = tickets.create(con, ON, body(), NOW)
    assert t2["clash_check"]["status"] == "not_checked"


def test_held_monthlies_match_although_tws_dates_them_the_thursday_before():
    """22 Dec 2026: TWS lists the 15 Jan SPX monthly as 20270114, so the check never matched a held monthly."""
    pos = {"legs": [{**held("MGN", qty=1), "expiry": "20270114"},
                    {**held("MGN", qty=1, strike=6000), "expiry": "20270114", "tradingClass": "SPXW"}]}
    chk = conflicts.position_check(pos, {}, "MGN", "SPX")
    assert [h.expiry for h in chk.held] == ["20270115", "20270114"]      # a Thursday SPXW weekly stays where it is
    legs = body()["combos"][0]["legs"]
    assert any(c.blocking for c in conflicts.find_conflicts(legs, chk))
    assert conflicts.settle_expiry("SPX", "2027-01-16") == "20270115" and conflicts.settle_expiry("AVGO", "20270114") == "20270114"
