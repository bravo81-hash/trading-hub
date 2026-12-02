"""Regenerates fixtures/c4_goldens.json from the old apps (not run by pytest).

Run from a folder holding read-only copies of the old apps (od/, pv/, fly/ as for gen_p1_goldens.py):
    python <repo>/backend/tests/fixtures/gen_c4_goldens.py
Feeds tests/market_fixture.py's synthetic history into OD's own desk.db (temp folder), PV's and FLY's
regime code, then stores their outputs. Never copy the old apps into this repo.
"""
import datetime as dt
import json
import math
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))            # tests/ (market_fixture)
sys.path.insert(0, str(HERE.parents[1]))        # backend/ (trading_hub, for the chain generator)
os.environ["DESK_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, "od")
sys.path.insert(0, "fly")
sys.path.insert(0, "pv")

import pandas as pd  # noqa: E402
import market_fixture as mf  # noqa: E402
from desk import analytics, db, market, recorder, season, vixcond  # noqa: E402
from desk import warnings as odw  # noqa: E402
import regime as flyr  # noqa: E402  FLY
from scanner import regime as pvr  # noqa: E402  PV
import yaml  # noqa: E402

TODAY = dt.date.today().isoformat()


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


db.init()
market._init()
data = mf.generate()
for sym, rows in data["bars"].items():
    db.write("INSERT OR REPLACE INTO bars_daily VALUES (?,?,?,?,?,?,?)", [(sym, *r) for r in rows], many=True)
    db.write("INSERT OR REPLACE INTO bars_daily VALUES (?,?,?,?,?,?,?)", mf.adj_rows(sym, rows), many=True)
    db.set_meta(f"yfmax:{sym}", TODAY)
    db.set_meta(f"yf:{sym}", dt.datetime.now().isoformat())
for sym, rows in data["index"].items():
    db.write("INSERT OR REPLACE INTO index_daily VALUES (?,?,?)", [(sym, d, c) for d, c in rows], many=True)

out = {}
v = vixcond.now()
v.pop("timing")
out["vixcond"] = v
out["warnings"] = odw.now()
out["season_spx"] = season.compute("SPX", 20, "all", "2026-11-27")
out["season_vix"] = season.compute("VIX", 10, "same", "2026-11-27")
out["term"] = analytics.term_structure()
rows = mf.chain()
recorder.fit_rows(rows, 6000.0)
summ = recorder.summarize(rows, 6000.0)
ten = recorder.tenorize(summ)
out["fit"] = [{k: r[k] for k in ("expiry", "strike", "right", "iv", "delta", "fwd")} for r in rows]
out["summary"] = summ
out["tenor"] = ten
# skew history: 40 recorded days of the same surface, shifted
for i, d in enumerate(data["index"]["VIX"][-40:]):
    for k, x in ten.items():
        f = 1 + 0.002 * i
        db.write("INSERT OR REPLACE INTO tenor_daily VALUES (?,?,?,?,?,?,?)",
                 ("SPX", d[0], k, x["atm_iv"] * f, x["p25_iv"] * f, x["p10_iv"] * f, x["c25_iv"] * f))
out["skew_tenor_rows"] = True
s = analytics.skew_iv("SPX", 30)
out["skew"] = {k: s[k] for k in ("current", "proxies", "recorded_days")}

frames = {}
for sym, rows_ in data["bars"].items():
    frames[sym] = pd.DataFrame([r[1:] for r in rows_], index=pd.to_datetime([r[0] for r in rows_]),
                               columns=["Open", "High", "Low", "Close", "Volume"])
frames["^VIX"] = pd.DataFrame({"Close": [c for _, c in data["index"]["VIX"]]}, index=pd.to_datetime([d for d, _ in data["index"]["VIX"]]))
pv_set = yaml.safe_load(open("pv/settings.yaml"))
r = pvr.regime_summary(frames, {"regime": pv_set["regime"], "universe": {"etf": pv_set["universe"]["etf"]}}, [])
r.pop("colour")
r["breadth"] = None
out["pv_regime"] = r
fly_set = yaml.safe_load(open("fly/settings.yaml"))
ser = lambda n: pd.Series([c for _, c in data["index"][n]], index=pd.to_datetime([d for d, _ in data["index"][n]]))  # noqa: E731
reg = flyr.analyse_regime(frames["^GSPC"], ser("VIX"), ser("VIX9D"), ser("VIX3M"), ser("VIX6M"), fly_set)
out["fly_regime"] = {"signals": [s.__dict__ for s in reg.signals], "n_on": reg.n_on, "banners": flyr.regime_banners(reg),
                     **{k: getattr(reg, k) for k in ("spot", "sma200", "rsi2", "rsi14", "rv10", "rv20", "atr_pct", "vix_vix3m_ratio")}}
out["releases_kind"] = {t: market._release_kind(t) for t in ("Non Farm Payrolls", "Core Inflation Rate YoY", "FOMC Minutes", "GDP Growth Rate QoQ", "Fed Interest Rate Decision", "Retail Sales MoM")}
out["two_zones"] = market.two_zones("2026-11-03T19:00:00-05:00")
(HERE / "c4_goldens.json").write_text(json.dumps(clean(out), default=str))
print("wrote", HERE / "c4_goldens.json")
