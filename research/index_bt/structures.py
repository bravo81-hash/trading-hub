"""Index structures as leg builders on the engine. Shapes follow the hub's scanners; widths given in SPX points
today are kept as the same % of spot so 2009 entries have the same shape."""
from __future__ import annotations

import math

import numpy as np

from trading_hub.review import backtest as bt

import engine as E



def a14(D, u, i, dte=45):
    K = bt._bwb(D, u, i, dte)
    e = E.exp_from(D, i, dte)
    return [(1, "P", K[0], e), (-2, "P", K[1], e), (1, "P", K[2], e)]


def straddle(D, u, i, dte):
    S = D[u][i]
    iv = float(bt.leg_iv(D, u, i, dte, np.array(S)))
    return 2 * float(bt.put_price(S, S, dte / 365, iv))


def f49(D, u, i, dte=49, x=1.0):
    """F49 tent: shorts x straddles below spot, upper long +0.2375 straddle, lower long -0.3575 straddle."""
    S, em = D[u][i], straddle(D, u, i, dte)
    sh = S - x * em
    e = E.exp_from(D, i, dte)
    return [(1, "P", sh + 0.2375 * em, e), (-2, "P", sh, e), (1, "P", sh - 0.3575 * em, e)]


def put_bwb(D, u, i, dte=60, short_d=-0.30, upper_w=75.0, skip=25.0):
    """FLY put BWB: shorts at the delta, upper long `upper_w` points above, lower long upper_w + skip below."""
    S = D[u][i]
    k = S / D["SPX"][-1]  # FLY's widths are SPX points at today's level: kept as the same % of spot on any date/index
    sh = E.strike_for_delta(D, u, i, dte, short_d, "P")
    e = E.exp_from(D, i, dte)
    return [(1, "P", sh + upper_w * k, e), (-2, "P", sh, e), (1, "P", sh - (upper_w + skip) * k, e)]


def fly_diag(D, u, i, front=130, gap=30):
    """FLY 'fly + call diagonal' (also the 130-day structure): long 40d put, short two 30d puts, long one the same
    distance below; short 30d call in the same expiry; one long call `gap` days later at the strike that makes the
    whole position delta-neutral (searched)."""
    S = D[u][i]
    up = E.strike_for_delta(D, u, i, front, -0.40, "P")
    sh = E.strike_for_delta(D, u, i, front, -0.30, "P")
    if not up > sh:
        return None
    lo = sh - (up - sh)
    cs = E.strike_for_delta(D, u, i, front, 0.30, "C")
    ef, eb = E.exp_from(D, i, front), E.exp_from(D, i, front + gap)
    base_d = (E.delta(D, u, i, front, up, "P") - 2 * E.delta(D, u, i, front, sh, "P") + E.delta(D, u, i, front, lo, "P")
              - E.delta(D, u, i, front, cs, "C"))
    ks = S * np.exp(np.linspace(-0.05, 0.25, 601))
    d_back = E.delta(D, u, i, front + gap, ks, "C")
    kb = float(ks[int(np.argmin(np.abs(base_d + d_back)))])
    return [(1, "P", up, ef), (-2, "P", sh, ef), (1, "P", lo, ef), (-1, "C", cs, ef), (1, "C", kb, eb)]


def calendar(D, u, i, front=45, gap=30, d=-0.40, right="P"):
    k = E.strike_for_delta(D, u, i, front, d, right)
    return [(-1, right, k, E.exp_from(D, i, front)), (1, right, k, E.exp_from(D, i, front + gap))]
