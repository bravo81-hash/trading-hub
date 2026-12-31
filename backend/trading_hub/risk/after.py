"""C31 the book when every waiting order fills (30 Dec 2026, Bhavik's new layout, an idea from Gemini's mock-up), for the orders strip.

Each ticket that is on Stage or in TWS and has not filled is counted by its own legs at the mids it was made with: a close is the opposite legs of what he
holds, so it takes its trade out of the book; a roll does both. What the 5% day and the crash cost is the limits' own measure (`badday.moves`), so "now" is
the figure on Limits. A ticket that can't be priced is named, never counted as nothing.

BUG-208 (31 Dec 2026): "per 1%" left out his shares and futures, and Book, Now showed IBKR's Greeks beside it, so one screen had three figures for the same
question. Now the whole new layout reads these: the S&P 500 up 1%, every name by its own beta, shares and futures with it. The falls stay the limits' own
measure, which has the options only.
"""
from __future__ import annotations

from datetime import datetime

from . import badday
from .limits import navs_usd
from .model import greeks, ok, prep
from .stress import beta_for

KEYS = ("day", "crash", "delta", "theta", "vega")


def of(t: dict, now: datetime, smiles: dict | None, day: float, beta: float, n: float = 1.0) -> dict | None:
    """US$ this prepped trade makes in the worse direction-by-direction moves, per 1% of the S&P, per day and per point of 30-day volatility, `n` times."""
    m = badday.moves(t, now, smiles, day)
    if m is None:
        return None
    g = greeks(t, now)
    return {"day": [n * x for x in m["day"]], "crash": [n * x for x in m["crash"]], "delta": n * g["dollar_delta_1pct"] * beta, "theta": n * g["theta"], "vega": n * g["wvega"]}


def _sum(rows: list[dict]) -> dict:
    return {"day": [sum(r["day"][i] for r in rows) for i in (0, 1)], "crash": [sum(r["crash"][i] for r in rows) for i in (0, 1)],
            **{k: sum(r[k] for r in rows) for k in ("delta", "theta", "vega")}}


def _shown(s: dict) -> dict:
    """What a row shows: the worse side of each move, never a gain dressed up as a loss."""
    return {"day": round(min(s["day"][0], s["day"][1], 0.0)), "crash": round(min(s["crash"][0], s["crash"][1], 0.0)), "delta": round(s["delta"]), "theta": round(s["theta"], 1), "vega": round(s["vega"])}


def _names(rows: list[tuple[str, dict]]) -> list[dict]:
    """What each name makes when the S&P rises 1%, the largest first. They add up to the account's own figure."""
    by: dict[str, float] = {}
    for u, r in rows:
        by[u] = by.get(u, 0.0) + r["delta"]
    return [{"name": u, "delta": round(v)} for u, v in sorted(by.items(), key=lambda x: -abs(x[1]))]


def build(trades: list[dict], margins: dict | None, now: datetime, betas: dict, smiles: dict | None, day: float, waiting: list[dict],
          held_flat: list[dict] | None = None, held_out: list[dict] | None = None) -> dict:
    """`held_flat`: shares and futures in US$ (feed.holdings), `held_out`: the ones left out and why. `waiting`: [{id, name, account, lots, ticket: one lot prepped or None, usd: margin of all of it or None, why}]."""
    navs = navs_usd(margins)
    beta = lambda t: b if (b := beta_for(t["underlying"], betas)) is not None else 1.0  # noqa: E731
    held, blind = [], []
    for raw in trades:
        t = prep(raw, now)
        r = of(t, now, smiles, day, beta(t))
        (held.append((raw.get("account"), t["underlying"], r)) if r else blind.append({"name": raw.get("name"), "account": raw.get("account"), "why": t.get("unpriced_why") or "not priced"}))
    for h in held_flat or []:
        held.append((h["account"], h["underlying"], {"day": [0.0, 0.0], "crash": [0.0, 0.0], "delta": 0.01 * h["usd"] * beta({"underlying": h["underlying"]}), "theta": 0.0, "vega": 0.0}))
    blind += [{"name": x["name"], "account": x["account"], "why": x["why"]} for x in held_out or [] if x.get("size")]
    adds, out = [], []
    for w in waiting:
        r = w["ticket"] and of(w["ticket"], now, smiles, day, beta(w["ticket"]), w["lots"])
        (adds.append((w["account"], r)) if r else out.append({"id": w["id"], "name": w["name"], "account": w["account"], "why": w.get("why") or "a leg has no price"}))
    accounts = sorted(set(navs) | {a for a, *_ in held} | {a for a, _ in adds})

    def view(name: str, some: list[str]) -> dict:
        b, a = [r for x, _u, r in held if x in some], [r for x, r in adds if x in some]
        mine = [w for w in waiting if w["account"] in some]
        nav = [navs.get(x) for x in some]
        spare = [(margins or {}).get(x) or {} for x in some]
        tied = sum(n - m["excess"] / m["rate"] for n, m in zip(nav, spare)) if some and all(ok(n) for n in nav) and all(ok(m.get("excess")) and m.get("rate") for m in spare) else None
        more, dark = [w["usd"] for w in mine], next((w for w in mine if w["usd"] is None), None)
        return {"id": name, "nav": sum(nav) if some and all(ok(n) for n in nav) else None, "now": _shown(_sum(b)), "after": _shown(_sum(b + a)), "n": len(mine), "names": _names([(u, r) for x, u, r in held if x in some]),
                "tied": round(tied) if tied is not None else None, "tied_after": round(tied + sum(more)) if tied is not None and None not in more else None,
                "tied_why": "the account's own margin isn't read yet" if tied is None else dark and f"{dark['name']}: {dark.get('usd_why') or dark.get('why') or 'a leg has no price'}",
                "left": [x["name"] for x in blind if x["account"] in some], "out": [x for x in out if x["account"] in some]}
    views = [view("All", accounts)] + [view(x, [x]) for x in accounts]
    return {"status": "ok", "model": True, "move": day, "crash": badday.CRASH, "views": views}
