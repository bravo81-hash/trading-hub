"""22 Dec 2026 review of the PC and phone apps: the wrong numbers it found, each with the case that showed it."""
import threading
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from trading_hub.core import calendar, clock, db
from trading_hub.index import conflicts
from trading_hub.market import surface
from trading_hub.market.store import Store
from trading_hub.risk import gap, model

NOW = datetime(2026, 12, 21, 19, 0, tzinfo=clock.ET)


# ------------------------------------------------------------------ monthlies when the third Friday is a holiday
def test_june_2027_monthly_settles_on_thursday():
    assert calendar.monthly_settlement(2027, 6) == date(2027, 6, 17)   # Juneteenth is observed on Friday the 18th
    assert calendar.monthly_settlement(2027, 3) == date(2027, 3, 19)
    for listed in (date(2027, 6, 16), date(2027, 6, 17), date(2027, 6, 18), date(2027, 6, 19)):
        assert calendar.settle_date(listed) == date(2027, 6, 17)
    assert calendar.settle_date(date(2027, 3, 18)) == date(2027, 3, 19)      # TWS's Thursday
    assert calendar.settle_date(date(2027, 3, 11)) == date(2027, 3, 11)      # a weekly stays itself


def test_clash_check_and_am_settlement_know_the_june_date():
    assert conflicts.settle_expiry("SPX", "20270616") == conflicts.settle_expiry("SPX", "2027-06-17") == "20270617"
    assert conflicts.settle_expiry("SPXW", "20270616") == "20270616"         # a weekly is its own date
    assert model.am_settled("SPX", date(2027, 6, 17)) and not model.am_settled("SPXW", date(2027, 6, 17))


def test_recorder_picks_the_june_monthly_once():
    exps = ["20270318", "20270319", "20270415", "20270416", "20270520", "20270521", "20270616", "20270624"]
    got = [e for e, _ in surface.pick_expiries(exps, date(2026, 12, 21))]
    assert got == ["20270319", "20270416", "20270521", "20270616"]


# ------------------------------------------------------------------ gap grid: both sides of a time spread slide
KS = [float(k) for k in range(5000, 8001, 50)]


def _smile(dte):
    """A put skew that flattens with √time, as index surfaces do."""
    import math
    return [KS, [0.16 - 0.9 * math.log(k / 7300) * (30 / dte) ** 0.5 * 0.2 for k in KS]]


def _calendar(back):
    legs = [{"qty": -1, "strike": 7000.0, "right": "P", "expiry": "2027-05-21", "iv": 0.17},
            {"qty": 1, "strike": 7000.0, "right": "P", "expiry": back, "iv": 0.17}]
    return {"id": "MGN:1", "account": "MGN", "underlying": "SPX", "spot": 7300.0, "margin": 5000.0,
            "legs": [{**lg, "root": "SPX", "open_price": 100.0, "mark": {"iv": lg["iv"], "price": 100.0}} for lg in legs]}


def test_a_leg_beyond_the_recorded_surface_slides_too():
    t = model.prep(_calendar("2027-06-17"), NOW)
    sm = {"SPX": {"20270521": _smile(151)}}
    front, back = gap.slid(t, 0.05, sm, NOW)
    d_front, d_back = front["vol"] - t["legs"][0]["vol"], back["vol"] - t["legs"][1]["vol"]
    assert d_front > 0.003                                       # the strike moved further below spot: up the skew
    assert d_back == pytest.approx(d_front * (151 / 178) ** 0.5, rel=0.05)   # 22 Dec: this was exactly 0
    # a leg on a recorded expiry is still read strike for strike, as OD did
    assert d_front == pytest.approx(gap.interp(7000 / 1.05, *sm["SPX"]["20270521"]) - gap.interp(7000.0, *sm["SPX"]["20270521"]))


def test_a_calendars_up_day_is_not_a_one_sided_vol_hit():
    sm = {"SPX": {"20270521": _smile(151)}}
    whole = {"SPX": {"20270521": _smile(151), "20270617": _smile(178)}}
    t = _calendar("2027-06-17")
    i, j = gap.GAPS.index(5), 0
    part, full = (gap.gap_grid([t], NOW, smiles=s) for s in (sm, whole))
    row = part["rows"].index("+5.0%")
    assert i and part["total"][row][j] == pytest.approx(full["total"][row][j], abs=60)   # dollars, on a one-lot


# ------------------------------------------------------------------ expected moves: what is held now
def test_expected_moves_take_held_from_todays_positions():
    con = db.open_db(":memory:")
    s = Store(con, threading.RLock())
    ex = [{"expiry": "20270108", "dte": 18, "iv": 0.15, "sd": 80, "held": True, "legs": [1]},
          {"expiry": "20270319", "dte": 88, "iv": 0.17, "sd": 200, "held": False, "legs": []}]
    s.set_meta("em_cache", __import__("json").dumps({"ts": "t", "symbols": {"RUT": {"spot": 2690.0, "expiries": ex}}}))
    now = surface.expected_payload(s, NOW, held={"RUT": {"20270319": [{"label": "x"}]}})["symbols"]["RUT"]["expiries"]
    assert [e["held"] for e in now] == [False, True] and now[1]["legs"]
    assert [e["held"] for e in surface.expected_payload(s, NOW)["symbols"]["RUT"]["expiries"]] == [True, False]


def test_holdings_use_the_settlement_date(monkeypatch):
    from trading_hub import state
    from trading_hub.api import market
    legs = [{"right": "P", "qty": 1, "expiry": "20270318", "underlying": "SPX", "tradingClass": "SPX"},
            {"right": "P", "qty": 0, "expiry": "20270108", "underlying": "RUT", "tradingClass": "RUTW"}]
    monkeypatch.setattr(state, "get", lambda: SimpleNamespace(extras={"positions": {"legs": legs}}))
    assert list(market._holdings()["SPX"]) == ["20270319"] and "RUT" not in market._holdings()   # closed = not held


# ------------------------------------------------------------------ bounce: IV is stored in percent
def test_bounce_reads_saved_iv_as_percent(monkeypatch):
    from trading_hub.api import stocks as api
    from trading_hub.stocks import options_data as OD
    monkeypatch.setattr(OD, "iv_last_date", lambda S, t: clock.us_date().isoformat())
    monkeypatch.setattr(OD, "iv_on", lambda S, d, t, fam: 13.79 if fam == "Yahoo" else None)
    iv, src = api._bounce_iv({}, None)("SPY")
    assert iv == pytest.approx(0.1379) and "Yahoo" in src


def test_bounce_refuses_an_impossible_iv():
    from trading_hub.stocks import bounce
    c = pd.Series([100 * 1.001 ** k for k in range(260)], index=pd.bdate_range("2025-12-15", periods=260))
    df = pd.DataFrame({"Open": c, "High": c * 1.005, "Low": c * 0.995, "Close": c})
    bad = bounce.ticker_view("SPY", df, (13.79, "Yahoo ATM IV"), today=date(2026, 12, 21))
    assert bad["plan"] is None and "1,379%" in bad["iv_missing"]
    good = bounce.ticker_view("SPY", df, (0.1379, "Yahoo ATM IV"), today=date(2026, 12, 21))
    assert good["plan"]["debit"] < good["plan"]["width"] and good["iv_missing"] is None


# ------------------------------------------------------------------ trade names: read as written, flag what is wrong
def _leg(qty, exp, strike, right="P", ticker="SPX"):
    return {"account": "MGN", "underlying": ticker, "symbol": ticker, "qty": qty, "expiry": exp, "expiry_listed": exp,
            "strike": float(strike), "right": right, "is_open": True}


BWB = [_leg(1, "2027-01-15", 7000), _leg(-2, "2027-01-15", 6900), _leg(1, "2027-01-15", 6700)]


@pytest.mark.parametrize("name", ["15 JAN.F49.MGN.SPX - 1 LOT", "2.15 JAN.A14.MGN.SPX - 1 LOT", "MGN.SPX.A14.0115 - 1 LOT", "JAN '27.F49.MGN.SPX - 1 LOT"])
def test_names_as_he_writes_them_pass(name):
    from trading_hub.positions import naming_check
    assert naming_check.check(name, "MGN", BWB) == ([], name)


@pytest.mark.parametrize(("name", "says", "fixed"), [
    ("15 FEB.F49.MGN.SPX - 1 LOT", "says 15 FEB", "15 JAN.F49.MGN.SPX - 1 LOT"),
    ("JNA '27.F49.MGN.SPX - 1 LOT", "JNA is not a month (JAN?)", "JAN '27.F49.MGN.SPX - 1 LOT"),
    ("15 JAN.F49.MGM.SPX - 1 LOT", "account reads MGM", "15 JAN.F49.MGN.SPX - 1 LOT"),
    ("15 JAN.F49.MGN.SPX - 3 LOTS", "says 3 lots, the legs are 1", "15 JAN.F49.MGN.SPX - 1 LOT"),
    ("15 JAN.F49.MGN.RUT - 1 LOT", "ticker SPX is not in the name", "15 JAN.F49.MGN.RUT - 1 LOT"),
])
def test_a_wrong_word_is_named_and_replaced(name, says, fixed):
    from trading_hub.positions import naming_check
    problems, got = naming_check.check(name, "MGN", BWB)
    assert len(problems) == 1 and problems[0].startswith(says) and got == fixed


def test_stock_structures_have_a_strategy_label():
    import re

    from trading_hub.risk import feed
    def label(n):
        return next((lab for lab, pats in feed.STRATS if any(re.search(p, n, re.I) for p in pats)), None)
    assert [label(f"19 FEB.{s}.MGN.XYZ - 1 LOT") for s in ("ZEBRA", "PMCC", "CSP")] == ["ZEBRA", "PMCC", "CSP"]


# ------------------------------------------------------------------ the IBKR statement token can be pasted in the hub
@pytest.fixture
def token_box(monkeypatch):
    from trading_hub.phone import crypt
    box = {}
    monkeypatch.setattr(crypt, "secret_get", lambda n: box.get(n))
    monkeypatch.setattr(crypt, "secret_set", lambda n, v: (box.pop(n, None) if v is None else box.__setitem__(n, v)) or "file")
    return box


def test_a_pasted_flex_token_wins_and_a_refused_one_is_dropped(token_box, monkeypatch):
    from fastapi.testclient import TestClient

    from trading_hub import state
    from trading_hub.app import app
    from trading_hub.pnl import flex
    c = TestClient(app, base_url="http://localhost:8800")
    h = {"X-Hub-Token": c.get("/api/shell").json()["token"]}
    post = lambda t: c.post("/api/pnl/flex/token", json={"token": t}, headers=h)  # noqa: E731
    assert c.post("/api/pnl/flex/token", json={"token": "123456789012"}).status_code in (401, 403)
    assert post("12 34").status_code == 422
    assert post("123456789012").status_code == 409 and not token_box          # no query id in the settings
    st = state.get()
    monkeypatch.setitem(st.settings, "pnl", {"flex": {"token": "OLDTOKEN1", "query_id": "42"}})
    used = []
    monkeypatch.setattr(flex, "run", lambda s, settings: used.append(flex.key(settings)["token"]) or {"error": "Token has expired."})
    r = post("123456789012")
    assert r.status_code == 502 and "expired" in r.json()["detail"] and not token_box and used == ["123456789012"]
    assert flex.key(st.settings)["token"] == "OLDTOKEN1"
    monkeypatch.setattr(flex, "run", lambda s, settings: {"ok": True, "detail": "NAV through 2026-12-21, 0 cash flow(s)"})
    assert post("123456789012").json()["ok"] and flex.key(st.settings)["token"] == "123456789012"
    assert "123456789012" not in str(c.get("/api/pnl").json())


# ------------------------------------------------------------------ BUG-23: a limit judged on stand-in volatilities
def _fly(acct, ivs, qty=8):
    legs = [(1, 6350, ivs[0]), (-2, 6500, ivs[1]), (1, 6600, ivs[2])]
    return {"id": f"{acct}:1", "name": f"{acct} F49", "account": acct, "underlying": "SPX", "strategy": "F49", "spot": 7350.0,
            "margin": 20000.0, "one_pnl": 0.0,
            "legs": [{"qty": q * qty, "strike": k, "right": "P", "expiry": "2027-02-05", "root": "SPXW", "am_settled": False,
                      "open_price": 20.0, "mark": {"mid": 20.0, "iv": iv}} for q, k, iv in legs]}


def _check(*trades, stress=0.01):
    from trading_hub.risk import limits
    grid = gap.gap_grid(list(trades), NOW)
    navs = {t["account"]: {"nav": 100000.0, "rate": 1.0} for t in trades}
    return {"status": "ok", "accounts": limits.evaluate(list(trades), navs, grid, {"stress": stress})}, grid


def test_a_stress_figure_on_stand_in_volatility_is_neither_over_nor_inside():
    lim, grid = _check(_fly("SMSF", (None, 0.253, 0.24)))             # the wing had no TWS volatility
    a = lim["accounts"][0]
    assert (grid["guessed"], grid["legs"]) == (1, 3) and a["stress"]["guessed"] == 1
    assert a["stress"]["pct"] > a["stress"]["limit"]                   # still shown, as an estimate
    assert a["over"] is False and a["alerts"] == [] and a["checked"] is False
    assert a["reason"] == "1 of 3 option legs have no live volatility, so the stress figure is an estimate"
    live, _ = _check(_fly("SMSF", (0.273, 0.253, 0.24)))
    b = live["accounts"][0]
    assert b["over"] is True and b["checked"] is True and b["stress"]["guessed"] == 0 and "over your 0.01% limit" in b["alerts"][0]


def test_worst_case_caps_still_count_without_volatility():
    from trading_hub.risk import limits
    t = _fly("SMSF", (None, None, None))                               # intrinsic value at expiry needs no volatility
    a = limits.evaluate([t], {"SMSF": {"nav": 100000.0, "rate": 1.0}}, gap.gap_grid([t], NOW), {"stress": 10, "cap:F49": 1})[0]
    assert a["over"] is True and "over your 1% cap" in a["alerts"][0]


def test_an_account_that_cannot_be_checked_takes_no_entries_and_does_not_stop_the_others():
    from trading_hub.session import check as C
    ivs, none = (0.273, 0.253, 0.24), (None, 0.253, 0.24)
    lim, _ = _check(_fly("SMSF", none), _fly("MGN", ivs), stress=90)
    c = C.limits(lim, "All")
    assert c["state"] == C.WARN and c["value"] == "SMSF can't be checked" and c["blocked"] == c["unsure"] == ["SMSF"] and c["open"] == ["MGN"]
    one = C.limits(lim, "SMSF")
    assert one["state"] == C.MISSING and "no live volatility" in one["sub"]
    v = C.verdict([one], "Full size")
    assert v["state"] == "no_entries" and v["label"] == "Manage only · data missing"
    assert C.limits(lim, "MGN")["state"] == C.OK
    both, _ = _check(_fly("SMSF", none), _fly("MGN", none))
    assert C.limits(both, "All")["state"] == C.MISSING and "MGN: 1 of 3" in C.limits(both, "All")["sub"]
    mixed, _ = _check(_fly("SMSF", none), _fly("MGN", ivs))
    m = C.limits(mixed, "All")
    assert m["state"] == C.FAIL and m["blocks"] and m["value"] == "MGN over a limit · SMSF can't be checked"
