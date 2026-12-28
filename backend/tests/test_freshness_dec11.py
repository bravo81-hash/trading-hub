"""11 Dec 2026 (freshness audit, Grok): Ideas judged by their last bar, auto refresh plan, guardrails per symbol and
per account, gate source labels, heads-up time in ET, log repeat folding."""
import logging
from datetime import UTC, datetime

from trading_hub.core.clock import ET
from trading_hub.session import check as C


def test_ideas_built_pre_market_with_yesterdays_bar_are_stale():
    from trading_hub.api import stocks as api
    now = datetime(2026, 12, 10, 18, 0, tzinfo=ET)            # after the 10 Dec close
    f = api.built_freshness("2026-12-10T05:32:00-05:00", now=now, last_bar="2026-12-09")
    assert f["stale"] is True and f["sessions_behind"] == 1 and f["last_bar"] == "2026-12-09"
    assert api.built_freshness("2026-12-10T16:20:00-05:00", now=now, last_bar="2026-12-10")["stale"] is False


def test_limits_one_account_over_does_not_block_the_others():
    lim = {"status": "ok", "accounts": [{"label": "SMSF", "over": True, "alerts": ["10% day move over limit"]},
                                        {"label": "MGN", "over": False, "stress": {"pct": 3.0, "limit": 10}},
                                        {"label": "Borg", "over": False, "stress": {"pct": 2.0, "limit": 10}}]}
    c = C.limits(lim, "All")
    assert c["state"] == C.WARN and not c["blocks"] and c["blocked"] == ["SMSF"] and c["open"] == ["MGN", "Borg"]
    assert C.limits(lim, "SMSF")["blocks"] is True
    every = {"status": "ok", "accounts": [{"label": "SMSF", "over": True}, {"label": "MGN", "over": True}]}
    assert C.limits(every, "All")["blocks"] is True


def test_families_carry_per_symbol_verdicts():
    rd = {"size": "Full size", "sitout": False, "strategies": [
        {"name": "A14 SPX", "size": "Full size"}, {"name": "A14 RUT", "size": "Half size"},
        {"name": "Calendar SPX", "size": "Full size", "steps": 0}, {"name": "Calendar RUT", "size": "Quarter size", "steps": 2}]}
    ok = {"ok": True, "value": 0.85, "rule": "x", "step": 0}
    fams = {f["family"]: f for f in C.families(rd, ok, ok, {"ok": True, "value": 0.9})}
    assert fams["a14"]["by_sym"]["SPX"]["size"] == "Full size" and fams["a14"]["by_sym"]["RUT"]["size"] == "Half size"
    assert fams["cal"]["by_sym"]["RUT"]["size"] == "Quarter size" and "by_sym" not in fams["f49"]


def test_gate_label_uses_the_source_and_heads_time_is_et():
    assert C._gate_asof({"src": "live", "rule": "under 0.96"}) == "with the quotes"
    assert C._gate_asof({"rule": "under 0.96"}) == "last close"
    assert C.et_hhmm("2026-12-10T21:23:00+00:00") == "16:23"


def test_live_vol_needs_a_current_chain_and_readiness_uses_it():
    from trading_hub.index import board as B
    from trading_hub.market import vix_readiness as vr
    now = datetime(2026, 12, 10, 15, 30, tzinfo=ET)
    blob = {"ts": "2026-12-10T15:20:00-05:00", "vol": {"VIX": 25.0, "VIX3M": 26.0, "VIX9D": 24.0}}
    assert B.live_vol(blob, now)["vix3m"] == 26.0
    assert B.live_vol({**blob, "ts": "2026-12-09T15:20:00-05:00"}, now) is None
    V = vr.apply_live({"readings": {"date": "2026-12-09", "vix": 22.0, "ivts": 0.95, "r9": 0.9}}, B.live_vol(blob, now))
    assert round(V["readings"]["ivts"], 4) == round(25 / 26, 4) and V["readings"]["asof"]["vol_live"] is True


def test_auto_plan_runs_a_full_refresh_on_start_then_after_the_close(monkeypatch):
    from trading_hub.system import update as U

    class St:
        settings = {}
        extras = {}
        tws = None
    monkeypatch.setattr(U, "_auto", {"booted": None, "boot_done": False, "tws_full": False, "close_day": None})
    monkeypatch.setattr(U, "full_keys", lambda st, now=None: ["market", "find"])
    monkeypatch.setattr(U, "next_auto", lambda st, now=None: None)
    t0 = datetime(2026, 12, 10, 14, 0, tzinfo=ET).astimezone(UTC)
    assert U.auto_plan(St(), t0) is None                        # waits for TWS first
    t1 = datetime(2026, 12, 10, 14, 2, tzinfo=ET).astimezone(UTC)
    assert U.auto_plan(St(), t1) == ("startup", ["market", "find"])
    assert U.auto_plan(St(), t1) is None
    t2 = datetime(2026, 12, 10, 16, 6, tzinfo=ET).astimezone(UTC)
    assert U.auto_plan(St(), t2) == ("after-close", ["market", "find"])
    assert U.auto_plan(St(), t2) is None


def test_repeat_filter_folds_harmless_repeats():
    from trading_hub.core.logsetup import RepeatFilter
    t = [0.0]
    f = RepeatFilter(600, clock=lambda: t[0])
    rec = lambda i: logging.LogRecord("ib_async.wrapper", logging.WARNING, "", 0, "cancelMktData: No subscription %d", (i,), None)  # noqa: E731
    assert f.filter(rec(1)) and not f.filter(rec(2)) and not f.filter(rec(3))
    t[0] = 700
    r = rec(4)
    assert f.filter(r) and "+2 more" in r.getMessage()


def test_header_asof_behind_flags_a_reading_before_the_last_completed_session(monkeypatch):
    """11 Dec: the header's amber date tags come from /api/market/regime|readiness `asof.behind`."""
    from trading_hub.api import market as M
    from trading_hub.core import clock
    now = datetime(2026, 12, 11, 10, 0, tzinfo=ET)            # Fri 11 Dec, in the session: last finished = Thu 10 Dec
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda n=None: now if n is None else real(n))
    b = M._behind({"banner": "2026-12-09", "big_move": "2026-12-10", "closes": "2026-12-08", "vol_live": True, "vol": None,
                   "bad": "not a date"})
    assert b["banner"] == 1 and b["closes"] == 2          # before the last finished session: flagged behind
    assert b["big_move"] == 0                             # the last finished session itself: current
    assert "vol" not in b and "vol_live" not in b and "bad" not in b


def test_live_vix_moves_the_vix_level_bucket_and_its_size_with_it():
    # review of #90: VIX closed 19.5 (15-20) and trades 24 live: the "VIX level" row, its odds and what lifts it all use
    # the 20-25 bucket, never "VIX level 15-20" next to "VIX 24.00"
    from trading_hub.market import vix_readiness as vr
    stats = {"15-20": {"dd5": 20.0, "n": 100, "since": "2008-01-02"}, "20-25": {"dd5": 31.0, "n": 50, "since": "2008-01-02"}}
    V = {"readings": {"date": "2026-12-09", "vix": 19.5, "ivts": 0.9, "r9": 0.9}, "conditions": [],
         "bucket": vr.vix_bucket(19.5, stats), "bucket_stats": stats, "size": "Full size", "size_why": "", "unknown": []}
    assert V["bucket"]["range"] == "15–20" and V["bucket"]["live"] is False
    V = vr.apply_live(V, {"vix": 24.0, "vix3m": 25.0, "vix9d": 23.0, "ts": "2026-12-10T15:20:00-05:00"})
    assert V["bucket"]["range"] == "20–25" and V["bucket"]["live"] is True and V["bucket"]["stats"]["dd5"] == 31.0
    assert vr.flips_for({"name": f"VIX level {V['bucket']['range']}"}, V["readings"], []) == "VIX under 20"
    # no live read: the close's bucket stays
    W = vr.apply_live({**V, "readings": {"date": "2026-12-09", "vix": 19.5}, "bucket": vr.vix_bucket(19.5, stats)}, None)
    assert W["bucket"]["range"] == "15–20" and W["bucket"]["live"] is False
