"""D1 regime banner (PV) and D2 validated big-move signals (FLY).

D1 is a heuristic tally (context, not timing); D2's seven signals and hit rates were validated out of
sample (SPX, >3% close-to-close move within 3 sessions, 1990-2026; base rate 5.19%). D1 returns a
semantic `tone` (green / amber / red) instead of PV's hex colours, so the UI uses theme tokens.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

# from: PV settings.yaml regime:
PV_REGIME = {"indexes": ["SPY", "QQQ", "IWM"], "vix": "^VIX", "dist_lookback": 25, "dist_min_drop_pct": 0.2,
             "panic_down_vol_share": 0.9}
PV_ETFS = ["SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLV", "XLE", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH", "XHB"]
# from: FLY settings.yaml tail_signals: / validated_stats:
FLY_SETTINGS = {
    "tail_signals": {"vix_high": 30.0, "vix_term_min_vix": 20.0, "ma200_deep_pct": -10.0, "rv10": 25.0, "atr_pct": 2.0,
                     "prev_big_move": 3.0, "prev_big_lookback": 5},
    "validated_stats": {"base_rate_pct": 5.19, "signals": [
        {"id": "ma200_deep", "label": "SPX more than 10% below its 200-day", "precision_pct": 47.0, "lift": 9.05, "recall": 0.557},
        {"id": "vix_high", "label": "VIX above 30", "precision_pct": 40.3, "lift": 7.77, "recall": 0.726},
        {"id": "prev_big_and_vix20", "label": "A move over 3% in the last 5 sessions, and VIX above 20", "precision_pct": 37.5, "lift": 7.22, "recall": 0.627},
        {"id": "vix_gt_vix3m", "label": "VIX above VIX3M, and VIX above 20", "precision_pct": 35.8, "lift": 6.9, "recall": 0.498},
        {"id": "prev_big", "label": "A move over 3% in the last 5 sessions", "precision_pct": 36.1, "lift": 6.94, "recall": 0.627},
        {"id": "rv10", "label": "10-day realised vol above 25%", "precision_pct": 31.4, "lift": 6.05, "recall": 0.731},
        {"id": "atr", "label": "ATR(14) above 2% of price", "precision_pct": 31.2, "lift": 6.0, "recall": 0.756}]},
}


# ================================================================== D1 (PV)
# from: PV scanner/regime.py:18
def distribution_days(df: pd.DataFrame, lookback: int = 25, min_drop_pct: float = 0.2) -> pd.Series:
    """Boolean series: down >= min_drop_pct on higher volume than the prior day."""
    ret = df["Close"].pct_change() * 100
    dd = (ret <= -abs(min_drop_pct)) & (df["Volume"] > df["Volume"].shift(1)) & (df["Volume"] > 0)
    return dd


# from: PV scanner/regime.py:25
def index_read(df: pd.DataFrame, lookback: int = 25, min_drop_pct: float = 0.2) -> dict:
    c = df["Close"]
    ma50 = c.rolling(50).mean()
    ma200 = c.rolling(200).mean()
    dd = distribution_days(df, lookback, min_drop_pct)
    last = float(c.iloc[-1])
    hi = float(df["High"].iloc[-252:].max())
    return {
        "close": last,
        "chg_pct": float(c.pct_change().iloc[-1] * 100),
        "vs50": float((last / ma50.iloc[-1] - 1) * 100) if pd.notna(ma50.iloc[-1]) else np.nan,
        "vs200": float((last / ma200.iloc[-1] - 1) * 100) if pd.notna(ma200.iloc[-1]) else np.nan,
        "ma50_above_200": bool(ma50.iloc[-1] > ma200.iloc[-1]) if pd.notna(ma200.iloc[-1]) else None,
        "dist_days": int(dd.iloc[-lookback:].sum()),
        "off_high_pct": (last / hi - 1) * 100,
        "vol_ratio": float(df["Volume"].iloc[-1] / df["Volume"].iloc[-51:-1].mean()) if df["Volume"].iloc[-51:-1].mean() > 0 else np.nan,
    }


# from: PV scanner/regime.py:44
def breadth_proxy(frames: dict[str, pd.DataFrame], tickers: list[str], panic_share: float = 0.9) -> dict | None:
    """Share of the watchlist's dollar volume in falling stocks on the last bar.

    A stand-in for the NYSE 90% down-volume 'panic day' (true NYSE up/down
    volume is not in the free data). Uses only stocks, not ETFs.
    """
    down = total = 0.0
    n = 0
    last_dates = [frames[t].index[-1] for t in tickers if t in frames and len(frames[t]) > 2]
    if not last_dates:
        return None
    day = max(last_dates)
    for t in tickers:
        df = frames.get(t)
        if df is None or len(df) < 3 or df.index[-1] != day:
            continue
        c0, c1, v = df["Close"].iloc[-2], df["Close"].iloc[-1], df["Volume"].iloc[-1]
        dv = float(c1 * v)
        total += dv
        n += 1
        if c1 < c0:
            down += dv
    if total <= 0 or n < 10:
        return None
    share = down / total
    return {"down_share": share, "panic": share >= panic_share, "n": n, "date": day}


# from: PV scanner/regime.py:72
def regime_summary(frames: dict[str, pd.DataFrame], settings: dict, stock_tickers: list[str]) -> dict:
    cfg = settings.get("regime", {})
    lb = int(cfg.get("dist_lookback", 25))
    drop = float(cfg.get("dist_min_drop_pct", 0.2))
    idx = {}
    wanted = list(cfg.get("indexes", ["SPY", "QQQ", "IWM"]))
    for t in wanted:
        df = frames.get(t)
        if df is not None and len(df) >= 210:
            idx[t] = index_read(df, lb, drop)
    vix = None
    vdf = frames.get(cfg.get("vix", "^VIX"))
    if vdf is not None and len(vdf) > 6:
        vix = {
            "level": float(vdf["Close"].iloc[-1]),
            "chg5": float(vdf["Close"].iloc[-1] - vdf["Close"].iloc[-6]),
            "pct_rank_1y": float((vdf["Close"].iloc[-252:] <= vdf["Close"].iloc[-1]).mean() * 100),
        }
    breadth = breadth_proxy(frames, stock_tickers, float(cfg.get("panic_down_vol_share", 0.9)))

    # Simple tally; context, not timing.
    pts = 0
    for t, r in idx.items():
        pts += 1 if r["vs50"] > 0 else -1
        pts += 1 if r["vs200"] > 0 else -1
    if vix:
        pts += 1 if vix["level"] < 18 else (-2 if vix["level"] >= 30 else (-1 if vix["level"] >= 22 else 0))
    # Distribution days: information only (no points), per the chat.
    lacking = [t for t in wanted if t not in idx]
    if lacking:  # a partial tally can cross the fixed thresholds: no call until every index is in
        label, colour = "Incomplete", "amber"
        lean = f"Not called: needs 210 days of {', '.join(lacking)}. The tally of the others is shown but not labelled."
    elif pts >= 4:
        label, colour = "Risk-on", "green"
        lean = "Tailwind for long setups."
    elif pts <= -4:
        label, colour = "Risk-off", "red"
        lean = "Headwind for longs: be picky (fresh 50d reclaims and 26w breakouts), smaller size. Washout watch is in play; shorts stay a watch list."
    else:
        label, colour = "Mixed", "amber"
        lean = "No strong tailwind either way: let each stock's own volume and weekly bar decide."
    sectors = {}
    spy = frames.get("SPY")
    for t in settings.get("universe", {}).get("etf", []):
        if t in ("SPY", "QQQ", "IWM", "DIA"):
            continue
        df = frames.get(t)
        if df is None or spy is None or len(df) < 70:
            continue
        s = spy["Close"].reindex(df.index).ffill()
        sectors[t] = float(((df["Close"].iloc[-1] / df["Close"].iloc[-64]) - (s.iloc[-1] / s.iloc[-64])) * 100)
    notes = [
        "Distribution days are information only: in the chat, 5+ in 25 sessions was followed by normal returns.",
    ]
    if breadth and breadth.get("panic"):
        notes.insert(0, "Panic-day proxy fired: mildly bullish context. After 90% down-volume days SPY averaged "
                        "+1.0% over 10 days vs +0.4% normal, but 41% of the time it fell another 3% first.")
    return {"indexes": idx, "vix": vix, "breadth": breadth, "label": label, "tone": colour, "validated": False,
            "lean": lean, "points": pts, "notes": notes, "sectors": dict(sorted(sectors.items(), key=lambda kv: -kv[1]))}


# ================================================================== D2 (FLY)
# from: FLY regime.py:17
def wilder_rsi(close: pd.Series, period: int = 14) -> float:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    # Wilder / Connors-style smoothing via EWM with alpha = 1/period
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    val = rsi.iloc[-1]
    return float(val) if pd.notna(val) else float("nan")


# from: FLY regime.py:30
def fly_realised_vol(close: pd.Series, window: int = 10) -> float:
    log_rets = np.log(close / close.shift(1))
    if log_rets.tail(window).dropna().shape[0] < max(3, window // 2):
        return float("nan")
    return float(log_rets.tail(window).std() * np.sqrt(252.0) * 100.0)


# from: FLY regime.py:37
def fly_atr_pct(df: pd.DataFrame, period: int = 14) -> float:
    """Average true range as a percent of close. Needs High, Low, Close."""
    need = {"High", "Low", "Close"}
    if not need.issubset(df.columns):
        # fall back to close-to-close range
        tr = df["Close"].diff().abs()
    else:
        prev = df["Close"].shift(1)
        tr = pd.concat(
            [
                (df["High"] - df["Low"]),
                (df["High"] - prev).abs(),
                (df["Low"] - prev).abs(),
            ],
            axis=1,
        ).max(axis=1)
    atr = tr.ewm(alpha=1.0 / period, adjust=False).mean().iloc[-1]
    close = float(df["Close"].iloc[-1])
    if not pd.notna(atr) or close <= 0:
        return float("nan")
    return float(atr / close * 100.0)


# from: FLY regime.py:60
def true_percentile(series: pd.Series, value: float) -> float:
    """Percentile rank of `value` in `series` (fraction of observations at or below)."""
    s = series.dropna()
    if s.empty or not np.isfinite(value):
        return float("nan")
    return float((s <= value).mean() * 100.0)


@dataclass
class SignalState:
    id: str
    label: str
    on: bool | None  # None: an input it needs is missing or stale on the SPX date (never "off")
    value: str
    precision_pct: float
    lift: float
    recall: float


@dataclass
class Regime:
    spot: float
    sma200: float
    dist_ma200_pct: float
    rsi2: float
    rsi14: float
    rv10: float
    rv20: float
    atr_pct: float
    vix: float
    vix9d: float
    vix3m: float
    vix6m: float
    vix3m_percentile: float
    vix_vix3m_ratio: float
    vix9d_vix_ratio: float
    vix6m_vix3m_spread: float
    prev_big3: bool
    prev_big3_max: float
    signals: list[SignalState] = field(default_factory=list)
    as_of: str = ""
    source: str = ""

    @property
    def on_ids(self) -> set[str]:
        return {s.id for s in self.signals if s.on}

    @property
    def independent_on_ids(self) -> set[str]:
        """Signal ids that count toward the cluster, after dropping parents
        of a more-specific nested signal that is also on.

        ``prev_big_and_vix20`` is a subset of ``prev_big``. Counting both as
        two would let a single >3% session trip the cluster on its own.
        """
        return dedupe_signal_ids(self.on_ids)

    @property
    def n_on(self) -> int:
        return len(self.independent_on_ids)

    @property
    def n_on_raw(self) -> int:
        return sum(1 for s in self.signals if s.on)

    @property
    def cluster(self) -> bool:
        return self.n_on >= 2

    @property
    def strong_cluster(self) -> bool:
        return self.n_on >= 3

    def independent_on(self) -> list[SignalState]:
        ids = self.independent_on_ids
        return [s for s in self.signals if s.on and s.id in ids]


# Nested / overlapping validated signals: child → parent.
# When the child is on, the parent is too, and must not be counted twice.
NESTED_SIGNALS: dict[str, str] = {
    "prev_big_and_vix20": "prev_big",
}


# from: FLY regime.py:145
def dedupe_signal_ids(on_ids: set[str], nested: dict[str, str] | None = None) -> set[str]:
    """Drop a parent id when a more-specific child that implies it is also on."""
    ids = set(on_ids)
    for child, parent in (nested or NESTED_SIGNALS).items():
        if child in ids and parent in ids:
            ids.discard(parent)
    return ids


# from: FLY regime.py:154
def analyse_regime(spx: pd.DataFrame, vix: pd.Series, vix9d: pd.Series | None,
                   vix3m: pd.Series, vix6m: pd.Series | None,
                   settings: dict, as_of: str = "", source: str = "") -> Regime:
    cfg = settings["tail_signals"]
    close = spx["Close"]
    spot = float(close.iloc[-1])
    sma200 = float(close.rolling(200).mean().iloc[-1])
    dist = (spot / sma200 - 1.0) * 100.0 if sma200 and pd.notna(sma200) else float("nan")
    rsi2 = wilder_rsi(close, 2)
    rsi14 = wilder_rsi(close, 14)
    rv10 = fly_realised_vol(close, 10)
    rv20 = fly_realised_vol(close, 20)
    atrp = fly_atr_pct(spx, 14)

    day = close.index[-1]

    def last(s):
        """The reading on the SPX date, or the latest within 4 calendar days before it; else missing.
        A missing CBOE series is never replaced by VIX (it would fake a ratio of 1)."""
        if s is None:
            return float("nan")
        s = s.dropna()
        s = s[s.index <= day]
        if not len(s) or (day - s.index[-1]).days > 4:
            return float("nan")
        return float(s.iloc[-1])

    vix_px = last(vix)
    vix9d_px = last(vix9d)
    vix3m_px = last(vix3m)
    vix6m_px = last(vix6m)
    vix3m_pctile = true_percentile(vix3m, vix3m_px) if vix3m is not None and pd.notna(vix3m_px) else float("nan")

    ratio = vix_px / vix3m_px if pd.notna(vix_px) and pd.notna(vix3m_px) and vix3m_px else float("nan")
    r9 = vix9d_px / vix_px if pd.notna(vix9d_px) and pd.notna(vix_px) and vix_px else float("nan")
    spread63 = vix6m_px - vix3m_px

    rets = close.pct_change() * 100.0
    look = int(cfg["prev_big_lookback"])
    recent = rets.iloc[-look:]
    prev_max = float(recent.abs().max()) if len(recent) else 0.0
    prev_big = bool(prev_max >= cfg["prev_big_move"])

    stats = {s["id"]: s for s in settings["validated_stats"]["signals"]}

    def st(sid, on, value, need=()):
        meta = stats[sid]
        missing = [n for n, v in need if not pd.notna(v)]
        return SignalState(
            id=sid,
            label=meta["label"],
            on=None if missing else bool(on),
            value=f"n/a: needs {', '.join(missing)}" if missing else value,
            precision_pct=meta["precision_pct"],
            lift=meta["lift"],
            recall=meta["recall"],
        )

    V, V3 = ("VIX", vix_px), ("VIX3M", vix3m_px)
    signals = [
        st("ma200_deep", pd.notna(dist) and dist <= cfg["ma200_deep_pct"],
           f"{dist:+.1f}% vs 200-day" if pd.notna(dist) else "n/a", [("200 days of SPX", dist)]),
        st("vix_high", pd.notna(vix_px) and vix_px >= cfg["vix_high"], f"VIX {vix_px:.2f}", [V]),
        st("prev_big_and_vix20", prev_big and pd.notna(vix_px) and vix_px >= cfg["vix_term_min_vix"],
           f"max |move| {prev_max:.1f}% in {look}d, VIX {vix_px:.2f}", [V]),
        st("vix_gt_vix3m", pd.notna(ratio) and ratio > 1.0 and vix_px >= cfg["vix_term_min_vix"],
           f"VIX/VIX3M {ratio:.2f}, VIX {vix_px:.2f}", [V, V3]),
        st("prev_big", prev_big, f"max |move| {prev_max:.1f}% in {look}d"),
        st("rv10", rv10 >= cfg["rv10"], f"RV10 {rv10:.1f}%", [("10 days of SPX", rv10)]),
        st("atr", atrp >= cfg["atr_pct"], f"ATR {atrp:.2f}%", [("14 days of SPX", atrp)]),
    ]

    return Regime(
        spot=spot,
        sma200=float(sma200) if pd.notna(sma200) else float("nan"),
        dist_ma200_pct=float(dist) if pd.notna(dist) else float("nan"),
        rsi2=rsi2,
        rsi14=rsi14,
        rv10=rv10,
        rv20=rv20,
        atr_pct=atrp,
        vix=vix_px,
        vix9d=vix9d_px,
        vix3m=vix3m_px,
        vix6m=vix6m_px,
        vix3m_percentile=vix3m_pctile,
        vix_vix3m_ratio=ratio,
        vix9d_vix_ratio=r9,
        vix6m_vix3m_spread=spread63,
        prev_big3=prev_big,
        prev_big3_max=prev_max,
        signals=signals,
        as_of=as_of,
        source=source,
    )


# from: FLY regime.py:241
def regime_banners(reg: Regime) -> list[tuple[str, str]]:
    """Return (level, message) banners. Levels: fit, warn, info, danger.

    Wording is 'big-move window', not 'drop risk' — direction is a coin flip.
    Bollinger compression is intentionally not an alert (it under-performed the
    base rate in our tests). Merely being below the 200-day is only a note,
    not a strong signal; the validated signal is more than 10% below.
    """
    banners: list[tuple[str, str]] = []
    on = reg.independent_on()
    if reg.strong_cluster:
        names = "; ".join(s.label for s in on)
        banners.append((
            "danger",
            f"BIG-MOVE WINDOW: {reg.n_on} independent validated signals are on ({names}). "
            f"Historically, the strongest of these flagged a >3% SPX session within 3 days "
            f"about {max(s.precision_pct for s in on):.0f}% of the time "
            f"({max(s.lift for s in on):.1f}× the 5.2% base rate). "
            f"That is a volatility-cluster flag, not a direction. "
            f"Prefer a symmetrical fly at 100/130 or 130/160 DTE over a short-dated BWB.",
        ))
    elif reg.cluster:
        names = "; ".join(s.label for s in on)
        banners.append((
            "warn",
            f"Elevated big-move conditions: {reg.n_on} independent validated signals are on ({names}). "
            f"Treat this as a window for larger sessions and stay defined-risk.",
        ))

    # Mild context, not a strong alert
    if pd.notna(reg.dist_ma200_pct) and reg.dist_ma200_pct < 0 and not any(s.id == "ma200_deep" and s.on for s in reg.signals):
        banners.append((
            "info",
            f"SPX is {reg.dist_ma200_pct:+.1f}% vs its 200-day ({reg.sma200:.0f}). "
            f"Merely being below the 200-day is not the strong signal — "
            f"that requires being more than 10% below (47% hit rate, 9.0×).",
        ))
    if reg.vix_vix3m_ratio > 1.0 and reg.vix < 20:
        banners.append((
            "info",
            f"VIX/VIX3M is inverted at {reg.vix_vix3m_ratio:.2f}, but VIX is only {reg.vix:.1f}. "
            f"Our validated inversion signal also requires VIX above 20.",
        ))
    if reg.vix9d_vix_ratio > 1.0:
        banners.append((
            "warn",
            f"VIX9D ({reg.vix9d:.2f}) is above VIX ({reg.vix:.2f}). "
            f"Front-end implied vol is inverted — a stress signal (this is how Feb 2018 showed up).",
        ))
    if reg.rsi2 < 5 and reg.vix > 25:
        banners.append((
            "info",
            f"2-period RSI is {reg.rsi2:.1f} with VIX {reg.vix:.1f}. "
            f"Connors-style exhaustion is a possible snapback context; we did not validate "
            f"this as a tail-move predictor in our study, so treat it as a note only.",
        ))
    if not on and not banners:
        banners.append((
            "info",
            "No validated tail-move signal is on. A first shock out of a quiet market is "
            "exactly what these close-based indicators tend to miss — watch the earnings "
            "and events calendar, and overnight ES / VIX futures.",
        ))
    return banners


def regime_payload(reg: Regime) -> dict:
    """D2 as JSON: readings, signals (validated), dedupe-aware counts and banners. NaN -> None."""
    def c(v):
        return None if isinstance(v, float) and not np.isfinite(v) else v
    d = {k: c(v) for k, v in asdict(reg).items() if k != "signals"}
    d["signals"] = [{k: c(v) for k, v in asdict(s).items()} | {"validated": True} for s in reg.signals]
    d.update(n_on=reg.n_on, n_on_raw=reg.n_on_raw, cluster=reg.cluster, strong_cluster=reg.strong_cluster,
             independent_on=sorted(reg.independent_on_ids), base_rate_pct=FLY_SETTINGS["validated_stats"]["base_rate_pct"],
             banners=[{"level": lv, "text": t} for lv, t in regime_banners(reg)])
    return d
