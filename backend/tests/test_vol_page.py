"""27 Dec 2026: the volatility page (E7), the recorded days brought in from options-desk, the forward fix (BUG-137) and F49's scare warning (F16)."""
import sqlite3
import threading
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from trading_hub import state, ticket_checks
from trading_hub.core import calendar as nyse
from trading_hub.core import clock, db, pricing
from trading_hub.index import board
from trading_hub.market import oldsurface, smile, surface
from trading_hub.market.store import Store
from trading_hub.phone import payload
from trading_hub.session import service as SV
from trading_hub.snapshot import _family_warning


def opened(path) -> Store:
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    return Store(con, threading.RLock())


@pytest.fixture
def store(tmp_path):
    return opened(tmp_path / "hub.db")


def quotes(spot=7000.0, today=date(2026, 12, 23), atm=.15, slope=-.8, carry=.04, dtes=(21, 35, 49, 70, 98), bare=()):
    """One session's quotes off a straight-line volatility: `slope` points per 1% of strike, `bare` expiries without a call/put pair."""
    out = []
    for n in dtes:
        exp, t = (today + timedelta(days=n)).strftime("%Y%m%d"), n / 365
        f = spot * pow(2.718281828, carry * t)
        for x in range(-14, 8):
            k = round(spot * (1 + x / 100) / 5) * 5.0
            for right in ("P", "C"):
                if (right == "P") != (k <= f) and not (x == 0 and n not in bare):
                    continue
                if x == 0 and n in bare:
                    continue
                mid = pricing.bs_price(f, k, t, 0, 0, atm + slope * (k / f - 1), right)
                out.append({"expiry": exp, "dte": n, "strike": k, "right": right, "bid": mid * .99, "ask": mid * 1.01, "mid": mid})
    return out


def record(store, day: date, sym="SPX", hm="15:41", spot=7000.0, **kw):
    rows = quotes(spot, day, **kw)
    surface.fit_rows(rows, spot)
    h, m = hm.split(":")
    surface.save_snapshot(store, sym, spot, rows, now=datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=clock.ET))


def sessions(last: date, n: int) -> list[date]:
    out = [last]
    while len(out) < n:
        out.append(nyse.previous_trading_day(out[-1]))
    return out[::-1]


# ------------------------------------------------------------------ BUG-137
def test_an_expiry_without_a_pair_takes_its_neighbours_forward():
    rows = quotes(bare=(35, 98))
    surface.fit_rows(rows, 7000.0)
    fwd = {r["dte"]: r["fwd"] for r in rows}
    assert fwd[35] == pytest.approx(7000 * 2.718281828 ** (.04 * 35 / 365), abs=.2)      # between two known ones
    assert fwd[98] == pytest.approx(7000 * 2.718281828 ** (.04 * 98 / 365), abs=.2)      # past the last known one
    for r in rows:
        if r["dte"] == 35 and r["iv"]:
            assert r["iv"] == pytest.approx(.15 - .8 * (r["strike"] / r["fwd"] - 1), abs=.0005)
    alone = quotes(dtes=(35,), bare=(35,))
    surface.fit_rows(alone, 7000.0)
    assert {r["fwd"] for r in alone} == {7000.0}                                          # nothing to go by: the index price, as before


def test_recorded_days_are_worked_out_again_once_from_their_own_quotes(store):
    record(store, date(2026, 12, 23), bare=(49,))
    right = store.query("SELECT rowid AS i, iv, fwd, mid FROM quotes ORDER BY rowid")
    sid = store.query("SELECT id FROM snaps")[0]["id"]
    # as the old code left it: that expiry on the index price
    old = [r for r in store.query("SELECT rowid AS i, expiry, dte, strike, right, bid, ask, mid FROM quotes") if r["dte"] == 49]
    t = 49 / 365
    for r in old:
        store.write("UPDATE quotes SET fwd=7000.0, iv=? WHERE rowid=?", (pricing.implied_vol(r["mid"], 7000.0, r["strike"], t, 0, 0, r["right"]), r["i"]))
    store.write("UPDATE expiry_summary SET atm_iv=0.2 WHERE snap_id=? AND dte=49", (sid,))
    assert surface.refit_once(store) == 1
    for a, b in zip(right, store.query("SELECT rowid AS i, iv, fwd, mid FROM quotes ORDER BY rowid")):
        assert (a["i"], a["mid"]) == (b["i"], b["mid"]) and b["fwd"] == pytest.approx(a["fwd"]) and (b["iv"] or 0) == pytest.approx(a["iv"] or 0)
    assert store.query("SELECT atm_iv FROM tenor_daily WHERE tenor=45")[0]["atm_iv"] == pytest.approx(.15, abs=.002)
    assert surface.refit_once(store) is None                                              # once


# ------------------------------------------------------------------ the days only options-desk had
def test_an_older_day_is_worked_out_again_too(store):
    """The outside review said only the newest day's 45-day figure is put right. Every recorded day's is."""
    days = sessions(date(2026, 12, 23), 3)
    for d in days:
        record(store, d, bare=(49,))
    store.write("UPDATE tenor_daily SET atm_iv=0.3")
    store.write("UPDATE quotes SET fwd=7000.0 WHERE dte=49")
    assert surface.refit_once(store) == 3
    got = store.query("SELECT date, atm_iv FROM tenor_daily WHERE tenor=45 ORDER BY date")
    assert [r["date"] for r in got] == [d.isoformat() for d in days] and all(r["atm_iv"] == pytest.approx(.15, abs=.002) for r in got)


def test_a_day_worked_out_under_an_older_rule_is_worked_out_again(store):
    """BUG-148: the hub had refitted every day before one-sided quotes were left out, and its marker stopped it from ever looking again."""
    d = date(2026, 12, 23)
    record(store, d, bare=(49,))
    good = store.query("SELECT expiry, atm_iv FROM expiry_summary ORDER BY expiry"), store.query("SELECT tenor, atm_iv FROM tenor_daily ORDER BY tenor")
    store.set_meta("surface_bug137", "done")
    store.write("UPDATE quotes SET fwd=7031.0, iv=NULL WHERE dte=49")                       # a forward that is neither the index price nor the right one
    store.write("DELETE FROM expiry_summary WHERE dte=49")                                  # it had too few volatilities then
    store.write("UPDATE tenor_daily SET atm_iv=0.9")
    assert surface.refit_once(store) == 1 and surface.refit_once(store) is None
    now = store.query("SELECT expiry, atm_iv FROM expiry_summary ORDER BY expiry"), store.query("SELECT tenor, atm_iv FROM tenor_daily ORDER BY tenor")
    for a, b in zip(good, now):
        assert len(a) == len(b) and all(y["atm_iv"] == pytest.approx(x["atm_iv"]) for x, y in zip(a, b))


def test_a_stop_halfway_leaves_no_day_half_done(store, monkeypatch):
    record(store, date(2026, 12, 23), bare=(49,))
    store.write("UPDATE quotes SET fwd=7000.0 WHERE dte=49")
    store.write("UPDATE tenor_daily SET atm_iv=0.9")
    real = surface.tenorize
    monkeypatch.setattr(surface, "tenorize", lambda s: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        surface.refit_once(store)
    assert {r["fwd"] for r in store.query("SELECT fwd FROM quotes WHERE dte=49")} == {7000.0}      # nothing of it was kept
    monkeypatch.setattr(surface, "tenorize", real)
    assert surface.refit_once(store) == 1 and store.query("SELECT MAX(atm_iv) AS v FROM tenor_daily")[0]["v"] < .5


def test_a_one_sided_quote_gives_no_forward():
    pair = lambda k, bid_c: [{"dte": 23, "strike": k, "right": "P", "bid": 50.0, "ask": 51.0, "mid": 50.5}, {"strike": k, "right": "C", "bid": bid_c, "ask": 90.0, "mid": 45.0 if not bid_c else 85.0}]  # noqa: E731
    e = "20270115"
    good, mixed = surface.forwards({e: pair(7000.0, 80.0)}, 7000.0), surface.forwards({e: pair(7000.0, 80.0) + pair(7005.0, 0.0)}, 7004.0)
    assert good[e] != 7000.0 and mixed[e] == good[e]


def test_old_days_come_in_once_and_never_over_the_hubs_own(store, tmp_path):
    home = tmp_path / "home" / "options-desk" / "data"
    home.mkdir(parents=True)
    od = opened(home / "desk.db")
    for d in (date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 3)):
        record(od, d, atm=.3)
    od.con.close()
    record(store, date(2026, 12, 3), atm=.15)
    assert oldsurface.run_once(store, {}, home=tmp_path / "home") == ["2026-11-30", "2026-12-01"]
    got = {r["date"]: r["atm_iv"] for r in store.query("SELECT date, atm_iv FROM tenor_daily WHERE tenor=45")}
    assert got["2026-12-03"] == pytest.approx(.15, abs=.002) and got["2026-11-30"] == pytest.approx(.3, abs=.002)
    assert oldsurface.run_once(store, {}, home=tmp_path / "home") is None
    assert len(store.query("SELECT id FROM snaps")) == 3
    p = smile.page(store, "SPX", 45)
    assert p["imported"] == 2 and [h["old"] for h in p["hist"]] == [True, True, False]


def test_no_old_database_is_not_an_error_and_is_asked_again(store, tmp_path):
    assert oldsurface.run_once(store, {}, home=tmp_path) is None
    assert store.get_meta(oldsurface.DONE) is None


# ------------------------------------------------------------------ the page
def test_page_reads_today_against_the_same_strikes_before(store):
    days = sessions(date(2026, 12, 23), 25)
    for i, d in enumerate(days):
        record(store, d, atm=.15 + .001 * (i % 5), slope=-.8 if i < 24 else -1.2)
    p = smile.page(store, "SPX", 45)
    assert p["today"]["date"] == "2026-12-23" and p["taken"].startswith("2026-12-23") and p["days"] == 25 and p["usual_days"] == 23      # 27 Nov: shut at 13:00 too
    at0 = p["x"].index(0)
    assert p["today"]["iv"][at0] == pytest.approx(15.4, abs=.15) and p["today"]["iv"][at0 - 5] == pytest.approx(15.4 + 6, abs=.2)
    assert [x["date"] for x in p["past"]] == [days[-2].isoformat(), days[-6].isoformat(), days[-22].isoformat()]
    lo, mid, hi = p["band"][at0]
    assert lo <= mid <= hi and p["read"]["skew"]["above"] == 100 and p["read"]["skew"]["now"] > p["read"]["skew"]["usual"]


def test_a_late_snapshot_is_shown_but_is_not_today_or_usual(store):
    for d in sessions(date(2026, 12, 23), 20):
        record(store, d)
    record(store, date(2026, 12, 24), atm=.4)                  # the market shut at 13:00 that day
    p = smile.page(store, "SPX", 45)
    assert p["today"]["date"] == "2026-12-23" and p["late"] == ["2026-12-24"]
    assert p["hist"][-1]["off"] and p["usual_days"] == 18 and max(b[2] for b in p["band"] if b) < 30


def test_too_little_history_is_missing_never_usual(store):
    assert "no option quotes" in smile.page(store)["why"]
    record(store, date(2026, 12, 23))
    p = smile.page(store, "SPX", 45)
    assert set(p["band"]) == {None} or p["band"] == [None] * len(p["x"])
    assert all(r["usual"] is None and r["above"] is None for r in p["read"].values()) and all(x["iv"] is None for x in p["past"])


def test_the_phone_gets_the_page(store):
    for d in sessions(date(2026, 12, 23), 20):
        record(store, d)
    out = payload._market({"market/smile?symbol=SPX": smile.page(store)})["smile"]
    assert len(out["SPX"]["today"]["iv"]) == 21 and len(out["SPX"]["hist"]) == 20 and out["SPX"]["read"]["skew"]["usual"] is not None
    assert "today" not in out["RUT"] and {"market/smile?symbol=SPX", "market/smile?symbol=RUT"} <= set(payload.PATHS)


# ------------------------------------------------------------------ F49 after a scare
EVE = datetime(2026, 12, 23, 15, 5, tzinfo=clock.ET)


class Vix:
    def __init__(self, closes):
        self.s = pd.Series(closes, index=pd.bdate_range(end="2026-12-23", periods=len(closes)))

    def dseries(self, _):
        return self.s


def test_scare_warning_is_amber_near_the_high_and_never_a_gate():
    g = board.scare_gate(Vix([18.0] * 40 + [30.0] + [22.0] * 30), {"vix": 24.0}, EVE)
    assert g["warn"] and g["ok"] is None and g["value"] == .8 and "80% of its high of 30.0" in g["text"] and "21.0" in g["text"]
    calm = board.scare_gate(Vix([18.0] * 40 + [30.0] + [22.0] * 30), {"vix": 20.9}, EVE)
    assert not calm["warn"] and calm["value"] == .7                                      # 69.7%: under the line
    assert board.scare_gate(Vix([18.0] * 40 + [30.0] + [22.0] * 30), {"vix": 21.0}, EVE)["warn"]
    top = board.scare_gate(Vix([18.0] * 70), {"vix": 25.0}, EVE)
    assert top["warn"] and "highest in 60 sessions" in top["text"]
    old = board.scare_gate(Vix([40.0] + [18.0] * 60 + [15.0] * 10), {"vix": 12.0}, EVE)
    assert not old["warn"] and "18.0" in old["text"]                                     # the 40 is more than 60 sessions back


def test_scare_warning_says_when_it_cannot_tell():
    g = board.scare_gate(Vix([18.0] * 30), {"vix": 20.0}, EVE)
    assert g["value"] is None and not g["warn"] and "only 30 VIX closes" in g["rule"]
    assert not board._not_known(g) and board._not_known({"ok": None, "warn": False})


def test_scare_warning_does_not_judge_from_old_closes():
    old = board.scare_gate(Vix([18.0] * 70), {"vix": 18.0}, datetime(2027, 1, 8, 15, 5, tzinfo=clock.ET))
    assert old["value"] is None and not old["warn"] and "23 Dec" in old["rule"]
    top = board.scare_gate(Vix([20.0] * 70), {"vix": 40.0}, EVE)
    assert top["clears"] == 14.0                                                          # from the stored high, not from a price that is still moving


def test_scare_warning_leaves_score_and_size_alone_and_reaches_stage():
    scare = board.scare_gate(Vix([30.0] * 60), {"vix": 29.0}, EVE)
    row = {"family": "f49", "group": "f49", "sym": "SPX", "strikes": "1/2/3", "score": 60, "blocked": False, "id": "x", "gates": [{"name": "quoted", "ok": True}, scare]}
    pick = next(p for p in board.picks([row]) if p["group"] == "f49")
    assert pick["tone"] == "r" and "near its scare high" in pick["verdict"] and pick["score"] == 60
    fam = {"family": "f49", "label": "F49 put fly", "size": "Full size", "state": "ok", "warn": scare["text"]}
    card = SV.card({"id": "f49", "label": "F49 put fly", "group": "f49", "sym": None, "size_of": None}, [row], {"state": "go"}, {}, [fam])
    assert card["state"] == "pass" and card["size"] == "Full size" and card["warn"] == scare["text"]
    w = _family_warning(fam, "SPX")
    assert w == {"level": "caution", "text": scare["text"]} and ticket_checks._verdict(w)["state"] == "warn"
    assert _family_warning({**fam, "warn": None}, "SPX") is None


def test_routes_answer():
    from fastapi.testclient import TestClient

    from trading_hub.app import app
    c = TestClient(app, base_url="http://localhost:8800")
    assert c.get("/api/market/smile", params={"symbol": "SPX", "tenor": 45}).status_code == 200
    assert "scare" in c.get("/api/market/readiness").json()["gates_now"] and state.get() is not None
