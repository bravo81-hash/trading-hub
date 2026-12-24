"""G31 Leaders: the monthly pick, its dates, missing data, the route and the phone copy (docs/research/MULTIBAGGERS.md)."""
import asyncio
import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import security
from trading_hub.core.clock import ET
from trading_hub.phone import payload
from trading_hub.sources import SourceError, yahoo_weekly
from trading_hub.stocks import leaders as L
from trading_hub.system import update

BASE = "http://127.0.0.1:8800"
TODAY = date(2026, 12, 24)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "data_dir", lambda: tmp_path)
    return tmp_path


def _bars(slope, wobble=0.01, n=240, vol=1e6, last="2026-12-21"):
    ix = pd.date_range(end=last, periods=n, freq="W-MON")
    c = 100 * np.exp(slope * np.arange(n) + wobble * np.sin(np.arange(n)))
    return pd.DataFrame({"close": c, "close_raw": c, "volume": vol * 5.0}, index=ix)


def _market(k=60):
    """k stocks, each rising faster than the one before; ^GSPC in the middle."""
    return {**{f"S{i:02d}": _bars(0.0002 * i + 0.0002) for i in range(k)}, L.SPX: _bars(0.002)}


# ------------------------------------------------------------------ dates
def test_the_pick_day_is_the_end_of_the_week_with_the_last_monday():
    assert L.pick_dates(TODAY, False) == (date(2026, 12, 4), date(2026, 12, 31))     # 1 Jan is a holiday: Thursday
    assert L.pick_dates(date(2026, 12, 31), False)[0] == date(2026, 12, 4)            # the session is still running
    assert L.pick_dates(date(2026, 12, 31), True)[0] == date(2026, 12, 31)
    assert L.pick_dates(date(2027, 1, 4), False)[1] == date(2027, 1, 29)


def test_closed_means_no_more_trading_today():
    assert L._closed(datetime(2026, 12, 26, 11, tzinfo=ET))                            # Saturday
    assert not L._closed(datetime(2026, 12, 23, 11, tzinfo=ET))
    assert not L._closed(datetime(2026, 12, 23, 16, 30, tzinfo=ET))                    # the bell has rung, the closes aren't settled
    assert L._closed(datetime(2026, 12, 23, 17, tzinfo=ET))
    assert not L._closed(datetime(2026, 12, 24, 13, 59, tzinfo=ET)) and L._closed(datetime(2026, 12, 24, 14, tzinfo=ET))   # early close


# ------------------------------------------------------------------ the rule
def test_a_stock_stays_until_it_leaves_the_best_forty():
    rank = pd.DataFrame({"A": [1, 3, 4, np.nan], "B": [2, 1, 1, 1], "C": [3, 2, 2, 2], "D": [4, 4, 3, 3]}, dtype=float)
    held = L.replay(rank, n=2, keep=3)
    assert [sorted(held.columns[r]) for r in held.to_numpy()] == [["A", "B"], ["A", "B"], ["B", "C"], ["B", "C"]]


def test_chande_momentum_by_hand():
    x = pd.DataFrame({"A": [10.0, 11, 13, 12, 14]})
    assert L.cmo(x, 4)["A"].iloc[-1] == pytest.approx(100 * (5 - 1) / 6) and np.isnan(L.cmo(x, 4)["A"].iloc[-2])


def test_the_basket_and_what_is_saved_about_each_stock():
    m = _market()
    m["YOUNG"] = _bars(0.03, n=30)                                                     # seven months old: no 12-month gain yet
    m["THIN"] = _bars(0.03, vol=100)                                                   # hardly traded
    m["FALLEN"] = _bars(-0.004)
    d = L.build(m, {"S59": {"name": "Top", "sector": "Tech"}}, TODAY, False)
    json.dumps(d, allow_nan=False)
    assert d["pick_day"] == "2026-12-04" and d["bars_to"] == "2026-12-24" and len(d["basket"]) == 20
    assert not {"YOUNG", "THIN", "FALLEN", L.SPX} & set(d["basket"])
    r = d["rows"][d["basket"][0]]
    assert [d["rows"][t]["rank"] for t in d["basket"]] == sorted(d["rows"][t]["rank"] for t in d["basket"]) and r["held"] and r["sk"]["avg"] is True
    assert r["sk"]["rs"] is None                                                       # needs 100 months: missing, not a fail
    assert len(d["rows"]) == 40 and len(d["charts"]) == 40 and all(len(c) == len(d["weeks"]) for c in d["charts"].values())


def test_it_refuses_old_bars_and_a_missing_market():
    m = _market()
    with pytest.raises(RuntimeError, match="S&P 500"):
        L.build({t: b for t, b in m.items() if t != L.SPX}, {}, TODAY, False)
    with pytest.raises(RuntimeError, match="stop before the last pick day"):
        L.build({t: b[b.index < "2026-11-23"] for t, b in m.items()}, {}, TODAY, False)


# ------------------------------------------------------------------ company accounts
def test_accounts_that_are_missing_stay_missing():
    assert L.traits_of(None) is None and L.traits_of({"annualTotalAssets": {"2025-12-31": 5.0}}) is None
    t = L.traits_of({"annualTotalAssets": {"2024-12-31": 100.0, "2025-12-31": 150.0}, "annualOperatingIncome": {"2025-12-31": -15.0}})
    assert t == {"year": "2025-12-31", "gross": None, "operating": -0.1, "assets_up": 0.5, "shares_up": None, "burning": True}
    assert L.traits_of({"annualTotalAssets": {"2024-12-31": 100.0, "2025-12-31": 150.0}})["burning"] is None


class _R:
    def __init__(self, text="", code=200):
        self.text, self.status_code = text, code


def _chart(ts, adj, close, vol):
    return json.dumps({"chart": {"result": [{"timestamp": ts, "indicators": {"quote": [{"close": close, "volume": vol}], "adjclose": [{"adjclose": adj}]}}]}})


def test_weekly_bars_are_labelled_by_monday_and_gaps_dropped():
    ts = [int(pd.Timestamp(x, tz="UTC").timestamp()) for x in ("2026-12-07 14:30", "2026-12-14 14:30", "2026-12-24 18:00")]
    df = yahoo_weekly.parse_weekly(_chart(ts, [10, None, 12], [11, None, 13], [5, None, 7]))
    assert [str(i.date()) for i in df.index] == ["2026-12-07", "2026-12-21"] and list(df["close"]) == [10, 12]
    assert df.attrs["traded"] is None and L._has_close(df, date(2026, 12, 24)) and not L._has_close(df, date(2026, 12, 18))
    with pytest.raises(SourceError):
        yahoo_weekly.parse_weekly('{"chart": {"result": null}}')
    assert yahoo_weekly.weekly_or_none("GONE", get=lambda *a, **k: _R(code=404)) is None


# ------------------------------------------------------------------ download, route, update step
def _fake(monkeypatch, bars, note=None):
    monkeypatch.setattr(L, "names", lambda get=None: ({t: {"name": t, "sector": None} for t in _market() if t != L.SPX}, note))
    monkeypatch.setattr(yahoo_weekly, "weekly_or_none", lambda t, get=None: bars.get(t))
    monkeypatch.setattr(yahoo_weekly, "accounts_or_none", lambda t, get=None: None)
    monkeypatch.setattr(L.clock, "now_et", lambda: datetime(2026, 12, 24, 10, tzinfo=ET))


def test_a_half_download_keeps_the_old_ranking(home, monkeypatch):
    L.path().write_text('{"old": 1}')
    _fake(monkeypatch, dict(list(_market().items())[:20]))
    with pytest.raises(RuntimeError, match="the old ranking is kept"):
        L.refresh()
    assert L.path().read_text(encoding="utf-8") == '{"old": 1}'


def test_nineteen_in_twenty_must_come_back_counted_on_the_stocks_that_trade_today(home, monkeypatch):
    m = _market()
    _fake(monkeypatch, {t: b for t, b in m.items() if t not in ("S01", "S02", "S03", "S04")})
    with pytest.raises(RuntimeError, match="56 of 60"):
        L.refresh()
    # the same four gone, but no longer in the Russell 1000: taken over, not missing
    names = {t: {"name": t, "sector": None, "listed": t not in ("S01", "S02", "S03", "S04")} for t in m if t != L.SPX}
    monkeypatch.setattr(L, "names", lambda get=None: (names, None))
    assert (L.refresh()["got"], L.load()["asked"]) == (57, 61)


def test_a_half_finished_pick_week_keeps_the_old_basket_and_stays_due(home, monkeypatch):
    """BUG-124: one minute after the bell the newest week was taken as it stood, and kept for six days."""
    m = _market()
    _fake(monkeypatch, m)
    old = L.refresh()
    assert old["pick_day"] == "2026-12-04"
    bell, later = datetime(2026, 12, 31, 16, 1, tzinfo=ET), datetime(2026, 12, 31, 17, 5, tzinfo=ET)
    new = {t: _bars(0.0002 * i + 0.0002, last="2026-12-28") for i, t in enumerate(m)}
    _fake(monkeypatch, new)
    assert L.refresh(now=bell)["pick_day"] == "2026-12-04" and L.due(later)            # too early: the old pick, and due an hour on
    for b in new.values():
        b.attrs["traded"] = datetime(2026, 12, 31, 14, tzinfo=ET).timestamp()          # a quote that stopped at 2 PM
    with pytest.raises(RuntimeError, match="close of 2026-12-31 for only 0 of 60"):
        L.refresh(now=later)
    assert L.load()["pick_day"] == "2026-12-04" and L.due(later)
    _fake(monkeypatch, m)                                                              # the newest week isn't there at all
    with pytest.raises(RuntimeError, match="close of 2026-12-31"):
        L.refresh(now=later)
    for b in new.values():
        b.attrs["traded"] = datetime(2026, 12, 31, 15, 59, 50, tzinfo=ET).timestamp()
    _fake(monkeypatch, new)
    assert L.refresh(now=later)["pick_day"] == "2026-12-31" and not L.due(later)


@pytest.mark.parametrize("text", ['{"old": 1}', "[]", "null", "{", '{"pick_day": "2026-12-04", "at": 1}'])
def test_a_damaged_file_is_no_ranking_not_an_error(home, text):
    L.path().write_text(text)
    assert L.load() is None and L.due() and L.view()["status"] == "none"


def test_a_ranking_with_a_row_missing_is_no_ranking(home, monkeypatch):
    _fake(monkeypatch, _market())
    d = L.refresh()
    del d["rows"][d["basket"][3]]
    L.path().write_text(json.dumps(d))
    assert L.load() is None


def test_the_page_before_and_after_a_ranking(home, monkeypatch):
    _fake(monkeypatch, _market(), note="Russell 1000 list not read")
    with TestClient(app, base_url=BASE) as c:
        none = c.get("/api/stocks/leaders").json()
        assert none["status"] == "none" and none["evidence"]["compare"] and "basket" not in none
        assert c.post("/api/stocks/leaders/refresh").status_code == 403
        r = c.post("/api/stocks/leaders/refresh", headers={"X-Hub-Token": security.TOKEN})
        assert r.status_code == 200 and r.json()["got"] == 61
        page = c.get("/api/stocks/leaders").json()
        assert page["status"] == "ok" and len(page["basket"]) == 20 and page["due"] is False and "Russell" in page["note"]
    # the hub's own update: nothing to do until a month-end has passed or the bars are old
    assert "skipped" in asyncio.run(update._run_step("leaders"))
    monkeypatch.setattr(L.clock, "now_et", lambda: datetime(2027, 1, 4, 10, tzinfo=ET))
    assert L.due()


def test_the_phone_copy_is_small_and_whole(home, monkeypatch):
    _fake(monkeypatch, _market())
    L.refresh()
    p = payload.shape({"stocks/leaders": L.view()})["leaders"]
    assert len(p["rows"]) == 20 and all(len(r["spark"]) == 40 for r in p["rows"]) and p["rows"][0]["sk"]["rs"] is None
    assert len(json.dumps(p)) < 25_000 and "dots" not in p and [c["key"] for c in p["test"]["compare"]][:2] == ["leaders", "spy"]
    assert len({len(v) for v in p["test"]["growth"].values()}) == 1
    assert p["got"] == p["asked"] == 61 and p["at"] and "Not proven" in p["test"]["live_note"]
    assert payload.shape({"stocks/leaders": {"status": "none"}})["leaders"] == {}
    assert "stocks/leaders" in payload.PATHS and "stocks/leaders" not in payload.SLOW   # a small file: it goes out as soon as it is ranked


def test_it_ranks_itself_without_the_full_timer(home, monkeypatch):
    """BUG-121: the timer is off by default, so nothing ever ran the `leaders` step."""
    monkeypatch.setitem(update._leaders_try, "at", None)
    evening, noon = datetime(2026, 12, 23, 17, tzinfo=ET), datetime(2026, 12, 23, 12, tzinfo=ET)
    assert update.leaders_plan(noon) is None                                           # never while the market is open
    assert update.leaders_plan(evening) == ("leaders-weekly", ["leaders"])
    assert update.leaders_plan(evening) is None                                        # a failed try waits six hours
    assert update.leaders_plan(evening.replace(hour=23, minute=30)) == ("leaders-weekly", ["leaders"])
    monkeypatch.setitem(update._leaders_try, "at", None)
    assert update.leaders_plan(datetime(2026, 12, 23, 9, 5, tzinfo=ET)) is None        # it would run into the open
    assert update.leaders_plan(datetime(2026, 12, 23, 8, 55, tzinfo=ET))
    monkeypatch.setitem(update._leaders_try, "at", None)
    monkeypatch.setattr(L, "due", lambda now=None: False)
    assert update.leaders_plan(evening) is None

    def broken(now=None):
        raise KeyError("pick_day")
    monkeypatch.setattr(L, "due", broken)
    assert update.leaders_plan(evening) is None                                        # logged; the other updates go on
