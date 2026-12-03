"""Price-volume features, setups, evidence-based scores and rule-tagged reasons.

v2 rules (merged from three reviews of three apps; research/education only):

Graded LONG setups (single stocks only, never index-like ETFs)
  BRK26  heavy-volume close above the prior 26-week high            (daily)
  MA50   heavy-volume reclaim of the 50-day                          (daily)
  WASH   washout reversal at a 26-week low, small/mid caps only     (daily)
  WKUP   heavy-volume big up week (weekly bar). v2.1: weight 1x, and it only adds to a
         daily BRK26/MA50 (current or still valid); on its own it is a "weekly watch" note.
Setups stay active for 5 daily / 2 weekly bars with decay, but only while price
holds the setup's key level (Claude's `_validity` idea).

Not trade calls
  No new longs  QUIET (quiet slide to lows), FAIL (failed light rally). They
                 become graded shorts only if the evidence on the loaded list
                 shows an edge (settings: shorts.promote_*).
  Don't chase    light-volume 26w breakouts and light-volume rallies (rule 2:
                 distrust, never short).
  Washout watch  heavy selling into 26w lows (rule 3: never a short).

Expected edge (v2.1): each setup x size bucket uses that bucket's own measured
20-day edge, shrunk toward the pooled edge with weight n/(n+k) (k = points.eb_k,
default 300). The call's expected edge = best daily setup (x decay) + the weekly
up-week edge (1x) when they coincide, times the out-of-sample reliability factor
from the walk-forward backtest (scanner/backtest.py). Grades: A >= +2%, B >= +1%,
otherwise "W" (watch, hidden by default).
Every feature is causal: row i uses only bars <= i (tested), so bar replay can
slice the precomputed frames honestly. Forward returns (fwd*) are Learn-only.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .rules import RULES

LONG_SETUPS = {
    "BRK26": "Heavy-volume 26-week-high breakout",
    "MA50": "Heavy-volume reclaim of the 50-day",
    "WASH": "Washout reversal at 26-week low",
    "WKUP": "Heavy-volume up week (weekly bar)",
}
BEAR_SETUPS = {
    "QUIET": "Quiet slide to 26-week low",
    "FAIL": "Light-volume rally fails at falling 50-day",
}
CAUTION_SETUPS = {
    "BRK26_LIGHT": "Light-volume 26w breakout: don't chase",
    "RALLY_LIGHT": "Light-volume rally below the 50-day: don't chase",
}
WATCH_SETUPS = {"HEAVY_SELL_LOW": "Heavy selling into 26w lows: washout watch"}
LEARN_ONLY = {
    "WASH_DAY": "Heavy-volume (2x+) new 26w low, bought on the crash day",
    "LOW_HEAVY": "Heavy-volume new 26w low (any close)",
    "LOW_LIGHT": "Light-volume new 26w low",
}
ALL_SETUPS = {**LONG_SETUPS, **BEAR_SETUPS}
SIDE = {**{k: "LONG" for k in LONG_SETUPS}, **{k: "BEAR" for k in BEAR_SETUPS}}
TIMEFRAME = {"WKUP": "W"}

# Learn tab / evidence: every pattern, including the heavy/light twins the chat compared.
LEARN_PATTERNS = {
    "BRK26": "Heavy-volume 26w-high breakout",
    "BRK26_LIGHT": "Light-volume 26w-high breakout (twin)",
    "MA50": "Heavy-volume reclaim of the 50-day",
    "RALLY_LIGHT": "Light-volume rally below the 50-day",
    "WKUP": "Heavy-volume up week (weekly)",
    "WASH": "Washout reversal at 26w low (after an up close)",
    "WASH_DAY": "Heavy (2x+) new 26w low, crash day",
    "LOW_HEAVY": "Heavy-volume new 26w low (any close)",
    "LOW_LIGHT": "Light-volume new 26w low",
    "HEAVY_SELL_LOW": "Heavy selling into 26w lows",
    "QUIET": "Quiet slide to 26w low (no-new-longs filter)",
    "FAIL": "Failed light-volume rally (no-new-longs filter)",
}
EVIDENCE_SIDE = {**SIDE, "BRK26_LIGHT": "CAUTION", "RALLY_LIGHT": "CAUTION", "WASH_DAY": "LONG",
                 "LOW_HEAVY": "LONG", "LOW_LIGHT": "BEAR", "HEAVY_SELL_LOW": "LONG"}

# Prior 20-day edges (% pts) used only when no evidence.json exists yet (tests / first run).
PRIOR_EDGE = {"BRK26": 1.5, "MA50": 1.0, "WASH": 0.5, "WKUP": 0.5, "QUIET": 0.0, "FAIL": 0.0}
PRIOR_POINTS = PRIOR_EDGE   # back-compat name


# from: pv scanner/engine.py:88
def _r(rules: dict, k: str, default):
    return rules.get(k, default) if rules else default


# ---------------------------------------------------------------- features

# from: pv scanner/engine.py:94
def compute_features(df: pd.DataFrame, spy_close: pd.Series | None = None, rules: dict | None = None,
                     last_volume_scale: float = 1.0) -> pd.DataFrame:
    """Vectorised daily + week-to-date features for every bar (all causal).

    last_volume_scale > 1 projects a still-forming last bar's volume to a full day.
    """
    rules = rules or {}
    d = df[["Open", "High", "Low", "Close", "Volume"]].astype(float).copy()
    if last_volume_scale and last_volume_scale != 1.0 and len(d):
        d.iloc[-1, d.columns.get_loc("Volume")] *= float(last_volume_scale)
    o, h, l, c, v = (d[k] for k in ("Open", "High", "Low", "Close", "Volume"))
    n_avg = int(_r(rules, "vol_avg_days", 50))
    n_rng = int(_r(rules, "range_days", 126))

    f = d.copy()
    f["ret"] = c.pct_change()
    f["vol_avg"] = v.rolling(n_avg, min_periods=max(10, n_avg // 2)).mean().shift(1)   # excludes today
    f["vol_ratio"] = v / f["vol_avg"].replace(0, np.nan)
    f["vol_ratio5"] = f["vol_ratio"].rolling(5, min_periods=3).mean()
    f["hi26_prior"] = h.rolling(n_rng, min_periods=60).max().shift(1)
    f["lo26_prior"] = l.rolling(n_rng, min_periods=60).min().shift(1)
    f["hi26"] = np.fmax(f["hi26_prior"], h)
    f["lo26"] = np.fmin(f["lo26_prior"], l)
    span = (f["hi26"] - f["lo26"]).replace(0, np.nan)
    f["range_pos"] = (c - f["lo26"]) / span
    f["pct_from_hi"] = (c / f["hi26"] - 1) * 100
    f["pct_from_lo"] = (c / f["lo26"] - 1) * 100
    for n in (20, 50, 200):
        f[f"ma{n}"] = c.rolling(n, min_periods=int(n * 0.8)).mean()
    f["ma50_slope"] = (f["ma50"] / f["ma50"].shift(10) - 1) * 100
    f["ma200_slope"] = (f["ma200"] / f["ma200"].shift(20) - 1) * 100
    rng = (h - l)
    f["clv"] = ((c - l) / rng.replace(0, np.nan)).fillna(0.5)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    f["atr20"] = tr.rolling(20, min_periods=10).mean()
    f["dollar_vol20_m"] = (c * v).rolling(20, min_periods=10).mean() / 1e6
    f["range_med10"] = (rng / c).rolling(10, min_periods=5).median()
    f["retsd"] = f["ret"].rolling(100, min_periods=50).std().shift(1)
    f["big_up"] = f["ret"] > np.maximum(1.5 * f["retsd"].fillna(np.inf), 0.01)

    rs_cols = []
    for n in _r(rules, "rs_windows", [63, 126, 252]):
        col = f"rs{n}"
        own = c / c.shift(n) - 1
        if spy_close is not None and len(spy_close):
            s = spy_close.reindex(c.index).ffill()
            f[col] = (own - (s / s.shift(n) - 1)) * 100
        else:
            f[col] = own * 100
        rs_cols.append(col)
    f["rs"] = f[rs_cols].mean(axis=1, skipna=True)
    f["mom_12_1"] = (c.shift(21) / c.shift(252) - 1) * 100

    # Week-to-date bar as of each day (calendar weeks ending Friday). Volume is
    # compared per session, so short holiday weeks and unfinished weeks compare fairly.
    wk = pd.Series(c.index.to_period("W-FRI").start_time, index=c.index)
    g = d.groupby(wk.values)
    f["wk_id"] = wk.values
    f["wk_high"] = g["High"].cummax().values
    f["wk_low"] = g["Low"].cummin().values
    f["wk_vol"] = g["Volume"].cumsum().values
    f["wk_days"] = g.cumcount().values + 1
    # Last NYSE session of its calendar week (from the calendar, not from whether a
    # later bar exists), so a Tue/Wed run never treats the forming week as finished.
    from .weekly import is_last_session_of_week
    f["wk_end"] = is_last_session_of_week(c.index)
    wclose = c.groupby(wk.values).last()
    wvol = v.groupby(wk.values).sum()
    wdays = c.groupby(wk.values).count()
    n_w = int(_r(rules, "weekly_vol_avg_weeks", 10))
    w_avg = ((wvol / wdays).rolling(n_w, min_periods=4).mean().shift(1)) * 5
    w_ma10 = wclose.rolling(10, min_periods=6).mean().shift(1)
    w_ma10_slope = (w_ma10 / w_ma10.shift(4) - 1) * 100
    wret = wclose.pct_change()
    wsd = wret.rolling(20, min_periods=10).std().shift(1)
    f["wk_prev_close"] = wk.map(wclose.shift(1)).values
    f["wk_ret"] = (c / f["wk_prev_close"] - 1) * 100
    wspan = (f["wk_high"] - f["wk_low"]).replace(0, np.nan)
    f["wk_clv"] = ((c - f["wk_low"]) / wspan).fillna(0.5)
    f["wk_vol_ratio"] = (f["wk_vol"] / f["wk_days"] * 5) / wk.map(w_avg).values
    f["wk_ma10"] = wk.map(w_ma10).values
    f["wk_ma10_slope"] = wk.map(w_ma10_slope).values
    f["wk_big"] = wk.map(np.maximum(1.5 * wsd, 0.01) * 100).values

    for n in (5, 10, 20):          # Learn/evidence only; NaN on the latest bars
        f[f"fwd{n}"] = (c.shift(-n) / c - 1) * 100
    return f


# ---------------------------------------------------------------- setups (vectorised)

# from: pv scanner/engine.py:185
def classify(f: pd.DataFrame, rules: dict | None = None) -> pd.DataFrame:
    rules = rules or {}
    heavy_t = float(_r(rules, "heavy_vol", 1.5))
    strong_t = float(_r(rules, "strong_vol", 2.0))
    light_t = float(_r(rules, "light_vol", 1.0))
    near_low = float(_r(rules, "near_low_pct", 2.0))
    min_clv = float(_r(rules, "min_close_location", 0.5))
    lb = int(_r(rules, "rally_lookback", 5))

    c, h, l = f["Close"], f["High"], f["Low"]
    vr = f["vol_ratio"]
    heavy, strong, light = vr >= heavy_t, vr >= strong_t, vr < light_t
    up, down = f["ret"] > 0, f["ret"] < 0
    bull_bar = f["clv"] >= min_clv
    new_low = l <= f["lo26_prior"]
    at_low = (c <= f["lo26_prior"] * (1 + near_low / 100)) | new_low
    brk = c > f["hi26_prior"]

    p = pd.DataFrame(index=f.index)
    p["BRK26"] = brk & heavy & up & bull_bar
    p["BRK26_LIGHT"] = brk & light & up
    below50_recent = (c.shift(1) <= f["ma50"].shift(1)) | (c.shift(2) <= f["ma50"].shift(2)) | (c.shift(3) <= f["ma50"].shift(3))
    p["MA50"] = (c > f["ma50"]) & below50_recent & heavy & up & bull_bar & ~p["BRK26"]
    p["RALLY_LIGHT"] = f["big_up"] & light & (c < f["ma50"]) & ~brk
    wash_bar = new_low & strong
    p["WASH_DAY"] = wash_bar
    if str(_r(rules, "washout_entry", "reversal")) == "crash_day":
        p["WASH"] = wash_bar                      # buy the 2x+ volume 26w-low day itself
    else:                                         # default: wait for an up close near the high
        p["WASH"] = (wash_bar | wash_bar.shift(1, fill_value=False)) & up & (f["clv"] >= 0.6)
    p["LOW_HEAVY"] = new_low & heavy
    p["LOW_LIGHT"] = new_low & light
    p["WKUP"] = (f["wk_vol_ratio"] >= heavy_t) & (f["wk_ret"] >= f["wk_big"]) & (f["wk_clv"] >= 0.5)

    downtrend = (c < f["ma50"]) & (f["ma50"] < f["ma200"]) & (f["ma50_slope"] < 0)
    slide = c < c.shift(10)
    p["QUIET"] = at_low & light & (f["vol_ratio5"] < 1.1) & downtrend & (f["rs"] < 0) & slide
    res = f["ma50"]
    touched = h.rolling(lb, min_periods=2).max() >= res * 0.985
    up_vr = vr.where(f["ret"] > 0)
    rally_vr = up_vr.rolling(lb, min_periods=1).mean()
    up_days = (f["ret"] > 0).astype(int).rolling(lb, min_periods=1).sum()
    p["FAIL"] = ((f["ma50_slope"] < 0) & ((c < f["ma200"]) | (f["ma50"] < f["ma200"])) & touched
                 & (up_days >= 2) & (rally_vr < light_t) & (c < res) & down & (f["clv"] <= 0.4) & (f["rs"] < 0)
                 & ~(new_low & heavy))
    p["RALLY_HIGH"] = h.rolling(lb, min_periods=1).max()
    # Rule 3 guard: heavy selling at the lows is never a short.
    heavy_sell_low = at_low & heavy & down
    p["HEAVY_SELL_LOW"] = heavy_sell_low
    p["QUIET"] &= ~heavy_sell_low
    p["FAIL"] &= ~heavy_sell_low
    p["HEAVY_UP"] = heavy & up

    # Rule 4: the weekly bar first (veto on daily setups).
    wk_up_trend = (c >= f["wk_ma10"]) | (f["wk_ma10_slope"] >= 0)
    contra_long = ((f["wk_clv"] < 0.35) | (~wk_up_trend & (f["wk_ret"] < 0))).fillna(False)
    contra_short = ((f["wk_clv"] > 0.65) & (f["wk_ret"] > 0) & (c > f["wk_ma10"])).fillna(False)
    p["WK_CONTRA_LONG"] = contra_long
    p["WK_CONTRA_SHORT"] = contra_short
    p["WK_CONFIRM_LONG"] = (f["wk_clv"] >= 0.5) & (f["wk_ret"] > 0) & (f["wk_vol_ratio"] >= 1.0)
    p["WK_CONFIRM_SHORT"] = (f["wk_clv"] <= 0.5) & (c < f["wk_ma10"])

    setup = pd.Series("", index=f.index, dtype=object)
    for code in ("BRK26", "MA50", "WASH", "FAIL", "QUIET"):
        setup = setup.mask((setup == "") & p[code].fillna(False), code)
    kill = (setup.isin(["BRK26", "MA50"]) & contra_long) | (setup.isin(["QUIET", "FAIL"]) & contra_short)
    p["raw_setup"] = setup
    p["setup"] = setup.mask(kill, "")
    p["WK_VETO"] = kill
    for code in ("BRK26", "MA50", "WASH", "FAIL", "QUIET"):
        p[f"SIG_{code}"] = p["setup"] == code
    p["SIG_WKUP"] = p["WKUP"].fillna(False)
    for code in ("BRK26_LIGHT", "RALLY_LIGHT", "WASH_DAY", "LOW_HEAVY", "LOW_LIGHT", "HEAVY_SELL_LOW"):
        p[f"SIG_{code}"] = p[code].fillna(False)
    return p


# ---------------------------------------------------------------- evidence lookups

# from: pv scanner/engine.py:264
def evidence_map(evidence: dict | None) -> dict:
    """{(code, size): row} plus ("OOS", code, size) walk-forward rows and ("REL",) reliability."""
    if not evidence:
        return {}
    m = {(r["code"], r["size"]): r for r in evidence.get("rows", [])}
    oos = evidence.get("oos") or {}
    for r in (oos.get("cells") or oos.get("by_setup_size") or []):
        m[("OOS", r["setup"], r["size"])] = r
    if oos.get("pool"):
        m[("OOSPOOL",)] = oos["pool"]
    if oos.get("reliability") is not None:
        m[("REL",)] = float(oos["reliability"])
    return m


# from: pv scanner/engine.py:279
def edge_for(evmap: dict, code: str, size: str, min_n: int = 30) -> tuple[float | None, int, str]:
    """Raw measured 20-day edge (pct points vs normal) for code x size; falls back to all sizes."""
    r = evmap.get((code, size))
    if r and r.get("n", 0) >= min_n:
        return float(r["edge"]), int(r["n"]), size
    r = evmap.get((code, "all"))
    if r and r.get("n", 0) > 0:
        return float(r["edge"]), int(r["n"]), "all sizes"
    return None, 0, ""


# from: pv scanner/engine.py:290
def eb_edge(evmap: dict, code: str, size: str, settings: dict) -> tuple[float, str]:
    """Empirical-Bayes 20-day edge for code x size bucket (long-side sign; bear codes keep their sign).

    pooled  = all-size edge, itself shrunk toward 0 by n/(n+shrink_n)
    bucket  = (n_b * edge_b + k * pooled) / (n_b + k),  k = points.eb_k (default 300)
    """
    pc = settings.get("points", {}) or {}
    a = evmap.get((code, "all"))
    if not a or not a.get("n"):
        return float((pc.get("prior") or PRIOR_EDGE).get(code, 0.0)), "prior"
    na, ea = int(a["n"]), float(a["edge"])
    pooled = ea * na / (na + float(pc.get("shrink_n", 100)))
    b = evmap.get((code, size))
    if not b or not b.get("n"):
        return pooled, "pooled"
    nb, eb = int(b["n"]), float(b["edge"])
    k = float(pc.get("eb_k", 300))
    return (nb * eb + k * pooled) / (nb + k), "bucket"


# from: pv scanner/engine.py:310
def reliability(evmap: dict, settings: dict) -> float:
    """Out-of-sample realised / predicted edge from the walk-forward backtest, clipped to [0, 1]."""
    r = evmap.get(("REL",))
    if r is None:
        r = float((settings.get("grades") or {}).get("default_reliability", 1.0))
    return float(np.clip(r, 0.0, 1.0))


# from: pv scanner/engine.py:318
def oos_for(evmap: dict, code: str, size: str, label: str | None = None) -> tuple[float | None, int]:
    """Walk-forward out-of-sample edge of the app's own calls for this setup (label first, e.g. BRK26+WK) x size."""
    for key in ([("OOS", label, size)] if label else []) + [("OOS", code, size)]:
        r = evmap.get(key)
        if r and r.get("n"):
            return float(r["edge"]), int(r["n"])
    return None, 0


# from: pv scanner/engine.py:327
def expected_edge(evmap: dict, code: str, size: str, label: str, raw: float, settings: dict) -> tuple[float, str]:
    """The number behind the grade.

    With walk-forward results: the out-of-sample edge of this setup x size cell, shrunk toward the
    out-of-sample average of all long calls: (n*e + k*pool)/(n + k), k = grades.oos_k.
    Without them (first run, tests): in-sample points x default reliability.
    """
    g = settings.get("grades") or {}
    pool = evmap.get(("OOSPOOL",))
    if pool and pool.get("n", 0) >= int(g.get("min_oos_calls", 100)):
        e, n = oos_for(evmap, code, size, label)
        k = float(g.get("oos_k", 200))
        pe = float(pool["edge"])
        if e is None:
            return pe, "OOS average of all long calls"
        return (n * e + k * pe) / (n + k), f"OOS {label if evmap.get(('OOS', label, size)) else code} in {size} caps"
    return raw * reliability(evmap, settings), "in-sample x reliability"


# from: pv scanner/engine.py:346
def base_points(evmap: dict, code: str, settings: dict, size: str = "all") -> tuple[float, str]:
    """Back-compat: the setup's expected edge in % pts (bear codes use -edge), never below 0."""
    e, src = eb_edge(evmap, code, size, settings)
    if SIDE.get(code) == "BEAR":
        e = -e
    return round(max(e, 0.0), 3), ("prior" if src == "prior" else "measured")


# from: pv scanner/engine.py:354
def grade_for(exp_edge: float, settings: dict) -> str:
    g = settings.get("grades") or {}
    if exp_edge >= float(g.get("A", 2.0)):
        return "A"
    if exp_edge >= float(g.get("B", 1.0)):
        return "B"
    return "W"


SETUP_ORDER = {"MA50": 0, "BRK26": 1, "WASH": 2}
EXPERIMENTAL_NOTE = "experimental: out-of-sample grades ranked backwards, see Evidence"


# from: pv scanner/engine.py:367
def sort_longs(df):
    """One tier: 50d reclaim, then 26w breakout, then washout; freshest first; then heavier volume.
    Grades are deliberately not used (out of sample they ranked backwards)."""
    if df is None or df.empty:
        return df
    key = df.assign(_o=df["setup"].map(SETUP_ORDER).fillna(9), _b=df.get("bars_ago", 0), _v=-df["vol_ratio"].fillna(0))
    return df.loc[key.sort_values(["_o", "_b", "_v", "ticker"]).index]


# from: pv scanner/engine.py:376
def week_label(f: pd.DataFrame, j: int, i: int) -> str:
    """Plain label for the week that row j belongs to, as seen from row i."""
    wid_i, wid_j = f["wk_id"].iat[i], f["wk_id"].iat[j]
    d = pd.Timestamp(f.index[j])
    we = d.strftime("%a %d %b").replace(" 0", " ")
    if wid_i == wid_j:
        if bool(f["wk_end"].iat[i]):
            return f"this week (w/e {we}, closed)"
        return f"this week so far (in progress, {pd.Timestamp(f.index[i]).strftime('%a %d %b').replace(' 0', ' ')})"
    weeks = int(round((pd.Timestamp(wid_i) - pd.Timestamp(wid_j)).days / 7))
    if weeks == 1:
        return f"last completed week (w/e {we})"
    return f"{weeks} weeks ago (w/e {we})"


# ---------------------------------------------------------------- one ticker at one bar

# from: pv scanner/engine.py:394
@dataclass
class Hit:
    tf: str
    code: str
    bars_ago: int
    date: pd.Timestamp
    vr: float
    ret: float
    level: float
    decay: float
    points: float = 0.0
    label: str = ""


# from: pv scanner/engine.py:408
@dataclass
class Pick:
    ticker: str
    side: str                 # LONG | BEAR | SHORT (evidence-promoted) | SKIP | INDEX
    setup: str
    setup_name: str
    tf: str
    bars_ago: int
    grade: str
    score: float
    reasons: list            # [(rule_tag, text)]
    one_line: str
    invalidation: str
    invalidation_level: float | None
    option_theme: str
    close: float
    vol_ratio: float
    wk_vol_ratio: float
    wk_ret: float
    pct_from_hi: float
    pct_from_lo: float
    rs: float
    size: str
    size_src: str
    market_cap: float | None
    mult: float
    edge20: float | None
    edge_n: int
    edge_scope: str
    dont_chase: str
    washout_watch: str
    skip_reason: str
    date: pd.Timestamp
    source: str = ""
    tv_symbol: str = ""
    lists: str = ""
    sections: str = ""
    rs_pct: float | None = None
    pinned: bool = False
    hits: list = field(default_factory=list)
    exp_edge: float | None = None      # expected 20d edge (% pts) behind the grade
    eb_edge: float | None = None       # shrunk bucket edge of the main setup (before reliability)
    oos_edge: float | None = None      # walk-forward out-of-sample edge for this setup x size
    oos_n: int = 0
    weekly_watch: str = ""
    when: str = ""


# from: pv scanner/engine.py:455
def _fx(x, nd=1):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{nd}f}"


# from: pv scanner/engine.py:459
def _grade(score: float, grades: dict | None) -> str:
    g = grades or {}
    if score >= float(g.get("A", 2.0)):
        return "A"
    if score >= float(g.get("B", 1.0)):
        return "B"
    return "W"


# from: pv scanner/engine.py:468
def _valid(f: pd.DataFrame, p: pd.DataFrame, code: str, j: int, i: int, heavy_t: float) -> tuple[bool, float]:
    """Is a setup that fired at row j still intact at row i (uses rows <= i only)?"""
    ci = float(f["Close"].iat[i])
    after_heavy_up = bool(p["HEAVY_UP"].iloc[j + 1:i + 1].any()) if i > j else False
    if code == "BRK26":
        lvl = float(f["hi26_prior"].iat[j])
        return ci >= lvl, lvl
    if code == "MA50":
        lvl = float(min(f["Low"].iat[j], f["ma50"].iat[j]))
        return ci >= lvl, lvl
    if code == "WASH":
        lvl = float(f["Low"].iloc[max(0, j - 1):j + 1].min())
        return float(f["Close"].iloc[j:i + 1].min()) >= lvl, lvl
    if code == "WKUP":
        lvl = float(f["wk_low"].iat[j])
        return ci >= lvl, lvl
    if code == "QUIET":
        lvl = float(f["lo26_prior"].iat[j])
        return (ci <= lvl * 1.03) and not after_heavy_up, lvl
    if code == "FAIL":
        lvl = float(p["RALLY_HIGH"].iat[j])
        return (ci < lvl) and not after_heavy_up, lvl
    if code in ("BRK26_LIGHT", "RALLY_LIGHT"):
        lvl = float(f["High"].iat[j])
        return (not after_heavy_up) and ci <= lvl * 1.02, lvl
    if code == "HEAVY_SELL_LOW":
        lvl = float(f["Low"].iat[j])
        washed = bool(p["SIG_WASH"].iloc[j:i + 1].any())
        return not washed, lvl
    return True, ci


# from: pv scanner/engine.py:500
def _recent(f, p, code, i, n, heavy_t, tf="D"):
    """Most recent occurrence of `code` in the last n bars (or weeks) up to i, if still valid."""
    col = p[f"SIG_{code}"]
    if tf == "W":
        arr = f["wk_id"].iloc[:i + 1].to_numpy()
        ends = np.flatnonzero(arr[:-1] != arr[1:])          # last bar of each completed earlier week
        week_rows = ([i] if bool(f["wk_end"].iat[i]) else []) + [int(k) for k in ends[::-1]]   # forming week waits for its close
        wid_i = pd.Timestamp(f["wk_id"].iat[i])
        for j in week_rows:
            back = int(round((wid_i - pd.Timestamp(f["wk_id"].iat[j])).days / 7))   # calendar weeks back
            if back >= n:
                break
            if bool(col.iat[j]):
                ok, lvl = _valid(f, p, code, j, i, heavy_t)
                return (j, back, lvl) if ok else None
        return None
    for back in range(n):
        j = i - back
        if j < 0:
            break
        if bool(col.iat[j]):
            ok, lvl = _valid(f, p, code, j, i, heavy_t)
            return (j, back, lvl) if ok else None
    return None


# from: pv scanner/engine.py:526
def evaluate(ticker: str, f: pd.DataFrame, p: pd.DataFrame, settings: dict, i: int = -1, *,
             size: dict | None = None, evmap: dict | None = None, rs_pct: float | None = None,
             index_like: bool = False, source: str = "", tv_symbol: str = "", lists: str = "",
             sections: str = "") -> Pick:
    """The call for `ticker` as of row i, using only rows <= i."""
    rules = settings.get("rules", {})
    heavy_t = float(_r(rules, "heavy_vol", 1.5))
    n = len(f)
    i = i % n
    r = f.iloc[i]
    q = p.iloc[i]
    evmap = evmap or {}
    size = size or {"size": "small", "cap": None, "src": "unknown"}
    sz = size["size"]
    mults = {"small": 1.0, "mid": 1.0, "large": 1.0, "index": 0.0}
    mults.update({k: float(v) for k, v in ((settings.get("size") or {}).get("multipliers") or {}).items()})
    mult = mults.get(sz, 1.0)
    nD = int(_r(rules, "active_daily_bars", 5))
    nW = int(_r(rules, "active_weekly_bars", 2))
    dec = float(_r(rules, "decay_per_bar", 0.15))
    c = float(r["Close"])
    vr = float(r["vol_ratio"]) if pd.notna(r["vol_ratio"]) else float("nan")
    reasons: list[tuple[str, str]] = []
    skip, dont_chase, wash_watch, weekly_watch = "", "", "", ""
    pinned = bool(pd.notna(r["range_med10"]) and r["range_med10"] < float(_r(rules, "pinned_range", 0.006)))

    def mk(side, setup="", tf="", back=0, grade="-", score=0.0, one="", inval="", lvl=None, theme="",
           edge=(None, 0, ""), hits=(), extra=None):
        ex = extra or {}
        return Pick(
            ticker=ticker, side=side, setup=setup, setup_name={**ALL_SETUPS}.get(setup, "No setup"), tf=tf,
            bars_ago=back, grade=grade, score=round(score, 2), reasons=reasons[:7], one_line=one,
            invalidation=inval, invalidation_level=lvl, option_theme=theme, close=c, vol_ratio=vr,
            wk_vol_ratio=float(r["wk_vol_ratio"]) if pd.notna(r["wk_vol_ratio"]) else float("nan"),
            wk_ret=float(r["wk_ret"]) if pd.notna(r["wk_ret"]) else float("nan"),
            pct_from_hi=float(r["pct_from_hi"]), pct_from_lo=float(r["pct_from_lo"]),
            rs=float(r["rs"]) if pd.notna(r["rs"]) else float("nan"), size=sz, size_src=size.get("src", ""),
            market_cap=size.get("cap"), mult=mult, edge20=edge[0], edge_n=edge[1], edge_scope=edge[2],
            dont_chase=dont_chase, washout_watch=wash_watch, skip_reason=skip, date=f.index[i], source=source,
            tv_symbol=tv_symbol or ticker, lists=lists, sections=sections, rs_pct=rs_pct, pinned=pinned,
            hits=[h.__dict__ for h in hits], exp_edge=ex.get("exp"), eb_edge=ex.get("eb"),
            oos_edge=ex.get("oos", (None, 0))[0], oos_n=ex.get("oos", (None, 0))[1],
            weekly_watch=weekly_watch, when=ex.get("when", ""),
        )

    if index_like:
        reasons.append((RULES["R5"][0], "Index or broad ETF: volume showed no direction edge here, so no volume call. "
                                        "Used for regime and sector context only."))
        skip = "index-like ETF: context only"
        return mk("INDEX", one="Context only (rule 5)")
    if pinned:
        skip = "price pinned (median 10-day range < 0.6%): likely a pending takeover, volume says nothing"
        reasons.append(("Pinned", skip.capitalize() + "."))
        return mk("SKIP", one="Pinned price: likely pending takeover")

    # ---- don't chase / washout watch (warnings, never shorts)
    dc = []
    for code in ("BRK26_LIGHT", "RALLY_LIGHT"):
        got = _recent(f, p, code, i, 3, heavy_t)
        if got:
            j, back, lvl = got
            when = "today" if back == 0 else f"{back}d ago"
            dc.append(f"{CAUTION_SETUPS[code].split(':')[0]} {when} on {_fx(f['vol_ratio'].iat[j], 2)}x volume")
    if dc:
        dont_chase = "; ".join(dc) + ". Rule 2: distrust it (don't chase), but it is not a short."
    got = _recent(f, p, "HEAVY_SELL_LOW", i, 3, heavy_t)
    if got:
        j, back, lvl = got
        wash_watch = (f"Heavy selling into the 26w low ({_fx(f['vol_ratio'].iat[j])}x, "
                      f"{'today' if back == 0 else f'{back}d ago'}). Rule 3: not a short. "
                      + ("Watch for an up close in the top 40% of the day: that is the washout long."
                         if sz in ("small", "mid") else "Large cap: the chat found no washout edge here, information only."))

    # ---- long hits
    hits: list[Hit] = []
    vetoed = []
    for code in ("BRK26", "MA50", "WASH"):
        got = _recent(f, p, code, i, nD, heavy_t)
        if not got:
            # vetoed by the weekly bar at signal time?
            if bool(p["WK_VETO"].iloc[max(0, i - nD + 1):i + 1].any()) and \
                    (p["raw_setup"].iloc[max(0, i - nD + 1):i + 1] == code).any():
                vetoed.append(code)
            continue
        j, back, lvl = got
        if code == "WASH" and sz not in ("small", "mid"):
            wash_watch = wash_watch or ("Washout reversal in a large cap: the chat's washout edge was in small caps, "
                                        "so it is information only here.")
            continue
        if code in ("BRK26", "MA50") and bool(p["WK_CONTRA_LONG"].iat[i]):
            vetoed.append(code)
            continue
        hits.append(Hit("D", code, back, f.index[j], float(f["vol_ratio"].iat[j]), float(f["ret"].iat[j]), lvl,
                        1 - dec * back, label="today" if back == 0 else
                        f"{back} day{'s' if back > 1 else ''} ago ({pd.Timestamp(f.index[j]).strftime('%a %d %b').replace(' 0', ' ')}), still holding"))
    wk_hit = None
    got = _recent(f, p, "WKUP", i, nW, heavy_t, tf="W")
    if got:
        j, back, lvl = got
        wk_hit = Hit("W", "WKUP", back, f.index[j], float(f["wk_vol_ratio"].iat[j]), float(f["wk_ret"].iat[j]) / 100,
                     lvl, 1 - dec * back, label=week_label(f, j, i))

    w_tf = float(_r(rules, "weekly_weight", 1.0))
    rel = reliability(evmap, settings)
    for h in hits:
        e_h, _ = eb_edge(evmap, h.code, sz, settings)
        h.points = round(e_h * h.decay, 3)
    pos_hits = [h for h in hits if h.points > 0]
    unproven = [h for h in hits if h.points <= 0]
    wk_counts = bool(wk_hit and any(h.code in ("BRK26", "MA50") for h in pos_hits))
    if wk_hit is not None:
        e_w, _ = eb_edge(evmap, "WKUP", sz, settings)
        wk_hit.points = round(w_tf * max(e_w, 0.0) * wk_hit.decay, 3) if wk_counts else 0.0
        if not wk_counts:
            ew, enw, esw = edge_for(evmap, "WKUP", sz)
            weekly_watch = (f"Heavy-volume up week {wk_hit.ret * 100:+.1f}% on {wk_hit.vr:.1f}x weekly volume, "
                            f"{wk_hit.label}. Weekly watch only: on its own this signal has not paid "
                            f"(walk-forward: see Evidence); it counts only with a daily 26w breakout or 50d reclaim.")

    if pos_hits:
        main = max(pos_hits, key=lambda h: h.points)
        e, en, es = edge_for(evmap, main.code, sz)
        ebm, eb_src = eb_edge(evmap, main.code, sz, settings)
        raw = main.points + (wk_hit.points if wk_counts else 0.0)
        label = main.code + ("+WK" if wk_counts else "")
        exp, exp_src = expected_edge(evmap, main.code, sz, label, raw, settings)
        all_hits = pos_hits + ([wk_hit] if wk_counts else [])
        ctx = 0.0
        mv = max(h.vr for h in pos_hits)
        ctx += 1.0 if mv >= 3 else (0.5 if mv >= 2 else 0.0)
        if bool(q["WK_CONFIRM_LONG"]) and not wk_counts:
            ctx += 0.5
        if pd.notna(r["rs"]) and r["rs"] > 0:
            ctx += 0.5
        if rs_pct is not None and rs_pct >= 70:
            ctx += 0.25
        if pd.notna(r["ma200"]) and c > r["ma50"] > r["ma200"]:
            ctx += 0.25
        score = mult * (exp + 0.1 * ctx)          # rank within a grade; the grade itself is the expected edge
        grade = grade_for(exp * mult, settings)
        oos = oos_for(evmap, main.code, sz, label)
        # ---- rule-tagged reasons
        for h in sorted(all_hits, key=lambda h: (h.tf != "W", -h.points)):
            when = h.label
            if h.code == "BRK26":
                reasons.append((RULES["R2"][0], f"Closed above its prior 26-week high {h.level:.2f} on {h.vr:.1f}x volume ({when}). "
                                "Heavy-volume breakouts kept going in the chat: small caps +1.9% vs normal over 4 weeks, mega caps +0.3%."))
            elif h.code == "MA50":
                reasons.append((RULES["R2"][0], f"Reclaimed the 50-day on {h.vr:.1f}x volume ({when}). Heavy-volume rallies beat "
                                "light ones by about 1.2-1.5% over 10 days in small caps (0.3-0.4% in mega caps)."))
            elif h.code == "WASH":
                reasons.append((RULES["R3"][0], f"Washout: hit a 26-week low on heavy volume, then closed up near the day's high ({when}). "
                                "Small caps at heavy-volume 26w lows beat normal by about +2.4% over 4 weeks. Contrarian: the trend is still down."))
            elif h.code == "WKUP":
                reasons.append((RULES["R4"][0], f"Weekly bar: up {h.ret * 100:+.1f}% on {h.vr:.1f}x weekly volume ({when}), "
                                "together with the daily setup; counts 1x."))
        reasons.append((RULES["R1"][0], f"Signal-day volume {mv:.1f}x its 50-day average clears the 1.5x bar"
                        + (" (2x+ = strong)." if mv >= 2 else ".")))
        if any(h.code in ("BRK26", "MA50") for h in pos_hits) and not wk_counts:
            wl = week_label(f, i, i)
            if bool(q["WK_CONFIRM_LONG"]):
                reasons.append((RULES["R4"][0], f"Weekly bar confirms ({wl}): {_fx(r['wk_ret'])}%, closing in the top "
                                f"{100 - r['wk_clv'] * 100:.0f}% of its range on {_fx(r['wk_vol_ratio'])}x weekly volume."))
            else:
                reasons.append((RULES["R4"][0], f"Weekly bar only neutral ({wl}: {_fx(r['wk_ret'])}%, {_fx(r['wk_vol_ratio'])}x volume): "
                                "smaller size, or wait for the weekly close."))
        if pd.notna(r["rs"]):
            reasons.append((RULES["R6"][0], f"{'Leading' if r['rs'] > 0 else 'Lagging'} SPY over 3-12 months (RS {r['rs']:+.0f} pts)."))
        cap_txt = f"${size['cap'] / 1e9:,.1f}B" if size.get("cap") else size.get("src", "")
        reasons.append((RULES["SIZE"][0], f"{sz.title()} cap ({cap_txt}): uses the {sz}-cap evidence."))
        # v2.3 (answer 1): the points ARE the walk-forward (out-of-sample) edge of this setup x size; the in-sample
        # number is context only, and the grade letter is hidden until the journal can judge it
        ev_txt = (f"Points = walk-forward edge {exp:+.2f}% ({exp_src})"
                  + (f"; raw out-of-sample cell {oos[0]:+.2f}% (n={oos[1]})" if oos[0] is not None else "")
                  + f". In-sample context: {LEARN_PATTERNS.get(main.code, main.code)} in {sz} caps "
                  + (f"{e:+.2f}% vs normal (n={en}{'' if es == sz else ', ' + es})" if e is not None else "no stored evidence")
                  + ".")
        reasons.append((RULES["EVID"][0], ev_txt))
        floor = float(_r(rules, "min_dollar_volume_m", 20))
        if pd.notna(r["dollar_vol20_m"]) and r["dollar_vol20_m"] < floor:
            reasons.insert(0, ("Liquidity", f"Thin: 20-day $ volume about ${r['dollar_vol20_m']:.0f}M, below the ${floor:g}M floor."))
        one = {
            "BRK26": f"26w breakout on {main.vr:.1f}x vol",
            "MA50": f"50d reclaim on {main.vr:.1f}x vol",
            "WASH": "Washout reversal at 26w low (contrarian)",
        }[main.code] + ("" if main.bars_ago == 0 else f" ({main.bars_ago}d ago, holding)")
        others = [h.code for h in all_hits if h is not main]
        if others:
            one += " + " + ", ".join(others)
        inval = {
            "BRK26": f"A daily close back below the breakout level {main.level:.2f}.",
            "MA50": f"A close back below the 50-day / signal-bar low, about {main.level:.2f}.",
            "WASH": f"Any close below the washout low {main.level:.2f}.",
        }[main.code]
        theme = (f"Defined risk only: call debit spread, or a put credit spread below {main.level:.2f}; about 30-45 DTE "
                 "(the chat's edge played out over 2-4 weeks). Research/education only.")
        pk = mk("LONG", main.code, main.tf, main.bars_ago, grade, score, one, inval, main.level, theme, (e, en, es), all_hits,
                extra={"exp": round(exp, 3), "eb": round(raw, 3), "oos": oos, "when": main.label})
        pk.setup_name = ALL_SETUPS[main.code] + (" + heavy up week" if wk_counts else "")
        return pk

    # ---- no-new-longs filter (not a trade call unless the evidence promotes it)
    bear, contra = [], []
    bear_sizes = (settings.get("shorts", {}) or {}).get("sizes", ["small", "mid"])
    # Rule 3: never lean bearish on a name that just had heavy selling into its lows
    # (that is washout territory), even if a quiet-slide signal fired a few bars earlier.
    for code in (("QUIET", "FAIL") if sz in bear_sizes and not wash_watch else ()):
        got = _recent(f, p, code, i, nD, heavy_t)
        if got:
            e0, en0, es0 = edge_for(evmap, code, sz)
            if e0 is not None and e0 > 0 and es0 == sz and en0 >= int((settings.get("points", {}) or {}).get("min_n_size", 50)):
                contra.append(f"{code} fired but on your list it was followed by {e0:+.2f}% vs normal in {sz} caps (n={en0})")
                continue   # the evidence says this pattern was not bearish in this size bucket
            j, back, lvl = got
            bear.append(Hit("D", code, back, f.index[j], float(f["vol_ratio"].iat[j]), float(f["ret"].iat[j]), lvl, 1 - dec * back))
    if bear:
        main = min(bear, key=lambda h: h.bars_ago)
        e, en, es = edge_for(evmap, main.code, sz)
        sh = settings.get("shorts", {}) or {}
        row = evmap.get((main.code, es if es in ("small", "mid", "large") else "all")) or {}
        t_stat = row.get("t")
        promoted = bool(e is not None and -e >= float(sh.get("promote_edge", 1.0))
                        and en >= int(sh.get("promote_min_n", 150))
                        and t_stat is not None and t_stat <= -float(sh.get("promote_t", 2.0)))
        when = "today" if main.bars_ago == 0 else f"{main.bars_ago}d ago"
        if main.code == "QUIET":
            reasons.append((RULES["R3"][0], f"Quiet slide into the 26-week low on light volume ({_fx(main.vr, 2)}x, {when}), "
                            "below falling 50/200-day averages with weak RS. The chat's quiet 26w lows did only about -0.4% vs normal."))
            inval = f"A close back above about {main.level * 1.03:.2f}, or a heavy-volume up day."
        else:
            reasons.append((RULES["R2"][0], f"Light-volume rally into a falling 50-day closed back down ({when}). "
                            "Light rallies tended to fade, but this extends 'distrust' and was not tested by the chat."))
            inval = f"A close above the rally high {main.level:.2f}, or a heavy-volume up day."
        if e is not None:
            reasons.append((RULES["EVID"][0], f"On your list this pattern in {es} averaged {e:+.2f}% vs normal over 20 days (n={en}); "
                            + (f" t={t_stat:+.1f}. " if t_stat is not None else " ")
                            + ("That supports a short." if promoted else "Not a reliable enough edge to call it a short "
                               "(needs about -1% or worse, n>=150 and t<=-2).")))
        if pd.notna(r["rs"]):
            reasons.append((RULES["R6"][0], f"RS vs SPY over 3-12 months {r['rs']:+.0f} pts."))
        one = {"QUIET": f"Quiet slide to 26w low on {main.vr:.2f}x vol", "FAIL": "Light-vol rally rejected at falling 50d"}[main.code]
        ebm, _ = eb_edge(evmap, main.code, sz, settings)
        oos = oos_for(evmap, main.code, sz)
        if oos[0] is not None:
            reasons.append((RULES["EVID"][0], f"Walk-forward out-of-sample after these no-new-longs calls in {sz} caps: "
                            f"{oos[0]:+.2f}% vs normal (n={oos[1]}); a short needs this to be clearly negative."))
            if oos[1] >= int(sh.get("promote_min_n", 150)) and oos[0] > -float(sh.get("promote_edge", 1.0)):
                promoted = False     # in-sample said short, out-of-sample did not confirm
        ex = {"exp": round(-ebm * reliability(evmap, settings), 3), "eb": round(ebm, 3), "oos": oos, "when": when}
        if not sh.get("allow_promote", False):
            promoted = False     # v2.3 (answer 3): out of sample these names beat normal (+0.85): a filter, never a short
        if promoted:
            exp = max(-ebm, 0.0) * reliability(evmap, settings)
            return mk("SHORT", main.code, "D", main.bars_ago, grade_for(exp, settings), -exp, one, inval,
                      main.level, "Defined risk only: put debit spread. Research/education only.", (e, en, es), bear, extra=ex)
        skip = "no-new-longs filter, not a trade call"
        return mk("BEAR", main.code, "D", main.bars_ago, "-", 0.0, one, inval, main.level, "", (e, en, es), bear, extra=ex)

    # ---- skip
    if unproven:
        h = unproven[0]
        e, en, es = edge_for(evmap, h.code, sz)
        ebh, _ = eb_edge(evmap, h.code, sz, settings)
        skip = (f"{LONG_SETUPS[h.code]} fired but has no measured edge in {sz} caps "
                f"({_fx(e, 2)}%, n={en}; shrunk {ebh:+.2f}%)")
    elif weekly_watch:
        skip = "heavy-volume up week without a daily breakout or reclaim: weekly watch"
    elif vetoed:
        skip = "weekly bar contradicts the daily setup (rule 4)"
    elif wash_watch:
        skip = "heavy selling into the lows: not a short (washout watch)"
    elif dont_chase:
        skip = "light-volume move: don't chase"
    elif contra:
        skip = "bearish pattern, but the evidence in this size bucket was not bearish"
    elif pd.notna(vr) and vr < heavy_t:
        skip = f"volume below {heavy_t:g}x average and no active setup"
    else:
        skip = "heavy volume but no clean structure"
    reasons.append(("Skip", skip[0].upper() + skip[1:] + ". No setup is a valid answer."))
    if wash_watch:
        reasons.append((RULES["R3"][0], wash_watch))
    if dont_chase:
        reasons.append((RULES["R2"][0], dont_chase))
    for c in contra:
        reasons.append((RULES["EVID"][0], c + ": not listed as bearish."))
    if weekly_watch:
        reasons.append((RULES["R4"][0], weekly_watch))
    return mk("SKIP", one=skip, extra={"when": wk_hit.label if (weekly_watch and wk_hit) else ""})


# ---------------------------------------------------------------- whole-universe scan

# from: pv scanner/engine.py:819
def analyse(df: pd.DataFrame, spy_close, settings: dict, last_volume_scale: float = 1.0):
    rules = settings.get("rules", {})
    f = compute_features(df, spy_close, rules, last_volume_scale)
    p = classify(f, rules)
    return f, p


# from: pv scanner/engine.py:826
def rs_percentiles(analysed: dict, names: list[str], date=None) -> dict[str, float]:
    vals = {}
    for t in names:
        f = analysed[t][0]
        if date is None:
            vals[t] = f["rs"].iloc[-1]
        else:
            s = f["rs"].loc[:date]
            vals[t] = s.iloc[-1] if len(s) and s.index[-1] >= pd.Timestamp(date) - pd.Timedelta(days=5) else np.nan
    s = pd.Series(vals, dtype=float)
    return (s.rank(pct=True) * 100).to_dict()


# from: pv scanner/engine.py:839
def scan(frames: dict[str, pd.DataFrame], settings: dict, meta: dict | None = None, sizes: dict | None = None,
         sources: dict[str, str] | None = None, volume_scale: dict[str, float] | None = None,
         evidence: dict | None = None, min_bars: int = 140, index_like=None):
    """Returns (picks DataFrame, {ticker: (features, patterns)})."""
    from .universe import is_index_like

    meta = meta or {}
    sizes = sizes or {}
    sources = sources or {}
    volume_scale = volume_scale or {}
    is_idx = index_like or (lambda t: is_index_like(t, settings))
    evmap = evidence_map(evidence)
    spy = frames.get("SPY")
    spy_close = spy["Close"] if spy is not None and not spy.empty else None
    analysed = {}
    for t, df in frames.items():
        if t.startswith("^") or df is None or len(df) < min_bars:
            continue
        try:
            analysed[t] = analyse(df, spy_close, settings, volume_scale.get(t, 1.0))
        except Exception:
            continue
    stock_names = [t for t in analysed if not is_idx(t)]
    rs_pct = rs_percentiles(analysed, stock_names)
    rows = []
    for t, (f, p) in analysed.items():
        m = meta.get(t)
        pk = evaluate(t, f, p, settings, -1, size=sizes.get(t), evmap=evmap,
                      rs_pct=None if pd.isna(rs_pct.get(t, np.nan)) else float(rs_pct[t]),
                      index_like=is_idx(t), source=sources.get(t, ""),
                      tv_symbol=getattr(m, "tv_symbol", t) if m else t,
                      lists=", ".join(getattr(m, "lists", []) or []) if m else "",
                      sections=", ".join(getattr(m, "sections", []) or []) if m else "")
        rows.append(pk.__dict__.copy())
    picks = pd.DataFrame(rows)
    if not picks.empty:
        order = {"LONG": 0, "SHORT": 1, "BEAR": 2, "SKIP": 3, "INDEX": 4}
        picks["_o"] = picks["side"].map(order)
        picks = picks.sort_values(["_o", "score", "vol_ratio"], ascending=[True, False, False]).drop(columns="_o").reset_index(drop=True)
    return picks, analysed
