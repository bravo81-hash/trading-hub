"""C10 limits check and editable limits.

24 Dec 2026: three limits he can recognise lead the page (`badday.py`): one trade's bad result, a 5% day, a 10% crash. The worst
cases at expiry stay as limits he may still set. Each can be set per account (key `stress@MGN`), tried out first (`Limits.trial`,
which nothing in force reads) and then kept (`Limits.keep`).

25 Dec 2026: `fall@MGN` is his own fall-from-peak level per account. It is off until he types one, set on Review > Scoreboard and
judged there (`review/scoreboard.fall_lines`), not in `evaluate`: it says how far the account is down, not what a trade may cost.

Each account's open book against the A14 rule page (ids per ticker, each id's worst case against
7.5% of NAV), against your worst-case caps (one per strategy and one on all strategies together)
and against the stress limit (the loss on a `move` % day either way with IVs moving with it, the
Gap what-if's joint column). All % of NAV, per account alias. Unset: the figure is shown, not alerted.

Edits: a tighter limit applies this US session; a looser or removed one from the next session, so
a cap raised in the minute you want to open a trade stops nothing. Information only: nothing here
closes, blocks or sizes anything.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime, time, timezone

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

from .model import ok
from . import store  # noqa: F401  registers the risk_trades:1 migration

# from: od desk/limitcfg.py:13
STRATEGIES = ("A14", "F49")
KEYS = tuple(f"cap:{s}" for s in STRATEGIES) + ("cap:total", "stress", "ids:A14", "trade", "crash", "id:A14", "bad:A14", "fall", "budget")
PER_ACCOUNT = ("trade", "stress", "crash", "id:A14", "cap:A14", "cap:F49", "cap:total", "fall", "budget")
NAMES = {"budget": "risk budget: every bad result at once", "trade": "one trade that goes badly", "crash": "10% crash", "id:A14": "one A14 at its worst at expiry", "bad:A14": "what a bad A14 loses, % of its margin",
         "cap:A14": "A14 worst-case cap", "cap:F49": "F49 worst-case cap", "cap:total": "cap on all strategies together",
         "stress": "stress limit", "fall": "fall from peak to stop and reassess", "ids:A14": "A14 ids per ticker and account"}
# from: od desk/a14rules.py:20 and od desk/positions.py:22 (the A14 card)
RULES_FROM = "2026-11-02"
STOP_NAV = 1.5
A14_STOP = 20
CAP = 4
WORST_NAV = 100 * STOP_NAV / A14_STOP  # 7.5% of NAV
A14_BAD = 28.0       # % of margin: how a bad one of his closed A14s ended (his ONE history, 24 Dec 2026)
BUDGET = 25.0        # % of NAV, all bad results at once (risk/budget.py). A judgement, 28 Dec 2026: he can type his own
DEFAULTS = {"id:A14": WORST_NAV, "bad:A14": A14_BAD, "budget": BUDGET}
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


def a14_book(rows: list[dict], navs: dict, cap: int = CAP, vals: dict | None = None) -> dict:
    """The open A14 book per account: ids per ticker against the cap, each id's worst case against 7.5% of NAV, or against
    what he set instead (`vals`; None = he switched that limit off)."""
    # from: od desk/a14rules.py:203
    out: dict = {}
    for t in rows:
        if t.get("strategy") != "A14":
            continue
        lim = value_for(vals, "id:A14", t["account"]) if vals and "id:A14" in vals else WORST_NAV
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
            if lim is not None and pct > lim:
                ent = _entered_us(t)
                a["over"].append({"id": t.get("id"), "name": t.get("name"), "pct": None if pct == float("inf") else round(pct, 1),
                                  "before": bool(ent) and ent < RULES_FROM})
    for name, a in out.items():
        nav = navs.get(name)
        a["worst_pct"] = None if not nav or a["worst_usd"] == float("inf") else round(100 * a["worst_usd"] / nav, 1)
        a["largest"] = None if a["largest"] is None or a["largest"] == float("inf") else round(a["largest"], 1)
        a["worst_usd"] = None if a["worst_usd"] == float("inf") else round(a["worst_usd"])
        a["alerts"] = ([f"{n} {u} ids open: the rule's cap is {cap}" for u, n in sorted(a["ids"].items()) if n > cap]
                       + [_over_txt(o, a["lim"]) for o in a["over"]])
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
    """One limit for one account: a value may be {alias: number}, with "*" for the accounts it doesn't name."""
    # from: od desk/limitcfg.py:65
    v = vals.get(key)
    return v.get(acct, v.get("*")) if isinstance(v, dict) else v


def navs_usd(margins: dict | None) -> dict:
    """{alias: NAV in US$} from {alias: {nav, rate}} (rate = account currency per US$, as TWS reports)."""
    # from: od desk/risk.py:577
    return {a: m["nav"] / m["rate"] for a, m in (margins or {}).items() if m.get("nav") and m.get("rate")}


def evaluate(trades: list[dict], margins: dict | None, gaps: dict, vals: dict, move: float = 5.0, behind: dict | None = None,
             each: list[dict] | None = None, budget: list[dict] | None = None) -> list[dict]:
    """Per account: stress, caps and the A14 rule page, with alerts and `over`. `gaps` is gap.gap_grid's output, `behind`
    feed.build's: legs of the ONE report IBKR doesn't show and nothing explains, so the book being judged isn't known. `each`:
    badday.rows, one trade at a time. `budget`: budget.rows, everything held; over that line is an alert, never `over`."""
    # from: od desk/risk.py:564 (limits)
    navs = navs_usd(margins)
    ids_cap = value_for(vals, "ids:A14")
    rule = a14_book(trades, navs, CAP if ids_cap is None else int(ids_cap), vals)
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
        big, big_cap = [cell(-10.0), cell(10.0)], value_for(vals, "crash", a)
        big_pct = round(100 * -min(0.0, *(v for v in big if v is not None)) / nav, 1) if nav and any(v is not None for v in big) else None
        crashed = big_cap is not None and big_pct is not None and big_pct > big_cap and not guessed
        one = _one_trade([x for x in each or [] if x["account"] == a], nav, value_for(vals, "trade", a))
        r = rule.get(a) or {}
        alerts, stops = list(r.get("alerts") or []), []      # `stops`: the ones behind `over`; the others only warn
        if breach:
            stops.append(f"a {move:g}% day with IVs moving with it would cost {pct:.1f}% of NAV, over your {cap:g}% limit")
        if crashed:
            stops.append(f"a 10% crash or jump would cost {big_pct:.1f}% of NAV, over your {big_cap:g}% limit")
        alerts += stops
        alerts += [f"{o['name']}: a bad result costs {o['pct']:.1f}% of NAV, over your {one['limit']:g}% for one trade" for o in one["over"]]
        spent = _budget(budget, a, nav, value_for(vals, "budget", a)) if budget is not None else None
        if spent and spent["over"]:
            alerts.append(f"every bad result at once would cost {'at least ' if spent['unknown'] else ''}{spent['pct']:.1f}% of NAV, over your {spent['limit']:g}% risk budget")
        caps = []
        for key in ("A14", "F49", "total"):
            w, lim = (by.get(a) or {}).get(key), value_for(vals, f"cap:{key}", a)
            if not w and (key != "total" and lim is None):
                continue
            w = w or {"n": 0, "pct": 0.0 if nav else None, "open_ended": 0, "unpriced": 0}
            name = "all strategies together" if key == "total" else f"all {key} worst cases"
            over = lim is not None and w["n"] > 0 and (w["open_ended"] > 0 or (w["pct"] is not None and w["pct"] > lim))
            if over:
                stops.append(f"{name} add to {w['pct']:.1f}% of NAV, over your {lim:g}% cap" if not w["open_ended"]
                             else f"{'a trade' if key == 'total' else f'an {key} id'} has no ceiling: over your {lim:g}% cap")
                alerts.append(stops[-1])
            caps.append({"key": key, "pct": w["pct"], "cap": lim, "over": over, "n": w["n"],
                         "open_ended": w["open_ended"], "unpriced": w["unpriced"]})
        over = bool(breach or crashed or any(c["over"] for c in caps))
        # Missing is not a pass: with no NAV, no stress figure or an unpriced id the limits could not be checked,
        # so `over` and an empty `alerts` must not read as "inside".
        unpriced = max([int(r.get("unpriced") or 0)] + [int(c["unpriced"] or 0) for c in caps])  # "total" repeats the strategy rows
        unchecked = []
        diff = (behind or {}).get(a) or {}
        gone = int(diff.get("gone") or 0)
        if gone:   # BUG-71, C28: a leg he closed is simply out of the book. Here most of the account's options are missing without one fill
            unchecked.append(f"IBKR shows none of {gone} option leg{'s' if gone > 1 else ''} in the ONE report and no fill that closed {'them' if gone > 1 else 'it'}: the positions may not have been read in full")
        # what changed since the report and can't be priced is in none of these figures
        blind = [t for t in trades if t["account"] == a and (t.get("new") or t.get("changed"))
                 and (not ok(t.get("spot")) or t.get("realized_missing") or any(lg.get("open_price") is None for lg in t["legs"]))]       # model.prep prices none of these (BUG-178)
        if not nav:
            unchecked.append("no NAV for this account")
        elif pct is None:
            unchecked.append("no stress figure: the book could not be priced at the gap")
        elif guessed > gone and (cap is not None or big_cap is not None):
            thin = int(acc.get("thin") or 0)
            what = [f"{guessed - thin} of {acc.get('legs')} option legs have no live volatility"] if guessed > thin else []
            what += [f"the last recorded volatilities have a hole at the strikes of {thin} of {acc.get('legs')} option legs"] if thin else []
            unchecked.append(f"{' and '.join(what)}, so the stress figure is an estimate")
        unpriced = max(unpriced, int(acc.get("unpriced") or 0))
        if one["limit"] is not None and one["unknown"] and not unpriced:
            unchecked.append(f"{one['unknown']} trade{'s' if one['unknown'] > 1 else ''} with no known bad result")
        if unpriced:
            unchecked.append(f"{unpriced} trade id{'s' if unpriced > 1 else ''} not priced")
        out.append({"label": a, "checked": not unchecked, "reason": "; ".join(unchecked) or None, "unchecked_reasons": unchecked,
                    "ibkr_gone": gone, "left_out": f"{', '.join(str(t.get('name')) for t in blind[:2])}{f' and {len(blind) - 2} more' if len(blind) > 2 else ''}: traded since the ONE report and without a price, so these figures leave {'them' if len(blind) > 1 else 'it'} out" if blind else None, "nav_usd": round(nav) if nav else None, "a14": r or None,
                    "stress": {"move": move, "side": side, "down": down, "up": up, "pct": pct, "limit": cap, "ten": [cell(-10.0), cell(10.0)],
                               "mode": gaps.get("mode") or "strike", "strike_pct": hard, "guessed": guessed},
                    "crash": {"down": big[0], "up": big[1], "pct": big_pct, "limit": big_cap}, "one": one, "budget": spent, "tightest": _tightest(pct, cap, big_pct, big_cap, one, caps, r, move, side, spent),
                    "cap": value_for(vals, "cap:A14", a), "caps": caps, "over": over, "alerts": alerts, "stops": stops})
    return out


def _one_trade(rows: list[dict], nav: float | None, lim: float | None) -> dict:
    """{limit, largest, name, over: [{id, name, pct}], unknown}: each trade's bad result against the limit for one trade."""
    known = [{"id": x["id"], "name": x["name"], "pct": round(100 * x["bad"] / nav, 1)} for x in rows if x["bad"] is not None] if nav else []
    top = max(known, key=lambda x: x["pct"], default=None)
    return {"limit": lim, "largest": top and top["pct"], "name": top and top["name"], "over": [x for x in known if lim is not None and x["pct"] > lim],
            "unknown": len(rows) - len(known)}


def _budget(rows: list[dict], acct: str, nav: float | None, lim: float | None) -> dict:
    """{limit, pct, unknown, over}: every bad result of this account added up. `pct` leaves the `unknown` ones out."""
    mine = [r for r in rows if r["account"] == acct]
    pct = round(100 * max(sum(r["usd"] for r in mine if r["usd"] is not None), 0) / nav, 1) if nav else None
    return {"limit": lim, "pct": pct, "unknown": sum(1 for r in mine if r["usd"] is None), "over": lim is not None and pct is not None and pct > lim}


def _tightest(pct, cap, big_pct, big_cap, one: dict, caps: list[dict], a14: dict, move: float, side: str, spent: dict | None = None) -> dict | None:
    """{what, pct, limit}: the limit with the largest part used, for the one-line summaries (Today, the phone). Each figure is
    beside its own limit: until 24 Dec 2026 they showed all A14s together against the limit for one (BUG-73)."""
    xs = [(f"{move:g}% {side} in a day", pct, cap), ("10% crash", big_pct, big_cap), ("largest bad trade", one["largest"], one["limit"]),
          ("largest A14 at its worst", a14.get("largest"), a14.get("lim"))]
    xs += [("every bad result at once", spent["pct"], spent["limit"])] if spent and not spent["unknown"] else []
    xs += [("every trade at its worst" if c["key"] == "total" else f"every {c['key']} at its worst", c["pct"], c["cap"]) for c in caps]
    best = max(((w, p, lim) for w, p, lim in xs if p is not None and lim), key=lambda x: x[1] / x[2], default=None)
    return best and {"what": best[0], "pct": best[1], "limit": best[2]}


# ------------------------------------------------------------------ editable limits (SQLite)
def loosest(v) -> float | None:
    """One number for a limit that differs per account: the loosest. None when an account has none."""
    if not isinstance(v, dict):
        return v
    return max(v.values()) if v and all(x is not None for x in v.values()) else None


def _put(vals: dict, key: str, new) -> None:
    """One change on top of the values before it. `stress@MGN` sets one account and leaves the others as they were."""
    base, _, acct = key.partition("@")
    was = vals.get(base)
    vals[base] = {**(was if isinstance(was, dict) else {"*": was}), acct: new} if acct else new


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
        self.base = {k: cfg.get(k, DEFAULTS.get(k)) for k in KEYS}
        self.move = float(cfg.get("move") or 5)
        self.accounts = set((settings or {}).get("accounts") or {})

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
                _put(vals, r["key"], r["new"])
            else:
                pending.append(r)
        wait = {p["key"]: p for p in pending}
        return {"values": vals, "pending": list(wait.values()), "log": rows[::-1][:60], "names": NAMES, "trial": self.trial(),
                "per_account": list(PER_ACCOUNT), "strategies": list(STRATEGIES), "move": self.move, "today": today}

    def on(self, key: str, day: str) -> float | None:
        """One limit as it stood on a US session date (ISO): what a trade entered that day is scored against."""
        # from: od desk/limitcfg.py:56
        vals = {key: self.base.get(key)}
        for r in self._rows():
            if r["key"].partition("@")[0] == key and r["effective"] <= day:
                _put(vals, r["key"], r["new"])
        return vals[key]

    def save(self, key: str, new, now: datetime | None = None, commit: bool = True) -> dict:
        """Set one limit (None removes it). Tighter: from this session. Looser or removed: from the next."""
        # from: od desk/limitcfg.py:71
        base, _, acct = str(key).partition("@")
        if err := self._bad(key, new):
            return {"error": err}
        new = None if new is None else float(new)
        now = now or datetime.now(timezone.utc)
        cur = self.current(now)
        was = value_for(cur["values"], base, acct) if acct else cur["values"].get(key)
        # A per-account value ({MGN: 20, SMSF: 10}) replaced by one number can tighten one account and loosen
        # another. The change counts as tighter only when it is no looser for any account (so the lowest old value
        # decides); a mixed change waits, whole, for the next session. The log shows the highest as the old value.
        per_account = isinstance(was, dict) and bool(was)
        old = loosest(was)
        floor = min((x for x in was.values() if x is not None), default=None) if per_account else old
        today = session_date(now)
        with self.lock:
            self.con.execute("DELETE FROM risk_limit_changes WHERE key=? AND effective>?", (key, today.isoformat()))
            if not acct:      # one number for all accounts replaces what waits for one of them
                self.con.execute("DELETE FROM risk_limit_changes WHERE key LIKE ? AND effective>?", (f"{key}@%", today.isoformat()))
            if per_account or new != old:
                tighter = (old is None or new > old) if base == "bad:A14" else new is not None and (floor is None or (new <= floor if per_account else new < floor))
                eff = today if tighter else nyse.next_trading_day(today)
                self.con.execute("INSERT INTO risk_limit_changes (made, key, old, new, effective) VALUES (?,?,?,?,?)",
                                 (now.astimezone(timezone.utc).isoformat(timespec="seconds"), key, old, new, eff.isoformat()))
            if commit:
                self.con.commit()
        return self.current(now)

    # -------------------------------------------------------------- limits he is trying out
    def trial(self) -> dict | None:
        """{made, values: {key or key@account: number or None}}, or None. Nothing in force reads it."""
        with self.lock:
            r = self.con.execute("SELECT made, vals FROM risk_limit_trial WHERE id=1").fetchone()
        return {"made": r["made"], "values": json.loads(r["vals"])} if r else None

    def set_trial(self, values: dict | None, now: datetime | None = None) -> dict:
        """Remember the values he typed, so he can come back to them tomorrow. None or {} clears them."""
        if values:
            if err := next((e for k, v in values.items() if (e := self._bad(k, v))), None):
                return {"error": err}
        with self.lock:
            if values:
                self.con.execute("INSERT INTO risk_limit_trial (id, made, vals) VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET made=excluded.made, vals=excluded.vals",
                                 ((now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds"), json.dumps(values)))
            else:
                self.con.execute("DELETE FROM risk_limit_trial")
            self.con.commit()
        return self.current(now)

    def trial_values(self, now: datetime | None = None) -> dict | None:
        """The values in force with the ones he is trying on top, or None when he isn't trying any."""
        if not (t := self.trial()):
            return None
        vals = dict(self.current(now)["values"])
        for k, v in t["values"].items():
            _put(vals, k, v)
        return vals

    def keep(self, values: dict, now: datetime | None = None) -> dict:
        """Put every value he tried in force, all or none: a tighter one from this session, a looser one from the next."""
        if not values:
            return {"error": "Nothing to keep: change a value first."}
        if err := next((e for k, v in values.items() if (e := self._bad(k, v))), None):
            return {"error": err}
        now = now or datetime.now(timezone.utc)      # one moment for all of them, across midnight too
        with self.lock:
            try:            # the number for every account first, then the ones for a single account on top of it
                for k in sorted(values, key=lambda k: "@" in k):
                    self.save(k, values[k], now, commit=False)
            except Exception:
                self.con.rollback()
                raise
            return self.set_trial(None, now)

    def _bad(self, key: str, v) -> str | None:
        """Why this value can't be a limit, or None. The same rules as `save`, asked before anything is written."""
        base, _, acct = str(key).partition("@")
        if base not in KEYS or (acct and base not in PER_ACCOUNT):
            return f"Unknown limit: {key}."
        if acct and self.accounts and acct not in self.accounts:
            return f"Unknown account: {acct}. The hub knows {', '.join(sorted(self.accounts))}."
        if v is None:
            return "What a bad A14 loses needs a number." if base == "bad:A14" else None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 100:
            return f"{NAMES[base][0].upper()}{NAMES[base][1:]} is a number between 0 and 100."
        return "An id cap must be a whole number." if base == "ids:A14" and not float(v).is_integer() else None
