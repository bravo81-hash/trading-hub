"""Stage 1b: chart state, realised volatility and ticker tier for every loaded ticker.

Different from the price-volume scan: it is not limited to heavy-volume days. It asks
"what did the chart just do?" so the structure builder can match a defined-risk
options structure to it. Uses only the daily bars already loaded (no extra data calls).

Research and education only, not personal financial advice. Look-only.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .options_math import hist_vol
from .universe import is_index_like

STATES = ["Fresh Breakout", "Jumped / Extended Today", "Pullback to Support", "Range / Chop"]
OTHER_STATES = ["Downtrend / Avoid", "No clear setup"]
HEDGE = "Hedge Candidate"          # v2.3: a separate panel flag, no longer a chart state (review #14)
TIERS = ["Index / Liquid ETF", "Mega-Cap Liquid", "High-Vol / Mid-Small / Scanner", "Range-Bound Cyclical"]
HEDGE_DEFAULT = ["SPY", "QQQ", "IWM", "SPX", "RUT"]
STATE_BASE = {"Fresh Breakout": 3.0, "Pullback to Support": 2.6, "Jumped / Extended Today": 2.2,
              "Range / Chop": 1.6}


# from: pv scanner/options_screen.py:29
def cfg(settings: dict) -> dict:
    return settings.get("options", {}) or {}


# from: pv scanner/options_screen.py:34
@dataclass
class ChartState:
    ticker: str
    state: str
    reasons: list[str]
    tier: str
    close: float
    date: str
    ret1: float
    ma20: float | None
    ma50: float | None
    ma200: float | None
    atr: float | None
    ext_atr: float | None          # (close - 20d MA) / ATR
    hv20: float | None
    hv60: float | None
    support: float | None          # nearest support below (20d/50d MA or 10-day swing low)
    swing_low10: float | None
    dollar_vol_m: float | None
    pv_badge: str = ""
    pv_tone: str = ""              # long | caution | bear | ""
    also: list[str] = field(default_factory=list)
    score: float = 0.0
    vix: float | None = None
    hedge: bool = False                 # v2.3: index/ETF hedge window (separate panel)
    hedge_reasons: list[str] = field(default_factory=list)
    brk_vol: float | None = None        # volume ratio on the breakout/reclaim bar
    adx14: float | None = None          # v2.4.4: Wilder ADX(14): < 20 = no trend either way
    atr_pct14: float | None = None      # v2.4.4: Wilder ATR(14) as % of the close
    atr_pctile: float | None = None     # v2.4.4: where today's ATR% sits in its own trailing ~1y (0 = calmest)
    atr_n: int = 0                      # v2.4.4: days in that ATR% history
    rng_hi20: float | None = None       # v2.4.5: prior 20-bar range high / low (excludes the last bar), for the
    rng_lo20: float | None = None       #         ITM diagonal's price-volume exits
    vol_r1: float | None = None         # v2.4.5: last bar's volume / the 50-day average
    vr5: float | None = None            # v2.4.5: 5-bar average of that ratio
    ret5: float | None = None           # v2.4.5: 5-bar % change
    partial: bool = False               # v2.4.6: the last bar is today's unfinished session bar
    flag_close: float | None = None     # v2.4.6: close of the bar the exit flags judge (last COMPLETED bar when partial)
    flag_date: str | None = None
    session_frac: float | None = None   # v2.4.6: share of the day's volume traded so far (partial bars only)
    so_far: dict | None = None          # v2.4.6: today's close / volume ratio (session-scaled) / vs the range, shown as 'so far'
    atr10_60: float | None = None       # v2.4.8 (trade plan): mean true range 10d / 60d; > 1.3 = vol EXPANDING (stand aside)
    rsi14: float | None = None          # v2.4.8: Wilder RSI(14) on the judged bar...
    rsi_rising: bool | None = None      #         ...and whether it is above its value 3 bars earlier
    wk_ema8: float | None = None        # v2.4.8: weekly (Friday) close EMA(8) / EMA(21), the LEAPS trend check
    wk_ema21: float | None = None
    low20_break5: bool | None = False   # v2.4.8: any completed close below its prior 20-day low in the last 5 bars (None = unknown, v2.5.1)
    ema8_21_gap: float | None = None    # v2.4.9: daily EMA(8) minus EMA(21) as % of the close (the dynamic short's trend mode)
    ema_mode: str | None = None         # v2.5.1: up / flat / down with hysteresis (walked over the last 60 bars; no daily flapping)

    def to_dict(self) -> dict:
        return asdict(self)


# from: pv scanner/options_screen.py:87
def _f(x):
    try:
        x = float(x)
        return x if np.isfinite(x) else None
    except (TypeError, ValueError):
        return None


# from: pv scanner/options_screen.py:95
def _wilder(x: pd.Series, n: int) -> pd.Series:
    return x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


# from: pv scanner/options_screen.py:99
def adx_atr(f: pd.DataFrame, n: int = 14, lookback: int = 252) -> dict:
    """v2.4.4: Wilder ADX(n), ATR(n) as % of the close, and that ATR%'s percentile in its own trailing `lookback` days
    (share of earlier days with a lower ATR%; needs 60+ days, else None)."""
    out = {"adx14": None, "atr_pct14": None, "atr_pctile": None, "atr_n": 0}
    if f is None or len(f) < 2 * n + 2:
        return out
    h, l, c = f["High"].astype(float), f["Low"].astype(float), f["Close"].astype(float)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    up, dn = h.diff(), -l.diff()
    pdm = up.where((up > dn) & (up > 0), 0.0)
    ndm = dn.where((dn > up) & (dn > 0), 0.0)
    atr = _wilder(tr, n)
    pdi = 100 * _wilder(pdm, n) / atr
    ndi = 100 * _wilder(ndm, n) / atr
    dx = (100 * (pdi - ndi).abs() / (pdi + ndi)).replace([np.inf, -np.inf], np.nan)
    adx = _wilder(dx.dropna(), n)
    atrp = (atr / c * 100).dropna()
    out["adx14"] = None if adx.empty else _f(round(float(adx.iloc[-1]), 1))
    if not atrp.empty:
        out["atr_pct14"] = round(float(atrp.iloc[-1]), 2)
        hist = atrp.iloc[-(lookback + 1):-1]
        out["atr_n"] = int(len(hist))
        if len(hist) >= 60:
            out["atr_pctile"] = round(float((hist < atrp.iloc[-1]).mean() * 100), 0)
    return out


# from: pv scanner/options_screen.py:126
def tier_for(ticker: str, size: dict | None, dollar_vol_m: float | None, state: str, settings: dict) -> str:
    c = cfg(settings)
    t = ticker.upper()
    if is_index_like(t, settings) or t in {"SPX", "RUT", "NDX", "XSP"}:
        return "Index / Liquid ETF"
    cyc = {str(x).upper() for x in (c.get("cyclical") or [])}
    cap = (size or {}).get("cap")
    mega_cap = float(c.get("mega_cap_b", 150)) * 1e9
    if (cap and cap >= mega_cap) or (dollar_vol_m or 0) >= float(c.get("mega_dollar_vol_m", 3000)):
        return "Mega-Cap Liquid"
    if t in cyc or state == "Range / Chop":
        return "Range-Bound Cyclical"
    return "High-Vol / Mid-Small / Scanner"


# from: pv scanner/options_screen.py:141
def pv_badge(pick: dict | None) -> tuple[str, str]:
    if not pick:
        return "", ""
    if pick.get("side") == "LONG":
        return f"PV: {pick.get('setup_name') or pick.get('setup')}", "long"
    if pick.get("washout_watch"):
        return "PV: washout watch", "caution"
    if pick.get("dont_chase"):
        return "PV: don't chase (light volume)", "caution"
    if pick.get("side") in ("BEAR", "SHORT"):
        return "PV: no-new-longs filter", "bear"
    if pick.get("weekly_watch"):
        return "PV: weekly watch", "caution"
    return "", ""


# from: pv scanner/options_screen.py:157
def exit_metrics(f: pd.DataFrame, now=None, vol_scaled: bool = False) -> dict:
    """v2.4.6 (review: exit flags read today's unfinished bar as a full day). The ITM diagonal's price-volume exit
    inputs. During the session the last bar is partial: the flags are judged on the last COMPLETED bar and today's is
    returned separately as 'so_far' with its volume divided by timeutil.session_fraction (early-close aware).
    `vol_scaled`: the frame's last-bar volume was already projected to a full day (analysed frames in a live run)."""
    from .timeutil import is_session_open, now_et, session_fraction
    close, high, low = f["Close"].astype(float), f["High"].astype(float), f["Low"].astype(float)
    vol = f["Volume"].astype(float)
    n = now_et(now)
    last = pd.Timestamp(f.index[-1]).date()
    partial = bool(is_session_open(n) and last == n.date() and len(f) > 62)
    frac = session_fraction(n) if partial else None
    j = len(f) - 2 if partial else len(f) - 1                       # the bar the flags judge
    vavg = vol.rolling(50, min_periods=20).mean().shift(1)
    ratio = vol / vavg
    if partial and not vol_scaled:
        ratio_today = float(ratio.iloc[-1]) / frac if frac else None
    elif partial:
        ratio_today = float(ratio.iloc[-1])
    else:
        ratio_today = None
    out = {"partial": partial, "session_frac": None if frac is None else round(frac, 2), "so_far": None,
           "flag_close": _f(close.iloc[j]), "flag_date": pd.Timestamp(f.index[j]).strftime("%Y-%m-%d"),
           "rng_hi20": _f(high.iloc[j - 20:j].max()), "rng_lo20": _f(low.iloc[j - 20:j].min()),
           "vol_r1": None if _f(ratio.iloc[j]) is None else round(float(ratio.iloc[j]), 2),
           "vr5": _f(ratio.iloc[j - 4:j + 1].mean()), "ret5": round((float(close.iloc[j]) / float(close.iloc[j - 5]) - 1) * 100, 2)}
    if out["vr5"] is not None:
        out["vr5"] = round(out["vr5"], 2)
    if partial:
        out["so_far"] = {"close": _f(close.iloc[-1]), "vol_ratio": None if ratio_today is None or not np.isfinite(ratio_today)
                         else round(ratio_today, 2), "frac": round(frac, 2),
                         "vs_range": ("above" if close.iloc[-1] > out["rng_hi20"] else
                                      "below" if close.iloc[-1] < out["rng_lo20"] else "inside")}
    return out


# from: pv scanner/options_screen.py:193
def ema_mode_walk(gaps: list[float], band: float = 0.5, hyst: float = 0.15) -> str | None:
    """v2.5.1 (review R6): the dynamic short's trend mode from a run of daily EMA8-EMA21 gaps (% of price), with hysteresis:
    'flat' becomes 'up' / 'down' only beyond band + hyst, and returns to 'flat' only inside band - hyst."""
    if not gaps:
        return None
    mode = "flat"
    for gp in gaps:
        if gp > band + hyst or (mode == "up" and gp >= band - hyst):
            mode = "up"
        elif gp < -(band + hyst) or (mode == "down" and gp <= -(band - hyst)):
            mode = "down"
        else:
            mode = "flat"
    return mode


# from: pv scanner/options_screen.py:209
def plan_metrics(f: pd.DataFrame, partial: bool = False, band: float = 0.5, hyst: float = 0.15) -> dict:
    """v2.4.8 (ITM diagonal trade plan): vol state (ATR10/ATR60 from simple true-range means, as backtested), RSI(14) and
    its 3-bar direction, weekly EMA 8/21, and a close below the prior 20-day low in the last 5 bars. Judged on the last
    COMPLETED bar when today's bar is still forming."""
    out = {"atr10_60": None, "rsi14": None, "rsi_rising": None, "wk_ema8": None, "wk_ema21": None, "low20_break5": None,
           "ema8_21_gap": None, "ema_mode": None}
    g = f.iloc[:-1] if partial and len(f) > 1 else f
    if g is None or len(g) < 65:
        return out
    h, l, c = g["High"].astype(float), g["Low"].astype(float), g["Close"].astype(float)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    a10, a60 = _f(tr.rolling(10).mean().iloc[-1]), _f(tr.rolling(60).mean().iloc[-1])
    if a10 is not None and a60:
        out["atr10_60"] = round(a10 / a60, 2)
    d = c.diff()
    rs = _wilder(d.clip(lower=0), 14) / _wilder(-d.clip(upper=0), 14)
    rsi = 100 - 100 / (1 + rs)
    r0, r3 = _f(rsi.iloc[-1]), _f(rsi.iloc[-4])
    out["rsi14"] = None if r0 is None else round(r0, 1)
    out["rsi_rising"] = None if r0 is None or r3 is None else bool(r0 > r3)
    try:
        wk = c.resample("W-FRI").last().dropna()
        if len(wk) >= 21:
            out["wk_ema8"] = _f(round(float(wk.ewm(span=8, adjust=False).mean().iloc[-1]), 2))
            out["wk_ema21"] = _f(round(float(wk.ewm(span=21, adjust=False).mean().iloc[-1]), 2))
    except (TypeError, ValueError):
        pass
    e8, e21 = _f(c.ewm(span=8, adjust=False).mean().iloc[-1]), _f(c.ewm(span=21, adjust=False).mean().iloc[-1])
    if e8 is not None and e21 is not None and float(c.iloc[-1]):
        out["ema8_21_gap"] = round((e8 - e21) / float(c.iloc[-1]) * 100, 2)
    # v2.5.1 (review R6): the trend mode walks the last 60 daily gaps with hysteresis: it leaves 'flat' only beyond
    # band + hyst and returns to 'flat' only inside band - hyst, so a gap hovering at the 0.5% line does not flip the short's
    # delta band every day. Deterministic from the bars (no stored state).
    gaps = ((c.ewm(span=8, adjust=False).mean() - c.ewm(span=21, adjust=False).mean()) / c * 100).iloc[-60:]
    out["ema_mode"] = ema_mode_walk(gaps.dropna().tolist(), band, hyst)
    lo20 = l.rolling(20).min().shift(1)
    out["low20_break5"] = bool((c.iloc[-5:] < lo20.iloc[-5:]).any())
    return out


# from: pv scanner/options_screen.py:249
def classify(ticker: str, f: pd.DataFrame, settings: dict, size: dict | None = None, vix: float | None = None,
             pick: dict | None = None, now=None, vol_scaled: bool = False) -> ChartState | None:
    """Chart state on the last bar of f (an analysed frame or raw OHLCV)."""
    c = cfg(settings)
    if f is None or len(f) < 60:
        return None
    close = f["Close"].astype(float)
    high, low, vol = f["High"].astype(float), f["Low"].astype(float), f["Volume"].astype(float)
    i = len(f) - 1
    cl = float(close.iloc[i])
    ma20s = close.rolling(20).mean()
    ma50s = close.rolling(50).mean()
    ma200s = close.rolling(200, min_periods=150).mean()
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr = _f(tr.rolling(20, min_periods=10).mean().iloc[i])
    ma20, ma50, ma200 = _f(ma20s.iloc[i]), _f(ma50s.iloc[i]), _f(ma200s.iloc[i])
    ret1 = (cl / float(close.iloc[i - 1]) - 1) * 100
    ma50_slope = (ma50 / _f(ma50s.iloc[i - 10]) - 1) * 100 if ma50 and _f(ma50s.iloc[i - 10]) else 0.0
    ma20_slope = (ma20 / _f(ma20s.iloc[i - 10]) - 1) * 100 if ma20 and _f(ma20s.iloc[i - 10]) else 0.0
    ext = (cl - ma20) / atr if ma20 and atr else None
    ext_pct = (cl / ma20 - 1) * 100 if ma20 else 0.0
    vavg = vol.rolling(50, min_periods=20).mean().shift(1)
    vr5 = _f((vol / vavg).iloc[-5:].mean())
    dv = _f((close * vol).rolling(20, min_periods=10).mean().iloc[i] / 1e6)
    swing_low10 = _f(low.iloc[-10:].min())
    hi26_prior = high.rolling(126, min_periods=60).max().shift(1)
    reasons, also = [], []
    uptrend = bool(ma50 and cl > ma50 and ma50_slope > 0) or bool(ma200 and cl > ma200 and ma50 and ma50 > ma200)

    stretched = (ext is not None and ext > float(c.get("fresh_max_ext_atr", 1.5))) or ext_pct > float(c.get("fresh_max_ext_pct", 5.0))
    fresh_bars = int(c.get("fresh_bars", 3))
    brk_ago = reclaim_ago = None
    for k in range(fresh_bars):
        j = i - k
        if brk_ago is None and _f(hi26_prior.iloc[j]) and close.iloc[j] > hi26_prior.iloc[j]:
            brk_ago = k
        if reclaim_ago is None and _f(ma50s.iloc[j]) and _f(ma50s.iloc[j - 1]) and close.iloc[j] > ma50s.iloc[j] \
                and close.iloc[j - 1] <= ma50s.iloc[j - 1]:
            reclaim_ago = k
    holding = bool(ma50 and cl > ma50)
    jumped = ret1 >= float(c.get("jump_day_pct", 3.0)) or (
        uptrend and ((ext is not None and ext > float(c.get("extended_atr", 1.5))) or ext_pct > float(c.get("extended_pct", 6.0))))

    hedge_names = {str(x).upper() for x in (c.get("hedge_tickers") or HEDGE_DEFAULT)}
    bounce3 = (cl / float(close.iloc[i - 3]) - 1) * 100
    vix_hot = vix is not None and vix >= float(c.get("hedge_vix", 18))

    r20 = (high.iloc[-20:].max() - low.iloc[-20:].min()) / cl * 100
    r60 = (high.iloc[-60:].max() - low.iloc[-60:].min()) / cl * 100
    near = lambda ma: ma and (abs(cl / ma - 1) * 100 <= float(c.get("pullback_pct", 1.5)) or
                              (atr and abs(cl - ma) <= float(c.get("pullback_atr", 0.75)) * atr))
    off_high = (high.iloc[-20:].max() - cl) / atr if atr else 0

    state = None
    hedge, hedge_reasons = False, []
    if ticker.upper() in hedge_names and (ret1 > 0 or bounce3 >= 2.0):
        hedge = True                    # v2.3: flag only; the ETF still gets its own chart state below
        hedge_reasons.append(f"Index/ETF {'up ' + format(ret1, '+.1f') + '% today' if ret1 > 0 else 'bounced ' + format(bounce3, '+.1f') + '% in 3 days'}: "
                       "a green day is when downside protection is cheapest to set up")
        hedge_reasons.append(f"VIX {vix:.1f} ≥ {c.get('hedge_vix', 18)}: elevated IV makes the funding call spread pay more" if vix_hot
                       else (f"VIX {vix:.1f} is below {c.get('hedge_vix', 18)}: hedge credit is thinner" if vix is not None else "VIX not loaded"))
    # v2.3 (review #3): the breakout/reclaim bar itself must be heavy (>= 1.5x the 50-day average), the method's rule 2
    sig_ago = [k for k in (brk_ago, reclaim_ago) if k is not None]
    brk_vol = max((_f(vol.iloc[i - k] / vavg.iloc[i - k]) or 0.0) for k in sig_ago) if sig_ago else None
    heavy = brk_vol is not None and brk_vol >= float(c.get("fresh_min_vol_ratio", 1.5))
    if state is None and sig_ago and holding and not stretched and ret1 < float(c.get("jump_day_pct", 3.0)) and not heavy:
        state = "No clear setup"
        reasons.append(f"Light-volume {'26-week breakout' if brk_ago is not None else '50-day reclaim'} "
                       f"({brk_vol or 0:.2f}x the 50-day average, needs {float(c.get('fresh_min_vol_ratio', 1.5)):g}x): "
                       "the method distrusts light breakouts (-0.53% all sizes, -1.96% mid caps over 20 days)")
    if state is None and sig_ago and holding and not stretched and ret1 < float(c.get("jump_day_pct", 3.0)):
        state = "Fresh Breakout"
        if brk_ago is not None:
            reasons.append(f"Closed above its prior 26-week high {'today' if brk_ago == 0 else f'{brk_ago} bar(s) ago'}")
        if reclaim_ago is not None:
            reasons.append(f"Reclaimed the 50-day MA {'today' if reclaim_ago == 0 else f'{reclaim_ago} bar(s) ago'}")
        reasons.append(f"Breakout-bar volume {brk_vol:.2f}x the 50-day average (needs {float(c.get('fresh_min_vol_ratio', 1.5)):g}x)")
        reasons.append(f"Not stretched: {ext_pct:+.1f}% / {ext if ext is not None else 0:+.1f} ATR from the 20-day MA")
    if state is None and jumped and not holding:
        # v2.3 (review #5): a big up day below the 50-day is a bounce in a downtrend, not a bullish setup
        state = "Downtrend / Avoid"
        reasons.append(f"Up {ret1:+.1f}% but still below the 50-day MA: in the source chat heavy-volume bounces below the "
                       "50-day led to more downside (QQQ, IWM). No bullish structure on a bounce.")
    if state is None and jumped:
        state = "Jumped / Extended Today"
        if ret1 >= float(c.get("jump_day_pct", 3.0)):
            reasons.append(f"Up {ret1:+.1f}% on the last bar: calls get bid up and a 1-3 day pullback is common")
        if ext is not None:
            reasons.append(f"{abs(ext_pct):.1f}% ({abs(ext):.1f} ATR) {'above' if ext_pct >= 0 else 'below'} the 20-day MA, "
                           "holding above the 50-day")
        if brk_ago is not None or reclaim_ago is not None:
            also.append("also a fresh breakout/reclaim, but stretched")
    if state is None and uptrend and (near(ma20) or near(ma50)) and off_high >= 1.0 and (vr5 is None or vr5 < 1.0):
        state = "Pullback to Support"
        which = "20-day" if near(ma20) else "50-day"
        reasons.append(f"Uptrend (above a rising 50-day) pulled back to the {which} MA, {off_high:.1f} ATR off its 20-day high")
        reasons.append(f"Lighter volume on the pullback ({vr5:.2f}x the 50-day average over 5 bars)" if vr5 else "Volume n/a")
    if state is None and r60 > 0 and r20 / r60 <= float(c.get("range_ratio", 0.5)) and abs(ma20_slope) < float(c.get("range_slope_pct", 1.5)):
        state = "Range / Chop"
        reasons.append(f"20-day range {r20:.1f}% vs 60-day {r60:.1f}% with a flat 20-day MA ({ma20_slope:+.1f}% over 10 bars)")
    if state is None:
        if ma50 and ma200 and cl < ma50 < ma200:
            state = "Downtrend / Avoid"
            reasons.append("Below a falling 50-day and the 200-day: no bullish structure fits")
        else:
            state = "No clear setup"
            reasons.append("No breakout, pullback, range or hedge condition on the last bar")

    support_cands = [x for x in (ma20, ma50, swing_low10) if x and x < cl]
    support = max(support_cands) if support_cands else swing_low10
    pb, tone = pv_badge(pick)
    cs = ChartState(
        ticker=ticker, state=state, reasons=reasons, tier=tier_for(ticker, size, dv, state, settings),
        close=round(cl, 2), date=pd.Timestamp(f.index[-1]).strftime("%Y-%m-%d"), ret1=round(ret1, 2),
        ma20=ma20, ma50=ma50, ma200=ma200, atr=atr, ext_atr=None if ext is None else round(ext, 2),
        hv20=hist_vol(close.values, 20), hv60=hist_vol(close.values, 60), support=support, swing_low10=swing_low10,
        dollar_vol_m=dv, pv_badge=pb, pv_tone=tone, also=also, vix=vix, hedge=hedge, hedge_reasons=hedge_reasons,
        brk_vol=None if brk_vol is None else round(brk_vol, 2), **adx_atr(f),
        **exit_metrics(f, now, vol_scaled))
    _ic = (cfg(settings).get("itm_diag") or {})
    for k2, v2 in plan_metrics(f, cs.partial, float(_ic.get("dynamic_flat_band_pct", 0.5)),
                               float(_ic.get("dynamic_hysteresis_pct", 0.15))).items():
        cs.__dict__[k2] = v2       # dataclass field update (no dynamic setattr: order guard)
    cs.score = score(cs, settings)
    return cs


# from: pv scanner/options_screen.py:376
def score(cs: ChartState, settings: dict) -> float:
    if cs.state not in STATE_BASE:
        return 0.0
    s = STATE_BASE[cs.state]
    s += {"long": 1.5, "caution": -0.5, "bear": -1.0}.get(cs.pv_tone, 0.0)
    # v2.3 (review #10): liquidity is a gate (finalists' floor + the chain's friction), not a reason to rank mega-caps
    # first; it is only a small tie-breaker now ($10B/day -> +0.25)
    s += min(0.25, np.log10(max(cs.dollar_vol_m or 1, 1)) / 16)
    return round(float(s), 3)


# from: pv scanner/options_screen.py:387
def screen(bundle: dict, settings: dict, held: set[str] | None = None) -> list[ChartState]:
    """Every loaded ticker with at least 60 bars, best first. Index-only regime series (^VIX) are skipped."""
    vix = ((bundle.get("regime") or {}).get("vix") or {}).get("level")
    picks = bundle.get("picks")
    pmap = {r["ticker"]: r for r in picks.to_dict("records")} if picks is not None and not picks.empty else {}
    out = []
    for t, (f, _p) in bundle["analysed"].items():
        if t.startswith("^"):
            continue
        cs = classify(t, f, settings, (bundle.get("sizes") or {}).get(t), vix, pmap.get(t),
                      vol_scaled=bool(bundle.get("projected")))
        if cs:
            out.append(cs)
    out.sort(key=lambda x: (-x.score, x.ticker))
    return out


# from: pv scanner/options_screen.py:404
def hedges(states: list[ChartState], settings: dict) -> list[ChartState]:
    """Index/ETF names in a hedge window (green day or 3-day bounce), VIX-hot first. Separate from the finalists."""
    hv = float(cfg(settings).get("hedge_vix", 18))
    out = [s for s in states if s.hedge]
    out.sort(key=lambda s: (-(1 if (s.vix or 0) >= hv else 0), -(s.dollar_vol_m or 0)))
    return out


# from: pv scanner/options_screen.py:412
def finalists(states: list[ChartState], settings: dict, include: list[str] | None = None,
              hide: set[str] | None = None, allowed_states: list[str] | None = None) -> list[ChartState]:
    """Top-N actionable names (liquidity floor applied) plus any manually requested tickers."""
    c = cfg(settings)
    n = int(c.get("finalists", 12))
    min_dv = float(c.get("min_dollar_vol_m", 50))
    min_px = float(c.get("min_price", 10))
    allowed = set(allowed_states or STATES)
    hide = {h.upper() for h in (hide or set())}
    inc = [x.upper() for x in (include or [])]
    pool = [s for s in states if s.state in allowed and s.state in STATE_BASE and s.ticker not in hide
            and (s.dollar_vol_m or 0) >= min_dv and s.close >= min_px]
    top = pool[:n]
    extra = [s for s in states if s.ticker in inc and s not in top]
    return extra + top
