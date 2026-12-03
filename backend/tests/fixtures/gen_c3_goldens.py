"""Regenerate c3_goldens.json from the old OD code on the synthetic book in c3_book.json.

Not run by pytest. Needs the OD sources outside the repo (default /workspace/ref-old-apps/od, or
$OD_SRC), numpy, node, and this package installed (only for the BUG-6-correct expiry moments).

  python backend/tests/fixtures/gen_c3_goldens.py

Python side (desk/risk.py, a14rules.py, positions.py, limitcfg.py) is executed function by function
from the OD source; JS side (web/risk.js prep/value/greeks/curves/closeAt/levelAt/paceOf/planOf and
the whatIf / capitalView formulas) runs in node. OD is fed the corrected expiry moment
(core.calendar.expiry_datetime) so the goldens compare pricing logic, not OD's -04:00 offset (BUG-6).
"""
import ast
import datetime as dt
import json
import math
import os
import subprocess
import sys
import types
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OD = Path(os.environ.get("OD_SRC", "/workspace/ref-old-apps/od"))
sys.path.insert(0, str(HERE.parents[1]))
from trading_hub.risk.model import normalise  # noqa: E402

ET = dt.timezone(dt.timedelta(hours=-4))
BOOK = json.loads((HERE / "c3_book.json").read_text())
NOW = dt.datetime.fromisoformat(BOOK["now"])


def _targets(n):
    for t in n.targets:
        yield from (getattr(e, "id", None) for e in (t.elts if isinstance(t, ast.Tuple) else [t]))


def extract(path, names, ns):
    tree = ast.parse((OD / path).read_text())
    for n in tree.body:
        if (isinstance(n, ast.FunctionDef) and n.name in names) or (isinstance(n, ast.Assign) and any(x in names for x in _targets(n))):
            exec(compile(ast.Module([n], []), str(path), "exec"), ns)
    return ns


# ---- OD python, function by function
vm = extract("desk/volmath.py", {"_ncdf", "bs_price", "R"}, {"math": math})
pos = extract("desk/positions.py", {"worst", "uncapped", "CARDS"}, {})
lim = types.ModuleType("desk.limitcfg")
extract("desk/limitcfg.py", {"value"}, lim.__dict__)
lim.current = lambda now=None: {"values": {}}
a14 = types.ModuleType("desk.a14rules")
a14.__dict__.update({"dt": dt, "json": json, "np": np, "ET": ET, "__package__": "desk"})
extract("desk/a14rules.py", {"FROM", "STOP_NAV", "CAP", "id_cap", "id_worst", "_entered_us", "book", "worst_by", "_over_txt"}, a14.__dict__)
posmod = types.ModuleType("desk.positions")
posmod.__dict__.update(pos)
desk = types.ModuleType("desk")
desk.__path__ = []
desk.a14rules, desk.limitcfg, desk.positions = a14, lim, posmod
sys.modules.update({"desk": desk, "desk.a14rules": a14, "desk.limitcfg": lim, "desk.positions": posmod})


def next_open(now=None):
    d = now.astimezone(ET).date()
    while True:
        t = dt.datetime.combine(d, dt.time(9, 30), tzinfo=ET)
        if t > now and d.weekday() < 5:
            return t
        d += dt.timedelta(days=1)


rk = {"dt": dt, "np": np, "bs_price": vm["bs_price"], "next_open": next_open, "__package__": "desk"}
extract("desk/risk.py", {"GAPS", "VOL_SHIFTS", "COLS", "JOINT", "MODES", "MODE", "RUT_BETA", "_legs", "_value", "_change",
                         "joint_dv", "_slid", "gap_grid", "limits", "overnight_risk"}, rk)


def od_trade(t):
    n = normalise(t)
    return {"id": t["id"], "name": t["name"], "group": t["account"], "ib_account": "X-" + t["account"], "underlying": t["underlying"],
            "strategy": t["strategy"], "spot": t["spot"], "one_pnl": t["one_pnl"], "opened_iso": t["opened"],
            "legs": [{"qty": float(lg["qty"]), "strike": float(lg["strike"]), "right": lg["right"], "open_price": lg["open_price"],
                      "mark": lg.get("mark"), "expiry_iso": lg["exp_at"].isoformat()} for lg in n["legs"]]}


trades = [od_trade(t) for t in BOOK["trades"]]
labels = {"X-MGN": "MGN", "X-SMSF": "SMSF"}
smiles = {u: {e: (np.array(v[0], float), np.array(v[1], float)) for e, v in s.items()} for u, s in BOOK["smiles"].items()}
gaps = rk["gap_grid"](trades, labels, BOOK["futures"], now=NOW, smiles=smiles)
margin = {"margin": [{"label": a, **m} for a, m in BOOK["margins"].items()]}
navs = {a: m["nav"] / m["rate"] for a, m in BOOK["margins"].items()}
rows = [{**t, "acct": labels[t["ib_account"]]} for t in trades]
cfgs = {"none": {}, "tight": {"move": 5, "limit_pct": 3, "cap_pct": 5, "cap_f49": 2, "cap_total": 8},
        "per_account": {"move": 3, "limit_pct": {"MGN": 10, "SMSF": 1}}}


def clean(x):
    if isinstance(x, float) and math.isinf(x):
        return "-inf" if x < 0 else "inf"
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, np.generic):
        return x.item()
    return x


out = {"now": BOOK["now"], "od_py": {
    "gap": {k: gaps[k] for k in ("at", "rows", "gaps", "vols", "slid", "mode", "total", "accounts", "modes")},
    "gap_no_smile_no_futures": {k: v for k, v in rk["gap_grid"](trades, labels, None, now=NOW, smiles={}).items() if k in ("rows", "total", "accounts")},
    "overnight": rk["overnight_risk"](trades, BOOK["vix"], now=NOW),
    "id_worst": {t["id"]: a14.id_worst(t) for t in trades},
    "a14_book": a14.book(rows, navs),
    "worst_by": a14.worst_by(rows, navs),
    "limits": {k: rk["limits"](trades, labels, margin, gaps, cfg=c) for k, c in cfgs.items()},
    "limit_cfgs": cfgs}}

# ---- OD JS (node)
js = (HERE / "c3_od_harness.js")
raw = {t["id"]: t for t in BOOK["trades"]}
js_in = {"now": BOOK["now"], "vix": BOOK["vix"], "spx": BOOK["spx"], "stats": BOOK["stats"],
         "trades": [{**t, "margin": raw[t["id"]]["margin"], "entry_spot": raw[t["id"]].get("entry_spot"),
                     "adjustments": raw[t["id"]].get("adjustments"), "index_close": raw[t["id"]].get("index_close"),
                     "full_pnl": None, "last_pnl": None, "new_since_close": False} for t in trades]}
res = subprocess.run(["node", str(js), str(OD / "web/risk.js")], input=json.dumps(js_in), capture_output=True, text=True, check=True)
out["od_js"] = json.loads(res.stdout)
(HERE / "c3_goldens.json").write_text(json.dumps(clean(out), indent=1, sort_keys=True) + "\n")
print("wrote", HERE / "c3_goldens.json")
