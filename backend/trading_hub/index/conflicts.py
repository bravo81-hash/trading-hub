"""A13: look-only position-conflict check for a proposed SPX/RUT structure.

Ported from FLY `alternatives.py` (HeldContract, parse_avoid_list, find_conflicts). The held legs come from the C1
positions cycle (IBKR, aliases only) instead of FLY's own reqPositions, so there is one positions read for the app.

* A leg that opens the **opposite** side of a held contract blocks the candidate.
* A leg that **adds** to the same side is a flag, or blocks when `index.skip_same_side: true` (F15).
* A leg on the manual **avoid** list (`index.avoid`) blocks. A line with a signed quantity ("-1 SPX 20270115 P 7325")
  means "I hold this" and is checked like a position.
When positions were not read, the check says "not checked": never "no conflicts".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

from trading_hub.core import calendar

from . import cfg

INDEX_CLASSES = {"SPX": {"SPX", "SPXW"}, "RUT": {"RUT", "RUTW"}}


@dataclass
class HeldContract:  # from: FLY alternatives.py:34
    expiry: str              # YYYYMMDD
    right: str               # C | P
    strike: float
    qty: float = 0.0         # signed; 0 = manual "avoid any use"
    account: str = ""        # alias
    trading_class: str = ""
    source: str = "IBKR"     # IBKR | manual

    @property
    def key(self) -> tuple[str, str, float]:
        return (self.expiry, self.right, round(float(self.strike), 2))

    def label(self) -> str:
        cls = self.trading_class or "SPX"
        side = f"{'long' if self.qty > 0 else 'short'} {abs(self.qty):g}" if self.qty else "avoid"
        acct = f" in {self.account}" if self.account else ""
        k = int(self.strike) if float(self.strike).is_integer() else self.strike
        return f"{cls} {_fmt_exp(self.expiry)} {k}{self.right} ({side}{acct})"


@dataclass
class Conflict:  # from: FLY alternatives.py:59
    kind: str                # opposite | same | avoid
    blocking: bool
    leg: str
    held: str
    class_mismatch: bool = False

    @property
    def text(self) -> str:
        if self.kind == "opposite":
            base = f"{self.leg} would open the opposite side of your {self.held}"
        elif self.kind == "same":
            base = f"{self.leg} adds to your existing {self.held}"
        else:
            base = f"{self.leg} uses a contract on your avoid list ({self.held})"
        if self.class_mismatch:
            base += " (SPX vs SPXW on the same date: different settlement, same strike)"
        return base

    def as_dict(self) -> dict:
        return {"kind": self.kind, "blocking": self.blocking, "leg": self.leg, "held": self.held, "text": self.text}


@dataclass
class PositionCheck:  # from: FLY alternatives.py:88
    status: str = "not_checked"      # live | risk_book | demo | not_checked | error
    scope: str = ""
    held: list[HeldContract] = field(default_factory=list)
    avoid: list[HeldContract] = field(default_factory=list)
    note: str = ""
    bad_lines: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        if self.status == "live":
            n = len(self.held)
            bits = [f"Positions from IBKR ({self.scope}): {n} index option position{'s' if n != 1 else ''}"]
        elif self.status in ("risk_book", "demo"):
            what = "the DEMO book, not your positions" if self.status == "demo" else "the Risk book, not a live IBKR read"
            bits = [f"Checked against {what} ({self.scope}): {len(self.held)} option positions"]
        elif self.status == "error":
            bits = [f"Positions not checked: {self.note or 'IBKR did not return them'}"]
        else:
            bits = [f"Positions not checked{(' (' + self.note + ')') if self.note else ''}"]
        if self.avoid:
            bits.append(f"{len(self.avoid)} contract{'s' if len(self.avoid) != 1 else ''} on the avoid list")
        if self.bad_lines:
            bits.append(f"{len(self.bad_lines)} avoid-list line{'s' if len(self.bad_lines) != 1 else ''} unreadable")
        return " · ".join(bits)

    def as_dict(self) -> dict:
        return {"status": self.status, "scope": self.scope, "held": len(self.held), "avoid": len(self.avoid),
                "bad_lines": self.bad_lines, "note": self.note, "summary": self.summary}


def _fmt_exp(exp: str) -> str:
    try:
        return datetime.strptime(exp, "%Y%m%d").strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return exp


def _norm_expiry(tok: str) -> str | None:  # from: FLY alternatives.py:127
    t = tok.strip().upper().replace("/", "-")
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%d-%m-%Y", "%d%b%Y", "%d%b%y", "%d-%b-%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(t, fmt).strftime("%Y%m%d")
        except ValueError:
            continue
    return None


def _all_classes() -> set[str]:
    return set().union(*INDEX_CLASSES.values())


def parse_avoid_line(line: str) -> HeldContract | None:  # from: FLY alternatives.py:137 (SPX and RUT classes)
    s = line.split("#", 1)[0].strip()
    if not s:
        return None
    toks = re.split(r"[\s,;]+", s)
    qty = 0.0
    if toks and re.fullmatch(r"[+\-−]\d+(\.\d+)?", toks[0]):
        qty = float(toks[0].replace("−", "-"))
        toks = toks[1:]
    cls, exp, right, strike = "", None, None, None
    for t in toks:
        u = t.upper()
        if u in _all_classes():
            cls = u
            continue
        if u in ("C", "P", "CALL", "PUT"):
            right = u[0]
            continue
        m = re.fullmatch(r"(\d+(?:\.\d+)?)([CP])", u)
        if m:
            strike, right = float(m.group(1)), m.group(2)
            continue
        e = _norm_expiry(u)
        if e and exp is None and len(re.sub(r"\D", "", u)) >= 6:
            exp = e
            continue
        if re.fullmatch(r"\d+(\.\d+)?", u):
            strike = float(u)
    if exp is None or right is None or strike is None:
        return None
    return HeldContract(expiry=exp, right=right, strike=strike, qty=qty, trading_class=cls, source="manual")


def parse_avoid_list(text_or_list: str | Iterable[str] | None) -> tuple[list[HeldContract], list[str]]:
    if not text_or_list:
        return [], []
    lines = text_or_list.splitlines() if isinstance(text_or_list, str) else list(text_or_list)
    out, bad = [], []
    for ln in map(str, lines):
        if not ln.split("#", 1)[0].strip():
            continue
        h = parse_avoid_line(ln)
        (bad.append(ln.strip()) if h is None else out.append(h))
    return out, bad


def _root(cls: str) -> str | None:
    return next((r for r, cs in INDEX_CLASSES.items() if cls.upper() in cs), None)


def settle_expiry(trading_class: str, expiry: str) -> str:
    """The settlement date (YYYYMMDD) of an index contract. TWS lists an AM-settled SPX/RUT monthly under its last
    trading day, the Thursday, while the hub's candidates carry the Friday it settles on (market/chain.py keys them
    the same way). ONE's OSI symbols can carry the Saturday. 22 Dec 2026: compared raw, a held monthly never matched
    a candidate, so the leg-clash check passed every SPX/RUT monthly."""
    e = str(expiry or "").replace("-", "")[:8]
    if str(trading_class or "").upper() not in INDEX_CLASSES:
        return e
    try:
        d = datetime.strptime(e, "%Y%m%d")
    except ValueError:
        return e
    return calendar.settle_date(d.date()).strftime("%Y%m%d")


def contract_day(trading_class: str, expiry: str) -> str:
    """The one date (YYYYMMDD) a contract goes by, whichever program named it: `settle_expiry`, and ONE's Saturday back to the
    session before it. 24 Dec 2026: "a day either way" took tomorrow's SPXW expiry for today's."""
    e = settle_expiry(trading_class, expiry)
    try:
        d = datetime.strptime(e, "%Y%m%d").date()
    except ValueError:
        return e
    return e if calendar.is_trading_day(d) else calendar.previous_trading_day(d).strftime("%Y%m%d")


def held_from_positions(positions: dict | None, account: str | None, underlying: str = "SPX") -> PositionCheck:
    """A PositionCheck from the C1 positions cycle (`state.extras["positions"]`). ``account`` is an alias or None."""
    if not positions or positions.get("legs") is None:
        return PositionCheck(status="not_checked", note="no positions cycle yet")
    held = []
    for lg in positions.get("legs") or []:
        cls = str(lg.get("tradingClass") or lg.get("underlying") or "").upper()
        if lg.get("right") not in ("C", "P") or not lg.get("qty") or lg.get("strike") is None:
            continue
        if _root(cls) != underlying.upper() and str(lg.get("underlying") or "").upper() != underlying.upper():
            continue
        if account and str(lg.get("account") or "").upper() != account.upper():
            continue
        held.append(HeldContract(expiry=settle_expiry(cls, lg.get("expiry")), right=lg["right"], strike=float(lg["strike"]),
                                 qty=float(lg["qty"]), account=lg.get("account") or "", trading_class=cls))
    status = {"Risk book": "risk_book", "Risk book (demo)": "demo"}.get(str(positions.get("source") or ""), "live")
    return PositionCheck(status=status, scope=f"account {account}" if account else "all accounts", held=held)


def position_check(positions: dict | None, settings: dict | None, account: str | None,
                   underlying: str = "SPX", must: bool = False) -> PositionCheck:
    """Positions (unless `index.check_live: false`, which `must` overrides) plus the manual avoid list."""
    c = cfg(settings)
    if must or c.get("check_live", True):
        chk = held_from_positions(positions, account, underlying)
    else:
        chk = PositionCheck(status="not_checked", note="index.check_live is off")
    avoid, bad = parse_avoid_list(c.get("avoid"))
    chk.avoid = [a for a in avoid if not a.trading_class or underlying.upper() in (_root(a.trading_class), a.trading_class.upper())]
    chk.bad_lines = bad
    return chk


def _leg_label(lg: dict) -> str:
    q = int(lg["qty"])
    try:
        mon = datetime.strptime(str(lg["expiry"])[:8], "%Y%m%d").strftime("%b")
    except ValueError:
        mon = str(lg["expiry"])
    k = float(lg["strike"])
    return f"{'+' if q > 0 else '−'}{abs(q)} {int(k) if k.is_integer() else k}{lg['right']} {mon}"


def find_conflicts(legs: Iterable[dict], check: PositionCheck, skip_same_side: bool = False) -> list[Conflict]:
    """from: FLY alternatives.py:290. ``legs``: dicts with qty, right, strike, expiry, optional tradingClass."""
    by_key: dict = {}
    for h in check.held:
        by_key.setdefault(h.key, []).append(h)
    avoid_keys: dict = {}
    for a in check.avoid:
        (by_key if a.qty else avoid_keys).setdefault(a.key, []).append(a)
    out: list[Conflict] = []
    for lg in legs:
        lcls = str(lg.get("tradingClass") or "").upper()
        k = (settle_expiry(lcls, lg["expiry"]), str(lg["right"]).upper()[:1], round(float(lg["strike"]), 2))
        for h in by_key.get(k, []):
            mism = bool(h.trading_class and lcls and h.trading_class != lcls)
            if (lg["qty"] > 0) != (h.qty > 0):
                out.append(Conflict("opposite", True, _leg_label(lg), h.label(), mism))
            else:
                out.append(Conflict("same", bool(skip_same_side), _leg_label(lg), h.label(), mism))
        for a in avoid_keys.get(k, []):
            out.append(Conflict("avoid", True, _leg_label(lg), a.label(),
                                bool(a.trading_class and lcls and a.trading_class != lcls)))
    return out


def annotate(candidates: list[dict], check: PositionCheck, settings: dict | None) -> list[dict]:
    """Adds `conflicts`, `blocked` and `conflict_check` to each candidate dict (with `legs`)."""
    skip = bool(cfg(settings).get("skip_same_side", False))
    for c in candidates:
        cs = find_conflicts(c.get("legs") or [], check, skip)
        c["conflicts"] = [x.as_dict() for x in cs]
        c["blocked"] = any(x.blocking for x in cs)
        c["conflict_check"] = check.status
    return candidates
