"""The saved plans (SQLite trade_plans): what the plan said when the trade went to Stage, his own values and his reason.

A plan is saved with its ticket and joins the open trade once ONE shows it: same account, same ticker, same contracts. His values then
act where the hub already decides: an index trade's go into Book > Exit plans (risk/plans.PlanStore), a stock trade's into its exit
checks (stocks/trade_stand). Aliases only, never an account ID.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime, timedelta

from trading_hub.core import clock
from trading_hub.core.db import migration
from trading_hub.risk import model as M  # noqa: N812
from trading_hub.risk import plans

migration("trade_plans:1", """
CREATE TABLE IF NOT EXISTS trade_plans (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    created      TEXT NOT NULL,         -- ISO, US Eastern
    account      TEXT NOT NULL,         -- alias
    symbol       TEXT NOT NULL,
    strategy     TEXT,
    name         TEXT NOT NULL,
    ticket_id    INTEGER,               -- the Stage ticket it was made with, NULL for a trade already open
    trade_key    TEXT,                  -- risk/plans.trade_key once the trade is known, NULL while it is not
    legs         TEXT NOT NULL,         -- JSON [[expiry, strike, right, qty]]
    plan         TEXT NOT NULL,         -- JSON, the plan as it was
    own          TEXT NOT NULL,         -- JSON {target_usd, stop_usd, time_dte}
    why          TEXT                   -- his reason, in his words
);
CREATE INDEX IF NOT EXISTS trade_plans_key ON trade_plans(trade_key);
CREATE INDEX IF NOT EXISTS trade_plans_ticket ON trade_plans(ticket_id)
""")

FIELDS = ("target_usd", "stop_usd", "time_dte")
WAIT_DAYS = 10          # a plan whose trade never showed up in this many days is left alone


class BadValue(ValueError):
    """A value he typed that can't be a plan; the message says why."""


def clean(own) -> dict:
    """{target_usd, stop_usd, time_dte}: only what he set. A stop is a loss, given as a positive amount."""
    out: dict = {}
    for k, v in (own or {}).items():
        if k not in FIELDS:
            raise BadValue(f"unknown value: {k}")
        if v is None:
            continue
        if not M.ok(v) or v < 0 or (v == 0 and k != "time_dte") or v > 10_000_000:
            raise BadValue({"target_usd": "The target is a profit above $0", "stop_usd": "The stop is a loss above $0", "time_dte": "Days to expiry is 0 or more"}[k])
        out[k] = int(v) if k == "time_dte" else float(v)
    return out


def _key(symbol: str) -> str:
    return str(symbol or "").upper().replace(" ", ".").replace("-", ".")


def contracts(legs: list[dict]) -> dict:
    out: dict = {}
    for x in legs:
        e = str(x["expiry"]).replace("-", "")[:8]
        k = (f"{e[:4]}-{e[4:6]}-{e[6:]}", round(float(x["strike"]), 3), str(x["right"]).upper()[:1])
        out[k] = out.get(k, 0.0) + float(x["qty"])
    return {k: q for k, q in out.items() if q}


def same_trade(a: dict, b: dict) -> bool:
    """The same contracts on the same sides in the same proportions: he may have filled more or fewer lots than the ticket said. An index
    monthly may be listed a day apart (Thursday or Friday), as risk/feed matches them."""
    if len(a) != len(b) or not a:
        return False
    left, ratio = dict(b), None
    for (e, k, r), q in a.items():
        hit = next((x for x in left if x[1] == k and x[2] == r and abs((date.fromisoformat(x[0]) - date.fromisoformat(e)).days) <= 1), None)
        if hit is None or left[hit] * q <= 0:
            return False
        n = left.pop(hit) / q
        if ratio is not None and abs(n - ratio) > 1e-6:
            return False
        ratio = n
    return True


def _day(opened) -> str:
    """The US date a trade was opened: ONE's own times are in his local zone."""
    try:
        return clock.us_date(datetime.fromisoformat(opened)).isoformat()
    except (TypeError, ValueError):
        return ""


class Store:
    def __init__(self, con: sqlite3.Connection, lock: threading.RLock):
        self.con, self.lock = con, lock

    @staticmethod
    def _row(r) -> dict | None:
        return None if r is None else {**dict(r), "legs": json.loads(r["legs"]), "plan": json.loads(r["plan"]), "own": json.loads(r["own"])}

    def add(self, *, account: str, symbol: str, name: str, plan: dict, legs: list[dict], strategy: str | None = None, ticket_id: int | None = None, trade_key: str | None = None,
            own: dict | None = None, why: str | None = None, now: datetime | None = None) -> int:
        with self.lock:
            if ticket_id is not None and (old := self.con.execute("SELECT id FROM trade_plans WHERE ticket_id=?", (ticket_id,)).fetchone()):
                self.con.execute("UPDATE trade_plans SET plan=?, own=?, why=? WHERE id=?", (json.dumps(plan), json.dumps(clean(own)), why, old["id"]))
                self.con.commit()
                return old["id"]
            cur = self.con.execute(
                "INSERT INTO trade_plans (created, account, symbol, strategy, name, ticket_id, trade_key, legs, plan, own, why) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (clock.now_et(now).isoformat(timespec="seconds"), account, _key(symbol), strategy, name[:120], ticket_id, trade_key,
                 json.dumps([[*k, q] for k, q in contracts(legs).items()]), json.dumps(plan), json.dumps(clean(own)), (why or "").strip()[:400] or None))
            self.con.commit()
        return cur.lastrowid

    def of_trade(self, key: str) -> dict | None:
        with self.lock:
            return self._row(self.con.execute("SELECT * FROM trade_plans WHERE trade_key=? ORDER BY id DESC LIMIT 1", (key,)).fetchone())

    def of_ticket(self, tid: int) -> dict | None:
        with self.lock:
            return self._row(self.con.execute("SELECT * FROM trade_plans WHERE ticket_id=?", (tid,)).fetchone())

    def update(self, pid: int, own: dict, why: str | None) -> None:
        with self.lock:
            self.con.execute("UPDATE trade_plans SET own=?, why=? WHERE id=?", (json.dumps(clean(own)), (why or "").strip()[:400] or None, pid))
            self.con.commit()

    def _waiting(self, now: datetime) -> list[dict]:
        since = (clock.now_et(now) - timedelta(days=WAIT_DAYS)).isoformat(timespec="seconds")
        with self.lock:
            return [self._row(r) for r in self.con.execute("SELECT * FROM trade_plans WHERE trade_key IS NULL AND created >= ? ORDER BY id DESC", (since,)).fetchall()]

    def link(self, trades: list[dict], now: datetime) -> list[tuple[dict, dict]]:
        """Join the waiting plans to the open trades they became: [(plan row, trade)] of the new ones. A trade opened before its plan was
        written is another trade on the same contracts."""
        waiting = self._waiting(now)
        if not waiting:
            return []
        with self.lock:
            taken = {r["trade_key"] for r in self.con.execute("SELECT trade_key FROM trade_plans WHERE trade_key IS NOT NULL")}
        out = []
        for t in trades:
            key = plans.trade_key(t)
            if key in taken or not t.get("legs"):
                continue
            legs, opened = contracts(t["legs"]), _day(t.get("opened"))
            for w in waiting:
                if w["trade_key"] is None and w["account"] == t.get("account") and w["symbol"] == _key(t.get("underlying")) and opened >= w["created"][:10] \
                        and same_trade({(e, k, r): q for e, k, r, q in w["legs"]}, legs):
                    with self.lock:
                        self.con.execute("UPDATE trade_plans SET trade_key=? WHERE id=?", (key, w["id"]))
                        self.con.commit()
                    w["trade_key"] = key
                    taken.add(key)
                    out.append((w, t))
                    break
        return out


def is_index(t: dict) -> bool:
    return str(t.get("underlying") or "").upper() in M.AM_ROOTS


def to_card(own: dict, margin: float | None) -> dict:
    """His dollars as the index card's percentages of margin (risk/plans.PlanStore). Without a margin there is no percentage to set."""
    out = {"time_dte": own.get("time_dte")}
    if M.ok(margin) and margin > 0:
        for a, b, sign in (("target_usd", "target_pct", 1), ("stop_usd", "stop_pct", -1)):
            if own.get(a) is not None:
                out[b] = round(min(100 * own[a] / margin, 100) * sign, 2)
    return {k: v for k, v in out.items() if v is not None}


def attach(st, data: dict | None, now: datetime | None = None) -> None:
    """Give every open stock trade its own values (`own_plan`), and put a freshly joined index plan's values into Book > Exit plans, once.
    Called when new inputs are set; never fails them."""
    if not data or not data.get("trades"):
        return
    s, now = Store(st.con, st.lock), clock.now_et(now)
    if not data.get("demo"):
        cards = plans.PlanStore(st.con, st.lock)
        for w, t in s.link([t for t in data["trades"] if not t.get("new")], now):
            if is_index(t) and w["own"] and cards.get(plans.trade_key(t)) is None and (vals := to_card(w["own"], t.get("margin"))):
                cards.save(plans.trade_key(t), vals, now)
    with st.lock:
        own = {r["trade_key"]: json.loads(r["own"]) for r in st.con.execute("SELECT trade_key, own FROM trade_plans WHERE trade_key IS NOT NULL ORDER BY id")}
    for t in data["trades"]:
        t.pop("own_plan", None)
        if not is_index(t) and (mine := own.get(plans.trade_key(t))):
            t["own_plan"] = mine
