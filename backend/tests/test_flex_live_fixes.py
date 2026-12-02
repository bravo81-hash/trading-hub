"""Fixes from the live TWS Matcher (2 Dec) found in Grok's diff on #8."""
from trading_hub.positions import flex_export


def fill(exec_id, acct, side, shares, price, t, strike=2500.0):
    return {"account": acct, "execId": exec_id, "side": side, "shares": shares, "price": price,
            "time": t, "secType": "OPT", "underlying": "RUT", "tradingClass": "RUT",
            "expiry": "20261218", "strike": strike, "right": "P", "multiplier": 100.0, "commission": -1.0}


def test_master_copy_dropped_when_clients_rebooked_at_average_price():
    """1 Dec RUT butterfly: master 19.13/19.14/19.15, clients re-booked at 19.13875 later in the day."""
    t0, t1 = "2026-12-01 15:00:00+00:00", "2026-12-01 21:30:00+00:00"
    master = [fill("m.1.01", "F1", "BOT", 2.0, 19.13, t0), fill("m.2.01", "F1", "BOT", 1.0, 19.14, t0),
              fill("m.3.01", "F1", "BOT", 1.0, 19.15, t0)]
    clients = [fill("c.1.01", "U1", "BOT", 2.0, 19.13875, t1), fill("c.2.01", "U2", "BOT", 2.0, 19.13875, t1)]
    out = flex_export.allocate_advisor_fills(master + clients, {}, {})
    assert sorted(f["execId"] for f in out) == ["c.1.01", "c.2.01"]


def test_master_kept_when_clients_do_not_add_up():
    t = "2026-12-01 15:00:00+00:00"
    master = [fill("m.1.01", "F1", "BOT", 4.0, 19.13, t)]
    clients = [fill("c.1.01", "U1", "BOT", 2.0, 19.13, t)]
    others, left = flex_export.drop_covered_master_fills(clients, master)
    assert left == master


def test_unrelated_client_trade_of_same_size_does_not_hide_the_master():
    """Codex on #9: same contract, side and size, but a different price, or earlier than the master."""
    t0, t1 = "2026-12-01 15:00:00+00:00", "2026-12-01 14:00:00+00:00"
    master = [fill("m.1.01", "F1", "BOT", 2.0, 19.13, t0)]
    other_price = [fill("c.1.01", "U1", "BOT", 2.0, 21.50, t0)]
    assert flex_export.drop_covered_master_fills(other_price, master)[1] == master
    earlier = [fill("c.1.01", "U1", "BOT", 2.0, 19.13, t1)]
    assert flex_export.drop_covered_master_fills(earlier, master)[1] == master


def test_master_dropped_when_clients_over_cover_it():
    """Grok on #9: live TM drops the master when clients cover at least its shares."""
    t0, t1 = "2026-12-01 15:00:00+00:00", "2026-12-01 21:30:00+00:00"
    master = [fill("m.1.01", "F1", "BOT", 2.0, 19.13, t0), fill("m.2.01", "F1", "BOT", 2.0, 19.15, t0)]
    clients = [fill("c.1.01", "U1", "BOT", 2.0, 19.13, t0), fill("c.2.01", "U2", "BOT", 2.0, 19.15, t0),
               fill("c.3.01", "U1", "BOT", 2.0, 19.14, t1)]
    assert flex_export.drop_covered_master_fills(clients, master)[1] == []


def test_unrelated_extra_client_fill_does_not_count_towards_cover():
    t0 = "2026-12-01 15:00:00+00:00"
    master = [fill("m.1.01", "F1", "BOT", 4.0, 19.13, t0)]
    clients = [fill("c.1.01", "U1", "BOT", 2.0, 19.13, t0), fill("c.2.01", "U2", "BOT", 2.0, 25.00, t0)]
    assert flex_export.drop_covered_master_fills(clients, master)[1] == master


def test_import_row_keeps_full_precision():
    row = flex_export.fill_to_row({**fill("c", "U1", "BOT", 3.0, 19.13875, "2026-12-01 15:00:00+00:00"),
                                   "commission": -2.345678})
    _, _, _, _, qty, price, comm, _, net = row
    assert (qty, price, comm) == ("3", "19.13875", "-2.345678")
    assert net == "-5743.97"  # -(3 * 19.13875 * 100) - 2.345678 = -5743.970678
    assert flex_export._num(12345.67, 2) == "12345.67"
    assert flex_export._num(-0.0000001) == "0"
