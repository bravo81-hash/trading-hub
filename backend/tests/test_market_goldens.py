"""C4 golden parity: our ports vs the old apps' own code on the same synthetic history
(fixtures/c4_goldens.json, made by fixtures/gen_c4_goldens.py). Only BUG-4 / BUG-5 may differ."""
import json
import math
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import market_fixture as mf
from trading_hub.core import db
from trading_hub.market import econ, regime, season, surface
from trading_hub.market import vix_readiness as vr
from trading_hub.market.store import Store
from trading_hub.sources import calendars as cal

G = json.loads((Path(__file__).parent / "fixtures" / "c4_goldens.json").read_text())


def clean(o):
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else o
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if hasattr(o, "item"):
        return clean(o.item())
    return o


def same(a, b, path="", tol=1e-6):
    if isinstance(b, dict):
        assert isinstance(a, dict), path
        for k in b:
            assert k in a, f"{path}.{k} missing"
            same(a[k], b[k], f"{path}.{k}", tol)
    elif isinstance(b, list):
        assert isinstance(a, list) and len(a) == len(b), f"{path}: len {len(a) if isinstance(a, list) else a} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{path}[{i}]", tol)
    elif isinstance(b, float) and a is not None:
        assert a == pytest.approx(b, rel=tol, abs=tol), path
    else:
        assert a == b, f"{path}: {a!r} != {b!r}"


@pytest.fixture(scope="module")
def store():
    con = db.open_db(":memory:")
    s = Store(con)
    mf.load_store(s)
    return s


def test_vixcond_matches_od(store):
    v = clean(vr.vixcond_now(store, now=pd.Timestamp("2026-11-30 12:00", tz="America/New_York").to_pydatetime()))
    v.pop("timing")
    v.pop("label")
    same(v, G["vixcond"], "vixcond")


def test_warnings_match_od(store):
    same(clean(vr.warnings_now(store)), G["warnings"], "warnings")


def test_season_matches_od(store):
    same(clean(season.compute(store, "SPX", 20, "all", "2026-11-27")), G["season_spx"], "season_spx")
    same(clean(season.compute(store, "VIX", 10, "same", "2026-11-27")), G["season_vix"], "season_vix")


def test_term_structure_matches_od(store):
    same(clean(surface.term_structure(store)), G["term"], "term")


def test_recorder_fit_matches_od():
    rows = mf.chain()
    surface.fit_rows(rows, 6000.0)
    same([{k: r[k] for k in ("expiry", "strike", "right", "iv", "delta", "fwd")} for r in rows], G["fit"], "fit", 1e-5)
    summ = surface.summarize(rows, 6000.0)
    same(clean(summ), G["summary"], "summary", 1e-5)
    same(clean(surface.tenorize(summ)), G["tenor"], "tenor", 1e-5)


def test_skew_matches_od(store):
    ten = G["tenor"]
    for i, (d, _c) in enumerate(mf.generate()["index"]["VIX"][-40:]):
        f = 1 + 0.002 * i
        store.write("INSERT OR REPLACE INTO tenor_daily VALUES (?,?,?,?,?,?,?)",
                    [("SPX", d, int(k), x["atm_iv"] * f, x["p25_iv"] * f, x["p10_iv"] * f, x["c25_iv"] * f) for k, x in ten.items()], many=True)
    s = clean(surface.skew_iv(store, "SPX", 30))
    same({k: s[k] for k in ("current", "proxies", "recorded_days")}, G["skew"], "skew", 1e-5)


def test_pv_regime_matches(store):
    data = mf.generate()
    frames = {sym: pd.DataFrame([r[1:] for r in rows], index=pd.to_datetime([r[0] for r in rows]),
                                columns=["Open", "High", "Low", "Close", "Volume"]) for sym, rows in data["bars"].items()}
    frames["^VIX"] = pd.DataFrame({"Close": [c for _, c in data["index"]["VIX"]]}, index=pd.to_datetime([d for d, _ in data["index"]["VIX"]]))
    r = clean(regime.regime_summary(frames, {"regime": regime.PV_REGIME, "universe": {"etf": regime.PV_ETFS}}, []))
    assert r.pop("tone") in ("green", "amber", "red")  # PV's hex colour -> theme tone
    assert r.pop("validated") is False
    r["breadth"] = None
    same(r, G["pv_regime"], "pv_regime")


def test_fly_regime_matches():
    data = mf.generate()
    bars = data["bars"]["^GSPC"]
    spx = pd.DataFrame([r[1:] for r in bars], index=pd.to_datetime([r[0] for r in bars]), columns=["Open", "High", "Low", "Close", "Volume"])

    def ser(n):
        return pd.Series([c for _, c in data["index"][n]], index=pd.to_datetime([d for d, _ in data["index"][n]]))
    reg = regime.analyse_regime(spx, ser("VIX"), ser("VIX9D"), ser("VIX3M"), ser("VIX6M"), regime.FLY_SETTINGS)
    got = {"signals": [s.__dict__ for s in reg.signals], "n_on": reg.n_on, "banners": [list(b) for b in regime.regime_banners(reg)],
           **{k: getattr(reg, k) for k in ("spot", "sma200", "rsi2", "rsi14", "rv10", "rv20", "atr_pct", "vix_vix3m_ratio")}}
    same(clean(got), G["fly_regime"], "fly_regime")
    p = clean(regime.regime_payload(reg))
    assert all(s["validated"] for s in p["signals"]) and p["base_rate_pct"] == 5.19


def test_fly_dedupe():  # from FLY tests/test_regime_dedupe.py
    assert regime.dedupe_signal_ids({"prev_big", "prev_big_and_vix20", "vix_high"}) == {"prev_big_and_vix20", "vix_high"}


def test_calendar_helpers_match_od():
    assert {t: cal.release_kind(t) for t in G["releases_kind"]} == G["releases_kind"]
    assert econ.two_zones("2026-11-03T19:00:00-05:00") == G["two_zones"]


def test_readiness_rules():
    assert vr.ivts_band(1.02)["band"] == "backwardation" and vr.ivts_band(0.84)["band"] == "normal"
    assert vr.a14_steps("backwardation", True) is None and vr.a14_steps("flat", False) == 2
    assert vr.a14_steps("normal", True, front=0.95) == 1 and vr.cal_steps("flat", True) is None
    assert vr.size_for(16) == "Full size" and vr.size_for(31) == "Stand aside"
    assert vr.step_down("Full size", 2) == "Half size"


def test_readiness_runs_with_hooks(store):
    r = clean(vr.readiness_now(store, events=[{"title": "CPI m/m", "date": "2026-12-10T13:30:00Z"}],
                               events_feed={"state": "ok", "note": ""}))
    cal_spx = next(s for s in r["strategies"] if s["name"] == "Calendar SPX")
    assert any("High-impact release" in n for n in cal_spx["notes"])
    assert r["size"] in vr.STEPS and r["date"] == "2026-11-27"


def test_timing_notes_by_date():
    assert any(n.startswith("Monday") for n in vr.timing_notes(date(2026, 11, 30)))
    assert any(n.startswith("Friday") for n in vr.timing_notes(date(2026, 12, 4)))
    assert any(n.startswith("Monthly-expiry") for n in vr.timing_notes(date(2026, 12, 15)))
