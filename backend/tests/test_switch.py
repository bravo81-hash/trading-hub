"""C37 the "Market turned" list and G35's marks on new trades (2 Jan 2027)."""
from datetime import datetime

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from trading_hub import snapshot
from trading_hub.app import app
from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.risk import switch
from trading_hub.stocks import ideas

NOW = datetime(2027, 1, 2, 9, 0, tzinfo=clock.ET)          # a Saturday: Thursday 31 Dec was the last close


def days(n):
    out = [nyse.last_completed_session(NOW)]
    while len(out) < n:
        out.append(nyse.previous_trading_day(out[-1]))
    return [d.isoformat() for d in reversed(out)]


def path(*tail, term=.85, base=100.0, n=260):
    """`n` rising closes, then `tail`. `term`: one value, or the last days' values."""
    d = days(n + len(tail))
    px = [base + i * .05 for i in range(n)] + list(tail)
    t = term if isinstance(term, list) else [term]
    return dict(zip(d, px)), dict(zip(d, [.85] * (len(d) - len(t)) + t))


def test_a_calm_market_is_calm_and_every_signal_is_green():
    s = switch.state(*path(), NOW)
    assert s["step"] == "calm" and not s["new"] and {x["state"] for x in s["signals"]} == {"g"}


@pytest.mark.parametrize("term,step", [([.94], "calm"), ([.95], "caution"), ([.96, .93], "caution"), ([.96, .89], "calm")])
def test_caution_starts_at_the_vix_line_and_ends_only_when_calm_again(term, step):
    assert switch.state(*path(term=term), NOW)["step"] == step


def test_a_close_under_the_50_day_is_caution_and_new_only_once():
    a = switch.state(*path(110.0), NOW)
    assert (a["step"], a["was"], a["new"], a["under_fast"]) == ("caution", "calm", True, True)
    b = switch.state(*path(110.0, 110.0, 110.0), NOW)
    assert b["step"] == "caution" and not b["new"]


def test_the_200_day_light_turns_it_and_its_end_says_back_for_five_sessions():
    fall = [100.0] * 3
    t = switch.state(*path(*fall), NOW)
    assert t["step"] == "turned" and t["trend_on"] and next(x for x in t["signals"] if x["id"] == "trend")["state"] == "r"
    back = switch.state(*path(*fall, 125.0), NOW)
    assert back["step"] == "back" and back["new"] and not back["trend_on"]
    assert switch.state(*path(*fall, *[125.0] * 6), NOW)["step"] in ("calm", "caution")


def test_a_missing_reading_is_unknown_never_calm():
    spx, term = path()
    short = dict(list(spx.items())[-100:])
    gap = {d: v for d, v in term.items() if d != max(term)}
    old = {d: v for d, v in spx.items() if d < sorted(spx)[-5]}
    for a, b, word in ((short, term, "200 daily"), (spx, {}, "no VIX"), (spx, gap, "last day"), (old, term, "last stored")):
        s = switch.state(a, b, NOW)
        assert s["step"] == "unknown" and word in s["why"] and s["signals"] is None
    assert switch.read(None, None, NOW)["step"] == "unknown"
    ms = switch.marks(s)
    assert all(m["tone"] == "a" and m["basis"] == "missing" for k in switch.CHECKED for m in ms[k])


def test_prices_of_the_day_are_said_beside_the_step():
    spx, term = path()
    cut = max(spx)
    live = datetime.fromisoformat(f"{cut}T15:30").replace(tzinfo=clock.ET)
    spx.pop(cut)
    term.pop(cut)
    s = switch.state(spx, term, live, {"spx": 113.0, "term": .97})
    assert s["step"] == "calm" and s["soon"]["step"] == "caution" and s["soon"]["crosses"]


def test_marks_say_what_each_signal_speaks_against():
    under = switch.state(*path(110.0), NOW)
    m = switch.marks(under, {"term": .96}, {"warn": True, "text": "VIX high"})
    assert m["a14"][0]["tone"] == "a" and m["csp"][0]["tone"] == m["bull_put"][0]["tone"] == m["diagonal"][0]["tone"] == "r"
    assert m["f49"] == [{"tone": "r", "text": "VIX high", "basis": "tested"}] and m["fly"][0]["tone"] == "r" and "zebra" not in m
    on = switch.marks(switch.state(*path(100.0), NOW))
    assert on["zebra"][0]["tone"] == on["bull_call"][0]["tone"] == "r" and switch.said(on["csp"])["tone"] == "r"
    assert switch.marks(switch.state(*path(), NOW), {"term": .8}) == {} and switch.said(None) is None


def row(i, kind, rank, **kw):
    return {"id": i, "key": i, "name": i, "account": "MGN", "underlying": "X", "kind": kind, "do": {"rank": rank, "label": "L", "why": "w"}, **kw}


def test_the_list_closes_in_order_and_leaves_the_rest_alone():
    q = switch.queue([row("call", "call", 0), row("put", "short_put", 0), row("tent", "index", 0), row("look", "index", 1), row("fine", "call", 5), row("gone", "call", 5, expired=True)], [{"ticker": "TSLA", "accounts": ["SMSF"]}])
    assert [g["id"] for g in q["groups"]] == ["index", "puts", "longs"] and [[r["name"] for r in g["rows"]] for g in q["groups"]] == [["tent"], ["put"], ["call", "TSLA"]]
    assert q["n"] == 4 and [r["id"] for r in q["look"]] == ["look"] and [r["id"] for r in q["leave"]] == ["fine"]


def test_a_short_put_due_to_roll_is_in_the_list_one_only_near_it_is_not():
    q = switch.queue([row("under", "short_put", 1, due=True), row("spread", "put_spread", 1, due=True), row("soon", "short_put", 1, due=False), row("call", "diagonal", 1, due=True)])
    assert [r["id"] for r in q["groups"][1]["rows"]] == ["under", "spread"] and q["n"] == 2 and [r["id"] for r in q["look"]] == ["soon", "call"]


def test_what_could_not_be_checked_is_said_and_never_left_alone():
    q = switch.queue([row("bare", "index", 3, gap="no bid/ask"), row("half", "call", 4, gap="profit rule not checked"), row("fine", "index", 4, gap=None), row("out", "index", 0, gap="P&L not verified")])
    assert [(r["id"], r["group"], r["why"]) for r in q["unread"]] == [("bare", "index", "no bid/ask"), ("half", "longs", "profit rule not checked")]
    assert [r["id"] for r in q["leave"]] == ["fine"] and [r["id"] for r in q["groups"][0]["rows"]] == ["out"]


def book(**kw):
    it = lambda i, a, usd: {"id": i, "account": a, "name": i, "slope": [usd / 100]}  # noqa: E731
    return {"status": "ok", "moves": [0], "spx": 7000.0, "margin": {"MES": 2500.0}, "skipped": [], "accounts": [{"id": "MGN", "smsf": False, "excess": 9e4}, {"id": "SMSF", "smsf": True, "excess": None}],
            "items": [it("t1", "MGN", 200_000), it("t2", "MGN", 80_000), it("held:SMSF:VOO:STK", "SMSF", 60_000)], **kw}


def test_the_hedge_is_half_of_what_is_left_less_the_one_he_has():
    a, b = switch.hedge(book(), {"t2"}, "turned")["rows"]
    assert (a["tool"], a["long"], a["want"], a["n"], a["need"]) == ("MES", 200_000, 100_000, 3, 7500.0) and not a["off"]
    assert (b["tool"], b["n"], b["usd"]) == ("SH", 30, 30_000)
    ex = book()
    ex["items"].append({"id": "held:MGN:MES:FUT", "account": "MGN", "name": "MES", "slope": [-700.0]})
    a = switch.hedge(ex, {"t2"}, "turned")["rows"][0]
    assert (a["long"], a["have"], a["want"], a["n"]) == (200_000, 70_000, 30_000, 1)
    assert switch.hedge(ex, {"t2"}, "back")["rows"][0]["off"]


def test_the_ticket_never_starts_bigger_than_the_free_money():
    def fits(smsf, free):
        ex = book()
        ex["accounts"][1 if smsf else 0]["excess"] = free
        r = switch.hedge(ex, {"t2"}, "turned")["rows"][1 if smsf else 0]
        return r["n"], r["fits"], r["fits_usd"]
    assert fits(True, 12_500.0) == (30, 12, 12_000) and fits(True, 90_000.0) == (30, 30, 30_000) and fits(True, None) == (30, None, None)
    assert fits(True, 400.0)[1] == fits(True, -5_000.0)[1] == 0 and fits(False, 5_200.0) == (3, 2, 70_000)


def test_a_trade_without_a_price_leaves_the_hedge_unsized():
    a = switch.hedge(book(skipped=[{"account": "MGN", "name": "RUT A14", "size": True}]), set(), "turned")["rows"][0]
    assert a["n"] is None and a["usd"] is None and "RUT A14" in a["why"]
    assert switch.hedge(book(spx=None), set(), "turned")["rows"][0]["n"] is None
    assert switch.hedge({"status": "missing", "why": "no prices"}, set(), "turned") == {"status": "missing", "why": "no prices", "rows": []}


def test_open_zebras_and_call_spreads_are_one_bet():
    leg = lambda q, k, p: {"right": "C", "strike": k, "qty": q, "open_price": p, "expiry": "2027-06-18"}  # noqa: E731
    z, s = {"account": "MGN", "legs": [leg(2, 90, 12.0), leg(-1, 100, 5.0)]}, {"account": "MGN", "legs": [leg(1, 100, 5.0), leg(-1, 110, 2.0)]}
    assert switch.bets([z, s], {"MGN": 100_000}) == {"MGN": {"usd": 2200.0, "n": 2, "pct": 2.2}}
    s["legs"][0]["open_price"] = None
    assert switch.bets([z, s], {"MGN": 100_000})["MGN"]["pct"] is None


def test_stay_out_is_the_default_and_f49_follows_its_own_rule():
    sw = {"step": "turned"}
    out = switch.choices(sw, {"warn": False, "value": .5}, {"term": .9})
    assert out[0]["suggested"] and out[1]["tone"] == "g"
    assert switch.choices(sw, {"warn": False, "value": .5}, {"term": 1.02})[1]["tone"] == "r" and switch.choices(sw, None, None)[1]["tone"] == "n"


def test_marks_on_a_structure():
    lg = lambda q, k, bid, ask: {"qty": q, "strike": k, "bid": bid, "ask": ask, "mid": (bid + ask) / 2}  # noqa: E731
    z = {"key": "zebra", "spot": 100.0, "net_mid": 21.0, "legs": [lg(2, 90, 12.9, 13.1), lg(-1, 100, 5.0, 5.1)]}
    got = ideas.marks({}, z)
    assert [m["tone"] for m in got] == ["a"] and "1.0% of the share price" in got[0]["text"]
    wide = ideas.marks({}, {**z, "net_mid": 20.2, "legs": [lg(2, 90, 12, 14), z["legs"][1]]})
    assert [m["tone"] for m in wide] == ["r"]
    assert ideas.marks({}, {**z, "net_mid": 20.2, "legs": [{**z["legs"][0], "bid": None}, z["legs"][1]]})[0]["basis"] == "missing"
    assert [m["tone"] for m in ideas.marks({}, {"key": "bull_call", "earnings_span": True})] == ["r", "a"]
    assert ideas.marks({"cs": {"support": 95}}, {"key": "bull_put", "legs": [lg(-1, 97, 1, 1.1)]})[0]["tone"] == "a"
    assert ideas.marks({}, {"key": "csp"}, {"csp": [{"tone": "r", "text": "x", "basis": "tested"}]})[0]["text"] == "x" and ideas.marks({}, None) == []


def test_a_red_mark_warns_on_stage_and_never_refuses():
    f49 = {"family": "f49", "label": "F49", "state": "ok", "size": "Full size", "warn": "scare", "warn_tone": "r"}
    assert snapshot._family_warning(f49, "SPX") == {"level": "stand_aside", "text": "scare"}
    assert snapshot._family_warning({**f49, "warn_tone": "a"}, "SPX")["level"] == "caution"


def test_the_route_answers_without_prices_and_says_so():
    r = TestClient(app, base_url="http://localhost:8800").get("/api/risk/switch").json()
    assert r["switch"]["step"] in (*switch.STEPS, "unknown") and r["book"]["status"] in ("ok", "missing") and len(r["choices"]) == 3


class Store:
    def __init__(self, spx, term):
        self.x = {"SPX": spx, "VIX": {d: 20 * v for d, v in term.items()}, "VIX3M": dict.fromkeys(term, 20.0)}

    def dseries(self, k):
        s = pd.Series(self.x[k])
        s.index = pd.to_datetime(s.index)
        return s


def test_the_store_is_read_by_day():
    assert switch.read(Store(*path(term=[.96])), None, NOW)["step"] == "caution"
