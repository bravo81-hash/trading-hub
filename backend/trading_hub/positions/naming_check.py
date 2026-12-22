"""Naming check: does each open ONE trade's name still describe the trade?  (A10)

# from: TWS Matcher naming_check.py (project-folder copy), rewritten 22 Dec 2026. The old check compared names with
# one fixed template and a short strategy list, so every live name was flagged ("F49", "ZEBRA" and "15 JAN" were not
# in it) and the real slips were lost in the noise. It now reads the name as you write it,

    [N.]EXPIRY[/EXPIRY].STRATEGY.ACCOUNT.TICKER - N LOTS      (the older ACCOUNT.TICKER.STRATEGY.EXPIRY also passes)

and flags only what disagrees with the legs: account, ticker, lots, a month that isn't one, an expiry no leg has. The
suggestion is your own name with the wrong word replaced.

Uses ONE's ``expiry_listed`` on purpose: it is the real expiration (the Friday). IBKR's last-trade Thursday would misfire.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from difflib import get_close_matches

from . import naming

MONTHS = naming.MONTHS
_MONTH = "|".join(MONTHS)
_LOTS = re.compile(r"\s*-\s*(\d+)\s*LOTS?\s*$", re.I)
# "15 JAN", "JUN '27", "MAR": a month with an optional day before it and an optional year after it
_NAMED = re.compile(rf"(?<![A-Z])(?:(\d{{1,2}})\s*)?({_MONTH})[A-Z]*(?:\s*'(\d{{2}}))?(?![A-Z])", re.I)
_DIGITS = re.compile(r"(?<!\d)(\d{4})(?!\d)")                      # 0904 = MMDD, 2703 = YYMM
_WORD = re.compile(r"[A-Z]+", re.I)


def _expiries(tlegs: list[dict]) -> list[date]:
    out = set()
    for x in tlegs:
        e = x.get("expiry_listed") or x.get("expiry")
        try:
            out.add(naming._to_date(e))
        except (TypeError, ValueError):
            continue
    return sorted(out)


def _label(d: date, like: re.Match | None) -> str:
    """The expiry in the style of the text it replaces: with a day if it had one, with a year if it had one."""
    day = f"{d.day} " if like is None or like.group(1) else ""
    year = f" '{d.year % 100:02d}" if like is None or like.group(3) else ""
    return f"{day}{MONTHS[d.month - 1]}{year}"


def _fits(m: re.Match, exps: list[date]) -> bool:
    day, mon, yr = m.group(1), MONTHS.index(m.group(2)[:3].upper()) + 1, m.group(3)
    return any(e.month == mon and (not yr or e.year % 100 == int(yr)) and (not day or abs(e.day - int(day)) <= 1) for e in exps)


def _digits_fit(txt: str, exps: list[date]) -> bool:
    a, b = int(txt[:2]), int(txt[2:])
    return any((e.month, e.day) == (a, b) or (e.month == a and abs(e.day - b) <= 1) or (e.year % 100, e.month) == (a, b) for e in exps)


def check(name: str, account: str, tlegs: list[dict]) -> tuple[list[str], str]:
    """What the name gets wrong (empty = nothing), and the name with those words replaced."""
    problems: list[str] = []
    fixed = name.strip()
    ticker = naming._derive_ticker(tlegs)
    exps = _expiries(tlegs)
    lots = naming.lot_count(tlegs)

    m = _LOTS.search(fixed)
    if not m:
        problems.append("the number of lots is missing")
        fixed = f"{fixed} - {lots} {'LOT' if lots == 1 else 'LOTS'}"
    elif int(m.group(1)) != lots:
        problems.append(f"says {m.group(1)} lots, the legs are {lots}")
        fixed = f"{fixed[:m.start()]} - {lots} {'LOT' if lots == 1 else 'LOTS'}"

    words = {w.upper() for w in _WORD.findall(fixed)}
    if account.upper() not in words:
        near = get_close_matches(account.upper(), [w for w in words if w != ticker], n=1, cutoff=0.66)
        problems.append(f"account reads {near[0]}, it is held in {account}" if near else f"account {account} is not in the name")
        if near:
            fixed = re.sub(rf"\b{near[0]}\b", account, fixed, flags=re.I)
    if ticker != "?" and ticker.upper() not in words:
        problems.append(f"ticker {ticker} is not in the name")

    body = _LOTS.sub("", fixed)
    named = list(_NAMED.finditer(body))
    digits = _DIGITS.findall(body)
    if exps and not named and not any(_digits_fit(t, exps) for t in digits):
        # "OTC '27": three letters where the month goes, one slip away from a month
        for w in re.finditer(r"(?<![A-Z])([A-Z]{3})(?=\s*')", body, re.I):
            hit = next((x for x in MONTHS if sorted(x) == sorted(w.group(1).upper())), None) \
                or next(iter(get_close_matches(w.group(1).upper(), MONTHS, n=1, cutoff=0.6)), None)
            if hit:
                problems.append(f"{w.group(1).upper()} is not a month ({hit}?)")
                fixed = f"{fixed[:w.start()]}{hit}{fixed[w.end():]}"
                break
        else:
            problems.append("no expiry this trade has is in the name")
    elif named and exps:
        wrong = [x for x in named if not _fits(x, exps)]
        if len(wrong) == len(named):                            # a pair is fine while one of its months is still held
            x = wrong[0]
            right = _label(exps[-1], x)
            if right == x.group(0).strip().upper():             # same words, so the year is what differs
                right = _label(exps[-1], None)
            problems.append(f"says {x.group(0).strip().upper()}, the legs expire {' and '.join(_label(e, None) for e in exps)}")
            fixed = f"{fixed[:x.start()]}{right}{fixed[x.end():]}"
    return problems, fixed


def report(legs: list[dict], one_aliases: dict | None = None) -> list[dict]:
    """``legs``: one_reader.read_summary_report output. ``one_aliases``: ONE group -> alias. One row per open ONE trade,
    the ones to fix first."""
    one_aliases = one_aliases or {}
    trades = defaultdict(list)
    for leg in legs:
        if leg["is_open"]:
            trades[(leg["account"], leg["trade_id"])].append(leg)

    out = []
    for (acct, tid), tlegs in sorted(trades.items()):
        name = next((x.get("trade_name") for x in tlegs if x.get("trade_name")), None)
        code = one_aliases.get(acct, acct)
        norm = [{**x, "expiry": x.get("expiry_listed") or x.get("expiry")} for x in tlegs]
        geom = naming.suggest_structure(norm)
        warnings, fixed = check(name, code, tlegs) if name else (["the trade has no name in ONE"], "")
        out.append({"account": code, "trade_id": tid, "current": name or f"trade {tid}", "conforms": not warnings,
                    "warnings": warnings, "suggested": fixed if warnings else name, "geometry": geom})
    return sorted(out, key=lambda r: r["conforms"])
