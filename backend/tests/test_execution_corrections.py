"""IBKR execution corrections: a later execId version replaces the original.

Ported from TWS Matcher tests/test_execution_corrections.py. The journal is
passed in and returned instead of a file. The three advisor tests failed in TM
since ~27 Nov (BUG-1); they pass here because the journal age now uses ``now``.
"""
import unittest
from datetime import datetime, timezone

from trading_hub.positions import canonical as eng
from trading_hub.positions import flex_export


def fill(exec_id, side="BOT", shares=1.0, account="U1", strike=7590.0,
         time="2026-10-07 19:36:56+00:00"):
    return {"account": account, "execId": exec_id, "side": side, "shares": shares,
            "price": 6.62, "time": time, "orderId": 7, "secType": "OPT",
            "underlying": "SPX", "tradingClass": "SPX", "expiry": "20261015",
            "strike": strike, "right": "P", "multiplier": 100.0, "conId": 1}


class ExecutionCorrectionTests(unittest.TestCase):
    def test_zero_share_correction_cancels_the_original(self):
        effective, cancelled = eng.apply_execution_corrections([
            fill("a.b.03.01"),
            fill("a.b.03.02", shares=0.0, time="2026-10-07 20:19:35+00:00"),
            fill("c.d.01.01", side="SLD")])
        self.assertEqual([f["execId"] for f in effective], ["c.d.01.01"])
        self.assertEqual(len(cancelled), 1)
        self.assertEqual(cancelled[0]["execId"], "a.b.03.01")
        self.assertEqual(cancelled[0]["shares"], 1.0)
        self.assertEqual(cancelled[0]["cancelled_at"], "2026-10-07 20:19:35+00:00")

    def test_non_zero_correction_replaces_without_double_counting(self):
        effective, cancelled = eng.apply_execution_corrections([
            fill("a.b.03.01", shares=2.0), fill("a.b.03.02", shares=1.0)])
        self.assertEqual([(f["execId"], f["shares"]) for f in effective],
                         [("a.b.03.02", 1.0)])
        self.assertEqual(cancelled, [])

    def test_correction_seen_only_without_original_is_still_cancelled(self):
        effective, cancelled = eng.apply_execution_corrections(
            [fill("a.b.03.02", shares=0.0)])
        self.assertEqual(effective, [])
        self.assertEqual(len(cancelled), 1)

    def test_same_exec_prefix_in_other_account_is_independent(self):
        effective, _ = eng.apply_execution_corrections(
            [fill("a.b.03.01", account="U1"), fill("a.b.03.02", account="U2", shares=0)])
        self.assertEqual([f["account"] for f in effective], ["U1"])

    def test_journal_drops_busted_trade_from_import_and_completeness(self):
        # Position never changed: the 19:36 order was busted at 20:19.
        legs = [{"account": "U1", "secType": "OPT", "tradingClass": "SPX",
                 "expiry": "20261015", "strike": 7590.0, "right": "P", "qty": 1.0}]
        now = datetime(2026, 10, 7, 20, 30, tzinfo=timezone.utc)
        first = {"captured_at": now.isoformat(), "legs": legs,
                 "managed_accounts": ["U1"], "fills_today": [fill("a.b.03.01")]}
        _, _, journal = flex_export.update_execution_journal(
            {**first, "legs": [{**legs[0], "qty": 2.0}]}, None, now)
        # TWS now only reports the correction; the original is in the journal.
        snap, completeness, _ = flex_export.update_execution_journal(
            {**first, "fills_today": [fill("a.b.03.02", shares=0.0,
                                            time="2026-10-07 20:19:35+00:00")]},
            journal, now)
        self.assertEqual(snap["fills_today"], [])
        self.assertEqual([f["execId"] for f in snap["cancelled_fills"]], ["a.b.03.01"])
        self.assertEqual(completeness["U1"]["status"], flex_export.COMPLETE)

    def _advisor_journal(self, client_qty, client_fills=()):
        """F1 sells 8 and buys 4; positions land in client accounts U1/U2."""
        now = datetime(2026, 11, 20, 21, 9, tzinfo=timezone.utc)
        t = "2026-11-20 20:48:16+00:00"
        master = [
            {**fill("x.y.02.01", "BOT", 4.0, "F1", 6450.0, t), "commission": 5.4},
            {**fill("x.y.03.01", "SLD", 8.0, "F1", 6400.0, t), "commission": 10.8},
        ] + list(client_fills)
        legs = [{"account": acct, "secType": "OPT", "tradingClass": "SPX",
                 "expiry": "20261015", "strike": strike, "right": "P", "qty": q}
                for acct, (buy, sell) in client_qty.items()
                for strike, q in ((6450.0, buy), (6400.0, sell))]
        journal = {
            "version": flex_export.JOURNAL_VERSION, "trade_date": "2026-11-19",
            "updated_at": now.isoformat(),
            # an unrelated account, so the clients start the day flat
            "positions": {flex_export._key_text(
                ("U9", "SPX", "20261015", 1.0, "P")): 1.0}}
        snap, completeness, _ = flex_export.update_execution_journal(
            {"captured_at": now.isoformat(), "legs": legs,
             "managed_accounts": ["F1", "U1", "U2"], "fills_today": master},
            journal, now)
        return snap, completeness

    def test_advisor_master_fills_split_across_client_accounts(self):
        snap, completeness = self._advisor_journal(
            {"U1": (2.0, -4.0), "U2": (2.0, -4.0)})
        rows = sorted((f["account"], f["strike"], f["side"], f["shares"],
                       round(f["commission"], 2), f["allocated_from"])
                      for f in snap["fills_today"])
        self.assertEqual(rows, [
            ("U1", 6400.0, "SLD", 4.0, 5.4, "F1"), ("U1", 6450.0, "BOT", 2.0, 2.7, "F1"),
            ("U2", 6400.0, "SLD", 4.0, 5.4, "F1"), ("U2", 6450.0, "BOT", 2.0, 2.7, "F1")])
        self.assertEqual([completeness[a]["status"] for a in ("F1", "U1", "U2")],
                         [flex_export.COMPLETE] * 3)
        by_acct, _ = flex_export.generate(snap)
        self.assertEqual(sorted(by_acct), ["U1", "U2"])

    def test_advisor_master_copy_dropped_once_client_allocations_arrive(self):
        t = "2026-11-20 20:48:17+00:00"
        clients = [fill(f"c.{acct}.{n}.01", side, qty, acct, strike, t)
                   for acct in ("U1", "U2")
                   for n, (side, qty, strike) in enumerate(
                       (("BOT", 2.0, 6450.0), ("SLD", 4.0, 6400.0)))]
        snap, completeness = self._advisor_journal(
            {"U1": (2.0, -4.0), "U2": (2.0, -4.0)}, clients)
        self.assertEqual(sorted(f["execId"] for f in snap["fills_today"]),
                         sorted(f["execId"] for f in clients))
        self.assertEqual([completeness[a]["status"] for a in ("F1", "U1", "U2")],
                         [flex_export.COMPLETE] * 3)

    def test_advisor_fills_stay_on_master_when_positions_do_not_add_up(self):
        snap, completeness = self._advisor_journal(
            {"U1": (2.0, -4.0), "U2": (1.0, -4.0)})
        self.assertEqual({f["account"] for f in snap["fills_today"]
                          if f["strike"] == 6450.0}, {"F1"})
        self.assertEqual(completeness["F1"]["status"],
                         flex_export.POSSIBLY_INCOMPLETE)

    def test_unlabelled_execution_time_is_detected(self):
        import ib_async.decoder as decoder
        eng.take_unlabelled_exec_time_count()
        decoder.parseIBDatetime("20261007 14:59:57 US/Central")
        self.assertEqual(eng.take_unlabelled_exec_time_count(), 0)
        decoder.parseIBDatetime("20261007 19:27:54")
        self.assertEqual(eng.take_unlabelled_exec_time_count(), 1)
        self.assertEqual(eng.take_unlabelled_exec_time_count(), 0)


if __name__ == "__main__":
    unittest.main()
