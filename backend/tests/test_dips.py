"""Index dips in shares (stocks/dips.py, docs/research/DIPS.md) and their phone alert."""
import asyncio
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.phone import alerts
from trading_hub.stocks import bounce as B
from trading_hub.stocks import dips as D

ET = clock.ET
LAST = date(2026, 12, 23)
AFTER = datetime(2026, 12, 23, 17, 0, tzinfo=ET)       # the close of the 23rd is in, the next open is the 24th
RISK = {"per_account": {"MGN": {"nav": 300_000, "nav_currency": "USD"}, "SMSF": {"nav": 150_000, "nav_currency": "AUD"}},
        "_feed": {"usd_rates": {"SMSF": 1.5}, "balances": {"SMSF": {"TotalCashValue": 9_000, "AvailableFunds": 6_000}}}}


def bars(closes, last=LAST):
    days = nyse.trading_days(date(2024, 1, 2), last)[-len(closes):]
    c = pd.Series(closes, dtype=float, index=pd.DatetimeIndex(days))
    return pd.DataFrame({"Open": c * 1.001, "High": c * 1.005, "Low": c * 0.995, "Close": c})


def rising(n=260):
    return list(100 * np.exp(np.linspace(0, 0.3, n)))


def dipped(k, step=0.004, n=260):
    up = rising(n)
    return up + [up[-1] * (1 - step * (i + 1)) for i in range(k)]


def test_a_dip_buys_at_the_next_open_and_a_bounce_sells_at_the_open_after():
    c = dipped(2)
    v = D.view("SPY", bars(c), now=AFTER)
    assert v["action"] == "buy" and v["trade"]["buy"] is None and not v["passed"]       # not filled yet, never a made-up price
    assert v["due"]["et"].startswith("Thu 24 Dec 09:30") and v["due"]["mel"].startswith("Fri 25 Dec 01:30")
    c2 = c + [c[-1] * 1.02, c[-1] * 1.03]
    df = bars(c2)
    _, trades, state = D.signals(df)
    t = trades[-1]
    assert t["why"] == "rsi" and t["buy"] == df["Open"].iloc[t["entry_i"] + 1] and t["sell"] == df["Open"].iloc[t["exit_i"] + 1]
    assert t["ret"] == pytest.approx(t["sell"] * (1 - D.COST) / (t["buy"] * (1 + D.COST)) - 1)
    assert state["action"] == "none" and D.signals(bars(c2[:-1]))[2]["action"] == "sell"


def test_every_strict_bounce_is_a_dip():
    rng = np.random.default_rng(4)
    ind = B.indicators(bars(list(100 * np.exp(np.cumsum(rng.normal(0.0006, 0.011, 700))))))
    strict, dip = B.entries(ind), D.entries(ind)
    assert dip.sum() > strict.sum() > 0 and not (strict & ~dip).any()


def test_the_strict_signal_doubles_the_trade_and_starts_the_ten_days_again():
    n = 40
    ind = pd.DataFrame({"rsi2": [50.0] * n}, index=pd.bdate_range("2026-01-05", periods=n))
    for k in ("uptrend", "rising50"):
        ind[k] = True
    ind["pctb"], ind["k14"] = 0.5, 50.0
    ind.iloc[5, ind.columns.get_loc("rsi2")] = 5.0                                        # the plain dip
    plain, _ = D.walk(ind)
    assert (plain[0]["exit_i"], plain[0]["why"], plain[0]["strict_i"]) == (15, "time", None)
    ind.iloc[9, [ind.columns.get_loc(k) for k in ("rsi2", "pctb", "k14")]] = [4.0, 0.0, 10.0]
    both, _ = D.walk(ind)
    assert (both[0]["strict_i"], both[0]["exit_i"]) == (9, 19)
    assert D.walk(ind.iloc[:10])[1] == {"action": "add", "day": 0, "days_left": 10}
    assert D.walk(ind.iloc[:11])[1]["action"] == "hold"


def test_only_finished_bars_decide():
    c = dipped(2)
    df = bars(c)
    during = datetime(2026, 12, 23, 11, 0, tzinfo=ET)                     # the 23rd is still trading: its bar is a hint, not an answer
    v = D.view("SPY", df, now=during)
    alone = D.view("SPY", df.iloc[:-1], now=during)
    assert v["as_of"] == "2026-12-22" and v["action"] == alone["action"] and v["passed"]
    assert v["if_closed_now"]["action"] in ("buy", "hold") and alone["if_closed_now"] is None


def test_old_or_broken_bars_give_no_answer():
    df = bars(dipped(2))
    old = D.view("SPY", df.iloc[:-1], now=AFTER)
    assert old["status"] == "old" and old["action"] is None and "1 session old" in old["why"]
    hole = D.view("SPY", df.drop(df.index[-4]), now=AFTER)
    assert hole["status"] == "old" and "missing" in hole["why"]
    assert D.view("SPY", None, now=AFTER)["status"] == "missing"
    blank = df.copy()
    blank.iloc[-1, blank.columns.get_loc("Close")] = np.nan               # Yahoo sends an empty last row at times
    assert D.view("SPY", blank, now=AFTER)["status"] == "old"


def test_a_bar_read_before_its_close_is_never_the_answer():
    df = bars(dipped(2))
    early = datetime(2026, 12, 23, 15, 50, tzinfo=ET)                     # saved in the last minutes, looked at in the evening
    v = D.view("SPY", df, now=AFTER, read_at=early)
    assert v["status"] == "old" and v["action"] is None
    assert D.view("SPY", df, now=AFTER, read_at=AFTER)["action"] == "buy"


def test_the_phone_copy_uses_the_bars_tws_sent_last(monkeypatch):
    from trading_hub.api import stocks as api
    from trading_hub.phone import payload
    from trading_hub.stocks import data
    df = bars(dipped(2))
    monkeypatch.setattr(data, "read_cache", lambda S, src, t: df.iloc[:-1] if src == "yfinance" else None)
    monkeypatch.setattr(data, "fetched_at", lambda S, src, t: datetime(2026, 12, 23, 10, 0, tzinfo=ET).timestamp())
    saved = {t: df.iloc[:-1] for t in B.TICKERS}
    got, read = api._dip_bars({}, None, saved, {"SPY": (df.iloc[-5:], AFTER)})
    assert got["SPY"].equals(df) and read["SPY"] == AFTER and got["QQQ"] is saved["QQQ"]
    view = D.build(got.get, RISK, now=AFTER, read_at=read)
    assert [r["status"] for r in view["rows"]] == ["ok", "old", "old"]
    copy = payload._dips({"stocks/bounce?live=false": {"dips": view}})
    spy = copy["rows"][0]
    assert spy["action"] == "buy" and spy["due"]["iso"].startswith("2026-12-24T09:30") and len(spy["chart"]["t"]) == len(spy["chart"]["c"]) == 40
    assert copy["rows"][1]["why"] and payload._dips({}) is None and "stocks/bounce?live=false" in payload.PATHS


def test_a_day_yahoo_left_out_is_filled_from_tws():
    df = bars(dipped(2))
    holed = df.drop(df.index[-2]) * 0.5
    assert D.hole(holed) and D.view("SPY", holed, now=AFTER)["status"] == "old"
    got = D.fill(holed, df.iloc[-15:])
    assert not D.hole(got) and list(got.index) == list(df.index)
    assert np.allclose(got[["Open", "High", "Low", "Close"]], df)            # and the saved bars are on TWS's scale
    assert D.fill(df, df.iloc[-15:]).equals(df)                             # nothing missing: nothing changes


def test_a_dividend_since_the_saved_bars_is_no_price_fall():
    """Yahoo saved its bars before the ex-dividend day; TWS's adjusted bars know about it."""
    df = bars(rising(262))
    after = df.copy()
    after.iloc[:-1] *= 0.99                                                # 1% paid on the newest day: all days before it come down
    got = D.fill(df.iloc[:-1], after.iloc[-15:])
    assert np.allclose(got, after)
    assert abs(D.signals(got)[0]["rsi2"].iloc[-1] - D.signals(after)[0]["rsi2"].iloc[-1]) < 1e-6
    assert D.fill(df, df.iloc[-15:] * 0).equals(df)                         # a zero close is no price


def test_a_bar_is_final_fifteen_minutes_after_the_close():
    df, close = bars(dipped(2)), datetime(2026, 12, 23, 16, 0, tzinfo=ET)
    for mins, act in ((1, None), (16, "buy")):
        at = close + timedelta(minutes=mins)
        v = D.view("SPY", df, now=at, read_at=at)
        assert v["action"] == act, mins
    assert "15 minutes" in D.view("SPY", df, now=close + timedelta(minutes=1))["why"]
    assert D.view("SPY", df, now=AFTER, read_at=close + timedelta(minutes=1))["status"] == "old"      # read too early, looked at later
    rows = D.build(lambda t: df, RISK, now=AFTER, read_at={"SPY": AFTER, "QQQ": None})["rows"]
    assert [r["status"] for r in rows] == ["ok", "old", "old"]            # nobody knows when the others were read


def test_a_day_missing_from_the_averages_counts_too():
    df = bars(dipped(2))
    assert D.hole(df.drop(df.index[-150])) and D.view("SPY", df.drop(df.index[-150]), now=AFTER)["status"] == "old"
    assert not D.hole(df.drop(df.index[5]))                                # older than the averages look back


def test_the_whole_load_is_added_up():
    df = bars(dipped(2))
    out = D.build(lambda t: df, RISK, size=D.size_cfg({"dip_half": False}), now=AFTER)
    each = out["rows"][0]["total_pct"]
    assert out["after_pct"] == out["orders_pct"] == 3 * each
    assert D.build(lambda t: bars(rising(262)), RISK, now=AFTER)["after_pct"] == 0


def test_no_strict_signal_over_a_missing_day(monkeypatch):
    from fastapi.testclient import TestClient
    from trading_hub.api import stocks as api
    from trading_hub.app import app
    df = bars(dipped(2))
    monkeypatch.setattr(api, "_macro_getter", lambda S, store: (lambda t: df.drop(df.index[-2])))
    body = TestClient(app, base_url="http://localhost:8800").get("/api/stocks/bounce?live=false").json()
    assert not body["firing"] and all(r["status"] != "ok" for r in body["rows"]) and len([n for n in body["notes"] if "missing" in n]) == 3


def test_shares_per_account_and_the_cash_account_shares_its_cash():
    df = bars(dipped(2))
    out = D.build(lambda t: df, RISK, now=AFTER)
    r = out["rows"][0]
    mgn, smsf = r["accounts"]
    assert out["buy"] == list(B.TICKERS) and r["size_pct"] == 10 * (2 if r["strict"] else 1)
    assert mgn["n"] == int(300_000 * r["size_pct"] / 100 // r["price"]) and mgn["why"] is None
    assert smsf["n"] == int(4_000 / 3 // r["price"]) and "free cash" in smsf["why"] and "split over 3" in smsf["why"]     # A$6,000 at 1.5
    full = D.build(lambda t: df, RISK, size=D.size_cfg({"dip_half": False}), now=AFTER)
    assert full["rows"][0]["size_pct"] == 2 * r["size_pct"]
    assert D.build(lambda t: df, None, now=AFTER)["rows"][0]["accounts"] == []
    gone = D.build(lambda t: df, {"per_account": {"MGN": {"nav": None, "nav_currency": "USD"}}}, now=AFTER)["rows"][0]["accounts"][0]
    assert gone["n"] is None and gone["why"]                              # an unknown value is never zero shares


# ------------------------------------------------------------------ the phone
@pytest.fixture
def phone(monkeypatch):
    st, sent = alerts._db(), []
    for t in ("phone_alert_cfg", "phone_alerts"):
        st.con.execute(f"DELETE FROM {t}")
    st.con.commit()
    alerts._DIP.update({"day": None, "asked": None, "for": None, "tries": 0})
    monkeypatch.setattr(alerts, "phones", lambda: [{"id": "x"}])
    monkeypatch.setattr(alerts, "say", lambda m: sent.append(m) or 1)
    alerts.save({"on": True})
    yield sent
    for t in ("phone_alert_cfg", "phone_alerts"):
        st.con.execute(f"DELETE FROM {t}")
    st.con.commit()
    alerts._DIP.update({"day": None, "asked": None, "for": None, "tries": 0})


def _round(monkeypatch, now, view):
    from trading_hub.api import stocks
    asked = []

    async def bounce(live=True):
        asked.append(1)
        return {"dips": view}
    monkeypatch.setattr(stocks, "get_bounce", bounce)
    asyncio.run(alerts.dip_round(now))
    return len(asked)


def test_the_phone_hears_once_after_the_close(phone, monkeypatch):
    df = bars(dipped(2))
    view = D.build(lambda t: df if t != "IWM" else bars(rising(262)), RISK, now=AFTER)
    assert _round(monkeypatch, AFTER, view) == 1                          # 09:00 in Melbourne
    assert len(phone) == 1 and phone[0]["title"] == "2 index dip orders" and "SPY: buy at the next open" in phone[0]["body"] and "01:30" in phone[0]["body"]
    assert _round(monkeypatch, AFTER.replace(hour=18), view) == 0 and len(phone) == 1
    alerts._DIP.update({"day": None, "asked": None, "for": None, "tries": 0})                              # the hub was restarted: still told once
    _round(monkeypatch, AFTER.replace(hour=18), view)
    assert len(phone) == 1


def test_an_order_whose_open_has_passed_is_never_sent(phone, monkeypatch):
    alerts.save({"from": "10:00", "to": "11:00"})
    view = D.build(lambda t: bars(dipped(2)), RISK, now=AFTER)
    _round(monkeypatch, AFTER, view)
    assert phone == [] and all(a["sent"] is None for a in alerts.recent())
    _round(monkeypatch, datetime(2026, 12, 24, 18, 30, tzinfo=ET), {"rows": []})       # 10:30 the next day in Melbourne
    assert phone == [] and all(a["cleared"] for a in alerts.recent())


def test_old_bars_are_asked_for_again_and_a_switch_off_is_quiet(phone, monkeypatch):
    view = D.build(lambda t: bars(dipped(2)).iloc[:-1], RISK, now=AFTER)
    assert _round(monkeypatch, AFTER, view) == 1 and phone == []
    assert _round(monkeypatch, AFTER.replace(minute=5), view) == 0
    assert _round(monkeypatch, AFTER.replace(minute=16), view) == 1
    alerts.save({"dip": False})
    assert _round(monkeypatch, AFTER.replace(minute=45), view) == 0


def test_an_unsent_dip_alert_follows_the_newest_answer(phone):
    def said():
        return alerts._db().con.execute("SELECT rule, text FROM phone_alerts WHERE trade='dip:SPY' ORDER BY rule").fetchall()

    def view(act, n=10):
        return {"rows": [{"ticker": "SPY", "status": "ok", "action": act, "passed": False, "as_of": "2026-12-23", "due": {"mel": "Fri 25 Dec 01:30 MEL"}, "accounts": [{"name": "MGN", "n": n}]}]}
    alerts.dip_note(view("buy"), AFTER)
    alerts.dip_note(view("buy", 12), AFTER)
    assert len(said()) == 1 and "MGN 12" in said()[0][1]                  # the count was corrected
    alerts.dip_note(view("add"), AFTER)
    assert [r for r, _ in said()] == ["dip:add"]                          # never both
    alerts.dip_note(view("none"), AFTER)
    assert said() == []
    alerts.dip_note(view("buy"), AFTER)
    alerts._db().con.execute("UPDATE phone_alerts SET sent='x' WHERE trade='dip:SPY'")
    alerts.dip_note(view("sell"), AFTER)
    assert [r for r, _ in said()] == ["dip:buy"]                          # told is told


def test_an_unsent_buy_is_held_back_once_its_etf_cannot_be_judged(phone):
    def said():
        return [r for r, in alerts._db().con.execute("SELECT rule FROM phone_alerts WHERE trade='dip:SPY' AND cleared IS NULL")]

    def view(act, status="ok"):
        return {"rows": [{"ticker": "SPY", "status": status, "action": act, "passed": False, "as_of": "2026-12-23", "due": {"mel": "Fri 25 Dec 01:30 MEL"}, "accounts": [{"name": "MGN", "n": 10}]}]}
    alerts.dip_note(view("buy"), AFTER)
    alerts.dip_note(view(None, "old"), AFTER)
    assert said() == []
    alerts.dip_note(view("sell"), AFTER)
    alerts.dip_note(view(None, "old"), AFTER)
    assert said() == ["dip:sell"]                                         # a reminder to get out stays


def test_an_etf_without_an_answer_is_asked_less_and_less_often(phone, monkeypatch):
    view = {"rows": [{"ticker": "SPY", "status": "old", "action": None}]}
    start, asked = datetime(2026, 12, 24, 13, 0, tzinfo=ET), 0
    assert _round(monkeypatch, start + timedelta(minutes=5), view) == 0   # the half day has not settled yet
    for i in range(1, 3 * 24 * 4):
        asked += _round(monkeypatch, start + timedelta(minutes=15 * i), view)
    assert 10 < asked < 30
