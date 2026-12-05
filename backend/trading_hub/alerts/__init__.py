"""TradingView alert inbox (read-only): alerts TradingView posts by webhook are stored here and shown in the hub.

Nothing in this package can place, stage or change an order: an alert is a note with a ticker and some text.
The webhook is received by a separate, tiny listener (`receiver.py`, 127.0.0.1:8801) so the hub itself stays
localhost-only. See docs/TRADINGVIEW.md for how a webhook reaches it safely.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from trading_hub.core import clock
from trading_hub.core.db import migration

MAX_BODY = 4096          # TradingView messages are short; anything bigger is refused
MAX_KEEP = 2000          # oldest rows are trimmed past this

migration("tv_alerts:1", """
CREATE TABLE IF NOT EXISTS tv_alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    received    TEXT NOT NULL,          -- ISO UTC
    session     TEXT NOT NULL,          -- US session date (ET) it arrived in
    ticker      TEXT,                   -- from the JSON body, if any
    kind        TEXT,                   -- free label from the body (gate, pv, price ...)
    body        TEXT NOT NULL           -- the message as sent (JSON text or plain text), capped at MAX_BODY
);
CREATE INDEX IF NOT EXISTS tv_alerts_received ON tv_alerts(received)
""")


def parse(raw: bytes) -> dict:
    """TradingView sends JSON when the message is valid JSON, else plain text. Returns ticker/kind/body."""
    text = raw.decode("utf-8", errors="replace").strip()
    ticker = kind = None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            obj.pop("secret", None)          # never store the shared secret if someone put it in the body
            ticker = str(obj.get("ticker") or obj.get("symbol") or "")[:32] or None
            kind = str(obj.get("kind") or obj.get("type") or "")[:32] or None
            text = json.dumps(obj, separators=(",", ":"))
    except ValueError:
        pass
    return {"ticker": ticker, "kind": kind, "body": text[:MAX_BODY]}


def store(con: sqlite3.Connection, raw: bytes) -> int:
    a = parse(raw)
    now = datetime.now(timezone.utc)
    cur = con.execute("INSERT INTO tv_alerts (received, session, ticker, kind, body) VALUES (?,?,?,?,?)",
                      (now.isoformat(timespec="seconds"), clock.us_date(now).isoformat(), a["ticker"], a["kind"], a["body"]))
    con.execute("DELETE FROM tv_alerts WHERE id <= (SELECT MAX(id) FROM tv_alerts) - ?", (MAX_KEEP,))
    con.commit()
    return int(cur.lastrowid)


def recent(con: sqlite3.Connection, limit: int = 50) -> list[dict]:
    rows = con.execute("SELECT id, received, session, ticker, kind, body FROM tv_alerts ORDER BY id DESC LIMIT ?",
                       (max(1, min(int(limit), 500)),)).fetchall()
    return [dict(r) for r in rows]
