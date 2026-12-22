"""21 Dec 2026: TWS reported SMSF's half of two advisor RUT butterflies but not the margin account's."""
import itertools
import unittest
from datetime import datetime, timezone

from trading_hub.positions import flex_export

NOW = datetime(2026, 12, 21, 21, 9, tzinfo=timezone.utc)
_ids = itertools.count(1)


def fill(acct, side, shares, price, strike, t="2026-12-21 20:59:31+00:00"):
    return {"account": acct, "execId": f"e.{next(_ids)}.02.01", "side": side, "shares": shares, "price": price,
            "time": t, "secType": "OPT", "underlying": "RUT", "tradingClass": "RUTW", "expiry": "20270205",
            "strike": strike, "right": "P", "multiplier": 100.0, "commission": 0.8 * shares}


def key(acct, strike):
    return flex_export._key_text((acct, "RUTW", "20270205", strike, "P"))


MASTER = [("BOT", 2.0, 32.18), ("BOT", 1.0, 32.07), ("BOT", 1.0, 32.07)]


def allocate(client_fills, positions, master=MASTER):
    fills = [fill("F1", side, n, px, 2610.0) for side, n, px in master] + client_fills
    return flex_export.allocate_advisor_fills(fills, {}, positions)


class PartialAllocationTests(unittest.TestCase):
    def test_missing_client_gets_the_remainder_at_average_price(self):
        out = allocate([fill("U1", "BOT", 2.0, 32.125, 2610.0)], {key("U1", 2610.0): 2.0, key("U2", 2610.0): 2.0})
        self.assertEqual(sorted((f["account"], f["shares"], f["price"]) for f in out),
                         [("U1", 2.0, 32.125), ("U2", 2.0, 32.125)])
        u2 = next(f for f in out if f["account"] == "U2")
        self.assertAlmostEqual(u2["commission"], 1.6)
        self.assertEqual(u2["allocated_from"], "F1")

    def test_one_lot_partials_split_at_average_price_when_no_client_is_reported(self):
        out = allocate([], {key("U1", 2610.0): 2.0, key("U2", 2610.0): 2.0})
        self.assertEqual(sorted((f["account"], f["shares"], f["price"]) for f in out),
                         [("U1", 2.0, 32.125), ("U2", 2.0, 32.125)])

    def test_kept_on_master_when_positions_do_not_match_the_remainder(self):
        out = allocate([fill("U1", "BOT", 2.0, 32.125, 2610.0)], {key("U1", 2610.0): 2.0, key("U2", 2610.0): 1.0})
        self.assertEqual({f["account"] for f in out}, {"F1", "U1"})

    def test_unrelated_client_trade_is_not_taken_for_an_allocation(self):
        out = allocate([fill("U1", "BOT", 2.0, 40.0, 2610.0)], {key("U1", 2610.0): 2.0, key("U2", 2610.0): 2.0})
        self.assertEqual({f["account"] for f in out}, {"F1", "U1"})

    def test_late_client_copy_replaces_the_derived_row(self):
        out = allocate([fill("U1", "BOT", 2.0, 32.125, 2610.0), fill("U2", "BOT", 2.0, 32.125, 2610.0)],
                       {key("U1", 2610.0): 2.0, key("U2", 2610.0): 2.0})
        self.assertEqual(sorted(f["account"] for f in out), ["U1", "U2"])
        self.assertFalse(any(f.get("allocated_from") for f in out))

    def test_two_masters_on_one_contract_never_claim_the_same_shares(self):
        """Nothing says which client belongs to which master: both stay on the masters, flagged as incomplete."""
        fills = [fill("F1", "BOT", 2.0, 32.0, 2610.0), fill("F2", "BOT", 2.0, 32.0, 2610.0)]
        for pos in ({key("U1", 2610.0): 2.0}, {key("U1", 2610.0): 2.0, key("U2", 2610.0): 2.0}):
            out = flex_export.allocate_advisor_fills(fills, {}, pos)
            self.assertEqual(sorted((f["account"], f["shares"]) for f in out), [("F1", 2.0), ("F2", 2.0)])

    def test_two_masters_on_opposite_sides_are_told_apart(self):
        fills = [fill("F1", "BOT", 2.0, 32.0, 2610.0), fill("F2", "SLD", 1.0, 33.0, 2610.0)]
        out = flex_export.allocate_advisor_fills(fills, {}, {key("U1", 2610.0): 2.0, key("U2", 2610.0): -1.0})
        self.assertEqual(sorted((f["account"], f["side"], f["shares"]) for f in out), [("U1", "BOT", 2.0), ("U2", "SLD", 1.0)])

    def test_a_sale_is_split_between_three_clients(self):
        fills = [fill("F1", "SLD", 6.0, 32.0, 2610.0)]
        out = flex_export.allocate_advisor_fills(fills, {}, {key("U1", 2610.0): -1.0, key("U2", 2610.0): -2.0, key("U3", 2610.0): -3.0})
        self.assertEqual(sorted((f["account"], f["side"], f["shares"]) for f in out), [("U1", "SLD", 1.0), ("U2", "SLD", 2.0), ("U3", "SLD", 3.0)])


if __name__ == "__main__":
    unittest.main()
