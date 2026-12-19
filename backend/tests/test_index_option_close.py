"""18 Dec 2026: 16:13 ET SPX fills missed by the positions loop, and the Juneteenth-shifted Jun-2027 SPX monthly."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from trading_hub.api import positions
from trading_hub.positions import flex_export

ET = ZoneInfo("America/New_York")


@pytest.mark.parametrize("hhmm, due", [
    ("09:29", False), ("09:30", True), ("15:59", True),
    ("16:13", True),   # SPX/RUT options still trading
    ("16:50", True),   # end-of-day advisor allocations
    ("16:59", True), ("17:00", False), ("20:00", False),
])
def test_cycle_runs_past_the_close(hhmm, due):
    h, m = map(int, hhmm.split(":"))
    assert positions.cycle_due(datetime(2026, 12, 18, h, m, tzinfo=ET)) is due


def test_cycle_follows_early_close_and_holidays():
    assert positions.cycle_due(datetime(2026, 11, 27, 13, 30, tzinfo=ET))       # 13:00 close + grace
    assert not positions.cycle_due(datetime(2026, 11, 27, 14, 0, tzinfo=ET))
    assert not positions.cycle_due(datetime(2026, 12, 25, 11, 0, tzinfo=ET))   # Christmas
    assert not positions.cycle_due(datetime(2026, 12, 19, 11, 0, tzinfo=ET))   # Saturday


def test_holiday_shifted_monthly_uses_ibkr_local_symbol():
    # Jun-2027 SPX monthly: last trade Wed 16 Jun, expiration Thu 17 Jun (Fri 18 Jun is Juneteenth)
    assert flex_export.osi_symbol("SPX", "20270616", "C", 7850.0, "SPX   270617C07850000") == "SPX   270617C07850000"
    assert flex_export.actual_expiry("SPX", "20270616") == "20270617"   # fallback without localSymbol
    assert flex_export.actual_expiry("SPX", "20270520") == "20270521"   # ordinary Thursday -> Friday
    assert flex_export.actual_expiry("SPXW", "20270616") == "20270616"  # PM-settled: unchanged


def test_local_symbol_ignored_when_it_disagrees():
    assert flex_export.osi_symbol("SPX", "20270520", "P", 7250.0, "SPX   270521C07250000") == "SPX   270521P07250000"
    assert flex_export.osi_symbol("SPX", "20270520", "P", 7250.0, "garbage") == "SPX   270521P07250000"


def test_import_row_reads_local_symbol():
    row = flex_export.fill_to_row({"account": "U1", "side": "BOT", "shares": 2.0, "price": 144.95,
                                   "time": "2026-12-18 21:13:41+00:00", "secType": "OPT", "underlying": "SPX",
                                   "tradingClass": "SPX", "expiry": "20270616", "strike": 7850.0, "right": "C",
                                   "multiplier": 100.0, "commission": 2.65056, "localSymbol": "SPX   270617C07850000"})
    assert row[3] == "SPX   270617C07850000"
