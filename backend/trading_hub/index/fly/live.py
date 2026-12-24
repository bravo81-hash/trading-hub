"""The FLY engine's TWS chain: the expiries and strike windows each FLY scan needs, on the shared read-only
connection (client 50). from: FLY ib_live.py (closest_expiry, estimate_strike_window, row greeks).

Rows keep IBKR's model greeks when TWS sends them (`source` ib_mdt1 live, ib_mdt2 frozen, ...); otherwise
the IV comes from the mid with Black-Scholes and the row is labelled `model`, as FLY did. A contract with
no usable price is dropped, never priced at zero.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime

import pandas as pd

from trading_hub.core import clock
from trading_hub.core.pricing import bs_greeks, implied_vol, strike_for_delta

from . import strategies as S
from .market import is_monthly_expiry

META_KEY = "fly_chain:{}"


# from: FLY ib_live.py:672
def closest_expiry(exp_map: dict, target_dte: int, prefer_monthly: bool = True) -> tuple[str, dict]:
    def key(exp):
        info = exp_map[exp]
        dist = abs(info["dte"] - target_dte)
        penalty = 0
        tc = (info.get("tradingClass") or "").upper()
        monthly = bool(info.get("monthly"))
        if prefer_monthly:
            if not monthly:
                penalty += 16
            elif tc != "SPX":
                penalty += 8
        return (dist + penalty, 0 if (monthly and tc == "SPX") else 1, dist)

    best = min(exp_map.keys(), key=key)
    return best, exp_map[best]


# from: FLY ib_live.py:706
def strike_window(spot: float, vix: float, dte: int, right: str, r: float, q: float, chain_strikes: list,
                  max_skip: int = 50, pad: int = 50, band_pct: float = 0.12, step: int = 25,
                  max_strikes: int = 80, include_above_spot: bool = False) -> list[float]:
    right = right.upper()[0]
    sigma = max(float(vix), 10.0) / 100.0
    if right == "P":
        k40 = strike_for_delta(spot, dte, -0.40, sigma, r, q, "P", step)
        k30 = strike_for_delta(spot, dte, -0.30, sigma, r, q, "P", step)
        width = abs(k40 - k30)
        lo, hi = min(k30, k40) - width - max_skip - pad, max(k30, k40) + pad
        hi, lo = min(hi, spot * 1.02), max(lo, spot * (1 - band_pct))
        if include_above_spot:
            hi = max(hi, spot * 1.08)
    else:
        ks = [strike_for_delta(spot, dte, d, sigma, r, q, "C", step) for d in (0.30, 0.20, 0.45)]
        lo, hi = max(min(ks) - pad, spot * 0.97), min(max(ks) + pad, spot * (1 + band_pct))

    def grid(st: int) -> list[float]:
        return [float(k) for k in range(int(math.floor(lo / st) * st), int(math.ceil(hi / st) * st) + st, st)]

    strikes = grid(step)
    for coarser in (s for s in (50, 100) if s > step):
        if len(strikes) > max_strikes:
            strikes = grid(coarser)
    listed = {float(k) for k in chain_strikes or []}
    return [k for k in strikes if k in listed] if listed else strikes


def exp_map_of(params: dict, today: date, lo: int = 1, hi: int = 260) -> dict:
    """{settle expiry: {dte, monthly, tradingClass, strikes, ib_expiry}} from TwsChain.option_params_for."""
    out = {}
    for e, (cls, strikes, ib_e) in params.items():
        dte = (datetime.strptime(e, "%Y%m%d").date() - today).days
        if lo <= dte <= hi:
            out[e] = {"dte": dte, "monthly": is_monthly_expiry(e, cls) or (cls == "SPX"), "tradingClass": cls,
                      "strikes": strikes, "ib_expiry": ib_e}
    return out


def plan(strategy: str, exp_map: dict, settings: dict, account_mode: str) -> tuple[dict, list, list[str]]:
    """({expiry: {"P","C"}}, fly pairs [(front, back)], notes) for one strategy."""
    need: dict = {}
    notes: list[str] = []
    pairs = []
    if strategy == S.FLY:
        for f_t, b_t in settings["dte_pairs"]:
            f, _ = closest_expiry(exp_map, f_t, settings.get("prefer_monthly", True))
            b, _ = closest_expiry(exp_map, b_t, settings.get("prefer_monthly", True))
            if f == b:
                notes.append(f"Skipped {f_t}/{b_t}: both resolved to {f}.")
                continue
            pairs.append((f, b))
            need.setdefault(f, set()).update({"P", "C"})
            need.setdefault(b, set()).update({"C", "P"} if account_mode == "SMSF" else {"C"})
        return need, sorted(set(pairs)), notes
    exps = sorted((S.Expiry(e, int(i["dte"]), "monthly" if i["monthly"] else "weekly", i["tradingClass"])
                   for e, i in exp_map.items()), key=lambda e: e.dte)
    rights = {"P"} if strategy in (S.PUT_BWB, S.PUT_CAL) else {"C"}
    for e in S.needed_expiries(strategy, exps, settings):
        need[e.exp] = set(rights)
    return need, [], notes


def row_of(q: dict, expiry: str, cls: str, spot: float, dte: int, r: float, rate_q: float) -> dict | None:
    """One FLY chain row from a TwsChain quote."""
    mid = q.get("mid")
    if mid is None or mid <= 0:
        return None
    k, right = float(q["strike"]), q["right"]
    if q.get("delta") is not None and q.get("ib_iv"):
        iv = float(q["ib_iv"])
        d, th, v, g = q["delta"], q.get("theta") or 0.0, q.get("vega") or 0.0, q.get("gamma") or 0.0
        source = f"ib_mdt{q.get('mdt') or 2}"
    else:
        T = max(dte, 0) / 365.0
        iv = implied_vol(mid, spot, k, T, r, rate_q, right)
        if iv is None:
            return None
        gg = bs_greeks(spot, k, T, r, rate_q, iv, right)
        d, th, v, g = gg["delta"], gg["theta"], gg["vega"], gg["gamma"]
        source = "model"
    return {"conId": int(q.get("con_id") or 0), "expiry": expiry, "tradingClass": q.get("trading_class") or cls,
            "exchange": "CBOE", "strike": k, "right": right, "bid": q["bid"] if q.get("bid") is not None else mid,
            "ask": q["ask"] if q.get("ask") is not None else mid, "mid": float(mid), "delta": float(d), "theta": float(th),
            "vega": float(v), "gamma": float(g), "iv": float(iv if iv > 2.0 else iv * 100.0), "dte": dte, "source": source, "mdt": q.get("mdt")}


async def fetch(chain, strategy: str, settings: dict, account_mode: str, vix: float, now: datetime | None = None) -> dict:
    """{ts, strategy, account_mode, spot, pairs, chains: {"P|expiry": rows}, exp: {expiry: info}, notes}."""
    now = clock.now_et(now)
    today = clock.us_date(now)
    spot, params = await chain.option_params_for("SPX")
    if not spot:
        raise RuntimeError("SPX: no index price from TWS")
    exp_map = exp_map_of(params, today)
    if not exp_map:
        raise RuntimeError("SPX: TWS listed no option expiries")
    need, pairs, notes = plan(strategy, exp_map, settings, account_mode)
    pr = settings.get("pricing") or {}
    r, rq = float(pr.get("r", 0.04)), float(pr.get("q", 0.013))
    step = int(settings.get("strike_multiple") or 25)
    skips = [int(x) for x in settings.get("bwb_skips") or [50]]
    grid = []
    for e, rights in need.items():
        info = exp_map[e]
        for rt in rights:
            above = rt == "P" and (account_mode == "SMSF" or strategy != S.FLY)
            for k in strike_window(spot, vix, info["dte"], rt, r, rq, info["strikes"], max_skip=max(skips),
                                   step=step, include_above_spot=above):
                grid.append((info["ib_expiry"], k, rt, info["tradingClass"]))
    quotes = await chain.quotes("SPX", grid)
    back = {i["ib_expiry"]: e for e, i in exp_map.items()}
    chains: dict = {}
    for q in quotes:
        e = back.get(q["expiry"], q["expiry"])
        info = exp_map.get(e)
        if not info:
            continue
        row = row_of(q, e, info["tradingClass"], spot, info["dte"], r, rq)
        if row:
            chains.setdefault(f"{q['right']}|{e}", []).append(row)
    for e, rights in need.items():
        for rt in rights:
            if not chains.get(f"{rt}|{e}"):
                notes.append(f"No {rt} quotes for {e}; skipped.")
    return {"ts": now.isoformat(timespec="seconds"), "strategy": strategy, "account_mode": account_mode, "spot": spot,
            "pairs": pairs, "chains": chains, "notes": notes,
            "exp": {e: {k: v for k, v in exp_map[e].items() if k != "strikes"} for e in need}}


def save(store, blob: dict) -> None:
    store.set_meta(META_KEY.format(f"{blob['strategy']}:{blob['account_mode']}"), json.dumps(blob))
    store.set_meta(f"fly_chain_ts:{blob['strategy']}:{blob['account_mode']}", str(blob.get("ts") or ""))  # decision snapshot key


def load(store, strategy: str, account_mode: str) -> dict | None:
    raw = store.get_meta(META_KEY.format(f"{strategy}:{account_mode}"))
    return json.loads(raw) if raw else None


def frame(blob: dict, right: str, expiry: str) -> pd.DataFrame:
    rows = (blob.get("chains") or {}).get(f"{right}|{expiry}") or []
    return pd.DataFrame(rows).sort_values("strike").reset_index(drop=True) if rows else pd.DataFrame()
