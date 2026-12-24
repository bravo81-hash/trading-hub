"""The trade finder (G28): from his view to the structures that make most if he is right."""
from __future__ import annotations

from datetime import date

import pytest

from trading_hub.api import modeler as AM
from trading_hub.modeler import chain as C
from trading_hub.modeler import figures as F
from trading_hub.modeler import finder as FD
from trading_hub.modeler import shapes as S

from test_modeler import NOW, SET, book, demo, post  # noqa: F401  (book is a fixture)

BY = date(2027, 1, 8)


def look(target, risk=1000.0, by=BY, spot=100.0, iv=.30):
    ch = demo(spot=spot, iv=iv, days=())
    near, later = FD.expiries(ch, by, NOW)
    for e in (near, later):
        C.add_demo(ch, C.wants_of(ch, e, NOW) + FD.wants(ch, [e], target), SET, NOW)
    return ch, FD.find(ch, target, by, risk, near, later, NOW)


def top(x, mode="balanced"):
    return [x["rows"][i] for i in x["best"][mode]]


def test_the_expiries_cover_his_date_and_a_later_one():
    ch = demo(days=())
    near, later = FD.expiries(ch, BY, NOW)
    assert near == "2027-01-15" and later > near                    # the monthly a week later, not the weekly of the day
    with pytest.raises(S.NoShape):
        FD.expiries(ch, date(2029, 1, 5), NOW)
    assert FD.date_close(date(2026, 12, 25)).date() == date(2026, 12, 24)      # a holiday means the session before it


def test_a_rise_finds_trades_that_rise_and_a_fall_ones_that_fall():
    _, up = look(110.0)
    _, dn = look(90.0)
    assert {"bull_call", "long_call"} <= {r["key"] for r in up["rows"].values()} and not {"long_put", "bear_put", "bear_call"} & {r["key"] for r in up["rows"].values()}
    assert "bear_put" in {r["key"] for r in dn["rows"].values()} and not {"long_call", "bull_call", "csp"} & {r["key"] for r in dn["rows"].values()}
    for x in (up, dn):
        for r in x["rows"].values():
            assert r["gain"] > 0 and 0 < -r["max_loss"] <= 1000 and r["lots"] >= 1
            assert sum(leg["qty"] for leg in r["legs"] if leg["right"] == "C") >= 0        # never a bare short call


def test_the_figures_are_the_modelers_own():
    ch, x = look(110.0)
    r = next(r for r in x["rows"].values() if r["key"] == "bull_call")
    p = F.added_part(ch, [{**leg, "qty": leg["qty"] * r["lots"]} for leg in r["legs"]], NOW)
    o = F.outcome([p], p.first, 100.0)
    assert r["max_loss"] == pytest.approx(o["max_loss"], abs=1) and r["max_gain"] == pytest.approx(o["max_gain"], abs=1)
    assert r["right"] == pytest.approx(p.pnl(110.0, FD.date_close(BY)), abs=1) and r["flat"] == pytest.approx(p.pnl(100.0, FD.date_close(BY)), abs=1)
    assert r["cost"] == pytest.approx(p.cost, abs=1)


def test_each_order_puts_its_own_winner_first():
    _, x = look(106.0)
    pay, odds, mid = top(x, "payoff"), top(x, "odds"), top(x)
    assert [r["roc"] for r in pay] == sorted((r["roc"] for r in pay), reverse=True) and pay[0]["roc"] >= odds[0]["roc"]
    assert odds[0]["pop"] >= pay[0]["pop"] and all(r["roc"] >= FD.MIN_ODDS_ROC for r in odds)
    assert [r["roc"] * r["pop"] for r in mid] == sorted((r["roc"] * r["pop"] for r in mid), reverse=True)
    for m in (pay, odds, mid):
        assert len({r["key"] for r in m}) == len(m) <= FD.SHOW              # one of each kind, not eight spreads a strike apart


def test_a_small_purse_leaves_out_what_risks_more_and_says_how_many():
    _, big = look(103.0, 20_000.0)
    _, small = look(103.0, 150.0)
    assert small["out"]["risk"] > big["out"]["risk"] and all(-r["max_loss"] <= 150 for r in small["rows"].values())


def test_a_price_that_stands_still_is_a_view_too():
    _, x = look(100.0)
    assert {"calendar", "call_fly", "put_fly"} & {r["key"] for r in top(x, "payoff")} and all(r["right"] == r["flat"] for r in x["rows"].values())


def test_a_wide_market_is_left_out():
    ch, x = look(110.0)
    for q in ch["quotes"].values():
        if q["mid"]:
            q["bid"], q["ask"] = q["mid"] * .6, q["mid"] * 1.4
    near, later = x["near"], x["later"]
    y = FD.find(ch, 110.0, BY, 1000.0, near, later, NOW)
    assert y["out"]["wide"] > x["out"]["wide"] and len(y["rows"]) < len(x["rows"])


def test_the_page_gets_an_answer_and_bad_input_gets_words(book):  # noqa: F811
    x = post("find", {"ticker": "XYZ", "target": 110, "by": "2027-01-08", "risk": 1000, "account": "MGN"})
    r = x["rows"][x["best"]["balanced"][0]]
    assert x["head"]["ticker"] == "XYZ" and len(x["xs"]) == len(r["curve"]) == len(r["expiry"]) and r["events"]["unknown"] in (True, False)
    built = post("figures", {"ticker": "XYZ", "scenarios": [{"id": "A", "name": r["name"], "shape": r["key"], "lots": r["lots"], "legs": r["legs"]}], "account": "MGN"})["scenarios"][0]
    assert built["status"] == "ok" and built["figures"]["max_loss"] == pytest.approx(r["max_loss"], abs=2)      # the Modeler opens it with the same risk
    for bad in ({"target": "x"}, {"by": "2026-12-01"}, {"by": "2030-01-01"}, {"risk": 1}, {"target": 900}):
        post("find", {"ticker": "XYZ", "target": 110, "by": "2027-01-08", "risk": 1000, **bad}, 422)


@pytest.mark.parametrize("mdt,live,want", [(1, True, None), (3, False, "delayed"), (2, False, "frozen"), (None, True, None)])
def test_a_trade_built_on_late_prices_says_so(mdt, live, want):                 # BUG-132: only the age was looked at
    ch = demo(spot=100.0, iv=.30, days=())
    near, later = FD.expiries(ch, BY, NOW)
    for e in (near, later):
        C.add_demo(ch, C.wants_of(ch, e, NOW) + FD.wants(ch, [e], 110.0), SET, NOW)
    for q in ch["quotes"].values():
        q.update(live=live, **({"mdt": mdt} if mdt else {}))
    rows = FD.find(ch, 110.0, BY, 1000.0, near, later, NOW)["rows"].values()
    assert rows and {r["late"] for r in rows} == {want}


def test_late_prices_are_named_only_where_the_top_line_does_not_say_it(book, monkeypatch):  # noqa: F811
    monkeypatch.setattr(FD.quotes, "not_live", lambda q: "delayed")
    ask = {"ticker": "XYZ", "target": 110, "by": "2027-01-08", "risk": 1000, "account": "MGN"}
    real = AM._head
    for source, is_open, want in (("tws", True, "delayed"), ("tws", False, None), ("yahoo", True, None)):
        monkeypatch.setattr(AM, "_head", lambda *a, s=source, o=is_open: {**real(*a), "source": s, "open_market": o})
        assert {r["late"] for r in post("find", ask)["rows"].values()} == {want}
