"""Data for the Index research backtests: options-desk's desk.db (CBOE index closes, Yahoo bars) plus
TradingView daily closes for MOVE, IEF and HYG (data/*.json, fetched 4 Dec 2026). Read-only."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from trading_hub.review import backtest as bt

HERE = Path(__file__).parent
DB = os.environ.get("DESK_DB", "/tmp/bt/desk_pc.db")  # a copy of options-desk/data/desk.db from the PC


def _con():
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True)


def series(sym, start=None):
    q = "select date, close from index_daily where symbol=?" + (" and date>=?" if start else "") + " order by date"
    with _con() as c:
        rows = c.execute(q, (sym, start) if start else (sym,)).fetchall()
    return pd.Series({d: v for d, v in rows}, dtype=float)


def bars(sym):
    with _con() as c:
        return {d: v for d, v in c.execute("select date, c from bars_daily where symbol=? order by date", (sym,))}


def tv(name):
    """MOVE / IEF / HYG daily closes from TradingView (split-adjusted, not dividend-adjusted)."""
    return pd.Series(dict(json.load(open(HERE / "data" / f"{name}.json"))), dtype=float)


def load():
    D = bt.load(series, bars)
    days = D["days"]
    ext = {}
    for n in ("MOVE", "IEF", "HYG"):
        s = tv(n)
        # value known at the previous session's close (one-day lag: no same-close timing questions)
        s = s.reindex(sorted(set(s.index) | set(days))).ffill().shift(1)
        ext[n] = s
    hyg_adj = pd.Series(bars("HYG|adj"), dtype=float)  # dividend-adjusted HYG from Yahoo (desk.db)
    ext["HYGadj"] = hyg_adj.reindex(sorted(set(hyg_adj.index) | set(days))).ffill().shift(1)
    for k, s in ext.items():
        D["x_" + k] = s.reindex(days).to_numpy(dtype=float)
    return D
