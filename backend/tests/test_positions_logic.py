"""Ported from TWS Matcher tests/test_logic.py (reconciliation, ONE reader,
settlement, snapshot freshness, Flex completeness). Assertions unchanged except
where the port changed an interface: the execution journal is passed in and
returned instead of a file, settlement prints are fetched async and cached in
SQLite, and the file-housekeeping tests are gone with the files themselves.
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

from trading_hub.positions import flex_export, one_reader, reconcile, snapshots
from trading_hub.positions import settlement as market_metrics


def option(account="A14+HV7", *, qty=1.0, price=10.0):
    return {
        "account": account,
        "secType": "OPT",
        "underlying": "SPX",
        "tradingClass": "SPXW",
        "expiry": "20260807",
        "strike": 7400.0,
        "right": "P",
        "qty": qty,
        "avg_price": price,
    }


def one_leg(account="SMSF", **over):
    """A raw ONE report leg, as read_summary_report() emits it."""
    return {
        "account": account, "trade_id": "1", "underlying": "SPX",
        "tradingClass": "SPXW", "expiry": "20260808", "expiry_listed": "20260807",
        "strike": 7400.0, "right": "P", "multiplier": 100.0, "qty": -1.0,
        "open_price": 10.0, "is_open": True, "is_expired": False,
        "unsettled_in_one": False, "trade_name": None,
        **over,
    }


def trade_row(account="SMSF", *, trade_id="1", name="A Trade",
              margin=1000.0, status="Open"):
    """A TRADE summary row, as parse_trade_row() emits it."""
    return {
        "account": account, "trade_id": trade_id, "trade_name": name,
        "status": status, "underlying": "SPX", "expiration": "20260807",
        "open_date": "8/08/2026 6:11 AM", "margin": margin,
        "has_margin_column": True,
    }


def config():
    return {
        "account_map": {"A14+HV7": "U1"},
        "ignore_one_accounts": [],
        "one_export_dirs": [r"Z:\tws-matcher-test-no-files"],
        "tolerances": {
            "price_abs": 0.05,
            "price_pct": 0.005,
            "expiry_days": 1,
        },
    }


class SnapshotFreshnessTests(unittest.TestCase):
    """The on-disk snapshots are a moment frozen in a file. Every CLI entry
    point reads them, and flex_export turns the IBKR one into a ONE import, so
    an old file has to be refused rather than reported on."""

    def path(self, name="canonical_positions.json"):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(d, ignore_errors=True))
        return os.path.join(d, name)

    @staticmethod
    def snap(minutes_old):
        stamp = datetime.now(timezone.utc) - timedelta(minutes=minutes_old)
        return {"captured_at": stamp.isoformat(), "legs": [{"x": 1}]}

    def write(self, path, data):
        snapshots.write_json_atomic(path, data)
        return path

    def test_fresh_snapshot_loads(self):
        p = self.write(self.path(), self.snap(2))
        self.assertEqual(len(snapshots.load_snapshot(p)["legs"]), 1)

    def test_stale_snapshot_is_refused_and_says_how_old(self):
        p = self.write(self.path(), self.snap(60 * 24 * 76))
        with self.assertRaises(snapshots.StaleSnapshotError) as cm:
            snapshots.load_snapshot(p)
        msg = str(cm.exception)
        self.assertIn("76.0 days old", msg)
        self.assertIn("--stale-ok", msg)

    def test_stale_snapshot_loads_when_explicitly_allowed(self):
        p = self.write(self.path(), self.snap(60 * 24 * 76))
        self.assertEqual(len(snapshots.load_snapshot(p, allow_stale=True)["legs"]), 1)

    def test_snapshot_without_a_timestamp_fails_closed(self):
        """Unable to prove it is fresh is not the same as fresh."""
        p = self.write(self.path(), {"legs": []})
        with self.assertRaises(snapshots.StaleSnapshotError):
            snapshots.load_snapshot(p)

    def test_unparseable_timestamp_fails_closed(self):
        p = self.write(self.path(), {"captured_at": "last Tuesday", "legs": []})
        with self.assertRaises(snapshots.StaleSnapshotError):
            snapshots.load_snapshot(p)

    def test_naive_timestamp_is_read_as_utc(self):
        stamp = (datetime.now(timezone.utc) - timedelta(minutes=3)).replace(tzinfo=None)
        p = self.write(self.path(), {"captured_at": stamp.isoformat(), "legs": []})
        self.assertIsNotNone(snapshots.load_snapshot(p))

    def test_missing_file_returns_the_default_when_one_is_offered(self):
        p = os.path.join(tempfile.mkdtemp(), "nope.json")
        self.assertEqual(snapshots.load_snapshot(p, default={"legs": []}), {"legs": []})

    def test_missing_file_raises_when_no_default(self):
        p = os.path.join(tempfile.mkdtemp(), "nope.json")
        with self.assertRaises(snapshots.StaleSnapshotError):
            snapshots.load_snapshot(p)

    def test_atomic_write_replaces_content_and_leaves_no_temp_files(self):
        p = self.write(self.path(), {"captured_at": "x", "v": 1})
        snapshots.write_json_atomic(p, {"captured_at": "y", "v": 2})
        with open(p) as fh:
            self.assertEqual(json.load(fh)["v"], 2)
        leftovers = [f for f in os.listdir(os.path.dirname(p)) if f.startswith(".tmp-")]
        self.assertEqual(leftovers, [])

    def test_atomic_write_serialises_datetimes_like_the_old_writer(self):
        p = self.path()
        snapshots.write_json_atomic(p, {"captured_at": datetime(2026, 9, 8)})
        with open(p) as fh:
            self.assertIn("2026-09-08", json.load(fh)["captured_at"])


class ExpirySettlementTests(unittest.TestCase):
    """Pricing an expired-but-unsettled ONE trade against the print that
    actually settled it, instead of assuming the legs expired worthless."""

    RUT_AUG31 = {("RUT", "20260831"): {
        "open": 2967.43, "high": 2967.43, "low": 2944.34, "close": 2956.45,
        "bar_date": "20260831", "provisional": False}}

    @staticmethod
    def leg(strike, qty, price, right="P", klass="RUTW"):
        return {"tradingClass": klass, "expiry": "20260831", "strike": strike,
                "right": right, "qty": qty, "open_price": price,
                "multiplier": 100.0}

    @staticmethod
    def trade(legs, underlying="RUT", expiry="20260831"):
        pnl = round(sum(-l["qty"] * l["open_price"] * l["multiplier"]
                        for l in legs), 2)
        return {"account": "SMSF", "trade_id": "155", "trade_name": "31 AUG",
                "underlying": underlying, "expiry": expiry,
                "pnl_if_worthless": pnl, "legs": legs}

    def condor(self):
        return self.trade([self.leg(2995.0, 2, 8.41),
                           self.leg(3000.0, -2, 28.805),
                           self.leg(3005.0, -2, 11.35),
                           self.leg(3010.0, 2, 21.39)])

    def test_deep_itm_legs_settle_at_intrinsic_not_zero(self):
        """The 31 Aug RUT trade: RUT printed 2956.45, below all four strikes,
        so every leg was cash settled at intrinsic. Zero would be the wrong
        number to type into ONE even though a balanced condor's intrinsics
        cancel and the trade P&L happens to land in the same place."""
        [t] = one_reader.apply_settlement([self.condor()], self.RUT_AUG31)
        self.assertEqual([l["settle_price"] for l in t["legs"]],
                         [38.55, 43.55, 48.55, 53.55])
        self.assertTrue(all(l["itm"] for l in t["legs"]))
        self.assertEqual(t["net_settlement"], 0.0)
        self.assertAlmostEqual(t["pnl_settled"], t["pnl_if_worthless"], 2)
        self.assertEqual(t["settlement"]["basis"], "close")
        self.assertFalse(t["settlement"]["approximate"])
        self.assertTrue(t["settlement"]["cash_settled"])

    def test_print_inside_the_structure_moves_the_realised_pnl(self):
        """Where assuming worthless actually costs money: settle at 3002 and
        the long 3010 wing alone is worth 8 points the trade never books."""
        closes = {("RUT", "20260831"): {"close": 3002.0, "open": 3002.0,
                                        "bar_date": "20260831",
                                        "provisional": False}}
        [t] = one_reader.apply_settlement([self.condor()], closes)
        self.assertEqual([l["settle_price"] for l in t["legs"]],
                         [0.0, 0.0, 3.0, 8.0])
        self.assertEqual(t["net_settlement"], 1000.0)
        self.assertAlmostEqual(t["pnl_settled"] - t["pnl_if_worthless"],
                               1000.0, 2)

    def test_all_out_of_the_money_agrees_with_the_worthless_case(self):
        closes = {("RUT", "20260831"): {"close": 3100.0, "open": 3100.0,
                                        "bar_date": "20260831",
                                        "provisional": False}}
        [t] = one_reader.apply_settlement([self.condor()], closes)
        self.assertEqual({l["settle_price"] for l in t["legs"]}, {0.0})
        self.assertEqual(t["settlement"]["itm_legs"], 0)
        self.assertAlmostEqual(t["pnl_settled"], t["pnl_if_worthless"], 2)

    def test_am_settled_monthly_prices_off_the_open_and_says_so(self):
        """A 3rd-Friday SPX monthly settles on SET, built from the opening
        prints. The index open is the closest proxy IBKR has; the close is
        simply the wrong number, so the basis has to follow the trading class."""
        t = self.trade([{"tradingClass": "SPX", "expiry": "20260821",
                         "strike": 6550.0, "right": "P", "qty": -1.0,
                         "open_price": 20.0, "multiplier": 100.0}],
                       underlying="SPX", expiry="20260821")
        closes = {("SPX", "20260821"): {"open": 6500.0, "close": 6600.0,
                                        "bar_date": "20260821",
                                        "provisional": False}}
        [t] = one_reader.apply_settlement([t], closes)
        self.assertEqual(t["legs"][0]["settle_price"], 50.0)
        self.assertEqual(t["settlement"]["basis"], "open")
        self.assertTrue(t["settlement"]["approximate"])
        self.assertIn("SET/RLS", one_reader.settlement_note(t))

    def test_physically_settled_itm_leg_warns_about_shares(self):
        t = self.trade([{"tradingClass": "IWM", "expiry": "20260821",
                         "strike": 240.0, "right": "P", "qty": -3.0,
                         "open_price": 2.0, "multiplier": 100.0}],
                       underlying="IWM", expiry="20260821")
        closes = {("IWM", "20260821"): {"open": 235.0, "close": 236.0,
                                        "bar_date": "20260821",
                                        "provisional": False}}
        [t] = one_reader.apply_settlement([t], closes)
        self.assertEqual(t["legs"][0]["settle_price"], 4.0)
        self.assertFalse(t["settlement"]["cash_settled"])
        self.assertTrue(t["settlement"]["assigned_shares"])

    def test_missing_print_leaves_the_worthless_case_intact(self):
        [t] = one_reader.apply_settlement([self.condor()], {})
        self.assertNotIn("settlement", t)
        self.assertIsNone(t["legs"][0].get("settle_price"))
        self.assertEqual(one_reader.settled_pnl(t), t["pnl_if_worthless"])

    def test_settlement_basis_follows_the_trading_class(self):
        self.assertEqual(market_metrics.settlement_basis("RUTW", "RUT"), "close")
        self.assertEqual(market_metrics.settlement_basis("SPXW", "SPX"), "close")
        self.assertEqual(market_metrics.settlement_basis("SPX", "SPX"), "open")
        self.assertEqual(market_metrics.settlement_basis(None, "RUT"), "open")



class ReconciliationTests(unittest.TestCase):
    def test_one_expired_leg_is_not_treated_as_open(self):
        self.assertTrue(one_reader.is_expired("20260801", date(2026, 8, 4)))
        self.assertFalse(one_reader.is_expired("20260804", date(2026, 8, 4)))
        self.assertFalse(one_reader.is_expired("20260805", date(2026, 8, 4)))

        row = [
            "", "", "A14+HV7", "100", "", "Sell", "4",
            "SPXW  260801P07250000", "31/07/2026", "Put", "",
            "SPX", "10.0", "", "",
        ]
        leg = one_reader.parse_leg_row(row)
        self.assertTrue(leg["is_expired"])
        self.assertFalse(leg["is_open"])
        self.assertEqual(one_reader.net_positions([leg]), [])

    def test_one_report_order_prefix_is_not_part_of_account_name(self):
        self.assertEqual(
            one_reader.normalize_account_name("  12.A14+HV7 "), "A14+HV7")
        row = [
            "", "", "1.A14+HV7", "100", "", "Buy", "1",
            "SPXW  260808P07400000", "7/08/2026", "Put", "",
            "SPX", "10.0", "", "",
        ]
        self.assertEqual(one_reader.parse_leg_row(row)["account"], "A14+HV7")

    def test_numbered_one_account_matches_unprefixed_config(self):
        ibkr = {"captured_at": "now", "legs": [
            {**option(account="U1")}], "fills_today": []}
        one = {"source_file": "report.csv", "positions": [
            {**option(account="1.A14+HV7"), "avg_price": 10.0}]}
        result = reconcile.reconcile_snapshots(ibkr, one, config())
        finding = result["accounts"]["U1"][0]
        self.assertEqual(finding["status"], "MATCH")
        self.assertEqual(result["unmapped_one_groups"], {})

    def test_stock_only_is_expected_and_not_actionable(self):
        stock = {
            "account": "U1", "secType": "STK", "underlying": "EVN",
            "tradingClass": "EVN", "expiry": None, "strike": 0.0,
            "right": "", "qty": 250.0, "avg_price": 12.8,
        }
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "legs": [stock], "fills_today": []},
            {"source_file": "report.csv", "positions": []},
            config(),
        )
        finding = result["accounts"]["U1"][0]
        self.assertTrue(finding["expected"])
        self.assertFalse(reconcile.is_actionable_finding(finding))

    def test_aged_price_difference_is_fifo_information(self):
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "legs": [
                {**option(account="U1"), "avg_price": 12.0}],
             "fills_today": []},
            {"source_file": "report.csv", "positions": [
                {**option(account="A14+HV7"), "avg_price": 10.0}]},
            config(),
        )
        finding = result["accounts"]["U1"][0]
        self.assertEqual(finding["status"], "MATCH_FIFO_AVG")
        self.assertFalse(reconcile.is_actionable_finding(finding))

    def test_exact_current_fill_price_difference_is_actionable(self):
        fill = {
            "account": "U1", "secType": "OPT", "underlying": "SPX",
            "tradingClass": "SPXW", "expiry": "20260807",
            "strike": 7400.0, "right": "P", "shares": 1.0,
            "side": "BOT", "price": 9.0,
        }
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "legs": [
                {**option(account="U1"), "avg_price": 9.1}],
             "fills_today": [fill]},
            {"source_file": "report.csv", "positions": [
                {**option(account="A14+HV7"), "avg_price": 10.0}]},
            config(),
        )
        finding = result["accounts"]["U1"][0]
        self.assertEqual(finding["status"], "PRICE_DRIFT")
        self.assertTrue(reconcile.is_actionable_finding(finding))

    def test_unmapped_group_is_retained_as_an_assurance_failure(self):
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "legs": [], "fills_today": []},
            {"source_file": "report.csv", "positions": [
                {**option(account="UnknownBook"), "avg_price": 10.0}]},
            config(),
        )
        self.assertEqual(result["unmapped_one_groups"], {"UnknownBook": 1})

    def test_intraday_closes_do_not_distort_remaining_entry_price(self):
        # Includes the reported six sells / five buybacks regression, plus
        # scale-ins, flat/reopen and reversals on both sides of the market.
        cases = [
            ([-6, 4, 1], [54.48, 52.62, 52.42], 54.48),
            ([6, -4, -1], [54.48, 52.62, 52.42], 54.48),
            ([2, 2, -3], [10, 20, 30], 15),
            ([2, -1, 2], [10, 30, 25], 20),
            ([-2, 2, -1], [10, 8, 20], 20),
            ([2, -3], [10, 20], 20),
            ([-2, 3], [10, 20], 20),
        ]
        for quantities, prices, expected in cases:
            for wrong_one_price in (False, True):
                with self.subTest(quantities=quantities, wrong=wrong_one_price):
                    fills = [
                        {**option(account="U1"), "shares": abs(q),
                         "side": "BOT" if q > 0 else "SLD", "price": px,
                         "time": f"2026-08-07 14:00:0{i}+00:00"}
                        for i, (q, px) in enumerate(zip(quantities, prices))
                    ]
                    qty = sum(quantities)
                    result = reconcile.reconcile_snapshots(
                        {"legs": [option(account="U1", qty=qty,
                                         price=expected - 0.0135)],
                         "fills_today": list(reversed(fills))},
                        {"positions": [option(qty=qty, price=expected +
                                              (1 if wrong_one_price else 0))]},
                        config(),
                    )
                    [finding] = result["accounts"]["U1"]
                    self.assertEqual(finding["ibkr_px"], expected)
                    self.assertEqual(finding["status"],
                                     "PRICE_DRIFT" if wrong_one_price else "MATCH")
                    if not wrong_one_price:
                        self.assertEqual(finding["pnl_divergence"], 0)

    def test_ambiguous_mixed_fills_keep_broker_cost(self):
        for times in [(None, None), ("bad", "bad"),
                      ("2026-08-07 14:00:00+00:00",) * 2]:
            with self.subTest(times=times):
                fills = [
                    {**option(account="U1"), "shares": abs(q),
                     "side": "BOT" if q > 0 else "SLD", "price": px,
                     "time": timestamp}
                    for q, px, timestamp in zip([-2, 1], [10, 8], times)
                ]
                [bucket] = reconcile.net_ibkr(
                    [option(account="U1", qty=-1, price=9.99)],
                    reconcile.build_fill_price_map(fills))
                self.assertEqual(bucket["avg_price"], 9.99)
                self.assertNotIn("price_source", bucket)

    def test_partial_session_fills_do_not_replace_aged_entry_price(self):
        fills = [{**option(account="U1"), "shares": 1,
                  "side": "SLD", "price": 20}]
        [bucket] = reconcile.net_ibkr(
            [option(account="U1", qty=-3, price=15)],
            reconcile.build_fill_price_map(fills))
        self.assertEqual(bucket["avg_price"], 15)
        self.assertNotIn("price_source", bucket)

    def test_same_side_partial_fills_have_weighted_entry_price(self):
        fills = [{**option(account="U1"), "shares": q,
                  "side": "BOT", "price": px}
                 for q, px in [(1, 10), (3, 20)]]
        [bucket] = reconcile.net_ibkr(
            [option(account="U1", qty=4)],
            reconcile.build_fill_price_map(fills))
        self.assertEqual(bucket["avg_price"], 17.5)
        self.assertEqual(bucket["price_source"], "fill")

    def test_one_legs_are_netted_on_the_listed_expiry_not_the_osi_symbol(self):
        """ONE's OSI symbol runs a day late; the Expiry column is the truth."""
        leg = {
            "account": "A14+HV7", "underlying": "SPX", "tradingClass": "SPXW",
            "expiry": "20260822", "expiry_listed": "20260821",
            "strike": 7400.0, "right": "P", "multiplier": 100.0,
            "qty": -1.0, "open_price": 10.0, "is_open": True, "trade_id": "1",
        }
        [pos] = one_reader.net_positions([leg])
        self.assertEqual(pos["expiry"], "20260821")
        self.assertEqual(pos["expiry_osi"], "20260822")

    def test_am_monthly_still_pairs_within_the_one_day_window(self):
        """IBKR reports the Thursday last-trade date, ONE the Friday expiry."""
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "fills_today": [], "legs": [
                {**option(account="U1", qty=-1.0), "expiry": "20260917"}]},
            {"source_file": "report.csv", "positions": [
                {**option(qty=-1.0), "expiry": "20260918",
                 "avg_price": 10.0}]},
            config(),
        )
        [finding] = result["accounts"]["U1"]
        self.assertEqual(finding["status"], "MATCH")
        self.assertEqual(finding["expiry_offset_days"], 1)

    def test_adjacent_weekly_expiries_do_not_cross_pair(self):
        """A 1-day window must not marry a Wednesday leg to a Friday one."""
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "fills_today": [], "legs": [
                {**option(account="U1", qty=-1.0), "expiry": "20260819"}]},
            {"source_file": "report.csv", "positions": [
                {**option(qty=-1.0), "expiry": "20260821",
                 "avg_price": 10.0}]},
            config(),
        )
        self.assertEqual(
            sorted(f["status"] for f in result["accounts"]["U1"]),
            ["IBKR_ONLY", "ONE_ONLY"],
        )

    def test_expired_leg_still_open_in_one_is_reported_not_suppressed(self):
        """The regression that hid a real assignment: at expiry IBKR drops the
        contract and the reader stops counting it, so neither side can raise a
        finding. ONE's P&L stays wrong until the trade is settled."""
        legs = [
            one_leg(trade_id="104", strike=380.0, qty=2.0, open_price=14.56,
                    expiry_listed="20260821", unsettled_in_one=True,
                    is_open=False, is_expired=True, trade_name="MSFT"),
            one_leg(trade_id="104", strike=390.0, qty=-2.0, open_price=18.93,
                    expiry_listed="20260821", unsettled_in_one=True,
                    is_open=False, is_expired=True, trade_name="MSFT"),
        ]
        self.assertEqual(one_reader.net_positions(legs), [])   # not a position
        [t] = one_reader.find_unsettled_trades(legs)
        self.assertEqual(t["trade_id"], "104")
        self.assertEqual(t["expiry"], "20260821")
        # long 2 @14.56 costs 2912; short 2 @18.93 keeps 3786
        self.assertAlmostEqual(t["pnl_if_worthless"], 874.0, places=2)

    def test_leg_closed_in_one_before_expiry_is_not_unsettled(self):
        settled = one_leg(is_open=False, is_expired=True,
                          unsettled_in_one=False)
        live = one_leg(is_open=True, is_expired=False)
        self.assertEqual(one_reader.find_unsettled_trades([settled, live]), [])

    def test_close_date_clears_the_unsettled_flag(self):
        row = ["", "", "SMSF", "104", "", "Sell", "2",
               "MSFT  260801P00390000", "31/07/2026", "Put", "",
               "MSFT", "18.93", "", ""]
        expired = one_reader.parse_leg_row(row)
        self.assertTrue(expired["unsettled_in_one"])
        row[14] = "22/08/2026 5:00:00 AM"          # CloseDate present
        self.assertFalse(one_reader.parse_leg_row(row)["unsettled_in_one"])

    def test_unsettled_expiry_breaks_the_all_clear(self):
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "fills_today": [], "legs": []},
            {"source_file": "report.csv", "positions": [],
             "unsettled_trades": [{
                 "account": "A14+HV7", "trade_id": "104",
                 "trade_name": "MSFT", "underlying": "MSFT",
                 "expiry": "20260821", "pnl_if_worthless": 874.0,
                 "legs": [{"tradingClass": "MSFT", "expiry": "20260821",
                           "strike": 390.0, "right": "P", "qty": -2.0,
                           "open_price": 18.93}],
             }]},
            config(),
        )
        self.assertEqual(result["accounts"], {})       # nothing reconcilable
        [t] = result["unsettled_trades"]
        self.assertEqual(t["ibkr_account"], "U1")

    def test_cost_basis_gap_is_priced_in_dollars(self):
        """ONE reports no P&L for an open leg, so the divergence is the signal."""
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "fills_today": [], "legs": [
                {**option(account="U1", qty=-4.0), "avg_price": 25.71,
                 "multiplier": 100.0}]},
            {"source_file": "r.csv", "positions": [
                {**option(qty=-4.0), "avg_price": 25.00}]},
            config(),
        )
        [f] = result["accounts"]["U1"]
        # IBKR cost 25.71 vs ONE 25.00 on -4 lots: ONE will overstate by 284
        self.assertAlmostEqual(f["pnl_divergence"], (25.71 - 25.00) * -4 * 100, 2)
        summary = result["pnl_divergence"]
        self.assertAlmostEqual(summary["net"], f["pnl_divergence"], 2)
        self.assertAlmostEqual(summary["gross"], abs(f["pnl_divergence"]), 2)
        self.assertEqual(summary["by_account"]["U1"], f["pnl_divergence"])

    def test_large_cost_basis_gap_is_still_only_a_lot_convention(self):
        """Regression: a big gap here is a long scaling history, not an error.

        Rebuilt from the real fills behind RUT 260919P2950 (ONE trade 142), where
        the leg was scaled into over three weeks and partially closed without ever
        going flat.  ONE's moving average lands on 46.04667 and IBKR's FIFO on
        26.3958 -- both arithmetically exact.  An earlier version escalated this
        to an actionable flag and told the user to retype ONE's price, which would
        have corrupted a correct book.
        """
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "fills_today": [], "legs": [
                {**option(account="U1", qty=4.0), "avg_price": 26.3958}]},
            {"source_file": "r.csv", "positions": [
                {**option(qty=4.0), "avg_price": 46.04667}]},
            config(),
        )
        [f] = result["accounts"]["U1"]
        self.assertEqual(f["status"], "MATCH_FIFO_AVG")
        self.assertFalse(reconcile.is_actionable_finding(f))
        # the dollars are still reported, as a reporting difference
        self.assertAlmostEqual(f["pnl_divergence"],
                               (26.3958 - 46.04667) * 4 * 100, delta=0.05)

    def test_moving_average_and_fifo_reproduce_both_reported_prices(self):
        """The two conventions, run over one real fill sequence, land where the
        two systems say they land -- which is why neither needs correcting."""
        fills = [(+2, 68.61, 2.70), (+2, 54.85, 2.70), (-2, 76.90, 2.70),
                 (+1, 39.51, 1.00), (+1, 39.51, 1.70), (+2, 27.43, 2.70)]
        qty = cost = 0.0
        for q, px, _c in fills:                      # ONE: moving average
            if qty == 0 or (qty > 0) == (q > 0):
                cost = (cost * abs(qty) + px * abs(q)) / (abs(qty) + abs(q))
            qty += q
        self.assertAlmostEqual(cost, 42.89, 5)       # ONE reports 42.89

        lots = []                                    # IBKR: FIFO incl commission
        for q, px, c in fills:
            unit = px + (c / abs(q) / 100.0) * (1 if q > 0 else -1)
            while lots and (lots[0][0] > 0) != (q > 0) and q:
                take = min(abs(lots[0][0]), abs(q))
                lots[0][0] -= take * (1 if lots[0][0] > 0 else -1)
                q -= take * (1 if q > 0 else -1)
                if lots[0][0] == 0:
                    lots.pop(0)
            if q:
                lots.append([q, unit])
        held = sum(l[0] for l in lots)
        self.assertEqual(held, 6)
        self.assertAlmostEqual(sum(l[0] * l[1] for l in lots) / held, 40.6102, 4)

    def test_small_cost_basis_gap_stays_a_fifo_note(self):
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "fills_today": [], "legs": [
                {**option(account="U1", qty=1.0), "avg_price": 10.30}]},
            {"source_file": "r.csv", "positions": [
                {**option(qty=1.0), "avg_price": 10.0}]},
            config(),
        )
        [f] = result["accounts"]["U1"]
        self.assertEqual(f["status"], "MATCH_FIFO_AVG")
        self.assertFalse(reconcile.is_actionable_finding(f))

    def test_offsetting_divergences_net_out_but_gross_still_reports(self):
        """A small net can hide two large, opposite per-leg disagreements."""
        summary = reconcile.summarise_pnl_divergence({"U1": [
            {"pnl_divergence": 5000.0, "label": "SPX 7000P", "underlying": "SPX"},
            {"pnl_divergence": -4900.0, "label": "SPX 7100P", "underlying": "SPX"},
        ]})
        self.assertAlmostEqual(summary["net"], 100.0, 2)
        self.assertAlmostEqual(summary["gross"], 9900.0, 2)
        self.assertEqual(len(summary["worst"]), 2)

    def test_quantity_mismatch_has_no_meaningful_divergence(self):
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "fills_today": [], "legs": [
                {**option(account="U1", qty=-4.0), "avg_price": 25.71}]},
            {"source_file": "r.csv", "positions": [
                {**option(qty=-2.0), "avg_price": 25.00}]},
            config(),
        )
        [f] = result["accounts"]["U1"]
        self.assertEqual(f["status"], "QTY_MISMATCH")
        self.assertIsNone(f["pnl_divergence"])

    def test_ghost_trade_is_detected_from_zero_risk(self):
        legs = [{**one_leg(), "trade_id": "154"}]
        trades = [trade_row(trade_id="154", name="", margin=0.0)]
        [ghost] = one_reader.find_ghost_trades(trades, legs)
        self.assertEqual(ghost["trade_id"], "154")
        self.assertEqual(ghost["leg_count"], 1)
        self.assertIn("no trade name", " ".join(ghost["reasons"]))

    def test_healthy_and_legless_trades_are_not_ghosts(self):
        legs = [{**one_leg(), "trade_id": "153"}]
        self.assertEqual(one_reader.find_ghost_trades([
            trade_row(trade_id="153", margin=11535.36),      # real risk
            trade_row(trade_id="900", margin=0.0),           # zero risk, no legs
            trade_row(trade_id="901", margin=0.0, status="Closed"),
        ], legs), [])

    def test_unnamed_trade_with_real_risk_is_not_a_ghost(self):
        """A blank name alone is too weak -- a hand-built trade may be unnamed."""
        legs = [{**one_leg(), "trade_id": "153"}]
        self.assertEqual(one_reader.find_ghost_trades(
            [trade_row(trade_id="153", name="", margin=8953.5)], legs), [])

    def test_missing_risk_column_flags_nothing(self):
        legs = [{**one_leg(), "trade_id": "153"}]
        row = trade_row(trade_id="153", margin=0.0)
        row.update(margin=None, has_margin_column=False)
        self.assertEqual(one_reader.find_ghost_trades([row], legs), [])

    def test_ghost_trade_breaks_the_all_clear_even_when_legs_reconcile(self):
        """A ghost's legs are in the report, so they match -- the trade is still
        unmanageable in ONE and must not be reported as all-clear."""
        result = reconcile.reconcile_snapshots(
            {"captured_at": "now", "fills_today": [],
             "legs": [option(account="U1", qty=-1.0)]},
            {"source_file": "report.csv",
             "positions": [{**option(qty=-1.0), "avg_price": 10.0}],
             "ghost_trades": [{
                 "account": "A14+HV7", "trade_id": "154", "trade_name": "x",
                 "underlying": "SPX", "expiration": "20260807",
                 "open_date": "8/08/2026", "margin": 0.0, "leg_count": 1,
                 "reasons": ["ONE models no risk for it"],
                 "legs": [{"tradingClass": "SPXW", "expiry": "20260807",
                           "strike": 7400.0, "right": "P", "qty": -1.0,
                           "open_price": 10.0}],
             }]},
            config(),
        )
        self.assertEqual(result["accounts"]["U1"][0]["status"], "MATCH")
        [ghost] = result["ghost_trades"]
        self.assertEqual(ghost["ibkr_account"], "U1")

    def test_monthly_expiry_offset_does_not_mark_live_trade_closed(self):
        current = {
            **option(account="U1", qty=-1.0),
            "expiry": "20260820",
        }
        fill = {
            "account": "U1", "secType": "OPT", "underlying": "SPX",
            "tradingClass": "SPXW", "expiry": "20260820",
            "strike": 7400.0, "right": "P", "shares": 1.0,
            "side": "BOT", "price": 9.0, "time": "2026-07-28T10:00:00+00:00",
        }
        one_leg = {
            **option(account="A14+HV7", qty=-1.0),
            "expiry": "20260822", "expiry_listed": "20260821",
            "trade_id": "100", "trade_name": "Monthly",
        }
        activity = reconcile.classify_activity(
            [fill], [current],
            one_trades=[{
                "account": "A14+HV7", "trade_id": "100",
                "trade_name": "Monthly", "legs": [one_leg],
            }],
            account_map=config()["account_map"],
        )
        self.assertEqual(len(activity["by_trade"]), 1)
        self.assertNotEqual(
            activity["by_trade"][0]["status"], "TRADE_CLOSED")

    def test_adjustments_are_sorted_by_latest_execution_time(self):
        early = {
            "account": "U1", "secType": "OPT", "underlying": "SPX",
            "tradingClass": "SPXW", "expiry": "20260807",
            "strike": 7400.0, "right": "P", "shares": 1.0,
            "side": "BOT", "price": 9.0,
            "time": "2026-07-28T10:00:00+00:00",
        }
        late = {
            **early,
            "account": "U2",
            "strike": 7500.0,
            "time": "2026-07-28T11:00:00+00:00",
        }
        positions = [
            {**option(account="U1"), "strike": 7400.0},
            {**option(account="U2"), "strike": 7500.0},
        ]
        activity = reconcile.classify_activity([early, late], positions)
        self.assertEqual(
            [item["timestamp"] for item in activity["by_trade"]],
            [late["time"], early["time"]],
        )
        self.assertEqual(activity["opened"][0]["timestamp"], late["time"])

    def test_separate_executions_for_same_one_trade_are_not_merged(self):
        first = {
            "account": "U1", "secType": "OPT", "underlying": "SPX",
            "tradingClass": "SPXW", "expiry": "20260814",
            "strike": 7200.0, "right": "P", "shares": 2.0,
            "side": "BOT", "price": 24.6, "permId": 100,
            "time": "2026-07-30T19:24:50+00:00",
        }
        second = {
            **first, "expiry": "20260828", "strike": 7575.0,
            "shares": 1.0, "side": "SLD", "price": 173.88,
            "permId": 200, "time": "2026-07-30T19:32:11+00:00",
        }
        one_trade = {
            "account": "A14+HV7", "trade_id": "122",
            "trade_name": "14 AUG.A14.MGN.SPX - 2 LOTS",
            "legs": [
                {**option(), "expiry": "20260814", "strike": 7200.0},
                {**option(), "expiry": "20260828", "strike": 7575.0},
            ],
        }
        positions = [
            {**option(account="U1", qty=2.0), "expiry": "20260814",
             "strike": 7200.0},
            {**option(account="U1", qty=-1.0), "expiry": "20260828",
             "strike": 7575.0},
        ]
        activity = reconcile.classify_activity(
            [first, second], positions, one_trades=[one_trade],
            account_map={"A14+HV7": "U1"},
        )
        self.assertEqual(len(activity["by_trade"]), 2)
        self.assertEqual(
            [item["timestamp"] for item in activity["by_trade"]],
            [second["time"], first["time"]],
        )
        self.assertEqual(
            [item["trade_id"] for item in activity["by_trade"]],
            ["122", "122"],
        )



class FlexImportCompletenessTests(unittest.TestCase):
    @staticmethod
    def fill(*, exec_id="E1", qty=1.0):
        return {
            "account": "U1", "secType": "OPT", "underlying": "SPX",
            "tradingClass": "SPXW", "expiry": "20260821",
            "strike": 7400.0, "right": "P", "shares": abs(qty),
            "side": "BOT" if qty > 0 else "SLD", "price": 10.0,
            "time": "2026-08-20T15:00:00+00:00", "execId": exec_id,
        }

    @staticmethod
    def snapshot(qty, fills):
        legs = [] if qty == 0 else [{
            **option(account="U1", qty=qty), "expiry": "20260821",
        }]
        return {
            "captured_at": "2026-08-20T16:00:00+00:00",
            "managed_accounts": ["U1"], "legs": legs,
            "fills_today": fills,
        }

    def test_journal_persists_deduplicates_and_detects_missing_fill(self):
        now = datetime(2026, 8, 20, 16, tzinfo=timezone.utc)
        _, checks, j = flex_export.update_execution_journal(
            self.snapshot(0, []), None, now)
        self.assertEqual(checks["U1"]["status"], flex_export.COMPLETE)

        fill = self.fill()
        merged, checks, j = flex_export.update_execution_journal(
            self.snapshot(1, [fill]), j, now)
        self.assertEqual(checks["U1"]["status"], flex_export.COMPLETE)
        self.assertEqual(len(merged["fills_today"]), 1)

        merged, _, j = flex_export.update_execution_journal(
            self.snapshot(1, [fill]), j, now)
        self.assertEqual(len(merged["fills_today"]), 1)

        _, checks, j = flex_export.update_execution_journal(
            self.snapshot(2, [fill]), j, now)
        self.assertEqual(
            checks["U1"]["status"], flex_export.POSSIBLY_INCOMPLETE)
        self.assertEqual(
            checks["U1"]["discrepancies"][0]["unexplained_qty"], 1)

    def test_incomplete_file_says_so_in_its_name(self):
        """Replaces TM's quarantine-on-disk tests: files are served, not written."""
        self.assertEqual(flex_export.file_name("MGN", "2026-08-20", flex_export.COMPLETE),
                         "ONE_import_MGN_20260820.csv")
        self.assertEqual(
            flex_export.file_name("MGN", "2026-08-20", flex_export.POSSIBLY_INCOMPLETE),
            "ONE_import_MGN_20260820_POSSIBLY_INCOMPLETE.csv")

    def test_commission_not_yet_reported_is_counted(self):
        """BUG-15: a fill without commission is flagged until the report lands."""
        now = datetime(2026, 8, 20, 16, tzinfo=timezone.utc)
        _, checks, j = flex_export.update_execution_journal(
            self.snapshot(1, [self.fill()]), None, now)
        self.assertEqual(checks["U1"]["commission_pending"], 1)
        late = {**self.fill(), "commission": -1.05}
        _, checks, _ = flex_export.update_execution_journal(
            self.snapshot(1, [late]), j, now)
        self.assertEqual(checks["U1"]["commission_pending"], 0)

    def test_non_option_fills_remain_visible_but_are_not_exported(self):
        now = datetime(2026, 8, 20, 16, tzinfo=timezone.utc)
        stock_fill = {
            "account": "U1", "secType": "STK", "underlying": "SPY",
            "tradingClass": "SPY", "shares": 1, "side": "BOT",
            "price": 650, "time": "2026-08-20T15:00:00+00:00",
            "execId": "STOCK1",
        }
        merged, _, _ = flex_export.update_execution_journal(
            self.snapshot(0, [stock_fill]), None, now)
        self.assertEqual(merged["fills_today"], [stock_fill])
        rows, skipped = flex_export.generate(merged)
        self.assertEqual(dict(rows), {})
        self.assertEqual(skipped, 1)



