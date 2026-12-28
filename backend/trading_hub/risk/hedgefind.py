"""C23 hedge finder (27 Dec 2026, an idea from Optiverse, Bhavik: "Yes"): puts and put spreads side by side, each tried on the very cases of
C22 likely results. For every size: what it costs a day while nothing happens, and how much smaller the bad end (the average of the worst
twentieth of the cases) gets. The page picks the size that fits the money he wants to spend.

- Nothing is offered that needs more than the account has spare: the price of what is bought, the deposit of a future, and all a sold leg can lose.
  When what is spare isn't known they stop at the account's whole net value, which is no more than an outer limit (what is spare is never more):
  the page and the phone say so beside every size.
- A size must make both readings of the bad end smaller: the measured volatility and the whole VIX change. The page ranks by the lesser of the two.
- Prices are the model's, at the volatility the recorded SPX options have at that strike and from the forward it belongs to (BUG-170). Never a quote: he looks at the bid and ask in TWS.
- One tenth of an SPX option is one XSP (or SPY) option, so sizes run from one XSP upwards. All strikes sit on 50 SPX points: XSP and SPY list them.
- A book that fears a rise gets calls instead: whatever makes its bad end smaller is offered, the rest is not.
- MES futures and SH shares stand beside the options. They cost nothing a day but lose as much in a rise as they gain in a fall.
- The SMSF is a cash account at IBKR (C19): bought SPY puts and SH only, nothing sold.
- `risk`: the risk graph with and without (C27, 29 Dec 2026): the whole book and one unit of each hedge at every S&P move, on RISK_DAYS from now. The same
  sum as Exposure & hedge (exposure.at_days), so day 0 is the P&L drawn there.
Read-only: the page can hand a hedge to Send to Stage (hedge_ticket.py); nothing here stages or sends one.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import numpy as np

from trading_hub.core import calendar as nyse
from trading_hub.core import clock, smsf
from trading_hub.tradeplan.odds import _cdf

from . import exposure, outcomes, stress
from .limits import navs_usd
from .model import YEAR_S, index_vol, normalise, ok

NEAR, FAR = (45, 100, 60), (110, 200, 150)      # days to the monthly expiry: from, to, best
IV_NEAR = 15                                    # days between it and the recorded expiry its volatility comes from
IDLE = 30                                       # days the cost is averaged over: what is lost if the market stands still that long
CRASH_DELTA = 0.025
RISK_DAYS = (0, 14, 30, 45, 60)                 # days from now the risk graph can be looked at
LOTS = (*range(1, 10), *range(10, 201, 10))     # in XSP; from ten up in whole SPX
FUTURES, FUND = range(1, 41), range(1, 101)     # MES, and $1,000 of SH
BUDGET, BUDGET_YEAR = 0.25, 0.05                # the starting budget: a quarter of what time earns the book a day, never over 5% of net value a year. Judgement
#        id        name              from   legs: (how many, share of the index)          what it is
KINDS = (("put", "Put 5% under", NEAR, ((1, .95),), "Pays from a fall of 5% on. The dearest."),
         ("far", "Put 10% under", NEAR, ((1, .90),), "Cheaper, but the first 10% of a fall is yours."),
         ("spread", "Put spread 5% to 15%", NEAR, ((1, .95), (-1, .85)), "The sold put pays part of it. Its help ends 15% down."),
         ("ratio", "Sell one, buy two", NEAR, ((-1, .96), (2, .90)), "Costs little or nothing, helps only in a big fall, and loses most in a slow one to its lower strike."),
         ("crash", "Crash puts", FAR, ((1, None),), "Far under the market and months out: small change until something breaks."),
         ("call", "Call 3% over", NEAR, ((1, 1.03),), "For a book that fears a rise: pays from a gain of 3% on."),
         ("callspread", "Call spread 3% to 8%", NEAR, ((1, 1.03), (-1, 1.08)), "The sold call pays part of it. Its help ends 8% up."))
SAFE = ("put", "far", "crash", "call")          # nothing sold


def _smile(smiles: dict, exp: date) -> tuple[str, np.ndarray, np.ndarray] | None:
    fit = sorted((abs((date(int(e[:4]), int(e[4:6]), int(e[6:8])) - exp).days), e) for e in smiles)
    if not fit or fit[0][0] > IV_NEAR:
        return None
    ks, ivs = (np.array(x, float) for x in smiles[fit[0][1]])
    return fit[0][1], ks, ivs


def _expiry(today: date, window: tuple[int, int, int]) -> date:
    """A standard monthly, which SPX, XSP and SPY all list."""
    lo, hi, best = window
    months = {nyse.monthly_settlement(d.year, d.month) for d in (today + timedelta(days=n) for n in range(lo, hi + 1))}
    return min((d for d in months if lo <= (d - today).days <= hi), key=lambda d: (abs((d - today).days - best), -d.toordinal()))


def _legs(kind: tuple, spx: float, smiles: dict, today: date) -> tuple[list[dict] | None, str | None, str | None]:
    """(legs of one SPX lot, the recorded expiry their volatility is from, why there is none)."""
    _id, _name, window, parts, _say = kind
    exp = _expiry(today, window)
    got = _smile(smiles, exp)
    if got is None:
        return None, None, f"no recorded SPX option prices about {window[2]} days out"
    e, ks, ivs = got
    legs = []
    for n, share in parts:
        if share is None:
            t = (exp - today).days / 365
            strikes = np.arange(math.ceil(ks.min() / 50) * 50, 0.95 * spx, 50.0)
            if not len(strikes):
                return None, None, "the recorded SPX options don't reach that far down"
            sd = np.interp(strikes, ks, ivs) * math.sqrt(t)
            delta = 1 - _cdf(np.log(spx / strikes) / sd + sd / 2)
            if delta[0] > 2 * CRASH_DELTA:
                return None, None, "the recorded SPX options don't reach that far down"
            k = float(strikes[int(np.argmin(np.abs(delta - CRASH_DELTA)))])
        else:
            k = 50.0 * round(share * spx / 50)
        if not ks.min() <= k <= ks.max():
            return None, None, f"the recorded SPX options don't reach {k:,.0f}"
        legs.append({"qty": n, "strike": k, "right": "C" if share and share > 1 else "P", "expiry": exp.isoformat(), "root": "SPXW", "open_price": 0.0, "iv": float(np.interp(k, ks, ivs))})
    return legs, f"{e[:4]}-{e[4:6]}-{e[6:8]}", None


def _tools(data: dict, now: datetime, c: outcomes.Cases, iv_day: str | None) -> list[dict]:
    """Each hedge with the result of ONE unit (a tenth of an SPX lot, one MES, $1,000 of SH) in every case."""
    spx, today = data.get("spx") if ok(data.get("spx")) else None, clock.us_date(now)
    smiles = (data.get("smiles") or {}).get("SPX") or {}
    old = exposure.iv_stale(iv_day, today)
    out: list[dict] = []
    for kind in KINDS:
        row = {"id": kind[0], "name": kind[1], "say": kind[4]}
        if not spx:
            legs, src, why = None, None, "no SPX price"
        elif old:
            legs, src, why = None, None, old
        else:
            legs, src, why = _legs(kind, spx, smiles, today)
        if legs is None:
            out.append({**row, "why": why})
            continue
        t = normalise({"id": kind[0], "name": kind[1], "account": "x", "underlying": "SPX", "spot": spx, "legs": legs})
        for lg in t["legs"]:
            lg["mark"] = {"mid": None, "iv": index_vol(lg["iv"], spx, lg["strike"], lg["right"], (lg["exp_at"] - now).total_seconds() / YEAR_S, (data.get("carry") or {}).get(src.replace("-", "")))}
        b = stress.Book([t], now)
        idle = -float(b.change(np.zeros(1), days=IDLE).sum()) / IDLE / 10
        price = float(b.base.sum()) / 10
        if math.isinf(need := _most(legs, price)):
            out.append({**row, "why": "nothing caps its loss"})
            continue
        out.append({**row, "need": need, "risk": _risk(b, 0.1), "legs": [{"qty": lg["qty"], "strike": lg["strike"], "right": lg["right"], "expiry": lg["expiry"], "iv": lg["iv"], "price": float(v) / 100 / lg["qty"]} for lg, v in zip(legs, b.base, strict=True)],
                    "iv_expiry": src, "price": price, "idle": idle, "case": c.run(b)[:, 0] / 10, "full": c.run(b, full=True)[:, 0] / 10, "lots": LOTS})
    if spx:
        out.append({"id": "mes", "name": "Short MES futures", "say": "No cost a day, but every gain of the market is lost on it.", "price": 0.0, "idle": 0.0, "case": -5 * spx * c.move, "risk": _straight(-5 * spx), "lots": FUTURES, "margin": exposure.MARGIN["MES"], "need": exposure.MARGIN["MES"]})
        out.append({"id": "meslong", "name": "Long MES futures", "say": "For a book that fears a rise. No cost a day, but every fall of the market is lost on it.", "price": 0.0, "idle": 0.0, "case": 5 * spx * c.move, "risk": _straight(5 * spx), "lots": FUTURES, "margin": exposure.MARGIN["MES"], "need": exposure.MARGIN["MES"]})
    out.append({"id": "sh", "name": "SH shares", "say": "A fund that moves against the S&P. No cost a day, but it loses in every rise.", "price": 1000.0, "need": 1000.0, "idle": 0.0, "case": -1000 * c.move, "risk": _straight(-1000), "lots": FUND})
    return out


def _risk(b: stress.Book, k: float) -> list[list[float]]:
    """One unit of a hedge on every day of RISK_DAYS, US$ per move."""
    return [np.round(k * exposure.at_days(b, d).sum(axis=1), 1).tolist() for d in RISK_DAYS]


def _straight(usd: float) -> list[list[float]]:
    """A future or a fund: the same line on every day. `usd`: US$ of the S&P one unit acts like."""
    return [[round(usd * m / 100, 1) for m in exposure.STEPS]] * len(RISK_DAYS)


def _most(legs: list[dict], price: float) -> float:
    """US$ one unit can take from the account: all it can lose at expiry, so a sold leg counts and money coming in never makes it nothing.
    inf when it sells more calls than it buys."""
    if sum(lg["qty"] for lg in legs if lg["right"] == "C") < 0:
        return math.inf
    ends = [0.0, *(lg["strike"] for lg in legs), 2 * max(lg["strike"] for lg in legs)]
    paid = [sum(lg["qty"] * max(lg["strike"] - s if lg["right"] == "P" else s - lg["strike"], 0.0) for lg in legs) * 10 for s in ends]
    return max(0.0, price - min(paid))


def sizes(tot: np.ndarray, tool: dict, full: np.ndarray, spare: float | None = None) -> list[list[float]]:
    """[units, the bad end with it, the usual result with it, the bad end with the whole VIX change] for each size, up to the one after
    which more no longer helps in one of the two readings or the account can't carry it (`spare`: the most it can take, when known)."""
    out, best, best_full = [], outcomes.average_bad(tot), outcomes.average_bad(full)
    for n in tool["lots"]:
        if spare is not None and n * tool["need"] > spare:
            break
        with_it = tot + n * tool["case"]
        bad, hard = outcomes.average_bad(with_it), outcomes.average_bad(full + n * tool.get("full", tool["case"]))
        if bad <= best or hard <= best_full:                 # more of it makes the bad end worse again (or never made it better)
            break
        best, best_full = bad, hard
        out.append([n, round(bad), round(float(np.median(with_it))), round(hard)])
    return out


def build(data: dict, now: datetime, spx: dict[str, float], vix: dict[str, float], rut: dict[str, float] | None = None, betas: dict[str, float] | None = None,
          span: str = "month", iv_day: str | None = None) -> dict:
    b, left = outcomes.book_of(data, now, betas)
    if not b.trades:
        return {"status": "missing", "why": f"none of the {len(left)} holdings has a price" if left else "nothing held", "skipped": left}
    c, why = outcomes.cases(spx, vix, rut, data.get("vix"), span)
    if c is None:
        return {"status": "missing", "why": why, "skipped": left}
    res, whole, day, tools, lots = c.run(b), c.run(b, full=True), b.change(np.zeros(1), days=1)[0], _tools(data, now, c, iv_day), outcomes.groups(c.move)
    later = [exposure.at_days(b, d) for d in RISK_DAYS]
    where, navs, margins = np.array([t["account"] for t in b.trades]), navs_usd(data.get("margins")), data.get("margins") or {}
    excess = lambda a: margins[a]["excess"] / margins[a]["rate"] if ok((margins.get(a) or {}).get("excess")) and margins[a].get("rate") else None  # noqa: E731
    mean = lambda x: [round(float(x[g].mean()), 1) for g in lots]  # noqa: E731
    big = sorted(set(where.tolist()), key=lambda a: (smsf.is_smsf(a), -(navs.get(a) or 0)))
    about, ends, accounts = b.about(), [outcomes.ends_inside(t, now, c.days) for t in b.trades], {}
    for a in ["All", *sorted(set(where.tolist()))]:
        cols = np.arange(len(where)) if a == "All" else np.flatnonzero(where == a)
        place = big[0] if a == "All" else a              # for all together it sits in the largest account that may sell short
        tot, theta, nav = res[:, cols].sum(axis=1), float(day[cols].sum()), sum(navs[x] for x in set(where[cols].tolist())) if set(where[cols].tolist()) <= set(navs) else None
        caps = [x for x in (BUDGET * theta if theta > 0 else None, BUDGET_YEAR * nav / 365 if nav else None) if x is not None]
        cash = smsf.is_smsf(place)
        bad, hard, spare = outcomes.bad_end(tot), whole[:, cols].sum(axis=1), excess(place)
        most = spare if spare is not None else navs.get(place)
        fit = [t for t in tools if "case" in t and (t["id"] in SAFE or t["id"] == "sh" if cash else t["id"] != "sh")]
        accounts[a] = {"place": place, "smsf": cash, "bad": round(outcomes.average_bad(tot)), "mid": round(float(np.median(tot))), "theta": theta, "nav": nav, "excess": spare, "full": round(outcomes.average_bad(hard)),
                       "budget": min(caps) if caps else None, "down": float((c.move[bad] < 0).mean()), "curve": mean(tot), "risk": [np.round(x[:, cols].sum(axis=1)).tolist() for x in later],
                       "sizes": (got := {t["id"]: sizes(tot, t, hard, most) for t in fit}),
                       "ends": [about[i]["name"] for i in cols if ends[i]], "soft": sum(1 for i in cols if about[i]["soft"]), "guessed": sorted({about[i]["underlying"] for i in cols} & set(b.guessed)),
                       "tight": [t["id"] for t in fit if not got[t["id"]] and most is not None and t["need"] > most]}
    return {"status": "ok", "model": True, "span": span, "n": len(c.move), "moves": [round(float(100 * c.move[g].mean()), 2) for g in lots],
            "risk_moves": list(exposure.STEPS), "risk_days": list(RISK_DAYS), "spx": data.get("spx"), "iv_day": iv_day, "margin_asof": exposure.MARGIN["asof"], "accounts": accounts,
            "tools": [{**{k: v for k, v in t.items() if k not in ("case", "full", "lots")}, **({"curve": mean(t["case"])} if "case" in t else {})} for t in tools],
            "skipped": left, "beta_guessed": sorted(set(b.guessed)), "soft": sum(1 for a in about if a["soft"])}
