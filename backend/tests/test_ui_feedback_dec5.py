"""5 Dec UI feedback: exits per card (no blank decide/stop), calendar alternatives, recorder missed sessions."""
import sqlite3
import threading
from datetime import datetime

from trading_hub.core import db
from trading_hub.core.clock import ET
from trading_hub.index import calendars
from trading_hub.market import surface
from trading_hub.market.store import Store
from trading_hub.risk import plans


def test_f49_exits_name_its_own_rules_not_blanks():
    e = plans.exits_of(plans.CARDS["F49"], {"legs": []})
    assert e["exits"] == ["stop -10%", "close below shorts", "out at 7 DTE"]
    assert "No P&L stop on this card." in plans.exits_of(plans.CARDS["Put BWB"], {"legs": []})["exits_why"] and e["exits_why"][0].startswith("Target +7%")


def test_a14_exits_list_decide_stop_and_time():
    e = plans.exits_of(plans.CARDS["A14"], {"legs": []})
    assert e["exits"][:2] == ["decide -6%", "stop -20%"] and "out at 7 DTE" in e["exits"]
    assert any("SPX VIX/VIX3M 0.95+" in w for w in e["exits_why"])


def test_calendar_alternatives_are_the_next_nearest_pairs():
    pairs = [{"fdte": f, "bdte": b} for f, b in ((15, 22), (14, 21), (16, 23), (3, 40), (30, 60))]
    pick = calendars._nearest_pair(pairs, 15, 22)
    alts = calendars._alts(pairs, 15, 22, pick)
    assert pick == pairs[0] and alts == pairs[1:4] and pick not in alts


def test_missed_sessions_after_the_window_only():
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    s = Store(con, threading.RLock())
    assert surface.missed_sessions(s) == []
    for d in ("2026-12-01", "2026-12-03"):
        for sym in ("SPX", "RUT"):
            s.write("INSERT INTO snaps (symbol, ts, date, spot, n_quotes, note) VALUES (?, ?, ?, 1, 1, 'x')", (sym, d, d))
    s.write("INSERT INTO snaps (symbol, ts, date, spot, n_quotes, note) VALUES ('SPX', 'x', '2026-12-04', 1, 1, 'x')")
    # Wed 2 Dec missed entirely, Fri 4 Dec RUT missing; Fri's window still open at 15:50 ET, closed by Saturday
    assert surface.missed_sessions(s, datetime(2026, 12, 4, 15, 50, tzinfo=ET)) == ["2026-12-02"]
    assert surface.missed_sessions(s, datetime(2026, 12, 5, 10, 0, tzinfo=ET)) == ["2026-12-02", "2026-12-04"]
