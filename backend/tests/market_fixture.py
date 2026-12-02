"""Deterministic synthetic market history for the C4 golden tests (no network, no real data).

The same generator feeds the old apps' code (ref script gen_c4_goldens.py) and ours, so goldens
compare like with like. Pure Python PRNG: identical on every platform.
"""
from __future__ import annotations

import math
import random
from datetime import date, timedelta

START, END = date(2008, 1, 2), date(2026, 11, 27)
ETFS = ["SPY", "RSP", "ES=F", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLC", "XLY", "XLI", "XLV", "XLP", "XLE", "XLU", "XLRE",
        "XLB", "SMH", "XHB", "HYG", "TLT", "WOOD", "GLD", "EEM", "AGG", "IEF", "^GSPC", "^RUT", "^NDX", "^DJI"]
VOLS = ["VIX9D", "VIX", "VIX3M", "VIX6M", "VIX1Y", "VVIX", "RVX", "SKEW", "VXN"]


def days():
    d, out = START, []
    while d <= END:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def generate(seed: int = 7) -> dict:
    """{'bars': {sym: [(date, o, h, l, c, v)]}, 'index': {sym: [(date, close)]}}"""
    rnd = random.Random(seed)
    ds = days()
    n = len(ds)
    # a vol regime path drives everything
    vix, vix_path = 18.0, []
    for _ in range(n):
        vix = max(9.0, vix + 0.08 * (18 - vix) + rnd.gauss(0, 1.3) + (12 if rnd.random() < 0.004 else 0))
        vix_path.append(vix)
    mkt = []
    for i in range(n):
        mkt.append(rnd.gauss(0.0004, vix_path[i] / 100 / math.sqrt(252)))
    bars = {}
    for k, sym in enumerate(ETFS):
        beta = 0.4 + (k % 7) * 0.2
        px = 50.0 + 10 * k if not sym.startswith("^") else {"^GSPC": 1400.0, "^RUT": 700.0, "^NDX": 1800.0, "^DJI": 12000.0}[sym]
        if sym == "SPY":
            beta = 1.0
        rows = []
        for i, d in enumerate(ds):
            r = beta * mkt[i] + rnd.gauss(0, 0.004)
            o = px * (1 + rnd.gauss(0, 0.002))
            px = px * math.exp(r)
            hi, lo = max(o, px) * (1 + abs(rnd.gauss(0, 0.004))), min(o, px) * (1 - abs(rnd.gauss(0, 0.004)))
            v = 1e6 * (1 + k) * (1 + abs(rnd.gauss(0, 0.3))) * (1 + vix_path[i] / 30)
            rows.append((d, round(o, 4), round(hi, 4), round(lo, 4), round(px, 4), round(v)))
        bars[sym] = rows
    index = {"SPX": [(d, c) for d, _o, _h, _l, c, _v in bars["^GSPC"]], "RUT": [(d, c) for d, _o, _h, _l, c, _v in bars["^RUT"]]}
    mult = {"VIX9D": 0.95, "VIX": 1.0, "VIX3M": 1.07, "VIX6M": 1.12, "VIX1Y": 1.16, "VVIX": 5.2, "RVX": 1.2, "SKEW": 7.0, "VXN": 1.15}
    for sym in VOLS:
        rows = []
        for i, d in enumerate(ds):
            base = vix_path[i]
            if sym in ("VIX9D", "VIX3M", "VIX6M", "VIX1Y"):
                pull = {"VIX9D": 1.15, "VIX3M": 0.85, "VIX6M": 0.75, "VIX1Y": 0.7}[sym]
                v = 18 + (base - 18) * pull
                v *= mult[sym] / (1.0 if sym == "VIX9D" else 1.0)
            elif sym == "SKEW":
                v = 120 + 10 * math.sin(i / 50) + rnd.gauss(0, 3)
            else:
                v = base * mult[sym]
            rows.append((d, round(v * (1 + rnd.gauss(0, 0.01)), 2)))
        index[sym] = rows
    index["SPX.IV30"] = [(d, round(vix_path[i] / 100 * 0.92, 4)) for i, d in enumerate(ds)][-600:]
    return {"bars": bars, "index": index}


def adj_rows(sym, rows):
    """`SYM|adj` copies: bond ETFs drift up 0.01%/day relative to raw (distributions)."""
    f = 1.0001 if sym in ("HYG", "TLT", "AGG", "IEF") else 1.0
    out, m = [], 1.0
    for d, o, h, lo, c, v in reversed(rows):
        out.append((sym + "|adj", d, o / m, h / m, lo / m, c / m, v))
        m *= f
    return list(reversed(out))


def chain(spot=6000.0, today=date(2026, 11, 27), seed=3):
    """Synthetic SPX quotes: BS prices on a skewed smile, bid/ask +-1%."""
    from trading_hub.core.pricing import bs_price
    rnd = random.Random(seed)
    rows = []
    for dte in (7, 14, 21, 35, 49, 63, 91, 126):
        e = (today + timedelta(days=dte)).strftime("%Y%m%d")
        t = dte / 365
        fwd = spot * (1 + 0.003 * t)
        for k in range(int(spot * 0.8) // 25 * 25, int(spot * 1.15), 25):
            for right in ("C", "P"):
                m = math.log(k / fwd)
                iv = 0.16 - 0.25 * m + 0.6 * m * m + 0.01 * math.sqrt(t)
                p = bs_price(fwd, k, t, 0.0, 0.0, iv, right)
                if p < 0.05:
                    continue
                sp = max(0.05, p * 0.01 * (1 + rnd.random()))
                bid, ask = round(max(p - sp, 0), 2), round(p + sp, 2)
                rows.append({"expiry": e, "dte": dte, "strike": float(k), "right": right, "bid": bid, "ask": ask,
                             "mid": (bid + ask) / 2, "ib_iv": iv, "gamma": None, "vega": None, "theta": None})
    return rows


def load_store(store, data=None):
    data = data or generate()
    for sym, rows in data["bars"].items():
        store.put_bars([(sym, *r) for r in rows])
        store.put_bars(adj_rows(sym, rows))
    for sym, rows in data["index"].items():
        store.put_index([(sym, d, c) for d, c in rows])
    return data
