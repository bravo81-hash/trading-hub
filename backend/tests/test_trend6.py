"""The six-fund monthly trend (stocks/trend6.py, docs/research/OUTSIDE_IDEAS.md)."""
from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import calendar, clock
from trading_hub.phone import payload
from trading_hub.stocks import macro
from trading_hub.stocks import trend6 as T

NOW = datetime(2026, 12, 23, 17, 0, tzinfo=clock.ET)
READ = "2026-12-23T16:01:00-05:00"
RISK = {"captured_at": READ, "per_account": {"MGN": {"nav": 150_000.0, "nav_currency": "AUD"}, "SMSF": {"nav": 90_000.0, "nav_currency": "AUD"}},
        "_feed": {"balances": {"SMSF": {"TotalCashValue": 3000.0}, "MGN": {"TotalCashValue": 90_000.0}}}}
DAYS = pd.DatetimeIndex(calendar.trading_days(date(2025, 1, 2), date(2026, 12, 23)))


def fund(px, year, swing, seed):
    """A fund that gains `year` in a year with daily moves of `swing`."""
    e = np.random.default_rng(seed).normal(0, swing, len(DAYS))
    return pd.DataFrame({"Close": px * np.exp(np.cumsum(e - e.mean() + year / 252))}, index=DAYS)


FRAMES = {"SPY": fund(700, .25, .010, 1), "EFA": fund(100, .30, .009, 2), "IEF": fund(90, -.05, .003, 3), "TLT": fund(80, -.10, .008, 4), "GLD": fund(330, .40, .012, 5), "DBC": fund(28, -.20, .010, 6),
          "^IRX": pd.DataFrame({"Close": 4.0}, index=DAYS)}


@pytest.fixture(autouse=True)
def fx(monkeypatch):
    monkeypatch.setattr(macro, "fx_rates", lambda _r: {"AUD": 1.5, "USD": 1.0})


def build(frames=FRAMES, now=NOW, positions=None, risk=RISK, **k):
    return T.build(frames.get, risk, positions, now=now, **k)


def test_only_funds_that_beat_t_bills_are_held_and_the_calm_ones_weigh_more():
    r = build()
    rows = {x["ticker"]: x for x in r["rows"]}
    assert r["status"] == "ok" and r["decided"] == "2026-11-30" and r["trade_on"] == "2026-12-01" and r["next"] == "2026-12-31"
    assert [t for t, x in rows.items() if x["on"]] == ["SPY", "EFA", "GLD"] and all(rows[t]["weight_pct"] == 0 for t in ("IEF", "TLT", "DBC"))
    held = sorted((x for x in rows.values() if x["on"]), key=lambda x: x["vol_pct"])
    assert [x["weight_pct"] for x in held] == sorted((x["weight_pct"] for x in held), reverse=True)
    assert all(x["weight_pct"] == pytest.approx(100 * T.TARGET / len(T.FUNDS) / (x["vol_pct"] / 100), rel=.01) for x in held)
    assert r["cash_pct"] + sum(x["weight_pct"] for x in rows.values()) == pytest.approx(100, abs=.3)
    assert rows["SPY"]["hurdle_pct"] == pytest.approx(3.26, abs=.05) and len(r["months"]) == 13 - sum(1 for d in T.month_ends(date(2026, 12, 23), 13) if (DAYS <= pd.Timestamp(d)).sum() <= T.LOOK)


def test_never_over_100_percent():
    calm = {**{t: fund(100, .3, .001, i) for i, t in enumerate(T.FUNDS)}, "^IRX": FRAMES["^IRX"]}
    r = build(calm)
    assert r["cash_pct"] == 0 and sum(x["weight_pct"] for x in r["rows"]) == pytest.approx(100, abs=.4)


def test_the_mix_changes_only_at_a_month_end():
    a = {x["ticker"]: x["weight_pct"] for x in build(now=datetime(2026, 12, 10, 12, 0, tzinfo=clock.ET))["rows"]}
    assert a == {x["ticker"]: x["weight_pct"] for x in build()["rows"]}
    before, after = (T.month_ends(calendar.last_completed_session(datetime(2026, 11, 30, h, 0, tzinfo=clock.ET)), 1) for h in (12, 17))
    assert before == [date(2026, 10, 30)] and after == [date(2026, 11, 30)]


def test_one_missing_fund_rate_or_session_means_no_mix():
    for gone in ("GLD", "^IRX"):
        r = build({k: v for k, v in FRAMES.items() if k != gone})
        assert r["status"] == "missing" and r["rows"] == [] and ("T-bill" in r["why"] or "GLD" in r["why"])
    holed = {**FRAMES, "TLT": FRAMES["TLT"].drop(pd.Timestamp("2026-10-14"))}
    assert build(holed)["status"] == "missing" and "missing" in build(holed)["why"]
    short = {**FRAMES, "TLT": FRAMES["TLT"][: "2026-11-20"]}
    assert "stop at 2026-11-20" in build(short)["why"]


def test_a_holiday_bar_does_not_shift_the_look_back():
    extra = pd.Timestamp("2026-11-26")
    add = lambda f: pd.concat([f, pd.DataFrame({"Close": [f["Close"].asof(extra)]}, index=[extra])]).sort_index()  # noqa: E731
    assert build({k: add(v) for k, v in FRAMES.items()})["rows"] == build()["rows"]


def test_what_an_account_should_hold_is_counted_on_fresh_readings_only():
    pos = {"captured_at": READ, "legs": [{"symbol": "SPY", "secType": "STK", "account": "MGN", "qty": 40}, {"symbol": "TLT", "secType": "STK", "account": "MGN", "qty": 5}]}
    mgn, smsf = build(positions=pos)["accounts"]
    assert mgn["target_usd"] == 10_000 and smsf["target_usd"] == 6_000
    got = {r["ticker"]: r for r in mgn["rows"]}
    assert got["SPY"]["have"] == 40 and got["TLT"] == {"ticker": "TLT", "want": 0, "have": 5.0} and got["EFA"]["want"] > 0
    assert smsf["need_usd"] > 2000 and "buy less" in smsf["why"]                                              # US$2,000 free in an account that can't borrow
    old = build(positions={**pos, "captured_at": "2026-12-22T11:00:00-05:00"}, risk={**RISK, "captured_at": "2026-12-22T11:00:00-05:00"})
    assert all(a["rows"] == [] and "no share counts" in a["why"] for a in old["accounts"])
    late = build(now=datetime(2026, 12, 30, 17, 0, tzinfo=clock.ET), positions=pos)
    assert late["status"] == "ok" and all(a["rows"] == [] for a in late["accounts"])
    assert build(positions=None)["accounts"][0]["why"] and build(risk=None)["accounts"] == []


def test_settings_route_and_phone():
    assert T.cfg_of({"fund_pct": 99})["fund_pct"] == 30 and T.cfg_of({"fund_pct": "x"})["fund_pct"] == 10
    r = TestClient(app, base_url="http://localhost:8800").get("/api/stocks/trend-funds")
    assert r.status_code == 200 and r.json()["status"] in ("ok", "missing")
    assert set(T.FUNDS) | {T.BILL} <= set(macro.needed())
    d = payload.shape({"stocks/trend-funds": build()})["fund_trend"]
    assert d["rows"][0]["ticker"] == "SPY" and "evidence" not in d and "stocks/trend-funds" in payload.PATHS
    assert payload.shape({})["fund_trend"] is None or "missing" in str(payload.shape({})["fund_trend"])


def test_a_month_end_counts_only_once_it_has_settled():
    """Muse's review of PR 185: at 16:01 the last bar is not the close yet, and one saved at 15:59 never becomes it."""
    end = {t: pd.concat([f, pd.DataFrame({"Close": [f["Close"].iloc[-1] * 1.01] * 5}, index=pd.DatetimeIndex(calendar.trading_days(date(2026, 12, 24), date(2026, 12, 31))))]) for t, f in FRAMES.items()}
    at = lambda h, m: datetime(2026, 12, 31, h, m, tzinfo=clock.ET)  # noqa: E731
    assert build(end, at(16, 1))["decided"] == "2026-11-30"
    late = build(end, at(18, 0), read_at=lambda _t: at(15, 59))
    assert late["decided"] == "2026-12-31" and late["status"] == "missing" and "stop at 2026-12-30" in late["why"]
    assert build(end, at(18, 0), read_at=lambda _t: at(17, 0))["status"] == "ok"


def test_a_t_bill_rate_is_carried_a_week_and_no_longer():
    cut = lambda d: {**FRAMES, "^IRX": FRAMES["^IRX"][:d]}  # noqa: E731
    assert build(cut("2026-12-18"))["status"] == "ok"
    assert "last week for the T-bill rate" in build(cut("2026-12-10"))["why"]
