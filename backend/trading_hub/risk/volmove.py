"""How far volatility moves when the market does (27 Dec 2026): the one answer for the Stress test, Exposure and the risk graphs.

Measured on 51 recorded days of SPX and RUT quotes (9 Oct to 24 Dec 2026, docs/research/volatility-response.md). When the index falls 1%,
at-the-money 30-day volatility rises about 1.5 points (`gap.JOINT`), but most of that is the index sliding down its own skew: the option he
already holds, at its fixed strike, gains only about 0.65 (90% range 0.4 to 0.85; the same for SPX and RUT, and from 5 to 75 days; beyond that
fewer days and a wider range). All
figures are points of 30-day volatility: an option takes them times `model.reach` for the time it has left.

The worst recorded day was a fall of 4.5%. Beyond that `usual` is the same line drawn on, not a measurement, so `crash` stands beside it:
the whole 1.5 points on every strike. Neither is a forecast. Stocks take the index's points too: theirs were never measured,
so `stress.Book.crash` never counts the extra ones as a gain on them.
"""
from __future__ import annotations

import numpy as np

PER_PCT = 0.65              # points of 30-day volatility at a fixed strike, per 1% the index moves
MEASURED_TO = 4.5           # %, the largest recorded fall
FURTHEST = 0.10             # a rise beyond this takes no more off: volatility doesn't keep falling
MEASURED = ("SPX", "XSP", "SPY", "RUT", "IWM")      # what the measurement speaks for; a stock's own volatility was never looked at
PAST = (0.55, 0.50)         # a fixed strike's change = 0.55 x the VIX's change + 0.50 x the index's move in % (R2 0.80 SPX, 0.87 RUT)


def usual(move):
    """The change (a fraction) for a move of the option's own index (a fraction)."""
    return -PER_PCT * np.minimum(np.asarray(move, float), FURTHEST)


def crash(move):
    """The harsher case: a fall lifts every strike by all of the at-the-money jump. A rise is no crash: the usual change."""
    from .gap import joint_dv               # gap is built on the model, and the model on this
    m = np.asarray(move, float)
    return np.where(m < 0, np.vectorize(joint_dv, otypes=[float])(m), usual(m))


def past(move, dvix):
    """The change on a past day, from its own index move and its own change in the VIX (fractions)."""
    return PAST[0] * np.asarray(dvix, float) + PAST[1] * np.asarray(move, float)
