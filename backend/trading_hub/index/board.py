"""One Index board (4 Dec redesign): every SPX/RUT candidate from every structure in one ranked list, on one score.

Sources (unchanged, called as they are): A14 put BWB (F1+F4, OD model on the fetched chain, with the 2009+ replay),
F49 tent (F2), and FLY's four scanners (F5/F6: fly + call diagonal, put BWB, put and call calendars; live chain when
fetched, else FLY's model chain). Each row is re-measured the same way so the structures compare:

- every row's legs are priced with the hub's risk model (risk/model.py) at the chain's mids and IVs;
- expected P&L and P(profit) at the planned exit come from a lognormal spread of the index at the legs' average IV
  (model, not validated), exit = day 14 or a week before the first expiry, whichever is sooner;
- history = the 2009+ replay of the same 1/-2/1 put shape in today's VIX/VIX3M band (model, checked against 36 days of
  recorded quotes for single-expiry puts; review/backtest),
  only for single-expiry put butterflies; other shapes show it as missing, and it counts at a quarter of its weight in the total (10 Dec, was the midpoint);
- fit = the structure's own gates (A14/F4 filters, FLY's filters) and the A13 position conflicts.

The score weights are a heuristic (settings: index.board.weights). Nothing here places orders.
Also per row: BWB legs read against the fitted smile (heuristic), a one-line "why not a BWB" when one is not on top,
and alerts when VIX/VIX3M has moved to a worse band since an open A14/F49 was entered.
"""
from __future__ import annotations

import contextlib
import math
import threading
from datetime import date, datetime, timedelta

from trading_hub.core import calendar as nyse
from trading_hub.core import clock, quotes
from trading_hub.risk import graph as G
from trading_hub.risk import model as M
from trading_hub.session.check import paused, watched

from . import a14, conflicts, f49
from . import service as S

chain_age = clock.chain_age   # stale = fetched before the current (or last) session opened: shown but not rated

SYMS = ("SPX", "RUT")
FAMILY = {"a14": "A14 put BWB", "f49": "F49 put fly", "fly": "Fly + call diagonal", "put_bwb": "Put BWB",
          "put_cal": "Put calendar", "call_cal": "Call calendar"}
GROUPS = {"a14": "a14", "f49": "f49", "fly": "fly", "put_bwb": "put_bwb", "put_cal": "cal", "call_cal": "cal"}
# From the 2009-26 Friday-entry backtest (docs/research/INDEX_BACKTESTS.md s4-5): fitted 2009-17, tested 2018-26. Theta ÷ max
# loss and history predict best; P(profit) predicted negatively, so it is shown but weighs nothing. Same for every family.
WEIGHTS = {"edge": 15, "pop": 0, "theta": 30, "history": 35, "fit": 20}
FRONT_MAX = 0.96  # A14 gate: VIX9D/VIX below this (held out of sample)
SKEW_WARN = 122   # A14 amber warning, not a block: SKEW UNDER this (the low tercile lost, INDEX_BACKTESTS.md s4)
NEUTRAL = 0.25  # a part we can't measure counts at a quarter of its weight (Bhavik, 10 Dec): 8.75 of 35, a modest +0.075%/day of history
FULL = {"edge": 0.30, "theta": 0.50, "history": 0.30}  # % of max loss per day that scores full marks
EXIT_DAYS = 14
PER_SOURCE = 12  # best rows kept from each scanner and ticker
_Z = [-4 + 8 * i / 80 for i in range(81)]
_W = [math.exp(-z * z / 2) for z in _Z]
_LAST: dict[str, dict] = {}  # row id -> priced trade, for the risk graph


def weights(settings: dict | None) -> dict:
    w = ((((settings or {}).get("index") or {}).get("board") or {}).get("weights")) or {}
    return {k: float(w.get(k, v)) for k, v in WEIGHTS.items()}


# ------------------------------------------------------------------ legs -> one priced trade
def _chain_leg(sb: dict | None, lg: dict) -> dict:
    """A14/F49 legs carry no price: the fetched chain's mid and IV for that contract (None when not quoted)."""
    row = next((r for r in (sb or {}).get("rows", []) if r["expiry"] == lg["expiry"] and r["strike"] == lg["strike"]
                and r["right"] == lg["right"]), None) if sb else None
    return {**lg, "mid": (row or {}).get("mid"), "iv": (row or {}).get("iv"), "bid": (row or {}).get("bid"),
            "ask": (row or {}).get("ask")}


def trade_of(rid: str, sym: str, spot: float | None, legs: list[dict]) -> dict:
    """A not-yet-opened trade at the mids: P&L 0 today, priced by the risk model like an open one."""
    out = []
    for lg in legs:
        iv = lg.get("iv")
        iv = iv / 100 if iv is not None and iv > 3 else iv  # FLY quotes IV in percent
        out.append({"qty": float(lg["qty"]), "strike": float(lg["strike"]), "right": lg["right"], "expiry": lg["expiry"],
                    "root": lg.get("tradingClass") or sym, "open_price": lg.get("mid"),
                    "mark": {"mid": lg.get("mid"), "iv": iv, "quote": "live"}})
    return {"id": rid, "name": rid, "underlying": sym, "account": "candidate", "spot": spot, "legs": out}


def measure(trade: dict, now: datetime, max_loss: float | None = None, rv: float | None = None) -> dict:
    """Uniform numbers for one candidate: exit day, expected P&L and P(profit) there, max loss, theta, all model.

    The index is spread at its 20-day realised vol (else 0.8 x the legs' IV, OD's fallback) and the legs repriced at
    their own IV: the edge is IV against realised movement. At IV for both the expected P&L would be about zero."""
    t = M.prep(trade, now)
    if not t["priced"]:
        return {"priced": False, "why": t["unpriced_why"]}
    left = (t["first_exp"] - now).total_seconds() / 86400
    h = max(1.0, min(EXIT_DAYS, left - 7)) if left > 8 else max(0.5, left / 2)
    at = now + timedelta(days=h)
    vols = [lg["vol"] for lg in t["legs"]]
    move_vol = rv if rv else 0.8 * sum(vols) / len(vols)
    sig = move_vol * math.sqrt(h / 365)
    s0 = t["spot"]
    pnl = [M.value(t, s0 * math.exp(sig * z - sig * sig / 2), at) - t["model0"] for z in _Z]
    tw = sum(_W)
    exp_pnl = sum(p * w for p, w in zip(pnl, _W)) / tw
    pop = sum(w for p, w in zip(pnl, _W) if p > 0) / tw
    # the larger of the scanner's figure and the model's worst at the first expiry over ±40%: a scanner's "max loss" can
    # be one leg group's floor (FLY's put floor) while the whole trade can lose more
    grid = [s0 * (0.6 + 0.8 * i / 160) for i in range(161)]
    model_ml = -min(M.value(t, s, t["first_exp"]) - t["model0"] for s in grid)
    max_loss = max(model_ml, max_loss) if max_loss is not None and math.isfinite(max_loss) else model_ml
    g = M.greeks(t, now)
    return {"priced": True, "exit_days": round(h, 1), "move_vol": move_vol, "move_basis": "RV20" if rv else "0.8 × IV (no RV20)", "exp_pnl": exp_pnl, "pop": pop, "max_loss": max(max_loss, 1.0),
            "theta": g["theta"], "delta_1pct": g["dollar_delta_1pct"], "vega": g["vega"],
            "cost": sum(lg["qty"] * M.MULT * lg["open_price"] for lg in t["legs"]),
            "first_exp": t["first_exp"].date().isoformat(), "dte": max(0, round(left))}


# ------------------------------------------------------------------ score
def _clip(x):
    return max(0.0, min(1.0, x))


def score(m: dict, hist_day: float | None, gates: list[dict], blocked: bool, w: dict) -> dict:
    """0-100 on the same scale for every structure. A part that can't be measured is shown as missing (never 0) and
    counts at a quarter of its weight in the total (10 Dec, was the midpoint), so missing data does not lift a row above a
    tested row with a modest edge."""
    ml = m["max_loss"]
    edge = 100 * m["exp_pnl"] / ml / m["exit_days"]
    theta = 100 * m["theta"] / ml
    ok_g = [g for g in gates if g.get("ok") is not None]
    fit = (sum(1 for g in ok_g if g["ok"]) / len(ok_g) if ok_g else 1.0) * (0.4 if blocked else 1.0)
    parts = {
        "edge": {"label": "Expected P&L per day held", "raw": edge, "unit": "% of max loss / day", "basis": "model",
                 "v": _clip(edge / FULL["edge"])},
        "pop": {"label": "P(profit) at exit", "raw": 100 * m["pop"], "unit": "%", "basis": "model",
                "v": _clip((m["pop"] - 0.40) / 0.45)},
        "theta": {"label": "Theta ÷ max loss", "raw": theta, "unit": "% / day", "basis": "model", "v": _clip(theta / FULL["theta"])},
        "history": {"label": "History in today's VIX band", "raw": hist_day, "unit": "% of risk / day since 2009",
                    "basis": "model, checked", "v": None if hist_day is None else _clip(hist_day / FULL["history"])},
        "fit": {"label": "Gates and position fit", "raw": 100 * fit, "unit": "% of gates pass", "basis": "rules", "v": fit},
    }
    # 9 Dec (Gemini audit, Grok): a part that can't be measured is shown as missing, but it is not re-weighted away. Spreading
    # its weight over the measured parts (the old way) scored an untested shape as if its history were as good as its model
    # parts: an untested calendar beat a tested BWB with the same model numbers and weak history (0.2) by ~21 points.
    # Counting it as 0 would punish the shape for a gap in our data instead. So a missing part counts at a quarter of
    # its weight (10 Dec: lowered from the midpoint, which credited an untested shape +0.15%/day and outranked every
    # tested BWB in a demo sample) and the row says so; when every row lacks it, the order is unchanged.
    full_w = sum(w.values()) or 1.0
    have = {k: p for k, p in parts.items() if p["v"] is not None}
    for k, p in parts.items():
        p["weight"] = w[k]
        p["out_of"] = round(100 * w[k] / full_w, 1)
        p["points"] = None if p["v"] is None else round(100 * w[k] / full_w * p["v"], 1)
        p["neutral"] = None if p["v"] is not None or not w[k] else round(100 * w[k] / full_w * NEUTRAL, 2)  # 8.75 of 35
    neutral = sum(p["neutral"] or 0.0 for p in parts.values())
    missing = [k for k, p in parts.items() if p["v"] is None and w[k]]
    return {"score": round(sum(p["points"] for p in have.values()) + neutral), "parts": parts,
            "measured_pct": round(100 * sum(w[k] for k in have) / full_w), "unmeasured": missing,
            "neutral_points": round(neutral, 1)}


# ------------------------------------------------------------------ rows from each scanner
def _bwb_hist(sym: str, spot: float, dte: int, upper: float, short: float, lower: float, D, V: dict | None = None) -> float | None:
    if D is None:
        return None
    c = {"sym": sym, "dte": dte, "upper": upper, "short": short, "lower": lower, "upper_pct": 100 * (upper / spot - 1)}
    try:
        a14.hist_scores([c], D, ivts=(V or {}).get("term"))
    except Exception:  # noqa: BLE001 - history is optional; shown as missing
        return None
    return c.get("hist_day")


def _gates_of(filters: dict | None) -> list[dict]:
    return [{"name": k, "ok": v.get("ok"), "value": v.get("value"), "rule": v.get("rule")} for k, v in (filters or {}).items()]


def _strikes(legs: list[dict]) -> str:
    puts = [lg for lg in legs if lg["right"] == "P"]
    calls = [lg for lg in legs if lg["right"] == "C"]
    s = " / ".join(f"{lg['strike']:g}" for lg in puts)
    if calls:
        s += (" + " if s else "") + "/".join(f"{lg['strike']:g}C" for lg in calls)
    return s


def _exp_label(legs: list[dict]) -> str:
    es = sorted({lg["expiry"] for lg in legs})
    fmt = lambda e: (lambda d: f"{d.day} {d:%b %y}")(datetime.strptime(e, "%Y%m%d"))  # noqa: E731  (day without zero-padding, portable)
    return " / ".join(fmt(e) for e in es)


def _last(store, sym):
    try:
        x = store.dseries(sym).dropna()
        return float(x.iloc[-1]) if len(x) else None
    except Exception:  # noqa: BLE001
        return None


def _a14_vol_gates(store, blob=None, V: dict | None = None) -> list[dict]:
    """Backtest gates for A14 (INDEX_BACKTESTS.md s5): VIX9D/VIX under 0.96 is a gate; SKEW under ~122 only warns
    (ok None: shown amber, not counted in fit). Missing data is shown as missing, never as a pass."""
    front, src, _, v = vol_ratio(store, blob, "VIX9D", "VIX", V)  # one source for both levels
    sk = _last(store, "SKEW")
    ok = None if front is None else front < FRONT_MAX
    return [{"name": "VIX9D/VIX", "ok": ok, "value": None if front is None else round(front, 3), "src": src,
             "rule": f"under {FRONT_MAX} (backtest 2009-26, held out of sample)" + ("" if front is not None else ": no VIX9D/VIX history"),
             "flips": f"VIX9D \u2264 ~{FRONT_MAX * v:.1f} (VIX {v:.2f})" if ok is False and v else None},
            {"name": "SKEW index", "ok": None, "only_warns": True, "warn": sk is not None and sk < SKEW_WARN, "value": sk,
             "rule": f"amber under {SKEW_WARN} (warning only, backtest 2009-26)" + ("" if sk is not None else ": no SKEW history")}]


# 27 Dec 2026: F49 loses after a scare that hasn't faded. In the 2009-26 model replay, trades opened with VIX under 70% of its highest close
# of 60 sessions made +1.5% (SPX) and +1.4% (RUT) a trade in 2018-26, the rest -2.5% and -1.8%; 65-75% and 40-90 sessions agree. Model
# prices, and the one of nine readings that held, so it warns and never blocks or sizes (docs/research/volatility-response.md).
SCARE_MAX = 0.70
SCARE_DAYS = 60


def scare_gate(store, V: dict | None = None, now: datetime | None = None) -> dict:
    """F49's "wait after a scare" warning: VIX now against its highest close of the last 60 sessions."""
    base = {"name": "VIX after a scare", "ok": None, "only_warns": True, "red": True}
    rule = f"red when VIX is {100 * SCARE_MAX:.0f}% or more of its highest close in {SCARE_DAYS} sessions (warning only, model test 2009-26)"
    try:
        x = store.dseries("VIX").dropna()
    except Exception:  # noqa: BLE001 - shown as missing
        x = []
    vix = (V or {}).get("vix")
    if len(x) < SCARE_DAYS:
        return {**base, "warn": False, "value": None, "rule": f"{rule}: only {len(x)} VIX closes stored"}
    last = x.iloc[-SCARE_DAYS:]
    newest = date.fromisoformat(str(last.index[-1])[:10])
    if nyse.trading_days_between(newest, clock.us_date(now)) > 2:      # the high of old closes says nothing about the last 60 sessions
        return {**base, "warn": False, "value": None, "rule": f"{rule}: not checked, the last stored VIX close is of {newest.day} {newest:%b}. Refresh the market data"}
    vix = float(last.iloc[-1]) if vix is None else float(vix)
    top, on = float(last.max()), last.idxmax()
    if vix >= top:
        return {**base, "warn": True, "value": 1.0, "rule": rule, "text": f"VIX {vix:.1f} is at its highest in {SCARE_DAYS} sessions. {SCARE_WHY}", "clears": round(SCARE_MAX * top, 1)}
    warn, day = vix / top >= SCARE_MAX, f"{on.day} {on:%b}"
    return {**base, "warn": warn, "value": round(vix / top, 2), "rule": rule, "clears": round(SCARE_MAX * top, 1),
            "text": (f"VIX {vix:.1f} is still {100 * vix / top:.0f}% of its high of {top:.1f} on {day} (clears under {SCARE_MAX * top:.1f}). {SCARE_WHY}" if warn
                     else f"VIX {vix:.1f} is {100 * vix / top:.0f}% of its high of {top:.1f} on {day}: the scare has faded.")}


SCARE_WHY = "This soon after a scare F49 lost on SPX and made nothing on RUT in the test."


def _not_known(g: dict) -> bool:
    """A gate that needs an answer and has none. SKEW and the scare warning only ever warn."""
    return g.get("ok") is None and not g.get("warn") and not g.get("only_warns")


TS_MAX = 0.90  # A14 and calendars: VIX/VIX3M below this (backtest 2009-26: they lose above it, INDEX_BACKTESTS.md s4, s6)
TS_HARD = 1.00  # F49, put BWB, fly + call diagonal: blocked only in backwardation (s6: no edge at 0.90-1.00, but no loss either)
TS_SOFT = ("f49", "put_bwb", "fly")  # amber and one size step down at TS_MAX..TS_HARD


def _close_pair(store, num: str, den: str):
    """num and den daily closes from the SAME date (the newest date both have). (num, den, date) or Nones."""
    try:
        a, b = store.dseries(num).dropna(), store.dseries(den).dropna()
    except Exception:  # noqa: BLE001
        return None, None, None
    idx = a.index.intersection(b.index)
    if not len(idx):
        return None, None, None
    d = idx[-1]
    return float(a[d]), float(b[d]), d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)[:10]


_PIN = threading.local()


@contextlib.contextmanager
def pinned(V: dict | None):
    """While a decision snapshot is built (snapshot.py), every vol_now() in this thread returns ITS reading, so a chain
    that lands mid-build can't give the FLY regime, a calendar gate or the board a second VIX (Gemini 12 Dec)."""
    prev = getattr(_PIN, "V", None)
    _PIN.V = V
    try:
        yield
    finally:
        _PIN.V = prev


def vol_now(store, blob=None, now: datetime | None = None) -> dict:
    """11 Dec 2026 (one verdict): THE VIX / VIX3M / VIX9D reading for today's decisions. Every gate, size, score band,
    readiness row, FLY regime, calendar rule and the header read this, so no two places can show two term structures.

    Live (levels fetched with the current session's index chain) when there is one; else the newest daily closes,
    with VIX and VIX3M from the same date (never a live VIX over yesterday's VIX3M). VIX9D/VIX follows the same rule:
    live only when the chain read VIX9D too, else the closes pair. Every field says its source and as-of."""
    pin = getattr(_PIN, "V", None)
    if pin:
        return dict(pin)
    if blob is None:
        from . import a14 as _a14
        try:
            blob = _a14.load_chain(store)
        except Exception:  # noqa: BLE001 - no meta table (tests' fake stores): closes only
            blob = None
    lv = live_vol(blob, now)
    out = {"vix": None, "vix3m": None, "vix9d": None, "term": None, "front": None, "src": None, "front_src": None,
           "asof": None, "front_asof": None, "said": None}
    if lv:
        out.update(vix=lv["vix"], vix3m=lv["vix3m"], term=lv["vix"] / lv["vix3m"], src="live", asof=lv["ts"], said=lv["said"])
        if lv.get("vix9d"):
            out.update(vix9d=lv["vix9d"], front=lv["vix9d"] / lv["vix"], front_src="live", front_asof=lv["ts"])
    else:
        v, v3, d = _close_pair(store, "VIX", "VIX3M")
        if v and v3:
            out.update(vix=v, vix3m=v3, term=v / v3, src="close", asof=d)
    if out["front"] is None:
        v9, v, d = _close_pair(store, "VIX9D", "VIX")
        if v9 and v:
            out.update(vix9d=v9, front=v9 / v, front_src="close", front_asof=d)
    return out


def _vol(store, blob, sym):
    """One level from vol_now: (value, 'live'|'close')."""
    V = vol_now(store, blob)
    key = {"VIX": "vix", "VIX3M": "vix3m", "VIX9D": "vix9d"}[sym]
    return V[key], (V["front_src"] if sym == "VIX9D" else V["src"]) or "close"


def _vol_chain_stale(blob, now: datetime | None = None) -> bool:
    ts = (blob or {}).get("ts")
    if not ts:   # an older blob with no fetch time: kept as before (the chain chip already says its age)
        return False
    return bool(chain_age(ts, now or datetime.now(clock.ET))["stale"])


def live_vol(blob, now: datetime | None = None) -> dict | None:
    """11 Dec: the chain's live VIX / VIX3M / VIX9D, with the time they were read. None when there is no chain, it is
    from before the current session, or VIX or VIX3M is missing. Read through vol_now, never on its own."""
    vol = {k: v for k, v in ((blob or {}).get("vol") or {}).items() if v and not _not_todays(blob, k)}
    if not vol.get("VIX") or not vol.get("VIX3M") or not (blob or {}).get("ts") or _vol_chain_stale(blob, now):
        return None
    return {"vix": float(vol["VIX"]), "vix3m": float(vol["VIX3M"]),
            "vix9d": float(vol["VIX9D"]) if vol.get("VIX9D") else None, "ts": blob["ts"], "said": _said(blob, now)}


def _not_todays(blob, sym: str) -> bool:
    """TWS gave this level only as a stored price while the market was open: it can be yesterday's, so no gate runs on it (BUG-172).
    After the bell a frozen price is the day's last one, and it stands."""
    kind = ((blob or {}).get("vol_kind") or {}).get(sym)
    if (kind != "close" and "frozen" not in str(kind)) or not blob.get("ts"):
        return False
    return kind == "close" or clock.session_phase(datetime.fromisoformat(blob["ts"])) in ("open", "last_hour")


def _said(blob, now: datetime | None = None) -> str:
    """"live" only when TWS called VIX and VIX3M live, the market is open and the reading is not old; else when it was read (BUG-172)."""
    now, kinds = clock.now_et(now), [((blob.get("vol_kind") or {}).get(k)) for k in ("VIX", "VIX3M")]
    if kinds == ["live", "live"] and clock.session_phase(now) in ("open", "last_hour") and not clock.quote_age(blob["ts"], now)["stale"]:
        return "live"
    t = datetime.fromisoformat(blob["ts"])
    at = f"read {(t.astimezone(clock.ET) if t.tzinfo else t):%H:%M} ET"
    return f"{at}, delayed" if "delayed" in kinds else at


def live_of(V: dict | None) -> dict | None:
    """vol_now in the shape readiness takes (`live=`): only the parts that are live, None when nothing is."""
    if not V or V.get("src") != "live":
        return None
    return {"vix": V["vix"], "vix3m": V["vix3m"], "vix9d": V["vix9d"] if V.get("front_src") == "live" else None,
            "ts": V["asof"]}


def vol_ratio(store, blob, num: str, den: str, V: dict | None = None):
    """VIX/VIX3M or VIX9D/VIX from vol_now: (ratio or None, 'live'|'close', num level, den level)."""
    V = V or vol_now(store, blob)
    if (num, den) == ("VIX", "VIX3M"):
        return V["term"], V["src"] or "close", V["vix"], V["vix3m"]
    if (num, den) == ("VIX9D", "VIX"):
        return V["front"], V["front_src"] or "close", V["vix9d"], V["vix"]
    raise ValueError(f"no vol ratio {num}/{den}")


def ts_gate_for(family: str, r: float | None, src: str, vix3m: float | None = None) -> dict:
    """VIX/VIX3M gate for one family. A14 and calendars: under 0.90. F49, put BWB, fly: amber (one size step down) at
    0.90-1.00, blocked at 1.00. `flips` names the VIX level that clears it (at today's VIX3M)."""
    soft = family in TS_SOFT
    where = "read with the quotes" if src == "live" else "last close"
    if r is None:
        return {"name": "VIX/VIX3M", "ok": None, "value": None, "family": family,
                "rule": "no VIX/VIX3M history", "flips": None}
    lim = TS_HARD if soft else TS_MAX
    ok = r < lim
    warn = soft and ok and r >= TS_MAX
    flips = None
    if vix3m and (not ok or warn):
        lvl = (TS_MAX if warn or not soft else TS_HARD) * vix3m
        flips = f"VIX \u2264 ~{lvl:.1f} (VIX3M {vix3m:.2f})"
    rule = (f"amber {TS_MAX}-{TS_HARD}: one size step down; blocks at {TS_HARD} (backtest 2009-26: no edge in the band, no loss)"
            if soft else f"under {TS_MAX} (backtest 2009-26: loses above it)")
    return {"name": "VIX/VIX3M", "ok": ok, "warn": warn, "step": 1 if warn else 0, "value": round(r, 3), "family": family, "src": src,
            "rule": f"{rule}; {where}", "flips": flips}


def _ts_gate(store, blob=None, family: str = "a14", V: dict | None = None) -> dict:
    r, src, _, v3 = vol_ratio(store, blob, "VIX", "VIX3M", V)
    return ts_gate_for(family, r, src, v3)


def rows_a14(st, blob, now, V: dict | None = None) -> list[dict]:
    store = S.store_of(st)
    J = S.journal(st)
    from . import pick
    stats = pick.a14_stats(J["rows"], S.trends(store))
    D = S.backtest_data(st)
    out = []
    for sym in SYMS:
        sb = (blob or {}).get("symbols", {}).get(sym)
        res = a14.scan(blob, rv=S.rv20(store), typical=pick.typical_hold(stats), symbols=(sym,), settings=st.settings)
        if "error" in res or not sb:
            continue
        cands = res["candidates"]
        a14.hist_scores(cands, D, ivts=(V or {}).get("term"))
        extra = _a14_vol_gates(store, blob, V)
        cands.sort(key=lambda c: -(c.get("exp_day") or -1e9))
        for c in cands[:PER_SOURCE]:
            out.append({"family": "a14", "sym": sym, "spot": sb["spot"], "legs": [_chain_leg(sb, lg) for lg in c["legs"]],
                        "rule": bool(c.get("rule")), "hist_day": c.get("hist_day"), "gates": _gates_of(c.get("filters")) + extra,
                        "max_loss": c.get("risk"), "source": "model", "src": c,
                        "notes": [f"Shorts {c.get('short_pct', 0):.1f}% below spot, wings {c['U']:g}/{c['L']:g}."]})
    return out


def rows_f49(st, blob, now, V: dict | None = None) -> list[dict]:
    store = S.store_of(st)
    D = S.backtest_data(st)
    res = f49.scan(blob, S.readiness_sizes(store), S.nav_min(st))
    scare = scare_gate(store, V)
    out = []
    for sym, v in res.items():
        sb = (blob or {}).get("symbols", {}).get(sym)
        for c in (v.get("cands") or [])[:PER_SOURCE]:
            gates = [{"name": "target reachable", "ok": bool(c.get("reach")), "value": c.get("target_usd"), "rule": "+7% target inside the tent"},
                     {"name": "quoted", "ok": bool(c.get("quoted")), "value": None, "rule": "every leg quoted on the chain"}, scare]
            out.append({"family": "f49", "sym": sym, "spot": sb["spot"] if sb else None,
                        "legs": [_chain_leg(sb, lg) for lg in c["legs"]], "rule": bool(c.get("rule")),
                        "hist_day": _bwb_hist(sym, sb["spot"], int(c["dte"]), c["upper"], c["short"], c["lower"], D, V) if sb else None,
                        "gates": gates, "max_loss": c.get("risk"), "source": "model", "src": c,
                        "notes": [f"Shorts {abs(c.get('below_pct', 0)):.1f}% below spot ({c.get('x')} straddles)."]})
    return out


def fly_strategies(settings: dict | None) -> tuple[str, ...]:
    """FLY's strategies the hub scans and fetches chains for: the paused ones (the calendars) are left out."""
    off = paused(settings)
    return tuple(k for k in ("fly", "put_bwb", "put_cal", "call_cal") if GROUPS[k] not in off)


def rows_fly(st, account, now, scope: str | None = None, V: dict | None = None) -> tuple[list[dict], dict]:
    from trading_hub.index.fly import engine as FE
    store = S.store_of(st)
    D = S.backtest_data(st)
    out, verdicts = [], {}
    try:
        ev = S._cached("fly_events", lambda: FE.market_events(store)[0])
    except Exception:  # noqa: BLE001
        ev = []
    for strat in fly_strategies(st.settings):
        try:
            r = FE.scan(strat, store, st.settings, account, st.extras.get("positions"), events=ev, scope=scope)
        except (LookupError, ValueError) as e:
            verdicts[strat] = {"status": "missing", "why": str(e)}
            continue
        vd0 = r.get("verdict") or {}
        # 13 Dec (sync audit #1): FLY's own yes / marginal / no rides with the board, so the snapshot's families and
        # cards, Session Check and the strategy map all read this one scan
        verdicts[strat] = {"status": r.get("status"), "headline": r.get("headline"), "why": r.get("why"),
                           "source": r.get("source"), "banners": r.get("banners"), "pick_id": r.get("pick_id"),
                           "decision": vd0.get("decision"), "label": vd0.get("label"),
                           "reasons": list(vd0.get("reasons") or [])[:3], "name": vd0.get("name")}
        for it in (r.get("items") or [])[:PER_SOURCE]:
            legs = it.get("legs") or []
            row = it.get("row") or {}
            hist = None
            puts = sorted((lg for lg in legs if lg["right"] == "P"), key=lambda lg: -lg["strike"])
            if strat == "put_bwb" and len(puts) == 3 and len({lg["expiry"] for lg in puts}) == 1:
                hist = _bwb_hist("SPX", r["spot"], int(puts[0].get("dte") or 0), puts[0]["strike"], puts[1]["strike"], puts[2]["strike"], D, V)
            fl = row.get("Filters_OK")
            gates = []
            if isinstance(fl, str) and "/" in fl:
                a, b = (int(x) for x in fl.split("/"))
                gates = [{"name": f"filter {i + 1}", "ok": i < a, "value": None, "rule": "FLY filter"} for i in range(b)]
            vd = r.get("verdict") or {}
            dec = vd.get("decision")
            gates.insert(0, {"name": "FLY verdict", "ok": None if dec in (None, "marginal") else dec == "yes",
                             "warn": dec == "marginal", "value": vd.get("label"),
                             "rule": f"FLY's own verdict for {r.get('label', strat)}: {vd.get('label') or 'none'}"})
            ml = row.get("Max_Loss_$")
            out.append({"family": strat, "sym": "SPX", "spot": r.get("spot"), "legs": legs, "rule": it.get("id") == r.get("pick_id"),
                        "hist_day": hist, "gates": gates, "max_loss": abs(ml) if isinstance(ml, (int, float)) else None,
                        "source": r.get("source") or "model", "src": {"id": it.get("id"), "fly_score": it.get("score"),
                                                                       "regime_fit": row.get("Regime_Fit")},
                        "blocked": bool(it.get("blocked")), "notes": [x for x in (it.get("reasons") or [])][:4],
                        "chain_ts": r.get("chain_ts")})
    return out, verdicts


# ------------------------------------------------------------------ the board
def _clash_label(st, scope: str | None) -> dict:
    """Whose positions the leg-clash check read, for the "checked: ..." label (SPX and RUT read the same cycle)."""
    chk = conflicts.position_check(st.extras.get("positions"), st.settings, scope, "SPX")
    return {"status": chk.status, "scope": chk.scope or ("all accounts" if scope is None else f"account {scope}"),
            "note": chk.note}


def build(st, account: str | None = None, now: datetime | None = None, V: dict | None = None) -> dict:
    """The ranked board. ``V`` is the snapshot's vol_now reading (trading_hub/snapshot.py), so every gate here is the
    same reading the header, Session and the Rule cards show."""
    now = clock.now_et(now)
    store = S.store_of(st)
    blob = a14.load_chain(store)
    V = V or vol_now(store, blob, now)
    acct = S.account_mode(st, account)
    scope = S.clash_scope(account)
    w = weights(st.settings)
    raw = rows_a14(st, blob, now, V) + rows_f49(st, blob, now, V)
    fly_rows, verdicts = rows_fly(st, acct, now, scope, V)
    raw += fly_rows
    rv = S.rv20(store)
    ts_r, ts_src, _, ts_v3 = vol_ratio(store, blob, "VIX", "VIX3M", V)
    idx_age = {sym: clock.quote_age(a14.sym_ts(blob, sym), now) for sym in SYMS}   # each index by its own fetch time
    rows, unpriced, rejected = [], [], []
    for i, r in enumerate(raw):
        rid = f"{r['family']}-{r['sym']}-{i}"
        trade = trade_of(rid, r["sym"], r["spot"], r["legs"])
        m = measure(trade, now, r.get("max_loss"), rv.get(r["sym"]))
        if not m["priced"]:
            unpriced.append({"id": rid, "family": r["family"], "why": m["why"]})
            continue
        bad = impossible(r["family"], r["legs"], m)
        if bad:  # 11 Dec: a bad quote is dropped before scoring, never ranked (a credit calendar with $1 max loss was #1)
            rejected.append({"id": rid, "family": r["family"], "kind": FAMILY[r["family"]], "sym": r["sym"],
                             "strikes": _strikes(r["legs"]), "expiry": _exp_label(r["legs"]), "why": bad})
            continue
        if r["family"] in ("a14", "f49"):
            S.decorate(st, [r["src"]], r["sym"], acct, scope)
            r["blocked"] = bool(r["src"].get("blocked"))
        r["gates"] = [ts_gate_for(r["family"], ts_r, ts_src, ts_v3)] + r["gates"]
        if r["family"] in ("a14", "f49"):
            age = idx_age[r["sym"]]
        elif r.get("source") == "live":
            age = clock.quote_age(r.get("chain_ts"), now)
        else:
            age = {"stale": True, "why": "FLY priced this from its model chain, not quotes: press Refresh", "short": "FLY model prices, no quotes"}
        sc = score(m, r.get("hist_day"), r["gates"], bool(r.get("blocked")), w)
        _LAST[rid] = trade
        rows.append({"id": rid, "family": r["family"], "group": GROUPS[r["family"]], "kind": FAMILY[r["family"]],
                     "sym": r["sym"], "strikes": _strikes(r["legs"]), "expiry": _exp_label(r["legs"]),
                     "first_exp": m["first_exp"], "dte": m["dte"], "cost": m["cost"], "max_loss": m["max_loss"],
                     "theta": m["theta"], "pop": m["pop"], "exp_pnl": m["exp_pnl"], "exit_days": m["exit_days"], "move_basis": m["move_basis"],
                     "delta_1pct": m["delta_1pct"], "vega": m["vega"],
                     # the same idea at the bid/ask, shown beside the mid; the score and gates above read the mid
                     "nat": {"why": age.get("short") or age["why"]} if age["stale"]
                     else quotes.at_fill(r["legs"], m["cost"], m["max_loss"], exp_pnl=m["exp_pnl"]), "gates": r["gates"], "rule": r["rule"],
                     "blocked": bool(r.get("blocked")), "conflicts": (r["src"] or {}).get("conflicts") or [],
                     "smsf": (r["src"] or {}).get("smsf"), "source": r["source"],
                     # A14/F49 are always priced off the fetched chain; a FLY family without a chain is synthetic
                     "price_source": "MODELLED" if r["family"] not in ("a14", "f49") and r["source"] != "live" else "STALE" if age["stale"] else "LIVE",
                     "chain_ts": a14.sym_ts(blob, r["sym"]) if r["family"] in ("a14", "f49") else r.get("chain_ts"), "notes": r.get("notes") or [],
                     "legs": [{k: lg.get(k) for k in ("qty", "right", "strike", "expiry", "tradingClass", "mid", "bid", "ask")} for lg in r["legs"]],
                     "value": leg_value((blob or {}).get("symbols", {}).get(r["sym"]), r["legs"]) if r["family"] in BWB else None,
                     **sc, "stale": age["stale"], "stale_why": age["why"], "stale_short": age.get("short")})
    rows.sort(key=lambda x: (x["stale"], -x["score"]))  # stale rows are shown, below the rated ones, unrated
    for k, x in enumerate(rows):
        x["rank"] = k + 1
    return {"status": "ok" if rows else "missing",
            "why": None if rows else "No candidates yet: fetch the chain (TWS) and load the Market history.",
            "rows": rows, "unpriced": unpriced, "rejected": rejected, "heat": heat(rows), "picks": picks(rows, paused(st.settings), watched(st.settings)), "verdicts": verdicts,
            "why_not_bwb": why_not_bwb(rows, unpriced, verdicts), "alerts": regime_alerts(st, S.backtest_data(st), V),
            "weights": w, "account": acct, "clash_check": _clash_label(st, scope), "chain_ts": a14.oldest_ts(blob),
            "context": context(st, blob, now, V), "vol": V,
            "basis": "Score weights from the 2009-26 backtest (fitted 2009-17, tested 2018-26): the score orders the "
                     "shortlist, the gates decide whether to trade (the #1 pick did no better than the average candidate out of "
                     "sample). Edge, P(profit), theta: model prices at the chain's mids and IVs. History: 2009+ replay "
                     "(model, checked), single-expiry put butterflies only."}


CAL = ("put_cal", "call_cal")


def impossible(family: str, legs: list[dict], m: dict) -> str | None:
    """A quote no market would give. Such a row is a data error, not an opportunity: it is dropped before scoring
    and listed with the reason (11 Dec: a 7425C/7425C call calendar priced at a $6,309 CREDIT with $1 max loss and 100%
    P(profit) was ranked #1). Calendars and diagonals bought for a debit can't be credits; nothing has ~$0 risk."""
    keys = [(str(lg.get("expiry") or ""), float(lg["strike"]), str(lg.get("right") or "")) for lg in legs if lg.get("strike") is not None]
    if len(set(keys)) != len(keys):
        return "two legs are the same contract (same expiry, strike and right): they cancel or repeat"
    cost = m.get("cost")
    if family in CAL and cost is not None and cost <= 0:
        return f"calendar priced as a credit ({cost:,.0f}): the back month's quote is below the front's, a bad quote"
    if (m.get("max_loss") or 0) <= 1.0:
        return "max loss about $0 at the first expiry: a leg's quote is wrong (no trade is risk-free)"
    if m.get("pop") is not None and m["pop"] >= 0.995 and (m.get("exp_pnl") or 0) > 0:
        return "P(profit) 100%: a leg's quote is wrong"
    if any(lg.get("mid") is not None and lg["mid"] < 0 for lg in legs):
        return "a leg's mid price is negative"
    return None


def heat(rows: list[dict]) -> dict:
    """Best score per structure-and-ticker (rows) and first expiry (columns)."""
    cols = sorted({r["first_exp"] for r in rows})
    keys = sorted({(r["family"], r["sym"]) for r in rows}, key=lambda k: (list(FAMILY).index(k[0]), k[1]))
    grid = []
    for fam, sym in keys:
        cells = []
        for e in cols:
            best = max((r for r in rows if r["family"] == fam and r["sym"] == sym and r["first_exp"] == e and not r.get("stale")),
                       key=lambda r: r["score"], default=None)
            cells.append({"score": best["score"], "id": best["id"]} if best else None)
        grid.append({"name": f"{FAMILY[fam]} · {sym}", "family": fam, "sym": sym, "cells": cells})
    return {"cols": cols, "rows": grid}


def picks(rows: list[dict], paused: tuple = (), watch: tuple = ()) -> list[dict]:
    """The top row of each group, for the cards above the list."""
    out = []
    for g, label in (("a14", "A14 put BWB"), ("f49", "F49 put fly"), ("fly", "Fly + call diagonal"), ("cal", "Calendars")):
        if g in paused:
            continue
        best = next((r for r in rows if r["group"] == g), None)
        if not best:
            out.append({"group": g, "label": label, "id": None, "verdict": "No candidate"})
            continue
        bad = [x["name"] for x in best["gates"] if x.get("ok") is False]
        unknown = [x["name"] for x in best["gates"] if _not_known(x)]
        checked = any(x.get("ok") is not None for x in best["gates"])
        if best.get("stale"):
            tone, verdict = "a", f"Not rated: {best.get('stale_short') or best['stale_why']}"
        elif best["blocked"]:
            tone, verdict = "r", "Blocked by an open position"
        elif bad:
            tone, verdict = "r", f"Gate fails: {bad[0]}"
        elif not checked or unknown:
            tone, verdict = "a", f"Gates not all known: {unknown[0] if unknown else 'none checked'}"
        elif any(x.get("step") for x in best["gates"]):
            g = next(x for x in best["gates"] if x.get("step"))
            tone, verdict = "a", f"Score {best['score']} · {g['name']} {g['value']}: one size down"
        elif any(x["name"] == "VIX after a scare" and x.get("warn") for x in best["gates"]):
            tone, verdict = "r", f"Score {best['score']} \u00b7 gates pass, but VIX is still near its scare high"
        else:
            tone, verdict = "g", f"Score {best['score']} · gates pass"
        if g in watch:
            tone, verdict = "n", f"Watch only · {verdict[0].lower()}{verdict[1:]}"
        out.append({"group": g, "label": label, "id": best["id"], "what": f"{best['sym']} {best['strikes']}",
                    "score": None if best.get("stale") else best["score"], "tone": tone, "verdict": verdict})
    return out


def context(st, blob, now, V: dict | None = None) -> dict:
    store = S.store_of(st)
    out: dict = {"symbols": {}}
    for sym in SYMS:
        sb = (blob or {}).get("symbols", {}).get(sym)
        if not sb:
            out["symbols"][sym] = None
            continue
        atm = [r for r in sb["rows"] if r.get("iv") and abs(r["strike"] / sb["spot"] - 1) < 0.01]
        iv = sum(r["iv"] for r in atm) / len(atm) if atm else None
        out["symbols"][sym] = {"spot": sb["spot"], "iv": iv,
                               "week_sd": sb["spot"] * iv * math.sqrt(7 / 365) if iv else None}
    V = V or vol_now(store, blob, now)
    out.update(vix=V["vix"], vix_src=V["src"], vix3m=V["vix3m"], vix9d=V["vix9d"], term=V["term"], vol_asof=V["asof"])
    ts = a14.oldest_ts(blob)
    out["chain_ts"] = ts
    age = (now - datetime.fromisoformat(ts)).total_seconds() / 60 if ts else None
    out["chain_age_min"] = None if age is None else round(age, 1)
    old = clock.quote_age(ts, now)
    out["chain_behind"] = bool(clock.session_phase(now) in ("open", "last_hour") and old["stale"])
    out["chain_behind_why"] = old["why"] if out["chain_behind"] else None
    out["iv_pct"] = {sym: iv_percentile(store, src) for sym, src in (("SPX", "VIX"), ("RUT", "RVX"))}
    out["sizes"] = S.readiness_sizes(store)
    try:
        from trading_hub.index.fly import engine as FE
        ev = S._cached("fly_events", lambda: FE.market_events(store)[0])
        today = clock.us_date(now)
        out["events"] = [e for e in ev if 0 <= (datetime.fromisoformat(e["date"]).date() - today).days <= 21][:4]
    except Exception:  # noqa: BLE001
        out["events"] = None
    out["entry_day"] = a14.rules.entry_day(clock.us_date(now))
    return out


def iv_percentile(store, symbol: str, days: int = 252) -> dict | None:
    """IV percentile: share of the last year's closes of the vol index below today's (VIX for SPX, RVX for RUT).
    Percentile, not IV rank: one spike can pin the min-max rank low for a year. None when under 120 days are loaded."""
    try:
        s = store.dseries(symbol)
    except Exception:  # noqa: BLE001
        return None
    s = s.iloc[-days:]
    if len(s) < 120:
        return None
    now = float(s.iloc[-1])
    hist = s.iloc[:-1]
    return {"pct": round(100 * float((hist < now).mean())), "iv": now, "days": len(hist), "source": symbol,
            "rank": round(100 * (now - float(hist.min())) / (float(hist.max()) - float(hist.min())))
            if float(hist.max()) > float(hist.min()) else None}


def graph(rid: str, now: datetime | None = None) -> dict:
    """The 5-step risk graph of one board row (last board build)."""
    t = _LAST.get(rid)
    if t is None:
        return {"status": "missing", "why": "That candidate is no longer on the board: reload the list."}
    return G.trade_graph(t, clock.now_et(now), rng=None, follow=True)


# ------------------------------------------------------------------ 4 Dec additions (from the Gemini fact-check)
BWB = ("a14", "f49", "put_bwb")
RICH_PTS = 0.5  # vol points off the fitted smile before a leg is called rich or cheap (heuristic)
BAND_ORDER = ("steep", "normal", "flat", "backwardation")


def _fit_at(sm: dict, k: float) -> float | None:
    """The smile's IV at k from a quadratic in log-moneyness through the 8 nearest OTM quotes, k's own quote left out
    and the worst-fitting neighbour dropped once."""
    import numpy as np
    ks, ivs = np.asarray(sm["ks"], float), np.asarray(sm["ivs"], float)
    keep = np.abs(ks - k) > 1e-9
    ks, ivs = ks[keep], ivs[keep]
    if len(ks) < 5:
        return None
    near = np.argsort(np.abs(ks - k))[:8]
    x, y = np.log(ks[near] / sm["F"]), ivs[near]
    if np.ptp(x) == 0:
        return None
    c = np.polyfit(x, y, 2)
    res = np.abs(y - np.polyval(c, x))
    if res.max() > 2 * RICH_PTS / 100 and len(x) > 5:  # one bad neighbour quote must not bend the fit
        keep = res < res.max()
        c = np.polyfit(x[keep], y[keep], 2)
    return float(np.polyval(c, math.log(k / sm["F"])))


def leg_value(sb: dict | None, legs: list[dict]) -> dict:
    """Each leg's IV against the smile fitted through its neighbours (vol points). Selling rich and buying cheap
    is the good side. Heuristic: a mispricing read, not a backtested edge."""
    if not sb:
        return {"status": "missing", "why": "no fetched chain for this ticker"}
    sms = a14.smiles(sb)
    out = []
    for lg in legs:
        sm = sms.get(lg["expiry"])
        # always the fetched chain's own quote, so the leg and the smile come from the same snapshot
        # (FLY rows may carry IVs from FLY's model chain, which can't be compared with live quotes)
        row = next((r for r in sb["rows"] if r["expiry"] == lg["expiry"] and r["strike"] == lg["strike"]
                    and r["right"] == lg["right"]), None)
        iv = (row or {}).get("iv")
        fit = _fit_at(sm, float(lg["strike"])) if sm else None
        if iv is None or fit is None:
            out.append({"strike": lg["strike"], "right": lg["right"], "qty": lg["qty"], "diff": None, "tag": None,
                        "why": "not on the fetched chain" if iv is None else "too few strikes to fit the smile"})
            continue
        d = 100 * (iv - fit)
        tag = "rich" if d > RICH_PTS else "cheap" if d < -RICH_PTS else "fair"
        good = None if tag == "fair" else (tag == "rich") == (lg["qty"] < 0)
        out.append({"strike": lg["strike"], "right": lg["right"], "qty": lg["qty"], "iv": round(100 * iv, 2),
                    "fit": round(100 * fit, 2), "diff": round(d, 2), "tag": tag, "good": good})
    net = [x["diff"] * (-1 if x["qty"] > 0 else 1) * abs(x["qty"]) for x in out if x["diff"] is not None]
    return {"status": "ok" if net else "missing", "legs": out, "net_pts": round(sum(net), 2) if net else None,
            "basis": "heuristic: leg IV minus the smile fitted through its neighbours; + means you sell rich / buy cheap",
            "why": None if net else "no leg could be compared to the smile"}


def why_not_bwb(rows: list[dict], unpriced: list[dict], verdicts: dict) -> str | None:
    """One line when the top pick is not a put BWB/fly: the best BWB's gap and its weakest part, or why there is none."""
    rows = [r for r in rows if not r.get("stale")]
    if not rows or rows[0]["family"] in BWB:
        return None
    top = rows[0]
    best = next((r for r in rows if r["family"] in BWB), None)
    if best is None:
        why = [u["why"] for u in unpriced if u["family"] in BWB][:1] or \
              [v.get("why") or v.get("headline") for k, v in verdicts.items() if k == "put_bwb" and (v.get("why") or v.get("headline"))]
        return f"No BWB today: {why[0] if why else 'no scanner produced a BWB candidate'}."
    bad = [g["name"] for g in best["gates"] if g.get("ok") is False]
    lost = sorted(((p["out_of"] - p["points"], p["label"]) for p in best["parts"].values() if p.get("points") is not None), reverse=True)
    reason = "blocked by an open position" if best["blocked"] else f"gate fails: {bad[0]}" if bad else \
        (f"weakest on {lost[0][1].lower()}" if lost else "lower score")
    return (f"Not a BWB today: the best one ({best['kind']} {best['sym']} {best['strikes']}) scores {best['score']} "
            f"vs {top['score']} for the {top['kind']}; {reason}.")


def regime_alerts(st, D, V: dict | None = None) -> dict:
    """Open A14/F49 trades whose VIX/VIX3M band has turned worse since entry (journal entry ratio vs today's)."""
    from trading_hub.review import backtest as BT
    if D is None:
        return {"status": "missing", "why": "Index history not loaded (Market).", "alerts": []}
    now_v = float((V or {}).get("term") or D["vix"][-1] / D["vix3m"][-1])
    band = BT.ivts_band(now_v)
    J = S.journal(st)
    if J.get("status") == "error":
        return {"status": "missing", "why": J.get("why"), "alerts": [], "band": band["band"], "ivts": now_v}
    out = []
    for r in J["rows"]:
        if not r.get("open") or r.get("strategy") not in ("A14", "F49") or r.get("ivts") is None:
            continue
        b0 = BT.ivts_band(float(r["ivts"]))
        if b0["band"] in BAND_ORDER and band["band"] in BAND_ORDER and BAND_ORDER.index(band["band"]) > BAND_ORDER.index(b0["band"]):
            out.append({"name": r.get("name"), "strategy": r["strategy"], "ticker": r.get("ticker"), "entry": r.get("entry_us"),
                        "from": b0["label"], "to": band["label"], "ivts0": round(float(r["ivts"]), 3), "ivts": round(now_v, 3),
                        "what": band["a14"]})
    return {"status": "ok", "alerts": out, "band": band["band"], "label": band["label"], "ivts": round(now_v, 3),
            "basis": "VIX/VIX3M bands (one scale for the app); the band meanings are from the 2009+ replay (model)"}
