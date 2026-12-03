"""Regenerates fixtures/c7_goldens.json from the old apps (not run by pytest; test_c7_goldens.py imports the input
builders below by path).

Run from a folder holding read-only copies of the old apps laid out as od/ (options-desk) and pv_scanner_v2/ (PV):
    cd /path/to/ref-old-apps && DESK_DATA=$(mktemp -d) python /path/to/backend/tests/fixtures/gen_c7_goldens.py
Inputs are the seeded synthetic demo data in trading_hub.review.demo (never real trades). Never copy the old apps here.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from trading_hub.review import demo

OUT = Path(__file__).with_name("c7_goldens.json")
NOW = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.timezone.utc)  # 15:00 ET Wed 2 Dec = 07:00 Thu 3 Dec Melbourne
SYD_NOW = dt.datetime(2026, 12, 3, 7, 0)  # the same moment as ONE writes it (naive Sydney)


# ------------------------------------------------------------------ shared inputs (also used by the parity test)
def report(tmp: str) -> str:
    return demo.detail_report(os.path.join(tmp, "demo-ONEDetailReport.csv"))


def index_hist():
    return demo.index_history(start="2023-01-02", end="2026-12-02", seed=11)


def optionstrat_rows():
    """Sheet rows as openpyxl returns them: two header rows, then name, return, P/L, created, closed, ..., group (col 18)."""
    hdr = [["All expired"] + [None] * 18, ["Name", "Return", "P/L", "Created", "Closed"] + [None] * 13 + ["Group"]]
    rows = []
    for k, (name, grp) in enumerate([("SPX TE May 1 LOT", "TE"), ("SMSF.RUT TZ Apr", "TZ"), ("SPX TRIPLE Mar", ""), ("SPX Flyagonal", "FLY"), ("QQQ other", "")]):
        c = dt.datetime(2026, 3 + k % 3, 2 + 3 * k, 6, 30)
        rows.append([name, (-1) ** k * 0.04 * (k + 1), (-1) ** k * 120.0 * (k + 1), c, c + dt.timedelta(days=9)] + [None] * 13 + [grp])
    rows.append(["blank", None, None, None, None] + [None] * 14)
    return hdr + rows


def pv_frames():
    fr = demo.learn_frames(n_tickers=3, n=400, seed=4)
    out = {f"T{k}": v[0][["Close"]] for k, v in enumerate(fr.values())}
    out["SPY"] = demo.learn_frames(n_tickers=1, n=400, seed=99)["DEMO0"][0][["Close"]]
    return out


def pv_picks(frames):
    d0 = frames["T0"].index[-30]
    return pd.DataFrame([
        {"ticker": "T0", "setup": "BRK26", "side": "LONG", "grade": "A", "exp_edge": 2.3, "oos_edge": 2.0, "edge20": 2.5,
         "size": "small", "close": float(frames["T0"].loc[d0, "Close"]), "date": d0, "source": "Yahoo", "one_line": "x"},
        {"ticker": "T1", "setup": "MA50", "side": "LONG", "grade": "W", "exp_edge": 0.5, "oos_edge": None, "edge20": 0.4,
         "size": "mid", "close": 1.0, "date": d0, "source": "Yahoo", "one_line": "x"},
        {"ticker": "T2", "setup": "QUIET", "side": "BEAR", "grade": "-", "exp_edge": None, "oos_edge": None, "edge20": -1.0,
         "size": "small", "close": float(frames["T2"].loc[d0, "Close"]), "date": d0, "source": "Yahoo", "one_line": "x"},
    ])


def card_result(spot=100.0, legs=None, date="2026-01-05", key="bull_put", net_nat=-1.0, max_loss=4.0):
    legs = legs or [{"qty": -1, "right": "P", "strike": 95.0, "expiry": "2026-01-30", "dte": 25},
                    {"qty": 1, "right": "P", "strike": 90.0, "expiry": "2026-01-30", "dte": 25}]
    st = {"key": key, "name": key, "liquidity": "PASS", "spot": spot, "net_mid": net_nat + 0.1, "net_nat": net_nat,
          "max_loss": max_loss, "max_profit": 1.0, "legs": legs}
    return {"account": "MGN", "rows": [{"cs": {"date": date, "ticker": "XYZ", "state": "Pullback to Support"}, "top": [st], "chain": {"source": "test"}}]}


def card_results():
    diag = [{"qty": 1, "right": "C", "strike": 90.0, "expiry": "2026-03-20", "dte": 74}, {"qty": -1, "right": "C", "strike": 105.0, "expiry": "2026-01-30", "dte": 25}]
    return [card_result(), card_result(date="2026-01-06", key="bear_call", net_nat=-0.8, max_loss=4.2),
            card_result(legs=diag, key="diagonal", net_nat=12.0, max_loss=12.0, date="2026-01-07")]


def card_frames():
    idx = pd.bdate_range("2026-01-02", periods=60)
    c = np.full(60, 100.0)
    c[10:] = 93.0
    return {"XYZ": pd.DataFrame({"Close": c}, index=idx)}


def market_calls():
    return [("2026-11-02", "quiet", "quiet", 15.0), ("2026-11-09", "rough", "normal", 20.0), ("2026-11-23", "normal", None, None), ("2026-11-30", None, "rough", 25.0)]


def spx_closes(hist):
    return sorted((d, float(c)) for d, c in demo.bars_loader(hist)("^GSPC").items())


def managed_args():
    return dict(tp=7, sl=20, decide=-10, recenter=1.5, pace=(21, 0.2))


# ------------------------------------------------------------------ JSON helpers
def clean(x):
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [clean(v) for v in (sorted(x) if isinstance(x, set) else x)]
    if isinstance(x, (pd.Timestamp, dt.datetime, dt.date)):
        return x.isoformat()
    if isinstance(x, np.ndarray):
        return clean(x.tolist())
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return None if not math.isfinite(float(x)) else float(x)
    return x


def frame_records(df, drop=()):
    d = df.drop(columns=[c for c in drop if c in df.columns]).astype(object)
    return clean(d.where(pd.notna(d), None).to_dict("records"))


BOOK_KEYS = ("key", "keys", "strategy", "ticker", "entry", "close", "entry_us", "exit_us", "dte0", "dte_exit", "pnl", "risk0", "peak", "adj",
             "risk_days", "lots0", "lots_peak", "r", "decision", "nav", "plan", "plan_pct", "risk_pct", "creep", "rod", "checks", "followed",
             "heat_n", "streak", "hot", "size_x", "revenge", "after_loss", "extreme", "ticket", "rolls", "roll_of", "open")


def book_rows(rows):
    return clean(sorted([{k: r.get(k) for k in BOOK_KEYS} for r in rows], key=lambda r: str(r["key"])))


def context_view(ctxs):
    return clean({k: {kk: vv for kk, vv in v.items() if kk != "path"} | {"path_n": len(v.get("path") or [])} for k, v in ctxs.items()})


def one_view(trades):
    return clean([{k: t[k] for k in ("account", "status", "underlying", "trade_id", "name", "dte", "dit", "margin", "comms", "pnl", "ret", "legs")} for t in trades])


# ------------------------------------------------------------------ old apps
def main():
    sys.path.insert(0, "od")
    sys.path.insert(0, "pv_scanner_v2")
    from desk import analytics as oan
    from desk import backtest as obt
    from desk import db as odb
    from desk import history as ohist
    from desk import journal as oj
    from desk import one as oone
    from desk import positions as opos
    from desk import process as oproc
    from desk import trades as otr
    from scanner import journal as PJ
    from scanner import learning as PL
    from scanner import options_journal as POJ

    G = {}
    tmp = tempfile.mkdtemp()
    path = report(tmp)
    for m in (odb, oj, oproc, opos):
        getattr(m, "init", lambda: None)()

    # ONE reader and fill replay
    trades, _, kind = oone.read(path)
    G["one_read"], G["one_kind"] = one_view(trades), kind
    pos = {f"{t['account']}#{t['trade_id']}": opos.replay(t["fills"] or [], oone.when(t["closed"]) or SYD_NOW) for t in trades}
    G["replay"] = clean(pos)

    # journal book, context, notes
    hist = index_hist()
    series = demo.series_loader(hist)
    jt = oj.parse(path)[0]
    ctxs = {t["key"]: oj._context(t, series) for t in jt}
    G["context"] = context_view(ctxs)
    oj.positions.load = lambda: (pos, None)
    oj.load_config = lambda: {"risk": {"account_map": {demo.DEMO_GROUP: "MGN"}, "account_labels": {"MGN": "MGN"}}}
    oj.positions.nav_lookup = lambda: demo.nav_lookup
    bk = oj.book(jt, ctxs, dict(oj.DEFAULTS))
    G["book"] = book_rows(bk["rows"])
    G["book_extra"] = clean({k: bk.get(k) for k in ("pending", "avg_loss_r", "streak_now", "plan")})
    G["notes"] = clean({t["key"]: oj.suggest_note(t, ctxs[t["key"]], (pos.get(t["key"]) or {}).get("adj", 0), None) for t in jt if t["status"] != "Open"})
    G["realised"] = clean({t["key"]: oj._realised_path(t) for t in jt})

    # B6: calls scored on the demo SPX closes; the automatic log from the old book
    closes = spx_closes(hist)
    oproc._closes = lambda: closes
    for d, mine, app, risk in market_calls():
        odb.write("INSERT OR REPLACE INTO market_calls VALUES (?,?,?,?,?)", (d, mine, app, risk, "x"))
    G["calls"] = clean(oproc.calls(NOW))
    oj.closed = lambda: {"book": bk["rows"], "rules_from": {"card": opos.CARD_FROM, "gate": opos.GATE_FROM, "cap": opos.CAP_FROM, "a14": oj.a14rules.FROM}}
    G["log"] = clean(oproc.log())

    # I2: OptionStrat (a real .xlsx through the old loader) and evidence
    import openpyxl
    wb = openpyxl.Workbook()
    for r in optionstrat_rows():
        wb.active.append(r)
    xp = os.path.join(tmp, "all-expired-by-symbol-demo.xlsx")
    wb.save(xp)
    os_tr = otr.load_optionstrat(xp)[0]
    G["optionstrat"] = clean(os_tr)
    one_tr = otr.load_one(path)[0]
    cut = dt.date(2026, 6, 1)
    ev_trades = sorted([t for t in os_tr if t["opened"] and t["opened"] < cut] + [t for t in one_tr if t["opened"] and t["opened"] >= cut], key=lambda t: t["opened"])
    ohist.series = series
    oan.series = series
    oan.cboe_curve_frame = lambda start="2011-01-01": ohist.cboe_curve_frame(start)
    otr.journal = lambda: (ev_trades, {"one": "demo", "optionstrat": "demo"})
    oan.journal = otr.journal
    oan._FRAME["key"] = "build"  # its cache key is the refresh stamp, None in an empty db
    ev = oan.evidence()
    G["evidence"] = clean(ev)

    # I3: backtest maths on the same D (the old module reads its db only in load())
    from trading_hub.review import backtest as nbt
    D = nbt.load(series, demo.bars_loader(hist))
    G["bt_tables"] = clean(obt._tables(D))
    G["bt_tables_lag"] = clean(obt._tables(D, lag=1))
    G["bt_managed"] = clean(obt.a14_managed(D, "SPX", 45, **managed_args()))
    D["ord"] = np.array([d.toordinal() for d in D["date"]])
    G["bt_shape"] = clean(obt.shape_score(D, "SPX", 45, (0.0, -0.3, -0.68)))
    G["bt_cond_now"] = clean({u: obt._cond(D, u, len(D["date"]) - 1) for u in ("SPX", "RUT")})

    # G10a: PV call log
    s = {"journal": {"path": os.path.join(tmp, "j.sqlite")}}
    fr = pv_frames()
    G["pv_logged"] = PJ.log_calls(s, pv_picks(fr), fr)
    G["pv_filled"] = PJ.fill_outcomes(s, fr)
    df = PJ.load(s)
    G["pv_rows"] = frame_records(df, drop=("logged_at",))
    G["pv_summary"] = clean(PJ.summary(df, 20, min_n=1))
    G["pv_grades"] = clean(PJ.grades_ready(s, df=df))

    # G10b/d: structurer log
    s2 = {"journal": {"path": os.path.join(tmp, "o.sqlite")}}
    G["oj_recorded"] = [POJ.record(s2, r) for r in card_results()]
    G["oj_filled"] = POJ.fill_outcomes(s2, card_frames())
    oj_df = POJ.load(s2)
    G["oj_rows"] = frame_records(oj_df)
    G["oj_summary"] = clean(POJ.summary(oj_df, min_n=1))

    # M2: Learn and Quiz on the demo frames
    lf = demo.learn_frames()
    f1, p1 = lf["DEMO1"]
    G["learn_table"] = {code: frame_records(PL.pattern_table(f1, p1, code)) for code in ("BRK26", "WKUP", "QUIET")}
    G["learn_summary"] = frame_records(PL.summarise([PL.pattern_table(f, p, "BRK26") for f, p in lf.values()], [f for f, _ in lf.values()]))
    G["quiz"] = clean([list(c) for c in PL.pick_quiz_set(lf, n=12, seed=7)])
    OUT.write_text(json.dumps(G, indent=0, sort_keys=True, default=str))
    print("wrote", OUT, len(G), "groups")


if __name__ == "__main__":
    main()
