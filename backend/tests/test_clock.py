from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from trading_hub.core import clock

ET = ZoneInfo("America/New_York")
MEL = ZoneInfo("Australia/Melbourne")


def test_us_date_differs_from_melbourne_date():
    # Monday 11:00 ET is already Tuesday in Melbourne.
    t = datetime(2026, 12, 7, 11, 0, tzinfo=ET)
    assert t.astimezone(MEL).date().isoformat() == "2026-12-08"
    assert clock.us_date(t.astimezone(MEL)).isoformat() == "2026-12-07"


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        clock.now_et(datetime(2026, 12, 7, 11, 0))


@pytest.mark.parametrize(
    "hhmm,phase,landing",
    [("09:00", "pre", "desk"), ("11:12", "open", "desk"), ("14:30", "last_hour", "index"),
     ("15:59", "last_hour", "index"), ("16:00", "post", "desk")],
)
def test_session_phase_and_landing(hhmm, phase, landing):
    h, m = map(int, hhmm.split(":"))
    t = datetime(2026, 12, 7, h, m, tzinfo=ET)
    assert clock.session_phase(t) == phase
    assert clock.landing_tab(t) == landing


def test_weekend_closed():
    t = datetime(2026, 12, 6, 15, 0, tzinfo=ET)  # Sunday
    assert clock.session_phase(t) == "closed"
    assert clock.landing_tab(t) == "desk"
    assert clock.minutes_to_last_hour(t) is None


def test_minutes_to_last_hour():
    assert clock.minutes_to_last_hour(datetime(2026, 12, 7, 11, 12, tzinfo=ET)) == 198
    assert clock.minutes_to_last_hour(datetime(2026, 12, 7, 14, 45, tzinfo=ET)) is None


@pytest.mark.xfail(strict=True, reason="TODO(N5): NYSE holidays and early closes not ported yet")
def test_holiday_and_half_day():
    assert clock.session_phase(datetime(2026, 12, 25, 11, 0, tzinfo=ET)) == "closed"  # Christmas
    assert clock.session_phase(datetime(2026, 11, 27, 13, 30, tzinfo=ET)) == "post"   # 13:00 close
