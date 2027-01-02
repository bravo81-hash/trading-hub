"""Phone companion sync (phone/): encryption, the phone copy's shape, the inbox and one full cycle against a fake repo."""
import json

import pytest

from trading_hub.phone import crypt, payload, service
from trading_hub.risk import greeklines


@pytest.fixture
def secrets(monkeypatch):
    box = {}
    monkeypatch.setattr(crypt, "secret_get", lambda n: box.get(n))
    monkeypatch.setattr(crypt, "secret_set", lambda n, v: box.__setitem__(n, v) or "file")
    return box


def test_encrypt_round_trip_and_wrong_key():
    k = crypt.new_key()
    blob = crypt.encrypt({"a": 1, "s": "héllo"}, k)
    assert blob["v"] == "hub-phone/1" and "héllo" not in json.dumps(blob)
    assert crypt.decrypt(blob, k) == {"a": 1, "s": "héllo"}
    with pytest.raises(Exception):
        crypt.decrypt(blob, crypt.new_key())


def test_secret_file_fallback(monkeypatch):
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda n, *a, **k: (_ for _ in ()).throw(ImportError()) if n == "keyring" else real(n, *a, **k))
    assert crypt.secret_set("phone_key", "abc") == "file"
    assert crypt.secret_get("phone_key") == "abc"
    with pytest.raises(ValueError):
        crypt.secret_set("smtp", "x")


RAW = {
    "shell": {"session": "closed", "token": "SECRET-TOKEN", "tws": {"connected": True, "mode": "live"}, "accounts": ["MGN"]},
    "pnl": {"today": {"session": "2026-12-18", "accounts": {"MGN": {"nav": 100000.0, "nav_change": 900.0, "currency": "AUD",
                                                                    "by_ticker": {"SPX": {"daily": -1200.0}, "RUT": {"daily": 100.0}}}}},
            "history": {"accounts": ["MGN"], "weeks": [{"key": "2026-12-14", "days": ["2026-12-14", "2026-12-15"],
                                                         "acct": {"MGN": {"pnl": 2000.0, "pct": 2.04, "end_nav": 100000.0, "daily": [
                                                             {"date": "2026-12-14", "pnl": 100.0, "nav": 98000.0, "source": "IBKR Flex"},
                                                             {"date": "2026-12-15", "pnl": -50.5, "nav": 97949.5, "source": "IBKR Flex"}]}}}],
                        "months": []}},
    "risk/trades": {"trades": [{"id": "MGN:221", "status": "ok", "model": True, "xs": [i / 100 - 0.4 for i in range(81)],
                                "levels": list(range(81)), "steps": [{"label": "T+0", "days": 0, "ys": [float(i) for i in range(81)]}],
                                "trade": {"id": "MGN:221", "name": "8 JAN.F49.MGN.RUT - 2 LOTS", "account": "MGN", "pnl_now": 272.58,
                                          "total_pct": 7.2, "unquoted": ["2560P IB model"], "legs": [{"qty": -2, "strike": 2560.0, "right": "P"}]},
                                "greeks": {"delta": -1.43}}]},
    "risk/plans": {"plans": [{"id": "MGN:221", "plan": {"label": "Take profit", "tp": 7, "stop": -10, "secret_field": 1}}]},
    "review/journal": {"missing": "HTTP 500: boom"},
}


def test_shape_picks_fields_never_the_token():
    d = payload.shape(RAW)
    text = json.dumps(d)
    assert "SECRET-TOKEN" not in text and "secret_field" not in text
    assert d["hub"]["tws"] == "live"
    assert d["pnl"]["accounts"][0]["by_ticker"][0] == {"t": "SPX", "pnl": -1200.0}
    assert d["pnl"]["days"] == [{"d": "2026-12-14", "MGN": 100.0}, {"d": "2026-12-15", "MGN": -50.5}]  # numbers, not records
    t = d["trades"][0]
    assert len(t["xs"]) == 41 and len(t["steps"][0]["ys"]) == 41 and t["xs"][-1] == pytest.approx(0.4)
    assert t["plan"] == {"label": "Take profit", "tp": 7, "stop": -10} and t["unquoted"] == 1
    assert d["missing"]["review/journal"].startswith("HTTP 500")  # missing stays missing


def test_the_phone_gets_the_second_degree_greeks_and_todays_lines():
    from datetime import datetime, timedelta

    from trading_hub.risk import graph
    now = datetime.fromisoformat("2026-12-18T15:00:00-05:00")
    leg = lambda q, days: {"qty": q, "strike": 6700.0, "right": "P", "expiry": (now + timedelta(days=days)).date().isoformat(), "open_price": 50.0, "mark": {"mid": 60.0, "iv": .18}}  # noqa: E731
    g = graph.trade_graph({"id": "MGN:9", "name": "cal", "account": "MGN", "underlying": "SPX", "strategy": "TE", "spot": 6700.0, "legs": [leg(-1, 28), leg(1, 91)]}, now, rng=None)
    t = payload.shape({"risk/trades": {"trades": [g]}, "risk/book": {"wvega": 12.345678, "vega_by_expiry": g["greeks"]["by_expiry"]}})
    x, lines = t["trades"][0], t["trades"][0]["greek_lines"]
    assert x["greeks"]["wvega"] == payload.rnd(g["greeks"]["wvega"]) and len(x["greeks"]["by_expiry"]) == 2 and x["sd"] > 0
    assert 20 < len(lines["levels"]) == len(lines["wvega"]) < 35 and set(lines) == {"levels", "delta", "gamma", "theta", "vega", *greeklines.SECOND}
    assert t["book"]["wvega"] == 12.35 and len(t["book"]["vega_by_expiry"]) == 2
    # Gamma peaks at the strike: a week out, the points beside it alone would show too little of it (BUG-163).
    near = graph.trade_graph({"id": "MGN:10", "name": "short put", "account": "MGN", "underlying": "SPX", "strategy": "x", "spot": 6712.0, "legs": [{**leg(-1, 3), "strike": 6745.0, "mark": {"mid": 60.0}}]}, now, rng=None)
    y = payload.shape({"risk/trades": {"trades": [near]}})["trades"][0]
    assert {6712.0, 6745.0} <= set(y["greek_lines"]["levels"]) and y["greek_lines"]["levels"] == sorted(y["greek_lines"]["levels"])
    assert y["greek_lines"]["gamma"][y["greek_lines"]["levels"].index(6712.0)] == pytest.approx(near["greeks"]["gamma"], rel=0.02)
    assert [x["iv_src"] for x in y["legs"]] == ["default 20%"]      # the phone has to say that the Greeks are partly a guess
    del g["trade"]["legs"][0]["vol"]
    assert payload.shape({"risk/trades": {"trades": [g]}})["trades"][0]["greek_lines"] is None      # not guessed


def test_store_note_refuses_unknown_kinds():
    assert service.store_note({"id": "n1", "kind": "note", "text": "check RUT fly at open", "ref": "MGN:221"})
    assert not service.store_note({"id": "n2", "kind": "order", "text": "buy"})
    assert not service.store_note({"kind": "note"})
    rows = service.inbox()
    assert [r["id"] for r in rows] == ["n1"] and rows[0]["ref"] == "MGN:221"
    assert service.mark_done("n1") and service.inbox(open_only=True) == []


class FakeRepo:
    instances = []

    def __init__(self, repo, token):
        self.repo, self.pushed, self.deleted = repo, [], []
        self.files = {}
        FakeRepo.instances.append(self)

    def ensure_ready(self):
        return {"private": True}

    def list_inbox(self):
        return [{"name": p.split("/")[-1], "path": p, "sha": "s"} for p in self.files]

    def read(self, path):
        return self.files[path]

    def delete(self, path, sha):
        self.deleted.append(path)

    def push_snapshot(self, text):
        self.pushed.append(text)
        return "c"


def test_full_cycle(secrets, monkeypatch):
    monkeypatch.setattr(service, "Repo", FakeRepo)
    monkeypatch.setattr(service, "collect", lambda: RAW)
    assert service.sync()["ok"] is False  # not set up
    from trading_hub import state
    state.get().settings["phone"] = {"enabled": True, "repo": "me/hub-phone-sync"}
    secrets["phone_github"] = "tok"
    secrets["phone_key"] = k = crypt.new_key()
    note = crypt.encrypt({"id": "p1", "kind": "watch", "text": "", "ref": "NVDA", "created": "2026-12-19T06:00:00Z"}, k)
    FakeRepo.instances.clear()
    orig = FakeRepo.__init__

    def init(self, repo, token):
        orig(self, repo, token)
        self.files = {"inbox/p1.json": json.dumps(note), "inbox/bad.json": "{not json"}
    monkeypatch.setattr(FakeRepo, "__init__", init)
    r = service.sync()
    assert r["ok"] and r["pushed"], r
    repo = FakeRepo.instances[-1]
    assert sorted(repo.deleted) == ["inbox/bad.json", "inbox/p1.json"]  # unreadable notes are dropped, not retried forever
    sent = crypt.decrypt(json.loads(repo.pushed[0]), k)
    assert sent["inbox"][0]["ref"] == "NVDA" and sent["hub"]["tws"] == "live"
    assert service.sync(force=False)["pushed"] is False  # unchanged copy is not pushed again


def test_leak_gate_blocks_account_ids(secrets, monkeypatch):
    from trading_hub import state
    raw = {**RAW, "shell": {**RAW["shell"], "accounts": ["U1234567"]}}
    monkeypatch.setattr(service, "collect", lambda: raw)
    state.get().settings["accounts"] = {}
    d = service.build()  # unknown IDs are scrubbed to acct-xN by the scrubber, so nothing leaks
    assert "U1234567" not in json.dumps(d)


def test_public_repo_refused(secrets, monkeypatch):
    from trading_hub import state

    for flag in (False, None):  # unknown visibility fails closed too
        class Public(FakeRepo):
            def ensure_ready(self, flag=flag):
                return {"private": flag}
        monkeypatch.setattr(service, "Repo", Public)
        monkeypatch.setattr(service, "collect", lambda: RAW)
        state.get().settings["phone"] = {"repo": "me/open"}
        secrets.update(phone_github="t", phone_key=crypt.new_key())
        r = service.sync()
        assert not r["ok"] and "public" in r["error"]


def test_inbox_kept_on_transient_errors(secrets, monkeypatch):
    key = crypt.new_key()
    good = json.dumps(crypt.encrypt({"id": "n1", "kind": "note", "text": "hi"}, key))

    class Flaky(FakeRepo):
        def read(self, path):
            if path.endswith("net.json"):
                raise OSError("timeout")
            return self.files[path]
    r = Flaky("me/x", "t")
    r.files = {"inbox/net.json": good, "inbox/bad.json": json.dumps(crypt.encrypt({"id": "n2", "kind": "note", "text": "x"}, crypt.new_key())),
               "inbox/ok.json": good}
    assert service.pull_inbox(r, key) == 1
    assert sorted(r.deleted) == ["inbox/bad.json", "inbox/ok.json"]  # network failure kept, wrong key dropped
    monkeypatch.setattr(service, "store_note", lambda n: (_ for _ in ()).throw(RuntimeError("db locked")))
    r.deleted.clear()
    r.files = {"inbox/ok.json": good}
    assert service.pull_inbox(r, key) == 0 and r.deleted == []


def test_pair_link_carries_secrets_in_fragment(secrets):
    from trading_hub import state
    with pytest.raises(ValueError):
        service.pair_link()
    state.get().settings["phone"] = {"repo": "me/hub-phone-sync"}
    secrets.update(phone_github="tok", phone_key="k" * 43)
    u = service.pair_link()["url"]
    assert u.startswith("https://bravo81-hash.github.io/trading-hub/phone/#pair=") and "tok" not in u.split("#")[0]


def test_routes(secrets):
    from fastapi.testclient import TestClient

    from trading_hub.app import app
    from trading_hub.core import security
    c = TestClient(app, base_url="http://localhost:8800")
    assert c.get("/api/phone/status").json()["ready"] is False
    assert c.post("/api/phone/pair").status_code == 403  # token needed
    h = {"X-Hub-Token": security.TOKEN}
    r = c.post("/api/phone/setup", json={"repo": "me/hub-phone-sync", "token": "tok"}, headers=h)
    assert r.status_code == 200 and r.json()["ready"] is True
    assert "#pair=" in c.post("/api/phone/pair", headers=h).json()["url"]
    assert c.post("/api/phone/setup", json={"repo": "not a repo"}, headers=h).status_code == 422


def test_breadth_and_strategies_reach_the_phone():
    from trading_hub.core import clock
    from trading_hub.phone import payload
    from trading_hub.strategies import library
    raw = {"market/breadth": {"series": {"BR.SPX.50": {"label": "S&P 500 above 50DMA", "now": 42.9, "hist": [{"d": "2026-12-01", "v": 40.0}]}}}, "strategies": library.build(clock.now_et())}
    out = payload.shape(raw)
    assert out["breadth"]["series"]["SPX.50"]["now"] == 42.9 and "desk" not in out
    rows = out["strategies"]
    assert len(rows) == len(raw["strategies"]["rows"]) and all(20 < len(r["xs"]) == len(r["ys"]) < 90 and r["exits"] and r["wrong"] for r in rows)
    assert len(json.dumps(rows)) < 60_000      # it travels with every copy
    assert payload.shape({"strategies": {"missing": "x"}})["strategies"] == []


def test_trade_plans_reach_the_phone():
    from fastapi.testclient import TestClient

    from trading_hub.app import app
    from trading_hub.phone import payload
    raw = TestClient(app, base_url="http://localhost:8800").get("/api/strategies").json()
    out = payload.shape({"strategies": raw})
    plans, drawn = out["trade_plans"], {r["id"]: r for r in out["strategies"]}
    assert [r["id"] for r in plans["rows"]] == [r["id"] for r in raw["plans"]["rows"]] and len(plans["rows"]) >= 20
    assert all(r["sketch"] or r["shape"] or r["id"] in drawn for r in plans["rows"])      # each one has something to draw on the phone
    assert len(json.dumps(plans)) < 45_000
    assert not payload.shape({"strategies": {"missing": "x"}})["trade_plans"]["rows"]


def test_the_market_turned_list_reaches_the_phone_without_example_trades():
    from trading_hub.phone import payload
    row = {"id": "1", "name": "A14", "account": "MGN", "pnl": -610.0, "why": "VIX/VIX3M closed at 0.97", "secret": 1}
    raw = {"switch": {"step": "turned", "since": "2026-11-19"}, "choices": [{"id": "out", "label": "Stay out"}],
           "book": {"status": "ok", "demo": False, "as_of": "x", "groups": [{"id": "tents", "title": "Index tents", "say": "", "rows": [row]}], "look": [], "unread": [{**row, "group": "index"}], "leave": [row],
                    "hedge": {"status": "ok", "rows": [{"account": "MGN", "long": 1000.0}]}}}
    t = payload.shape({"risk/switch": raw})["turn"]
    assert t["switch"]["step"] == "turned" and t["choices"][0]["id"] == "out" and t["book"]["hedge"]["rows"]
    got = t["book"]["groups"][0]["rows"][0]
    assert got["pnl"] == -610.0 and "secret" not in got and t["book"]["unread"][0]["group"] == "index"
    demo = payload.shape({"risk/switch": {**raw, "book": {**raw["book"], "demo": True}}})["turn"]["book"]
    assert demo == {"status": "missing", "why": payload.DEMO}                             # the step still goes, the example trades don't
    off = payload.shape({"risk/switch": {**raw, "book": {"status": "missing", "why": "TWS is closed"}}})["turn"]
    assert off["book"] == {"status": "missing", "why": "TWS is closed"} and off["switch"]["step"] == "turned"
    assert payload.shape({"risk/switch": {"missing": "x"}})["turn"] == {}


def test_the_wall_reaches_the_phone():
    from trading_hub.phone import payload
    n = 260
    raw = {"market/ohlcv?symbol=AMEX:SPY&count=340": {"bars": {"d": [f"d{i}" for i in range(n)], "c": [100.0 + i for i in range(n)]}},
           "market/sectors": {"risk_on": False, "beat": 1, "live": 2, "ratio": {"dates": ["2026-12-28", "2026-12-29"]}, "rows": [{"sym": "XLP", "name": "Staples", "rs": 4.8, "secret": 1}]},
           "market/watchlist": {"watch": [{"sym": "NYSE:HD", "close": None, "stfs": None}]}, "stocks/macro": {"rows": [{"ticker": "GLD", "status": "trend"}]}}
    w = payload.shape(raw)["wall"]
    assert len(w["spy"]) == 65 and w["spy"][-1] == ["d259", 359.0, 334.5, 259.5]     # the averages of the last 50 and 200 closes
    assert w["sectors"]["date"] == "2026-12-29" and w["sectors"]["rows"] == [{"sym": "XLP", "name": "Staples", "rs": 4.8}]
    assert w["watch"][0]["sym"] == "NYSE:HD" and w["macro"] == [{"ticker": "GLD", "status": "trend"}]
    raw["market/ohlcv?symbol=AMEX:SPY&count=340"]["bars"] = {"d": ["a", "b"], "c": [1.0, 2.0]}
    assert payload.shape(raw)["wall"]["spy"][-1] == ["b", 2.0, None, None]              # too few closes: no average, never a guess
    empty = payload.shape({k: {"missing": "x"} for k in raw})
    assert empty["wall"]["spy"] == [] and empty["wall"]["sectors"]["rows"] == [] and empty["missing"]["market/sectors"] == "x"


def test_the_log_reaches_the_phone():
    from trading_hub.phone import payload
    leg = {"label": "SPX 19Feb 6020P", "status": "QTY_MISMATCH", "ibkr_qty": -2, "one_qty": -1, "actionable": True, "secret": 1}
    raw = {"review/journal": {"journal": {"trades": [{"key": "G#1", "name": "SPX A14", "ticker": "SPX", "close": "2026-11-13T10:00", "exit_us": "2026-11-12", "pnl": -396.0, "legs": []}, {"key": "G#2", "close": None}],
                                          "book": [{"key": "G#1", "keys": ["G#1"], "decision": "a", "followed": False}, {"key": "G#2", "decision": "b"}],
                                          "manual": {"journal_reviews": [{"decision": "a", "lesson": "Out on the day"}, {"decision": "b", "lesson": "x"}]}}, "due": {"due": [{"decision": "a", "why": ["stop"]}]}},
           "strategies": {"not_used": [{"name": "Jade lizard", "result": "lost"}]},
           "positions": {"status": "ok", "result": {"captured_at": "2026-12-30T15:00:00Z", "recon": {"accounts": {"MGN": [leg, {**leg, "actionable": False}]}, "unsettled_trades": [], "ghost_trades": []}}}}
    x = payload.shape(raw)["log"]
    assert [t["key"] for t in x["journal"]["trades"]] == ["G#1"] and "legs" not in x["journal"]["trades"][0]
    assert [b["decision"] for b in x["journal"]["book"]] == ["a"] and x["journal"]["manual"]["journal_reviews"] == [{"decision": "a", "lesson": "Out on the day"}]
    assert x["due"]["due"] == [{"decision": "a", "why": ["stop"]}] and x["not_used"][0]["name"] == "Jade lizard"
    assert len(x["recon"]["accounts"]["MGN"]) == 1 and "secret" not in x["recon"]["accounts"]["MGN"][0]
    raw["positions"] = {"status": "missing", "result": None}
    assert payload.shape(raw)["log"]["recon"] is None                                   # not compared: never an empty list, which reads as all matched
    out = payload.shape({**raw, "positions": {"result": {"demo": True, "recon": {"accounts": {}}}}})
    assert out["log"]["recon"] is None and out["missing"]["positions"] == payload.DEMO   # his ONE is never compared with the demo book


def test_collect_retries_missing_hourly_views(monkeypatch):
    calls = []

    def fake_get(paths):
        calls.append(list(paths))
        return {p: ({"missing": "building"} if p == "market/breadth" and len(calls) <= 2 else {"ok": 1}) for p in paths}
    monkeypatch.setattr(service, "_get", fake_get)
    monkeypatch.setitem(service._SLOW, "at", 0.0)
    monkeypatch.setitem(service._SLOW, "raw", {})
    assert service.collect()["market/breadth"] == {"missing": "building"}  # cycle 1: fast + hourly, breadth not built yet
    assert service.collect()["market/breadth"] == {"ok": 1}  # cycle 2: fast, then breadth alone again
    assert calls[-1] == ["market/breadth"]


def test_get_falls_back_in_process_when_no_server(monkeypatch):
    from trading_hub import state
    app_cfg = state.get().settings.setdefault("app", {})
    monkeypatch.setitem(app_cfg, "port", 1)  # nothing listens there
    out = service._get(["health"])
    assert out["health"].get("missing") is None


LIVE = {"risk": {"status": "ok", "result": {"captured_at": "2026-12-21T19:54:59-05:00", "book": {"nav": 100000}}, "freshness": {"age_min": 1}},
        "risk/trades": {"status": "ok", "as_of": "2026-12-21T19:42:41-05:00", "trades": [{"trade": {"id": "MGN:1", "name": "T1"}, "xs": []}]},
        "pnl": {"history": {"accounts": ["MGN"]}, "today": {"session": "2026-12-21", "captured_at": "2026-12-21T19:47:05-05:00", "accounts": {"MGN": {"nav": 100000}}}}}
RESTARTED = {"risk": {"status": "missing", "freshness": {}}, "risk/trades": {"status": "missing", "why": "not read"},
             "pnl": {"history": {"accounts": ["MGN"]}, "today": None}}


def _fresh_kept():
    st = service._db()
    with st.lock:
        st.con.execute("DELETE FROM phone_kept")
        st.con.commit()


def test_phone_keeps_positions_when_the_hub_restarts_with_tws_closed(monkeypatch):
    monkeypatch.setattr(service, "KEEP_DAYS", 36500)  # the readings above carry fixed dates: how old they are is not the point here
    _fresh_kept()
    first = service.keep_last(json.loads(json.dumps(LIVE)))
    assert first["_kept"] == {} and payload.shape(first)["kept"] is None  # live figures: nothing stands in
    raw = service.keep_last(json.loads(json.dumps(RESTARTED)))
    out = payload.shape(raw)
    assert out["trades"][0]["name"] == "T1" and out["risk"]["nav"] == 100000
    assert out["pnl"]["accounts"][0]["alias"] == "MGN" and out["pnl"]["session"] == "2026-12-21"
    assert out["kept"]["at"] == "2026-12-22T00:42:41+00:00"  # the oldest reading's own time, never the time of the copy
    assert set(out["kept"]["views"]) == {"risk", "risk/trades", "pnl"}


def test_an_empty_book_that_was_read_replaces_the_kept_one(monkeypatch):
    monkeypatch.setattr(service, "KEEP_DAYS", 36500)  # the readings above carry fixed dates: how old they are is not the point here
    _fresh_kept()
    service.keep_last(json.loads(json.dumps(LIVE)))
    flat = {**json.loads(json.dumps(LIVE)), "risk/trades": {"status": "ok", "as_of": "2026-12-22T10:00:00-05:00", "trades": []}}
    assert payload.shape(service.keep_last(flat))["trades"] == []
    again = payload.shape(service.keep_last(json.loads(json.dumps(RESTARTED))))
    assert again["trades"] == [] and "risk/trades" in again["kept"]["views"]  # closed trades do not come back


def test_nothing_kept_yet_stays_missing():
    _fresh_kept()
    out = payload.shape(service.keep_last(json.loads(json.dumps(RESTARTED))))
    assert out["kept"] is None and out["trades"] == [] and out["risk"]["nav"] is None


# ------------------------------------------------------------------ 23 Dec 2026, second review, brief 3
def _copy(x):
    return json.loads(json.dumps(x))


def _live(days_ago=0.1, **more):
    """The LIVE views, read `days_ago`."""
    from datetime import UTC, datetime, timedelta
    at = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat(timespec="seconds")
    v = _copy(LIVE)
    v["risk"]["result"]["captured_at"] = v["risk/trades"]["as_of"] = v["pnl"]["today"]["captured_at"] = at
    return {**v, **more}, at


def test_a_kept_reading_carries_its_time_and_why_it_was_needed():
    _fresh_kept()
    first, at = _live()
    out = payload.shape(service.keep_last(first))
    assert out["kept"] is None and out["read_at"]["risk/trades"] == at       # live figures carry their own time too
    out = payload.shape(service.keep_last(_copy(RESTARTED)))
    assert out["read_at"]["risk/trades"] == at and out["kept"]["why"]["risk/trades"] == "not read"


def test_a_reading_older_than_four_days_no_longer_stands_in():
    _fresh_kept()
    service.keep_last(_live(4.2)[0])
    out = payload.shape(service.keep_last(_copy(RESTARTED)))
    assert out["kept"] is None and out["trades"] == [] and out["risk"]["nav"] is None
    assert "over 4 days old" in out["missing"]["risk/trades"] and out["missing"]["risk/trades"].startswith("not read")
    _fresh_kept()
    service.keep_last(_live(3.8)[0])                                          # Friday's close on a long weekend's Tuesday
    assert payload.shape(service.keep_last(_copy(RESTARTED)))["trades"][0]["name"] == "T1"


def test_the_demo_book_is_never_kept_nor_sent_as_yours():
    _fresh_kept()
    demo = {**_live()[0]}
    demo["risk/trades"] = {**demo["risk/trades"], "demo": True}
    out = payload.shape(service.keep_last(_copy(demo)))
    assert out["trades"] == [] and "demo book" in out["missing"]["risk/trades"]
    service.keep_last(_live()[0])
    out = payload.shape(service.keep_last(_copy(demo)))
    assert out["trades"][0]["name"] == "T1" and "risk/trades" in out["kept"]["views"]      # your own last reading instead


def test_a_reading_that_does_not_say_when_is_sent_but_not_kept():
    _fresh_kept()
    v, _ = _live()
    v["risk/trades"].pop("as_of")
    out = payload.shape(service.keep_last(v))
    assert out["trades"][0]["name"] == "T1" and "risk/trades" not in out["read_at"]
    assert payload.shape(service.keep_last(_copy(RESTARTED)))["trades"] == []


def test_the_copy_goes_out_whatever_is_wrong_with_the_kept_rows(monkeypatch):
    import sqlite3
    _fresh_kept()
    first, at = _live()
    service.keep_last(first)
    st = service._db()
    with st.lock:
        st.con.execute("UPDATE phone_kept SET body='{broken' WHERE path='risk/trades'")
        st.con.commit()
    out = payload.shape(service.keep_last({"risk": {"missing": "HTTP 500"}}))            # the P&L wasn't even collected
    assert out["pnl"]["accounts"][0]["alias"] == "MGN" and out["risk"]["nav"] == 100000
    assert "could not be used" in out["missing"]["risk/trades"] and out["trades"] == []

    class Locked:
        def execute(self, *a):
            raise sqlite3.OperationalError("database is locked")
    from types import SimpleNamespace
    def gone():
        raise sqlite3.OperationalError("disk I/O error")
    for bad in (lambda: SimpleNamespace(lock=st.lock, con=Locked()), gone):     # a statement fails, or the file can't be opened at all
        monkeypatch.setattr(service, "_db", bad)
        live, at = _live()
        out = payload.shape(service.keep_last(live))
        # today's reading goes out as today's: it could not be stored, which is not the same as missing
        assert out["trades"][0]["name"] == "T1" and out["read_at"]["risk/trades"] == at and "risk/trades" not in out["missing"]
        out = payload.shape(service.keep_last(_copy(RESTARTED)))
        assert out["trades"] == [] and "could not be used" in out["missing"]["risk/trades"]
        monkeypatch.setattr(service, "collect", lambda: service.keep_last(_live()[0]))
        out = service.build()
        assert out["trades"][0]["name"] == "T1" and out["inbox"] == [] and "could not read its notes" in out["missing"]["inbox"]


# ------------------------------------------------------------------ 23 Dec 2026, third review, brief 2
def _put_kept(path, at, body):
    """A row as an older hub wrote it, before kept readings were checked."""
    st = service._db()
    with st.lock:
        st.con.execute("INSERT OR REPLACE INTO phone_kept(path, at, body) VALUES(?,?,?)", (path, at, body if isinstance(body, str) else json.dumps(body)))
        st.con.commit()


def _demo_views():
    """Every TWS-fed view as the hub's demo book writes it; the marker must be nowhere in the copy."""
    trades = [{"trade": {"id": "D:1", "name": "DEMO-MARK"}, "xs": []}]
    v = _copy(_live()[0])
    for p in ("risk/trades", "risk/plans", "risk/book", "risk/book?days=7", "risk/capital"):
        v[p] = {"status": "ok", "demo": True, "source": "demo: c3_book.json", "as_of": v["risk/trades"]["as_of"], "trades": trades, "rows": trades}
    v["risk"]["result"].update(source="demo: c3_book.json", book={"nav": 987654})
    v["pnl"]["today"].update(source="demo: c3_book.json", accounts={"MGN": {"nav": 987654}})
    return v


def test_a_demo_or_undated_row_kept_by_an_older_hub_never_stands_in():
    from datetime import UTC, datetime
    _fresh_kept()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    good = _live()[0]["risk/trades"]
    for body in ({**good, "demo": True}, {**good, "source": "demo: c3_book.json"}, {k: x for k, x in good.items() if k != "as_of"}):
        _put_kept("risk/trades", now, body)
        out = payload.shape(service.keep_last(_copy(RESTARTED)))
        assert out["trades"] == [] and out["kept"] is None and "risk/trades" not in out["read_at"]
        assert "kept reading" in out["missing"]["risk/trades"]
    _put_kept("risk/trades", now, {"status": "missing", "as_of": now, "trades": []})      # "not loaded" is not "you hold nothing"
    out = payload.shape(service.keep_last(_copy(RESTARTED)))
    assert out["kept"] is None and "no positions data" in out["missing"]["risk/trades"]
    _put_kept("risk/trades", now, _live(-9)[0]["risk/trades"])                            # nine days ahead: a wrong clock
    out = payload.shape(service.keep_last(_copy(RESTARTED)))
    assert out["kept"] is None and "in the future" in out["missing"]["risk/trades"]


def test_the_four_days_count_from_the_readings_own_time_not_the_rows():
    from datetime import UTC, datetime
    _fresh_kept()
    _put_kept("risk/trades", datetime.now(UTC).isoformat(timespec="seconds"), _live(5)[0]["risk/trades"])
    out = payload.shape(service.keep_last(_copy(RESTARTED)))
    assert out["trades"] == [] and out["kept"] is None and "over 4 days old" in out["missing"]["risk/trades"]
    first, at = _live(2)
    _put_kept("risk/trades", datetime.now(UTC).isoformat(timespec="seconds"), first["risk/trades"])
    assert payload.shape(service.keep_last(_copy(RESTARTED)))["read_at"]["risk/trades"] == at


def test_the_demo_book_goes_nowhere_when_the_kept_rows_or_the_database_fail(monkeypatch):
    import sqlite3
    from types import SimpleNamespace
    _fresh_kept()
    for p in payload.TWS_FED:
        _put_kept(p, "2026-12-22T00:00:00+00:00", "{broken")
    st = service._db()

    class Locked:
        def execute(self, *a):
            raise sqlite3.OperationalError("database is locked")
    broken = SimpleNamespace(lock=st.lock, con=Locked())
    for db in (st, broken):
        monkeypatch.setattr(service, "_db", lambda db=db: db)
        out = payload.shape(service.keep_last({**_demo_views(), "market/term": {"date": "2026-12-22"}}))
        text = json.dumps(out)
        assert "DEMO-MARK" not in text and "987654" not in text
        for p in ("risk", "risk/trades", "risk/plans", "pnl"):
            assert "demo book" in out["missing"][p], p
        assert out["market"]["term"]["date"] == "2026-12-22"            # the other screens still go out


def test_the_phone_copy_itself_refuses_anything_that_says_demo():
    out = payload.shape({"stocks/ideas": {"status": "ok", "demo": True, "at": "2026-12-22 10:00", "rows": [{"ticker": "DEMO-MARK"}]}})
    assert out["stocks"]["ideas"] == [] and "demo data" in out["missing"]["stocks/ideas"]


def test_the_demo_books_limits_are_not_his():
    from trading_hub.session import check as C
    acct = {"label": "MGN", "over": False, "tightest": {"what": "5% fall in a day", "pct": 5, "limit": 10}}
    assert C.limits({"status": "ok", "accounts": [acct]}, "MGN")["state"] == "ok"
    x = C.limits({"status": "ok", "demo": True, "accounts": [acct]}, "MGN")
    assert x["state"] == "missing" and "demo book" in x["sub"]


def test_a_view_that_keeps_failing_is_not_asked_for_every_cycle(monkeypatch):
    calls = []
    monkeypatch.setattr(service, "_get", lambda paths: calls.append(list(paths)) or {p: {"missing": "HTTP 500"} if p == "market/breadth" else {"ok": 1} for p in paths})
    monkeypatch.setitem(service._SLOW, "raw", {})
    for _ in range(8):
        service.collect()
    assert calls.count(["market/breadth"]) == service.RETRIES


def test_only_the_hub_itself_is_read(monkeypatch):
    """Another program on the hub's port must not be taken for it: the views are then read in-process."""
    import http.server
    import threading

    from trading_hub import state

    class Other(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setitem(state.get().settings.setdefault("app", {}), "port", srv.server_port)
        assert service._get(["health"])["health"]["app"] == "trading-hub"
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_hub_says_where_a_secret_really_is(monkeypatch):
    """The page called every pasted Flex token "keyring", also when Windows offered none and it went to a plain file."""
    import sys
    from types import SimpleNamespace

    from trading_hub.phone import crypt
    box = {}
    monkeypatch.setitem(sys.modules, "keyring", None)          # no keyring on this PC
    assert crypt.secret_where("flex_token") is None
    assert crypt.secret_set("flex_token", "abc12345") == "file" == crypt.secret_where("flex_token")
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda s, n: box.get(n), set_password=lambda s, n, v: box.update({n: v})))
    assert crypt.secret_set("flex_token", "def67890") == "keyring" == crypt.secret_where("flex_token")
    assert "abc12345" not in crypt._file().read_text(encoding="utf-8") and "def67890" not in crypt._file().read_text(encoding="utf-8")


def test_pnl_calendar_reaches_the_phone():
    day = {"d": "2026-12-15", "spx": 0.123456, "a": {"MGN": {"p": -50.5, "n": 97949.5, "b": 98000.0, "f": None, "s": "2026-12-11"}},
           "t": {"MGN": [[f"T{i}", float(i)] for i in range(11)]}}
    old = {"d": "2025-01-02", "spx": None, "a": {}}
    c = payload._pnl_calendar({"today": "2026-12-16", "currency": {"MGN": "AUD"}, "closed": ["2020-12-25", "2026-12-25"], "days": [old] + [day] * 275})
    assert len(c["days"]) == 275 and c["closed"] == ["2026-12-25"]
    assert c["days"][0]["a"] == {"MGN": {"p": -50.5, "n": 97949.5, "b": 98000.0, "s": "2026-12-11"}} and c["days"][0]["spx"] == 0.1235
    assert len(c["days"][0]["t"]["MGN"]) == 8
    days = [{"d": d, "spx": None, "a": {}} for d in ("2025-11-28", "2025-12-01", "2025-12-31", "2026-12-15")]
    c = payload._pnl_calendar({"today": "2026-12-16", "days": days, "live": "2026-12-16", "statement": "2026-12-11"}, "2026-12-16T11:00:00-05:00")
    assert [x["d"] for x in c["days"]] == ["2025-12-01", "2025-12-31", "2026-12-15"]      # whole months: the oldest one adds up as on the PC
    assert (c["live"], c["statement"], c["at"]) == ("2026-12-16", "2026-12-11", "2026-12-16T11:00:00-05:00")
    assert payload._pnl_calendar(None) is None                        # a PC that doesn't have it yet: the phone keeps its old grid


def test_no_test_can_reach_the_real_keyring():
    """BUG-196: on a computer with his real token in the keyring, a failing test printed it."""
    with pytest.raises(ImportError):
        import keyring  # noqa: F401
    assert crypt.secret_set("flex_token", "abc12345") == "file" and crypt.secret_get("flex_token") == "abc12345"
