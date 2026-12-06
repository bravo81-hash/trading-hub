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
    [("09:00", "pre", "session"), ("11:12", "open", "session"), ("14:30", "last_hour", "session"),
     ("15:59", "last_hour", "session"), ("16:00", "post", "session")],
)
def test_session_phase_and_landing(hhmm, phase, landing):
    h, m = map(int, hhmm.split(":"))
    t = datetime(2026, 12, 7, h, m, tzinfo=ET)
    assert clock.session_phase(t) == phase
    assert clock.landing_tab(t) == landing


def test_weekend_closed():
    t = datetime(2026, 12, 6, 15, 0, tzinfo=ET)  # Sunday
    assert clock.session_phase(t) == "closed"
    assert clock.landing_tab(t) == "session"
    assert clock.minutes_to_last_hour(t) is None


def test_minutes_to_last_hour():
    assert clock.minutes_to_last_hour(datetime(2026, 12, 7, 11, 12, tzinfo=ET)) == 198
    assert clock.minutes_to_last_hour(datetime(2026, 12, 7, 14, 45, tzinfo=ET)) is None


def test_holiday_and_half_day():
    assert clock.session_phase(datetime(2026, 12, 25, 11, 0, tzinfo=ET)) == "closed"  # Christmas
    assert clock.session_phase(datetime(2026, 11, 27, 13, 30, tzinfo=ET)) == "post"   # 13:00 close


# Full matrix: every 2026 NYSE holiday is closed all day; both 2026 early closes end at 13:00.
HOLIDAYS_2026 = ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
                 "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"]


@pytest.mark.parametrize("day", HOLIDAYS_2026)
@pytest.mark.parametrize("hhmm", ["08:00", "10:00", "15:00", "17:00"])
def test_holidays_closed_all_day(day, hhmm):
    y, mo, d = map(int, day.split("-"))
    h, m = map(int, hhmm.split(":"))
    t = datetime(y, mo, d, h, m, tzinfo=ET)
    assert clock.session_phase(t) == "closed"
    assert clock.landing_tab(t) == "session"
    assert clock.minutes_to_last_hour(t) is None


@pytest.mark.parametrize("day", ["2026-11-27", "2026-12-24"])
@pytest.mark.parametrize(
    "hhmm,phase,landing",
    [("09:00", "pre", "session"), ("09:30", "open", "session"), ("11:29", "open", "session"), ("11:30", "last_hour", "session"),
     ("12:59", "last_hour", "session"), ("13:00", "post", "session"), ("14:45", "post", "session"), ("15:30", "post", "session")],
)
def test_early_close_session(day, hhmm, phase, landing):
    y, mo, d = map(int, day.split("-"))
    h, m = map(int, hhmm.split(":"))
    t = datetime(y, mo, d, h, m, tzinfo=ET)
    assert clock.session_phase(t) == phase
    assert clock.landing_tab(t) == landing


def test_early_close_minutes_to_last_hour():
    assert clock.minutes_to_last_hour(datetime(2026, 11, 27, 10, 0, tzinfo=ET)) == 90
    assert clock.minutes_to_last_hour(datetime(2026, 11, 27, 11, 45, tzinfo=ET)) is None
    assert clock.last_hour_start(datetime(2026, 11, 27).date()).isoformat() == "11:30:00"
    assert clock.last_hour_start(datetime(2026, 12, 7).date()).isoformat() == "14:30:00"
    assert clock.last_hour_start(datetime(2026, 12, 25).date()) is None


def test_phase_is_the_same_from_melbourne():
    # 13:30 ET on the day after Thanksgiving is 05:30 Saturday in Melbourne: still 'post' in New York.
    t = datetime(2026, 11, 27, 13, 30, tzinfo=ET).astimezone(MEL)
    assert t.date().isoformat() == "2026-11-28"
    assert clock.session_phase(t) == "post"


def test_day_after_a_holiday_is_normal():
    assert clock.session_phase(datetime(2026, 12, 28, 15, 0, tzinfo=ET)) == "last_hour"
    assert clock.close_time(datetime(2026, 12, 28).date()).isoformat() == "16:00:00"
    assert clock.is_trading_day(datetime(2026, 12, 28).date())
