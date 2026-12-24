"""BUG-7: trading dates use the US session (clock.us_date), never the computer's local date.

A Melbourne Thursday morning is still Wednesday in US equity hours. OD looked up "NAV now" and FX freshness
with dt.date.today(), which on this machine is a day ahead of the US session.
"""
from __future__ import annotations

import datetime as dt
import pathlib

from trading_hub.review import demo, journal, positions
from trading_hub.review.store import Db

# 15:00 ET Wed 2 Dec 2026 = 07:00 Thu 3 Dec Melbourne
NOW = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.timezone.utc)
MELBOURNE = "2026-12-03"
US = "2026-12-02"
PREV_US = "2026-12-01"


def test_book_asks_nav_for_the_us_session_not_melbourne_today(tmp_path):
    path = demo.detail_report(str(tmp_path / "demo-ONEDetailReport.csv"))
    trades = journal.parse(path)[0]
    pos = positions.load(path, now=dt.datetime(2026, 12, 3, 7, 0))
    asked = []

    def nav(acct, day):
        asked.append((acct, day))
        return 250_000 if acct and day else None

    ctxs = {t["key"]: {} for t in trades}
    bk = journal.book(Db.memory(), trades, ctxs, dict(journal.DEFAULTS), pos,
                      hub_settings=demo.SETTINGS, nav=nav, now=NOW)
    assert bk["nav_day"] == US
    assert bk["nav_now"] == {"MGN": 250000}
    assert any(day == US for _, day in asked), f"nav was never asked for the US session {US}: {asked[-8:]}"
    assert all(day != MELBOURNE for _, day in asked), f"nav was asked for the Melbourne date {MELBOURNE}"


def test_fx_fresh_uses_the_previous_us_session():
    assert positions.fx_fresh(PREV_US, NOW) is True
    assert positions.fx_fresh("2026-11-30", NOW) is False
    # a Melbourne-date freshness test would have required "2026-12-02" as "yesterday"
    assert positions.fx_fresh(US, NOW) is True
    assert positions.fx_fresh(None, NOW) is False


def test_review_never_calls_date_today():
    """Mentions in comments (the BUG-7 history) are fine; a real call in the AST is not."""
    import ast
    root = pathlib.Path(__file__).resolve().parents[1] / "trading_hub" / "review"
    hits = []
    for p in root.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "today":
                hits.append(f"{p.relative_to(root.parent.parent)}:{n.lineno}")
    assert hits == [], f"date.today() called in review/: {hits}"
