"""Trade finder (24 Dec 2026, G28, an idea from OptionStrat): he says where he expects the price and when, and the most he would risk; this
builds every plain structure on the strikes that were read and ranks them by what they make if he is right.

It ranks a view, it doesn't have one: the options' own odds stand beside every row, and nothing here says the view has an edge. The prices are
the Modeler's (mid of bid and ask, volatility unchanged). Read-only: the pick opens in the Modeler."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime

import numpy as np

from trading_hub.core import calendar, clock, quotes
from trading_hub.risk import model as M  # noqa: N812

from . import chain as C
from . import figures as F
from . import shapes as S

MODES = ("payoff", "balanced", "odds")
BAND = 0.2                      # "about there": this share of an expected move either side of his price, averaged
MOST_LOTS, SHOW = 20, 8
FEE = 1.3                       # about what IBKR takes per contract, in and out: twenty tiny spreads are not free
SLIP = 0.25                     # the bid-ask gap may eat this much of the gain or of the risk; more, and the figures mean little
MIN_ODDS_ROC = 0.10             # in "best odds" a trade still has to make a tenth of what it risks
_Z = np.linspace(-4, 4, 161)
_W = np.exp(-_Z * _Z / 2) / np.exp(-_Z * _Z / 2).sum()

# key: (name, what it is for, does the hub have rules for it?)
NAMES = {
    **{k: (S.STOCK[k][0], S.STOCK[k][1], True) for k in ("zebra", "bull_call", "diagonal", "csp", "bull_put")},
    "long_call": ("Long call", "Up, and soon", False), "long_put": ("Long put", "Down, and soon", False),
    "bear_put": ("Bear put spread", "Down, for a fixed cost", False), "bear_call": ("Bear call spread", "Not up: paid today, loss capped", False),
    "call_fly": ("Call butterfly", "Pays most at one price, on the day", False), "put_fly": ("Put butterfly", "Pays most at one price, on the day", False),
    "calendar": ("Calendar", "Close to one price, helped by rising volatility", False), "put_diag": ("Put diagonal", "Slowly down, rent from the short put", False),
}


@dataclass
class Unit:
    """One bought contract: its P&L over the prices looked at, on his date and at each end."""
    key: tuple
    q: dict
    at: np.ndarray
    ends: dict[str, np.ndarray]


def expiries(chain: dict, by: date, now: datetime) -> tuple[str, str | None]:
    """(the first expiry on or after his date, a monthly when one is near; a later one, for options that shouldn't be running out by then)."""
    today = clock.us_date(now)
    ahead = [e for e in chain["listed"] if e >= by.isoformat() and C.dte(e, today) > 0]
    if not ahead:
        raise S.NoShape(f"{chain['ticker']} has no options that run to {by.day} {by:%b %Y}")
    first = min(ahead)
    near = next((e for e in sorted(ahead) if C.monthly(e) and (date.fromisoformat(e) - by).days <= 8), first)
    d = C.dte(near, today)
    return near, C.pick_expiry(chain["listed"], d + 20, d + 80, d + 35, today)


def wants(chain: dict, es: list[str], target: float) -> list[tuple]:
    """Strikes around his price on top of each expiry's usual ones: a butterfly has to sit where he expects it."""
    out = []
    for e in es:
        ks = sorted(chain["listed"][e]["strikes"], key=lambda k: abs(k - target))
        width = 0.02 * chain["spot"]
        got: list[float] = []
        for k in ks:                    # his price, then about 2% and 4% either side
            if all(abs(k - g) >= 0.9 * width for g in got):
                got.append(k)
            if len(got) == 5 or abs(k - target) > 6 * width:
                break
        out += [C.key(e, k, r) for k in got for r in ("C", "P")]
    return out


def date_close(by: date) -> datetime:
    """The close of his day, or of the last session before it."""
    while not calendar.is_trading_day(by):
        by = date.fromordinal(by.toordinal() - 1)
    return calendar.session_close(by)


def _grids(spot: float, target: float, em: float, iv: float, years: float, strikes: list[float]) -> dict:
    sig = iv * math.sqrt(max(years, 1e-6))
    band = np.linspace(target - BAND * em, target + BAND * em, 5)
    lo, hi = min(spot - 2.2 * em, target - 0.8 * em), max(spot + 2.2 * em, target + 0.8 * em)
    return {"band": band, "points": np.array([target, spot, max(2 * spot - target, 0.01 * spot)]), "odds": spot * np.exp(sig * _Z - sig * sig / 2), "view": np.linspace(max(lo, 0.01 * spot), hi, 61),
            "end": np.array(sorted({F.NOTHING * spot, 0.01 * spot, 3 * spot, *strikes, *(spot * (0.3 + 0.03 * i) for i in range(58))}))}


def units(chain: dict, near: str, later: str | None, at: datetime, grid: dict, now: datetime) -> dict[tuple, Unit]:
    """Every contract of the two expiries with a bid and an ask, worked out once: a structure is then only a sum."""
    out, xs = {}, np.concatenate([grid["band"], grid["points"], grid["odds"], grid["view"]])
    ends = {}
    stale = lambda k: bool(C.old(chain, [k], now))      # noqa: E731  a strike read this morning for something else is not a price now
    for k, q in sorted(chain["quotes"].items()):
        if k[0] not in (near, later) or stale(k) or q["mid"] is None or q["bid"] is None or q["ask"] is None or q["delta"] is None:
            continue
        p = F.added_part(chain, [{"qty": 1, "expiry": k[0], "strike": k[1], "right": k[2]}], now)
        if isinstance(p, str):
            continue
        ends.setdefault(k[0], p.first)
        out[k] = (q, p)
    full = {}
    for k, (q, p) in out.items():
        own = {e: np.array([p.pnl(s, min(t, p.first)) for s in np.concatenate([grid["end"], grid["view"]])]) for e, t in ends.items() if t <= p.first}
        full[k] = Unit(k, q, np.array([p.pnl(s, min(at, p.first)) for s in xs]), own)
    return full


def candidates(us: dict[tuple, Unit], near: str, later: str | None, spot: float) -> list[tuple[str, list[tuple[int, Unit]]]]:
    """Every structure the read strikes allow. No bare short call, and nothing the hub's own tests rejected (condors, lizards)."""
    side = {(e, r): sorted((u for k, u in us.items() if k[0] == e and k[2] == r), key=lambda u: u.key[1]) for e in (near, later) if e for r in ("C", "P")}
    out: list = []
    k, d = lambda u: u.key[1], lambda u: abs(u.q["delta"])  # noqa: E731
    for e in (near, later):
        if not e:
            continue
        cs, ps = side[e, "C"], side[e, "P"]
        out += [("long_call", [(1, c)]) for c in cs if .25 <= d(c) <= .85] + [("long_put", [(1, p)]) for p in ps if .25 <= d(p) <= .85]
        out += [("bull_call", [(1, a), (-1, b)]) for a in cs for b in cs if k(a) < k(b) and d(a) >= .2] + [("bear_put", [(1, a), (-1, b)]) for a in ps for b in ps if k(a) > k(b) and d(a) >= .2]
        out += [("zebra", [(2, a), (-1, b)]) for a in cs for b in cs if .62 <= d(a) <= .80 and .44 <= d(b) <= .58 and k(a) < k(b)]
        if e == near:
            out += [("csp", [(-1, p)]) for p in ps if .08 <= d(p) <= .45]
            out += [("bull_put", [(-1, a), (1, b)]) for a in ps for b in ps if k(b) < k(a) <= 1.01 * spot] + [("bear_call", [(-1, a), (1, b)]) for a in cs for b in cs if k(b) > k(a) >= .99 * spot]
            for key, row in (("call_fly", cs), ("put_fly", ps)):
                out += [(key, [(1, a), (-2, b), (1, c)]) for i, a in enumerate(row) for j, b in enumerate(row[i + 1:], i + 1) for c in row[j + 1:] if abs((k(c) - k(b)) - (k(b) - k(a))) <= .02 * (k(b) - k(a))]
    if later:
        for r in ("C", "P"):
            far = {k(u): u for u in side[later, r]}
            out += [("calendar", [(-1, a), (1, far[k(a)])]) for a in side[near, r] if k(a) in far and (r == "C") == (k(a) >= spot)]
        out += [("diagonal", [(1, a), (-1, b)]) for a in side[later, "C"] for b in side[near, "C"] if d(a) >= .55 and d(b) <= .5 and k(b) > k(a)]
        out += [("put_diag", [(1, a), (-1, b)]) for a in side[later, "P"] for b in side[near, "P"] if d(a) >= .55 and d(b) <= .5 and k(b) < k(a)]
    return out


def score(legs: list[tuple[int, Unit]], risk: float, over: str | None = None) -> dict | str:
    """One structure's figures for one lot, or why it is left out: risk · wide · wrong. `loss` holds the cost of getting in, so the lots never
    risk more than he typed; `slip` also that of getting out. `over`: the expiry his date is on, whose options are not sold, they end."""
    if any(q < 0 and not u.q["bid"] for q, u in legs):
        return "wide"
    end = min(u.key[0] for _, u in legs)
    at = sum(q * u.at for q, u in legs)
    worst = float(sum(q * u.ends[end] for q, u in legs)[:-61].min())
    half = [abs(q) * M.MULT * (u.q["ask"] - u.q["bid"]) / 2 for q, u in legs]
    enter = sum(half) + sum(FEE * abs(q) for q, _u in legs)
    bare, gain = -worst, float(at[:5].mean())
    # with a later option in it, the first expiry's worst leans on the model: all it cost can still go
    debit = M.MULT * sum(q * u.q["mid"] for q, u in legs) if len({u.key[0] for _, u in legs}) > 1 else 0.0
    loss = max(bare, debit) + enter
    if loss > risk:
        return "risk"
    if gain <= 0:
        return "wrong"
    if bare < 5 or enter > SLIP * min(gain, bare):
        return "wide"
    slip = enter + sum(h for h, (_q, u) in zip(half, legs) if u.key[0] != over)
    pop = float((_W * (at[8:8 + len(_Z)] > slip)).sum())
    return {"legs": legs, "end": end, "bare": bare, "loss": loss, "gain": gain, "roc": (gain - slip) / loss, "pop": pop, "slip": slip, "at": at, "lots": min(int(risk / loss), MOST_LOTS)}


def order(mode: str):
    return {"payoff": lambda x: x["roc"], "balanced": lambda x: x["roc"] * x["pop"], "odds": lambda x: (x["roc"] >= MIN_ODDS_ROC, round(x["pop"], 2), x["roc"])}[mode]


def find(chain: dict, target: float, by: date, risk: float, near: str, later: str | None, now: datetime) -> dict:
    """{rows: every structure shown, best: {mode: their ids in order}, tried, out: {reason: how many}, xs, ...}"""
    spot, at = chain["spot"], date_close(by)
    iv = C.atm_iv(chain, near) or chain["iv"] or 0.3
    years = max((at.timestamp() - now.timestamp()) / M.YEAR_S, 0.5 / 365)
    em = spot * iv * math.sqrt(years)
    grid = _grids(spot, target, em, iv, years, sorted({k[1] for k in chain["quotes"] if k[0] in (near, later)}))
    us = units(chain, near, later, at, grid, now)
    if not us:
        raise S.NoShape(f"no option on {chain['ticker']} has a bid and an ask for these dates")
    good, out, tried = {}, {"risk": 0, "wide": 0, "wrong": 0}, candidates(us, near, later, spot)
    for key, legs in tried:
        x = score(legs, risk, clock.us_date(at).isoformat())
        if isinstance(x, str):
            out[x] += 1
        else:
            good.setdefault(key, []).append(x)
    flies = [k for k in ("call_fly", "put_fly") if k in good]            # the same trade built from calls or from puts: only the cheaper one to trade is shown
    rows, best = {}, {}
    for mode in MODES:
        top = sorted(((k, max(xs, key=order(mode))) for k, xs in good.items()), key=lambda kx: order(mode)(kx[1]), reverse=True)
        if len(flies) == 2:
            worse = max(((k, x) for k, x in top if k in flies), key=lambda kx: (-round(order(mode)(kx[1]) if mode != "odds" else kx[1]["roc"], 2), kx[1]["slip"]))[0]
            top = [t for t in top if t[0] != worse]
        ids = []
        for k, x in (t for t in top if mode != "odds" or t[1]["roc"] >= MIN_ODDS_ROC):
            i = f"{k}:" + ",".join(f"{q}{u.key[1]:g}{u.key[2]}{u.key[0]}" for q, u in x["legs"])
            rows.setdefault(i, _row(i, k, x))
            ids.append(i)
        best[mode] = ids[:SHOW]
    seen = {i for ids in best.values() for i in ids}
    return {"spot": spot, "target": target, "by": by.isoformat(), "on": clock.us_date(at).isoformat(), "risk": risk, "em": em, "iv": iv, "near": near, "later": later, "band": [float(grid["band"][0]), float(grid["band"][-1])],
            "xs": [round(float(x), 2) for x in grid["view"]], "rows": {i: r for i, r in rows.items() if i in seen}, "best": best, "tried": len(tried), "out": out}


def _row(i: str, key: str, x: dict) -> dict:
    n, legs, at = x["lots"], x["legs"], x["at"]
    name, say, card = NAMES[key]
    end = sum(q * u.ends[x["end"]] for q, u in legs)
    up = sum(q for q, u in legs if u.key[2] == "C")
    r = lambda v: round(float(v) * n)  # noqa: E731
    return {"id": i, "key": key, "name": name, "say": say, "card": card, "lots": n, "legs": [{"qty": q, "right": u.key[2], "strike": u.key[1], "expiry": u.key[0]} for q, u in legs],
            "cost": round(M.MULT * n * sum(q * u.q["mid"] for q, u in legs)), "slip": r(x["slip"]), "max_loss": r(-x["bare"]), "at_risk": r(-x["loss"]), "max_gain": None if up > 0 else r(end.max()), "gain": r(x["gain"]),
            "right": r(at[5]), "flat": r(at[6]), "wrong": r(at[7]), "roc": x["roc"], "pop": x["pop"], "end": x["end"], "later": len({u.key[0] for _, u in legs}) > 1,
            "late": next((w for _, u in legs if (w := quotes.not_live(u.q))), None),
            "curve": [r(v) for v in at[-61:]], "expiry": [r(v) for v in end[-61:]]}
