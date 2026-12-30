"""The stress test (C13): the whole book on a grid of moves and volatility, and the past replayed on it."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import calendar, clock
from trading_hub.risk import inputs, model, stress, volmove

client = TestClient(app, base_url="http://localhost:8800")
NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)
MARGINS = {"MGN": {"nav": 100_000.0, "rate": 1.0}}


def leg(qty, strike, right, expiry="2027-01-15", mid=3.0, iv=.3):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": "X", "open_price": 3.0, "mark": {"mid": mid, "iv": iv, "quote": "live", "src": "bid/ask mid"}}


def trade(tid, legs, und="SPX", spot=100.0, account="MGN"):
    return {"id": tid, "name": tid, "account": account, "underlying": und, "strategy": None, "opened": "2026-11-02T15:45:00-05:00", "spot": spot, "margin": 1000.0, "legs": legs}


def book(*trades):
    return inputs.validate({"trades": list(trades)})["trades"]


PUT = trade("put", [leg(-1, 95, "P")])


def cell(g, move, iv, n=0):
    """`iv`: points of 30-day volatility, or "usual" / "crash"."""
    row = next(i for i, r in enumerate(g["rows"]) if iv in (r["key"], r.get("iv")))
    return g["trades"][n]["cells"][row][g["moves"].index(move)]


def test_nothing_happens_in_the_middle_and_a_short_put_fears_a_fall_and_volatility():
    g = stress.grid(book(PUT), NOW, margins=MARGINS)
    assert cell(g, 0, 0) == 0 and cell(g, -10, 0) < cell(g, -5, 0) < 0 < cell(g, 5, 0) and cell(g, 0, 10) < 0 < cell(g, 0, -5)
    assert g["trades"][0]["id"] == "put" and [r["key"] for r in g["rows"][:3]] == ["usual", "crash", "iv"] and cell(g, 0, "usual") == cell(g, 0, "crash") == 0


def test_a_fall_is_judged_by_what_fixed_strikes_did_and_the_crash_case_is_harsher():
    g = stress.grid(book(PUT, trade("rut", [leg(-1, 95, "P")], "RUT")), NOW)
    i = g["moves"].index(-10)
    assert g["rows"][stress.USUAL]["pts"][i] == 6.5 and g["rows"][stress.CRASH]["pts"][i] == 15
    for n in (0, 1):
        assert cell(g, -10, "crash", n) < cell(g, -10, "usual", n) < cell(g, -10, 0, n) < 0
    assert cell(g, 5, "crash") == cell(g, 5, "usual")                                          # a rise is no crash
    b = stress.Book(book(trade("rut", [leg(-1, 95, "P", "2026-12-31")], "RUT")), NOW)
    m = np.array([-.10])
    assert b.usual(m)[0, 0] == pytest.approx(b.change(m, dv=np.array([.065 * model.RUT_BETA]))[0, 0])      # RUT options answer to RUT's own fall
    assert volmove.past(-.05, .10) == pytest.approx(.03) and volmove.usual(np.array([.02]))[0] == pytest.approx(-.013)


def test_a_stock_trade_never_makes_the_crash_row_milder():
    """BUG-168: bought stock options were given the index's whole jump as a gain, though a stock's own jump was never measured."""
    long, short = trade("long", [leg(1, 95, "C")], "AAPL"), trade("short", [leg(-1, 95, "P")], "AAPL")
    g = stress.grid(book(long, short, trade("spx", [leg(1, 90, "P")])), NOW, {"AAPL": 1.0})
    for m in (-5, -10, -20):
        assert cell(g, m, "crash", 0) == cell(g, m, "usual", 0) < 0                            # the extra points would help it: not counted
        assert cell(g, m, "crash", 1) < cell(g, m, "usual", 1) < 0                             # they hurt it: counted
        assert cell(g, m, "crash", 2) > cell(g, m, "usual", 2)                                 # the index was measured: a hedge keeps its gain


def test_a_cell_is_the_same_black_scholes_as_the_other_risk_graphs():
    legs = [leg(-1, 95, "P", "2026-12-31")]                                     # 30 days: the volatility shift arrives in full
    t = model.prep(book(trade("a", legs))[0], NOW)
    secs = t["legs"][0]["exp_at"].timestamp() - NOW.timestamp()
    from trading_hub.core import pricing
    worth = lambda s, v: pricing.bs_price(s, 95, secs / model.YEAR_S, 0, 0, v, "P")  # noqa: E731
    reach = min(1.0, (30 * 86400 / secs) ** .5)
    want = -100 * (worth(90, .3 + .20 * reach) - worth(100, .3))
    assert cell(stress.grid(book(trade("a", legs)), NOW), -10, 20) == pytest.approx(want, abs=1)


def test_a_long_option_takes_less_of_a_volatility_jump_than_a_month_old_one():
    g = stress.Book(book(trade("near", [leg(1, 100, "C", "2026-12-31")]), trade("far", [leg(1, 100, "C", "2028-12-15")])), NOW)
    assert g.reach[0] == pytest.approx(1, abs=.02) and g.reach[1] < .25


def test_stocks_move_by_their_beta_and_a_guess_is_named():
    legs = [leg(-1, 95, "P")]
    b = book(trade("calm", legs, "KO"), trade("wild", legs, "NVDA"), trade("new", legs, "NEWCO"), trade("rut", legs, "RUT"))
    g = stress.grid(b, NOW, {"KO": .5, "NVDA": 2.0})
    assert g["beta_guessed"] == ["NEWCO"] and [t["beta"] for t in g["trades"]] == [.5, 2.0, 1.0, model.RUT_BETA]
    assert cell(g, -10, 0, 1) < cell(g, -10, 0, 3) < cell(g, -10, 0, 2) < cell(g, -10, 0, 0) < 0


def test_beta_is_measured_on_days_both_have_and_needs_enough_of_them():
    days = [d.isoformat() for d in calendar.trading_days(datetime(2025, 9, 1).date(), NOW.date())]
    r = np.random.default_rng(1).normal(0, .01, len(days))
    spx, twice = dict(zip(days, 100 * np.cumprod(1 + r), strict=True)), dict(zip(days, 50 * np.cumprod(1 + 2 * r), strict=True))
    assert stress.beta_of(twice, spx) == pytest.approx(2, abs=.02)
    inverse = dict(zip(days, 50 * np.cumprod(1 - r), strict=True))
    assert stress.beta_of(inverse, spx) == pytest.approx(-1, abs=.02)                    # an inverse fund gains in a fall
    assert stress.beta_of(dict(list(twice.items())[-60:]), spx) is None and stress.beta_of({}, spx) is None


def test_a_trade_without_a_price_is_left_out_by_name():
    g = stress.grid(book(PUT, {**PUT, "id": "blank", "name": "blank", "spot": None}), NOW)
    assert [t["id"] for t in g["trades"]] == ["put"] and g["skipped"][0]["name"] == "blank" and g["skipped"][0]["why"]
    assert stress.grid([], NOW)["status"] == "missing"


# ------------------------------------------------------------------ the past
def history(crash=-.12, vix_up=30.0):
    days = [d.isoformat() for d in calendar.trading_days(datetime(2024, 1, 2).date(), datetime(2026, 11, 30).date())]
    r = np.random.default_rng(3).normal(0, .006, len(days))
    at = days.index("2024-08-05")
    r[at] = crash
    spx = dict(zip(days, 5000 * np.cumprod(1 + r), strict=True))
    vix = dict.fromkeys(days, 16.0)
    for d in days[at:at + 3]:
        vix[d] = 16.0 + vix_up
    return spx, vix, days


def test_what_ibkr_holds_without_a_price_is_named_too():
    """BUG-151: a short ES put the hub can't price left the curve clean and said nothing."""
    out = [{"id": "held:MGN:ES", "name": "ES put", "account": "MGN", "why": "an option on a future"}, {"id": "held:SMSF:X", "name": "bond", "account": "SMSF", "why": "no price"}]
    assert [s["name"] for s in stress.grid(book(PUT), NOW, out=out)["skipped"]] == ["ES put", "bond"]
    assert [s["name"] for s in stress.past(book(PUT), NOW, {}, {}, account="MGN", out=out)["skipped"]] == ["ES put"]


def test_the_worst_day_is_the_crash_with_who_made_it():
    spx, vix, days = history()
    p = stress.past(book(PUT, trade("call", [leg(-1, 110, "C")])), NOW, spx, vix, margins=MARGINS)
    w = p["worst"][0]
    assert p["status"] == "ok" and p["n"] == len(days) - 1 and (w["date"], w["label"]) == ("2024-08-05", "Yen carry unwind") and w["by"][0]["id"] == "put"
    assert w["pnl"] < p["tail"] <= p["in100"] < p["in20"] < p["median"] and w["move"] == pytest.approx(-12) and sum(p["hist"]["count"]) == p["n"] and p["nav"] == 100_000
    assert p["crash"]["worst"] < w["pnl"] and p["crash"]["worst_day"] == "2024-08-05" and p["crash"]["tail"] <= p["crash"]["in100"] < p["in100"]
    assert sum(x["pnl"] for x in w["by"]) == pytest.approx(w["pnl"], abs=1)


def test_a_stocks_own_options_never_make_a_past_crash_milder():
    """BUG-184: the Crash figures of the past days gave a bought stock option the VIX's whole jump as a gain, as BUG-168 did on the grid."""
    spx, vix, _ = history()
    p = lambda und, n: stress.past(book(trade("x", [leg(n, 95, "C")], und)), NOW, spx, vix, betas={"AAPL": 1.0}, margins=MARGINS)  # noqa: E731
    bought, sold, index = p("AAPL", 1), p("AAPL", -1), p("SPX", 1)
    assert bought["crash"]["worst"] == pytest.approx(bought["worst"][0]["pnl"]) and sold["crash"]["worst"] <= sold["worst"][0]["pnl"]
    assert index["crash"]["worst"] > index["worst"][0]["pnl"]


def test_a_falling_vix_never_takes_volatility_below_nothing():
    spx, vix, _ = history(vix_up=60.0)
    p = stress.past(book(trade("long", [leg(1, 100, "C", iv=.12)])), NOW, spx, vix)
    assert all(np.isfinite(x) for row in p["cloud"] for x in row[:2])


def test_overlapping_weeks_are_one_bad_week():
    spx, vix, days = history()
    w = stress.past(book(PUT), NOW, spx, vix, span="week")["worst"]
    got = sorted(days.index(x["date"]) for x in w)
    assert min(b - a for a, b in zip(got, got[1:], strict=False)) >= 5


def test_the_share_of_nav_needs_every_account_and_too_little_history_says_so():
    spx, vix, days = history()
    two = book(PUT, trade("b", [leg(-1, 95, "P")], account="SMSF"))
    assert stress.past(two, NOW, spx, vix, margins=MARGINS)["nav"] is None and stress.past(two, NOW, spx, vix, account="MGN", margins=MARGINS)["nav"] == 100_000
    few = {d: spx[d] for d in days[-100:]}
    assert stress.past(two, NOW, few, vix)["status"] == "missing"


def test_the_routes(monkeypatch):
    data = {**inputs.validate({"trades": [PUT]}), "as_of": NOW.isoformat(), "demo": False}
    monkeypatch.setattr(inputs, "current", lambda _: data)
    r = client.get("/api/risk/stress").json()
    assert r["status"] == "ok" and len(r["trades"][0]["cells"]) == len(r["rows"]) and r["as_of"]
    assert client.get("/api/risk/stress/past", params={"span": "year"}).status_code == 422
    r = client.get("/api/plan/odds").json()["trades"]["put"]
    assert (r["odds"] is None) == bool(r["why"]) and set(r["target"]) == {"usd", "at"}
    monkeypatch.setattr(inputs, "current", lambda _: None)
    assert client.get("/api/risk/stress").json()["status"] == "missing" and client.get("/api/plan/odds").json()["status"] == "missing"


def test_later_the_same_move_has_time_in_it(monkeypatch):
    b = book(trade("A", [leg(-1, 90, "P")]))
    now, late = stress.grid(b, NOW), stress.grid(b, NOW, days=21)
    assert now["days"] == 0 and late["days"] == 21
    assert cell(now, 0, 0) == 0 < cell(late, 0, 0)          # a sold put earns while nothing moves
    assert cell(late, -20, 0) < 0
