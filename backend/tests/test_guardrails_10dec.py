"""10 Dec (Grok's spec on PR 87): per-family VIX/VIX3M gates, graded size, per-family session sizes, 'what flips it'."""
from trading_hub.index import board as B
from trading_hub.session import check as C


def test_ts_gate_by_family():
    a = B.ts_gate_for("a14", 0.939, "close", 22.08)
    f = B.ts_gate_for("f49", 0.939, "close", 22.08)
    assert a["ok"] is False and a["flips"] == "VIX ≤ ~19.9 (VIX3M 22.08)"
    assert f["ok"] is True and f["warn"] and f["step"] == 1
    assert B.ts_gate_for("put_bwb", 1.01, "close", 22.0)["ok"] is False
    assert B.ts_gate_for("put_cal", 0.91, "close", 22.0)["ok"] is False
    assert B.ts_gate_for("fly", 0.85, "close", 22.0) == {**B.ts_gate_for("fly", 0.85, "close", 22.0), "ok": True, "warn": False, "flips": None}
    m = B.ts_gate_for("f49", None, "close")
    assert m["ok"] is None and m["value"] is None      # missing stays missing


def test_ratio_never_mixes_live_and_close():
    """vol_now: VIX live without VIX3M live = both closes from one date; the newest date BOTH have (11 Dec)."""
    import pandas as pd

    class St:
        def dseries(self, sym):
            return {"VIX": pd.Series([19.0, 20.0, 30.0], index=pd.to_datetime(["2026-12-07", "2026-12-08", "2026-12-09"])),
                    "VIX3M": pd.Series([20.0, 21.0], index=pd.to_datetime(["2026-12-07", "2026-12-08"]))}.get(sym, pd.Series(dtype=float))
    r, src, a, b = B.vol_ratio(St(), {"vol": {"VIX": 25.0}}, "VIX", "VIX3M")   # VIX live, VIX3M not: use both closes
    assert src == "close" and (a, b) == (20.0, 21.0)                            # 8 Dec for both, never VIX 9 Dec / VIX3M 8 Dec
    from trading_hub.core import clock
    r, src, a, b = B.vol_ratio(St(), {"ts": clock.now_et().isoformat(), "vol": {"VIX": 25.0, "VIX3M": 26.0}}, "VIX", "VIX3M")
    assert src == "live" and round(r, 4) == round(25 / 26, 4)


def _rd(size, sitout=False):
    return {"size": size, "why": "SPX below its 200-day average: a 5% drop followed 32% of the time", "sitout": sitout,
            "flips": "SPX ≥ ~7,373 (its 200-day average)",
            "strategies": [{"name": "A14 SPX", "size": size}, {"name": "Calendar SPX", "size": size}]}


def test_9_dec_readings_leave_f49_bwb_fly_open_at_quarter():
    a14 = B.ts_gate_for("a14", 0.939, "close", 22.08)
    soft = B.ts_gate_for("f49", 0.939, "close", 22.08)
    front = {"ok": True, "value": 0.9, "rule": "under 0.96"}
    fams = {f["family"]: f for f in C.families(_rd("Quarter size"), a14, soft, front)}
    assert fams["a14"]["state"] == C.FAIL and fams["cal"]["state"] == C.FAIL
    assert all(fams[k]["size"] == "Quarter size" and fams[k]["state"] == C.WARN for k in ("f49", "put_bwb", "fly"))
    v = C.verdict([], "Quarter size", True, list(fams.values()))
    assert v["state"] == "go" and v["tone"] == "a" and "A14" not in v["label"]


def test_global_stand_aside_blocks_only_a14_and_f49():
    g = B.ts_gate_for("a14", 0.85, "close", 22.0)
    soft = B.ts_gate_for("f49", 0.85, "close", 22.0)
    fams = {f["family"]: f for f in C.families(_rd("Stand aside"), g, soft, {"ok": True, "value": 0.9, "rule": ""})}
    assert fams["a14"]["size"] == fams["f49"]["size"] == "Stand aside"
    assert fams["put_bwb"]["size"] == "Quarter size" and fams["put_bwb"]["state"] == C.WARN
    assert fams["a14"]["flips"].startswith("SPX ≥")
    rc = C.readiness(_rd("Stand aside"))
    assert rc["state"] == C.FAIL and rc["blocks"] is False


def test_hard_sitout_and_backwardation_stop_everything():
    g = B.ts_gate_for("a14", 0.85, "close", 22.0)
    soft = B.ts_gate_for("f49", 0.85, "close", 22.0)
    fams = C.families(_rd("Stand aside", sitout=True), g, soft, {"ok": True, "value": 0.9, "rule": ""})
    assert all(f["state"] == C.FAIL for f in fams)
    assert C.readiness(_rd("Stand aside", sitout=True))["blocks"] is True
    hard = B.ts_gate_for("f49", 1.02, "close", 22.0)
    assert C.ts_check(B.ts_gate_for("a14", 1.02, "close", 22.0), hard)["blocks"] is True
    v = C.verdict([], "Half size", True, C.families(_rd("Half size"), B.ts_gate_for("a14", 1.02, "close", 22.0), hard,
                                                    {"ok": True, "value": 0.9, "rule": ""}))
    assert v["state"] == "no_entries"


def test_missing_gate_is_never_a_pass():
    fams = C.families(_rd("Full size"), None, None, None)
    assert all(f["state"] == C.MISSING for f in fams)
    v = C.verdict([], "Full size", True, fams)
    assert v["state"] == "no_entries"


def test_calendar_own_step_down_survives_a_global_stand_aside():
    """Gemini on PR 88: a calendar stepped down by its own rules must not be upgraded to quarter by a global Stand aside."""
    g = B.ts_gate_for("a14", 0.85, "close", 22.0)
    soft = B.ts_gate_for("f49", 0.85, "close", 22.0)
    front = {"ok": True, "value": 0.9, "rule": ""}
    rd = _rd("Stand aside")
    rd["strategies"][1]["steps"] = 1            # e.g. a release within 3 days
    assert {f["family"]: f for f in C.families(rd, g, soft, front)}["cal"]["size"] == "Stand aside"
    rd["strategies"][1]["steps"] = 0
    assert {f["family"]: f for f in C.families(rd, g, soft, front)}["cal"]["size"] == "Quarter size"
    rd["strategies"][1]["steps"] = None         # its own term-structure rule says stand aside
    assert {f["family"]: f for f in C.families(rd, g, soft, front)}["cal"]["size"] == "Stand aside"


def test_flips_for_vix_buckets():
    from trading_hub.market import vix_readiness as vr
    assert vr.flips_for({"name": "VIX level 20–25"}, {}, []) == "VIX under 20"
    assert vr.flips_for({"name": "VIX level 40–+"}, {}, []) == "VIX under 40"
    assert vr.flips_for({"name": "VIX level 25+"}, {}, []) == "VIX under 25"

