"""C10 limits check and editable limits.

Each account's open book against the A14 rule page (ids per ticker, each id's worst case against
7.5% of NAV), against your worst-case caps (one per strategy and one on all strategies together)
and against the stress limit (the loss on a `move` % day either way with IVs moving with it, the
Gap what-if's joint column). All % of NAV, per account alias. Unset: the figure is shown, not alerted.

Edits: a tighter limit applies this US session; a looser or removed one from the next session, so
a cap raised in the minute you want to open a trade stops nothing. Information only: nothing here
closes, blocks or sizes anything.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import date, datetime, time, timezone

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

from . import store  # noqa: F401  registers the risk_trades:1 migration

# from: od desk/limitcfg.py:13
STRATEGIES = ("A14", "F49")
KEYS = tuple(f"cap:{s}" for s in STRATEGIES) + ("cap:total", "stress", "ids:A14")
NAMES = {"cap:A14": "A14 worst-case cap", "cap:F49": "F49 worst-case cap", "cap:total": "cap on all strategies together",
         "stress": "stress limit", "ids:A14": "A14 ids per ticker and account"}
# from: od desk/a14rules.py:20 and od desk/positions.py:22 (the A14 card)
RULES_FROM = "2026-11-02"
STOP_NAV = 1.5
A14_STOP = 20
CAP = 4
WORST_NAV = 100 * STOP_NAV / A14_STOP  # 7.5% of NAV
# True is OD's rule (a stress figure counts whatever volatility it was priced on); the golden tests use it. 22 Dec 2026:
# with TWS closed, half the legs had no IV and the stand-in made an account read "over your limit" that was inside it on
# live IVs. The hub now shows that figure as an estimate and calls the limit unchecked, neither over nor inside.
TRUST_STAND_IN_IV = False


# ------------------------------------------------------------------ worst case (intrinsic)
def worst(pos: dict, cash: float) -> float:
    """Lowest total if every open leg is worth only its intrinsic value, at any underlying price.
    pos: {(expiry, strike, right): signed qty}."""
    # from: od desk/positions.py:31
    live = [(k, q) for k, q in pos.items() if abs(q) > 1e-9]
    if not live:
        return cash
    ks = sorted({k[1] for k, _ in live})
    return min(sum(q * (max(0.0, s - k[1]) if k[2] == "C" else max(0.0, k[1] - s)) * 100 for k, q in live) + cash
               for s in [0.0] + ks + [ks[-1] * 2])


def uncapped(pos: dict) -> bool:
    """True when more calls are short than long: the loss has no ceiling."""
    # from: od desk/positions.py:41
    return sum(q for k, q in pos.items() if k[2] == "C") < -1e-9


def id_worst(t: dict) -> float | None:
    """An open trade's lowest total P&L, US$, with what it has realised (ONE's P&L). None when a leg has no
    open price; -inf when more calls are short than long."""
    # from: od desk/a14rules.py:180
    if any(lg.get("open_price") is None or lg.get("strike") is None for lg in t["legs"]):
        return None
    if t.get("realized_missing"):  # closed legs with unknown P&L (feed.py): no worst case from zero
        return None
    pos: dict = {}
    for lg in t["legs"]:
        k = (str(lg["expiry"])[:10], float(lg["strike"]), lg["right"])
        pos[k] = pos.get(k, 0.0) + float(lg["qty"])
    if uncapped(pos):
        return float("-inf")
    return worst(pos, (t.get("one_pnl") or 0.0) - sum(float(lg["qty"]) * 100 * lg["open_price"] for lg in t["legs"]))


def _entered_us(t: dict) -> str | None:
    # from: od desk/a14rules.py:195
    try:
        return clock.us_date(datetime.fromisoformat(t["opened"])).isoformat()
    except (KeyError, TypeError, ValueError):
        return None


def _over_txt(o: dict, lim: float) -> str:
    # from: od desk/a14rules.py:259
    size = "has no ceiling" if o["pct"] is None else f"is {o['pct']:.1f}% of NAV"
    return f"{o['name']}: worst case {size}, over the rule's {lim:g}%" + (" (opened before the 2 Nov rules)" if o["before"] else "")


def a14_book(rows: list[dict], navs: dict, cap: int = CAP) -> dict:
    """The open A14 book per account: ids per ticker against the cap, each id's worst case against 7.5% of NAV."""
    # from: od desk/a14rules.py:203
    lim = WORST_NAV
    out: dict = {}
    for t in rows:
        if t.get("strategy") != "A14":
            continue
        a = out.setdefault(t["account"], {"ids": {}, "cap": cap, "lim": lim, "over": [], "worst_usd": 0.0, "unpriced": 0, "largest": None})
        a["ids"][t["underlying"]] = a["ids"].get(t["underlying"], 0) + 1
        w, nav = id_worst(t), navs.get(t["account"])
        if w is None:
            a["unpriced"] += 1
            continue
        loss = -min(w, 0.0)
        a["worst_usd"] += loss
        if nav:
            pct = 100 * loss / nav
            a["largest"] = max(a["largest"] or 0.0, pct)
            if pct > lim:
                ent = _entered_us(t)
                a["over"].append({"id": t.get("id"), "name": t.get("name"), "pct": None if pct == float("inf") else round(pct, 1),
                                  "before": bool(ent) and ent < RULES_FROM})
    for name, a in out.items():
        nav = navs.get(name)
        a["worst_pct"] = None if not nav or a["worst_usd"] == float("inf") else round(100 * a["worst_usd"] / nav, 1)
        a["largest"] = None if a["largest"] is None or a["largest"] == float("inf") else round(a["largest"], 1)
        a["worst_usd"] = None if a["worst_usd"] == float("inf") else round(a["worst_usd"])
        a["alerts"] = ([f"{n} {u} ids open: the rule's cap is {cap}" for u, n in sorted(a["ids"].items()) if n > cap]
                       + [_over_txt(o, lim) for o in a["over"]])
    return out


def worst_by(rows: list[dict], navs: dict) -> dict:
    """{account: {strategy or "total": {n, usd, pct, open_ended, unpriced}}}: every open trade at its worst case."""
    # from: od desk/a14rules.py:237
    out: dict = {}
    for t in rows:
        w = id_worst(t)
        for key in (t.get("strategy") or "Other", "total"):
            a = out.setdefault(t["account"], {}).setdefault(key, {"n": 0, "usd": 0.0, "open_ended": 0, "unpriced": 0})
            a["n"] += 1
            if w is None:
                a["unpriced"] += 1
            elif w == float("-inf"):
                a["open_ended"] += 1
            else:
                a["usd"] += -min(w, 0.0)
    for name, d in out.items():
        for a in d.values():
            a["pct"] = round(100 * a["usd"] / navs[name], 1) if navs.get(name) else None
            a["usd"] = round(a["usd"])
    return out


def value_for(vals: dict, key: str, acct: str | None = None):
    """One limit for one account: a settings value may be {alias: number}; one set in the app is one number."""
    # from: od desk/limitcfg.py:65
    v = vals.get(key)
    return v.get(acct) if isinstance(v, dict) else v


def navs_usd(margins: dict | None) -> dict:
    """{alias: NAV in US$} from {alias: {nav, rate}} (rate = account currency per US$, as TWS reports)."""
    # from: od desk/risk.py:577
    return {a: m["nav"] / m["rate"] for a, m in (margins or {}).items() if m.get("nav") and m.get("rate")}


def evaluate(trades: list[dict], margins: dict | None, gaps: dict, vals: dict, move: float = 5.0, behind: dict | None = None) -> list[dict]:
    """Per account: stress, caps and the A14 rule page, with alerts and `over`. `gaps` is gap.gap_grid's output, `behind`
    feed.build's: where the ONE report and IBKR's positions differ, so the book being judged isn't the one he holds."""
    # from: od desk/risk.py:564 (limits)
    navs = navs_usd(margins)
    ids_cap = value_for(vals, "ids:A14")
    rule = a14_book(trades, navs, CAP if ids_cap is None else int(ids_cap))
    by = worst_by(trades, navs)
    gi = {g: i for i, g in enumerate(gaps.get("gaps") or []) if g is not None}
    vols = gaps.get("vols") or []
    j = vols.index("joint") if "joint" in vols else None
    strike = {x["label"]: x["cells"] for x in ((gaps.get("modes") or {}).get("strike") or {}).get("accounts") or []}
    out = []
    rows = {x["label"]: x for x in gaps.get("accounts") or []}
    for t in trades:  # an account whose trades are all unpriced (or a gap grid that is missing) is still checked
        rows.setdefault(t["account"], {"label": t["account"], "cells": None})
    for acc in (rows[k] for k in sorted(rows)):
        a, nav = acc["label"], navs.get(acc["label"])

        def cell(g, c=acc["cells"]):
            return c[gi[g]][j] if c is not None and g in gi and j is not None else None

        def worst_of(c):
            return -min(v for v in (cell(-move, c), cell(move, c), 0.0) if v is not None)

        down, up = cell(-move), cell(move)
        # Both sides missing is "not known", never a 0% stress day.
        known = down is not None or up is not None
        pct = round(100 * worst_of(acc["cells"]) / nav, 1) if nav and known else None
        side = "rise" if up is not None and (down is None or up < down) else "fall"   # which way the worse side is
        hard = (round(100 * worst_of(strike[a]) / nav, 1) if nav and known and strike.get(a) is not None
                and gaps.get("mode") != "strike" else None)
        cap = value_for(vals, "stress", a)
        guessed = 0 if TRUST_STAND_IN_IV else int(acc.get("guessed") or 0)
        breach = cap is not None and pct is not None and pct > cap and not guessed
        r = rule.get(a) or {}
        alerts = list(r.get("alerts") or [])
        if breach:
            alerts.append(f"a {move:g}% day with IVs moving with it would cost {pct:.1f}% of NAV, over your {cap:g}% limit")
        caps = []
        for key in ("A14", "F49", "total"):
            w, lim = (by.get(a) or {}).get(key), value_for(vals, f"cap:{key}", a)
            if not w and (key != "total" and lim is None):
                continue
            w = w or {"n": 0, "pct": 0.0 if nav else None, "open_ended": 0, "unpriced": 0}
            name = "all strategies together" if key == "total" else f"all {key} worst cases"
            over = lim is not None and w["n"] > 0 and (w["open_ended"] > 0 or (w["pct"] is not None and w["pct"] > lim))
            if over:
                alerts.append(f"{name} add to {w['pct']:.1f}% of NAV, over your {lim:g}% cap" if not w["open_ended"]
                              else f"{'a trade' if key == 'total' else f'an {key} id'} has no ceiling: over your {lim:g}% cap")
            caps.append({"key": key, "pct": w["pct"], "cap": lim, "over": over, "n": w["n"],
                         "open_ended": w["open_ended"], "unpriced": w["unpriced"]})
        over = bool(breach or any(c["over"] for c in caps))
        # Missing is not a pass: with no NAV, no stress figure or an unpriced id the limits could not be checked,
        # so `over` and an empty `alerts` must not read as "inside".
        unpriced = max([int(r.get("unpriced") or 0)] + [int(c["unpriced"] or 0) for c in caps])  # "total" repeats the strategy rows
        unchecked = []
        diff = (behind or {}).get(a) or {}
        gone, left_out = int(diff.get("gone") or 0), int(diff.get("left_out") or 0)
        if gone:   # BUG-71: closed at IBKR, still open in the report. It has no price or volatility because it isn't there
            unchecked.append(f"the ONE report still has {gone} option leg{'s' if gone > 1 else ''} IBKR no longer holds: record the trades in ONE and export it again")
        if not nav:
            unchecked.append("no NAV for this account")
        elif pct is None:
            unchecked.append("no stress figure: the book could not be priced at the gap")
        elif guessed > gone and cap is not None:
            unchecked.append(f"{guessed} of {acc.get('legs')} option legs have no live volatility, so the stress figure is an estimate")
        unpriced = max(unpriced, int(acc.get("unpriced") or 0))
        if unpriced:
            unchecked.append(f"{unpriced} trade id{'s' if unpriced > 1 else ''} not priced")
        out.append({"label": a, "checked": not unchecked, "reason": "; ".join(unchecked) or None, "unchecked_reasons": unchecked,
                    "ibkr_gone": gone, "left_out": f"{left_out} option contract{'s' if left_out > 1 else ''} at IBKR {'are' if left_out > 1 else 'is'} not in the ONE report at the size you hold, so these figures leave that out: export it again" if left_out else None, "nav_usd": round(nav) if nav else None, "a14": r or None,
                    "stress": {"move": move, "side": side, "down": down, "up": up, "pct": pct, "limit": cap, "ten": [cell(-10.0), cell(10.0)],
                               "mode": gaps.get("mode") or "strike", "strike_pct": hard, "guessed": guessed},
                    "cap": value_for(vals, "cap:A14", a), "caps": caps, "over": over, "alerts": alerts})
    return out


# ------------------------------------------------------------------ editable limits (SQLite)
def session_date(now: datetime | None = None) -> date:
    """The US session a moment belongs to: before 09:30 ET, weekends and holidays map to the prior session."""
    # from: od desk/recorder.py:28 (holidays now count too, via core.calendar)
    t = clock.now_et(now)
    d = t.date()
    if not nyse.is_trading_day(d) or t.time() < time(9, 30):
        d = nyse.previous_trading_day(d)
    return d


class Limits:
    """Limits in force per session, from settings (`risk.limits`) plus every change made in the app."""

    def __init__(self, con: sqlite3.Connection, lock: threading.RLock, settings: dict | None = None):
        self.con, self.lock = con, lock
        cfg = ((settings or {}).get("risk") or {}).get("limits") or {}
        self.base = {k: cfg.get(k) for k in KEYS}
        self.move = float(cfg.get("move") or 5)

    def _rows(self) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute("SELECT * FROM risk_limit_changes ORDER BY id")]

    def current(self, now: datetime | None = None) -> dict:
        """{values, pending, log, names, move, today}."""
        # from: od desk/limitcfg.py:42
        today, vals, pending = session_date(now).isoformat(), dict(self.base), []
        rows = self._rows()
        for r in rows:
            if r["effective"] <= today:
                vals[r["key"]] = r["new"]
            else:
                pending.append(r)
        wait = {p["key"]: p for p in pending}
        return {"values": vals, "pending": list(wait.values()), "log": rows[::-1][:30], "names": NAMES,
                "strategies": list(STRATEGIES), "move": self.move, "today": today}

    def on(self, key: str, day: str) -> float | None:
        """One limit as it stood on a US session date (ISO): what a trade entered that day is scored against."""
        # from: od desk/limitcfg.py:56
        v = self.base.get(key)
        for r in self._rows():
            if r["key"] == key and r["effective"] <= day:
                v = r["new"]
        return v

    def save(self, key: str, new, now: datetime | None = None) -> dict:
        """Set one limit (None removes it). Tighter: from this session. Looser or removed: from the next."""
        # from: od desk/limitcfg.py:71
        if key not in KEYS:
            return {"error": f"Unknown limit: {key}."}
        if new is not None:
            try:
                new = float(new)
            except (TypeError, ValueError):
                return {"error": "A limit is a number, in % of NAV."}
            if not 0 < new <= 100:
                return {"error": "A limit is between 0 and 100% of NAV."}
        if key == "ids:A14" and new is not None and not new.is_integer():
            return {"error": "An id cap must be a whole number."}
        now = now or datetime.now(timezone.utc)
        cur = self.current(now)
        was = cur["values"].get(key)
        # A per-account value ({MGN: 20, SMSF: 10}) replaced by one number can tighten one account and loosen
        # another. The change counts as tighter only when it is no looser for any account (so the lowest old value
        # decides); a mixed change waits, whole, for the next session. The log shows the highest as the old value.
        per_account = isinstance(was, dict) and bool(was)
        old = max(was.values()) if per_account else (None if isinstance(was, dict) else was)
        floor = min(was.values()) if per_account else old
        today = session_date(now)
        with self.lock:
            self.con.execute("DELETE FROM risk_limit_changes WHERE key=? AND effective>?", (key, today.isoformat()))
            if per_account or new != old:
                tighter = new is not None and (floor is None or (new <= floor if per_account else new < floor))
                eff = today if tighter else nyse.next_trading_day(today)
                self.con.execute("INSERT INTO risk_limit_changes (made, key, old, new, effective) VALUES (?,?,?,?,?)",
                                 (now.astimezone(timezone.utc).isoformat(timespec="seconds"), key, old, new, eff.isoformat()))
            self.con.commit()
        return self.current(now)
