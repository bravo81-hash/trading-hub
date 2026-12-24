"""Glue for api/review.py: picks live or demo inputs, builds each Review payload and stamps it with where its data came
from and how fresh it is. Missing inputs read as `missing` with a reason, never as zero or an empty green."""
from __future__ import annotations

import datetime as dt
import math
import os
import threading
import time

import numpy as np
import pandas as pd

from trading_hub.core import clock, freshness
from trading_hub.risk import limits as LM  # also registers risk_limit_changes, read by _cap_on

from . import backtest as BT
from . import demo as DM
from . import evidence as EV
from . import journal as JR
from . import journal_stats as JS
from . import learning as LN
from . import one_report as one
from . import options_journal as OJ
from . import positions as PS
from . import pv_journal as PJ
from . import scoreboard as SB
from . import signals as SG
from . import trades as TR
from .store import Db

freshness.register("one_report", "ONE report", 24 * 60, market_hours_only=False)
freshness.register("review_backtest", "Backtest (model)", 3 * 24 * 60, market_hours_only=False, optional=True)  # manual: Review → Backtest

_bt_lock = threading.Lock()
_bt_state = {"running": False, "error": None}


def jsonable(x):
    """numpy / pandas / dates -> JSON; NaN and inf -> None (missing is missing)."""
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [jsonable(v) for v in x]
    if isinstance(x, pd.DataFrame):
        return jsonable(x.to_dict("records"))
    if isinstance(x, (pd.Timestamp, dt.datetime, dt.date)):
        return x.isoformat()
    if isinstance(x, np.ndarray):
        return jsonable(x.tolist())
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return None if not math.isfinite(float(x)) else float(x)
    if x is pd.NaT:
        return None
    return x


# ------------------------------------------------------------------ inputs (live)
def series_from(db: Db):
    """index_daily (C4) as OD's history.series; empty when the table isn't there yet."""
    has = db.has_table("index_daily")
    flags = db.has_table("index_suspect")

    def series(symbol, start=None):
        if not has:
            return pd.Series(dtype=float)
        # bad prints flagged by market.store.check_closes stay in the table but are left out here too
        from trading_hub.market.store import SERIES_SQL
        sql, args = (SERIES_SQL if flags else "SELECT d.date AS date, d.close AS close FROM index_daily d WHERE d.symbol=?"), [symbol]
        if start:
            sql += " AND d.date>=?"
            args.append(start)
        return pd.Series({r["date"]: r["close"] for r in db.query(sql + " ORDER BY d.date", args)}, dtype=float)
    return series


def bars_from(db: Db):
    has = db.has_table("bars_daily")
    return lambda sym: {r["date"]: r["c"] for r in db.query("SELECT date, c FROM bars_daily WHERE symbol=? AND c IS NOT NULL ORDER BY date", (sym,))} if has else {}


def _file_meta(path):
    if not path:
        return None
    t = dt.datetime.fromtimestamp(os.path.getmtime(path), dt.timezone.utc).astimezone(clock.ET)
    return {"file": os.path.basename(path), "exported": t.isoformat(timespec="minutes"),
            "age_min": round((clock.now_et() - t).total_seconds() / 60, 1)}


def _index_meta(series):
    s = series("VIX")
    return {"table": "index_daily", "last": s.index[-1] if len(s) else None, "state": "ok" if len(s) else "missing"}


def _meta(demo: bool, **src):
    return {"demo": demo, "as_of": clock.now_et().isoformat(timespec="seconds"), "source": src}


# ------------------------------------------------------------------ journal (I1, L5)
JOURNAL_TTL_S = 60
_J_LOCK = threading.Lock()
_J_CACHE: dict = {}


def journal_payload(db: Db, settings: dict, demo: bool = False, fresh=None, now=None) -> dict:
    """The journal, built once and reused for JOURNAL_TTL_S while the ONE reports are unchanged: the Review tab and
    the tab-bar badges both poll it, and concurrent callers wait for the one build instead of each running it."""
    if now is not None:  # tests and replays: always fresh
        return _journal_payload(db, settings, demo, fresh, now)
    paths = (None, None) if demo else (one.report_path(settings), one.detail_path(settings))
    key = (db.con, demo, *(p and (p, os.path.getmtime(p)) for p in paths))
    with _J_LOCK:
        hit = _J_CACHE.get(key)
        if hit and time.monotonic() - hit[0] < JOURNAL_TTL_S:
            return hit[1]
        out = _journal_payload(db, settings, demo, fresh, now)
        _J_CACHE.clear()
        _J_CACHE[key] = (time.monotonic(), out)
        return out


def invalidate_journal() -> None:
    with _J_LOCK:
        _J_CACHE.clear()


def _journal_payload(db: Db, settings: dict, demo: bool = False, fresh=None, now=None) -> dict:
    if demo:
        d, path, series, nav, hs = DM.db(), DM.report_path(), DM.series_loader(), DM.nav_lookup, DM.SETTINGS
        detail = path
    else:
        d, hs = db, settings
        path, detail = one.report_path(settings), one.detail_path(settings)
        series, nav = series_from(db), PS.nav_lookup(db, settings)
        if fresh is not None:
            (fresh.ok("one_report", os.path.basename(path)) if path else fresh.failed("one_report", "no ONE Summary/Detail report found"))
    meta = _meta(demo, one=_file_meta(path), detail=_file_meta(detail), index=_index_meta(series),
                 nav="demo" if demo else ("account_daily" if db.has_table("account_daily") else "missing"))
    if not path:
        return {**meta, "status": "missing", "why": "No ONE report in the export folders (positions.one_export_dirs)."}
    J = JR.build(d, report=path, detail=detail, load=series, hub_settings=hs, nav=nav,
                 size_on=lambda day, name: SB.size_on(d, day, name), cap_on=None if demo else _cap_on(db, settings), now=now)
    J["file"] = os.path.basename(J["file"]) if J.get("file") else None
    return jsonable({**meta, "status": "ok", "journal": J, "views": JS.all_views(J), "due": JR.due(J)})


def _cap_on(db: Db, settings: dict):
    """The limit (e.g. ids:A14) in force on a trade's entry date, from Risk's limit history; None = card default."""
    return LM.Limits(db.con, db.lock, settings).on


def journal_db(db: Db, demo: bool) -> Db:
    return DM.db() if demo else db


# ------------------------------------------------------------------ evidence (I2)
def evidence_payload(db: Db, settings: dict, demo: bool = False) -> dict:
    d, path, series, hs = (DM.db(), DM.report_path(), DM.series_loader(), DM.SETTINGS) if demo else (db, one.report_path(settings), series_from(db), settings)
    trades, files = TR.journal(d, path, hs)
    meta = _meta(demo, one=_file_meta(path), optionstrat=files.get("optionstrat"), index=_index_meta(series))
    out = EV.evidence(trades, {"one": os.path.basename(path) if path else None, "optionstrat": files.get("optionstrat")}, series)
    status = "missing" if out.get("error") else "ok"
    return jsonable({**meta, "status": status, "evidence": out})


def optionstrat_import(db: Db, *, path: str | None = None, rows: list | None = None, now=None) -> dict:
    """I2 one-time import: an OptionStrat 'all expired' .xlsx (path), or its sheet rows (lists, dates as ISO strings)."""
    if path:
        raw = TR.read_optionstrat_xlsx(os.path.expanduser(path))
        label = os.path.basename(path)
    else:
        raw = [[_iso_dt(v) for v in r] for r in rows or []]
        label = "pasted rows"
    trades = TR.parse_optionstrat_rows(raw)
    if not trades:  # an empty or wrong sheet must not wipe history that is already imported
        raise ValueError("no OptionStrat trades found in that file (expected the 'all expired by symbol' sheet); nothing was changed")
    return TR.import_optionstrat(db, trades, label, now)


def _iso_dt(v):
    if isinstance(v, str) and len(v) >= 16 and v[4] == "-" and "T" in v:
        try:
            return dt.datetime.fromisoformat(v)
        except ValueError:
            return v
    return v


# ------------------------------------------------------------------ backtest (I3)
def _bt_inputs(db: Db, demo: bool):
    if demo:
        h = DM.index_history(start="2022-01-03")
        return DM.series_loader(h), DM.bars_loader(h)
    return series_from(db), bars_from(db)


def backtest_compute(db: Db, demo: bool = False) -> dict:
    """Run the replay (seconds) and keep the result: review_meta for live, memory for demo."""
    with _bt_lock:
        _bt_state.update(running=True, error=None)
        try:
            series, bars = _bt_inputs(db, demo)
            D = BT.load(series, bars)
            out = jsonable({**BT.run(D), "now": BT.conditions_now(D), "src": D["days"][-1]})
            (DM._DB.__setitem__("backtest", out) if demo else db.set_meta("backtest", __import__("json").dumps(out)))
            return out
        except Exception as e:  # noqa: BLE001  reported, not hidden
            _bt_state["error"] = f"{type(e).__name__}: {e}"
            raise
        finally:
            _bt_state["running"] = False


def backtest_payload(db: Db, demo: bool = False, fresh=None) -> dict:
    import json
    meta = _meta(demo, model="Black-76 on the CBOE curve, put skew fitted on ONE fills (model, not live)",
                 index=_index_meta(_bt_inputs(db, demo)[0]) if not demo else "demo")
    cur = DM._DB.get("backtest") if demo else (json.loads(db.get_meta("backtest")) if db.get_meta("backtest") else None)
    if cur and cur.get("version") != BT.VERSION:
        cur = None
    if not cur:
        return {**meta, "status": "running" if _bt_state["running"] else "missing", "error": _bt_state["error"],
                "why": "Not run yet: press Run backtest (about ten seconds)."}
    return {**meta, "status": "ok", "backtest": cur}


# ------------------------------------------------------------------ scoreboard (B6)
def scoreboard_payload(db: Db, settings: dict, demo: bool = False, now=None) -> dict:
    if demo:
        d = DM.db()
        J = journal_payload(db, settings, True, now=now).get("journal") or {}
        W, closes = DM.weekly(), list(DM.bars_loader()("^GSPC").items())
    else:
        d = db
        jp = journal_payload(db, settings, False, now=now)
        J = jp.get("journal") or {}
        W, closes = SB.weekly_from_db(db, settings), None
    out = SB.payload(d, J, W, None, None, now, closes)
    if W and not demo:      # his level belongs to his accounts: the demo's have none
        out["fall"] = _falls(db, settings, W, now)
    return jsonable({**_meta(demo, spx="demo" if demo else ("bars_daily" if db.has_table("bars_daily") else "missing"),
                             nav="demo" if demo else ("account_daily" if W else "missing")), "status": "ok", "scoreboard": out})


def _falls(db: Db, settings: dict, W: dict, now=None) -> dict:
    return SB.fall_lines(SB.drawdown(W), LM.Limits(db.con, db.lock, settings).current(now), W.get("asof"), clock.us_date(now))


def fall_payload(db: Db, settings: dict, now=None) -> dict:
    """Each account's fall from peak against the level he set, without the rest of the scoreboard (Today reads this)."""
    W = SB.weekly_from_db(db, settings)
    if not W:
        return {"status": "missing", "why": "no NAV history yet (account_daily)", "accounts": {}}
    return jsonable({"status": "ok", "accounts": _falls(db, settings, W, now)})


# ------------------------------------------------------------------ PV track records (G10a-d)
def track_payload(db: Db, demo: bool = False, horizon: int = 20) -> dict:
    d = DM.db() if demo else db
    calls = PJ.load(d)
    cards = OJ.load(d)
    inc = OJ.load_income(d)
    out = {"calls": PJ.summary(calls, horizon), "grades": PJ.grades_ready(d, df=calls), "entries": calls.head(500),
           "structurer": OJ.summary(cards), "cards": cards.head(500), "income": inc.head(200), "horizon": horizon}
    status = "ok" if len(calls) or len(cards) or len(inc) else "missing"
    return jsonable({**_meta(demo, table="pv_calls / options_cards / income_cards", writer="C6 scan and structurer (live runs only)"),
                     "status": status, **({"why": "Nothing logged yet: live PV scans and structurer runs log here."} if status == "missing" else {}),
                     "track": out})


# ------------------------------------------------------------------ signal and fill log (I6)
def signals_payload(db: Db, demo: bool = False) -> dict:
    out = SG.view(DM.db() if demo else db)
    return jsonable({**_meta(demo, table="signal_log / signal_events"), "status": out["status"], "why": out["why"], "log": out})


# ------------------------------------------------------------------ Learn / Quiz (M2)
def _frames(st, demo):
    an = None if demo else (st.extras.get("stocks") or {}).get("analysed") if st else None
    return (an, "C6 scan") if an else (DM.learn_frames(), "demo frames (C6 engine not available)")


def learn_payload(st, pattern: str, demo: bool = False) -> dict:
    frames, src = _frames(st, demo)
    tables = [LN.pattern_table(f, p, pattern) for f, p in frames.values()]
    bases = [f[["fwd5", "fwd10", "fwd20"]] for f, _ in frames.values()]
    return jsonable({**_meta(demo or src.startswith("demo"), frames=src), "status": "ok", "pattern": pattern,
                     "label": LN.LEARN_PATTERNS.get(pattern), "explainer": LN.EXPLAINERS.get(pattern),
                     "summary": LN.summarise(tables, bases), "instances": sum(len(t) for t in tables), "patterns": LN.LEARN_PATTERNS})


def quiz_payload(st, n: int = 10, seed: int = 7, demo: bool = False) -> dict:
    frames, src = _frames(st, demo)
    picks = LN.pick_quiz_set(frames, n=n, seed=seed)
    return jsonable({**_meta(demo or src.startswith("demo"), frames=src), "status": "ok", "answers": list(LN.QUIZ_ANSWERS),
                     "cases": [{"ticker": t, "date": d, "answer": a, "code": c, "explainer": LN.EXPLAINERS.get(c)} for t, d, a, c in picks]})
