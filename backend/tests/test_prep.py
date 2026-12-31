"""N22 (31 Dec 2026): everything read an hour before the close, and the stock scan going along to the other computer."""
import json
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

from test_twin import two  # noqa: F401  the Mac and the PC
from trading_hub import state
from trading_hub.core.clock import ET
from trading_hub.system import prep, update


def at(h, m=0, d=10):
    return datetime(2026, 12, d, h, m, tzinfo=ET)


@pytest.fixture
def hub(monkeypatch):
    st = state.get()
    monkeypatch.setattr(prep, "_mem", {"day": None, "tries": {}, "place": None})
    job = {"state": "idle"}
    monkeypatch.setattr(prep, "_job", lambda: job)
    st.tws = NS(ib=object(), status=NS(connected=True, place="Mac"))
    yield NS(st=st, job=job)
    st.tws = None


def done(key, when, state_="done", detail="", secs=30):
    update._meta_store().set_meta(update.STEP_META + key, json.dumps({"at": when.isoformat(), "state": state_, "detail": detail, "secs": secs}))


def scanned(st, when):
    st.extras["stocks"] = {"scan": {"x": 1}, "structurer": {"at_iso": when.isoformat()}}


def play(h, now, until, fail=()):
    """The hub's loop, a minute at a time. Returns [(when, keys)]."""
    out, busy = [], now
    while now < until:
        if h.job["state"] == "running" and now >= h.job["ends"]:
            h.job.clear()
            h.job["state"] = "done"
            scanned(h.st, now)
        if now >= busy and (p := prep.plan(h.st, now)):
            out.append((now, p[1]))
            for k in p[1]:
                if k == "find":
                    h.job.update(state="running", ends=now + timedelta(minutes=18))
                else:
                    done(k, now + timedelta(minutes=1), "failed" if k in fail else "done")
            busy = now + timedelta(minutes=2)
        now += timedelta(minutes=1)
    return out


def test_all_is_read_before_he_comes_the_quotes_last(hub):
    ran = play(hub, at(12), at(15))
    keys = [k for _, k in ran]
    assert set(keys[0]) == set(prep.WEB) and keys[1] == ["find"] and set(keys[2]) == set(prep.SLOW) and set(keys[3]) == set(prep.QUOTES) and len(keys) == 4
    assert timedelta() < at(15) - ran[3][0] <= timedelta(minutes=30)          # quotes count as current for 30 minutes
    s = prep.status(hub.st, at(15))
    assert s["phase"] == "ready" and "AM" in s["text"] and not s["missing"]
    for k in (*prep.WEB, *prep.SLOW):       # how long today's steps took doesn't move today's times
        done(k, ran[0][0] + timedelta(minutes=2), secs=1)
    assert prep.status(hub.st, at(15))["phase"] == "ready"


def test_the_clock_is_new_yorks(hub):
    for day, mel in ((date(2026, 12, 10), "7:00"), (date(2026, 7, 9), "5:00"), (date(2026, 10, 20), "6:00")):     # both summers, his winter, the weeks between
        w = prep.window(hub.st, day)
        assert w["ready"].hour == 15 and prep._clock(w["ready"]) == f"{mel} AM"
    half = prep.window(hub.st, date(2026, 12, 24))
    assert half["ready"].hour == 12 and half["start"].hour >= 9
    assert prep.window(hub.st, date(2026, 12, 25)) is None and prep.plan(hub.st, at(14, 30, 25)) is None
    s = prep.status(hub.st, at(17, 0, 24))      # after the half day: the next session is Monday, Tuesday in Melbourne
    assert s["phase"] == "waiting" and "7:00 AM on Tuesday" in s["text"]


def test_on_the_other_computer_nothing_is_read_again(hub):
    play(hub, at(12), at(15))
    prep._mem.update(day=None, tries={}, place=None)       # another program: only the database and the scan came along
    prep._mem.pop("quotes", None)
    hub.st.tws.status.place = "PC"
    assert play(hub, at(15), at(15, 45)) == []


def test_the_quotes_stay_current_until_he_logs_in(hub):
    play(hub, at(12), at(15))
    first = play(hub, at(15), at(15, 20))
    assert ["fly_chains"] in [k for _, k in first]
    hub.st.tws.status.place = "PC"
    assert play(hub, at(15, 20), at(15, 45)) == []


def test_tws_logged_out_all_night_is_said_and_made_up_for_when_he_logs_in(hub):
    hub.st.tws.status.connected = False
    ran = play(hub, at(12), at(15, 6))
    assert {k for _, ks in ran for k in ks} == set(prep.WEB)
    s = prep.status(hub.st, at(15, 6))
    assert s["phase"] == "part" and "stock ideas" in s["text"] and "TWS is not connected" in s["text"]
    hub.st.tws.status.connected = True
    keys = [k for _, k in play(hub, at(15, 6), at(15, 40))]
    assert set(keys[0]) == set(prep.QUOTES) and keys[-1] == ["find"]        # what he needs first, first


def test_a_step_that_fails_is_tried_again_and_then_named(hub):
    ran = play(hub, at(12), at(15, 25), fail=("expected",))
    assert sum("expected" in k for _, k in ran) == 3
    s = prep.status(hub.st, at(15, 25))
    assert [m["key"] for m in s["missing"]] == ["expected"] and "expected moves" in s["text"]


def test_off_means_off(hub):
    hub.st.settings["prep"] = {"on": False}
    assert play(hub, at(12), at(15, 30)) == [] and prep.status(hub.st, at(15))["phase"] == "off"


def test_one_message_when_it_is_not_ready(hub, monkeypatch):
    from trading_hub.phone import alerts, service
    said = []
    monkeypatch.setattr(alerts, "say", lambda m: said.append(m) or 1)
    monkeypatch.setattr(alerts, "cfg", lambda: {"on": True, "from": "06:00", "to": "22:00"})
    monkeypatch.setattr(service, "cfg", lambda: {"enabled": True})
    assert not prep.message(hub.st, at(15, 1)) and prep.send(prep.message(hub.st, at(15, 6))) and not prep.message(hub.st, at(15, 7))
    assert len(said) == 1 and said[0]["body"].startswith("Not ready at 7:00 AM")


# ------------------------------------------------------------------ the scan goes along
def scan(S):
    from trading_hub.stocks import pipeline
    rng, idx = np.random.default_rng(3), pd.bdate_range(end="2026-12-30", periods=400)
    fr = {}
    for t in ("AAPL", "MSFT", "SPY", "QQQ", "IWM", "^VIX"):
        c = 100 * np.exp(np.cumsum(rng.normal(0, .02, 400)))
        fr[t] = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * .99, "Close": c, "Volume": rng.integers(1e6, 9e6, 400).astype(float)}, index=idx).round(2)
        fr[t].index.name = "Date"
    b = pipeline.run(S, use_defaults=False, pasted=["AAPL", "MSFT"], frames_override=fr)
    b["res"].source_by_ticker = {t: "TWS" for t in b["res"].frames}
    b["bar_marks"] = {t: time.time() for t in b["res"].frames}
    return {"scan": b, "structurer": {"rows": [], "at_iso": "2026-12-30T14:40:00-05:00"}}


def test_the_scan_is_the_same_on_the_other_computer(two):  # noqa: F811
    from trading_hub.stocks import carry, data as D, service as SV
    from trading_hub.stocks import settings as SET
    two.at("mac")
    S = SET.load({})
    box = scan(S)
    D.write_cache(S, "yfinance", "TLT", box["scan"]["res"].frames["SPY"])         # a fund page's bars, not in the scan
    D.mark_fetched(S, "yfinance", ["TLT"], time.time())
    k = two.keeper("mac")
    two.step(k, "mac")
    assert carry.save(box, S)
    say = len(two.hub.up)
    assert k.send_ideas() and not k.send_ideas() and [n for n, _ in two.hub.up[say:]] == [k.copy["ideas"]["file"]]
    w = two.waiter("pc")
    two.step(w, "pc", 5)
    w.bring_ideas("mac", w.theirs["copy"])
    k.look_other()
    assert k.view()["other"]["ideas"] is None and k.view()["other"]["ideas_behind"]
    two.step(w, "pc", 5)                                # its next note says that the scan is there
    two.at("mac")
    k.look_other()
    assert k.view()["other"]["ideas"] == k.copy["ideas"]["at"] and not k.view()["other"]["ideas_behind"]
    assert k.give("pc", "PC")
    assert two.step(w, "pc", 20)                        # the hub starts on the PC
    got = {}
    assert SV.load_last(got, None, S) and got["restored"]
    a, b = box["scan"], got["scan"]
    pd.testing.assert_frame_equal(a["picks"], b["picks"])
    assert list(a["analysed"]) == list(b["analysed"])
    for t in a["analysed"]:
        for x, y in zip(a["analysed"][t], b["analysed"][t], strict=True):
            pd.testing.assert_frame_equal(x, y)
    assert D.read_cache(S, "tws", "AAPL")["Close"].iloc[-1] == a["res"].frames["AAPL"]["Close"].iloc[-1]
    assert D.read_cache(S, "yfinance", "TLT") is not None and D.fetched_at(S, "yfinance", "TLT")
    again = {}
    assert SV.load_last(again) and not carry.in_path().exists()      # the next start reads the quick file
    k2 = two.keeper("pc")
    two.step(k2, "pc", 5)
    assert k2.send_ideas()                                             # and it can go back the same way


def test_a_scan_that_cannot_go_out_never_holds_up_his_own_data(two, monkeypatch):  # noqa: F811
    from trading_hub.twin import copies
    mac = two.at("mac")
    k = two.keeper("mac")
    two.step(k, "mac")
    (mac / "data" / "stocks" / "last_ideas.z").write_bytes(b"scan")
    real = k.store.put
    monkeypatch.setattr(k.store, "put", lambda cid, name, raw: (_ for _ in ()).throw(ConnectionError("slow line")) if name.startswith("ideas") else real(cid, name, raw))
    with pytest.raises(ConnectionError):
        k.send_ideas()
    assert two.step(k, "mac", 20) == "keep" and k.status["error"] is None and k.carry is None
    w = two.waiter("pc")
    two.step(w, "pc", 5)
    w.bring_ideas("mac", w.theirs["copy"])          # nothing to bring, nothing wrong
    monkeypatch.setattr(k.store, "put", real)
    two.at("mac")
    k.send_ideas()
    two.step(w, "pc", 5)
    monkeypatch.setattr(w.store, "get", lambda *a: (_ for _ in ()).throw(ConnectionError("gone")))
    w.bring_ideas("mac", w.theirs["copy"])
    assert w.have and not (two.at("pc") / "data" / "twin" / "standby.ideas").exists()
    assert copies.ideas("z").name == "last_ideas.z"


def test_old_scans_leave_github(two):  # noqa: F811
    import os
    mac = two.at("mac")
    k = two.keeper("mac")
    two.step(k, "mac")
    z = mac / "data" / "stocks" / "last_ideas.z"
    for i in range(3):
        z.write_bytes(b"scan%d" % i)
        os.utime(z, (1000 + i, 1000 + i))
        k.send_ideas()
        con = two.con("mac")
        con.execute("INSERT OR REPLACE INTO journal_notes VALUES ('t1', ?, 'now')", (f"n{i}",))
        con.commit()
        con.close()
        two.at("mac")
        k.send()
    names = [a["name"] for a in two.hub.assets.values() if a["name"].startswith("ideas")]
    assert k.copy["ideas"]["file"] in names and len(names) == 1


def test_a_step_read_in_part_is_read_once_more_and_the_gap_is_named(hub):
    """BUG-234: the first early read said "ready" while GLD and QQQ had no price of that day."""
    ran, now = [], at(12)
    while now < at(15):
        if (p := prep.plan(hub.st, now)):
            ran.append((now, p[1]))
            for k in p[1]:
                scanned(hub.st, now) if k == "find" else done(k, now, *(("partial", "no new bars for GLD, QQQ") if k == "market" else ()))
        now += timedelta(minutes=1)
    assert [ks for _, ks in ran].count(["market"]) == 1 and sum("market" in ks for _, ks in ran) == 2
    s = prep.status(hub.st, at(15))
    assert s["phase"] == "ready" and s["tone"] == "a" and "with gaps. Market data: no new bars for GLD, QQQ." in s["text"] and [g["key"] for g in s["gaps"]] == ["market"]


def _yahoo(last: dict):
    """yf.download: `last` = {symbol: its newest day or None} for each call in turn."""
    calls = []

    def dl(symbols, period):
        ends = last[len(calls)]
        calls.append(list(symbols))
        fr = {}
        for s in symbols:
            idx = pd.date_range("2026-12-28", ends[s]) if ends[s] else pd.DatetimeIndex([])
            fr[s] = pd.DataFrame({c: [10.0] * len(idx) for c in ("Open", "High", "Low", "Close", "Adj Close", "Volume")}, index=idx)
        return pd.concat(fr, axis=1) if len(fr) > 1 else fr[symbols[0]]
    return dl, calls


def test_names_yahoo_leaves_out_are_asked_for_again():
    from trading_hub.sources import yfinance_src as Y
    new, old = "2026-12-31", "2026-12-30"
    dl, calls = _yahoo([{"SPY": new, "IWM": new, "TLT": new, "GLD": None, "QQQ": old}, {"GLD": new, "QQQ": old}])
    gone: list = []
    rows = Y.fetch_bars(["SPY", "IWM", "TLT", "GLD", "QQQ"], "2y", dl, gone)
    assert calls[1:] == [["GLD", "QQQ"]] and gone == ["QQQ"]
    assert max(r[1] for r in rows if r[0] == "GLD") == new and max(r[1] for r in rows if r[0] == "QQQ") == old


def test_the_market_step_names_what_is_missing():
    r = {"yahoo": {"missing": ["GLD", "QQQ"], "error": "x"}, "history": {"missing": ["QQQ"], "error": "x"}, "cboe": {"error": "down"}}
    assert update._market_gaps(r, ["cboe", "history", "yahoo"]) == "no new bars for QQQ, GLD; not refreshed: cboe"
