"""C7 gap what-if: the book at the next 09:30 ET open for each overnight gap and IV shift, in total
and per account, plus the ±2σ overnight figure. Same pricing as the risk graph (model.value)."""
from __future__ import annotations

import math
from datetime import date, datetime

import numpy as np

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

from .model import RUT_BETA, ok, prep, value

GAPS = (-10, -7, -5, -3, -1.5, 1.5, 3, 5, 7, 10)  # from: od desk/risk.py:408
VOL_SHIFTS = (-3, 0, 3, 6)
COLS = ("joint",) + VOL_SHIFTS  # "joint": IVs move with the index, JOINT points per 1%
JOINT = (1.5, 1.0)  # IV points per 1% move: up this much on a fall, down this much on a rise
MODES = ("strike", "moneyness")  # each strike keeps its IV / the smile slides with the index
MODE = "moneyness"  # OD's default view and the stress check (recorded surfaces 9 Oct-6 Nov)


def joint_dv(x: float) -> float:
    """IV shift (vol units) that goes with an index move x (a fraction)."""
    # from: od desk/risk.py:457
    return JOINT[0] * -x if x < 0 else -JOINT[1] * x


def interp(x: float, xs: list[float], ys: list[float]) -> float:
    """numpy.interp: linear, clamped at both ends (OD used numpy; this keeps the dependency out)."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    lo, hi = 0, len(xs) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if xs[mid] <= x:
            lo = mid
        else:
            hi = mid
    w = (x - xs[lo]) / (xs[hi] - xs[lo])
    return ys[lo] + w * (ys[hi] - ys[lo])


def _yyyymmdd(s: str) -> date:
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


NEAR_DAYS = 10     # OD's rule: a recorded expiry this close to the leg's is read strike for strike
SLIDE_FAR = True   # False is OD's rule (the nearest expiry whatever it holds, and a leg further away keeps its IV); the golden tests use it
SD = 0.16          # the volatility the recorder spreads its strikes by (market/surface.strike_grid): the unit moneyness is counted in here
ASKED = (-2.6, 1.6)     # what it asks for, in those standard deviations from the index
HOLE = 0.8         # two recorded strikes further apart than this say nothing about the smile between them
NEAR_SD, NEAR_LOG = 0.2, 0.2    # how fast a recorded slope loses its say: with distance along the strikes, and with the log of days to expiry
REACH = 0.5        # this far past what was recorded the last slope goes on, then the smile is flat
_GRID = np.arange(-5.0, 4.01, 0.05)
_smooth: list[tuple] = []      # [(the smiles of one index, {(day, index, days to expiry): what `_curve` gave})], the last few used


def _curve(sm: dict, days: int, s0: float, today: date) -> tuple[np.ndarray, np.ndarray]:
    """The recorded smile at `days` to expiry over `_GRID`, up to a constant, and which of the grid is backed by something recorded.

    Its slope at a point is a weighted straight-line fit of the slopes between neighbouring recorded strikes, those of near expiries and near
    strikes first: put against moneyness per √time, all expiries have nearly the same. So a hole in one is filled by its neighbours.
    Checked on SPX of 28 and 29 Dec 2026: each expiry worked out from the others alone is within 0.2 volatility points at 95% of its strikes."""
    xs, gs, ws = [], [], []
    for e, (ks, ivs) in sm.items():
        d = max((_yyyymmdd(e) - today).days, 1)
        x = np.log(np.array(ks, float) / s0) / (SD * math.sqrt(d / 365))
        dx = np.diff(x)
        keep = (dx > 0.02) & (dx <= HOLE)
        xs.append(((x[1:] + x[:-1]) / 2)[keep])
        gs.append((np.diff(np.array(ivs, float))[keep]) / dx[keep])
        ws.append(np.minimum(dx[keep], REACH) * math.exp(-0.5 * (math.log(d / days) / NEAR_LOG) ** 2))
    x, g, w = np.concatenate(xs), np.concatenate(gs), np.concatenate(ws)
    if not len(x) or not w.max() > 0:
        return np.zeros(len(_GRID)), np.zeros(len(_GRID), bool)
    off = x - _GRID[:, None]
    w = w / w.max() * np.exp(-0.5 * (off / NEAR_SD) ** 2)
    s, s1, s2, t, t1 = w.sum(1), (w * off).sum(1), (w * off * off).sum(1), (w * g).sum(1), (w * off * g).sum(1)
    backed = s > 0.05
    if not backed.any():
        return np.zeros(len(_GRID)), backed
    det = s * s2 - s1 * s1
    line = det > 1e-6 * s * s
    slope = np.where(line, (s2 * t - s1 * t1) / np.where(line, det, 1.0), t / np.maximum(s, 1e-300))
    slope = np.interp(_GRID, _GRID[backed], slope[backed])
    lo, hi = _GRID[backed][0], _GRID[backed][-1]
    slope[(_GRID < lo - REACH) | (_GRID > hi + REACH)] = 0.0
    return np.concatenate([[0.0], np.cumsum((slope[1:] + slope[:-1]) / 2 * np.diff(_GRID))]), backed


def curve(sm: dict, days: int, s0: float, today: date) -> tuple[np.ndarray, np.ndarray]:
    """`_curve`, remembered for as long as the same recording is read: every trade and every move asks for the same few."""
    global _smooth
    kept = next((k for s, k in _smooth if s is sm), None)
    if kept is None:       # each recording its own: SPX and RUT take turns, and two threads must never write into each other's
        kept = {}
        _smooth = [(sm, kept), *_smooth[:3]]
    if (key := (today, s0, days)) not in kept:
        if len(kept) > 500:
            kept.clear()
        kept[key] = _curve(sm, days, s0, today)
    return kept[key]


def slid(t: dict, x: float, smiles: dict, now: datetime) -> list[dict] | None:
    """The legs with the smile slid to spot × (1 + x) (sticky moneyness), or None to keep each strike's IV.

    `smiles`: {underlying: {"YYYYMMDD": (strikes, ivs)}} from the latest recorded surface (C4 recorder).
    22 Dec 2026: a leg far from every recorded expiry kept its own IV, so a time spread had one side slid and the other not, and an account
    read "over a limit". BUG-197, 30 Dec 2026: the nearest expiry was read even where its recorded strikes ended or had a hole, along a flat or
    a straight line, and the holes are elsewhere every day: MGN's 5% day read 2.1% and the next day 8.0% on the same trades. Now all
    recorded expiries give the shape together (`_curve`). A leg nothing recorded backs says `thin`: its figure counts as an estimate."""
    # from: od desk/risk.py:477 (the √time read is the hub's)
    sm = (smiles or {}).get(t.get("underlying")) or {}
    if not sm or not x:
        return None
    today, s0 = clock.us_date(now), t["spot"]
    if not SLIDE_FAR:
        return _slid_od(t, x, sm, today)
    out = []
    for lg in t["legs"]:
        days = max((date.fromisoformat(lg["expiry"]) - today).days, 1)
        ivs, backed = curve(sm, days, s0, today)
        after, before = (math.log(k / s0) / (SD * math.sqrt(days / 365)) for k in (lg["strike"] / (1 + x), lg["strike"]))
        thin = any(not backed[np.abs(_GRID - min(max(u, ASKED[0]), ASKED[1])) <= REACH].any() for u in (after, before))
        out.append({**lg, "vol": max(0.01, lg["vol"] + float(np.interp(after, _GRID, ivs) - np.interp(before, _GRID, ivs))), **({"thin": True} if thin else {})})
    return out


def _slid_od(t: dict, x: float, sm: dict, today: date) -> list[dict]:
    """OD's rule, for the golden tests."""
    out = []
    for lg in t["legs"]:
        xd = date.fromisoformat(lg["expiry"])
        e = min(sm, key=lambda e: abs((_yyyymmdd(e) - xd).days))
        if abs((_yyyymmdd(e) - xd).days) > NEAR_DAYS:
            out.append(lg)
            continue
        ks, ivs = [float(k) for k in sm[e][0]], [float(v) for v in sm[e][1]]
        out.append({**lg, "vol": max(0.01, lg["vol"] + interp(lg["strike"] / (1 + x), ks, ivs) - interp(lg["strike"], ks, ivs))})
    return out


def thin_legs(t: dict, moves, smiles: dict | None, now: datetime) -> int:
    """How many legs of a prepped trade have a volatility from TWS but no recorded one for these index moves (percent, SPX)."""
    bad: set[int] = set()
    for g in moves:
        x = g / 100 * (RUT_BETA if t["underlying"] == "RUT" else 1)
        bad |= {i for i, lg in enumerate(slid(t, x, smiles or {}, now) or []) if lg.get("thin") and lg.get("iv_src") == "TWS"}
    return len(bad)


def change(t: dict, x: float, dv: float, at: datetime, now: datetime, moved: list | None = None) -> float:
    """P&L change from now: spot moved by x, vols by dv, on `at` (frozen at the trade's first expiry)."""
    # from: od desk/risk.py:451
    return value(t, t["spot"] * (1 + x), min(at, t["first_exp"]), dv, legs=moved) - t["model0"]


def gap_grid(trades: list[dict], now: datetime, futures: dict | None = None, beta: float = RUT_BETA,
             smiles: dict | None = None) -> dict:
    """Rows are SPX gaps with RUT at beta × that; a "Futures now" row uses each index's own overnight move
    (`futures`: {"chg": {"SPX": %, "RUT": %}, "ts": iso}). Column "joint" moves IVs with the index."""
    # from: od desk/risk.py:495
    at = nyse.next_open(now)
    book = [t for t in (prep(x, now) for x in trades) if t["priced"]]
    if trades and not book:  # an unpriced book is missing, never a zero-risk one
        return {"status": "missing", "why": f"none of the {len(trades)} open trades has a usable mark and index price yet",
                "n_trades": 0, "unpriced": len(trades)}
    fut = (futures or {}).get("chg") or {}
    smiles = smiles or {}
    R: list[dict] = []
    for g in GAPS:
        if g > 0 and fut and not any(r["live"] for r in R):
            R.append({"label": "Futures now", "gap": None, "live": True})
        R.append({"label": f"{g:+.1f}%", "gap": g, "live": False})

    def move(t, r):
        if r["live"]:
            return fut.get(t["underlying"], fut.get("SPX", 0.0)) / 100
        return r["gap"] / 100 * (beta if t["underlying"] == "RUT" else 1)

    def cells(tt, mode):
        res = []
        for r in R:
            row = [0.0] * len(COLS)
            for t in tt:
                x = move(t, r)
                moved = slid(t, x, smiles, now) if mode == "moneyness" else None
                for j, c in enumerate(COLS):
                    row[j] += change(t, x, joint_dv(x) if c == "joint" else c / 100, at, now, moved)
            res.append(row)
        return res

    # every account with an open trade gets a row; one whose trades are all unpriced has no cells
    # (unchecked downstream), never a zero row and never dropped
    names = sorted({t["account"] for t in trades})
    unpriced = {a: sum(1 for t in trades if t["account"] == a) - sum(1 for t in book if t["account"] == a) for a in names}

    def stand_in(tt):
        """Legs priced on a stand-in volatility (model.prep: their expiry's average, or 20%), those the recorded volatilities can't
        move (`thin`, BUG-197), and all legs."""
        legs = [lg for t in tt for lg in t["legs"]]
        thin = sum(thin_legs(t, (-10, -5, 5, 10), smiles, now) for t in tt)
        return {"guessed": sum(1 for lg in legs if lg["iv_src"] != "TWS") + thin, "thin": thin, "legs": len(legs)}

    def acct(a, m):
        mine = [t for t in book if t["account"] == a]
        return {"label": a, "cells": cells(mine, m) if mine else None, "unpriced": unpriced[a], **stand_in(mine)}
    grids = {m: {"total": cells(book, m), "accounts": [acct(a, m) for a in names]} for m in MODES}
    return {"at": at.isoformat(), "rows": [r["label"] for r in R], "gaps": [r["gap"] for r in R], "vols": list(COLS),
            "joint": list(JOINT), "beta": beta, "futures": fut or None, "futures_ts": (futures or {}).get("ts"),
            "no_smile": sorted({t["underlying"] for t in book if not smiles.get(t["underlying"])}),
            "slid": sorted({t["underlying"] for t in book if smiles.get(t["underlying"])}), "mode": MODE,
            **grids[MODE], "modes": grids, "model": True, "n_trades": len(book),
            # trades left out of every cell for want of a price: the total covers the rest only
            "unpriced_total": len(trades) - len(book), **stand_in(book)}


def overnight_risk(trades: list[dict], vix: float | None, now: datetime, beta: float = RUT_BETA,
                   smiles: dict | None = None, joint: bool = True) -> dict | None:
    """Book gamma and the ±2σ overnight P&L: a one-day move from the VIX, repriced at the next open.

    σ is VIX / √365: an overnight gap is a calendar-day slice, smaller than a full session (VIX/√252 would be a whole
    trading day, open to close as well, and VIX already carries a variance premium over realised moves).
    9 Dec (Gemini audit): the ±2σ figures now use the same model as the gap grid's default cell, IVs moving with the
    index (`joint_dv`) and the smile sliding (sticky moneyness, when a recorded smile exists). OD's figure kept IVs
    flat; it stays as down2_flat / up2_flat (and is what joint=False returns as down2 / up2)."""
    # from: od desk/risk.py:613
    at = nyse.next_open(now)
    book = [t for t in (prep(x, now) for x in trades) if t["priced"]]
    if not book or not ok(vix):
        return None
    sd = vix / 100 / 365 ** 0.5
    gamma = 0.0
    for t in book:
        s, h = t["spot"], t["spot"] * 0.001
        gamma += 0.5 * (value(t, s + h, now) - 2 * value(t, s, now) + value(t, s - h, now)) / (h * h) * (0.01 * s) ** 2

    def x_of(t, k):
        return k * sd * (beta if t["underlying"] == "RUT" else 1)

    def flat(k):
        return sum(change(t, x_of(t, k), 0.0, at, now) for t in book)

    def moved(k):
        tot = 0.0
        for t in book:
            x = x_of(t, k)
            tot += change(t, x, joint_dv(x), at, now, slid(t, x, smiles, now) if MODE == "moneyness" and smiles else None)
        return tot
    f_dn, f_up = flat(-2), flat(2)
    dn, up = (moved(-2), moved(2)) if joint else (f_dn, f_up)
    return {"gamma_1pct": gamma, "sd_pct": 100 * sd, "down2": dn, "up2": up, "at": at.isoformat(), "vix": vix,
            "down2_flat": f_dn, "up2_flat": f_up, "joint": joint,
            "dv_down_pts": 100 * joint_dv(-2 * sd) if joint else 0.0, "dv_up_pts": 100 * joint_dv(2 * sd) if joint else 0.0}
