"""Session (guided last-hour workflow): the go / no-go verdict, per-strategy cards, the session log and the routes."""
import threading
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import clock, db, security
from trading_hub.session import check as C
from trading_hub.session import service as S
from trading_hub.session import store as L

client = TestClient(app, base_url="http://localhost:8800")
IN_WINDOW = datetime(2026, 12, 4, 15, 10, tzinfo=clock.ET)  # Friday, 50 minutes before the close
H = {"X-Hub-Token": security.TOKEN}


@pytest.fixture(autouse=True)
def _no_heads_refresh(monkeypatch):
    """The heads-up route starts a background web refresh when its copy is stale: not in tests."""
    from trading_hub.desk import heads
    monkeypatch.setattr(heads, "stale", lambda st: False)


FRESH = [{"source": k, "label": k, "state": "ok", "age_min": 1.0} for k in C.KEY_SOURCES]


def _all_ok() -> list[dict]:
    tws = {"connected": True, "mode": "live", "client_id": 50}
    reg = {"big_move": {"n_on": 0, "cluster": False, "strong_cluster": False}, "banner": {"label": "Calm", "tone": "green"}}
    lim = {"status": "ok", "accounts": [{"label": "MGN", "over": False, "tightest": {"what": "5% fall in a day", "pct": 4.0, "limit": 10}}]}
    return [C.connection(tws, FRESH), C.recon({"result": {"recon": {"accounts": {"MGN": []}}}}), C.big_move(reg), C.regime(reg),
            C.readiness({"size": "Full size", "why": "calm"}), C.gate("ivts", "VIX / VIX3M", {"ok": True, "value": 0.86}, "all"),
            C.gate("front", "VIX9D / VIX", {"ok": True, "value": 0.9}, "A14"), C.events({"score": {"level": "green", "why": []}}, {}),
            C.limits(lim, "MGN")]


def test_all_checks_pass_is_go_at_full_size():
    v = C.verdict(_all_ok(), "Full size")
    assert v["state"] == "go" and v["tone"] == "g" and v["label"] == "GO · full size"


def test_missing_never_passes():
    checks = _all_ok()
    checks[4] = C.readiness(None)  # readiness unknown
    v = C.verdict(checks, None)
    assert checks[4]["state"] == "missing"
    assert v["state"] == "no_entries" and "Readiness" in v["why"]
    # a missing limits row is also a no
    checks = _all_ok()
    checks[8] = C.limits({"status": "ok", "accounts": []}, "MGN")
    assert C.verdict(checks, "Full size")["state"] == "no_entries"


def test_blockers():
    for i, c in ((0, C.connection({"connected": False, "last_error": "refused"}, [])),
                 (4, C.readiness({"size": "Stand aside", "why": "sit-out rule"})),
                 (8, C.limits({"status": "ok", "accounts": [{"label": "MGN", "over": True, "alerts": ["A14 over cap"]}]}, "MGN"))):
        checks = _all_ok()
        checks[i] = c
        v = C.verdict(checks, "Full size")
        assert v["state"] == "no_entries" and v["tone"] == "r", c


def test_warnings_go_amber():
    checks = _all_ok()
    checks[7] = C.events({"score": {"level": "red", "why": ["CPI tomorrow 08:30 ET"]}}, {"events": [{"title": "CPI"}]})
    v = C.verdict(checks, "Full size")
    assert v["state"] == "go" and v["tone"] == "a" and "Event risk" in v["why"]
    assert "calendars step down" in checks[7]["sub"]
    # a strong big-move cluster warns (its banner says prefer a symmetrical fly) but doesn't stop managing or entering
    b = C.big_move({"big_move": {"n_on": 3, "cluster": True, "strong_cluster": True}})
    assert b["state"] == "fail" and not b["blocks"] and "symmetrical fly" in b["sub"]
    # half size reads amber
    assert C.verdict(_all_ok(), "Half size")["label"] == "GO · half size"


def test_term_structure_gate_blocks_every_entry():
    checks = _all_ok()
    checks[5] = C.gate("ivts", "VIX / VIX3M", {"ok": False, "value": 0.93, "rule": "under 0.9"}, "every structure", blocks=True)
    assert C.verdict(checks, "Full size")["state"] == "no_entries"
    checks[5] = C.gate("ivts", "VIX / VIX3M", None, "every structure", blocks=True)
    assert C.verdict(checks, "Full size")["state"] == "no_entries"  # unknown is not a pass


def test_stale_data_blocks_entries_in_market_hours():
    tws = {"connected": True, "mode": "live"}
    stale = [dict(f, state="stale", age_min=45.0) if f["source"] == "index_chain" else f for f in FRESH]
    c = C.connection(tws, stale, live=True)
    assert c["state"] == "fail" and c["blocks"] and "45 min ago" in c["sub"]
    checks = _all_ok()
    checks[0] = c
    assert C.verdict(checks, "Full size")["state"] == "no_entries"
    never = [f for f in FRESH if f["source"] != "risk_marks"]  # never fetched counts too
    assert C.connection(tws, never, live=True)["state"] == "fail"
    assert C.connection(tws, stale, live=False)["state"] == "warn"  # weekend planning only warns
    assert C.connection(tws, FRESH)["asof"] is None
    assert C.connection(tws, FRESH, readings=[_reading("2026-12-28T20:41:10+00:00")])["asof"] == "Mon 15:41 ET, the oldest reading"


def _reading(at, state="ok", why=None, label="SPX quotes"):
    return {"id": "x", "label": label, "state": state, "at": at, "why": why}


def test_data_fresh_is_never_said_over_a_reading_that_is_not():
    """BUG-182: FLY quotes nobody had read and yesterday's VIX stood under "data fresh". Amber, and it stops nothing."""
    tws = {"connected": True, "mode": "live"}
    c = C.connection(tws, FRESH, True, [_reading("2026-12-28T20:41:10+00:00"), _reading(None, "missing", "not fetched yet", "FLY quotes")])
    assert (c["state"], c["value"], c["sub"], c["blocks"]) == (C.WARN, "TWS live · 1 reading not current", "FLY quotes: not fetched yet", False)
    checks = _all_ok()
    checks[0] = c
    assert C.verdict(checks, "Full size")["state"] == "go"


def _acct(label, pct, limit=10, **more):
    return {"label": label, "over": False, "tightest": {"what": "5% fall in a day", "pct": pct, "limit": limit}, **more}


def test_all_shows_the_account_with_the_least_room_and_every_warning():
    """BUG-183: under "All" the card showed the first account by name, and a warning without a percentage of its own was green."""
    room = lambda *a, who="All": C.limits({"status": "ok", "accounts": list(a)}, who)  # noqa: E731
    c = room(_acct("Borg", 1.0), _acct("MGN", 4.0), _acct("SMSF", 9.0))
    assert (c["state"], c["value"]) == (C.OK, "SMSF: 9.0% of 10%") and room(_acct("MGN", 4.0), who="MGN")["value"] == "4.0% of 10%"
    c = room(_acct("Borg", 1.0), _acct("MGN", 4.0, alerts=["3 SPX ids open: the rule's cap is 2", "every bad result at once would cost at least 12% of NAV, over your 10% risk budget"]))
    assert c["state"] == C.WARN and c["sub"] == "MGN: 3 SPX ids open: the rule's cap is 2 (and 1 more). A warning: it stops no new trade" and not c["blocks"]
    c = room(_acct("MGN", 4.0), {"label": "SMSF", "over": False, "tightest": None, "reason": "no NAV for this account"})
    assert c["state"] == C.WARN and c["sub"] == "SMSF: not checked, no NAV for this account"
    # a crash figure on guessed volatility is not known, also when he has no limit for the day
    c = room(_acct("MGN", 40.0, stress={"guessed": 2, "limit": None}, crash={"pct": 40.0, "limit": 20}, reason="2 of 4 option legs have no live volatility"), who="MGN")
    assert c["state"] == C.MISSING


def test_no_go_outside_market_hours():
    v = C.verdict(_all_ok(), "Full size", live=False)
    assert v["state"] == "closed" and "plan only" in v["label"] and "full size" in v["why"]
    assert S.card(S.CARDS[0], [_row()], v, {}, _fams())["state"] == "wait"


def test_unknown_event_feed_is_missing_not_calm():
    assert C.events({"score": {"level": "unknown", "why": ["macro calendar down"]}}, {})["state"] == "missing"


def _row(**kw):
    r = {"id": "a14-SPX-0", "group": "a14", "sym": "SPX", "stale": False, "blocked": False, "score": 80,
         "gates": [{"name": "VIX/VIX3M", "ok": True, "value": 0.85}, {"name": "VIX9D/VIX", "ok": True, "value": 0.9}]}
    return {**r, **kw}


GO = {"state": "go", "size": "Full size", "label": "GO · full size"}


def _fams(a14_spx="Full size", a14_rut="Full size", cal_rut="Full size", state="ok"):
    st = lambda z: "fail" if z == C.STAND_ASIDE else state  # noqa: E731
    return [{"family": "a14", "size": a14_spx, "state": st(a14_spx), "why": "a14",
             "by_sym": {"SPX": {"size": a14_spx, "state": st(a14_spx), "why": "spx"}, "RUT": {"size": a14_rut, "state": st(a14_rut), "why": "rut"}}},
            {"family": "f49", "size": "Quarter size", "state": "warn", "why": "f49"},
            {"family": "cal", "size": "Full size", "state": "ok", "why": "cal",
             "by_sym": {"SPX": {"size": "Full size", "state": "ok", "why": "c"}, "RUT": {"size": cal_rut, "state": st(cal_rut), "why": "cal rut"}}}]


def test_cards():
    """11 Dec (one verdict): a card's size is its family's size from the Check (snapshot.families), the same one the
    header and Index show; stand aside there is a FAIL on the card, not a pass at some other size."""
    a14 = S.CARDS[0]
    assert S.card(a14, [], GO, {}, _fams())["state"] == "none"
    c = S.card(a14, [_row()], GO, {}, _fams(a14_spx="Half size"))
    assert c["state"] == "pass" and c["size"] == "Half size"
    bad = _row(gates=[{"name": "VIX/VIX3M", "ok": False, "value": 0.93, "rule": "under 0.9"}])
    c = S.card(a14, [bad], GO, {}, _fams())
    assert c["state"] == "fail" and "VIX/VIX3M" in c["why"]
    assert S.card(a14, [_row(gates=[{"name": "VIX9D/VIX", "ok": None}])], GO, {}, _fams())["state"] == "wait"
    assert S.card(a14, [_row(blocked=True, conflicts=[{"why": "same expiry held"}])], GO, {}, _fams())["state"] == "fail"
    assert S.card(a14, [_row(stale=True, stale_short="no chain")], GO, {}, _fams())["state"] == "wait"
    c = S.card(a14, [_row()], GO, {}, _fams(a14_spx="Stand aside"))
    assert c["state"] == "fail" and "stand aside" in c["why"]
    assert S.card(a14, [_row()], {"state": "no_entries", "label": "Manage only"}, {}, _fams())["state"] == "wait"
    assert S.card(a14, [_row()], GO, {}, None)["state"] == "wait"          # no family sizes: never a pass
    # RUT rows don't land on the SPX card; calendars take the per-symbol size
    assert S.card(a14, [_row(sym="RUT")], GO, {}, _fams())["state"] == "none"
    cal = next(c for c in S.CARDS if c["id"] == "cal")
    assert S.card(cal, [_row(group="cal", sym="RUT")], GO, {}, _fams(cal_rut="Stand aside"))["state"] == "fail"
    f49 = next(c for c in S.CARDS if c["id"] == "f49")
    assert S.card(f49, [_row(group="f49")], GO, {}, _fams())["size"] == "Quarter size"


def test_final_verdict_counts_only_passing_cards():
    """11 Dec: "GO · F49, put BWB, fly only" over a put BWB card that said FAIL. The day's verdict names only the
    structures whose card passes, and says No entry when none does."""
    base = {"state": "go", "tone": "a", "label": "GO · F49, put BWB, fly only", "size": "Quarter size"}
    cards = [{"id": "f49", "label": "F49 put fly", "state": "pass", "size": "Quarter size", "row": {"id": "f"}, "would_pass": True},
             {"id": "put_bwb", "label": "Put BWB", "state": "fail", "why": "FLY verdict No", "row": {"id": "p"}}]
    v = S.final_verdict(base, cards, True)
    assert v["label"] == "GO · F49 put fly" and v["open"] == ["f49"] and v["size"] == "Quarter size"
    v = S.final_verdict(base, [cards[1]], True)
    assert v["state"] == "no_entries" and "FLY verdict No" in v["why"]
    closed = S.final_verdict({"state": "closed", "label": "Market closed · plan only"}, cards, False)
    assert closed["state"] == "closed" and "F49 put fly" in closed["why"]


def test_log_store():
    con, lock = db.open_db(":memory:"), threading.RLock()
    e = L.put(con, lock, {"kind": "manage", "key": "t1", "label": "Exit X", "status": "done"}, IN_WINDOW)
    assert e["status"] == "done" and e["day"] == "2026-12-04"
    with pytest.raises(L.LogError):
        L.put(con, lock, {"kind": "manage", "key": "t1", "label": "Exit X", "status": "skipped"}, IN_WINDOW)  # needs a note
    L.put(con, lock, {"kind": "manage", "key": "t1", "label": "Exit X", "status": "skipped", "note": "CPI first"}, IN_WINDOW)
    rows = L.entries(con, lock, "2026-12-04")
    assert len(rows) == 1 and rows[0]["status"] == "skipped" and rows[0]["note"] == "CPI first"  # last word wins
    with pytest.raises(L.LogError):
        L.put(con, lock, {"kind": "order", "key": "x", "label": "x", "status": "done"}, IN_WINDOW)
    with pytest.raises(L.LogError):
        L.finish(con, lock, IN_WINDOW)  # no session started
    d = L.start(con, lock, {"label": "GO"}, None, IN_WINDOW)
    assert d["book_start"] is None
    d = L.start(con, lock, {"label": "later"}, {"delta_1pct": 5}, IN_WINDOW)
    assert d["verdict"]["label"] == "GO" and d["book_start"]["delta_1pct"] == 5  # first verdict kept, first priced book taken
    assert L.finish(con, lock, IN_WINDOW)["finished"]


def test_window():
    w = S.window(IN_WINDOW)
    assert w["open"] and w["minutes_left"] == 50 and w["start"] == "14:30" and w["close"] == "16:00"
    w = S.window(datetime(2026, 12, 4, 11, 0, tzinfo=clock.ET))
    assert w["open"] and not w["last_hour"] and w["minutes_to_start"] == 210 and w["minutes_left"] == 300  # midday works too
    w = S.window(datetime(2026, 12, 5, 11, 0, tzinfo=clock.ET))  # Saturday
    assert not w["open"] and w["minutes_left"] is None
    assert clock.landing_tab(IN_WINDOW) == "session"


def test_routes_without_data_answer_missing_not_errors():
    state.get()
    for path in ("check", "manage", "wrap"):
        r = client.get(f"/api/session/{path}")
        assert r.status_code == 200, path
    c = client.get("/api/session/check").json()
    assert c["verdict"]["state"] == "no_entries"  # TWS down and nothing loaded: never GO
    assert {x["id"] for x in c["checks"]} >= {"conn", "recon", "big", "size", "ivts", "front", "events", "limits"}
    assert client.get("/api/session/manage").json()["status"] == "missing"
    assert client.get("/api/session/enter").status_code == 200


def test_log_route_needs_token_and_a_note_to_skip():
    body = {"kind": "manage", "key": "k1", "label": "Exit K", "status": "done"}
    assert client.post("/api/session/log", json=body).status_code == 403
    assert client.post("/api/session/log", json=body, headers=H).json()["entry"]["status"] == "done"
    r = client.post("/api/session/log", json={**body, "status": "skipped"}, headers=H)
    assert r.status_code == 400 and "note" in r.json()["detail"]
    w = client.get("/api/session/wrap").json()
    assert any(e["key"] == "k1" for e in w["entries"])


def test_f49_on_watch_is_followed_and_never_a_go():
    """28 Dec 2026 (Bhavik's card): F49 stays on the board and in the log; it opens nothing and stops nothing."""
    from trading_hub import snapshot
    from trading_hub.session import check as C
    rd, ok = {"size": "Full size", "strategies": []}, {"ok": True, "value": 0.85, "rule": "<0.90"}
    assert C.watched({}) == ("f49",) and C.watched({"index": {"watch_f49": False}}) == ()
    fams = C.families(rd, ok, ok, ok, watch=("f49",))
    f49 = next(f for f in fams if f["family"] == "f49")
    assert f49["size"] == C.WATCH and f49["state"] == "watch" and f49["would"] == "Full size"
    plain = C.families(rd, ok, ok, ok)
    checks = [{"id": "size", "state": "ok", "value": "Full size", "label": "Size", "why": ""}]
    assert C.verdict(checks, "Full size", True, fams)["label"] == C.verdict(checks, "Full size", True, plain)["label"]          # the day's verdict is about the others
    card = S.card(next(c for c in S.CARDS if c["id"] == "f49"), [_row(group="f49")], GO, {}, fams)
    assert card["state"] == "watch" and not card.get("would_pass") and "gates pass today" in card["why"]
    assert snapshot._family_warning(f49, "SPX")["level"] == "caution"                       # Stage says so and still sends
    assert snapshot._family_warning({**f49, "would": C.STAND_ASIDE}, "SPX")["level"] == "stand_aside"


def test_paused_calendars_stand_aside():
    """19 Dec 2026 (Bhavik's card): calendars paused -> Stand aside on both indexes, whatever the gates say."""
    from trading_hub.session import check as C
    rd = {"size": "Full size", "strategies": []}
    ok = {"ok": True, "value": 0.85, "rule": "<0.90"}
    fams = {f["family"]: f for f in C.families(rd, ok, ok, ok, paused=("cal",))}
    cal = fams["cal"]
    assert cal["size"] == C.STAND_ASIDE and cal["state"] == C.FAIL and cal["paused"]
    assert "paused" in cal["why"] and cal["by_sym"]["RUT"]["size"] == C.STAND_ASIDE
    assert fams["a14"]["size"] != C.STAND_ASIDE          # others unaffected
    assert C.families(rd, ok, ok, ok)[-1]["size"] != C.STAND_ASIDE   # not paused -> gates decide
