"""Gemini audit (9 Dec): the walk-forward must not see the future.

* each call's excess is vs the stock's normal 20-day return as known on the call's day, not the full-history mean;
* a call only feeds later years' evidence and reliability once its 20-day window has closed."""
from types import SimpleNamespace

import numpy as np
import pandas as pd

from trading_hub.stocks import backtest as B


def _book(late=10.0):
    idx = pd.bdate_range("2000-01-03", "2007-12-31")
    fwd = np.where(idx.year >= 2005, late, 0.0)          # flat for five years, then strong
    fwd[-20:] = np.nan                                   # the last windows haven't closed
    f = pd.DataFrame({"fwd20": fwd, "wk_end": False, "rs": 0.0}, index=idx)
    p = pd.DataFrame({f"SIG_{c}": c == "BRK26" for c in B.LONG_CODES + B.BEAR_CODES + ("WKUP",)}, index=idx)
    return {"AAA": (f, p)}


def _run(monkeypatch, analysed):
    seen = {}
    real_cells = B._cells

    def cells(calls):
        if calls:
            seen.setdefault("max_settle", []).append(max(c["settle"] for c in calls))
        return real_cells(calls)
    monkeypatch.setattr(B, "_events", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(B, "evidence_map", lambda ev: {})
    monkeypatch.setattr(B, "_cells", cells)
    monkeypatch.setattr(B, "evaluate", lambda *a, **k: SimpleNamespace(side="LONG", setup="BRK26", hits=[], grade="B",
                                                                        exp_edge=1.0, size="mid"))
    out = B.walk_forward(analysed, {"AAA": {"size": "mid"}}, {}, return_calls=True)
    return out, out["_calls"], seen


def test_excess_uses_the_normal_known_on_the_day(monkeypatch):
    out, df, _ = _run(monkeypatch, _book())
    early = df[df["date"] < "2005-01-01"]
    assert len(early) and np.allclose(early["excess"], 0.0)   # the full-history mean (~+3.6) would make these negative
    late = df[df["date"] >= "2006-06-01"]
    assert (late["excess"] > 0).all() and (late["excess"] < 10).all()   # the normal catches up as 2005+ windows close


def test_calls_feed_later_years_only_once_settled(monkeypatch):
    out, df, seen = _run(monkeypatch, _book())
    assert (df["settle"] > df["date"]).all()
    # each year's evidence saw only calls whose window closed before 1 Jan of that year
    cuts = [pd.Timestamp(year=y, month=1, day=1) for y in out["years"]]
    assert seen["max_settle"] and all(ms < c for ms, c in zip(seen["max_settle"], [c for c in cuts if c > cuts[0]]))
    dec = df[(df["date"].dt.month == 12) & (df["date"].dt.day >= 20)]
    assert len(dec) and (dec["settle"].dt.year > dec["date"].dt.year).all()   # late-December calls settle next year
