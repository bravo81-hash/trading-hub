"""NYSE calendar (N5): reconciled against PV (base), OD, FLY and TM, plus NYSE's published dates."""
import json
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from trading_hub.core import calendar as cal

ET = ZoneInfo("America/New_York")
MEL = ZoneInfo("Australia/Melbourne")
GOLD = json.loads((Path(__file__).parent / "fixtures" / "p1_goldens.json").read_text(encoding="utf-8"))


def d(s):
    return date.fromisoformat(s)


def et(y, m, dd, h=12, mi=0):
    return datetime(y, m, dd, h, mi, tzinfo=ET)


# ---- golden parity with the old apps
def test_holidays_match_pv_2010_2032_apart_from_special_closures():
    # PV scanner/calendar.py holidays('2010-01-01', '2032-12-31'), generated from the PV source
    ours = {x for y in range(2010, 2033) for x in cal.holidays(y)}
    assert ours - cal.SPECIAL_CLOSURES == {d(s) for s in GOLD["pv_hol"]}


def test_early_closes_match_pv_2010_2032():
    ours = {x for y in range(2010, 2033) for x in cal.early_closes(y)}
    assert ours == {d(s) for s in GOLD["pv_early"]}


# from: OD desk/accounts.py:237 (US_HOLIDAYS, hard-coded)
OD_US_HOLIDAYS = {
    "2025-11-27", "2025-12-25", "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26",
    "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}


def test_od_hardcoded_holidays_agree():
    ours = {x.isoformat() for y in (2026, 2027) for x in cal.holidays(y)}
    assert ours == {s for s in OD_US_HOLIDAYS if s.startswith(("2026", "2027"))}
    assert all(cal.is_holiday(d(s)) for s in OD_US_HOLIDAYS)


# NYSE "Holidays & Trading Hours" page (checked 2 Dec 2026) for 2026-2028
NYSE_HOLIDAYS = {
    2026: ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
           "2026-09-07", "2026-11-26", "2026-12-25"],
    2027: ["2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05",
           "2027-09-06", "2027-11-25", "2027-12-24"],
    2028: ["2028-01-17", "2028-02-21", "2028-04-14", "2028-05-29", "2028-06-19", "2028-07-04", "2028-09-04",
           "2028-11-23", "2028-12-25"],  # no New Year holiday: 1 Jan 2028 is a Saturday
}
NYSE_EARLY = {2026: ["2026-11-27", "2026-12-24"], 2027: ["2027-11-26"], 2028: ["2028-07-03", "2028-11-24"]}


@pytest.mark.parametrize("year", [2026, 2027, 2028])
def test_matches_nyse_published_calendar(year):
    assert sorted(x.isoformat() for x in cal.holidays(year)) == NYSE_HOLIDAYS[year]
    assert sorted(x.isoformat() for x in cal.early_closes(year)) == NYSE_EARLY[year]


# from: PV tests/test_weekly_calendar.py:25
def test_pv_known_dates_and_week_sessions():
    for s in ["2025-04-18", "2025-11-27", "2025-12-25", "2026-01-19", "2026-04-03", "2026-06-19", "2026-11-26"]:
        assert cal.is_holiday(d(s))
    assert cal.sessions_in_week(d("2025-04-18")) == 4  # Good Friday
    assert cal.sessions_in_week(d("2026-11-27")) == 4  # Thanksgiving
    assert cal.sessions_in_week(d("2026-11-20")) == 5


# Unscheduled closures Claude asked for on PR #3, plus the post-2012 ones already in the set.
SPECIAL_CLOSURE_DAYS = [
    "1994-04-27",  # Nixon
    "2001-09-11", "2001-09-12", "2001-09-13", "2001-09-14",  # 9/11
    "2004-06-11",  # Reagan
    "2007-01-02",  # Ford
    "2012-10-29", "2012-10-30",  # Hurricane Sandy
    "2018-12-05",  # Bush
    "2025-01-09",  # Carter
]


@pytest.mark.parametrize("day", SPECIAL_CLOSURE_DAYS)
def test_special_closures(day):
    assert cal.is_holiday(d(day)) and not cal.is_trading_day(d(day))
    assert d(day) in cal.SPECIAL_CLOSURES


def test_neighbours_of_special_closures_follow_the_usual_rules():
    # Adjacent weekdays that were normal sessions (or a regular New Year holiday).
    assert cal.is_trading_day(d("1994-04-26")) and cal.is_trading_day(d("1994-04-28"))
    assert cal.is_trading_day(d("2001-09-10")) and cal.is_trading_day(d("2001-09-17"))
    assert cal.is_trading_day(d("2004-06-10")) and cal.is_trading_day(d("2004-06-14"))
    assert cal.is_holiday(d("2007-01-01")) and cal.is_trading_day(d("2007-01-03"))  # New Year's Day, then Ford


def test_juneteenth_from_2022_and_saturday_new_year():
    assert not cal.is_holiday(d("2021-06-18"))
    assert cal.is_holiday(d("2022-06-20"))       # 19 June 2022 was a Sunday
    assert not cal.is_holiday(d("2021-12-31"))   # 1 Jan 2022 Saturday: not observed on the Friday
    assert cal.is_holiday(d("2023-01-02"))       # 1 Jan 2023 Sunday: observed Monday


# ---- close times and session states
def test_close_time():
    assert cal.close_time(d("2026-11-27")) == time(13, 0)
    assert cal.close_time(d("2026-12-24")) == time(13, 0)
    assert cal.close_time(d("2026-12-23")) == time(16, 0)
    assert cal.close_time(d("2026-12-25")) is None
    assert cal.close_time(d("2026-12-26")) is None   # Saturday
    assert cal.session_close(d("2026-11-27"), index_options=True) == et(2026, 11, 27, 13, 15)
    assert cal.session_close(d("2026-12-07"), index_options=True) == et(2026, 12, 7, 16, 15)


@pytest.mark.parametrize("when,state", [
    (et(2026, 12, 7, 3, 59), "closed"), (et(2026, 12, 7, 4, 0), "pre"), (et(2026, 12, 7, 9, 30), "rth"),
    (et(2026, 12, 7, 15, 59), "rth"), (et(2026, 12, 7, 16, 0), "post"), (et(2026, 12, 7, 20, 0), "closed"),
    (et(2026, 11, 27, 13, 0), "post"), (et(2026, 12, 25, 11, 0), "closed"), (et(2026, 12, 6, 11, 0), "closed"),
])
def test_market_state(when, state):
    assert cal.market_state(when) == state
    assert cal.market_state(when.astimezone(MEL)) == state


# from: TM dashboard.py:75 is_rth; OD desk/updater.py:44 us_open
def test_is_rth_equity_and_index_options():
    assert cal.is_rth(et(2026, 12, 7, 9, 30))
    assert not cal.is_rth(et(2026, 12, 7, 9, 29))
    assert not cal.is_rth(et(2026, 12, 7, 16, 0))
    assert cal.is_rth(et(2026, 12, 7, 16, 10), index_options=True)
    assert not cal.is_rth(et(2026, 12, 7, 16, 15), index_options=True)
    # TM/OD said open on these; the merged calendar knows better
    assert not cal.is_rth(et(2026, 12, 25, 11, 0), index_options=True)
    assert not cal.is_rth(et(2026, 11, 27, 14, 0), index_options=True)
    assert cal.is_rth(et(2026, 11, 27, 13, 10), index_options=True)


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        cal.is_rth(datetime(2026, 12, 7, 11, 0))
    with pytest.raises(ValueError):
        cal.market_state(datetime(2026, 12, 7, 11, 0))


# ---- trading-day counting
def test_trading_day_counting():
    assert cal.next_trading_day(d("2026-11-25")) == d("2026-11-27")
    assert cal.previous_trading_day(d("2026-12-28")) == d("2026-12-24")
    assert cal.trading_days_between(d("2026-12-04"), d("2026-12-07")) == 1        # Fri -> Mon
    assert cal.trading_days_between(d("2026-12-21"), d("2026-12-31")) == 7        # Christmas out
    assert cal.trading_days_between(d("2026-12-07"), d("2026-12-07")) == 0
    assert len(cal.trading_days(d("2026-01-01"), d("2026-12-31"))) == 251
    assert cal.add_trading_days(d("2026-11-25"), 1) == d("2026-11-27")
    assert cal.add_trading_days(d("2026-11-27"), -1) == d("2026-11-25")
    assert cal.add_trading_days(d("2026-12-07"), 0) == d("2026-12-07")


# from: OD tests/test_heads.py:216 (next_open)
def test_next_open_skips_weekends_and_holidays():
    assert cal.next_open(et(2026, 10, 30, 17)) == et(2026, 11, 2, 9, 30)
    assert cal.next_open(et(2026, 11, 25, 17)) == et(2026, 11, 27, 9, 30)
    assert cal.next_open(et(2026, 11, 2, 8)) == et(2026, 11, 2, 9, 30)
    assert cal.next_open(et(2026, 11, 2, 12)) == et(2026, 11, 3, 9, 30)


# from: OD tests/test_heads.py:35-49 (window_end)
def test_trading_day_window():
    assert cal.window_end(et(2026, 11, 12, 16), 24) == et(2026, 11, 13, 16)
    assert cal.window_end(et(2026, 11, 13, 17), 24) == et(2026, 11, 16, 17)
    assert cal.window_end(et(2026, 10, 31, 10), 24) == et(2026, 11, 3, 0)
    assert cal.window_end(et(2026, 11, 25, 20), 24) == et(2026, 11, 27, 20)


# from: OD desk/heads.py:433 last_session, with PV's early-close-aware close
def test_last_completed_session():
    assert cal.last_completed_session(et(2026, 12, 7, 15, 59)) == d("2026-12-04")
    assert cal.last_completed_session(et(2026, 12, 7, 16, 0)) == d("2026-12-07")
    assert cal.last_completed_session(et(2026, 11, 27, 13, 30)) == d("2026-11-27")  # OD said 25 Nov
    assert cal.last_completed_session(et(2026, 12, 26, 10)) == d("2026-12-24")


# ---- expiries
# from: FLY tests/test_monthly_expiry.py:20 (third Friday) and OD tests/test_a14rules.py:200 (holiday-week Thursday)
def test_expiry_dates():
    assert cal.third_friday(2027, 3) == d("2027-03-19")
    assert cal.third_friday(2027, 4) == d("2027-04-16")
    assert cal.third_friday(2025, 4) == d("2025-04-18")  # Good Friday
    assert cal.third_friday(2026, 12) == d("2026-12-18")
    assert cal.third_friday(2027, 1) == d("2027-01-15")
    assert cal.is_weekly_expiry(d("2026-12-18"))
    assert cal.is_weekly_expiry(d("2026-04-02"))      # Good Friday 3 Apr 2026: Thursday expiry
    assert cal.is_weekly_expiry(d("2026-12-24"))      # Christmas Friday
    assert not cal.is_weekly_expiry(d("2026-12-17"))


def test_expiry_datetime_uses_real_et_offset():
    # OD hard-coded -04:00; December is EST (-05:00)
    assert cal.expiry_datetime(d("2026-12-18")).isoformat() == "2026-12-18T16:00:00-05:00"
    assert cal.expiry_datetime(d("2026-12-18"), am_settled=True).isoformat() == "2026-12-18T09:30:00-05:00"
    assert cal.expiry_datetime(d("2026-07-17")).isoformat() == "2026-07-17T16:00:00-04:00"
    assert cal.expiry_datetime(d("2026-12-24")).isoformat() == "2026-12-24T13:00:00-05:00"


def test_easter():
    assert [cal.easter(y).isoformat() for y in (2024, 2025, 2026, 2027, 2028)] == [
        "2024-03-31", "2025-04-20", "2026-04-05", "2027-03-28", "2028-04-16"]
