# Ported from FLY structures.py (spx_fly_app). Logic unchanged unless marked "hub:".
"""Strike selection, payoff math, scoring and the regime recommendation.

The structure is:
  Front expiry (~ target DTE):
    +1  40-delta put   (upper / closer-to-ATM long put)
    -2  30-delta puts  (body)
    +1  equidistant lower put, optionally skipped 25 or 50 pts further OTM (BWB)
    -1  30-delta call
  Call hedge, two account modes:
    MGN (margin): a later-dated long call that flattens residual delta
      (a call diagonal — short expires first).
    SMSF (cash): IBKR rejects *call* calendars/diagonals on these accounts,
      but *put* calendars/diagonals are allowed. Candidates that replace
      the call diagonal are (a) a same-expiry short call vertical or debit
      spread, and (b) a put calendar/diagonal (short front put, long a
      later monthly — the long never expires first). Strikes are searched
      on the 25-pt grid, including near or above spot.
  All strikes snap to `strike_multiple` (default 25).
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

import numpy as np
import pandas as pd

from trading_hub.core.pricing import VolTerm, option_metrics, bs_price, implied_vol, skewed_iv


def closest_row(df: pd.DataFrame, col: str, target: float) -> pd.Series:
    if df.empty:
        raise ValueError(f"empty chain, cannot match {col}={target}")
    idx = (df[col] - target).abs().idxmin()
    return df.loc[idx]


ALLOWED_STRIKE_MULTIPLES = (5, 10, 25, 50)
DEFAULT_STRIKE_MULTIPLE = 25


def strike_multiple(settings: dict | None = None,
                    default: int = DEFAULT_STRIKE_MULTIPLE) -> int:
    """Resolve the strike grid. `strike_multiple` wins over the older `strike_step` alias."""
    raw = default
    if settings:
        raw = settings.get("strike_multiple", settings.get("strike_step", default))
    try:
        m = int(raw)
    except (TypeError, ValueError):
        m = default
    if m not in ALLOWED_STRIKE_MULTIPLES:
        m = default
    return m


def snap_strike(x: float, step: int = DEFAULT_STRIKE_MULTIPLE) -> float:
    step = int(step) if step else DEFAULT_STRIKE_MULTIPLE
    if step <= 0:
        return float(x)
    return float(int(round(float(x) / step) * step))


def on_grid(k: float, step: int) -> bool:
    return abs(float(k) - snap_strike(k, step)) < 1e-6


def grid_rows(df: pd.DataFrame, step: int) -> pd.DataFrame:
    """Rows whose strike is a multiple of `step`. Empty if none exist — no 5-pt fallback."""
    if df is None or getattr(df, "empty", True):
        return df
    struck = df["strike"].astype(float)
    mask = (np.round(struck / step) * step - struck).abs() < 1e-6
    return df.loc[mask]


def nearest_grid_row(df: pd.DataFrame, target: float, step: int) -> pd.Series:
    """Nearest strike that is a multiple of `step` and exists in the chain."""
    grid = grid_rows(df, step)
    if grid is None or grid.empty:
        raise ValueError(
            f"no {step}-pt strike on the chain near {target:.0f}"
        )
    snapped = snap_strike(target, step)
    idx = (grid["strike"].astype(float) - snapped).abs().idxmin()
    return grid.loc[idx]


def bwb_skip_set(settings: dict | None = None) -> set[int]:
    """Positive BWB skips on the current strike grid (default 25 and 50)."""
    m = strike_multiple(settings)
    configured = []
    if settings and settings.get("bwb_skips") is not None:
        configured = [int(s) for s in settings["bwb_skips"] if int(s) > 0]
    if configured:
        return set(configured)
    return {m, 2 * m}


def is_bwb_skip(skip: float, settings: dict | None = None) -> bool:
    return int(round(skip)) in bwb_skip_set(settings)


@dataclass
class Leg:
    side: str          # 'long' | 'short'
    qty: int           # signed: +1, -2, ...
    right: str
    strike: float
    expiry: str
    dte: int
    mid: float
    bid: float
    ask: float
    delta: float
    theta: float
    vega: float
    gamma: float
    iv: float
    conId: int = 0
    tradingClass: str = "SPX"
    exchange: str = "CBOE"
    source: str = "model"

    @property
    def points_value(self) -> float:
        return self.qty * self.mid

    def as_dict(self) -> dict:
        return asdict(self)


def _leg_from_row(row: pd.Series, qty: int, dte: int | None = None) -> Leg:
    return Leg(
        side="long" if qty > 0 else "short",
        qty=int(qty),
        right=str(row["right"]),
        strike=float(row["strike"]),
        expiry=str(row["expiry"]),
        dte=int(row["dte"] if dte is None and "dte" in row and pd.notna(row["dte"]) else (dte or 0)),
        mid=float(row["mid"]),
        bid=float(row.get("bid", row["mid"])),
        ask=float(row.get("ask", row["mid"])),
        delta=float(row["delta"]),
        theta=float(row["theta"]),
        vega=float(row["vega"]),
        gamma=float(row.get("gamma", 0.0) or 0.0),
        iv=float(row["iv"]),
        conId=int(row.get("conId", 0) or 0),
        tradingClass=str(row.get("tradingClass", "SPX")),
        exchange=str(row.get("exchange", "CBOE")),
        source=str(row.get("source", "")),
    )


@dataclass
class Structure:
    name: str                  # 'Symmetrical' or 'BWB (-20pt)'
    skip: float
    front_exp: str
    back_exp: str
    front_dte: int
    back_dte: int
    front_kind: str
    back_kind: str
    legs: list[Leg]
    wing_width: float
    lower_width: float
    fly_debit: float
    cal_debit: float
    total_debit: float
    debit_pct_width: float
    fly_iv_curvature: float
    cal_iv_diff: float
    net_delta: float           # raw (sum qty*delta); dollars/pt = net_delta * 100
    net_theta: float           # points per day
    net_vega: float            # points per vol point
    net_gamma: float
    weighted_vega: float
    theta_efficiency: float    # daily $ theta / $ effective risk, in percent
    score: float
    regime_tag: str
    residual_delta: float
    reasons: list[str] = field(default_factory=list)
    data_quality: str = "Model"          # Live / Frozen / Delayed / Model / Mixed
    quality_notes: list[str] = field(default_factory=list)
    quotes_ok: bool = True
    account_mode: str = "MGN"          # MGN (margin) | SMSF (cash)
    call_kind: str = "diagonal"        # diagonal | short_vertical | debit_spread | put_calendar | put_diagonal
    call_width: float = 0.0

    @property
    def id(self) -> str:
        up, sp, lp = self.put_strikes
        skip_bit = "Sym" if abs(self.skip) < 0.51 else f"BWB -{int(self.skip)}pt"
        if self.call_kind in ("put_calendar", "put_diagonal"):
            hs, hl = self.hedge_strikes
            kind = "put-cal" if self.call_kind == "put_calendar" else "put-diag"
            return (
                f"{self.front_dte}/{self.back_dte}DTE | {skip_bit} | SMSF {kind} "
                f"{int(hs)}/{int(hl)}P | +{int(up)}/-{int(sp)}/+{int(lp)}P"
            )
        if self.account_mode == "SMSF" or self.front_exp == self.back_exp:
            kind = {"short_vertical": "vert", "debit_spread": "debit"}.get(
                self.call_kind, self.call_kind
            )
            return (
                f"{self.front_dte}DTE | {skip_bit} | SMSF {kind}{int(self.call_width)} | "
                f"+{int(up)}/-{int(sp)}/+{int(lp)}P"
            )
        return (
            f"{self.front_dte}/{self.back_dte}DTE | {skip_bit} | "
            f"+{int(up)}/-{int(sp)}/+{int(lp)}P"
        )

    @property
    def put_strikes(self) -> tuple[float, float, float]:
        """Fly wings only — a later-dated long put calendar is not a fly wing."""
        puts = [lg for lg in self.legs if lg.right == "P"]
        body = [p for p in puts if p.qty <= -2]
        short = body[0].strike if body else next(p.strike for p in puts if p.qty < 0)
        front_longs = [p for p in puts if p.qty > 0 and p.expiry == self.front_exp]
        if not front_longs:
            front_longs = [p for p in puts if p.qty > 0]
        upper = max(p.strike for p in front_longs)
        lower = min(p.strike for p in front_longs)
        return upper, short, lower

    @property
    def hedge_legs(self) -> tuple["Leg", "Leg"]:
        """The replacement legs (index 3 short, 4 long): calls or puts."""
        return self.legs[3], self.legs[4]

    @property
    def hedge_strikes(self) -> tuple[float, float]:
        s, ln = self.hedge_legs
        return float(s.strike), float(ln.strike)

    @property
    def call_strikes(self) -> tuple[float, float]:
        calls = [c for c in self.legs if c.right == "C"]
        if len(calls) >= 2:
            short = next(c.strike for c in calls if c.qty < 0)
            long = next(c.strike for c in calls if c.qty > 0)
            return short, long
        # Put-calendar books have no calls; return the hedge strikes.
        return self.hedge_strikes

    @property
    def is_same_expiry(self) -> bool:
        if self.legs:
            return len({lg.expiry for lg in self.legs}) <= 1
        return self.front_exp == self.back_exp

    @property
    def max_loss_down_pts(self) -> float:
        """Expiry P&L on a crash through the lower wing, in points (negative = loss).

        For a debit fly: symmetric max loss = -debit (puts only, ignoring residual call).
        For a BWB: additional short vertical of width `skip`, so floor = -debit - skip
        on the put fly. The residual long back-month call still has some value;
        this is the put-fly floor only. See `max_loss_pts` for the SMSF figure
        that also includes call-spread width risk.
        """
        return -(self.fly_debit + max(0.0, self.skip))

    @property
    def max_profit_pts(self) -> float:
        """Put-fly max profit at the short body, in points, ignoring the call residual."""
        return self.wing_width - self.fly_debit

    def expiry_payoff_pts(self, S: float) -> float:
        """Expiry P&L in points when every leg expires at spot S (same-expiry books)."""
        total = -float(self.total_debit)
        for lg in self.legs:
            total += lg.qty * intrinsic(S, lg.strike, lg.right)
        return total

    def _expiry_max_loss_pts(self) -> float:
        ks = sorted({float(lg.strike) for lg in self.legs})
        spots = [0.0]
        for k in ks:
            spots.extend([k, k + 1e-9])
        if ks:
            spots.append(ks[-1] + 1000.0)
        return float(min(self.expiry_payoff_pts(S) for S in spots))

    def _put_cal_max_loss_pts(self) -> float:
        """Both-settled bound for a put fly + put calendar/diagonal.

        After both expiries, a crash contributes the fly's ``-skip`` plus
        (long K − short K) on the calendar, minus the total debit. A rally
        leaves every put worthless, so the loss is the debit. Path-dependent
        P&L between the two expiries is not claimed; the long put still has
        time value at front expiry.
        """
        hs, hl = self.hedge_legs
        crash = -max(0.0, self.skip) + (float(hl.strike) - float(hs.strike)) - self.total_debit
        rally = -self.total_debit
        return float(min(crash, rally))

    @property
    def max_loss_pts(self) -> float:
        """Most-negative expiry P&L, in points.

        For same-expiry (SMSF) books this includes call-spread width risk
        and is the true defined-risk floor. For the MGN call diagonal the
        upside is not fully defined after the front short call expires, so
        this is the put-fly floor only.
        """
        if self.legs and self.is_same_expiry:
            return self._expiry_max_loss_pts()
        if self.call_kind in ("put_calendar", "put_diagonal") and self.legs:
            return self._put_cal_max_loss_pts()
        return self.max_loss_down_pts

    def net_greeks_dollars(self) -> dict[str, float]:
        return {
            "delta_usd": self.net_delta * 100.0,     # $ per SPX point
            "theta_usd": self.net_theta * 100.0,     # $ per day
            "vega_usd": self.net_vega * 100.0,       # $ per vol point
            "gamma_usd": self.net_gamma * 100.0,     # $ per point squared
            "wtd_vega_usd": self.weighted_vega * 100.0,
        }


def select_put_strikes(
    puts: pd.DataFrame,
    upper_delta: float = -0.40,
    short_delta: float = -0.30,
    skip: float = 0.0,
    step: int = DEFAULT_STRIKE_MULTIPLE,
) -> tuple[pd.Series, pd.Series, pd.Series, float]:
    """Pick 40Δ upper, 30Δ body, equidistant (optionally broken) lower wing.

    Every strike is a multiple of `step` that exists on the chain. In live
    mode, if the exact snap is missing we take the nearest listed multiple.
    """
    puts = grid_rows(puts, step)
    if puts is None or puts.empty:
        raise ValueError(f"no put strikes on the {step}-pt grid")
    short = closest_row(puts, "delta", short_delta)
    # Upper must sit above the body (higher strike, closer to ATM)
    above = puts[puts["strike"] > short["strike"] + 1e-9]
    if above.empty:
        raise ValueError("no put strike above the 30-delta body")
    upper = closest_row(above, "delta", upper_delta)
    width = float(upper["strike"] - short["strike"])
    if width <= 0:
        raise ValueError("non-positive wing width")
    target_low = snap_strike(float(short["strike"]) - width - skip, step)
    # Prefer an exact match; otherwise the closest at or below target (further OTM)
    lows = puts[puts["strike"] <= short["strike"] - 1e-9]
    if lows.empty:
        raise ValueError("no lower-wing puts on the chain")
    exact = lows[np.isclose(lows["strike"], target_low)]
    if len(exact):
        low = exact.iloc[0]
    else:
        at_or_below = lows[lows["strike"] <= target_low + 1e-9]
        low = closest_row(at_or_below if len(at_or_below) else lows, "strike", target_low)
    actual_skip = (float(short["strike"]) - float(low["strike"])) - width
    return upper, short, low, actual_skip


def select_short_call(calls: pd.DataFrame, target_delta: float = 0.30,
                      step: int | None = None) -> pd.Series:
    if step:
        calls = grid_rows(calls, step)
        if calls is None or calls.empty:
            raise ValueError(f"no call strikes on the {step}-pt grid")
    return closest_row(calls, "delta", target_delta)


def select_hedge_call(calls_back: pd.DataFrame, required_delta: float,
                      step: int | None = None) -> pd.Series:
    """Closest back-month call to the residual delta we need to flatten."""
    if step:
        calls_back = grid_rows(calls_back, step)
        if calls_back is None or calls_back.empty:
            raise ValueError(f"no hedge-call strikes on the {step}-pt grid")
    return closest_row(calls_back, "delta", required_delta)


def _smsf_call_widths(settings: dict) -> list[int]:
    """Call-spread widths of 25 and/or 50 that land on the strike grid."""
    m = strike_multiple(settings)
    widths = [w for w in (25, 50) if w % m == 0 and w >= m]
    return widths or [m, 2 * m]


SMSF_PUT_HEDGES = frozenset({"put_calendar", "put_diagonal"})
SMSF_CALL_HEDGES = frozenset({"short_vertical", "debit_spread"})
SMSF_PUT_CAL_TRADEOFF = (
    "A put calendar adds downside exposure and does not give the upside lift "
    "the short call gave."
)


def hedge_label(kind: str, width: float = 0.0) -> str:
    if kind == "short_vertical":
        return f"short call vertical ({int(width)}pt)"
    if kind == "debit_spread":
        return f"call debit spread ({int(width)}pt)"
    if kind == "put_calendar":
        return "put calendar"
    if kind == "put_diagonal":
        return "put diagonal"
    if kind == "diagonal":
        return "call diagonal"
    return kind.replace("_", " ")


def smsf_scores(d: np.ndarray, th: np.ndarray, v: np.ndarray, settings: dict | None = None) -> np.ndarray:
    """smsf_filter_from_usd's score for arrays of dollar greeks (same formula, tested against it)."""
    cfg = (settings or {}).get("smsf", {}) if settings else {}
    dmax, tmin = float(cfg.get("delta_abs_max_usd", 5.0)), float(cfg.get("theta_min_usd", 15.0))
    vmin, vmax = float(cfg.get("vega_min_usd", 0.0)), float(cfg.get("vega_max_usd", 250.0))
    ok_d, ok_t, ok_v = np.abs(d) <= dmax + 1e-9, th >= tmin - 1e-9, (v >= vmin - 1e-9) & (v <= vmax + 1e-9)
    slack_d = np.where(ok_d, 1.0 - np.abs(d) / max(dmax, 1e-6), -np.abs(d) / max(dmax, 1.0))
    slack_v = np.where(ok_v, np.minimum(v - vmin, vmax - v) / max(vmax - vmin, 1.0),
                       np.where(v < vmin, (v - vmin) / max(abs(vmin) if vmin else 50.0, 1.0), (vmax - v) / max(vmax, 1.0)))
    return (ok_d.astype(int) + ok_t + ok_v) * 100.0 + slack_d + (th - tmin) / max(abs(tmin), 1.0) + slack_v


def smsf_filter_from_usd(d: float, th: float, v: float,
                         settings: dict | None = None) -> tuple[int, float, dict]:
    """Score dollar greeks against the SMSF filters. Higher is better."""
    cfg = (settings or {}).get("smsf", {}) if settings else {}
    dmax = float(cfg.get("delta_abs_max_usd", 5.0))
    tmin = float(cfg.get("theta_min_usd", 15.0))
    vmin = float(cfg.get("vega_min_usd", 0.0))
    vmax = float(cfg.get("vega_max_usd", 250.0))
    ok_d = abs(d) <= dmax + 1e-9
    ok_t = th >= tmin - 1e-9
    ok_v = (vmin - 1e-9) <= v <= (vmax + 1e-9)
    n = int(ok_d) + int(ok_t) + int(ok_v)
    slack_d = (1.0 - abs(d) / max(dmax, 1e-6)) if ok_d else -abs(d) / max(dmax, 1.0)
    slack_t = (th - tmin) / max(abs(tmin), 1.0)
    if ok_v:
        slack_v = min(v - vmin, vmax - v) / max(vmax - vmin, 1.0)
    elif v < vmin:
        slack_v = (v - vmin) / max(abs(vmin) if vmin else 50.0, 1.0)
    else:
        slack_v = (vmax - v) / max(vmax, 1.0)
    score = n * 100.0 + slack_d + slack_t + slack_v
    mets = {
        "delta_usd": d, "theta_usd": th, "vega_usd": v,
        "ok_d": ok_d, "ok_t": ok_t, "ok_v": ok_v,
    }
    return n, score, mets


def smsf_filter_score(st: "Structure", settings: dict | None = None) -> tuple[int, float, dict]:
    """How well a structure passes the SMSF greek filters.

    Returns (n_passed, score, metrics). Higher score is better. Filters:
      |net delta| ≤ $5 / SPX point, theta ≥ $15/day, vega in [$0, $250].
    """
    g = st.net_greeks_dollars()
    return smsf_filter_from_usd(g["delta_usd"], g["theta_usd"], g["vega_usd"], settings)


def smsf_comparison_line(best: "Structure", other: "Structure | None",
                         settings: dict | None = None) -> str:
    """One line: which SMSF replacement won, why, and the honest trade-off."""
    won = hedge_label(best.call_kind, best.call_width)
    n, _, m = smsf_filter_score(best, settings)
    if other is None:
        return (
            f"SMSF picked {won} ({n}/3 filters: "
            f"Δ ${m['delta_usd']:+.0f}, θ ${m['theta_usd']:+.0f}/d, "
            f"ν ${m['vega_usd']:+.0f}). {SMSF_PUT_CAL_TRADEOFF}"
        )
    lost = hedge_label(other.call_kind, other.call_width)
    on, _, om = smsf_filter_score(other, settings)
    why = f"{n}/3 filters vs {on}/3" if n != on else f"closer to the Δ/θ/ν targets ({n}/3)"
    return (
        f"Picked {won} over {lost} ({why}). {SMSF_PUT_CAL_TRADEOFF}"
    )


def _smsf_call_variants(
    calls: pd.DataFrame,
    fly_delta: float,
    short_call_delta: float,
    settings: dict,
) -> list[tuple[str, float, pd.Series, pd.Series]]:
    """Candidate same-expiry call hedges: short verticals and debit spreads."""
    step = strike_multiple(settings)
    calls_g = grid_rows(calls, step)
    if calls_g is None or calls_g.empty:
        return []
    widths = _smsf_call_widths(settings)
    variants: list[tuple[str, float, pd.Series, pd.Series]] = []

    # A) Short ~30Δ call + long 25–50 pts higher (credit / short vertical).
    try:
        short_c = select_short_call(calls_g, short_call_delta)
        for w in widths:
            target = float(short_c["strike"]) + w
            highs = calls_g[calls_g["strike"] >= float(short_c["strike"]) + step - 1e-9]
            if highs.empty:
                continue
            long_c = nearest_grid_row(highs, target, step)
            if float(long_c["strike"]) <= float(short_c["strike"]):
                continue
            actual_w = float(long_c["strike"]) - float(short_c["strike"])
            variants.append(("short_vertical", actual_w, short_c, long_c))
    except (ValueError, KeyError):
        pass

    # B) Long call debit spread used for delta: buy a call and sell one
    #    25–50 pts higher, choosing the long strike that flattens fly_delta.
    for w in widths:
        best = None
        best_err = 1e18
        for _, long_c in calls_g.iterrows():
            long_d = float(long_c["delta"])
            if not (0.08 <= long_d <= 0.55):
                continue
            target_short = float(long_c["strike"]) + w
            shorts = calls_g[np.isclose(calls_g["strike"].astype(float), target_short)]
            if shorts.empty:
                above = calls_g[calls_g["strike"] >= target_short - 1e-9]
                if above.empty:
                    continue
                short_c = above.iloc[0]
                if abs(float(short_c["strike"]) - target_short) > step + 1e-9:
                    continue
            else:
                short_c = shorts.iloc[0]
            if float(short_c["strike"]) <= float(long_c["strike"]):
                continue
            if float(long_c["mid"]) <= float(short_c["mid"]) + 1e-9:
                continue  # not a debit
            net_d = fly_delta + float(long_c["delta"]) - float(short_c["delta"])
            err = abs(net_d)
            if err < best_err:
                best_err = err
                actual_w = float(short_c["strike"]) - float(long_c["strike"])
                best = (long_c, short_c, actual_w)
        if best is not None:
            long_c, short_c, actual_w = best
            variants.append(("debit_spread", actual_w, short_c, long_c))
    return variants


def _smsf_put_calendar_best(
    puts_front: pd.DataFrame,
    puts_back: pd.DataFrame,
    fly_delta: float,
    fly_theta: float,
    fly_vega: float,
    front_exp: str,
    back_exp: str,
    front_dte: int,
    back_dte: int,
    settings: dict,
    fly_body_strike: float | None = None,
    fly_strikes: tuple[float, ...] | list[float] | None = None,
) -> tuple[str, float, pd.Series, pd.Series] | None:
    """Best same-grid put calendar/diagonal: short front, long a later monthly.

    Searches every 25-pt (or configured) strike on both chains, including
    strikes near or above spot. The long expiry is required to be strictly
    later than the short — the long never expires first.
    """
    if not back_exp or not front_exp or back_exp <= front_exp or back_dte <= front_dte:
        return None
    step = strike_multiple(settings)
    pf = grid_rows(puts_front, step)
    pb = grid_rows(puts_back, step)
    if pf is None or pb is None or pf.empty or pb.empty:
        return None

    # never on any fly put strike (wing or body): don't triple the fly body, the calendar is a separate short
    ks, kl = (df["strike"].to_numpy(float) for df in (pf, pb))
    keep = np.ones(len(ks), bool)
    for x in list(fly_strikes or ()) + ([fly_body_strike] if fly_body_strike is not None else []):
        keep &= np.abs(ks - float(x)) >= 1e-9
    if not keep.any():
        return None
    # hub (22 Dec): every short x long pair at once. Row by row this was 175,000 pairs and 14 of the 23 s it took to
    # open the SMSF account.
    def net(col: str, fly: float) -> np.ndarray:
        return (fly - pf[col].to_numpy(float)[:, None] + pb[col].to_numpy(float)[None, :]) * 100.0
    width = np.abs(kl[None, :] - ks[:, None])
    score = smsf_scores(net("delta", fly_delta), net("theta", fly_theta), net("vega", fly_vega), settings)
    score = score - 0.001 * (width / max(step, 1))   # a tiny preference for a same-strike calendar when scores tie
    score[~keep, :] = -np.inf
    score[np.isnan(score)] = -np.inf
    i, j = np.unravel_index(int(np.argmax(score)), score.shape)
    if not np.isfinite(score[i, j]):
        return None
    short, long, width = pf.iloc[i], pb.iloc[j], width[i, j]
    kind = "put_calendar" if width < 1.0 else "put_diagonal"
    return kind, float(width), short, long


def _finish_structure(
    *,
    front_exp: str,
    front_dte: int,
    back_exp: str,
    back_dte: int,
    front_kind: str,
    back_kind: str,
    upper: pd.Series,
    short_p: pd.Series,
    low: pd.Series,
    short_c: pd.Series,
    long_c: pd.Series,
    actual_skip: float,
    width: float,
    lower_width: float,
    fly_debit: float,
    fly_delta: float,
    fly_theta: float,
    fly_vega: float,
    fly_gamma: float,
    fly_iv_curv: float,
    debit_pct: float,
    account_mode: str,
    call_kind: str,
    call_width: float,
) -> Structure:
    cal_debit = float(long_c["mid"] - short_c["mid"])
    cal_iv_diff = float(long_c["iv"] - short_c["iv"])
    total_debit = fly_debit + cal_debit
    net_delta = fly_delta - float(short_c["delta"]) + float(long_c["delta"])
    net_theta = fly_theta - float(short_c["theta"]) + float(long_c["theta"])
    net_vega = fly_vega - float(short_c["vega"]) + float(long_c["vega"])
    net_gamma = (
        fly_gamma
        - float(short_c.get("gamma", 0.0) or 0.0)
        + float(long_c.get("gamma", 0.0) or 0.0)
    )
    time_weight = (back_dte / max(front_dte, 1)) ** 0.5
    if time_weight < 1e-9:
        time_weight = 1.0
    weighted_vega = fly_vega - float(short_c["vega"]) + (float(long_c["vega"]) / time_weight)
    tail = max(0.0, actual_skip)
    # Effective capital: net debit + a fraction of the BWB tail; for a short
    # call vertical also count the call-spread width as risk capital.
    risk_pts = total_debit + tail * 0.35
    if account_mode == "SMSF" and call_kind == "short_vertical":
        risk_pts = total_debit + tail * 0.35 + max(0.0, call_width - max(0.0, -cal_debit))
    effective_risk_usd = max(500.0, risk_pts * 100.0)
    theta_usd = net_theta * 100.0
    theta_eff = (theta_usd / effective_risk_usd) * 100.0 if effective_risk_usd else 0.0

    legs = [
        _leg_from_row(upper, +1, front_dte),
        _leg_from_row(short_p, -2, front_dte),
        _leg_from_row(low, +1, front_dte),
        _leg_from_row(short_c, -1, front_dte if account_mode == "SMSF" else front_dte),
        _leg_from_row(long_c, +1, back_dte),
    ]
    name = "Symmetrical" if abs(actual_skip) < 0.51 else f"BWB (-{int(round(actual_skip))}pt)"
    return Structure(
        name=name,
        skip=float(actual_skip),
        front_exp=front_exp,
        back_exp=back_exp,
        front_dte=int(front_dte),
        back_dte=int(back_dte),
        front_kind=front_kind,
        back_kind=back_kind,
        legs=legs,
        wing_width=width,
        lower_width=lower_width,
        fly_debit=fly_debit,
        cal_debit=cal_debit,
        total_debit=total_debit,
        debit_pct_width=debit_pct,
        fly_iv_curvature=fly_iv_curv,
        cal_iv_diff=cal_iv_diff,
        net_delta=net_delta,
        net_theta=net_theta,
        net_vega=net_vega,
        net_gamma=net_gamma,
        weighted_vega=weighted_vega,
        theta_efficiency=theta_eff,
        score=0.0,
        regime_tag="STANDARD",
        residual_delta=net_delta,
        account_mode=account_mode,
        call_kind=call_kind,
        call_width=float(call_width),
    )


def build_one(
    front_exp: str,
    front_dte: int,
    back_exp: str,
    back_dte: int,
    puts_front: pd.DataFrame,
    calls_front: pd.DataFrame,
    calls_back: pd.DataFrame,
    skip: float,
    settings: dict,
    front_kind: str = "monthly",
    back_kind: str = "monthly",
    upper_delta: float | None = None,
    short_put_delta: float | None = None,
    short_call_delta: float | None = None,
    account_mode: str = "MGN",
    puts_back: pd.DataFrame | None = None,
) -> Structure:
    dcfg = settings["deltas"]
    upper_delta = upper_delta if upper_delta is not None else dcfg["upper_put"]
    short_put_delta = short_put_delta if short_put_delta is not None else dcfg["short_put"]
    short_call_delta = short_call_delta if short_call_delta is not None else dcfg["short_call"]
    step = strike_multiple(settings)
    account_mode = (account_mode or "MGN").upper()
    if account_mode not in {"MGN", "SMSF"}:
        account_mode = "MGN"

    # Restrict every chain to listed multiples of the strike grid.
    puts_front = grid_rows(puts_front, step)
    calls_front = grid_rows(calls_front, step)
    if calls_back is not None and not getattr(calls_back, "empty", True):
        calls_back = grid_rows(calls_back, step)
    if puts_back is not None and not getattr(puts_back, "empty", True):
        puts_back = grid_rows(puts_back, step)

    upper, short_p, low, actual_skip = select_put_strikes(
        puts_front, upper_delta, short_put_delta, skip, step
    )

    width = float(upper["strike"] - short_p["strike"])
    lower_width = float(short_p["strike"] - low["strike"])

    fly_debit = float(upper["mid"] - 2.0 * short_p["mid"] + low["mid"])
    fly_delta = float(upper["delta"] - 2.0 * short_p["delta"] + low["delta"])
    fly_theta = float(upper["theta"] - 2.0 * short_p["theta"] + low["theta"])
    fly_vega = float(upper["vega"] - 2.0 * short_p["vega"] + low["vega"])
    fly_gamma = float(
        upper.get("gamma", 0.0) - 2.0 * short_p.get("gamma", 0.0) + low.get("gamma", 0.0)
    )
    fly_iv_curv = float(2.0 * short_p["iv"] - (upper["iv"] + low["iv"]))
    debit_pct = (fly_debit / width) * 100.0 if width else float("nan")

    put_kwargs = dict(
        front_exp=front_exp, front_dte=front_dte,
        front_kind=front_kind,
        upper=upper, short_p=short_p, low=low,
        actual_skip=actual_skip, width=width, lower_width=lower_width,
        fly_debit=fly_debit, fly_delta=fly_delta, fly_theta=fly_theta,
        fly_vega=fly_vega, fly_gamma=fly_gamma, fly_iv_curv=fly_iv_curv,
        debit_pct=debit_pct, account_mode=account_mode,
    )

    if account_mode == "SMSF":
        # Call calendars/diagonals are not allowed. Candidates:
        #   (a) same-expiry call vertical / debit spread
        #   (b) put calendar/diagonal — short front, long a later monthly.
        built: list[Structure] = []
        variants = _smsf_call_variants(
            calls_front, fly_delta, short_call_delta, settings
        )
        for kind, cwidth, short_c, long_c in variants:
            built.append(_finish_structure(
                **put_kwargs,
                back_exp=front_exp, back_dte=front_dte, back_kind=front_kind,
                short_c=short_c, long_c=long_c,
                call_kind=kind, call_width=cwidth,
            ))
        put_var = None
        if (
            puts_back is not None
            and not getattr(puts_back, "empty", True)
            and back_exp != front_exp
            and back_dte > front_dte
        ):
            put_var = _smsf_put_calendar_best(
                puts_front, puts_back,
                fly_delta, fly_theta, fly_vega,
                front_exp, back_exp, front_dte, back_dte, settings,
                fly_body_strike=float(short_p["strike"]),
                fly_strikes=(float(upper["strike"]), float(short_p["strike"]), float(low["strike"])),
            )
        if put_var is not None:
            kind, cwidth, short_h, long_h = put_var
            built.append(_finish_structure(
                **put_kwargs,
                back_exp=back_exp, back_dte=back_dte, back_kind=back_kind,
                short_c=short_h, long_c=long_h,
                call_kind=kind, call_width=cwidth,
            ))
        if not built:
            raise ValueError("SMSF: no same-expiry call spread or put calendar on the chain")
        best = max(built, key=lambda s: smsf_filter_score(s, settings)[1])
        call_ones = [s for s in built if s.call_kind in SMSF_CALL_HEDGES]
        put_ones = [s for s in built if s.call_kind in SMSF_PUT_HEDGES]
        best_call = max(call_ones, key=lambda s: smsf_filter_score(s, settings)[1]) if call_ones else None
        best_put = max(put_ones, key=lambda s: smsf_filter_score(s, settings)[1]) if put_ones else None
        other = best_put if best.call_kind in SMSF_CALL_HEDGES else best_call
        if other is best:
            other = None
        n, _sc, mets = smsf_filter_score(best, settings)
        line = smsf_comparison_line(best, other, settings)
        best.reasons = list(best.reasons) + [
            line,
            f"SMSF {hedge_label(best.call_kind, best.call_width)}: "
            f"{n}/3 filters "
            f"(Δ ${mets['delta_usd']:+.0f}, θ ${mets['theta_usd']:+.0f}/d, "
            f"ν ${mets['vega_usd']:+.0f}).",
        ]
        return best

    # MGN: call diagonal — short front 30Δ, long a later-dated flattener.
    short_c = select_short_call(calls_front, short_call_delta, step=step)
    unhedged = fly_delta - float(short_c["delta"])
    required = -unhedged
    if calls_back is None or getattr(calls_back, "empty", True):
        raise ValueError("MGN call diagonal needs a later-dated call chain")
    long_c = select_hedge_call(calls_back, required, step=step)
    call_width = abs(float(long_c["strike"]) - float(short_c["strike"]))
    return _finish_structure(
        **put_kwargs,
        back_exp=back_exp, back_dte=back_dte, back_kind=back_kind,
        short_c=short_c, long_c=long_c,
        call_kind="diagonal", call_width=call_width,
    )


def score_structure(st: Structure, settings: dict, vix3m: float, tail_cluster: bool) -> Structure:
    """Heuristic score (0–100-ish). Labelled as a heuristic, not a backtested edge."""
    debit_cfg = settings["debit_pct"]
    vcfg = settings["vix3m"]
    score = 50.0
    score += max(-15.0, min(20.0, (10.0 - st.debit_pct_width) * 3.0))
    # Calendar IV bonus only applies to the MGN diagonal (different expiries).
    if st.call_kind == "diagonal":
        score += max(-10.0, min(15.0, (settings["cal_iv_diff_max"] - st.cal_iv_diff) * 12.0))
    score += max(-10.0, min(20.0, (st.theta_efficiency - 0.18) * 80.0))

    skip = int(round(st.skip))
    cheap = st.debit_pct_width <= debit_cfg["sym_cheap"]  # used for SYM at skip 0
    # For BWB we need the *symmetrical* debit pct; the caller passes it via
    # st.regime_tag temporarily? We'll set based on this structure's own debit
    # for skip==0, and the caller will re-tag BWBs using the SYM debit.
    reasons = []
    tag = "STANDARD"

    if skip == 0 and st.debit_pct_width <= debit_cfg["sym_cheap"] and vix3m >= vcfg["high"]:
        score += 10.0
        tag = "SYM-FAVORED (high IV / cheap wings)"
        reasons.append(
            f"The balanced fly costs {st.debit_pct_width:.1f}% of the {st.wing_width:.0f}-pt wing "
            f"(at or under the {debit_cfg['sym_cheap']}% cheap-fly heuristic) and VIX3M is "
            f"{vix3m:.1f} (at or above {vcfg['high']}). Crash protection is relatively cheap, "
            f"so a broken wing is not needed."
        )
    elif is_bwb_skip(skip, settings) and vix3m < vcfg["moderate_max"]:
        # bonus applied later once we know the SYM debit; placeholder
        tag = "BWB-CANDIDATE"
    if tail_cluster and skip == 0 and st.front_dte >= 90:
        score += 8.0
        reasons.append(
            "A validated big-move cluster is on, so the symmetrical fly at medium-long DTE "
            "is preferred: tighter crash protection and less short vega than a short-dated BWB."
        )
    if tail_cluster and is_bwb_skip(skip, settings) and st.front_dte <= 70:
        score -= 12.0
        reasons.append(
            "A short-dated broken wing is a poorer fit in a big-move window: more negative "
            "vega and a leftover downside tail."
        )
    if st.call_kind == "diagonal" and st.cal_iv_diff > settings["cal_iv_diff_max"] + 0.5:
        score -= 5.0
        reasons.append(
            f"The back-month call IV is {st.cal_iv_diff:+.2f} vol points above the front short call "
            f"(steeper than the {settings['cal_iv_diff_max']:.1f} heuristic) — you pay a wider "
            f"calendar debit."
        )
    st.score = round(float(score), 1)
    st.regime_tag = tag
    st.reasons = list(st.reasons or []) + reasons
    return st


def apply_sym_vs_bwb_tag(
    structures: list[Structure], settings: dict, vix3m: float
) -> list[Structure]:
    """Use the symmetrical fly's debit % to decide whether BWBs of the same pair are favoured."""
    debit_cfg = settings["debit_pct"]
    vcfg = settings["vix3m"]
    # group by expiry pair
    from collections import defaultdict
    groups: dict[tuple, list[Structure]] = defaultdict(list)
    for s in structures:
        groups[(s.front_exp, s.back_exp)].append(s)
    for pair, items in groups.items():
        sym = next((s for s in items if abs(s.skip) < 0.51), None)
        sym_pct = sym.debit_pct_width if sym is not None else None
        for s in items:
            skip = int(round(s.skip))
            if (
                is_bwb_skip(skip, settings)
                and sym_pct is not None
                and sym_pct > debit_cfg["bwb_expensive"]
                and vix3m < vcfg["moderate_max"]
            ):
                s.score = round(s.score + 10.0, 1)
                s.regime_tag = f"BWB-{skip}pt FAVORED (steep skew / expensive SYM)"
                s.reasons.append(
                    f"The balanced fly on this expiry costs {sym_pct:.1f}% of wing width "
                    f"(above the {debit_cfg['bwb_expensive']}% heuristic) and VIX3M is {vix3m:.1f}. "
                    f"Skipping {skip} pts on the lower wing cuts the debit and usually raises "
                    f"initial theta, at the cost of a {skip}-pt leftover downside tail and "
                    f"slightly more short vega."
                )
            elif skip == 0 and s.regime_tag.startswith("SYM"):
                pass
            elif abs(s.skip) < 0.51:
                s.regime_tag = "STANDARD"
    return structures


def _is_balanced(s: Structure) -> bool:
    return abs(s.skip) < 0.51


def _is_short_dated(s: Structure) -> bool:
    return s.front_dte <= 70


def _is_favored(s: Structure) -> bool:
    return "FAVORED" in (s.regime_tag or "").upper()


def _short_name(s: Structure) -> str:
    kind = "balanced" if _is_balanced(s) else f"BWB −{int(round(s.skip))}pt"
    if s.call_kind in SMSF_PUT_HEDGES:
        hedge = "put cal" if s.call_kind == "put_calendar" else "put diag"
        return f"{s.front_dte}/{s.back_dte} DTE {kind} + {hedge} (score {s.score:.0f})"
    if s.account_mode == "SMSF" or s.front_exp == s.back_exp:
        hedge = {
            "short_vertical": "short vert",
            "debit_spread": "debit",
        }.get(s.call_kind, "calls")
        return f"{s.front_dte} DTE {kind} + {hedge} (score {s.score:.0f})"
    return f"{s.front_dte}/{s.back_dte} DTE {kind} (score {s.score:.0f})"


def choose_balanced_or_bwb(
    structures: list[Structure],
    tail_cluster: bool,
) -> tuple[Structure, str | None]:
    """Explicitly choose between the balanced fly and the BWB.

    This is not “whatever sits first in a score-sorted table”. Rules:

    1. In a big-move cluster, prefer a medium-long (90–145 DTE) *balanced*
       fly when its score is within 12 of the best medium-long alternative,
       for tighter crash protection. Higher-scoring BWBs are passed over
       and a one-line explanation is returned.
    2. Otherwise take the highest-scoring structure. A FAVORED BWB (expensive
       symmetrical debit, moderate VIX3M) or a FAVORED balanced fly will
       usually win on the +10 score bonus those tags already applied.
    """
    ranked = sorted(structures, key=lambda s: s.score, reverse=True)
    pick = ranked[0]
    passed_over = None

    if tail_cluster:
        preferred = [s for s in ranked if not _is_short_dated(s)]
        pool = preferred or ranked
        # Best balanced in the 90–145 DTE window (then any balanced, then pool)
        sym_med = [
            s for s in pool
            if _is_balanced(s) and 90 <= s.front_dte <= 145
        ]
        if not sym_med:
            sym_med = [s for s in pool if _is_balanced(s)]
        if sym_med and sym_med[0].score >= pool[0].score - 12:
            pick = sym_med[0]
        else:
            pick = pool[0]

    higher = [s for s in ranked if s.score > pick.score + 0.05]
    if higher and pick is not ranked[0]:
        names = ", ".join(_short_name(s) for s in higher[:4])
        if tail_cluster and _is_balanced(pick):
            passed_over = (
                f"Higher-score BWB rows ({names}) were not chosen: a big-move "
                f"cluster is on, so the heuristic prefers the {_short_name(pick)} "
                f"for tighter crash protection."
            )
        else:
            passed_over = (
                f"Higher-score rows ({names}) were not chosen; the pick is "
                f"{_short_name(pick)}."
            )
    return pick, passed_over


def recommend(structures: list[Structure], settings: dict, vix3m: float,
              tail_cluster: bool, n_signals: int) -> dict[str, Any]:
    """Pick a structure and explain it in plain English. Heuristic, not advice."""
    if not structures:
        return {
            "headline": "No structure could be built from the current chain.",
            "pick": None,
            "fit": False,
            "reasons": [],
            "ranked": [],
            "passed_over": None,
        }
    pick, passed_over = choose_balanced_or_bwb(structures, tail_cluster)
    ranked = sorted(structures, key=lambda s: s.score, reverse=True)

    fit = False
    reasons = list(pick.reasons)
    if passed_over:
        reasons.insert(0, passed_over)
    # "Conditions fit" only when the actual SYM/BWB *FAVORED* rule is met —
    # not on a "BWB-CANDIDATE" tag (that is set before the expensive-SYM
    # test) and not on a high score alone.
    favored = "FAVORED" in (pick.regime_tag or "").upper()
    cal_ok = (
        True if pick.call_kind != "diagonal"
        else pick.cal_iv_diff <= settings["cal_iv_diff_max"] + 0.8
    )
    if favored and pick.net_theta > -0.02 and cal_ok:
        fit = True

    if tail_cluster:
        reasons.insert(
            0,
            f"{n_signals} validated tail-move signals are on. Prefer defined-risk, "
            f"favour a symmetrical medium-long fly, and widen gap what-ifs. "
            f"Short-dated broken wings stay in the table for comparison but are not the pick.",
        )

    hedge_lbl = hedge_label(pick.call_kind, pick.call_width)
    hs, hl = pick.hedge_strikes
    hr = pick.hedge_legs[0].right
    if pick.call_kind in SMSF_PUT_HEDGES or (
        pick.account_mode != "SMSF" and pick.front_exp != pick.back_exp
    ):
        dte_bit = f"{pick.front_dte}/{pick.back_dte} DTE"
    else:
        dte_bit = f"{pick.front_dte} DTE"
    headline = (
        f"{'Favoured by the entry heuristic — ' if fit else ''}"
        f"{dte_bit} {pick.name} "
        f"(score {pick.score:.1f}). "
        f"Put fly {int(pick.put_strikes[0])}/{-2}x{int(pick.put_strikes[1])}/{int(pick.put_strikes[2])}, "
        f"{hedge_lbl} short {int(hs)}{hr} / long {int(hl)}{hr}."
    )
    loss_pts = pick.max_loss_pts
    if pick.is_same_expiry:
        loss_note = (
            f"Defined-risk max loss (incl. call-spread width) is {loss_pts:.2f} pts "
            f"(${loss_pts*100:.0f})"
        )
    elif pick.call_kind in SMSF_PUT_HEDGES:
        loss_note = (
            f"Both-settled max loss (put fly + put calendar) is {loss_pts:.2f} pts "
            f"(${loss_pts*100:.0f})"
        )
    else:
        loss_note = (
            f"Put-fly floor on a crash is {pick.max_loss_down_pts:.2f} pts "
            f"(${pick.max_loss_down_pts*100:.0f})"
        )
    reasons.append(
        f"Net debit {pick.total_debit:.2f} pts (${pick.total_debit*100:.0f} per 1-lot): "
        f"put fly {pick.fly_debit:.2f} pts ({pick.debit_pct_width:.1f}% of the "
        f"{pick.wing_width:.0f}-pt wing) + {hedge_lbl} {pick.cal_debit:.2f} pts. "
        f"Net theta ${pick.net_theta*100:+.2f}/day, net vega ${pick.net_vega*100:+.1f} "
        f"per vol point, residual delta ${pick.net_delta*100:+.1f} per SPX point. "
        f"{loss_note}; max profit at the body is "
        f"{pick.max_profit_pts:.2f} pts (${pick.max_profit_pts*100:.0f})"
        f"{'' if (pick.is_same_expiry or pick.call_kind in SMSF_PUT_HEDGES) else ', ignoring the call residual'}."
    )
    reasons.append(
        "These entry rules (debit as % of width, VIX3M bands, DTE pairs) are heuristics "
        "from the discussion, not a backtested edge. Model prices in DEMO are Black-Scholes "
        "with a VIX-based skew, not live Cboe quotes. Research and education only."
    )
    return {"headline": headline, "pick": pick, "fit": fit, "reasons": reasons, "ranked": ranked, "passed_over": passed_over}


# ---------------------------------------------------------------------------
# Payoff / T+0 mark
# ---------------------------------------------------------------------------

def intrinsic(S: float, K: float, right: str) -> float:
    return max(K - S, 0.0) if right == "P" else max(S - K, 0.0)


def payoff_at_front_expiry_puts_only(S: float, st: Structure) -> float:
    """Put-fly intrinsic at front expiry minus the original fly debit, in points.

    Used in unit tests. The call diagonal is ignored.
    """
    points = 0.0
    for lg in st.legs:
        if lg.right != "P":
            continue
        points += lg.qty * intrinsic(S, lg.strike, "P")
    return points - st.fly_debit


def compact_notation(st: Structure) -> str:
    """Compact 5-leg notation, e.g. '+1 7550P / −2 7300P / +1 7050P · −1 8025C Mar / +1 8075C Apr'."""
    from datetime import datetime as _dt

    def mon(exp: str) -> str:
        try:
            return _dt.strptime(exp, "%Y%m%d").strftime("%b")
        except ValueError:
            return exp

    up, body, low = st.put_strikes
    hs, hl = st.hedge_strikes
    hr = st.hedge_legs[0].right
    if st.call_kind in SMSF_PUT_HEDGES:
        return (
            f"+1 {int(up)}P / −2 {int(body)}P / +1 {int(low)}P"
            f" · −1 {int(hs)}{hr} {mon(st.front_exp)} / +1 {int(hl)}{hr} {mon(st.back_exp)}"
        )
    if st.front_exp == st.back_exp or (
        st.account_mode == "SMSF" and st.call_kind in SMSF_CALL_HEDGES
    ):
        return (
            f"+1 {int(up)}P / −2 {int(body)}P / +1 {int(low)}P"
            f" · −1 {int(hs)}{hr} / +1 {int(hl)}{hr}"
        )
    return (
        f"+1 {int(up)}P / −2 {int(body)}P / +1 {int(low)}P"
        f" · −1 {int(hs)}{hr} {mon(st.front_exp)} / +1 {int(hl)}{hr} {mon(st.back_exp)}"
    )


# ---------------------------------------------------------------------------
# Quote quality + per-leg IV
# ---------------------------------------------------------------------------

# Spread (points) or fraction of mid that we treat as unusable for live marks.
_WIDE_SPREAD_PTS = 8.0
_WIDE_SPREAD_FRAC = 0.35
# Mid vs model-price relative gap that triggers a model fallback.
_MODEL_DEV = 0.55
# Failed IV solves land on ~0 or the 5.0 cap in implied_vol().
_IV_FLOOR, _IV_CEIL = 0.03, 4.99


def leg_iv_decimal(iv: float | None) -> float | None:
    """Normalise a stored IV (vol points or decimal) to a usable decimal.

    Returns None for missing, non-finite, or failed-solve values (0 or 5.0).
    """
    if iv is None:
        return None
    try:
        x = float(iv)
    except (TypeError, ValueError):
        return None
    if not (x == x) or x <= 0:  # NaN or non-positive
        return None
    dec = x / 100.0 if x > 2.0 else x
    if dec < _IV_FLOOR or dec >= _IV_CEIL:
        return None
    return float(dec)


def _skew_kw(settings: dict) -> dict:
    sk = (settings or {}).get("pricing") or {}
    return {
        "put_skew": sk.get("put_skew", 0.35),
        "call_skew": sk.get("call_skew", 0.10),
        "smile": sk.get("smile", 0.50),
        "wing_convexity": sk.get("wing_convexity", 0.15),
    }


def model_leg_price(S, K, dte, right, term, r, q, settings, iv_shock=0.0) -> dict:
    return option_metrics(
        S, K, dte, right, term, r, q,
        skew_params=(settings or {}).get("pricing"),
        iv_shock=iv_shock,
    )


def source_kind(source: str | None) -> str:
    s = (source or "").lower()
    if "model" in s or s == "":
        return "Model"
    if "mdt2" in s or "frozen" in s and "delayed" not in s:
        return "Frozen"
    if "mdt4" in s or "delayed-frozen" in s or "delayed_frozen" in s:
        return "Frozen"
    if "mdt3" in s or (s.startswith("ib") and "delayed" in s):
        return "Delayed"
    if "mdt1" in s or s.startswith("ib"):
        return "Live"
    return "Model"


def aggregate_data_quality(legs: list[Leg]) -> str:
    kinds = {source_kind(getattr(lg, "source", "")) for lg in legs}
    if len(kinds) == 1:
        return next(iter(kinds))
    if "Model" in kinds:
        return "Mixed"
    if "Frozen" in kinds:
        return "Frozen"
    if "Delayed" in kinds:
        return "Delayed"
    return "Mixed"


def _entry_commission_pts(st: Structure, settings: dict) -> float:
    n = sum(abs(lg.qty) for lg in st.legs)
    comm = float((settings or {}).get("costs", {}).get("commission_per_contract", 1.50))
    return (n * comm) / 100.0  # dollars → SPX points


def assess_quote_quality(
    st: Structure,
    spot: float,
    term: VolTerm,
    r: float,
    q: float,
    settings: dict,
) -> Structure:
    """Guard against stale / wide / unsolvable quotes.

    If a leg's bid/ask is too wide, the mid is below intrinsic, the mid sits
    far outside the model's plausible range, or the IV looks like a failed
    solve (0 or 5.0), replace that leg's mid and IV with the model and flag
    it. Debits are recomputed from the cleaned mids so the risk graph and
    the displayed cost stay consistent.
    """
    notes: list[str] = []
    any_bad = False
    for lg in st.legs:
        reasons: list[str] = []
        dte = max(int(lg.dte), 0)
        model = model_leg_price(spot, lg.strike, dte, lg.right, term, r, q, settings)
        model_px = float(model["price"])
        mid = float(lg.mid)
        intrins = intrinsic(spot, lg.strike, lg.right)
        bid, ask = float(lg.bid), float(lg.ask)
        spread = (ask - bid) if (ask > 0 and bid >= 0 and ask >= bid) else 0.0

        if mid < intrins - 0.05:
            reasons.append("mid below intrinsic (negative time value)")
        if spread > max(_WIDE_SPREAD_PTS, _WIDE_SPREAD_FRAC * max(mid, 1.0)):
            reasons.append(f"wide bid/ask ({spread:.1f} pts)")
        if model_px > 0.50 and mid > 0 and abs(mid - model_px) / model_px > _MODEL_DEV:
            reasons.append(
                f"mid {mid:.2f} is far from the model {model_px:.2f}"
            )
        iv_dec = leg_iv_decimal(lg.iv)
        if iv_dec is None and lg.iv not in (None, 0, 0.0):
            reasons.append(f"unusable IV ({lg.iv})")
        elif iv_dec is None:
            # Try to solve from mid; if that also fails, fall back.
            T = max(dte, 0) / 365.0
            solved = implied_vol(mid, spot, lg.strike, T, r, q, lg.right) if mid > 0 else None
            if solved is None:
                reasons.append("IV could not be solved from the mid")
            else:
                lg.iv = solved * 100.0
                iv_dec = solved

        if reasons:
            any_bad = True
            lg.mid = model_px
            # Keep a tight model bid/ask so later checks don't re-flag.
            lg.bid = max(0.0, model_px - 0.15)
            lg.ask = model_px + 0.15
            lg.iv = float(model["iv"])
            lg.delta = float(model["delta"])
            lg.theta = float(model["theta"])
            lg.vega = float(model["vega"])
            lg.gamma = float(model.get("gamma", 0.0) or 0.0)
            lg.source = "model"
            notes.append(
                f"{int(lg.strike)}{lg.right} {lg.expiry}: "
                + "; ".join(reasons)
                + " — using model price"
            )
        elif iv_dec is not None:
            # Re-solve from the (good) mid so T+0 at spot is exact.
            T = max(dte, 0) / 365.0
            solved = implied_vol(mid, spot, lg.strike, T, r, q, lg.right)
            if solved is not None:
                lg.iv = solved * 100.0

    # Recompute debits from (possibly cleaned) mids so the graph matches.
    by = {(lg.right, lg.qty, lg.expiry): lg for lg in st.legs}
    puts = [lg for lg in st.legs if lg.right == "P"]
    calls = [lg for lg in st.legs if lg.right == "C"]
    if len(st.legs) >= 5:
        try:
            up_k, sp_k, lp_k = st.put_strikes
            upper = next(
                lg for lg in puts
                if lg.qty > 0 and lg.expiry == st.front_exp and abs(lg.strike - up_k) < 1e-9
            )
            short_p = next(lg for lg in puts if lg.qty <= -2)
            low = next(
                lg for lg in puts
                if lg.qty > 0 and lg.expiry == st.front_exp and abs(lg.strike - lp_k) < 1e-9
            )
            hs, hl = st.hedge_legs
            st.fly_debit = float(upper.mid - 2.0 * short_p.mid + low.mid)
            st.cal_debit = float(hl.mid - hs.mid)
            st.total_debit = st.fly_debit + st.cal_debit
            if st.wing_width:
                st.debit_pct_width = (st.fly_debit / st.wing_width) * 100.0
        except (StopIteration, IndexError, ValueError):
            pass

    st.quality_notes = notes
    st.data_quality = aggregate_data_quality(st.legs)
    st.quotes_ok = not any_bad
    return st


def price_leg(
    lg: Leg,
    S: float,
    dte: float,
    term: VolTerm,
    r: float,
    q: float,
    settings: dict,
    iv_shock: float = 0.0,
) -> float:
    """Revalue one leg at spot S, remaining ``dte``, this strike's IV + shock.

    Uses the leg's own implied vol (sticky-strike, so each strike keeps the
    skew already in its IV). Falls back to the model smile when the stored
    IV is unusable. A zero or negative remaining DTE goes to intrinsic.
    IV shock is in vol points and is applied to every living leg.
    """
    if dte is None or dte <= 0:
        return intrinsic(S, lg.strike, lg.right)
    iv = leg_iv_decimal(lg.iv)
    if iv is None:
        iv = skewed_iv(S, lg.strike, dte, r, q, term, **_skew_kw(settings))
    iv = min(max(iv + iv_shock / 100.0, 0.05), 1.50)
    T = max(float(dte), 0.0) / 365.0
    return float(bs_price(S, lg.strike, T, r, q, iv, lg.right))


def mark_structure(
    st: Structure,
    S: float,
    term: VolTerm,
    r: float,
    q: float,
    settings: dict,
    days_ahead: int = 0,
    iv_shock: float = 0.0,
    at_front_expiry: bool = False,
    include_costs: bool = False,
) -> float:
    """Mark-to-model P&L vs entry mid, in points, for one 1-lot.

    - Each living leg is revalued with *its own* IV (per-strike skew) plus
      a parallel IV shock. This makes T+0 at the current spot ≈ 0 (mid-to-mid)
      or ≈ −costs when ``include_costs`` is on — even in LIVE mode, where a
      fresh VIX-term smile would not recover the entry mid.
    - At front expiry, front legs go to intrinsic. The back-month long call
      is marked with remaining time (back_dte − front_dte) and its own IV,
      not intrinsic. ``days_ahead`` is ignored in that branch so it cannot
      be subtracted twice.
    - The ×2 short puts come from ``lg.qty == -2``. P&L is in SPX points;
      dollars = points × 100.
    """
    pnl = 0.0
    for lg in st.legs:
        is_front = lg.expiry == st.front_exp
        if at_front_expiry and is_front:
            px = intrinsic(S, lg.strike, lg.right)
        else:
            if at_front_expiry:
                # Remaining life of the back-month call only. Do not also
                # subtract days_ahead — the 'front expiry' horizon is fixed.
                dte = max(st.back_dte - st.front_dte, 0)
            else:
                dte = max(lg.dte - days_ahead, 0)
            px = price_leg(lg, S, dte, term, r, q, settings, iv_shock=iv_shock)
        pnl += lg.qty * (px - lg.mid)
    if include_costs:
        pnl -= _entry_commission_pts(st, settings)
    return float(pnl)


def pnl_grid(
    st: Structure,
    spot: float,
    term: VolTerm,
    r: float,
    q: float,
    settings: dict,
    pct_range: float = 0.12,
    n: int = 161,
    iv_shock: float = 0.0,
    extra_days: list[int] | None = None,
    include_costs: bool = True,
) -> pd.DataFrame:
    """Spot grid with P&L at T+0, optional T+N, and at front expiry.

    The x-range is at least ``pct_range`` around spot and is widened to
    include every strike (plus a 2% pad) so the lower wing and the short
    call are visible. T+0 includes entry commissions so P&L at the current
    spot is ≈ −costs. The puts-only column is the textbook tent, with no
    costs, for comparison.
    """
    strikes = [lg.strike for lg in st.legs] or [spot]
    pad = 0.02
    lo = min(spot * (1.0 - pct_range), min(strikes) * (1.0 - pad))
    hi = max(spot * (1.0 + pct_range), max(strikes) * (1.0 + pad))
    # Keep a little room on a very tight strike cluster
    if hi - lo < spot * 0.08:
        lo, hi = spot * 0.94, spot * 1.08
    spots = np.linspace(lo, hi, n)
    days = extra_days or [30]
    rows = []
    for S in spots:
        row = {
            "spot": S,
            "pnl_t0": mark_structure(
                st, S, term, r, q, settings, days_ahead=0, iv_shock=iv_shock,
                include_costs=include_costs,
            ),
            "pnl_front_expiry": mark_structure(
                st, S, term, r, q, settings, at_front_expiry=True, iv_shock=iv_shock,
                include_costs=include_costs,
            ),
            "pnl_puts_only_expiry": payoff_at_front_expiry_puts_only(S, st),
        }
        for d in days:
            if d < st.front_dte:
                row[f"pnl_t{d}"] = mark_structure(
                    st, S, term, r, q, settings, days_ahead=d, iv_shock=iv_shock,
                    include_costs=include_costs,
                )
        rows.append(row)
    return pd.DataFrame(rows)


def structure_to_row(st: Structure) -> dict:
    up, sp, lp = st.put_strikes
    sc, lc = st.call_strikes
    g = st.net_greeks_dollars()
    return {
        "ID": st.id,
        "DTE_Pair": (
            f"{st.front_dte}/{st.back_dte}"
            if (st.call_kind in SMSF_PUT_HEDGES or (st.account_mode != "SMSF" and st.front_exp != st.back_exp))
            else f"{st.front_dte}"
        ),
        "Front_Exp": st.front_exp,
        "Back_Exp": st.back_exp,
        "Account": st.account_mode,
        "Call_Kind": st.call_kind,
        "Front_Kind": st.front_kind,
        "Back_Kind": st.back_kind,
        "Structure": st.name,
        "Skip": int(round(st.skip)),
        "Wing_Width": f"{int(st.wing_width)} / {int(st.lower_width)}",
        "Put_Fly_Strikes": f"+{int(up)} / -2x{int(sp)} / +{int(lp)}",
        "Call_Diag_Strikes": (
            f"-{int(sc)}{st.hedge_legs[0].right} / +{int(lc)}{st.hedge_legs[1].right}"
        ),
        "Fly_Debit_Pts": round(st.fly_debit, 2),
        "Fly_Debit_%": round(st.debit_pct_width, 1),
        "Cal_Debit_Pts": round(st.cal_debit, 2),
        "Total_Debit_Pts": round(st.total_debit, 2),
        "Net_Delta_$": round(g["delta_usd"], 1),
        "Net_Theta_$": round(g["theta_usd"], 2),
        "Net_Vega_$": round(g["vega_usd"], 1),
        "Wtd_Vega_$": round(g["wtd_vega_usd"], 1),
        "Net_Gamma_$": round(g["gamma_usd"], 3),
        "Cal_IV_Diff_%": round(st.cal_iv_diff, 2),
        "Fly_IV_Curvature": round(st.fly_iv_curvature, 2),
        "Theta_Eff_%": round(st.theta_efficiency, 3),
        "Put_Floor_$": round(st.max_loss_down_pts * 100.0, 0),
        "Max_Loss_$": round(st.max_loss_pts * 100.0, 0),
        "Put_Max_Profit_$": round(st.max_profit_pts * 100.0, 0),
        "Score": st.score,
        "Regime_Fit": st.regime_tag,
    }
