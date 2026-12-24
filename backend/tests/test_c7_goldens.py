"""C7 golden parity: the Review ports vs the original OD and PV code on the same synthetic demo inputs
(fixtures/c7_goldens.json, made by fixtures/gen_c7_goldens.py from read-only copies of the old apps)."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import math
from pathlib import Path

import numpy as np
import pytest

from trading_hub.review import a14_scoring, backtest, demo, evidence, journal, learning, one_report, options_journal
from trading_hub.review import positions, pv_journal, scoreboard, trades
from trading_hub.review.store import Db

# the generator holds the shared inputs; imported by path because CI runs from backend/ without a tests package
_spec = importlib.util.spec_from_file_location("gen_c7_goldens", Path(__file__).parent / "fixtures" / "gen_c7_goldens.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)
G = json.loads((Path(__file__).parent / "fixtures" / "c7_goldens.json").read_text(encoding="utf-8"))


def same(a, b, path="", tol=1e-8):
    if isinstance(b, dict):
        assert isinstance(a, dict), f"{path}: {a!r} is not a dict"
        assert set(a) == set(b), f"{path}: keys {sorted(set(a) ^ set(b))} differ"
        for k, v in b.items():
            same(a[k], v, f"{path}.{k}", tol)
        return
    if isinstance(b, list):
        assert isinstance(a, list) and len(a) == len(b), f"{path}: len {len(a) if isinstance(a, list) else a!r} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{path}[{i}]", tol)
        return
    if isinstance(b, float) or isinstance(a, float):
        if a is None or b is None:
            assert a is None and b is None, f"{path}: {a!r} != {b!r}"
            return
        assert math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol), f"{path}: {a} != {b}"
        return
    assert a == b, f"{path}: {a!r} != {b!r}"


@pytest.fixture(scope="module")
def ours(tmp_path_factory):
    tmp = str(tmp_path_factory.mktemp("c7"))
    path = gen.report(tmp)
    db = Db.memory()
    O = {}
    rows, _, kind = one_report.read(path)
    O["one_read"], O["one_kind"] = gen.one_view(rows), kind
    pos = {f"{t['account']}#{t['trade_id']}": positions.replay(t["fills"] or [], one_report.when(t["closed"]) or gen.SYD_NOW) for t in rows}
    O["replay"] = gen.clean(pos)

    hist = gen.index_hist()
    series = demo.series_loader(hist)
    jt = journal.parse(path)[0]
    ctxs = {t["key"]: journal._context(t, series) for t in jt}
    O["context"] = gen.context_view(ctxs)
    bk = journal.book(db, jt, ctxs, dict(journal.DEFAULTS), pos, hub_settings=demo.SETTINGS, nav=demo.nav_lookup, now=gen.NOW)
    O["book"] = gen.book_rows(bk["rows"])
    O["book_extra"] = gen.clean({k: bk.get(k) for k in ("pending", "avg_loss_r", "streak_now", "plan")})
    O["notes"] = gen.clean({t["key"]: journal.suggest_note(t, ctxs[t["key"]], (pos.get(t["key"]) or {}).get("adj", 0), None) for t in jt if t["status"] != "Open"})
    O["realised"] = gen.clean({t["key"]: journal._realised_path(t) for t in jt})

    closes = gen.spx_closes(hist)
    for d, mine, app, risk in gen.market_calls():
        db.write("INSERT OR REPLACE INTO market_calls VALUES (?,?,?,?,?)", (d, mine, app, risk, "x"))
    O["calls"] = gen.clean(scoreboard.calls(db, gen.NOW, closes))
    J = {"book": bk["rows"], "rules_from": {"card": positions.CARD_FROM, "gate": positions.GATE_FROM, "cap": positions.CAP_FROM, "a14": a14_scoring.FROM}}
    O["log"] = gen.clean(scoreboard.log(db, J))

    os_tr = trades.parse_optionstrat_rows(gen.optionstrat_rows())
    O["optionstrat"] = gen.clean(os_tr)
    one_tr = trades.load_one(path)
    one_tr = one_tr[0] if isinstance(one_tr, tuple) else one_tr
    cut = dt.date(2026, 6, 1)
    ev_trades = sorted([t for t in os_tr if t["opened"] and t["opened"] < cut] + [t for t in one_tr if t["opened"] and t["opened"] >= cut], key=lambda t: t["opened"])
    O["evidence"] = gen.clean(evidence.evidence(ev_trades, {"one": "demo", "optionstrat": "demo"}, series))

    D = backtest.load(series, demo.bars_loader(hist))
    O["bt_tables"] = gen.clean(backtest._tables(D))
    O["bt_tables_lag"] = gen.clean(backtest._tables(D, lag=1))
    O["bt_managed"] = gen.clean(backtest.a14_managed(D, "SPX", 45, **gen.managed_args()))
    D["ord"] = np.array([d.toordinal() for d in D["date"]])
    O["bt_shape"] = gen.clean(backtest.shape_score(D, "SPX", 45, (0.0, -0.3, -0.68)))
    O["bt_cond_now"] = gen.clean({u: backtest._cond(D, u, len(D["date"]) - 1) for u in ("SPX", "RUT")})

    fr = gen.pv_frames()
    O["pv_logged"] = pv_journal.log_calls(db, gen.pv_picks(fr), fr, now=gen.NOW)
    O["pv_filled"] = pv_journal.fill_outcomes(db, fr)
    df = pv_journal.load(db)
    O["pv_rows"] = gen.frame_records(df, drop=("logged_at",))
    O["pv_summary"] = gen.clean(pv_journal.summary(df, 20, min_n=1))
    O["pv_grades"] = gen.clean(pv_journal.grades_ready(db, df=df))

    O["oj_recorded"] = [options_journal.record(db, r) for r in gen.card_results()]
    O["oj_filled"] = options_journal.fill_outcomes(db, gen.card_frames())
    oj_df = options_journal.load(db)
    O["oj_rows"] = gen.frame_records(oj_df)
    O["oj_summary"] = gen.clean(options_journal.summary(oj_df, min_n=1))

    lf = demo.learn_frames()
    f1, p1 = lf["DEMO1"]
    O["learn_table"] = {code: gen.frame_records(learning.pattern_table(f1, p1, code)) for code in ("BRK26", "WKUP", "QUIET")}
    O["learn_summary"] = gen.frame_records(learning.summarise([learning.pattern_table(f, p, "BRK26") for f, p in lf.values()], [f for f, _ in lf.values()]))
    O["quiz"] = gen.clean([list(c) for c in learning.pick_quiz_set(lf, n=12, seed=7)])
    return json.loads(json.dumps(O, sort_keys=True, default=str))


def test_goldens_cover_every_port():
    assert set(G) == {"one_read", "one_kind", "replay", "context", "book", "book_extra", "notes", "realised", "calls", "log", "optionstrat",
                      "evidence", "bt_tables", "bt_tables_lag", "bt_managed", "bt_shape", "bt_cond_now", "pv_logged", "pv_filled", "pv_rows",
                      "pv_summary", "pv_grades", "oj_recorded", "oj_filled", "oj_rows", "oj_summary", "learn_table", "learn_summary", "quiz"}
    assert len(G["book"]) >= 40 and G["evidence"]["n"] > 10 and G["log"]["n"] > 0 and len(G["quiz"]) == 12


@pytest.mark.parametrize("key", sorted(G))
def test_matches_old_app(ours, key):
    same(ours[key], G[key], key)
