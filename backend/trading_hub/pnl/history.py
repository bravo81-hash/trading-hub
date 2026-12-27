"""NAV history per account, cash flows, and the weekly / monthly P&L grid.  (B3, B4, B9)

# from: options-desk desk/accounts.py (account_daily, nav_captures, weekly,
# _cash_flows, _on_nav_days, last_close_nav, import_tws_matcher_history).
# Changes: one history instead of two (TM nav_history.json and OD
# account_daily grew in parallel); NYSE holidays from core.calendar instead of
# a hand list; "today" is the US date from core.clock; a monthly grid is
# added next to the weekly one; results use account aliases.

P&L for a period = change in NAV between recorded sessions, less deposits and
transfers. OD found IBKR's own daily P&L, summed over days, overstated this
book's growth roughly threefold (it values each day against official option
closes, often stale for far-OTM SPX/RUT puts), so it is kept only as a check.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

FLEX = "IBKR Flex"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, con: sqlite3.Connection, lock: threading.RLock):
        self.con, self.lock = con, lock

    def q(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, args).fetchall()]

    def w(self, sql: str, args=(), many: bool = False) -> None:
        with self.lock:
            (self.con.executemany if many else self.con.execute)(sql, args)
            self.con.commit()

    def meta(self, key: str) -> dict:
        r = self.q("SELECT value FROM pnl_meta WHERE key=?", (key,))
        return json.loads(r[0]["value"]) if r else {}

    def set_meta(self, key: str, value: dict) -> None:
        self.w("INSERT OR REPLACE INTO pnl_meta VALUES (?,?)", (key, json.dumps(value)))

    # ------------------------------------------------------------ seeding (once)
    def seed_tm(self, path: str | Path) -> int:
        """TWS Matcher nav_history.json. Older entries without a per-account split use the NAV change.

        TM stamps the US calendar date of the capture; a weekend capture still holds
        Friday's session, so it moves to Friday and, being the later reading (after
        IBKR's final marks), replaces Friday's.
        """
        p = Path(path).expanduser()
        if self.meta("seed_tm").get("done") or not p.exists():
            return 0
        rows = sorted(json.loads(p.read_text(encoding="utf-8")), key=lambda r: r["date"])
        byd = {}
        for r in rows:
            d = date.fromisoformat(r["date"])
            if d.weekday() >= 5:
                r = dict(r, date=(d - timedelta(days=d.weekday() - 4)).isoformat())
            byd[r["date"]] = r
        out, prev = [], {}
        for d in sorted(byd):
            r = byd[d]
            accts = r.get("accounts") or {}
            if isinstance(accts, list):  # newer files list IDs and keep per-account NAV elsewhere
                accts = r.get("nav_by_account") or {}
            split = r.get("daily_pnl_by_account") or {}
            for a, nav in accts.items():
                out.append((d, a, nav, split.get(a), (r.get("account_currencies") or {}).get(a) or r.get("currency", "AUD"),
                            "TWS Matcher", _now()))
                prev[a] = nav
        self.w("INSERT OR IGNORE INTO account_daily VALUES (?,?,?,?,?,?,?)", out, many=True)
        self.set_meta("seed_tm", {"done": True, "rows": len(out)})
        return len(out)

    def seed_od(self, path: str | Path) -> int:
        """options-desk desk.db: account_daily, nav_captures and flex_flows. OD wins over TM for a day both hold."""
        p = Path(path).expanduser()
        if self.meta("seed_od").get("done") or not p.exists():
            return 0
        src = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        src.row_factory = sqlite3.Row
        try:
            daily = [(r["date"], r["account"], r["nav"], r["daily_pnl"], r["currency"],
                      FLEX if r["source"] == FLEX else f"options-desk ({r['source']})", _now())
                     for r in src.execute("SELECT * FROM account_daily")]
            caps = [tuple(r) for r in src.execute("SELECT date, account, nav FROM nav_captures")] if _has(src, "nav_captures") else []
            flows = [(r["id"], r["date"], r["account"], r["amount"], r["kind"])
                     for r in src.execute("SELECT * FROM flex_flows")] if _has(src, "flex_flows") else []
        finally:
            src.close()
        self.w("INSERT OR REPLACE INTO account_daily VALUES (?,?,?,?,?,?,?)", daily, many=True)
        self.w("INSERT OR REPLACE INTO nav_captures VALUES (?,?,?)", caps, many=True)
        self.w("INSERT OR REPLACE INTO cash_flows VALUES (?,?,?,?,?)", flows, many=True)
        self.set_meta("seed_od", {"done": True, "rows": len(daily)})
        return len(daily)

    # ------------------------------------------------------------ reads
    def last_close_nav(self, before: str) -> dict:
        """NAV per account at its last recorded session before ``before``, as we captured it.

        Today's NAV is a capture, and a statement's closing marks can sit thousands
        away from one on a single day, so the capture is compared with the capture.
        """
        out = {}
        for r in self.q("""SELECT a.account, COALESCE(c.nav, a.nav) nav, a.date FROM account_daily a
                           LEFT JOIN nav_captures c ON c.date = a.date AND c.account = a.account
                           WHERE a.date = (SELECT MAX(date) FROM account_daily b
                                           WHERE b.account = a.account AND b.date < ? AND b.nav IS NOT NULL)""", (before,)):
            out[r["account"]] = {"nav": r["nav"], "date": r["date"]}
        return out

    def flows(self, config_flows=()) -> dict:
        """Deposits / withdrawals / transfers in base currency. Flex wins wherever a statement covers the date;
        outside it, settings ``pnl.cash_flows`` ([{date, account, amount}]) fill in."""
        lo, hi = self.meta("flex_last").get("from") or "", self.meta("flex_last").get("to") or ""
        out: dict[tuple, float] = {}
        for f in config_flows or ():
            if not (lo and lo <= f["date"] <= hi):
                k = (f["date"], f["account"])
                out[k] = out.get(k, 0.0) + float(f["amount"])
        for r in self.q("SELECT date, account, amount FROM cash_flows"):
            k = (r["date"], r["account"])
            out[k] = out.get(k, 0.0) + r["amount"]
        return out


def _has(con, table) -> bool:
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())


def _on_nav_days(flows: dict, byday: dict) -> dict:
    """A flow on a day with no NAV reading lands on the account's next reading, or it would count as profit."""
    out, days = {}, sorted(byday)
    for (d, a), v in flows.items():
        nxt = next((x for x in days if x >= d and a in byday[x]), None)
        if nxt:
            out[(nxt, a)] = out.get((nxt, a), 0.0) + v
    return out


def grid(store: Store, alias, config_flows=(), weeks: int = 53, today: date | None = None) -> dict:
    """Weekly and monthly P&L per account (NAV change less flows), plus each account's NAV series."""
    today = today or clock.us_date()
    rows = store.q("SELECT * FROM account_daily WHERE nav IS NOT NULL ORDER BY date")
    accts = sorted({r["account"] for r in rows}, key=alias)
    byday: dict[str, dict] = {}
    for r in rows:
        byday.setdefault(r["date"], {})[r["account"]] = r
    flows = _on_nav_days(store.flows(config_flows), byday)
    days = sorted(byday)
    # 27 Dec 2026: the hub's own reading of a day is set against its own reading of the day before, not against the statement's marks for
    # it: on one day those two can sit thousands apart, and that gap showed up as P&L until the statement covered the day too
    caps = {(r["date"], r["account"]): r["nav"] for r in store.q("SELECT date, account, nav FROM nav_captures WHERE nav IS NOT NULL")}

    def bucket(store_: dict, key: str):
        return store_.setdefault(key, {"key": key, "days": [], "acct": {}})

    wk: dict[str, dict] = {}
    mo: dict[str, dict] = {}
    prev: dict[str, tuple] = {}
    for d in days:
        dd = date.fromisoformat(d)
        targets = (bucket(wk, (dd - timedelta(days=dd.weekday())).isoformat()), bucket(mo, d[:7]))
        for b in targets:
            b["days"].append(d)
        for a in accts:
            r = byday[d].get(a)
            if not r:
                continue
            p = prev.get(a)
            two = False
            if p and r["source"] != FLEX and byday[p[0]][a]["source"] == FLEX:
                two = (p[0], a) not in caps      # no reading of the hub's own to set it against: the gap between the two sources is in the figure
                p = (p[0], caps.get((p[0], a), p[1]))
            flow = flows.get((d, a), 0.0)
            pnl = r["nav"] - p[1] - flow if p else None
            gap = bool(p) and nyse.trading_days_between(date.fromisoformat(p[0]), dd) > 1
            for b in targets:
                c = b["acct"].setdefault(alias(a), {"pnl": 0.0, "start_nav": p[1] if p else None, "end_nav": None,
                                                    "daily": [], "ibkr": 0.0, "ibkr_missing": 0, "flows": 0.0})
                if pnl is not None:
                    c["pnl"] += pnl
                if r["ibkr_daily"] is None:
                    c["ibkr_missing"] += 1
                else:
                    c["ibkr"] += r["ibkr_daily"]
                c["flows"] += flow
                c["end_nav"] = r["nav"]
                c["daily"].append({"date": d, "pnl": pnl, "nav": r["nav"], "ibkr": r["ibkr_daily"],
                                   "since": p[0] if gap else None, "flow": flow or None, "source": r["source"], **({"two": True} if two and pnl is not None else {})})
            prev[a] = (d, r["nav"])

    def finish(b):
        for c in b["acct"].values():
            if all(x["pnl"] is None for x in c["daily"]):
                c["pnl"] = None  # only a first capture: nothing earlier to compare with
            if c["ibkr_missing"]:
                c["ibkr"] = None
            base = c["start_nav"] or next((x["nav"] - x["pnl"] for x in c["daily"] if x["pnl"] is not None), None)
            c["pct"] = 100 * c["pnl"] / base if base and c["pnl"] is not None else None
        return b

    first = days[0] if days else None
    weeks_out = []
    for monday in sorted(wk, reverse=True)[:weeks]:
        w = finish(wk[monday])
        mon = date.fromisoformat(monday)
        sessions = [mon + timedelta(days=i) for i in range(5)]
        trading = [d for d in sessions if nyse.is_trading_day(d)]
        got = set(w["days"])
        missing = [d for d in trading if d.isoformat() not in got and d.isoformat() >= (first or "") and d <= today]
        before = [d for d in trading if first and d.isoformat() < first]
        notes = []
        if mon + timedelta(days=4) >= today:
            notes.append(f"week to date ({len(got)} of {len(trading)} sessions)")
        if before:
            notes.append(f"history starts {date.fromisoformat(first):%a %d %b}")
        for d in missing:
            nxt = next((x for x in days if x > d.isoformat()), None)
            if nxt:
                notes.append(f"{d:%a %d %b} not captured: its P&L is in {date.fromisoformat(nxt):%a %d %b}")
        hol = [d for d in sessions if nyse.is_holiday(d)]
        if hol:
            notes.append("market holiday " + ", ".join(f"{d:%a %d %b}" for d in hol))
        w.update(trading_days=len(trading), notes=notes,
                 complete=not missing and not before and mon + timedelta(days=4) < today)
        weeks_out.append(w)
    months_out = [finish(mo[m]) for m in sorted(mo, reverse=True)]
    nav = {alias(a): [{"d": d, "v": byday[d][a]["nav"]} for d in days if a in byday[d]] for a in accts}
    return {"accounts": [alias(a) for a in accts], "weeks": weeks_out, "months": months_out, "nav": nav,
            "first": first, "last": days[-1] if days else None, "basis": "nav"}


def _early_bar(store: Store, d: str) -> bool:
    """The newest S&P bar was fetched before its session closed, so it is no close yet."""
    at = store.q("SELECT v FROM market_meta WHERE k='bars_at:^GSPC'") if _has(store.con, "market_meta") else []
    end = nyse.session_close(date.fromisoformat(d))
    return bool(at and end and float(at[0]["v"]) < end.timestamp())


def calendar(store: Store, alias, g: dict, today: date | None = None, now: datetime | None = None) -> dict:
    """The P&L calendar, one record a day out of ``grid``'s answer ``g`` (B11). The PC and the phone draw the same shape:

    {today, currency: {account: "AUD"}, closed: [weekday holidays], days: [{d, spx, a: {account: {p, n, b, f, s}}, t: {account: [[symbol, pnl]]}}]}

    spx = the S&P's move since the captured session before, in percent; None on a holiday IBKR has a net value for. p = P&L, n = closing net value, b = net value the day started from (after deposits), f = deposits, s = the earlier session p counts
    from when sessions in between were not captured, x = p runs from IBKR's statement to the hub's own reading, for want of one of its own the day before. c = the S&P's close. live = today while its session runs: its figure still moves. statement = the last day
    IBKR's statement covers; later days are the hub's own readings and can still change. t = what each ticker made, from the day the hub began to keep it.
    """
    today = today or clock.us_date(now)
    end = nyse.session_close(today) if nyse.is_trading_day(today) else None
    live = today.isoformat() if end and clock.now_et(now) < end + timedelta(minutes=15) and (now or clock.us_date() == today) else None
    more = {"live": live, "statement": store.meta("flex_last").get("to")}
    days: dict[str, dict] = {}
    for m in g["months"]:
        for a, c in m["acct"].items():
            for x in c["daily"]:
                rec = {"p": x["pnl"], "n": x["nav"], "b": None if x["pnl"] is None else x["nav"] - x["pnl"], "f": x["flow"], "s": x["since"], **({"x": 1} if x.get("two") else {})}
                days.setdefault(x["date"], {"d": x["date"], "spx": None, "a": {}})["a"][a] = rec
    out = [days[d] for d in sorted(days)]
    if not out:
        return {"today": today.isoformat(), "currency": {}, "closed": [], "days": [], **more}
    first = out[0]["d"]
    for r in store.q("SELECT * FROM ticker_daily WHERE date>=? ORDER BY date, ABS(COALESCE(pnl, 0)) DESC", (first,)):
        if r["date"] in days:
            days[r["date"]].setdefault("t", {}).setdefault(alias(r["account"]), []).append([r["symbol"], r["pnl"]])
    if _has(store.con, "bars_daily"):
        since = (date.fromisoformat(first) - timedelta(days=7)).isoformat()
        px = {r["date"]: r["c"] for r in store.q("SELECT date, c FROM bars_daily WHERE symbol='^GSPC' AND c>0 AND date>=?", (since,)) if r["date"] != live}     # today's bar isn't a close yet
        if px and _early_bar(store, max(px)):
            del px[max(px)]
        was = nyse.previous_trading_day(date.fromisoformat(first)).isoformat()
        for r in out:  # from the captured day before to this one, as the P&L is; a missing close: no move is guessed
            if not nyse.is_trading_day(date.fromisoformat(r["d"])):
                continue   # IBKR's statement has a net value on a holiday too, the index has no close (BUG-136)
            if px.get(r["d"]):
                r["c"] = px[r["d"]]
            if px.get(r["d"]) and px.get(was):
                r["spx"] = 100 * (px[r["d"]] / px[was] - 1)
            was = r["d"]
    cur = {alias(r["account"]): r["currency"] for r in store.q("SELECT account, currency FROM account_daily WHERE currency IS NOT NULL ORDER BY date")}
    lo, hi = date.fromisoformat(first).replace(day=1), (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    closed = [d.isoformat() for i in range((hi - lo).days) if nyse.is_holiday(d := lo + timedelta(days=i)) and d.weekday() < 5]
    return {"today": today.isoformat(), "currency": cur, "closed": closed, "days": out, **more}
