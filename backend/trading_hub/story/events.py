"""One trade's fills as the steps he took: opened, added, rolled, adjusted, took part off, closed, expired. Pure functions."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from trading_hub.core import calendar, clock
from trading_hub.positions import one_reader
from trading_hub.risk.model import am_settled

GAP = timedelta(minutes=20)      # fills this close together are one step: a roll sent as two orders is still one roll
MULT = 100


@dataclass(frozen=True)
class Contract:
    root: str
    expiry: str          # YYYY-MM-DD, the day it stops trading
    strike: float
    right: str

    @property
    def ends(self) -> datetime:
        d = date.fromisoformat(self.expiry)
        return calendar.expiry_datetime(d, am_settled=am_settled(self.root, d))

    @property
    def am(self) -> bool:
        return am_settled(self.root, date.fromisoformat(self.expiry))

    @property
    def label(self) -> str:
        return f"{self.strike:g}{self.right}"


@dataclass(frozen=True)
class Fill:
    at: datetime         # aware, US Eastern
    c: Contract
    qty: float           # signed: + bought, - sold
    px: float
    comm: float = 0.0


def _iso(d: str | None) -> str | None:
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d and len(d) == 8 else None


def contract(symbol: str, expiry: str | None) -> Contract | None:
    """ONE's symbol and its Expiry column (the true last day: the symbol of an AM monthly carries the Saturday)."""
    got = one_reader.parse_osi(symbol or "")
    if not got:
        return None
    root, osi, right, strike = got
    exp = _iso(one_reader._parse_dmy(expiry or "")) or _iso(osi)
    return Contract(root, exp, strike, right) if exp else None


def fills_of(trade: dict, tz: str) -> list[Fill]:
    """A trade from review/one_report.read as fills in US Eastern time. A Summary Report has no fills: its legs' opens and closes stand in."""
    zone, out = ZoneInfo(tz), []
    at = lambda t: t.replace(tzinfo=zone).astimezone(clock.ET)  # noqa: E731
    rows = trade.get("fills")
    if rows is None:
        rows = []
        for lg in trade.get("legs") or []:
            if lg.get("open") and lg.get("open_px") is not None:
                half = (lg.get("comm") or 0.0) / (2 if lg.get("close") else 1)
                rows.append({**lg, "t": lg["open"], "px": lg["open_px"], "comm": half})
                if lg.get("close") and lg.get("close_px") is not None:
                    rows.append({**lg, "t": lg["close"], "px": lg["close_px"], "comm": half, "side": "Sell" if lg["side"] == "Buy" else "Buy"})
    for f in rows:
        c = contract(f["symbol"], f.get("expiry"))
        if c and f.get("t") and f["qty"]:
            out.append(Fill(at(f["t"]), c, f["qty"] if f["side"] == "Buy" else -f["qty"], float(f["px"]), abs(f.get("comm") or 0.0)))
    return sorted(out, key=lambda f: f.at)


def held(fills: list[Fill], at: datetime | None = None) -> dict[Contract, float]:
    """What is on after every fill up to `at`; a contract past its last moment is gone."""
    q: dict[Contract, float] = defaultdict(float)
    for f in fills:
        if at is None or f.at <= at:
            q[f.c] += f.qty
    return {c: n for c, n in q.items() if abs(n) > 1e-9 and (at is None or c.ends > at)}


def legs_json(q: dict[Contract, float]) -> list[dict]:
    return [{"qty": n, "strike": c.strike, "right": c.right, "expiry": c.expiry} for c, n in sorted(q.items(), key=lambda x: (x[0].expiry, x[0].strike, x[0].right))]


def _short_day(d: str) -> str:
    x = date.fromisoformat(d)
    return f"{x.day} {x:%b}"


def _what(on: dict[Contract, float], off: dict[Contract, float], first: bool, left: bool) -> tuple[str, str]:
    """(kind, title) of a step from the contracts it put on and took off."""
    if first:
        return "open", "Opened"
    if off and not on:
        return ("trim", "Took part off") if left else ("close", "Closed")
    if on and not off:
        return "add", "Added"
    if not left:
        return "close", "Closed"
    a, b = {(c.right, c.expiry) for c in off}, {(c.right, c.expiry) for c in on}
    if {r for r, _e in a} == {r for r, _e in b} and len({e for _r, e in a}) == len({e for _r, e in b}) == 1:
        old, new = next(iter(a))[1], next(iter(b))[1]
        ks = lambda q: "/".join(f"{k:g}" for k in sorted({c.strike for c in q}))  # noqa: E731
        moved = ks(off) != ks(on)
        if new > old:
            return "roll", f"Rolled to {_short_day(new)}" + (f", {ks(off)} to {ks(on)}" if moved else "")
        if new == old and moved:
            return "roll", f"Moved {ks(off)} to {ks(on)}"
    return "adjust", "Adjusted"


def steps(fills: list[Fill], now: datetime) -> list[dict]:
    """Every step in time order: {kind, title, at, date, on, off, cash (US$ in, before costs), comm, after}. Legs that ran out are a step of their own."""
    groups: list[list[Fill]] = []
    for f in fills:
        if groups and f.at - groups[-1][-1].at <= GAP:
            groups[-1].append(f)
        else:
            groups.append([f])
    out, q = [], defaultdict(float)
    lapsed: set[Contract] = set()

    def lapse(until: datetime) -> None:
        gone = {c: n for c, n in q.items() if abs(n) > 1e-9 and c.ends <= until and c not in lapsed}
        for end in sorted({c.ends for c in gone}):
            these = {c: n for c, n in gone.items() if c.ends == end}
            lapsed.update(these)
            for c in these:
                q[c] = 0.0
            left = {c: n for c, n in q.items() if abs(n) > 1e-9}
            out.append({"kind": "expire", "title": "Expired" if not left else "Part of it expired", "at": end, "on": {}, "off": these, "cash": 0.0, "comm": 0.0, "after": left})

    for i, g in enumerate(groups):
        lapse(g[0].at)
        net: dict[Contract, float] = defaultdict(float)
        before = dict(q)
        for f in g:
            net[f.c] += f.qty
            q[f.c] += f.qty
        on, off = {}, {}
        for c, n in net.items():
            if abs(n) < 1e-9:
                continue
            was = before.get(c, 0.0)
            back = min(abs(n), abs(was)) if was * n < 0 else 0.0      # this much closes what was there, the rest is new
            if back:
                off[c] = -back if n > 0 else back                       # the position that left: +long, -short
            if abs(n) - back > 1e-9:
                on[c] = (abs(n) - back) * (1 if n > 0 else -1)
        after = {c: n for c, n in q.items() if abs(n) > 1e-9}
        if not on and not off:
            continue
        kind, title = _what(on, off, i == 0, bool(after))
        out.append({"kind": kind, "title": title, "at": g[-1].at, "on": on, "off": off, "cash": -sum(f.qty * f.px for f in g) * MULT, "comm": sum(f.comm for f in g), "after": after})
    lapse(now)
    return [{**s, "date": clock.us_date(s["at"]).isoformat()} for s in out]


def pieces(fills: list[Fill]) -> list[dict]:
    """First in, first out: {c, qty (signed), at0, px0, at1, px1}; at1/px1 are None for what is still on (or ran out)."""
    lots: dict[Contract, list[dict]] = defaultdict(list)
    out = []
    for f in fills:
        left, mine = f.qty, lots[f.c]
        while abs(left) > 1e-9 and mine and mine[0]["qty"] * left < 0:
            lot = mine[0]
            take = min(abs(left), abs(lot["qty"])) * (1 if lot["qty"] > 0 else -1)
            out.append({**lot, "qty": take, "at1": f.at, "px1": f.px})
            lot["qty"] -= take
            left += take
            if abs(lot["qty"]) < 1e-9:
                mine.pop(0)
        if abs(left) > 1e-9:
            mine.append({"c": f.c, "qty": left, "at0": f.at, "px0": f.px, "at1": None, "px1": None})
    return out + [x for xs in lots.values() for x in xs]
