"""C6 golden parity: our PV port vs the original PV app on the same synthetic demo bars
(fixtures/c6_goldens.json, made by fixtures/gen_c6_goldens.py)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from trading_hub.stocks import options_screen as OS
from trading_hub.stocks import pipeline
from trading_hub.stocks import settings as SET
from trading_hub.stocks.demo import demo_frames
from trading_hub.stocks.paths import EVIDENCE_SEED

# Helpers live in the generator module (imported by path so CI, whose cwd is backend/,
# does not need a `tests` package).
import importlib.util
_spec = importlib.util.spec_from_file_location(
    "gen_c6_goldens", Path(__file__).parent / "fixtures" / "gen_c6_goldens.py"
)
_gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_gen)
CALM, SEED_N, TICKERS = _gen.CALM, _gen.SEED_N, _gen.TICKERS
picks_rows, regime_bits, states_rows = _gen.picks_rows, _gen.regime_bits, _gen.states_rows

G = json.loads((Path(__file__).parent / "fixtures" / "c6_goldens.json").read_text(encoding="utf-8"))


def same(a, b, path="", tol=1e-8):
    if isinstance(b, dict):
        assert isinstance(a, dict), path
        for k, v in b.items():
            assert k in a, f"{path}.{k} missing"
            same(a[k], v, f"{path}.{k}", tol)
        return
    if isinstance(b, list):
        assert isinstance(a, list) and len(a) == len(b), f"{path}: len {len(a) if isinstance(a, list) else a} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{path}[{i}]", tol)
        return
    if isinstance(b, float) or isinstance(a, float):
        if b is None or a is None:
            assert a is None and b is None, f"{path}: {a!r} != {b!r}"
            return
        assert math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol), f"{path}: {a} != {b}"
        return
    assert a == b, f"{path}: {a!r} != {b!r}"


@pytest.fixture
def bundle():
    S = SET.load({})
    frames = demo_frames(TICKERS, seed=SEED_N, calm=CALM)
    b = pipeline.run(
        S, "free", [], False, [t for t in TICKERS if t != "^VIX"], {}, False, None,
        frames_override=frames, demo=True, journal=None, evidence_path=EVIDENCE_SEED, r2000=False,
    )
    return S, b


def test_scan_picks_match_old_pv(bundle):
    _S, b = bundle
    same(picks_rows(b["picks"]), G["picks"], "picks")


def test_regime_matches_old_pv(bundle):
    _S, b = bundle
    same(regime_bits(b.get("regime") or {}), G["regime"], "regime")


def test_chart_states_match_old_pv(bundle):
    S, b = bundle
    same(states_rows(OS.screen(b, S)), G["states"], "states")


def test_last_bar_and_universe_size(bundle):
    _S, b = bundle
    assert str(b["last_bar"].date()) == G["last_bar"]
    assert len(b["meta"]) == G["n_tickers"]
