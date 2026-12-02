"""BUG-4 / BUG-5 regressions: a Melbourne (UTC+11) laptop clock must give the US/ET answers."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import market_fixture as mf
from trading_hub.core import clock, db
from trading_hub.market import econ
from trading_hub.market import vix_readiness as vr
from trading_hub.market.store import Store

MELB, ET = ZoneInfo("Australia/Melbourne"), ZoneInfo("America/New_York")
# Mon 30 Nov 2026 14:00 ET = Tue 1 Dec 06:00 in Melbourne
MON_SESSION = datetime(2026, 12, 1, 6, 0, tzinfo=MELB)
REL = {"ok": True, "to": "2026-12-31", "rows": [{"date": "2026-11-30", "kind": "CPI", "title": "CPI"},
                                                 {"date": "2026-12-04", "kind": "Payrolls", "title": "NFP"}]}


def test_clock_premise():
    assert MON_SESSION.date() == date(2026, 12, 1)
    assert clock.us_date(MON_SESSION) == date(2026, 11, 30)


def test_bug4_releases_past_uses_us_date():
    out = econ.releases_past(REL, "2026-12-04", now=MON_SESSION)
    assert [r["date"] for r in out["events"]] == ["2026-11-30", "2026-12-04"]  # OD dropped today's (US) CPI
    assert out == econ.releases_past(REL, "2026-12-04", now=MON_SESSION.astimezone(ET))


def test_bug4_unavailable_is_not_clean():
    assert econ.releases_past({"ok": False, "rows": [], "to": None}, "2026-12-04") == {"events": None, "beyond": True}


def test_bug5_monday_note_in_us_monday_session():
    notes = vr.timing_notes(clock.us_date(MON_SESSION))
    assert any(n.startswith("Monday") for n in notes)
    # Thursday evening US = Friday morning Melbourne: no Friday note yet
    thu = datetime(2026, 12, 4, 9, 0, tzinfo=MELB)
    assert not any(n.startswith("Friday") for n in vr.timing_notes(clock.us_date(thu)))


def test_bug5_third_friday_week_uses_us_date():
    # Sun 13 Dec 2026 20:00 ET = Mon 14 Dec 12:00 Melbourne; third Friday is 18 Dec
    sun_us = datetime(2026, 12, 14, 12, 0, tzinfo=MELB)
    assert clock.us_date(sun_us) == date(2026, 12, 13)
    assert not any("Monthly-expiry" in n for n in vr.timing_notes(clock.us_date(sun_us)))  # 5 days out


@pytest.fixture
def store():
    s = Store(db.open_db(":memory:"))
    mf.load_store(s)
    return s


def test_bug5_cache_keys_use_us_date(store):
    vr.vixcond_now(store, now=MON_SESSION)
    df = vr.warnings_frame(store)
    vr.warn_stats(df, store, clock.us_date(MON_SESSION))
    keys = {r["k"] for r in store.query("SELECT k FROM market_meta")}
    assert "vixcond:2026-11-30" in keys and "warnstats:2026-11-30" in keys
    assert "vixcond:2026-12-01" not in keys


def test_bug5_vixcond_timing_from_melbourne_clock(store):
    v = vr.vixcond_now(store, now=MON_SESSION)
    assert any(n.startswith("Monday") for n in v["timing"])
    assert v == vr.vixcond_now(store, now=pd.Timestamp("2026-11-30 14:00", tz=ET).to_pydatetime())
