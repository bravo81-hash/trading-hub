"""E1 term structure, E2 SPX/RUT surface recorder (15:40 ET), E3 skew & IV, E4 expected moves.

The recorder and expected moves read option quotes through the ONE read-only TWS connection
(core.tws, client 50): market-data and contract-detail requests only, no connection of their own.
Vol values returned to the UI are in vol points (15.2 = 15.2%).
"""
from __future__ import annotations

import json
import logging
import math
from datetime import date, datetime, time, timedelta, timezone

import numpy as np
import pandas as pd

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.core import pricing
from trading_hub.core.volmath import interp_by_delta, interp_total_variance, percentile, zscore
from trading_hub.sources.cboe import CBOE_TENORS

ET = clock.ET
log = logging.getLogger(__name__)
LOOKBACK = 252
TENORS = [7, 14, 21, 30, 45, 60, 90, 120, 180]
RECORD_AT = time(15, 40)  # ET, OD config.json record.time_et


def record_window(d: date) -> tuple[time, time]:
    """From 20 minutes before the close to 15 after it: 15:40 to 16:15 ET, 12:40 to 13:15 on an early close."""
    close = datetime.combine(d, nyse.close_time(d) or nyse.RTH_CLOSE)
    return (close - timedelta(minutes=20)).time(), (close + timedelta(minutes=15)).time()
SYMBOLS = {"SPX": {"exchange": "CBOE", "trading_class": "SPXW", "step": 5},
           "RUT": {"exchange": "RUSSELL", "trading_class": "RUTW", "step": 5}}
REC = {"all_expiries_to_dte": 21, "fridays_to_dte": 75, "monthlies_to_dte": 200}


# ------------------------------------------------------------------ helpers (OD analytics.py)
def _hist(s, n):  # from: OD desk/analytics.py:23
    s = s.dropna()
    return [{"d": d, "v": round(float(v), 4)} for d, v in s.iloc[-n:].items()]


def _z(s, n=LOOKBACK):  # from: OD desk/analytics.py:28
    s = s.dropna()
    if len(s) < 30:
        return None, None
    window = s.iloc[-n - 1:-1]
    v = float(s.iloc[-1])
    return zscore(window.tolist(), v), percentile(s.iloc[-n:].tolist(), v)


def _r(v):  # from: OD desk/analytics.py:441
    return None if v is None else round(v * 100, 2)


# ------------------------------------------------------------------ E1
# from: OD desk/analytics.py:38
def term_structure(store) -> dict:
    df = store.cboe_curve_frame()
    if df.empty:
        return {"error": "No CBOE history yet."}
    last = df.index[-1]
    rows = []
    for lag, label in ((0, "Today"), (5, "1 week ago"), (21, "1 month ago")):
        if len(df) <= lag:
            continue
        r = df.iloc[-1 - lag]
        rows.append({"label": label, "date": df.index[-1 - lag],
                     "points": [{"tenor": t, "name": n, "v": None if pd.isna(r.get(n)) else round(float(r[n]), 2)} for n, t in CBOE_TENORS]})
    spreads = {}
    for a, b, label in (("VIX9D", "VIX", "VIX − VIX9D (30d vs 9d)"), ("VIX", "VIX3M", "VIX3M − VIX (93d vs 30d)"), ("VIX3M", "VIX6M", "VIX6M − VIX3M")):
        s = (df[b] - df[a]).dropna()
        if not len(s):
            continue
        z, pct = _z(s)
        spreads[label] = {"now": round(float(s.iloc[-1]), 2), "z": z, "pct": pct, "hist": _hist(s, 504)}
    ratio = (df["VIX"] / df["VIX3M"]).dropna()
    rz, rp = _z(ratio)
    extra = {}
    for sym in ("VVIX", "SKEW", "RVX"):
        s = store.series(sym, "2015-01-01")
        if len(s):
            z, pct = _z(s)
            extra[sym] = {"now": round(float(s.iloc[-1]), 2), "z": z, "pct": pct, "date": s.index[-1]}
    return {"date": last, "curves": rows, "spreads": spreads,
            "ratio": {"now": round(float(ratio.iloc[-1]), 3), "z": rz, "pct": rp, "hist": _hist(ratio, 504)},
            "vix_hist": {n: _hist(df[n], 504) for n in ("VIX9D", "VIX", "VIX3M")}, "extra": extra}


# ------------------------------------------------------------------ E2 recorder
# from: OD desk/recorder.py:28
def session_date(now: datetime | None = None) -> date:
    """Trading session the data belongs to: weekends and pre-open map to the prior weekday (US/ET)."""
    t = clock.now_et(now)
    d = t.date()
    if t.weekday() < 5 and (t.hour, t.minute) < (9, 30):
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def missing_today(store, now: datetime | None = None) -> list[str]:
    """Symbols with no snapshot yet for this session (a symbol that failed earlier is retried)."""
    d = clock.now_et(now).date().isoformat()
    have = {r["symbol"] for r in store.query("SELECT DISTINCT symbol FROM snaps WHERE date=?", (d,))}
    return [s for s in SYMBOLS if s not in have]


def record_due(store, now: datetime | None = None) -> bool:
    """True in the record window of a trading day while any symbol still has no snapshot for that session."""
    t = clock.now_et(now)
    if not clock.is_trading_day(t.date()) or not record_window(t.date())[0] <= t.time() <= record_window(t.date())[1]:
        return False
    return bool(missing_today(store, now))


# from: OD desk/recorder.py:61
def pick_expiries(expirations, today, rec=REC):
    """Expiries to record. A monthly is known by its settlement date, so TWS's last-trading-day dates (a Thursday, or
    Wednesday 16 June 2027 before the Juneteenth holiday) count, once: 22 Dec 2026 the June monthly was never recorded."""
    out = []
    listed = {datetime.strptime(e, "%Y%m%d").date() for e in expirations}
    for e in sorted(expirations):
        d = datetime.strptime(e, "%Y%m%d").date()
        dte = (d - today).days
        if dte < 1:
            continue
        settles = nyse.settle_date(d)
        monthly = settles == nyse.monthly_settlement(d.year, d.month) and (d == settles or settles not in listed)
        if dte <= rec["all_expiries_to_dte"] or (dte <= rec["fridays_to_dte"] and d.weekday() == 4) \
                or (dte <= rec["monthlies_to_dte"] and monthly):
            out.append((e, dte))
    return out


def _nearest(strikes, x):  # from: OD desk/recorder.py:79
    return min(strikes, key=lambda k: abs(k - x))


# from: OD desk/recorder.py:83 (strike grid part)
def strike_grid(spot, strikes, exps, guess=0.16):
    """(expiry, strike, right) to quote per expiry: OTM puts to ~3.2 sd, calls to ~2.2 sd, plus ATM both sides. OD stopped at 2.7 and 1.7:
    the lower puts of an F49 are held further down than that (BUG-198)."""
    wide = [k for k in strikes if k % 25 == 0] or strikes
    out = []
    for e, dte in exps:
        t = max(dte, 1) / 365.0
        grid = strikes if dte <= 45 else wide
        sd = spot * guess * math.sqrt(t)
        ks = {(_nearest(grid, spot - k * sd), "P") for k in (0, .2, .4, .6, .8, 1.0, 1.25, 1.5, 1.8, 2.2, 2.7, 3.2)}
        ks |= {(_nearest(grid, spot + k * sd), "C") for k in (0, .2, .4, .6, .8, 1.0, 1.3, 1.7, 2.2)}
        atm = _nearest(grid, spot)
        ks |= {(atm, "C"), (atm, "P")}
        out += [(e, k, r) for k, r in sorted(ks)]
    return out


ROUND = (25, 50, 100)      # strikes every expiry is likelier to list, tried in this order


async def _quotes(chain, sym: str, grid: list[tuple], strikes: list[float]) -> list[dict]:
    """Quotes for the grid [(expiry, strike, right, class)], and for the nearest round strike where TWS has no such contract. BUG-198, 30 Dec
    2026: one strike list serves all expiries, but each lists only some of it. What didn't exist was dropped without a word: about 70 of 475
    SPX strikes a day, and nearly half of some expiries."""
    rows, asked, now = await chain.quotes(sym, grid), set(grid), {g: g for g in grid}      # now: what stands in for each of the grid
    for step in ROUND:
        none, even = set(chain.unlisted(sym, list(now.values()))), [k for k in strikes if k % step == 0]
        if not none or not even:
            continue
        now = {g: (g[0], _nearest(even, g[1]), *g[2:]) if at in none else at for g, at in now.items()}
        if more := [g for g in dict.fromkeys(now.values()) if g not in asked]:
            asked |= set(more)
            rows += await chain.quotes(sym, more)
    none = set(chain.unlisted(sym, list(now.values())))
    if left := [g for g, at in now.items() if at in none]:
        log.warning("%s recorder: no listed strike near %d of the %d asked for (%s)", sym, len(left), len(grid), ", ".join(sorted({g[0] for g in left})))
    return rows


def forwards(by: dict, spot: float) -> dict:
    """{expiry: forward} from the call/put pair nearest spot. BUG-137 (27 Dec 2026): an expiry without such a pair took the index price
    as its forward, 0.2 to 0.6% too low a month or two out, so its puts read 1 to 2 points too low and its calls too high. It now takes
    its neighbours' carry; the index price is left only when no expiry has a pair."""
    fwd, bare = {}, []
    for e, q in by.items():
        pairs = {}
        for r in q:
            if r["mid"] is not None and r["bid"] is not None and r["ask"] is not None and 0 < r["bid"] <= r["ask"]:     # a forward from a one-sided quote moves every volatility of its expiry
                pairs.setdefault(r["strike"], {})[r["right"]] = r["mid"]
        both = [(k, v) for k, v in pairs.items() if "C" in v and "P" in v]
        if both:
            k, v = min(both, key=lambda kv: abs(kv[0] - spot))
            fwd[e] = k + v["C"] - v["P"]
        else:
            bare.append(e)
    known = sorted((by[e][0]["dte"], math.log(f)) for e, f in fwd.items() if f > 0)
    for e in bare:
        d = by[e][0]["dte"]
        lo, hi = [p for p in known if p[0] <= d], [p for p in known if p[0] > d]
        if lo and hi:
            (d1, a), (d2, b) = lo[-1], hi[0]
        elif len(known) > 1 and known[-1][0] - known[0][0] >= 14:      # outside them: the same carry, from the nearest one
            (d1, a), (d2, b) = known[0], known[-1]
            near = known[-1] if lo else known[0]
            a, d1, b, d2 = near[1], near[0], near[1] + (b - a), near[0] + (d2 - d1)
        elif known:
            (d1, a), (d2, b) = (0.0, math.log(spot)), known[0]
        else:
            fwd[e] = spot
            continue
        fwd[e] = math.exp(a + (b - a) * (d - d1) / (d2 - d1)) if d2 > d1 else math.exp(a)
    return fwd


# from: OD desk/recorder.py:148 (IV via core.pricing with r = q = 0 on the forward: OD's model)
def fit_rows(rows, spot):
    """Own IV and delta from mids, priced off each expiry's put-call-parity forward (`forwards`). Only OTM quotes with
    a positive bid get a vol."""
    by = {}
    for r in rows:
        by.setdefault(r["expiry"], []).append(r)
    of = forwards(by, spot)
    for e, q in by.items():
        t = max(q[0]["dte"], 0.5) / 365.0
        fwd = of[e]
        for r in q:
            r["fwd"] = fwd
            otm = (r["right"] == "P" and r["strike"] <= fwd) or (r["right"] == "C" and r["strike"] >= fwd)
            near = abs(r["strike"] - fwd) <= 0.004 * fwd
            ok_quote = r["mid"] is not None and r["bid"] is not None and r["bid"] > 0
            iv = None
            if ok_quote and (otm or near) and r["mid"] <= (fwd if r["right"] == "C" else r["strike"]):
                iv = pricing.implied_vol(r["mid"], fwd, r["strike"], t, 0.0, 0.0, r["right"])
                iv = iv if iv is not None and 0.005 <= iv <= 3.0 else None
            r["iv"] = iv
            r["delta"] = pricing.bs_greeks(fwd, r["strike"], t, 0.0, 0.0, iv, r["right"])["delta"] if iv else None


# from: OD desk/recorder.py:174
def summarize(rows, spot):
    by = {}
    for r in rows:
        by.setdefault((r["expiry"], r["dte"]), []).append(r)
    out = []
    for (e, dte), q in sorted(by.items(), key=lambda x: x[0][1]):
        t = max(dte, 0.5) / 365.0
        ivs = [r for r in q if r["iv"]]
        if len(ivs) < 3:
            continue
        fwd = q[0].get("fwd", spot)
        pts = {}
        for r in ivs:
            pts.setdefault(r["strike"], []).append(r["iv"])
        curve = sorted((k, sum(v) / len(v)) for k, v in pts.items())
        below = [p for p in curve if p[0] <= fwd]
        above = [p for p in curve if p[0] >= fwd]
        atm_iv = None
        if below and above:
            (k1, v1), (k2, v2) = below[-1], above[0]
            atm_iv = v1 if k2 == k1 else v1 + (v2 - v1) * (fwd - k1) / (k2 - k1)
        puts = [(r["delta"], r["iv"]) for r in ivs if r["right"] == "P" and r["delta"] is not None]
        calls = [(r["delta"], r["iv"]) for r in ivs if r["right"] == "C" and r["delta"] is not None]
        atm_k = min((r["strike"] for r in q), key=lambda k: abs(k - fwd))
        pm = next((r["mid"] for r in q if r["strike"] == atm_k and r["right"] == "P"), None)
        cm = next((r["mid"] for r in q if r["strike"] == atm_k and r["right"] == "C"), None)
        out.append(dict(expiry=e, dte=dte, t=t, atm_strike=atm_k, atm_iv=atm_iv,
                        p25_iv=interp_by_delta(puts, -0.25), p10_iv=interp_by_delta(puts, -0.10),
                        c25_iv=interp_by_delta(calls, 0.25), atm_put_mid=pm, atm_call_mid=cm))
    return out


# from: OD desk/recorder.py:209
def tenorize(summary):
    res = {}
    for ten in TENORS:
        t = ten / 365.0
        rec = {k: interp_total_variance([(s["t"], s[k]) for s in summary], t) for k in ("atm_iv", "p25_iv", "p10_iv", "c25_iv")}
        if summary and (t < summary[0]["t"] * 0.7 or t > summary[-1]["t"] * 1.05):
            continue
        res[ten] = rec
    return res


def _put_summary(con, sid, sym, d, summ) -> None:
    con.executemany("INSERT INTO expiry_summary VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(sid, sym, d, s["expiry"], s["dte"], s["t"], s["atm_strike"], s["atm_iv"], s["p25_iv"], s["p10_iv"],
                      s["c25_iv"], s["atm_put_mid"], s["atm_call_mid"]) for s in summ])


def _put_tenors(con, sym, d, summ) -> None:
    con.execute("DELETE FROM tenor_daily WHERE symbol=? AND date=?", (sym, d))  # a re-record with fewer tenors must not keep old ones
    con.executemany("INSERT OR REPLACE INTO tenor_daily VALUES (?,?,?,?,?,?,?)",
                    [(sym, d, k, v["atm_iv"], v["p25_iv"], v["p10_iv"], v["c25_iv"]) for k, v in tenorize(summ).items()])


# from: OD desk/recorder.py:228 (persisting part)
def save_snapshot(store, sym, spot, rows, now=None, note="scheduled") -> dict:
    """One snapshot per symbol per session: a re-record replaces that day's rows."""
    t = clock.now_et(now)
    d = session_date(t).isoformat()
    for r in store.query("SELECT id FROM snaps WHERE symbol=? AND date=?", (sym, d)):
        for tbl in ("quotes", "expiry_summary"):
            store.write(f"DELETE FROM {tbl} WHERE snap_id=?", (r["id"],))
        store.write("DELETE FROM snaps WHERE id=?", (r["id"],))
    sid = store.write("INSERT INTO snaps (symbol, ts, date, spot, n_quotes, note) VALUES (?,?,?,?,?,?)",
                      (sym, t.astimezone(timezone.utc).isoformat(timespec="seconds"), d, spot, len(rows), note))
    store.write("INSERT INTO quotes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(sid, r["expiry"], r["dte"], r["strike"], r["right"], r["bid"], r["ask"], r["mid"], r["iv"], r["delta"],
                  r.get("gamma"), r.get("vega"), r.get("theta"), r.get("ib_iv"), r["fwd"]) for r in rows], many=True)
    summ = summarize(rows, spot)
    with store.lock, store.con as con:
        _put_summary(con, sid, sym, d, summ)
        _put_tenors(con, sym, d, summ)
    return {"spot": spot, "quotes": len(rows), "expiries": len(summ), "date": d}


REFIT = "surface_forwards_2"      # raise it whenever `forwards` changes, or what is already recorded keeps the old rule


def refit_once(store) -> int | None:
    """What is already recorded, by the forwards of today: an expiry whose forward comes out differently gets its volatilities worked out again
    from the recorded bids and asks, which stay as they are (BUG-137: the index price for a forward; BUG-148: one from a one-sided quote).
    Once per rule, at start-up; each day in one step, so a stop halfway leaves every day either old or new and the rest for the next start.
    Returns how many expiries changed."""
    if store.get_meta(REFIT):
        return None
    n = 0
    newest = {r["id"] for r in store.query("SELECT MAX(id) AS id FROM snaps GROUP BY symbol, date")}
    for s in store.query("SELECT id, symbol, date, spot FROM snaps WHERE spot > 0"):
        rows = store.query("SELECT rowid AS rid, expiry, dte, strike, right, bid, ask, mid, fwd FROM quotes WHERE snap_id=?", (s["id"],))
        by: dict = {}
        for r in rows:
            by.setdefault(r["expiry"], []).append(r)
        # an index price would be a worse forward than what is there: only a real one replaces it
        moved = {e for e, f in forwards(by, s["spot"]).items() if abs(f - s["spot"]) >= 1e-6 and any(r["fwd"] is None or abs(r["fwd"] - f) >= 1e-6 for r in by[e])}
        if not moved:
            continue
        fit_rows(rows, s["spot"])
        rows = [r for r in rows if r["expiry"] in moved]
        with store.lock, store.con as con:
            con.executemany("UPDATE quotes SET iv=?, delta=?, fwd=? WHERE rowid=?", [(r["iv"], r["delta"], r["fwd"], r["rid"]) for r in rows])
            con.executemany("DELETE FROM expiry_summary WHERE snap_id=? AND expiry=?", [(s["id"], e) for e in moved])
            _put_summary(con, s["id"], s["symbol"], s["date"], summarize(rows, s["spot"]))
            if s["id"] in newest:
                _put_tenors(con, s["symbol"], s["date"], [dict(r) for r in con.execute("SELECT * FROM expiry_summary WHERE snap_id=? ORDER BY dte", (s["id"],)).fetchall()])
        n += len(moved)
    store.set_meta(REFIT, json.dumps({"at": clock.now_et().isoformat(timespec="seconds"), "expiries": n}))
    return n


async def record_all(store, chain, now=None, note="scheduled", only: list[str] | None = None) -> dict:
    """E2: snapshot SPX and RUT through `chain` (market.chain.TwsChain over the shared read-only TWS).
    ``only``: just these symbols (the scheduler passes the ones still missing this session)."""
    out = {}
    for sym, cfg in SYMBOLS.items():
        if only is not None and sym not in only:
            continue
        try:
            spot, params = await chain.index_spot_and_params(sym, cfg["exchange"])
            weekly = [p for p in params if p["trading_class"] == cfg["trading_class"]]
            if not weekly:
                raise RuntimeError(f"{sym}: no {cfg['trading_class']} chain")
            cls_of = {}
            for p in params:  # weekly (PM) class wins; standard monthlies fill the gaps
                for e in p["expirations"]:
                    if p["trading_class"] == cfg["trading_class"] or e not in cls_of:
                        cls_of[e] = p["trading_class"]
            strikes = sorted(s for s in weekly[0]["strikes"] if s % cfg["step"] == 0)
            sess = session_date(now)
            exps = pick_expiries(cls_of.keys(), sess)
            grid = [(e, k, r, cls_of[e]) for e, k, r in strike_grid(spot, strikes, exps)]
            rows = await _quotes(chain, sym, grid, strikes)
            for r in rows:
                r["dte"] = (datetime.strptime(r["expiry"], "%Y%m%d").date() - sess).days
            fit_rows(rows, spot)
            if not any(r.get("iv") is not None for r in rows):  # nothing usable: stay missing, retry later
                raise RuntimeError(f"{sym}: no usable quotes ({len(rows)} contracts, none with a bid and an IV)")
            if not summarize(rows, spot):  # IVs, but no expiry with enough of them for a surface
                raise RuntimeError(f"{sym}: no expiry with enough quotes for a surface ({sum(r.get('iv') is not None for r in rows)} IVs)")
            out[sym] = save_snapshot(store, sym, spot, rows, now, note)
        except Exception as e:  # one symbol failing must not lose the other
            out[sym] = {"error": f"{type(e).__name__}: {e}"}
    store.set_meta("last_record", clock.now_et(now).isoformat(timespec="seconds"))
    return out


def latest_snapshot(store, symbol):  # from: OD desk/analytics.py:124
    s = store.query("SELECT * FROM snaps WHERE symbol=? ORDER BY date DESC, id DESC LIMIT 1", (symbol,))
    if not s:
        return None, []
    return s[0], store.query("SELECT * FROM expiry_summary WHERE snap_id=? AND atm_iv IS NOT NULL ORDER BY dte", (s[0]["id"],))


def missed_sessions(store, now: datetime | None = None, limit: int = 30) -> list[str]:
    """Trading days since the first recording with no snapshot for some symbol, once that day's window (to 15 minutes
    after the close) has passed: the recorder runs only while the hub and TWS are up, so a day the PC was off is missed for good."""
    rows = store.query("SELECT date, symbol FROM snaps WHERE COALESCE(note, '') != 'options-desk'")   # days brought in from the old app aren't this recorder's
    if not rows:
        return []
    have: dict[str, set] = {}
    for r in rows:
        have.setdefault(r["date"], set()).add(r["symbol"])
    t = clock.now_et(now)
    d, end = date.fromisoformat(min(have)), t.date()
    if t.time() <= record_window(end)[1]:
        end -= timedelta(days=1)
    out = []
    while d <= end:
        if clock.is_trading_day(d) and not set(SYMBOLS) <= have.get(d.isoformat(), set()):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out[-limit:]


def recorder_status(store, now: datetime | None = None) -> dict:
    snaps = store.query("SELECT symbol, date, ts, spot, n_quotes, note FROM snaps ORDER BY date DESC, id DESC LIMIT 20")
    return {"last_record": store.get_meta("last_record"), "record_at_et": RECORD_AT.strftime("%H:%M"), "snaps": snaps,
            "missed": missed_sessions(store, now)}


# ------------------------------------------------------------------ E3
def realized(store, symbol, n=20):  # from: OD desk/analytics.py:145
    s = store.series(symbol)
    if len(s) < n + 2:
        return None
    lr = np.log(s / s.shift(1)).dropna()
    return float(lr.iloc[-n:].std() * math.sqrt(252) * 100)


# from: OD desk/analytics.py:395
def skew_iv(store, symbol="SPX", tenor=30) -> dict:
    rows = store.query("SELECT * FROM tenor_daily WHERE symbol=? AND tenor=? ORDER BY date", (symbol, tenor))
    rec = pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()
    cur, hist = {}, {}
    if len(rec):
        rec = rec.astype({k: float for k in ("atm_iv", "p25_iv", "p10_iv", "c25_iv")})
        metrics = {
            "ATM IV": rec["atm_iv"] * 100,
            "Vertical skew (25Δ put − ATM)": (rec["p25_iv"] - rec["atm_iv"]) * 100,
            "Skew slope (10Δ put − 25Δ put)": (rec["p10_iv"] - rec["p25_iv"]) * 100,
            "Risk reversal (25Δ put − 25Δ call)": (rec["p25_iv"] - rec["c25_iv"]) * 100,
        }
        for k, s in metrics.items():
            s = s.dropna()
            if not len(s):
                continue
            z = zscore(s.iloc[:-1].tolist(), float(s.iloc[-1])) if len(s) >= 21 else None
            cur[k] = {"now": round(float(s.iloc[-1]), 2), "z": z, "n": len(s), "src": "recorded"}
            hist[k] = _hist(s, 504)
    proxies = {}
    iv30 = store.series(f"{symbol}.IV30") * 100
    if len(iv30):
        z, pct = _z(iv30)
        proxies["IV30 (IBKR, 30-day ATM)"] = {"now": round(float(iv30.iloc[-1]), 2), "z": z, "pct": pct, "hist": _hist(iv30, 504)}
    rv = realized(store, symbol, 20)
    if rv:
        proxies["Realized vol 20d"] = {"now": round(rv, 2)}
    for want, sym, label in (("SPX", "SKEW", "CBOE SKEW index (tail skew)"), ("RUT", "RVX", "CBOE RVX (RUT 30-day vol)")):
        if symbol == want:
            s = store.series(sym)
            if len(s):
                z, pct = _z(s)
                proxies[label] = {"now": round(float(s.iloc[-1]), 2), "z": z, "pct": pct, "hist": _hist(s, 504)}
    snap, es = latest_snapshot(store, symbol)
    smile = [{"dte": int(e["dte"]), "expiry": e["expiry"], "atm": _r(e["atm_iv"]), "p25": _r(e["p25_iv"]),
              "p10": _r(e["p10_iv"]), "c25": _r(e["c25_iv"])} for e in es] if snap else []
    return {"symbol": symbol, "tenor": tenor, "current": cur, "history": hist, "proxies": proxies,
            "term": smile, "date": snap["date"] if snap else None, "recorded_days": len(rec)}


# ------------------------------------------------------------------ E4
def dte(expiry: str, now=None) -> int:  # from: OD desk/chain.py:108 (US/ET date)
    return (datetime.strptime(expiry, "%Y%m%d").date() - clock.us_date(now)).days


def _live(expiry, now=None):  # from: OD desk/expected.py:42
    n = dte(expiry, now)
    return n > 0 or (n == 0 and clock.now_et(now).hour < 16)


# from: OD desk/expected.py:48
def pick_em_expiries(params, held, max_dte=120, now=None):
    exps = sorted(e for e in params if _live(e, now))
    pick = set(exps[:1])
    fridays = [e for e in exps if nyse.is_weekly_expiry(datetime.strptime(e, "%Y%m%d").date())]
    pick |= set(fridays[:2])
    for e in exps:
        d = datetime.strptime(e, "%Y%m%d").date()
        if d == nyse.monthly_settlement(d.year, d.month) and dte(e, now) <= max_dte:
            pick.add(e)
    pick |= {e for e in held if e in params}
    return sorted(pick)


# from: OD desk/expected.py:96 (per-expiry part of fetch)
def expected_from_quotes(spot, exps, rows, held=None, now=None) -> list[dict]:
    """Straddle at the strike nearest spot, IV (IBKR's, else from the straddle), 1-sigma = spot*IV*sqrt(t)."""
    held = held or {}
    per = []
    for e in exps:
        pairs = {}
        for r in rows:
            if r["expiry"] == e:
                pairs.setdefault(r["strike"], {})[r["right"]] = r
        good = [(k, v) for k, v in pairs.items() if v.get("C") and v.get("P") and v["C"]["mid"] is not None and v["P"]["mid"] is not None]
        if not good:
            good = [(k, v) for k, v in pairs.items() if v.get("C") and v.get("P")]
        if not good:
            continue
        k, v = min(good, key=lambda kv: abs(kv[0] - spot))
        c, p = v["C"], v["P"]
        straddle = (c["mid"] + p["mid"]) if c["mid"] is not None and p["mid"] is not None else None
        ivs = [x["ib_iv"] for x in (c, p) if x.get("ib_iv")]
        iv = sum(ivs) / len(ivs) if ivs else None
        n = max(dte(e, now), 0)
        t = max(n, 0.5) / 365
        if iv is None and straddle:
            iv = straddle / (0.7979 * spot * math.sqrt(t))
        sd = spot * iv * math.sqrt(t) if iv else None
        per.append({"expiry": e, "dte": n, "strike": c["strike"], "straddle": straddle, "iv": iv, "sd": sd,
                    "sd2": 2 * sd if sd else None, "held": e in held, "legs": held.get(e, [])})
    return per


# from: OD desk/expected.py:146 (_age)
def age_cache(v: dict, now=None) -> None:
    rows = [e for e in v["expiries"] if _live(e["expiry"], now)]
    for e in rows:
        e["dte"] = max(dte(e["expiry"], now), 0)
        if e.get("iv"):
            e["sd"] = v["spot"] * e["iv"] * math.sqrt(max(e["dte"], 0.5) / 365)
            e["sd2"] = 2 * e["sd"]
    day = next((e for e in rows if e["dte"] >= 1 and e.get("iv")), None)
    v.update(expiries=rows, day_sd=v["spot"] * day["iv"] / math.sqrt(365) if day else None)


async def refresh_expected(store, chain, holdings: dict | None = None, now=None) -> dict:
    """E4 refresh. holdings {underlying: {expiry: [legs]}} is a hook for C1 positions; SPX and RUT always."""
    held_all = {"SPX": {}, "RUT": {}, **(holdings or {})}
    out = {"ts": clock.now_et(now).astimezone(timezone.utc).isoformat(timespec="seconds"), "symbols": {}}
    for sym, hx in held_all.items():
        try:
            spot, params = await chain.option_params_for(sym)
            if not spot:
                out["symbols"][sym] = {"error": "no price"}
                continue
            if not params:
                out["symbols"][sym] = {"spot": spot, "error": "no listed options (or no option data subscription)"}
                continue
            exps = pick_em_expiries(params, hx, now=now)
            grid = []
            for e in exps:
                cls, strikes, ib_e = params[e]
                # the strike list is every expiry's together: a few nearest, so each expiry has some that exist;
                # round 25/50 strikes only for the indexes (a stock's 25-multiple is usually far from spot)
                near = sorted(strikes, key=lambda x: abs(x - spot))[:4 if sym in ("SPX", "RUT") else 3]
                ks = set(near) | ({min((x for x in strikes if x % m == 0), key=lambda x: abs(x - spot), default=near[0])
                                   for m in (25, 50)} if sym in ("SPX", "RUT") else set())
                grid += [(ib_e, k, r, cls) for k in ks for r in ("C", "P")]
            back = {params[e][2]: e for e in exps}
            rows = await _quotes(chain, sym, grid, strikes)
            for r in rows:
                r["expiry"] = back.get(r["expiry"], r["expiry"])
            per = expected_from_quotes(spot, exps, rows, hx, now)
            out["symbols"][sym] = {"spot": spot, "expiries": per,
                                   "day_sd": spot * per[0]["iv"] / math.sqrt(365) if per and per[0]["iv"] else None}
        except Exception as e:
            out["symbols"][sym] = {"error": f"{type(e).__name__}: {e}"}
    store.set_meta("em_cache", json.dumps(out))
    return out


def expected_payload(store, now=None, held: dict | None = None) -> dict:  # from: OD desk/expected.py:158
    """`held` ({underlying: {expiry: [legs]}}, today's positions) replaces the "held" flags saved with the last fetch,
    so a trade opened or closed since then shows as it is now. None: positions unknown, keep the saved flags."""
    raw = store.get_meta("em_cache")
    out = json.loads(raw) if raw else {"symbols": {}, "ts": None}
    for s, v in out["symbols"].items():
        if v.get("expiries"):
            age_cache(v, now)
            if held is not None:
                hx = held.get(s) or {}
                for e in v["expiries"]:
                    e["held"], e["legs"] = e["expiry"] in hx, hx.get(e["expiry"], [])
    return out
