"""Exposure and hedge (C19): one model with the stress test, everything IBKR holds in it, and the lights that say when."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import numpy as np
import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import calendar, clock, security
from trading_hub.risk import exposure, feed, inputs, stress

client = TestClient(app, base_url="http://localhost:8800")
TOKEN = {"X-Hub-Token": security.TOKEN}
NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)


def leg(qty, strike, right="P", expiry="2027-01-15", **k):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": "X", "open_price": 3.0, "mark": {"mid": 3.0, "iv": .3, "quote": "live", "src": "bid/ask mid"}, **k}


def trade(tid, legs, und="SPX", spot=7000.0, account="MGN", **k):
    return {"id": tid, "name": tid, "account": account, "underlying": und, "strategy": None, "opened": "2026-11-02T15:45:00-05:00", "spot": spot, "margin": 1000.0, "legs": legs, **k}


def held(sym, usd, account="MGN"):
    return {"id": f"held:{account}:{sym}:STK", "name": f"{sym} shares", "account": account, "underlying": sym, "kind": "STK", "qty": 1, "px": abs(usd), "usd": usd}


def data(*trades, **k):
    return inputs.validate({"trades": list(trades), "spx": 7000.0, "margins": {"MGN": {"nav": 150_000.0, "rate": 1.5, "excess": 75_000.0}, "SMSF": {"nav": 90_000.0, "rate": 1.5, "excess": 30_000.0}}, **k})


def at(r, move, what="slope", n=0):
    return r["items"][n][what][r["moves"].index(move)]


def test_a_loss_here_is_the_loss_on_the_stress_test():
    d = data(trade("puts", [leg(-2, 6600)]), trade("nvda", [leg(-3, 180)], "NVDA", 200.0), held=[held("QQQ", 20_000.0)])
    links = {"NVDA": (1.8, .7), "QQQ": (1.2, .95)}
    r, g = exposure.build(d, NOW, links), stress.grid(d["trades"], NOW, {k: v[0] for k, v in links.items()}, held=d["held"])
    for i, t in enumerate(g["trades"]):
        for j, m in enumerate(g["moves"]):
            assert at(r, m, "pnl", i) == pytest.approx(t["cells"][stress.USUAL][j], abs=1)
    assert [i["corr"] for i in r["items"]] == [1.0, .7, .95]


def test_short_puts_get_longer_as_the_market_falls_and_shares_do_not():
    r = exposure.build(data(trade("puts", [leg(-1, 6600)]), held=[held("SPY", -14_000.0)]), NOW)
    assert 0 < at(r, 0) < at(r, -5) < at(r, -10)
    assert at(r, 0, n=1) == at(r, -10, n=1) == pytest.approx(-140) and at(r, -10, "pnl", 1) == pytest.approx(1400)


def test_a_book_of_shares_only_still_counts():
    r = exposure.build(data(held=[held("SPY", 14_000.0)]), NOW)
    assert r["status"] == "ok" and at(r, 0) == pytest.approx(140)
    assert exposure.build(data(), NOW)["status"] == "missing"
    p = stress.Book([], NOW, held=[held("RUT", 10_000.0)])
    own = p.change(np.array([-.05, -.05]), own={"RUT": np.array([-.02, np.nan])})
    assert own[:, 0] == pytest.approx([-200, -600])                       # its own move that day, else by its beta


def test_what_a_trade_cost_does_not_matter_and_a_leg_ibkr_no_longer_holds_is_not_counted():
    r = exposure.build(data(trade("a", [leg(-1, 6600)]), trade("b", [leg(-1, 6600, open_price=None)], realized_missing=True), trade("c", [leg(-1, 6600), leg(5, 6000, gone=True)]),
                            trade("closed", [leg(1, 6600, gone=True)])), NOW)
    assert at(r, 0, n=0) == at(r, 0, n=1) == at(r, 0, n=2) and [s["name"] for s in r["skipped"]] == ["closed"]


def test_accounts_say_which_is_the_smsf_and_money_is_in_us_dollars():
    r = exposure.build(data(trade("a", [leg(-1, 6600)], account="SMSF")), NOW)
    assert r["accounts"] == [{"id": "MGN", "smsf": False, "nav": 100_000.0, "excess": 50_000.0}, {"id": "SMSF", "smsf": True, "nav": 60_000.0, "excess": 20_000.0}]


def test_the_put_needs_a_recorded_volatility():
    ks = list(range(5500, 7600, 100))
    ok = exposure.build(data(trade("a", [leg(-1, 6600)]), smiles={"SPX": {"20270115": [ks, [.2] * len(ks)]}}), NOW, None, "2026-11-30")
    assert ok["put"]["strike"] == 665 and ok["put"]["expiry"] == "2027-01-15" and ok["put"]["cost"] > 0 and ok["put"]["pnl"][0] > 0 > ok["put"]["pnl"][-1] and ok["put"]["slope"][0] < ok["put"]["slope"][20] < 0
    assert min(ok["put"]["pnl"]) >= -ok["put"]["cost"] - 1                 # it can't lose more than it costs
    for smiles in ({}, {"SPX": {"20261204": [ks, [.2] * len(ks)]}}, {"SPX": {"20270115": [ks[-5:], [.2] * 5]}}):
        r = exposure.build(data(trade("a", [leg(-1, 6600)]), smiles=smiles), NOW, None, "2026-11-30")
        assert r["put"] is None and r["put_why"]
    r = exposure.build(data(trade("a", [leg(-1, 6600)]), smiles={"SPX": {"20270115": [ks, [.2] * len(ks)]}}), NOW)
    assert r["put"] is None and "no recorded SPX option prices" in r["put_why"]          # volatility of an unknown day prices nothing


def test_the_put_is_a_standard_monthly_and_its_volatility_is_dated():
    ks = list(range(5500, 7600, 100))
    d = lambda e: data(trade("a", [leg(-1, 6600)]), smiles={"SPX": {e: [ks, [.2] * len(ks)]}})  # noqa: E731
    r = exposure.build(d("20270112"), NOW, None, "2026-11-30")["put"]     # a Tuesday SPX lists and SPY may not
    assert (r["expiry"], r["iv_expiry"], r["iv_day"], r["strike"] % 5) == ("2027-01-15", "2027-01-12", "2026-11-30", 0)
    assert "2026-11-10" in exposure.build(d("20270115"), NOW, None, "2026-11-10")["put_why"]


def test_what_is_left_out_says_if_a_size_can_still_be_trusted():
    bad = trade("nospot", [leg(-1, 100)], "KO", None)
    out = [{"name": "BHP", "account": "MGN", "why": "priced in AUD", "size": False}]
    r = exposure.build(data(trade("puts", [leg(-1, 6600)]), bad, trade("closed", [leg(1, 6600, gone=True)]), held_out=out), NOW)
    assert {s["name"]: s["size"] for s in r["skipped"]} == {"nospot": True, "closed": False, "BHP": False}


# ------------------------------------------------------------------ what IBKR holds
def test_shares_and_index_futures_are_counted_and_the_rest_is_named():
    def pos(sym, sec, qty, con, mult="", cur="USD"):
        return NS(account="U1", position=qty, contract=NS(symbol=sym, secType=sec, conId=con, multiplier=mult, currency=cur))
    rows = feed.shares([pos("SPY", "STK", -10, 1), pos("MES", "FUT", -2, 2, "5"), pos("BHP", "STK", 100, 3, cur="AUD"), pos("GC", "FUT", 1, 4, "100"), pos("KO", "STK", 5, 5)],
                       {("U1", 1): {"market_value": -7000.0}, ("U1", 3): {"market_value": 4000.0}}, lambda _: "MGN")
    got, out = feed.holdings(rows, {"SPX": 7000.0})
    assert [(h["name"], h["underlying"], h["usd"]) for h in got] == [("−10 SPY shares", "SPY", -7000.0), ("−2 MES futures", "SPX", -70_000.0)]
    assert [(o["name"], o["why"]) for o in out] == [("+100 BHP shares", "priced in AUD"), ("+1 GC futures", "a future the hub can't tie to SPX or RUT"), ("+5 KO shares", "no price")] and [o["size"] for o in out] == [False, False, True]


def test_what_the_hub_cannot_price_is_named_and_an_index_option_on_futures_warns_about_size():
    row = lambda sym, kind: {"account": "MGN", "symbol": sym, "kind": kind, "qty": -2.0, "mult": 50.0, "currency": "USD", "px": None}  # noqa: E731
    got, out = feed.holdings([row("ES", "FOP"), row("GC", "FOP"), row("T 4 08/15/34", "BOND")], {"SPX": 7000.0})
    assert got == [] and [(o["name"], o["size"]) for o in out] == [("−2 ES options on futures", True), ("−2 GC options on futures", False), ("−2 T 4 08/15/34 bonds", False)]
    assert out[0]["why"] == "the hub doesn't price options on futures"


def test_options_the_one_report_lacks_are_priced_and_what_he_closed_is_out():
    mark = lambda strike, qty: {"account": "MGN", "tradingClass": "SPXW", "underlying": "SPX", "expiry": "20270115", "right": "P", "strike": strike, "qty": qty, "mid": 5.0, "quote": "live", "price_src": "bid/ask mid", "iv": .2, "spot": 7000.0}  # noqa: E731
    one = lambda strike, qty: {"qty": qty, "strike": strike, "right": "P", "expiry": "20270115", "tradingClass": "SPXW", "open_price": 4.0}  # noqa: E731
    d = feed.build([{"account": "G", "trade_id": "1", "trade_name": "x", "underlying": "SPX", "legs": [one(6600.0, -2), one(6000.0, 1)]}], [], [mark(6600.0, -3), mark(6500.0, 4)], {"G": "MGN"}, {}, NOW)
    v = inputs.validate(d)
    assert [(lg["strike"], lg["qty"]) for lg in v["trades"][0]["legs"]] == [(6600.0, -2)]      # the 6000 put was closed: the account still shows more than that (C28)
    assert [(t["name"], [(lg["strike"], lg["qty"]) for lg in t["legs"]]) for t in v["extra"]] == [("SPX options not in ONE", [(6600.0, -1.0), (6500.0, 4.0)])]
    held_by_ibkr = exposure.build(inputs.validate({"trades": [trade("all", [{**leg(-3, 6600), "mark": v["extra"][0]["legs"][0]["mark"], "root": "SPXW"}, {**leg(4, 6500), "mark": v["extra"][0]["legs"][0]["mark"], "root": "SPXW"}])]}), NOW)
    r = exposure.build(v, NOW)
    assert at(r, 0) + at(r, 0, n=1) == pytest.approx(at(held_by_ibkr, 0), abs=.3)


# ------------------------------------------------------------------ when
def history(*ends, n=260):
    days = [d.isoformat() for d in calendar.trading_days((NOW - timedelta(days=700)).date(), datetime(2026, 11, 30).date())][-n - len(ends):]
    return dict(zip(days, [100.0] * n + list(ends), strict=True))


def test_the_trend_light_needs_one_percent_either_way():
    on = lambda *e: exposure.triggers(history(*e), None, None, NOW)["trend"]  # noqa: E731
    assert not on(99.5)["on"] and on(98.0)["on"] and on(98.0, 100.5)["on"] and not on(98.0, 101.5)["on"]
    t = on(98.0, 99.9)
    assert t["since"] == sorted(history(98.0, 99.9))[-2] and t["line"] < t["avg"] < t["back"] and len(t["hist"]) <= 130
    assert t["hist"][-1][:2] == [sorted(history(98.0, 99.9))[-1], 99.9]   # a short history still draws, each close on its own day
    assert exposure.triggers(history(98.0), 97.0, None, NOW)["trend"]["px"] == 97.0


def test_a_light_without_data_is_neither_on_nor_off():
    old = {d: v for d, v in history(98.0).items() if d < "2026-11-20"}
    for spx in ({}, dict(list(history().items())[:150]), old):
        assert "on" not in exposure.triggers(spx, 7000.0, None, NOW)["trend"]
    c = exposure.triggers({}, None, {"term": 1.02}, NOW)["curve"]
    assert c["on"] and "on" not in exposure.triggers({}, None, None, NOW)["curve"]
    assert "on" not in exposure.triggers({}, None, {"term": 1.02, "asof": "2026-11-20"}, NOW)["curve"] and exposure.triggers({}, None, {"term": 1.02, "asof": "2026-11-30"}, NOW)["curve"]["on"]


def test_the_routes(monkeypatch):
    d = {**data(trade("puts", [leg(-1, 6600)])), "as_of": NOW.isoformat(), "demo": True}
    monkeypatch.setattr(inputs, "current", lambda _: d)
    r = client.get("/api/risk/exposure").json()
    assert r["status"] == "ok" and set(r["triggers"]) == {"trend", "curve"} and r["level"] == {"value": exposure.LEVEL, "own": False} and r["demo"]
    assert client.post("/api/risk/exposure/level", json={"value": 2}).status_code in (401, 403)
    for bad in (0, 99, "x", True):
        assert client.post("/api/risk/exposure/level", json={"value": bad}, headers=TOKEN).status_code == 422
    assert client.post("/api/risk/exposure/level", json={"value": 2}, headers=TOKEN).json()["level"] == {"value": 2.0, "own": True}
    assert client.post("/api/risk/exposure/level", json={"value": None}, headers=TOKEN).json()["level"]["own"] is False
    assert exposure.level_of(state.get())["value"] == exposure.LEVEL
    monkeypatch.setattr(inputs, "current", lambda _: None)
    assert client.get("/api/risk/exposure").json()["status"] == "missing"


def test_the_phone_gets_the_same_figures_and_a_missing_view_stays_missing():
    from trading_hub.phone import payload
    r = exposure.build(data(trade("puts", [leg(-1, 6600)])), NOW)
    raw = {**r, "triggers": exposure.triggers(history(98.0), None, None, NOW), "level": {"value": 1.5, "own": False}}
    x = payload.shape({"risk/exposure": raw})["exposure"]
    assert x["items"][0]["slope"] == r["items"][0]["slope"] and x["moves"] == r["moves"] and x["accounts"][1]["smsf"] and x["margin"]["MES"] == exposure.MARGIN["MES"]
    assert x["triggers"]["trend"]["on"] and x["triggers"]["trend"]["hist"][-1][0] == max(history(98.0)) and "on" not in x["triggers"]["curve"]
    raw = {**raw, "beta_guessed": ["NVDA"], "skipped": [{"name": "x", "account": "MGN", "why": "no price", "size": True}], "items": [{**r["items"][0], "soft": "one leg guessed"}]}
    x = payload.shape({"risk/exposure": raw})["exposure"]
    assert x["skipped"][0]["size"] and x["beta_guessed"] == ["NVDA"] and x["items"][0]["soft"] == "one leg guessed"
    assert payload.shape({"risk/exposure": {"status": "missing", "why": "no marks"}})["exposure"].get("status") != "ok"


def test_no_part_of_the_phone_copy_was_lost_in_a_merge():
    from trading_hub.phone import payload
    assert {"stocks/leaders", "stocks/bounce?live=false", "risk/exposure", "risk/stress", "risk/limits"} <= set(payload.PATHS) and len(payload.PATHS) == len(set(payload.PATHS))
    assert {"leaders", "dips", "exposure", "stress", "limits"} <= set(payload.shape({}))
