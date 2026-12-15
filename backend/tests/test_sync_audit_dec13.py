"""Sync audit after #100 (13 Dec 2026, Grok): FLY's verdict on families and cards, the Yahoo as-of, jade on the
stocks map, 'chain not fetched', the Quarter floor, the roll guard, readable rejected tickers, the dated event stamp."""
from __future__ import annotations

import sqlite3

from trading_hub.session import check as C
from trading_hub.session import service as SV
from trading_hub.stocks import held_checks as H
from trading_hub.stocks import regime_gate
from trading_hub.stocks import strategy_map as SM

SKIP = {"status": "ok", "decision": "no", "label": "No — skip",
        "reasons": ["Conditions not met: VIX 20.7 vs 10-day realised 20.8", "long text"]}


# ------------------------------------------------------------------ #1 FLY's yes/no on families, cards, map
def test_engine_skip_reads_flys_reason():
    e = SV.engine_of({"put_bwb": SKIP}, "put_bwb")
    assert e["state"] == "skip" and e["decision"] == "no"
    assert e["text"] == "FLY says skip · Conditions not met: VIX 20.7 vs 10-day realised 20.8"


def test_engine_calendars_take_the_better_scan_and_missing_is_missing():
    e = SV.engine_of({"put_cal": SKIP, "call_cal": {"status": "ok", "decision": "marginal", "label": "Marginal",
                                                     "reasons": ["thin"]}}, "cal")
    assert e["state"] == "wait" and e["key"] == "call_cal" and e["by_key"]["put_cal"]["decision"] == "no"
    assert SV.engine_of({}, "fly")["state"] == "missing"
    assert SV.engine_of({"fly": {"status": "missing", "why": "no VIX3M"}}, "fly")["state"] == "missing"
    assert SV.engine_of({"fly": SKIP}, "a14") is None


def test_with_engine_keeps_sizes_and_cards_carry_it():
    fams = [{"family": "a14", "size": "Stand aside", "state": "fail"},
            {"family": "put_bwb", "size": "Quarter size", "state": "warn"}]
    out = SV.with_engine(fams, {"put_bwb": SKIP})
    assert "engine" not in out[0] and out[1]["size"] == "Quarter size" and out[1]["engine"]["state"] == "skip"
    assert "engine" not in fams[1]          # the snapshot's own list is not changed
    card = next(c for c in SV.CARDS if c["id"] == "put_bwb")
    got = SV.card(card, [], None, {}, out, chain_ts="2026-12-11T15:30:00-05:00")
    assert got["engine"]["text"].startswith("FLY says skip")


def test_strategy_map_reads_the_snapshot_boards_fly_verdicts(monkeypatch):
    from trading_hub import snapshot
    from trading_hub.index import strategy_map as IM
    from trading_hub.index.fly import engine as FE
    v = {k: dict(SKIP) for k in IM.FLY_KEYS}
    monkeypatch.setattr(snapshot, "for_account", lambda st, account=None, now=None, snap=None: {"board": {"verdicts": v}})

    def boom(*a, **k):
        raise AssertionError("the map must not run its own FLY scan when the snapshot board has one")
    monkeypatch.setattr(FE, "scan", boom)
    got = IM._fly_verdicts(object(), None)
    assert all(got[k]["decision"] == "no" and got[k]["label"] == "No — skip" for k in IM.FLY_KEYS)


def test_family_gate_states():
    from trading_hub.snapshot import family_gate
    ts_fail = {"ok": False, "value": 0.939}
    soft_amber = {"ok": True, "step": 1, "value": 0.939}
    front_ok = {"ok": True, "value": 0.9}
    g = {"ts": ts_fail, "soft": soft_amber, "front": front_ok}
    assert family_gate("a14", g) == "blocked" and family_gate("cal", g) == "blocked"
    assert family_gate("f49", g) == "one_size_down" and family_gate("fly", g) == "one_size_down"
    assert family_gate("a14", {"ts": {"ok": True, "step": 0}, "front": {"ok": False}}) == "blocked"
    assert family_gate("put_bwb", {"soft": {"ok": True, "step": 0}}) == "pass"
    assert family_gate("a14", {}) == "missing"


# ------------------------------------------------------------------ #2 Yahoo as-of from index / VIX closes only
class _Store:
    def __init__(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.execute("CREATE TABLE index_daily (symbol TEXT, date TEXT, close REAL)")
        self.con.execute("CREATE TABLE bars_daily (symbol TEXT, date TEXT, close REAL)")
        for s, d in [("SPX", "2026-12-10"), ("RUT", "2026-12-10"), ("VIX", "2026-12-09"), ("VIX3M", "2026-12-09"),
                     ("VIX9D", "2026-12-09"), ("BREADTH", "2026-12-11")]:
            self.con.execute("INSERT INTO index_daily VALUES (?,?,1)", (s, d))
        self.con.execute("INSERT INTO bars_daily VALUES ('BTC-USD','2026-12-12',1)")

    def query(self, sql, params=()):
        return [dict(r) for r in self.con.execute(sql, params)]


def test_yahoo_as_of_is_the_oldest_core_close_not_bitcoin(monkeypatch):
    from trading_hub.api import market
    from trading_hub.system import sources
    s = _Store()
    monkeypatch.setattr(market, "store", lambda: s)
    assert sources._as_of(object(), "yahoo", {"as_of": "2026-12-12"}) == "2026-12-09"


# ------------------------------------------------------------------ #5 jade on the Stocks map follows the gates
def _jade_cells(g):
    return [c for row in g for cell in row for c in cell if c["key"] == "jade"]


def test_stocks_map_jade_cells_follow_the_regime_gates():
    block = regime_gate.verdict({"ts": {"name": "VIX/VIX3M", "ok": False, "value": 0.939, "rule": "under 0.9"},
                                 "front": {"name": "VIX9D/VIX", "ok": True, "value": 0.9, "rule": "under 0.96"}})
    cells = _jade_cells(SM.grid(gate=block))
    assert cells and all(c["blocked"] and c["regime_gate"]["status"] == "block" for c in cells)
    other = [c for row in SM.grid(gate=block) for cell in row for c in cell if c["key"] != "jade"]
    assert all("regime_gate" not in c for c in other)
    miss = _jade_cells(SM.grid(gate=regime_gate.verdict(None)))
    assert all(c["regime_gate"]["status"] == "missing" and not c["blocked"] for c in miss)
    out = SM.build(None, None, {}, None)          # no snapshot gates -> missing, never a pass
    assert out["regime_gate"]["status"] == "missing"


# ------------------------------------------------------------------ #8 'chain not fetched'
def test_cards_say_chain_not_fetched_without_a_chain():
    a14 = SV.CARDS[0]
    assert SV.card(a14, [], None, {}, [], chain_ts=None)["why"] == SV.NO_CHAIN
    assert SV.card(a14, [], None, {}, [], chain_ts="2026-12-11T15:30:00-05:00")["why"] == "no candidate on the chain"
    fly = next(c for c in SV.CARDS if c["id"] == "fly")
    assert SV.card(fly, [], None, {}, [], chain_ts=None)["why"] == "no candidate on the chain"   # FLY's own scans
    cards = [SV.card(c, [], None, {}, [], chain_ts=None) for c in SV.CARDS]
    v = SV.final_verdict({"state": "go"}, cards, True)
    assert v["state"] == "no_entries" and v["why"] == SV.NO_CHAIN
    # a board that failed to build is not "chain not fetched"
    failed = SV.cards_for({"status": "missing", "why": "boom", "rows": []}, None, [], None)
    assert all(c["why"] != SV.NO_CHAIN for c in failed)
    assert SV.cards_for({"status": "ok", "rows": [], "chain_ts": None}, None, [], None)[0]["why"] == SV.NO_CHAIN


# ------------------------------------------------------------------ #11 the Quarter floor
def test_amber_band_at_quarter_says_floor_not_step_down():
    soft = {"name": "VIX/VIX3M", "ok": True, "step": 1, "value": 0.939, "rule": "amber", "flips": "VIX <= ~19.9"}
    q = C._family("f49", "F49 put fly", "SPX", {}, None, soft, None, C.QUARTER, False, {})
    assert q["size"] == C.QUARTER and "Quarter floor" in q["why"] and "one size down" not in q["why"]
    f = C._family("f49", "F49 put fly", "SPX", {}, None, soft, None, C.FULL, False, {})
    assert f["size"] == "Three-quarter size" and "one size down" in f["why"]


# ------------------------------------------------------------------ #12 roll guard
def test_roll_proposal_survives_a_missing_strike():
    got = H.roll_proposal({"short_strike": None, "short_expiry": "2027-01-15"}, {"expiries": {}}, None)
    assert got["status"] == "missing" and "strike is unknown" in got["text"]
    chain = {"expiries": {"2027-01-15": {"calls": [{"strike": 100.0, "mid": 2.0}]}}}
    prop = {"top": [{"key": "itm_diag", "legs": [{"qty": -1, "mid": 3.0, "strike": None, "expiry": "2027-02-19"}]}]}
    got = H.roll_proposal({"short_strike": 100, "short_expiry": "2027-01-15", "leaps_fill": 30, "fill": 5}, chain, prop)
    assert "sell 2027-02-19 ?C" in got["proposal"]


# ------------------------------------------------------------------ #13 / #16
def test_rejected_text_and_dated_event_stamp():
    from trading_hub.stocks import service as SS
    assert SS.rejected_text({"XYZ1": "not a ticker"}) == ["XYZ1: not a ticker"]
    assert SS.rejected_text([("A$", "bad"), "QQQQQQ"]) == ["A$: bad", "QQQQQQ"]
    assert SS.rejected_text(None) == []
    assert C.et_stamp("2026-12-11T22:27:00+00:00") == "Fri 11 Dec 17:27"
