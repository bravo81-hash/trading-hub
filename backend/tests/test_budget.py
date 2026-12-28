"""One risk budget over every strategy (C24) and the book before and after a new trade (C25), 28 Dec 2026."""
from __future__ import annotations

import math
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.risk import badday, budget, exposure, impact, inputs, limits

client = TestClient(app, base_url="http://localhost:8800")
TOKEN = {"X-Hub-Token": security.TOKEN}
NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)


def leg(qty, strike, right="P", expiry="2027-01-15", px=3.0, **k):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": "X", "open_price": px, "mark": {"mid": px, "iv": .3, "quote": "live", "src": "bid/ask mid"}, **k}


def trade(tid, legs, und="SPX", spot=7000.0, account="MGN", strategy=None, **k):
    return {"id": tid, "trade_id": tid, "name": tid, "account": account, "underlying": und, "strategy": strategy, "opened": "2026-11-02T15:45:00-05:00", "spot": spot, "margin": 1000.0, "one_pnl": 0.0, "legs": legs, **k}


def held(sym, qty, px, account="MGN", kind="STK", mult=1):
    return {"id": f"held:{account}:{sym}:{kind}", "name": f"{qty:+} {sym} {'futures' if kind == 'FUT' else 'shares'}", "account": account, "underlying": "SPX" if kind == "FUT" else sym, "kind": kind, "qty": qty, "px": px, "usd": qty * px * mult}


def data(*trades, **k):
    return inputs.validate({"trades": list(trades), "spx": 7000.0, "margins": {"MGN": {"nav": 150_000.0, "rate": 1.5, "excess": 75_000.0}, "SMSF": {"nav": 90_000.0, "rate": 1.5, "excess": 30_000.0}}, **k})


def by(d):
    return {r["id"]: r for r in budget.rows(d)[0]}


def test_every_strategy_lands_on_one_budget():
    got = by(data(trade("a14", [leg(1, 6900), leg(-2, 6800), leg(1, 6600)], strategy="A14", margin=10_000.0), trade("csp", [leg(-1, 100, px=2.0)], "NVDA", 110.0),
                  trade("spread", [leg(1, 700, px=9.0), leg(-1, 670, px=4.0)], "XSP", 700.0), trade("bounce", [leg(1, 690, "C", px=8.0), leg(-1, 710, "C", px=3.0)], "SPY", 700.0),
                  held=[held("AAPL", 100, 200.0), held("DBMF", 100, 30.0), held("SPY", 10, 700.0), held("BIL", 100, 90.0)]))
    assert {k: (r["sleeve"], r["usd"]) for k, r in got.items()} == {
        "a14": ("index", 2800), "csp": ("stock_options", 1800), "spread": ("hedges", 500), "bounce": ("dips", 500),
        "held:MGN:AAPL:STK": ("stocks", 4000), "held:MGN:DBMF:STK": ("funds", 300), "index:MGN": ("dips", 700)}


def test_a_short_future_takes_away_from_what_he_is_long():
    mes = held("MES", -1, 7000.0, kind="FUT", mult=5)
    assert by(data(held=[held("SPY", 100, 700.0), mes]))["index:MGN"]["usd"] == 3500                       # 70,000 long less 35,000 short
    hedge = by(data(held=[held("AAPL", 500, 200.0), mes]))["index:MGN"]
    assert hedge["sleeve"] == "hedges" and hedge["usd"] == -3500
    assert by(data(held=[mes]))["index:MGN"]["usd"] == 3500                                                # nothing to hedge: a bet of its own


def test_shares_cover_a_short_call_once():
    call = lambda n: trade(n, [leg(-1, 110, "C", px=2.0)], "NVDA", 100.0)  # noqa: E731
    got = by(data(call("c1"), call("c2"), held=[held("NVDA", 100, 100.0)]))
    assert got["c1"]["usd"] == 0 and got["c2"]["usd"] is None and got["c2"]["how"] == "nothing caps its loss"


def test_what_has_no_figure_is_unknown_and_never_nothing():
    d = data(trade("x", [leg(1, 90, px=None)], "NVDA", 100.0), extra=[{**trade("e", [leg(1, 90, px=0.0)], "NVDA", 100.0), "trade_id": None}],
             held_out=[{"id": "h", "name": "+5 XYZ shares", "account": "MGN", "why": "no price", "size": True}, {"id": "b", "name": "bond", "account": "MGN", "why": "the hub doesn't price bonds", "size": False}])
    d["extra"][0]["legs"][0]["mark"]["mid"] = None
    items = budget.rows(d)[0]
    assert {r["id"]: r["usd"] for r in items} == {"x": None, "e": None, "h": None} and budget.used(items, "MGN") == {"usd": 0, "unknown": 3}
    assert [x["name"] for x in budget.build(d, {"budget": 25}, None, {"MGN": 1.0})["left_out"]] == ["bond"]


def test_over_the_line_is_an_alert_and_never_stops_the_day():
    d = data(trade("p", [leg(1, 6900, px=300.0)], strategy="ZEBRA", margin=None))
    run = lambda lim, items: limits.evaluate(d["trades"], d["margins"], {}, {"budget": lim}, 5, None, None, items)[0]  # noqa: E731
    items = budget.rows(d)[0]
    a = run(10, items)
    assert a["budget"]["over"] and not a["over"] and any("risk budget" in x for x in a["alerts"])
    b = run(90, [*items, {"id": "q", "name": "q", "account": "MGN", "sleeve": "stocks", "usd": None, "how": "no price"}])
    assert b["budget"]["unknown"] == 1 and not b["budget"]["over"] and b["tightest"] is None               # partly unknown: never called the tightest


def test_a_waiting_ticket_counts_at_its_bad_result():
    a14 = [({"left": 1, "qty": 1, "strike": 1, "right": "P"},)]
    assert budget.of_waiting("A14", 10_000, a14) == pytest.approx(2800)
    put = [([{"left": 2, "qty": -2, "strike": 100.0, "right": "P"}], -300.0)]
    assert budget.of_waiting("CSP", 19_700, put) == 3700                                                   # 20% of the strike on two, less the credit
    assert budget.of_waiting("", math.inf, put * 2) == math.inf


# ---------------------------------------------------------------- before and after
def body(legs, **kw):
    return {"symbol": "SPX", "account": "MGN", "strategy": "a14", "quantity": 1, "combos": [{"name": "x", "legs": [{**x, "tradingClass": "SPX"} for x in legs]}], **kw}


FLY = [{"qty": q, "strike": k, "right": "P", "expiry": "2027-01-15"} for q, k in ((1, 6900), (-2, 6800), (1, 6600))]


def test_before_is_the_exposure_page_and_one_lot_adds_to_it():
    d = data(trade("puts", [leg(-2, 6600)]), trade("s", [leg(-1, 6500)], account="SMSF"), held=[held("SPY", 20, 700.0)])
    t = badday.of_ticket(body(FLY), [110.0, 80.0, 40.0], 7000.0, NOW)
    r = impact.build(d, NOW, {}, t, "MGN", {"usd": 1, "how": "", "why": None}, [(7, 400.0), (8, None)])
    e = exposure.build(d, NOW)
    mgn, both = r["views"]
    assert mgn["id"] == "MGN" and mgn["nav"] == 100_000 and mgn["excess"] == 50_000 and both["id"] == "All" and both["excess"] == 70_000
    for v, accts in ((mgn, {"MGN"}), (both, {"MGN", "SMSF"})):
        assert v["slope"] == pytest.approx([sum(i["slope"][j] for i in e["items"] if i["account"] in accts) for j in range(len(e["moves"]))], abs=.3)
    after = exposure.build(data(*d["trades"], {**trade("new", []), "legs": t["legs"]}, held=d["held"]), NOW)
    j = r["moves"].index(-5)
    assert both["slope"][j] + r["lot"]["slope"][j] == pytest.approx(sum(i["slope"][j] for i in after["items"]), abs=.5)
    assert r["waiting"] == [7, 8] and r["waiting_usd"] == 400 and r["orders"] == 1


def lot(*orders, spot=100.0):
    legs = [[{"qty": q, "strike": float(k), "right": r, "expiry": "2027-01-15", "open_price": px} for q, k, r, px in o] for o in orders]
    return {"legs": sum(legs, []), "orders": [{"legs": x} for x in legs]}


def margin(t, acct="MGN", free=0.0, order="open", und="NVDA", spot=100.0):
    return impact.margin_of(t, acct, und, spot, free, order)


PUT90, PUT80, CALL110 = (-1, 90, "P", 1.0), (-1, 80, "P", .5), (-1, 110, "C", 2.0)


def test_margin_is_an_estimate_and_says_when_it_is_not_known():
    assert margin(lot([PUT90]))["usd"] == 1000 and margin(lot([PUT90]), "SMSF")["usd"] == 8900                 # 20% of 100 less the 10 it is out of the money
    assert margin(lot([(1, 100, "P", 5.0), PUT90]))["usd"] == 400                                              # a spread: what it costs
    assert margin(lot([(-1, 100, "P", 5.0), (1, 90, "P", 1.0)]))["usd"] == 600
    assert margin(lot([CALL110]))["usd"] is None and margin(None)["why"]
    assert margin(lot([PUT90]), order="close")["usd"] is None and margin(lot([PUT90]), spot=None)["usd"] is None


def test_shares_stand_behind_calls_and_never_behind_a_put():
    """Muse's review of PR 185: a covered call sold with a bare put showed no margin at all."""
    both = margin(lot([CALL110, PUT90]), free=100)
    assert both["usd"] == 1000 and both["lots"] == 1
    assert margin(lot([CALL110, PUT90]), "SMSF", free=100)["usd"] == 8700                                      # the strike less both credits
    one = margin(lot([CALL110]), free=250)
    assert one["usd"] == 0 and one["lots"] == 2                                                                # Gemini's: the shares cover two lots, not fifty
    assert margin(lot([CALL110], [CALL110]), free=100)["usd"] is None                                          # two orders can't use the same shares


def test_each_order_has_its_own_margin():
    assert margin(lot([PUT90], [PUT80]))["usd"] == 1800
    assert margin(lot([PUT90], [(1, 95, "C", 3.0), CALL110]))["usd"] == 1100


def test_a_ticket_on_the_way_takes_its_margin_and_its_shares():
    legs = lambda *xs: [{"qty": q, "left": abs(q), "strike": k, "right": r, "expiry": "20270115"} for q, k, r in xs]  # noqa: E731
    assert impact.of_waiting([(legs((-1, 90, "P")), -100.0)], "MGN", "NVDA", 100.0, 0.0) == (1000, 0.0)
    assert impact.of_waiting([(legs((-1, 110, "C")), -200.0)], "MGN", "NVDA", 100.0, 100.0) == (0, 100.0)
    assert impact.of_waiting([(legs((-1, 110, "C")), -200.0)], "MGN", "NVDA", 100.0, 0.0)[0] is None


def test_a_short_future_does_not_hedge_bonds_or_gold():
    mes, tlt, gld = held("MES", -2, 7000.0, kind="FUT", mult=5), held("TLT", 1000, 100.0), held("GLD", 300, 300.0)
    r = by(data(held=[tlt, gld, mes]))["index:MGN"]
    assert r["usd"] == 7000 and "up" in r["how"]                                                               # a bet of its own
    assert by(data(held=[tlt, held("EFA", 1000, 100.0), mes]))["index:MGN"]["usd"] == -7000


def test_waiting_calls_take_their_shares_first(monkeypatch):
    from trading_hub.api import stage
    call = {"id": 4, "symbol": "NVDA", "strategy": None, "rolling": False, "closing": False, "open": True, "cost": -200.0,
            "legs": [], "orders": [([{"qty": -1, "left": 1, "strike": 110.0, "right": "C", "expiry": "20270115"}], -200.0)]}
    monkeypatch.setattr(stage, "_on_the_way", lambda st, book, acct: [call, {**call, "id": 5}] if acct == "MGN" else [])
    d = data(held=[held("NVDA", 100, 100.0)])
    assert stage.waiting_bad(None, d, ["MGN", "SMSF"]) == [{"id": 4, "account": "MGN", "usd": 0}, {"id": 5, "account": "MGN", "usd": None}]
    assert stage._waiting(None, d, "MGN")[0][2] == math.inf                                                    # the worst-case caps keep their own measure


def test_a_ticket_without_a_price_still_shows_the_book_it_would_join(monkeypatch):
    d = data(trade("puts", [leg(-2, 6600)]))
    r = impact.build(d, NOW, {}, None, "MGN", impact.margin_of(None, "MGN", "SPX", None, 0.0, "open"), [])
    assert r["lot"] is None and r["why"] and any(r["views"][0]["slope"]) and r["margin"]["usd"] is None
    empty = impact.build(data(), NOW, {}, None, "SMSF", {"usd": None, "how": None, "why": "x"}, [])
    assert set(empty["views"][0]["slope"]) == {0.0}


def test_the_routes(monkeypatch):
    monkeypatch.setattr(inputs, "current", lambda st: {**data(trade("puts", [leg(-2, 6600)]), held=[held("SPY", 20, 700.0)]), "as_of": NOW.isoformat()})
    d = client.get("/api/risk/budget").json()
    assert d["status"] == "ok" and next(a for a in d["accounts"] if a["id"] == "MGN")["limit"] == limits.BUDGET
    x = client.get("/api/risk/limits").json()
    assert {r["id"] for r in x["budget"]} == {"puts", "index:MGN"} and x["accounts"][0]["budget"]["limit"] == limits.BUDGET
    c = client.post("/api/stage/check", json={**body(FLY), "source": "index"}, headers=TOKEN).json()
    assert c["impact"]["lot"] is None and c["impact"]["views"][0]["id"] == "MGN" and next(f for f in c["fits"] if f["key"] == "budget")["why"]
    assert state.get() is not None
