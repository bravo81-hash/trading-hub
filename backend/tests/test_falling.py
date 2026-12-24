"""Falling-market tools (stocks/falling.py, docs/research/FALLING.md): the managed futures slice and the bear put spread."""
from datetime import datetime

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import calendar, clock
from trading_hub.stocks import falling as F
from trading_hub.stocks import macro

NOW = datetime(2026, 12, 23, 17, 0, tzinfo=clock.ET)
VOL = {"vix": 20.0, "vix3m": 21.0, "src": "close", "asof": "2026-12-23"}
RISK = {"per_account": {"MGN": {"nav": 150_000.0, "nav_currency": "AUD"}, "SMSF": {"nav": 90_000.0, "nav_currency": "AUD"}}}


def light(on=True):
    hist = [[f"d{i}", 7300.0 - i + 8 * (i % 3), 7400.0] for i in range(130)]
    return {"on": on, "since": "2026-11-19", "asof": "2026-12-23", "px": 7280.0, "avg": 7320.0, "line": 7246.8, "back": 7393.2, "hist": hist}


def bars(px, n=300, last="2026-12-23"):
    idx = pd.bdate_range(end=last, periods=n)
    return pd.DataFrame({"Close": [px * (0.9 + 0.1 * i / (n - 1)) for i in range(n)]}, index=idx)


FRAMES = {"DBMF": bars(30.0), "KMLM": bars(25.0), "CTA": bars(28.0), "SPY": bars(728.0)}


def leg(sym, qty, account="MGN"):
    return {"symbol": sym, "secType": "STK", "account": account, "qty": qty}


@pytest.fixture
def risk(monkeypatch):
    monkeypatch.setattr(macro, "fx_rates", lambda _r: {"AUD": 1.5, "USD": 1.0})
    return {**RISK, "_feed": {"balances": {"SMSF": {"TotalCashValue": 3000.0}}}}


def build(risk=None, positions=None, lt=None, vol=VOL, frames=FRAMES, cfg=None):
    return F.build(frames.get, light() if lt is None else lt, vol, risk, positions, now=NOW, cfg=cfg)


def test_the_side_comes_from_the_exposure_pages_light():
    below, above = F.side_of(light()), F.side_of(light(on=False))
    assert below["side"] == "below" and below["flips_at"] == 7393.2 and 0 <= below["rsi2"] <= 100
    assert above["side"] == "above" and above["flips_at"] == 7246.8
    r = build(lt={"why": "old closes"})
    assert r["trend"]["side"] is None and r["put"]["state"] is None and r["put"]["plan"] is None and r["put"]["why"] == "old closes"


def test_put_spread_is_only_for_a_bearish_view_and_never_a_signal():
    assert build()["put"]["state"] == "only_if_bearish"
    assert build(lt=light(on=False))["put"]["state"] == "not_now"


def test_put_spread_prices():
    p = build()["put"]["plan"]
    assert p["on"] == "XSP" and p["spot"] == 728.0 and p["buy"] > p["sell"] and 38 <= p["dte"] <= 52
    assert calendar.is_trading_day(datetime.fromisoformat(p["expiry"]).date())
    width = 100 * (p["buy"] - p["sell"])
    assert p["max_loss"] + p["max_gain"] == pytest.approx(width, abs=1) and 0.15 < p["max_loss"] / width < 0.6     # the range the test kept
    assert min(p["expiry_pnl"]) == -p["max_loss"] and max(p["expiry_pnl"]) == pytest.approx(p["max_gain"], abs=1)
    assert p["exit_pnl"][0] > 0 > p["exit_pnl"][-1] and p["exit_by"] == "2027-01-08"   # ten sessions, two holidays left out


@pytest.mark.parametrize("vol", [None, {}, {"vix": 20.0}, {**VOL, "asof": "2026-12-15"}])
def test_no_fresh_vix_prices_nothing(vol):
    r = build(vol=vol)["put"]
    assert r["plan"] is None and "VIX" in r["why"] and r["accounts"] == []


def test_slice_target_and_shares(risk):
    r = build(risk, {"legs": [leg("DBMF", 100)]})
    mgn = r["slice"]["accounts"][0]
    assert (mgn["target_usd"], mgn["held_usd"], mgn["act"]) == (10_000, 3000, "buy") and mgn["held_pct"] == 3.0
    assert {o["ticker"]: o["n"] for o in mgn["orders"]} == {"DBMF": 11, "KMLM": 133, "CTA": 119}
    smsf = r["slice"]["accounts"][1]
    assert smsf["held_usd"] == 0 and "free cash of $2,000" in smsf["why"] and sum(o["usd"] for o in smsf["orders"]) <= 2000
    near = build(risk, {"legs": [leg("DBMF", 111), leg("KMLM", 133), leg("CTA", 100)]})["slice"]["accounts"][0]
    assert near["act"] == "hold" and near["orders"] == []
    much = build(risk, {"legs": [leg("DBMF", 600)]})["slice"]["accounts"][0]
    assert much["act"] == "trim" and [o["ticker"] for o in much["orders"]] == ["DBMF"] and much["orders"][0]["n"] < 0   # trims, never sells one to buy another
    assert build(risk, {"legs": []}, cfg={"fund_pct": 20})["slice"]["accounts"][0]["target_usd"] == 20_000


def test_missing_stays_missing(risk):
    r = build(risk)["slice"]["accounts"][0]
    assert r["held_usd"] is None and r["act"] is None and "connect TWS" in r["why"]
    gone = build(risk, {"legs": []}, frames={**FRAMES, "CTA": None})
    assert gone["slice"]["funds"][2]["price"] is None and "CTA" in gone["slice"]["accounts"][0]["why"] and gone["slice"]["accounts"][0]["orders"] == []
    assert build(None, None)["slice"]["accounts"] == []


def test_spreads_fit_the_size_and_free_cash(risk):
    r = build(risk, {"legs": []}, cfg={"put_risk_pct": 3})["put"]
    mgn, smsf = r["accounts"]
    assert mgn["n"] == 3000 // r["plan"]["max_loss"] and mgn["usd"] <= 3000 and smsf["usd"] <= 1800


def test_the_refresh_downloads_the_funds():
    assert set(F.FUNDS) <= set(macro.needed())


def test_route_without_data_says_so():
    r = TestClient(app, base_url="http://localhost:8800").get("/api/stocks/falling")
    assert r.status_code == 200
    b = r.json()
    assert b["trend"]["side"] is None and b["trend"]["why"] and b["put"]["plan"] is None and [f["ticker"] for f in b["slice"]["funds"]] == list(F.FUNDS)


def test_the_phone_gets_it_and_an_empty_hub_sends_nothing(risk):
    from trading_hub.phone import payload
    assert "stocks/falling" in payload.PATHS
    d = payload.shape({"stocks/falling": build(risk, {"legs": []})})["falling"]
    assert d["put"]["plan"]["max_loss"] > 0 and len(d["put"]["plan"]["xs"]) == len(d["put"]["plan"]["exit_pnl"]) and d["slice"]["accounts"][0]["orders"]
    assert "evidence" not in d["slice"] and payload.shape({})["falling"] is None


def test_route_reads_the_saved_bars_the_light_and_the_one_vix_reading(monkeypatch):
    from types import SimpleNamespace as NS

    from trading_hub import snapshot, state
    from trading_hub.risk import exposure
    from trading_hub.stocks import data as D
    from trading_hub.stocks import service as SV
    monkeypatch.setattr(clock, "now_et", lambda n=None: n or NOW)
    monkeypatch.setattr(exposure, "lights", lambda _st: {"trend": light()})
    monkeypatch.setattr(snapshot, "get", lambda _st: NS(vol=VOL))
    S = SV.settings_for(state.get().settings)
    for t, df in FRAMES.items():
        D.write_cache(S, "yfinance", t, df.assign(Open=df["Close"], High=df["Close"], Low=df["Close"], Volume=1))
    b = TestClient(app, base_url="http://localhost:8800").get("/api/stocks/falling").json()
    assert b["cfg"]["fund_pct"] == 10 and all(f["price"] for f in b["slice"]["funds"]) and len(b["slice"]["chart"]["lines"]) == 4
    assert b["put"]["state"] == "only_if_bearish" and b["put"]["plan"]["max_loss"] > 0
