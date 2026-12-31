"""I6 signal and fill log: append-only, hand-checked paper results at the bid/ask, your fills matched to the idea."""
import asyncio
import json
import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient
from test_index_a14 import NOW as CHAIN_NOW
from test_index_board import _chain

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import calendar, clock
from trading_hub.review import signals as SG
from trading_hub.review import signals_loop as L
from trading_hub.review.store import Db

client = TestClient(app, base_url="http://localhost:8800")
SG_VERSION = SG.VERSION
T0 = datetime(2026, 12, 14, 15, 0, tzinfo=clock.ET)       # a Monday, last hour


def leg(qty, strike, bid, ask, right="C", expiry="20270113", cls="XYZ"):
    return {"qty": qty, "right": right, "strike": strike, "expiry": expiry, "tradingClass": cls, "bid": bid, "ask": ask}


SPREAD = [leg(1, 100, 1.8, 2.2), leg(-1, 110, 0.6, 1.0)]     # 1.20 at mid, 1.60 crossing


def add(d, now=T0, legs=SPREAD, **kw):
    a = {"source": "stocks", "rule": "stock:bull_call", "sym": "XYZ", "name": "Bull call spread · XYZ", "state": "take", "take": True, "track": True,
         "entry": {"max_loss": 120.0, "max_profit": 880.0}, "exits": SG.stock_exits("bull_call", 95.0), "inputs": {"label": "Bull call spread", "spot": 100.0}}
    return SG.add(d, legs=legs, now=now, **{**a, **kw})


def rows(*quotes, expiry="20270113", cls="XYZ", right="C"):
    return {(expiry, float(k), right, cls): {"bid": b, "ask": a} for k, b, a in quotes}


@pytest.fixture
def d():
    return Db.memory()


@pytest.fixture(autouse=True)
def _fresh_loop():
    L._seen.clear()
    L._failing.clear()
    yield
    L._seen.clear()
    L._failing.clear()


# ------------------------------------------------------------------ writing
def test_an_idea_keeps_its_quotes_inputs_and_exit_rule(d):
    sid = add(d)
    s = SG.open_tracked(d)[0]
    assert s["id"] == sid and s["day"] == "2026-12-14" and s["ts"] == "2026-12-14T15:00:00-05:00"
    assert (s["entry"]["mid"], s["entry"]["nat"], s["entry"]["max_loss_nat"], s["entry"]["dte"]) == (120.0, 160.0, 160.0, 30)
    assert s["legs"][0]["bid"] == 1.8 and s["inputs"]["spot"] == 100.0 and s["version"] == SG.VERSION
    assert s["exits"] == {"card": "Stocks", "before_costs": True, "tp_of_max_profit": 60, "time_dte": 21, "below": 95.0}


def test_same_idea_is_written_once_a_day_and_again_when_its_verdict_changes(d):
    assert add(d) and add(d, now=T0 + timedelta(minutes=20)) is None
    assert add(d, legs=SPREAD[::-1]) is None                       # the leg order doesn't make it a new idea
    assert add(d, state="watch", take=False, track=False)
    assert add(d, now=T0 + timedelta(days=1))


def test_an_idea_with_a_missing_quote_is_logged_but_never_scored(d):
    add(d, legs=[SPREAD[0], leg(-1, 110, None, 1.0)])
    assert SG.open_tracked(d) == []
    s = SG.view(d)["signals"][0]
    assert s["entry"]["mid"] is None and s["entry"]["nat"] is None and s["track"] is False


@pytest.mark.parametrize("sql", ["UPDATE signal_log SET data=replace(data, '160.0', '100.0') WHERE id=1", "DELETE FROM signal_log WHERE id=1",
                                 "UPDATE signal_events SET data='{}' WHERE id=1"])
def test_a_changed_or_removed_row_is_detected(d, sql):
    add(d)
    add(d, now=T0 + timedelta(days=1))
    SG.mark(d, SG.open_tracked(d)[0], rows((100, 1.8, 2.2), (110, 0.6, 1.0)), T0 + timedelta(days=1))
    assert SG.verify(d) == {"ok": True, "why": None}
    d.write(sql)
    out = SG.verify(d)
    assert out["ok"] is False and "row 1" in out["why"]


# ------------------------------------------------------------------ the paper result, by hand
def test_paper_result_is_bought_at_the_ask_sold_at_the_bid_less_commission(d):
    """In at 1.60, out at 7.00 bid less 0.20 ask = 6.80, commission 4 x 1.36: 680 - 160 - 5.44 = 514.56 on 160 at risk."""
    add(d)
    s, day2 = SG.open_tracked(d)[0], T0 + timedelta(days=1)
    assert SG.mark(d, s, rows((100, 2.0, 2.4), (110, 0.6, 1.0)), day2, spot=101.0) == "open"
    assert SG.mark(d, s, rows((100, 7.0, 7.4), (110, 0.0, 0.2)), T0 + timedelta(days=2), spot=107.0) == "done"
    r = SG.view(d)["signals"][0]["result"]
    assert (r["pnl"], r["pnl_mid"], r["commission"], r["pct"], r["held"]) == (514.56, 584.56, 5.44, 321.6, 2)
    assert r["why"] == "60% of max profit" and SG.open_tracked(d) == []


EXP = datetime(2027, 1, 13, 15, 50, tzinfo=clock.ET)


def test_a_missing_quote_is_never_a_price_and_expiry_ends_it_unscored(d):
    add(d)
    s = SG.open_tracked(d)[0]
    assert SG.mark(d, s, rows((100, 2.0, 2.4)), T0 + timedelta(days=1)) == "missing"
    v = SG.view(d)
    assert "110C" in v["signals"][0]["mark"]["why"] and v["n_open"] == 1
    assert SG.mark(d, s, {}, EXP + timedelta(days=5)) == "missing"           # the close may still arrive
    assert SG.mark(d, s, {}, EXP + timedelta(days=12)) == "unscored"
    y = SG.view(d)["rules"][0]["yes"]
    assert (y["done"], y["unscored"], y["avg"], y["win"], y["worst"]) == (0, 1, None, None, None)


@pytest.mark.parametrize("close,worth", [(104.0, 400.0), (95.0, 0.0), (130.0, 1000.0)])
def test_a_trade_nobody_quotes_at_expiry_settles_at_the_close(d, close, worth):
    """A worthless wing has no bid at the end. Leaving such trades out would drop losses from the average. At 15:50 the day has
    no close yet: the trade waits for it."""
    add(d)
    s = SG.open_tracked(d)[0]
    assert SG.mark(d, s, rows((100, 4.0, 4.2)), EXP, spot=close + 3, settled=None) == "missing"
    assert "waits for the close of 13 Jan" in SG.view(d)["signals"][0]["mark"]["why"]
    assert SG.mark(d, s, {}, EXP + timedelta(days=1), settled=close) == "done"
    r = SG.view(d)["signals"][0]["result"]
    assert r["spot"] == close and r["held"] == 20
    assert r["why"] == "settled at expiry" and r["pnl"] == round(worth - 160 - 2 * SG.COMM, 2) and r["pnl_mid"] == round(worth - 120 - 2 * SG.COMM, 2)


def test_a_settlement_the_hub_cannot_know_stays_unscored(d):
    monthly = [leg(1, 6900, 20, 21, "P", "20270115", "SPX"), leg(-1, 6800, 10, 11, "P", "20270115", "SPX")]
    two = [leg(1, 100, 5, 5.2, expiry="20270219"), leg(-1, 100, 3, 3.2)]
    add(d, legs=monthly, sym="SPX", rule="a14:SPX", exits={})      # settles on the opening print, which the hub doesn't record
    add(d, legs=two, rule="stock:diagonal", exits={})              # the long leg lives on
    for s in SG.open_tracked(d):
        assert SG.mark(d, s, {}, datetime(2027, 1, 15, 15, 50, tzinfo=clock.ET), spot=100.0, settled=100.0) == "unscored"
    y = [r["yes"] for r in SG.view(d)["rules"]]
    assert [(x["done"], x["unscored"], x["avg"]) for x in y] == [(0, 1, None)] * 2


@pytest.mark.parametrize("kind", [2, 3, 4])
def test_a_frozen_or_delayed_quote_never_closes_a_paper_trade(d, kind):
    """Muse, 23 Dec 2026: the same prices would fire the profit target if they were live."""
    add(d)
    s = SG.open_tracked(d)[0]
    q = {k: {**v, "mdt": kind} for k, v in rows((100, 7.0, 7.4), (110, 0.0, 0.2)).items()}
    assert SG.mark(d, s, q, T0 + timedelta(days=1)) == "missing"
    assert SG.FROZEN[kind] in SG.view(d)["signals"][0]["mark"]["why"] and SG.view(d)["n_open"] == 1
    assert SG.mark(d, s, {k: {**v, "mdt": 1} for k, v in q.items()}, T0 + timedelta(days=2)) == "done"


def test_an_exit_line_that_could_not_be_read_is_named_on_the_mark(d):
    add(d)
    assert SG.mark(d, SG.open_tracked(d)[0], rows((100, 1.8, 2.2), (110, 0.6, 1.0)), T0 + timedelta(days=1), spot=None) == "open"
    assert SG.view(d)["signals"][0]["mark"]["unread"] == ["the live price"]


@pytest.mark.parametrize("table", ["signal_log", "signal_events"])
def test_rows_cut_off_the_end_are_noticed(d, table):
    for k in (0, 1):
        add(d, now=T0 + timedelta(days=k))
        SG.mark(d, SG.open_tracked(d)[0], rows((100, 1.8, 2.2), (110, 0.6, 1.0)), T0 + timedelta(days=k + 1))
    d.write(f"DELETE FROM {table} WHERE id=(SELECT MAX(id) FROM {table})")
    out = SG.verify(d)
    assert out["ok"] is False and f"last 1 rows of {table}" in out["why"]


def test_a_changed_rule_starts_its_record_over(d, monkeypatch):
    add(d)
    monkeypatch.setattr(SG, "VERSION", "99")
    add(d, now=T0 + timedelta(days=1), legs=[leg(1, 101, 1.8, 2.2), leg(-1, 111, 0.6, 1.0)])
    r = {x["version"]: x for x in SG.view(d)["rules"]}
    assert {v: (x["logged"], x["current"]) for v, x in r.items()} == {SG_VERSION: (1, False), "99": (1, True)}


def _done(day, pct):
    return {"day": day, "result": {"pnl": pct, "pnl_mid": pct, "pct": pct, "pct_mid": pct}}


def test_forty_trades_of_one_week_are_not_enough_to_read():
    week = SG._stats([_done("2026-12-14", 5.0)] * 40)
    assert week["done"] == 40 and week["episodes"] == 1 and week["range"] is None
    many = SG._stats([_done(f"2026-{m:02d}-02", 10.0 if m % 2 else -5.0) for m in range(1, 13)])
    lo, hi = many["range"]
    assert many["episodes"] == 12 and lo < many["avg_pct"] < hi


def sig(exits, max_loss=1000.0, legs=(), first="20270201", dte=49, **e):
    return {"day": "2026-12-14", "first_exp": first, "exits": exits, "legs": list(legs), "entry": {"max_loss": max_loss, "dte": dte, **e}}


@pytest.mark.parametrize("x,kw,want", [
    ({"tp": 7}, {"pnl_mid": 70}, "target +7%"), ({"tp": 7}, {"pnl_mid": 69}, None),
    ({"stop": -15}, {"pnl_mid": -150}, "stop -15%"),
    ({"stop": -15, "stop_term": 1.0}, {"pnl_mid": -200, "term": 0.9}, None), ({"stop": -15, "stop_term": 1.0}, {"pnl_mid": -200}, None),
    ({"stop": -15, "stop_term": 1.0}, {"pnl_mid": -200, "term": 1.0}, "stop -15%"),
    ({"exit_term": 0.95}, {"pnl_mid": 0, "term": 0.96}, "VIX/VIX3M at 0.95 or higher"), ({"exit_term": 0.95}, {"pnl_mid": 0}, None),
    ({"below_shorts": True}, {"pnl_mid": 0, "spot": 5990}, "below the 6000 shorts"), ({"below_shorts": True}, {"pnl_mid": 0}, None),
    ({"below": 95.0}, {"pnl_mid": 0, "spot": 94.9}, "below support 95"),
    ({"time_dte": 47}, {"pnl_mid": 0}, "47 days to expiry"),
    ({"rsi_out": 70, "max_hold": 10}, {"pnl_mid": 0, "rsi2": 71}, "RSI(2) above 70"), ({"rsi_out": 70, "max_hold": 10}, {"pnl_mid": 9e9}, None),
    ({"rsi_out": 70, "max_hold": 2}, {"pnl_mid": 0}, "held 2 sessions")])
def test_exit_rules(x, kw, want):
    legs = [leg(1, 6100, 1, 2, "P"), leg(-2, 6000, 1, 2, "P")]
    assert SG.exit_reason(sig(x, legs=legs), day=datetime(2026, 12, 16).date(), **kw) == want


def test_index_exits_are_the_hubs_own_cards():
    from trading_hub.risk import plans
    for fam, card in SG.INDEX_CARDS.items():
        x = SG.index_exits(fam, "SPX", 49)
        assert x["card"] == card and x.get("tp") == plans.card_for({"strategy": card, "underlying": "SPX", "entry_dte": 49}).get("tp")
    assert SG.index_exits("a14", "RUT", 49)["tp"] == 10


# ------------------------------------------------------------------ evidence is counted, not assumed
def test_every_stock_card_has_one_exit_definition_and_the_replay_uses_it():
    """Card, paper trade and replay said different things (a bull call closed at 60% / 21 days in one, 50% / 7 days in another)."""
    from pathlib import Path

    from trading_hub.stocks import exits
    from trading_hub.stocks import options_structures as OB
    assert set(exits.CARD_EXITS) == set(OB.BUILDERS)
    assert SG.stock_exits("csp", 90.0) == {"card": "Stocks", "before_costs": True, "tp_of_max_profit": 50, "time_dte": 7, "below": 90.0}
    assert SG.stock_exits("zebra", 90.0) == {"card": "Stocks", "before_costs": True, "time_dte": 21, "below": 90.0}
    assert SG.stock_exits("diagonal", None) == {"card": "Stocks", "before_costs": True, "stop_of": "debit", "stop": -37, "time_dte": 7}
    root = Path(__file__).resolve().parents[2] / "research" / "structures_bt"
    src = (root / "card_exact.py").read_text(encoding="utf-8")
    assert "CARD_EXITS" in src and "COMM_SIDE" in src
    for k in OB.TESTED:
        note = OB.tested_note(k)
        assert exits.card_exit_text(k) in note and "Take and Watch" in note and "commission" in note and "bid-ask" in note, note


def _replay_rules():
    """`exits` and `fires` of the card replay itself, without what it needs to price options (scipy isn't one of the hub's packages)."""
    import ast
    from pathlib import Path

    import numpy as np

    from trading_hub.stocks.exits import CARD_EXITS
    src = (Path(__file__).resolve().parents[2] / "research/structures_bt/card_exact.py").read_text(encoding="utf-8")
    ns = {"np": np, "CARD_EXITS": CARD_EXITS}
    for f in ast.parse(src).body:
        if isinstance(f, ast.FunctionDef) and f.name in ("exits", "fires"):
            exec(compile(ast.Module([f], []), "card_exact.py", "exec"), ns)  # noqa: S102 - our own file
    return ns["exits"], ns["fires"]


@pytest.mark.parametrize("key", ["bull_put", "csp", "bull_call", "zebra", "diagonal"])
def test_the_paper_trade_and_the_replay_close_on_the_same_numbers(d, monkeypatch, key):
    """23 Dec 2026 (Meta Muse): the rules were shared, but the log took commissions off before it compared, and the replay
    didn't. The same day's price and mid now give the same answer in both, cent by cent around every line."""
    import numpy as np
    exits, fires = _replay_rules()
    # (qty, right, strike, mid): one trade per card on a stock at 100, with support (or the short put) at 95
    legs = {"bull_put": [(-1, "P", 95, 1.5), (1, "P", 90, .5)], "csp": [(-1, "P", 95, 1.5)], "bull_call": [(1, "C", 100, 4.0), (-1, "C", 110, 1.0)],
            "zebra": [(2, "C", 90, 12.0), (-1, "C", 100, 4.0)], "diagonal": [(1, "C", 90, 14.0), (-1, "C", 105, 2.0)]}[key]
    net, top = sum(q * m for q, _, _, m in legs), {"bull_put": 1.0, "csp": 1.5, "bull_call": 7.0}.get(key)
    X = exits(NS(key=key, spot=100.0, net_mid=net, max_profit=top, legs=[NS(qty=q, strike=k) for q, _, k, _ in legs]), 95.0)
    add(d, rule=f"stock:{key}", sym="XYZ", legs=[leg(q, k, m, m, r) for q, r, k, m in legs], exits=SG.stock_exits(key, 95.0),
        entry={"max_loss": 100 * (net if net > 0 else 5 + net), "max_profit": None if top is None else 100 * top})
    s, seen = SG.open_tracked(d)[0], set()
    monkeypatch.setattr(SG, "_result", lambda *a: None)       # the trade stays open, so every number meets the same one
    for close in (94.99, 95.0, 101.0):
        for pnl in [x + c / 100 for x in (0.0, X.get("tp", 0.0), -X.get("sl", 0.0)) for c in (-6, -1, 0, 1, 6)]:
            q, r, k, m = legs[0]                              # the whole move on the first leg
            quote = {t: v for q2, r2, k2, m2 in legs[1:] for t, v in rows((k2, m2, m2), right=r2).items()} | rows((k, *[round(m + pnl / q, 4)] * 2), right=r)
            got = SG.mark(d, s, quote, T0 + timedelta(days=1), spot=close) == "done"
            assert got == bool(fires(X, np.array([close]), np.array([round(pnl, 4)]))[0]), (close, pnl)
            seen.add(got)
    assert seen == {True, False}


def test_the_diagonals_stop_is_a_share_of_the_debit_not_of_the_most_it_can_lose():
    sig = {"day": "2026-12-14", "first_exp": "20270115", "legs": [], "entry": {"mid": 1000.0, "max_loss": 1500.0}, "exits": SG.stock_exits("diagonal", None)}
    assert SG.exit_reason(sig, pnl_mid=-371.0, day=date(2026, 12, 15)) == "stop -37%"
    assert SG.exit_reason(sig, pnl_mid=-369.0, day=date(2026, 12, 15)) is None


def test_the_sample_and_what_was_not_scored_stand_beside_the_average(d):
    """The page said "first accepted and first refused per day" for every rule. Stock and bounce ideas follow other rules."""
    bwb(d)
    add(d)
    add(d, now=T0 + timedelta(days=1), sym="ABC", track=False)
    add(d, source="bounce", rule="bounce", sym="SPY")
    by = {r["rule"]: r for r in SG.view(d)["rules"]}
    assert "first refused" in by["a14:SPX"]["sample"] and "10 sessions" in by["stock:bull_call"]["sample"] and "Every" in by["bounce"]["sample"]
    assert (by["stock:bull_call"]["logged"], by["stock:bull_call"]["followed"]) == (2, 1)
    done = [{"day": "2026-12-14", "result": {"pnl": 10.0, "pnl_mid": 12.0, "pct": 1.0, "pct_mid": 1.2}}] * 3 + [{"day": "2026-12-14", "result": {"unscored": "x"}}]
    assert SG._stats(done)["unscored_pct"] == 25 and SG._stats([])["unscored_pct"] is None


def test_no_finished_trade_means_no_average(d):
    assert SG.view(d)["status"] == "missing" and "nothing from before today" in SG.view(d)["why"]
    add(d)
    r = SG.view(d)["rules"][0]
    assert r["judge"] == "no forward evidence yet" and r["yes"]["avg"] is None and r["yes"]["avg_pct"] is None and r["yes"]["win"] is None


def test_trades_close_together_are_one_market_bet():
    assert SG.episodes(["2026-12-14", "2026-12-15", "2026-12-21"]) == 1
    assert SG.episodes(["2026-12-14", "2026-12-22"]) == 2


# ------------------------------------------------------------------ your fills
def fill(side, shares, strike, price, t, right="P", expiry="20270115", cls="SPX", account="MGN", commission=1.0):
    return {"account": account, "side": side, "shares": shares, "strike": strike, "right": right, "expiry": expiry, "tradingClass": cls,
            "underlying": "SPX", "secType": "OPT", "price": price, "commission": commission, "time": t.isoformat()}


BWB = [leg(1, 6000, 60, 61, "P", "20270115", "SPX"), leg(-2, 5900, 40, 41, "P", "20270115", "SPX"), leg(1, 5700, 21, 22, "P", "20270115", "SPX")]


def bwb(d, now=T0, **kw):
    return add(d, now, BWB, source="index", rule="a14:SPX", sym="SPX", name="A14", state="passes", entry={"max_loss": 9000.0}, exits={"tp": 7}, **kw)


def test_fills_of_an_am_monthly_match_and_compare_with_mid_and_bid_ask(d):
    """The hub names the monthly by its Friday, TWS by its Thursday. Mid 60.5 - 81 + 21.5 = 1.00, crossing 61 - 80 + 22 = 3.00."""
    sid, t = bwb(d), T0 + timedelta(minutes=5)
    f = [fill("BOT", 2, 6000, 60.7, t, expiry="20270114"), fill("SLD", 4, 5900, 40.4, t, expiry="20270114"),
         fill("BOT", 2, 5700, 21.6, t, expiry="20270114")]
    assert SG.match_fills(d, {"fills_today": f}, T0 + timedelta(minutes=6)) == 1
    assert SG.match_fills(d, {"fills_today": f}, T0 + timedelta(minutes=7)) == 0        # nothing new, nothing written
    tr = SG.view(d)["trades"][0]
    assert (tr["id"], tr["account"], tr["lots"], tr["fill"], tr["vs_mid"], tr["vs_nat"], tr["pnl"]) == (sid, "MGN", 2, 150.0, 50.0, -150.0, None)
    out = [fill("SLD", 2, 6000, 63.0, t, expiry="20270114"), fill("BOT", 4, 5900, 40.0, t, expiry="20270114"),
           fill("SLD", 2, 5700, 21.0, t, expiry="20270114")]
    SG.match_fills(d, {"fills_today": f + out}, T0 + timedelta(minutes=30))
    tr = SG.view(d)["trades"][0]
    assert tr["closed"] == 2 and tr["pnl"] == 2 * (400 - 150) - 6      # closed at a 4.00 credit, six fills at 1.00
    assert SG.view(d)["rules"][0]["taken"] == 1 and SG.verify(d)["ok"]


def test_half_filled_or_earlier_fills_dont_match(d):
    bwb(d)
    t = T0 + timedelta(minutes=5)
    part = [fill("BOT", 1, 6000, 60, t), fill("SLD", 1, 5900, 40, t), fill("BOT", 1, 5700, 21, t)]       # 1:-1:1, not 1:-2:1
    assert SG.match_fills(d, {"fills_today": part}, t) == 0
    early = T0 - timedelta(minutes=5)
    assert SG.match_fills(d, {"fills_today": [fill("BOT", 1, 6000, 60, early), fill("SLD", 2, 5900, 40, early), fill("BOT", 1, 5700, 21, early)]}, t) == 0


def test_two_accounts_are_two_trades_and_a_missing_commission_leaves_the_result_blank(d):
    bwb(d)
    t = T0 + timedelta(minutes=5)
    f = [x for a, c in (("MGN", 1.0), ("SMSF", None)) for x in (
        fill("BOT", 1, 6000, 60, t, account=a, commission=c), fill("SLD", 2, 5900, 40, t, account=a, commission=c), fill("BOT", 1, 5700, 21, t, account=a, commission=c),
        fill("SLD", 1, 6000, 60, t, account=a, commission=c), fill("BOT", 2, 5900, 40, t, account=a, commission=c), fill("SLD", 1, 5700, 21, t, account=a, commission=c))]
    SG.match_fills(d, {"fills_today": f}, t)
    by = {x["account"]: x for x in SG.view(d)["trades"]}
    assert by["MGN"]["pnl"] == -6 and by["SMSF"]["closed"] == 1 and by["SMSF"]["pnl"] is None and by["SMSF"]["commission"] is None


def test_a_fill_on_a_later_day_is_not_called_slippage(d):
    bwb(d)
    t = T0 + timedelta(days=1)
    SG.match_fills(d, {"fills_today": [fill("BOT", 1, 6000, 70, t), fill("SLD", 2, 5900, 40, t), fill("BOT", 1, 5700, 21, t)]}, t)
    v = SG.view(d)
    assert v["trades"][0]["fill"] == 1100.0 and v["trades"][0]["vs_mid"] is None and v["slip"]["n"] == 0


def test_a_fill_from_a_day_the_hub_was_off_matches_later(d):
    """Filled on Tuesday with the hub down, first seen on Thursday. It belongs to Tuesday, and is written once."""
    bwb(d)
    tue, thu = T0 + timedelta(days=1), T0 + timedelta(days=3)
    f = [fill("BOT", 1, 6000, 70, tue), fill("SLD", 2, 5900, 40, tue), fill("BOT", 1, 5700, 21, tue)]
    pos = {"fills_today": [], "_fills_earlier": f}
    assert SG.match_fills(d, pos, thu) == 1 and SG.match_fills(d, pos, thu + timedelta(minutes=5)) == 0
    t = SG.view(d)["trades"][0]
    assert (t["day"], t["lots"], t["vs_mid"]) == ("2026-12-15", 1, None)
    old = [{**x, "time": (T0 + timedelta(days=1)).isoformat()} for x in f]
    e = Db.memory()
    bwb(e)
    assert SG.match_fills(e, {"_fills_earlier": old}, T0 + timedelta(days=15)) == 0     # outside the stated window


def test_a_close_from_a_day_the_hub_was_off_finishes_the_trade(d):
    bwb(d)
    mon, tue = T0 + timedelta(minutes=5), T0 + timedelta(days=1)
    SG.match_fills(d, {"fills_today": [fill("BOT", 1, 6000, 60, mon), fill("SLD", 2, 5900, 40, mon), fill("BOT", 1, 5700, 21, mon)]}, mon)
    SG.match_fills(d, {"_fills_earlier": [fill("SLD", 1, 6000, 63, tue), fill("BOT", 2, 5900, 40, tue), fill("SLD", 1, 5700, 21, tue)]}, tue + timedelta(days=1))
    t = SG.view(d)["trades"][0]
    assert t["closed"] == 1 and t["pnl"] == 200 * 1.5 - 6


def test_your_own_strikes_are_kept_apart_and_compared_with_the_limit(d):
    t = {"id": 7, "created": T0.isoformat(), "closing": False, "status": "staged", "symbol": "SPX", "name": "A14 SPX", "combos": [
        {"legs": [{k: lg[k] for k in ("qty", "right", "strike", "expiry", "tradingClass")} for lg in BWB], "limit": 1.2}]}
    assert SG.log_tickets(d, [t], T0) == 1 and SG.log_tickets(d, [t], T0) == 0
    at = T0 + timedelta(minutes=2)
    SG.match_fills(d, {"fills_today": [fill("BOT", 1, 6000, 60, at), fill("SLD", 2, 5900, 40, at), fill("BOT", 1, 5700, 21, at)]}, at)
    v = SG.view(d)
    assert v["rules"] == [] and v["trades"][0]["vs_limit"] == -20.0 and v["trades"][0]["vs_mid"] is None


def test_a_ticket_for_a_logged_idea_adds_nothing(d):
    bwb(d)
    t = {"id": 7, "created": T0.isoformat(), "closing": False, "status": "confirmed", "symbol": "SPX", "name": "A14", "combos": [{"legs": BWB, "limit": 1.2}]}
    assert SG.log_tickets(d, [t], T0) == 0


# ------------------------------------------------------------------ the index board
def _board(d_gates, legs=BWB, **kw):
    r = {"family": "a14", "group": "a14", "sym": "SPX", "kind": "A14", "strikes": "6000/5900/5700", "expiry": "2027-01-15", "dte": 32, "score": 70, "max_loss": 9000.0,
         "exp_pnl": 50.0, "legs": legs, "gates": d_gates, "blocked": False, "stale": False, "price_source": "LIVE", "chain_ts": T0.isoformat(), **kw}
    return {"rows": [r], "vol": {"vix": 16.0, "term": 0.88}, "context": {"symbols": {"SPX": {"spot": 6100.0}}}}


OK, BAD = {"name": "VIX/VIX3M", "ok": True, "value": 0.88}, {"name": "VIX/VIX3M", "ok": False, "value": 0.99}
FULL = [{"family": "a14", "size": "Full"}]


def test_index_ideas_keep_their_gates_and_refused_ones_are_followed_apart(d):
    assert SG.log_index(d, _board([BAD]), FULL, T0) == 1
    assert SG.log_index(d, _board([OK]), FULL, T0 + timedelta(minutes=10)) == 1        # refused at first, passes later: both followed
    s = SG.open_tracked(d)
    assert [(x["state"], x["take"], x["track"]) for x in s] == [("fails", False, True), ("passes", True, True)]
    assert s[1]["inputs"]["gates"] == [OK] and s[1]["inputs"]["spot"] == 6100.0 and s[1]["exits"]["card"] == "A14"
    SG.log_index(d, _board([OK], chain_ts=(T0 + timedelta(days=1)).isoformat()), FULL, T0 + timedelta(days=1))
    assert len(SG.open_tracked(d)) == 2                                              # the same legs are still followed from yesterday


@pytest.mark.parametrize("kw,fams,now,want", [({"stale": True}, FULL, T0, []), ({"price_source": "MODELLED"}, FULL, T0, []), ({}, FULL, T0.replace(hour=18), []),
                                              ({"chain_ts": (T0 - timedelta(minutes=31)).isoformat()}, FULL, T0, []), ({"chain_ts": None}, FULL, T0, []),
                                              ({}, [{"family": "a14", "size": "Stand aside"}], T0, ["stand aside"]), ({"blocked": True}, FULL, T0, ["blocked"]),
                                              ({}, [{"family": "a14", "size": "Stand aside", "paused": True}], T0, ["paused"])])
def test_what_counts_as_a_live_index_idea(d, kw, fams, now, want):
    SG.log_index(d, _board([OK], **kw), fams, now)
    assert [s["state"] for s in SG.view(d)["signals"]] == want


def test_the_real_board_is_logged_with_two_sided_quotes():
    st = state.get()
    _chain()
    L.index_step(st, CHAIN_NOW)
    db = L.store.from_state(st)
    got = SG.view(db)["signals"]
    assert got and all(s["entry"]["nat"] >= s["entry"]["mid"] for s in got if s["track"])
    assert any(s["track"] for s in got)
    n = len(got)
    L.index_step(st, CHAIN_NOW)
    assert SG.view(db)["n"] == n


# ------------------------------------------------------------------ stock ideas
def _ideas(**card):
    c = {"key": "bull_call", "name": "Bull call spread", "legs": SPREAD, "max_loss": 1.2, "max_profit": 8.8, "liquidity": "PASS", "ok": True, "spot": 100.0,
         "nat": {"max_loss": 160.0}, **card}
    return {"at_iso": T0.isoformat(), "account": "MGN", "rows": [{"cs": {"ticker": "XYZ", "state": "Pullback", "support": 95.0, "date": "2026-12-14"}, "chain": {"fetched_at": T0.isoformat()}, "top": [c]}]}


def test_a_stock_idea_on_an_old_chart_is_logged_as_a_watch_and_not_followed(d):
    run = _ideas()
    run["rows"][0]["cs"]["date"] = "2026-01-05"
    assert SG.log_stocks(d, run, T0) == 1
    s = SG.view(d)["signals"][0]
    assert (s["state"], s["track"]) == ("watch", False) and "its chart stops at 5 Jan" in s["inputs"]["why"][0]


def test_stock_takes_are_followed_and_watches_only_logged(d):
    assert SG.log_stocks(d, _ideas(), T0) == 1
    assert SG.log_stocks(d, _ideas(liquidity="CHECK"), T0) == 1
    assert SG.log_stocks(d, _ideas(), T0 + timedelta(days=1)) == 1        # still a Take tomorrow: logged, not followed twice
    s = SG.view(d)["signals"][::-1]
    assert [(x["state"], x["track"]) for x in s] == [("take", True), ("watch", False), ("take", False)]
    assert s[0]["entry"]["max_loss_nat"] == 160.0 and s[0]["exits"]["below"] == 95.0
    assert SG.log_stocks(d, {**_ideas(), "demo": True}, T0 + timedelta(days=2)) == 0


PUT = {"key": "csp", "name": "Cash-secured put", "legs": [leg(-1, 90, 1.0, 1.1, "P")], "max_loss": 89.0, "max_profit": 1.05, "liquidity": "PASS",
       "ok": True, "spot": 100.0, "nat": {"max_loss": 8900.0}}


def test_the_cash_secured_put_is_followed_under_its_own_rule_and_strike(d):
    """23 Dec 2026: it is never the suggested trade, so it was never logged; both short puts close under their own strike."""
    run = _ideas()
    run["rows"][0]["top"].append(PUT)
    assert SG.log_stocks(d, run, T0) == 2
    call, put = SG.open_tracked(d)
    assert (put["rule"], put["exits"]["below"], put["entry"]["nat"]) == ("stock:csp", 90.0, -100.0) and call["exits"]["below"] == 95.0
    held = rows((90, 1.0, 1.1), right="P")
    assert SG.mark(d, put, held, T0 + timedelta(days=1), spot=92.0) == "open"          # under support, over the strike
    assert SG.mark(d, put, held, T0 + timedelta(days=2), spot=89.9) == "done"
    assert SG.view(d)["signals"][0]["result"]["why"] == "below support 90"


@pytest.mark.parametrize("ts", [None, "yesterday", (T0 - timedelta(minutes=31)).isoformat(), (T0 + timedelta(hours=1)).isoformat()])
def test_ideas_on_old_quotes_are_never_followed(d, ts):
    run = _ideas()
    run["rows"][0]["chain"]["fetched_at"] = ts
    assert SG.log_stocks(d, run, T0) == 1 and SG.open_tracked(d) == []


def test_after_hours_ideas_are_logged_but_not_followed(d):
    SG.log_stocks(d, _ideas(), T0.replace(hour=19))
    assert SG.view(d)["signals"][0]["track"] is False


# ------------------------------------------------------------------ failures stay here
def _chip(st):
    return next(f for f in st.fresh.all() if f["source"] == SG.SOURCE)


def test_a_write_failure_is_reported_and_never_raised(monkeypatch):
    st = state.get()

    def boom(*a, **k):
        raise sqlite3.OperationalError("attempt to write a readonly database")
    monkeypatch.setattr(SG, "_append", boom)
    L.on_ideas(st, _ideas())                                     # a Find ideas run goes on
    f = _chip(st)
    assert f["state"] != "ok" and "readonly" in f["error"]
    _chain()
    asyncio.run(L.tick(st, CHAIN_NOW))
    assert client.get("/api/index/board").json()["status"] == "ok"
    monkeypatch.undo()
    L.on_ideas(st, _ideas())
    assert _chip(st)["error"]                                    # the index step has not worked since: the chip stays


# ------------------------------------------------------------------ the daily quotes
class FakeChain:
    def __init__(self, q, spot=101.0, live=True):
        self.q, self.spot, self.live, self.asked = q, spot, live, []

    async def quotes(self, sym, grid):
        self.asked.append((sym, list(grid)))
        if sym == "BAD":
            raise RuntimeError("no such name")
        return [{"expiry": e, "strike": k, "right": r, "trading_class": c, "bid": self.q[k][0], "ask": self.q[k][1]} for e, k, r, c in grid if k in self.q]

    async def level(self, sym):
        return {"VIX": 17.0, "VIX3M": 20.0}.get(sym, self.spot)

    async def live_level(self, sym):
        return await self.level(sym) if self.live else None

    async def option_params_for(self, sym):
        return self.spot, {"20270113": (sym, [600.0, 605.0, 620.0, 625.0], "20270113"), "20270219": (sym, [600.0], "20270219")}


def test_the_daily_pass_marks_each_name_and_reports_the_one_that_failed():
    st = state.get()
    db, day2 = L.store.from_state(st), datetime(2026, 12, 15, 15, 50, tzinfo=clock.ET)
    add(db)
    add(db, sym="BAD")
    bwb(db)
    ch = FakeChain({100.0: (7.0, 7.4), 110.0: (0.0, 0.2), 6000.0: (60, 61), 5900.0: (40, 41), 5700.0: (21, 22)})
    with pytest.raises(RuntimeError, match="BAD"):
        asyncio.run(L.mark_step(st, day2, chain=ch, bounce_view={}))
    assert ch.asked[0][0] == "SPX" and ch.asked[0][1][0][0] == "20270114"       # indexes first, monthly asked under its Thursday
    by = {s["sym"]: s for s in SG.view(db)["signals"]}
    assert by["XYZ"]["result"]["pnl"] == 514.56 and by["SPX"]["mark"]["nat"] == -100.0 and by["BAD"]["mark"] is None
    ch.asked.clear()
    with pytest.raises(RuntimeError):
        asyncio.run(L.mark_step(st, day2, chain=ch, bounce_view={}))
    assert [a[0] for a in ch.asked] == ["BAD"]                                   # already marked today: not asked again


def test_exit_lines_are_read_from_live_prices_only():
    """Spot fell under support, but TWS sent yesterday's close; and no saved VIX reading stands in for a live one."""
    st = state.get()
    db, day2 = L.store.from_state(st), datetime(2026, 12, 15, 15, 50, tzinfo=clock.ET)
    add(db)
    q = {100.0: (1.8, 2.2), 110.0: (0.6, 1.0)}
    asyncio.run(L.mark_step(st, day2, chain=FakeChain(q, spot=90.0, live=False), bounce_view={}))
    s = SG.view(db)["signals"][0]
    assert s["result"] is None and s["mark"]["spot"] is None and s["mark"]["term"] is None and s["mark"]["unread"] == ["the live price"]
    asyncio.run(L.mark_step(st, day2 + timedelta(days=1), chain=FakeChain(q, spot=90.0), bounce_view={}))
    s = SG.view(db)["signals"][0]
    assert s["result"]["why"] == "below support 95" and s["result"]["term"] == 0.85


def test_a_bounce_signal_is_logged_at_listed_strikes_and_real_quotes():
    st = state.get()
    from trading_hub.stocks import bounce
    view = {"rules": bounce.RULES, "rows": [{"ticker": "SPY", "action": "enter", "live_bar": True, "plan": {"long_strike": 604, "short_strike": 621, "debit": 5.1},
                                             "tests": [{"key": "rsi2", "value": 5.0, "limit": 10.0, "pass": True}]}]}
    asyncio.run(L.mark_step(st, T0.replace(minute=50), chain=FakeChain({605.0: (8.0, 8.2), 620.0: (2.0, 2.2)}, spot=604.0), bounce_view=view))
    db = L.store.from_state(st)
    s = SG.open_tracked(db)[0]
    assert [lg["strike"] for lg in s["legs"]] == [605.0, 620.0] and s["entry"]["mid"] == 600.0 and s["entry"]["nat"] == 620.0 and s["entry"]["model"] == 510.0
    view["rows"][0].update(action="exit", tests=[{"key": "rsi2", "value": 80.0}])
    asyncio.run(L.mark_step(st, T0.replace(minute=50) + timedelta(days=1), chain=FakeChain({605.0: (9.0, 9.2), 620.0: (2.0, 2.2)}), bounce_view=view))
    assert SG.view(db)["signals"][0]["result"]["why"] == "RSI(2) above 70"


def test_the_daily_pass_runs_once_in_the_last_quarter_hour():
    st = NS(tws=NS(ib=object(), status=NS(connected=True)))
    close = calendar.session_close(T0.date())
    assert not L.mark_due(st, close - timedelta(minutes=16)) and L.mark_due(st, close - timedelta(minutes=10)) and not L.mark_due(st, close)
    L._seen["marked"] = T0.date()
    assert not L.mark_due(st, close - timedelta(minutes=10))
    assert L.mark_due(st, calendar.session_close(datetime(2026, 12, 24).date()) - timedelta(minutes=10))    # early close


# ------------------------------------------------------------------ the page
def test_api_empty_then_demo():
    r = client.get("/api/review/signals").json()
    assert r["status"] == "missing" and r["demo"] is False and r["log"]["rules"] == []
    x = client.get("/api/review/signals?demo=true").json()
    assert x["demo"] is True and x["status"] == "ok" and x["log"]["chain"]["ok"]
    assert x["log"]["trades"] and any(q["yes"]["done"] >= SG.MIN_N for q in x["log"]["rules"]) and any(q["no"]["done"] for q in x["log"]["rules"])
    json.dumps(x, allow_nan=False)
    assert client.get("/api/review/signals").json()["status"] == "missing"      # demo rows never reach your database


def test_the_installed_ib_async_never_hands_out_an_ended_ticker(monkeypatch):
    """What market/chain and risk/metrics rest on, checked on the real library: new requests start empty, a running stream is shared."""
    ibs = pytest.importorskip("ib_async")
    from trading_hub.core import tws
    ib, c = ibs.IB(), ibs.Contract(secType="IND", conId=416904, symbol="SPX", exchange="CBOE", currency="USD")
    monkeypatch.setattr(ib.client, "getReqId", iter(range(1, 9)).__next__)
    for f in ("reqMktData", "cancelMktData"):
        monkeypatch.setattr(ib.client, f, lambda *a, **k: None)
    first = ib.reqMktData(c, "", False, False)
    assert first.marketDataType is None
    first.last, first.marketDataType = 6500.0, 1
    assert ib.reqMktData(c, "", False, False) is first
    ib.cancelMktData(c)
    new = ib.reqMktData(c, "", False, False)
    assert new is not first and new.marketDataType is None and new.last != 6500.0
    assert tws.too_old() is None


def test_an_old_ib_async_is_refused_in_words(monkeypatch):
    import importlib.metadata as im

    from trading_hub.core import tws
    for v, bad in (("2.1.0", True), ("3.0.1", True), ("3.1.0", False), ("3.10rc1", False), ("4.0", False)):
        monkeypatch.setattr(im, "version", lambda _n, v=v: v)
        assert bool(tws.too_old()) is bad, v
    monkeypatch.setattr(im, "version", lambda n: (_ for _ in ()).throw(im.PackageNotFoundError(n)))
    assert "not installed" in tws.too_old()
    monkeypatch.setattr(im, "version", lambda _n: "2.1.0")
    s = tws.TwsService({"tws": {}})
    asyncio.run(asyncio.wait_for(s.run(), 5))
    assert s.ib is None and not s.status.connected and "ib_async 2.1.0" in s.status.last_error


@pytest.mark.parametrize("ticks,kind,level,live", [
    ([{"close": 90.0}], 1, 90.0, None),                              # only yesterday's close
    ([{"close": 90.0}, {"last": 101.0}], 1, 101.0, 101.0),           # the close lands first, today's price just after it
    ([{"last": 101.0}], 2, 101.0, None),                             # frozen
    ([{"last": 101.0}], None, 101.0, None),                          # TWS never said: not live
    ([{"last": 101.0, "marketDataType": None}, {}], 1, 101.0, 101.0)])      # it says so just after the price
def test_a_live_level_is_never_yesterdays_close_or_a_frozen_price(monkeypatch, ticks, kind, level, live):
    from trading_hub.market import chain as C
    tk = NS(last=None, close=None, marketDataType=None, marketPrice=lambda: None)

    async def nap(_s):
        for k, v in ({"marketDataType": kind} | ticks.pop(0) if ticks else {}).items():
            setattr(tk, k, v)

    async def qualify(c):
        c.conId = 1
        return [c]
    monkeypatch.setattr(C.asyncio, "sleep", nap)
    ib = NS(qualifyContractsAsync=qualify, reqMarketDataType=lambda n: None, reqMktData=lambda *a: tk, cancelMktData=lambda c: None)
    ch = C.TwsChain(NS(ib=ib, status=NS(connected=True)))
    again = list(ticks)
    assert asyncio.run(ch.level("SPY")) == level
    assert ch.kind["SPY"] == ("live" if live else "close" if level == 90.0 else {2: "frozen"}.get(kind))
    tk.last = tk.close = tk.marketDataType = None       # the next request gets a new one
    ticks[:] = again
    assert asyncio.run(ch.live_level("SPY")) == live
