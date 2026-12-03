"""C7 Codex round 1: live Stocks runs feed the track records, notes keep 2,000 chars, A14 cap from Risk's limit log."""
from __future__ import annotations

from types import SimpleNamespace

from trading_hub.api import stocks as api
from trading_hub.review import journal as JR
from trading_hub.review import service as SV
from trading_hub.review.store import Db
from trading_hub.stocks import service as SS


def test_a_long_note_is_kept_whole():
    db = Db.memory()
    note = "x" * 1500
    JR.save_note(db, "k1", note)
    assert db.query("SELECT note FROM journal_notes WHERE trade_key='k1'")[0]["note"] == note


def test_a14_cap_is_the_limit_in_force_on_the_entry_day():
    db = Db.memory()
    db.con.execute("INSERT INTO risk_limit_changes (made, key, old, new, effective) VALUES (?,?,?,?,?)",
                   ("2026-11-01T00:00:00+00:00", "ids:A14", 4, 2, "2026-11-02"))
    cap_on = SV._cap_on(db, {"risk": {"limits": {"ids:A14": 4}}})
    assert cap_on("ids:A14", "2026-11-01") == 4
    assert cap_on("ids:A14", "2026-11-05") == 2


def test_live_scan_passes_the_pv_recorder_to_the_pipeline(monkeypatch):
    seen = {}

    def fake_run(*a, **k):
        seen.update(k)
        return {"res": SimpleNamespace(frames={"X": 1}, primary="TWS", notes=[])}
    monkeypatch.setattr(SS.pipeline, "run", fake_run)
    rec = object()
    SS.run_scan({}, {}, {"mode": "free"}, journal=rec)
    assert seen["journal"] is rec


def test_pv_recorder_writes_through_the_review_store(monkeypatch):
    calls = []
    monkeypatch.setattr(api.PJ, "record", lambda db, picks, frames, an: calls.append((db, picks)) or {"new": 1})
    st = SimpleNamespace(con=Db.memory().con, lock=None, extras={})
    st.lock = __import__("threading").RLock()
    assert api._pv_recorder(st)({}, "picks", {}, {}) == {"new": 1}
    assert calls and calls[0][1] == "picks"


def test_structurer_cards_are_logged_for_live_runs_only(monkeypatch):
    import threading
    st = SimpleNamespace(con=Db.memory().con, lock=threading.RLock(), extras={})
    monkeypatch.setattr(api.OJ, "record", lambda db, out: 3)
    monkeypatch.setattr(api.OJ, "record_income", lambda db, out: 1)
    monkeypatch.setattr(api.OJ, "fill_outcomes", lambda db, frames: len(frames))
    b = {"res": SimpleNamespace(frames={"A": 1, "B": 2})}
    assert api._record_cards(st, {"demo": True, "rows": []}, b) == {}
    assert api._record_cards(st, {"rows": []}, b) == {"cards": 3, "income": 1, "filled": 2}
    monkeypatch.setattr(api.OJ, "record", lambda db, out: 1 / 0)
    assert "ZeroDivisionError" in api._record_cards(st, {"rows": []}, b)["error"]
