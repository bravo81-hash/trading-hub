"""C3 numbers against the old OD code on the same synthetic book (fixtures/c3_book.json).

Goldens come from OD desk/risk.py + a14rules.py (Python, run function by function) and OD
web/risk.js (node), see fixtures/gen_c3_goldens.py. OD was fed the corrected expiry moment, so
the BUG-6 offset fix doesn't show here; it is tested on its own in test_risk_trades.py.
JS priced with an Abramowitz-Stegun normal CDF (error ~1.5e-7), so JS goldens allow cents on values;
finite-difference outputs (delta over a 0.1% bump, the levels found from them) amplify that noise and
get a looser band. The Python goldens are matched to 1e-7.
"""
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from trading_hub.risk import capital, gap, graph, limits, plans
from trading_hub.risk.model import let_go, prep
from trading_hub.core import calendar as nyse

FIX = Path(__file__).parent / "fixtures"
BOOK = json.loads((FIX / "c3_book.json").read_text(encoding="utf-8"))
G = json.loads((FIX / "c3_goldens.json").read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(BOOK["now"])
JS, PY = G["od_js"], G["od_py"]
TRADES = BOOK["trades"]
BY_ID = {t["id"]: t for t in TRADES}


def js_close(a, b, abs_=0.75):
    return b == pytest.approx(a, rel=2e-5, abs=abs_)


def num(x):
    return float("-inf") if x == "-inf" else x


@pytest.mark.parametrize("tid", sorted(BY_ID))
def test_trade_state_matches_od_prep(tid):
    t, g = prep(BY_ID[tid], NOW), JS["trades"][tid]
    assert t["basis"] == g["basis"] and t["marked"] == g["marked"]
    assert js_close(g["model0"], t["model0"]) and js_close(g["pnlNow"], t["pnl_now"])
    assert t["total_pct"] == pytest.approx(g["totalPct"], abs=1e-3)
    assert (t["dit_now"], t["entry_dte"]) == (g["ditNow"], g["entryDte"])
    assert t["per_day"] == pytest.approx(g["perDay"], abs=1e-4)


@pytest.mark.parametrize("tid", sorted(BY_ID))
def test_risk_graph_curves_and_greeks_match_od(tid):
    out, g = graph.trade_graph(BY_ID[tid], NOW, days=7, dv=0.02, rng=0.1), JS["trades"][tid]
    assert out["status"] == "ok" and out["xs"] == pytest.approx(JS["xs"])
    t = prep(BY_ID[tid], NOW)
    for k, at in (("today", NOW), ("dated", min(NOW + timedelta(days=7), t["first_exp"])), ("expiry", t["first_exp"])):
        kept = let_go(t["legs"], t["at0"], at)         # OD carried the marks' distance from the model to expiry; the hub lets it run out (24 Dec 2026)
        assert all(js_close(a, b + kept) for a, b in zip(g["curves"][k], out[k])), k
    for k, jk in (("delta", "delta"), ("theta", "theta"), ("vega", "vega"), ("dollar_delta_1pct", "dollarDelta1pct")):
        assert out["greeks"][k] == pytest.approx(g["greeks"][jk], rel=1e-2, abs=0.1), k
    assert out["greeks"]["gamma"] == pytest.approx(g["greeks"]["gamma"], rel=1e-3, abs=1e-3)


def test_book_vs_move_per_account_matches_od():
    out = graph.book_move(TRADES, NOW, days=7, dv=0.02, rng=0.1)
    for a, g in JS["book"].items():
        own = [prep(t, NOW) for t in TRADES if t["account"] == a]
        for k, days in (("today", 0), ("dated", 7)):
            kept = sum(let_go(t["legs"], t["at0"], min(NOW + timedelta(days=days), t["first_exp"])) for t in own if t["priced"])
            assert all(js_close(x, y + kept, 2.0) for x, y in zip(g[k], out["accounts"][a][k])), (a, k)
    assert out["total"]["today"][40] == pytest.approx(sum(g["today"][40] for g in JS["book"].values()), abs=3)


@pytest.mark.parametrize("h", [1, 5])
def test_book_what_if_grid_matches_od(h):
    out, g = graph.what_if(TRADES, NOW, BOOK["vix"], BOOK["spx"], h, BOOK["margins"]), JS["what_if"][str(h)]
    assert out["sd_pct"] == pytest.approx(100 * g["sd"])
    for row, grow in zip(out["grid"], g["grid"]):
        assert all(js_close(a, b, 2.0) for a, b in zip(grow, row))
    for acc, ga in zip(out["accounts"], g["accounts"]):
        assert acc["account"] == ga["a"] and js_close(ga["worst"], acc["worst"], 2.0)
        assert acc["spx_delta"] == pytest.approx(ga["d"], rel=1e-4, abs=0.01)


@pytest.mark.parametrize("tid", sorted(BY_ID))
def test_pace_and_plan_match_od(tid):
    t, g = prep(BY_ID[tid], NOW), JS["trades"][tid]
    capital.pace_of(t, NOW, BOOK["stats"])
    assert t["speed"] == g["speed"] and t["pace_now"] == pytest.approx(g["paceNow"], rel=1e-4, abs=1e-4)
    assert (t["slow_here"], t["slow_so_far"], bool(t["overstay"])) == (g["slowHere"], g["slowSoFar"], bool(g["overstay"]))
    assert (t["gap_day"] or 0) == pytest.approx(g["gapDay"] or 0, rel=1e-3, abs=1e-2)
    p, gp = plans.plan_of(t, NOW, None, BOOK["stats"]["speed"]), g["plan"]
    assert (p is None) == (gp is None)
    if p is None:
        return
    assert (p["act"], p["label"], p["pri"], p["adj"]["ok"], p["dte"], bool(p.get("partial"))) == \
        (gp["act"], gp["label"], gp["pri"], gp["adj"], gp["dte"], gp["partial"])
    # 5 Dec 2026 (LIFECYCLE.md): RUT A14 target +10, where options-desk kept +7
    want_tp = 10 if (t.get("strategy"), t.get("underlying")) == ("A14", "RUT") and gp["tp"] == 7 else gp["tp"]
    if t.get("strategy") == "F49":        # 28 Dec 2026: his 10% stop, where options-desk had none
        assert (p["tp"], p["decide"], p["stop"], gp["stop"]) == (want_tp, gp["decide"], -10, None) and p["act"] == gp["act"]
        return
    assert (p["tp"], p["decide"], p["stop"]) == (want_tp, gp["decide"], gp["stop"])
    if gp["delta"] is not None:
        assert p["delta"] == pytest.approx(gp["delta"], rel=1e-4, abs=1e-3)
    for mine, theirs, same_level in ((p["close_at"], gp["order"], want_tp == gp["tp"]), (p["stop_close_at"], gp["stopPx"], True)):
        assert (mine is None) == (theirs is None)
        if theirs:
            assert (mine["side"], mine["units"], mine["shape"]) == (theirs["side"], theirs["units"], theirs["shape"])
            if not same_level:  # the target moved, so the target order's price does too
                continue
            assert mine["px"] == pytest.approx(theirs["px"], abs=1e-9) and mine["total"] == pytest.approx(theirs["total"])
    for k in ("decide", "stop", "stopIv"):
        mk = {"stopIv": "stop_iv"}.get(k, k)
        a, b = p["at"][mk], gp["at"][k]
        assert (a is None) == (b is None)
        if b and not b.get("past"):
            for side in ("dn", "up"):
                assert (a[side] is None) == (b.get(side) is None)
                if b.get(side) is not None:
                    assert a[side] == pytest.approx(b[side], abs=0.5)  # index points
        elif b:
            assert a == {"past": True}


def test_capital_use_matches_od():
    out, g = capital.capital_use(TRADES, NOW, BOOK["stats"]), JS["capital"]
    assert out["book_pace"] == pytest.approx(g["bookPace"], rel=1e-4)
    assert out["theta_day"] == pytest.approx(g["thetaAll"], rel=1e-4)
    assert (out["slow_margin"], out["slow_n"]) == (g["slowMg"], g["slowN"])
    assert out["gap_day"] == pytest.approx(g["gap"], rel=1e-3)
    assert [b["bucket"] for b in out["buckets"]] == [b["lab"] for b in g["buckets"]]
    for b, gb in zip(out["buckets"], g["buckets"]):
        assert (b["n"], b["margin"]) == (gb["n"], gb["mg"]) and js_close(gb["pnl"], b["pnl"])
        assert b["avg_days"] == pytest.approx(gb["days"]) and b["per_day_so_far"] == pytest.approx(gb["pd"], abs=1e-4)
        assert b["pace_now"] == pytest.approx(gb["pn"], rel=1e-4)


def _grid_close(a, b):
    return all(x == pytest.approx(y, rel=1e-7, abs=1e-6) for ra, rb in zip(a, b) for x, y in zip(ra, rb))


@pytest.fixture
def od_slide(monkeypatch):
    """OD's rule for legs with no recorded expiry within 10 days; the hub slides them too since 22 Dec 2026
    (tests/test_app_review_dec22.py)."""
    monkeypatch.setattr(gap, "SLIDE_FAR", False)


def test_gap_grid_matches_od_both_modes_with_smile_and_futures(od_slide):
    out, g = gap.gap_grid(TRADES, NOW, BOOK["futures"], smiles=BOOK["smiles"]), PY["gap"]
    assert (out["at"], out["rows"], out["gaps"], out["vols"], out["slid"], out["mode"]) == \
        (datetime.fromisoformat(g["at"]).isoformat(), g["rows"], g["gaps"], g["vols"], g["slid"], g["mode"])
    assert _grid_close(out["total"], g["total"])
    for m in gap.MODES:
        assert _grid_close(out["modes"][m]["total"], g["modes"][m]["total"])
        for a, b in zip(out["modes"][m]["accounts"], g["modes"][m]["accounts"]):
            assert a["label"] == b["label"] and _grid_close(a["cells"], b["cells"])


def test_gap_grid_without_smile_or_futures_matches_od():
    out, g = gap.gap_grid(TRADES, NOW), PY["gap_no_smile_no_futures"]
    assert out["rows"] == g["rows"] and "Futures now" not in out["rows"]
    assert _grid_close(out["total"], g["total"])


def test_overnight_risk_matches_od():
    # OD kept IVs flat: joint=False is OD's figure, and the joint default still carries it as down2_flat / up2_flat
    out, g = gap.overnight_risk(TRADES, BOOK["vix"], NOW, joint=False), PY["overnight"]
    for k in ("gamma_1pct", "sd_pct", "down2", "up2"):
        assert out[k] == pytest.approx(g[k], rel=1e-7, abs=1e-6)
    assert datetime.fromisoformat(out["at"]) == datetime.fromisoformat(g["at"])
    j = gap.overnight_risk(TRADES, BOOK["vix"], NOW)
    assert j["down2_flat"] == pytest.approx(g["down2"], rel=1e-7, abs=1e-6) and j["up2_flat"] == pytest.approx(g["up2"], rel=1e-7, abs=1e-6)


def test_overnight_risk_moves_iv_with_the_index_like_the_gap_grid():
    """Gemini audit (9 Dec): the ±2σ tiles priced the gap with IVs flat while the grid's default cell moves them."""
    j = gap.overnight_risk(TRADES, BOOK["vix"], NOW)
    sd = BOOK["vix"] / 100 / 365 ** 0.5
    assert j["joint"] and j["sd_pct"] == pytest.approx(100 * sd)          # σ stays VIX/√365 (an overnight slice)
    assert j["dv_down_pts"] == pytest.approx(100 * gap.joint_dv(-2 * sd)) and j["dv_down_pts"] > 0 > j["dv_up_pts"]
    book = [t for t in (prep(x, NOW) for x in TRADES) if t["priced"]]
    at = nyse.next_open(NOW)
    want = sum(gap.change(t, -2 * sd * (gap.RUT_BETA if t["underlying"] == "RUT" else 1),
                          gap.joint_dv(-2 * sd * (gap.RUT_BETA if t["underlying"] == "RUT" else 1)), at, NOW) for t in book)
    assert j["down2"] == pytest.approx(want) and j["down2"] != pytest.approx(j["down2_flat"])
    assert gap.overnight_risk(TRADES, None, NOW) is None                   # no VIX: missing, not zero


def test_worst_cases_and_a14_book_match_od():
    T = [prep(t, NOW) for t in TRADES]
    assert {t["id"]: limits.id_worst(t) for t in T} == {k: num(v) for k, v in PY["id_worst"].items()}
    navs = limits.navs_usd(BOOK["margins"])
    assert limits.a14_book(T, navs) == PY["a14_book"]
    assert limits.worst_by(T, navs) == PY["worst_by"]


CFG_KEYS = {"cap_pct": "cap:A14", "cap_f49": "cap:F49", "cap_total": "cap:total", "limit_pct": "stress"}


@pytest.mark.parametrize("name", ["none", "tight", "per_account"])
def test_limits_check_matches_od(name, od_slide, monkeypatch):
    monkeypatch.setattr(limits, "TRUST_STAND_IN_IV", True)   # OD's rule; the hub's is in tests/test_app_review_dec22.py (BUG-23)
    cfg = PY["limit_cfgs"][name]
    vals = {CFG_KEYS[k]: v for k, v in cfg.items() if k in CFG_KEYS}
    grid = gap.gap_grid(TRADES, NOW, BOOK["futures"], smiles=BOOK["smiles"])
    out = limits.evaluate([prep(t, NOW) for t in TRADES], BOOK["margins"], grid, vals, float(cfg.get("move") or 5))
    want = PY["limits"][name]
    assert len(out) == len(want)
    for a, b in zip(out, want):
        for k in ("label", "nav_usd", "a14", "cap", "caps", "over", "alerts"):
            assert a[k] == b[k], (name, k)
        for k in ("move", "pct", "limit", "mode", "strike_pct"):
            assert a["stress"][k] == b["stress"][k], (name, k)
        for k in ("down", "up"):
            assert a["stress"][k] == pytest.approx(b["stress"][k], rel=1e-7)
        assert all(math.isclose(x, y, rel_tol=1e-7) for x, y in zip(a["stress"]["ten"], b["stress"]["ten"]))
