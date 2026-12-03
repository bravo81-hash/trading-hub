"""Build fixtures/c6_goldens.json from the original PV app on synthetic demo bars.

Run from the backend tree with the C6 venv (and the PV tree on disk):

    python tests/fixtures/gen_c6_goldens.py

The numbers must match `trading_hub.stocks` on the same frames (test_c6_goldens.py).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
PV = Path("/workspace/ref-old-apps/pv_scanner_v2")
SEED = ROOT / "backend" / "trading_hub" / "stocks" / "lists" / "evidence_seed.json"
TICKERS = ["NVDA", "AAPL", "MSFT", "AMZN", "INTC", "QQQ", "SPY", "IWM", "^VIX"]
CALM = ("SPY",)
SEED_N = 7
PICK_COLS = (
    "ticker", "side", "setup", "setup_name", "tf", "bars_ago", "grade", "score",
    "one_line", "option_theme", "close", "vol_ratio", "wk_vol_ratio", "wk_ret",
    "pct_from_hi", "pct_from_lo", "rs", "size", "dont_chase", "washout_watch",
    "skip_reason",
)


def clean(o):
    if o is None or isinstance(o, (str, bool, int)):
        return o
    if isinstance(o, float):
        return None if not math.isfinite(o) else round(o, 10)
    if hasattr(o, "item"):
        return clean(o.item())
    if isinstance(o, pd.Timestamp):
        return o.strftime("%Y-%m-%d")
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return str(o)


def picks_rows(df: pd.DataFrame) -> list[dict]:
    if df is None or df.empty:
        return []
    out = []
    for r in df.to_dict("records"):
        out.append({c: clean(r.get(c)) for c in PICK_COLS if c in r})
    out.sort(key=lambda r: r["ticker"])
    return out


def states_rows(states) -> list[dict]:
    rows = []
    for s in states:
        d = s.to_dict() if hasattr(s, "to_dict") else dict(s)
        rows.append(clean({
            "ticker": d.get("ticker"), "state": d.get("state"), "tier": d.get("tier"),
            "score": d.get("score"), "close": d.get("close"), "hv20": d.get("hv20"),
        }))
    rows.sort(key=lambda r: r["ticker"] or "")
    return rows


def regime_bits(reg: dict) -> dict:
    if not reg:
        return {}
    keep = {k: clean(reg[k]) for k in ("label", "lean", "pts") if k in reg}
    if "vix" in reg and isinstance(reg["vix"], dict):
        keep["vix"] = {k: clean(reg["vix"].get(k)) for k in ("level", "chg5", "pct_rank_1y")}
    if "breadth" in reg and isinstance(reg["breadth"], dict):
        keep["breadth"] = {k: clean(v) for k, v in reg["breadth"].items()
                           if not str(k).endswith("_colour") and k != "colour"}
    return keep


def main() -> None:
    if not PV.exists():
        raise SystemExit(f"PV tree not found: {PV}")
    sys.path.insert(0, str(PV))
    # Demo bars come from the hub port (same seed / formula as PV scanner/demo.py).
    sys.path.insert(0, str(ROOT / "backend"))
    from trading_hub.stocks.demo import demo_frames  # noqa: WPS433
    frames = demo_frames(TICKERS, seed=SEED_N, calm=CALM)

    from config import load_settings  # noqa: WPS433
    from scanner import options_screen as OS  # noqa: WPS433
    from scanner import pipeline  # noqa: WPS433

    # PV's settings.yaml was not copied (secrets). Use the cleaned C6 defaults (same rules/grades).
    S = load_settings(ROOT / "backend" / "trading_hub" / "stocks" / "defaults.yaml")
    b = pipeline.run(
        S, "free", [], False, [t for t in TICKERS if t != "^VIX"], {}, False, None,
        frames_override=frames, demo=True, journal=False, evidence_path=SEED, r2000=False,
    )
    gold = {
        "source": "pv_scanner_v2 pipeline.run + options_screen.screen on demo_frames(seed=7, calm=SPY)",
        "tickers": TICKERS,
        "last_bar": str(pd.Timestamp(b["last_bar"]).date()) if b.get("last_bar") is not None else None,
        "n_tickers": len(b.get("meta") or {}),
        "picks": picks_rows(b["picks"]),
        "regime": regime_bits(b.get("regime") or {}),
        "states": states_rows(OS.screen(b, S)),
    }
    dest = Path(__file__).resolve().parent / "c6_goldens.json"
    dest.write_text(json.dumps(gold, indent=2))
    print(f"wrote {dest} ({len(gold['picks'])} picks, {len(gold['states'])} states, regime={gold['regime'].get('label')})")


if __name__ == "__main__":
    main()
