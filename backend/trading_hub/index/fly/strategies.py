# Ported from FLY strategies.py (spx_fly_app). Logic unchanged unless marked "hub:".
"""Separate scanners: Put BWB, Put calendar/diagonal, Call calendar/diagonal.

Each scanner builds candidates on its own expiry grid of SPX monthlies (SPXW
optional and labelled), on the configured strike multiple (default 25),
checks per-strategy regime conditions and greek filters, scores and ranks.

Every condition and score here is a HEURISTIC with no backtest behind it.
The only validated inputs are the big-move signals in regime.py (which flag
a high-risk window, not direction and not this strategy's P&L).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from .structures import (
    Leg,
    _leg_from_row,
    closest_row,
    grid_rows,
    intrinsic,
    price_leg,
    snap_strike,
    strike_multiple,
)

# ---------------------------------------------------------------------------
# Strategy registry
# ---------------------------------------------------------------------------

FLY = "fly"
PUT_BWB = "put_bwb"
PUT_CAL = "put_cal"
CALL_CAL = "call_cal"

STRATEGY_LABELS = {
    FLY: "Fly + call diagonal",
    PUT_BWB: "Put BWB",
    PUT_CAL: "Put calendar/diagonal",
    CALL_CAL: "Call calendar/diagonal",
}
ALL_STRATEGIES = [FLY, PUT_BWB, PUT_CAL, CALL_CAL]
NEW_STRATEGIES = [PUT_BWB, PUT_CAL, CALL_CAL]
CALENDARS = {PUT_CAL, CALL_CAL}

SMSF_BLOCK_REASON = (
    "IBKR rejects call calendars/diagonals in SMSF/cash accounts (the short call "
    "expires before the long call). Put calendars/diagonals are allowed."
)

HEURISTIC_TAG = "heuristic — no backtest"

WHY_FAVOURABLE = {
    PUT_BWB: (
        "A put broken-wing butterfly sells two ~25–30Δ puts against a long put above "
        "and a cheaper, further-out long put below. Its price depends on how rich the "
        "short strikes are against the two wings (the curvature of the skew), not on "
        "how steep the skew is: a skew that steepens evenly lifts the lower wing and "
        "the shorts together and leaves the price almost unchanged. So the scanner "
        "checks the shorts' IV against the straight line between the wings' IVs. "
        "Because the downside tail is defined, it can stay acceptable during a "
        "big-move cluster, but the skip leaves a fixed tail loss below the lower wing."
    ),
    PUT_CAL: (
        "A put calendar/diagonal sells a front-month put and owns a later put. It "
        "earns when the index stays near the strike and the back month holds its "
        "value against the front. What it really owns is the volatility between the "
        "two expiries (the forward vol), so it is less a bet on IV rising than on the "
        "back month gaining on the front. It likes low-to-moderate IV, a normal "
        "(contango) term structure and a calm regime. A big-move cluster is a poor "
        "fit: a fast move away from the strike collapses the spread. The forward vol "
        "you pay is shown for information; in contango it is always above the front "
        "IV, so it is not a pass/fail test."
    ),
    CALL_CAL: (
        "A call calendar/diagonal sells a front-month call and owns a later call. "
        "Same exposure as the put version at the same strike: the volatility between "
        "the two expiries, with the best result near the strike. It likes "
        "low-to-moderate IV, contango and a calm regime, and dislikes a big-move "
        "cluster. Not allowed in an IBKR SMSF/cash account."
    ),
}


def allowed_strategies(account_mode: str = "MGN") -> list[str]:
    if (account_mode or "MGN").strip().upper() == "SMSF":
        return [s for s in ALL_STRATEGIES if s != CALL_CAL]
    return list(ALL_STRATEGIES)


def is_allowed(strategy: str, account_mode: str = "MGN") -> bool:
    return strategy in allowed_strategies(account_mode)


# ---------------------------------------------------------------------------
# Default parameters (merged with settings.yaml → strategies:)
# ---------------------------------------------------------------------------

DEFAULTS: dict[str, dict] = {
    PUT_BWB: {
        "dte_min": 30,
        "dte_max": 150,
        "short_deltas": [-0.30, -0.25],
        "upper_widths": [50, 75, 100],
        "skips": [25, 50],
        "include_weeklies": False,
        "filters": {
            "delta_abs_max_usd": 15.0,
            "theta_min_usd": 5.0,
            "vega_min_usd": -500.0,
            "vega_max_usd": 50.0,
            "debit_pct_max": 25.0,      # debit as % of the upper wing width
            "max_loss_usd_max": 9000.0,
        },
        "conditions": {
            "body_rich_min_volpts": -0.3,  # shorts' IV minus the line between the wings' IVs
            "vix_min": 15.0,
            "vix_max": 30.0,
            "ma200_floor_pct": -10.0,
        },
    },
    PUT_CAL: {
        "front_dte_min": 20,
        "front_dte_max": 120,
        "back_gaps": [1, 2, 3],         # monthlies after the front
        "delta_targets": [-0.50, -0.40, -0.30],
        "back_shifts": [0, 25, 50, 100],
        "include_weeklies": False,
        "filters": {
            "delta_abs_max_usd": 15.0,
            "theta_min_usd": 5.0,
            "vega_min_usd": -150.0,     # time-weighted vega: a calendar is close to vega-neutral
            "vega_max_usd": 250.0,
            "raw_vega_max_usd": 600.0,  # parallel-shift vega cap: an IV collapse in both months
            "debit_pct_max": 60.0,      # debit as % of the long back leg
            "max_loss_usd_max": 7000.0,
        },
        "conditions": {
            "vix_min": 11.0,
            "vix_max": 22.0,
            "contango_ratio_max": 1.0,  # VIX / VIX3M below this = contango
            "event_window_days": 7,     # only used when an event calendar is loaded
            "ma200_floor_pct": -5.0,
        },
    },
    CALL_CAL: {
        "front_dte_min": 20,
        "front_dte_max": 120,
        "back_gaps": [1, 2, 3],
        "delta_targets": [0.50, 0.40, 0.30],
        "back_shifts": [0, 25, 50, 100],
        "include_weeklies": False,
        "filters": {
            "delta_abs_max_usd": 15.0,
            "theta_min_usd": 5.0,
            "vega_min_usd": -150.0,     # time-weighted vega: a calendar is close to vega-neutral
            "vega_max_usd": 250.0,
            "raw_vega_max_usd": 600.0,
            "debit_pct_max": 60.0,
            "max_loss_usd_max": 7000.0,
        },
        "conditions": {
            "vix_min": 11.0,
            "vix_max": 22.0,
            "contango_ratio_max": 1.0,
            "event_window_days": 7,
            "ma200_floor_pct": -5.0,
        },
    },
}


def strategy_params(strategy: str, settings: dict | None = None,
                    overrides: dict | None = None) -> dict:
    base = DEFAULTS[strategy]
    user = ((settings or {}).get("strategies") or {}).get(strategy) or {}
    out: dict = {}
    for k, v in base.items():
        if isinstance(v, dict):
            out[k] = {**v, **(user.get(k) or {})}
        else:
            out[k] = user.get(k, v)
    for k, v in (overrides or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        elif v is not None:
            out[k] = v
    return out


# ---------------------------------------------------------------------------
# Candidate
# ---------------------------------------------------------------------------

@dataclass
class Candidate:
    strategy: str
    name: str
    legs: list[Leg]
    front_exp: str
    back_exp: str
    front_dte: int
    back_dte: int
    front_kind: str
    back_kind: str
    total_debit: float
    net_delta: float
    net_theta: float
    net_vega: float
    net_gamma: float
    max_loss_pts: float
    max_profit_pts: float
    debit_pct_width: float
    width: float = 0.0           # BWB upper width; calendar back-strike shift
    skip: float = 0.0            # BWB lower skip
    iv_edge: float = 0.0         # calendar: front IV − back IV at the SAME (short) strike, vol pts
    front_iv: float = float("nan")   # calendar: front IV at the short strike, vol pts
    fwd_vol: float = float("nan")    # calendar: vol implied between the two expiries at that strike, vol pts
    fwd_premium: float = float("nan")  # calendar: fwd_vol − front_iv (information only)
    skew: float = 0.0            # put skew at the front expiry (vol pts), shown for information
    body_rich: float = 0.0       # BWB: shorts' IV minus the line between the wings' IVs (vol pts)
    max_profit_is_estimate: bool = False
    score: float = 0.0
    regime_tag: str = "STANDARD"
    reasons: list[str] = field(default_factory=list)
    conditions: list[tuple[str, bool, str]] = field(default_factory=list)
    filters: dict = field(default_factory=dict)
    data_quality: str = "Model"
    quality_notes: list[str] = field(default_factory=list)
    quotes_ok: bool = True
    account_mode: str = "MGN"
    fly_debit: float = 0.0       # compatibility; unused for these strategies

    # --- identity and labels ---------------------------------------------
    @property
    def short_leg(self) -> Leg:
        return next(lg for lg in self.legs if lg.qty < 0)

    @property
    def long_legs(self) -> list[Leg]:
        return [lg for lg in self.legs if lg.qty > 0]

    @property
    def id(self) -> str:
        if self.strategy == PUT_BWB:
            up = max(lg.strike for lg in self.legs if lg.qty > 0)
            lo = min(lg.strike for lg in self.legs if lg.qty > 0)
            sh = self.short_leg.strike
            return (
                f"PUT-BWB {self.front_dte}DTE | +{int(up)}/-2x{int(sh)}/+{int(lo)}P "
                f"| W{int(self.width)} S{int(self.skip)}"
            )
        s, ln = self.short_leg, self.long_legs[0]
        kind = "CAL" if abs(s.strike - ln.strike) < 0.5 else "DIAG"
        r = s.right
        return (
            f"{r}-{kind} {self.front_dte}/{self.back_dte}DTE | "
            f"-{int(s.strike)}{r} / +{int(ln.strike)}{r}"
        )

    @property
    def is_calendar(self) -> bool:
        return self.strategy in CALENDARS

    @property
    def is_same_expiry(self) -> bool:
        return len({lg.expiry for lg in self.legs}) <= 1

    @property
    def kind_label(self) -> str:
        if self.strategy == PUT_BWB:
            return "Put BWB"
        s, ln = self.short_leg, self.long_legs[0]
        noun = "calendar" if abs(s.strike - ln.strike) < 0.5 else "diagonal"
        return f"{'Put' if s.right == 'P' else 'Call'} {noun}"

    @property
    def short_name(self) -> str:
        if self.strategy == PUT_BWB:
            return (
                f"{self.front_dte} DTE · W{int(self.width)} / skip {int(self.skip)}"
            )
        return f"{self.front_dte}/{self.back_dte} DTE"

    @property
    def notation(self) -> str:
        from datetime import datetime as _dt

        def mon(exp: str) -> str:
            try:
                return _dt.strptime(exp, "%Y%m%d").strftime("%b")
            except ValueError:
                return exp

        parts = []
        for lg in sorted(self.legs, key=lambda x: (-x.strike if x.right == "P" else x.strike)):
            sign = "+" if lg.qty > 0 else "−"
            parts.append(f"{sign}{abs(lg.qty)} {int(lg.strike)}{lg.right} {mon(lg.expiry)}")
        return " / ".join(parts)

    @property
    def chart_title(self) -> str:
        if self.is_calendar:
            return f"{self.kind_label} {self.front_dte}/{self.back_dte} DTE"
        return f"Put BWB {self.front_dte} DTE (W{int(self.width)}, skip {int(self.skip)})"

    @property
    def key_strikes(self) -> list[tuple[float, str]]:
        out = []
        for lg in self.legs:
            tag = ("short" if lg.qty < 0 else "long")
            if self.is_calendar:
                tag += " front" if lg.expiry == self.front_exp else " back"
            out.append((lg.strike, f"{tag} {int(lg.strike)}{lg.right}"))
        return out

    @property
    def verdict_chips(self) -> list[str]:
        n_ok = sum(1 for _, ok, _ in self.conditions if ok)
        n = len(self.conditions)
        failing = [nm for nm, ok, _ in self.conditions if not ok]
        chip = f"Conditions {n_ok}/{n}"
        if failing:
            chip += f" · {failing[0]}"
        return [chip]

    @property
    def not_met_reason(self) -> str:
        failing = [txt for _, ok, txt in self.conditions if not ok]
        fails_f = [k for k, v in self.filters.items() if not v.get("ok", True)]
        bits = []
        if failing:
            bits.append("Conditions not met: " + "; ".join(failing))
        if fails_f:
            bits.append("Filters failing: " + ", ".join(fails_f))
        return " ".join(bits) or "The entry heuristic is not met."

    @property
    def n_filters_ok(self) -> int:
        return sum(1 for v in self.filters.values() if v.get("ok"))

    @property
    def all_filters_ok(self) -> bool:
        return bool(self.filters) and all(v.get("ok") for v in self.filters.values())

    def net_greeks_dollars(self) -> dict[str, float]:
        # Time-weighted vega: IVs do not move in parallel across expiries. As a rule of thumb a move
        # of 1 point in the front month comes with about sqrt(T_front / T_back) of a point in the
        # back month, so each leg's vega is scaled by sqrt(front DTE / its own DTE). Raw vega is the
        # parallel-shift number; for a calendar it overstates how long volatility the position is.
        fd = max(float(self.front_dte or 0), 1.0)
        wtd = sum(lg.qty * lg.vega * (fd / max(float(lg.dte or fd), 1.0)) ** 0.5 for lg in self.legs)
        front = sum(lg.qty * lg.vega for lg in self.legs if lg.expiry == self.front_exp)
        return {
            "delta_usd": self.net_delta * 100.0,
            "theta_usd": self.net_theta * 100.0,
            "vega_usd": self.net_vega * 100.0,
            "gamma_usd": self.net_gamma * 100.0,
            "wtd_vega_usd": float(wtd) * 100.0,
            "front_vega_usd": float(front) * 100.0,   # front-month IV +1 pt with the back month unchanged
        }

    def recompute_from_legs(self) -> None:
        self.total_debit = float(sum(lg.qty * lg.mid for lg in self.legs))
        self.net_delta = float(sum(lg.qty * lg.delta for lg in self.legs))
        self.net_theta = float(sum(lg.qty * lg.theta for lg in self.legs))
        self.net_vega = float(sum(lg.qty * lg.vega for lg in self.legs))
        self.net_gamma = float(sum(lg.qty * lg.gamma for lg in self.legs))


# ---------------------------------------------------------------------------
# Expiry grid
# ---------------------------------------------------------------------------

@dataclass
class Expiry:
    exp: str
    dte: int
    kind: str            # monthly | weekly
    trading_class: str   # SPX | SPXW


def demo_expiry_grid(today: date, include_weeklies: bool = False,
                     max_dte: int = 300) -> list[Expiry]:
    from .market import monthly_expiries, all_fridays
    out: dict[str, Expiry] = {}
    for d in monthly_expiries(today + timedelta(days=1), 14):
        dte = (d - today).days
        if dte <= max_dte:
            out[d.strftime("%Y%m%d")] = Expiry(d.strftime("%Y%m%d"), dte, "monthly", "SPX")
    if include_weeklies:
        for d in all_fridays(today + timedelta(days=7), today + timedelta(days=max_dte)):
            key = d.strftime("%Y%m%d")
            if key not in out:
                out[key] = Expiry(key, (d - today).days, "weekly", "SPXW")
    return sorted(out.values(), key=lambda e: e.dte)


def _label_kind(e: Expiry) -> str:
    return "monthly" if e.kind == "monthly" else "SPXW weekly"


# ---------------------------------------------------------------------------
# Market context used by conditions
# ---------------------------------------------------------------------------

@dataclass
class Context:
    spot: float
    vix: float
    vix9d: float
    vix3m: float
    rv10: float
    dist_ma200_pct: float
    cluster: bool
    strong_cluster: bool
    n_signals: int
    event_calendar: list
    today: date
    term: Any = None
    r: float = 0.04
    q: float = 0.013


def context_from(regime, market, settings: dict, today: date) -> Context:
    def _f(x, default):
        try:
            v = float(x)
            return v if v == v else default
        except (TypeError, ValueError):
            return default
    return Context(
        spot=float(market.spot),
        vix=_f(regime.vix, 18.0),
        vix9d=_f(regime.vix9d, _f(regime.vix, 18.0)),
        vix3m=_f(regime.vix3m, _f(regime.vix, 18.0)),
        rv10=_f(regime.rv10, 0.0),
        dist_ma200_pct=_f(regime.dist_ma200_pct, 0.0),
        cluster=bool(regime.cluster),
        strong_cluster=bool(regime.strong_cluster),
        n_signals=int(regime.n_on),
        event_calendar=list((settings or {}).get("event_calendar") or []),
        today=today,
        term=getattr(market, "term", None),
        r=float(getattr(market, "r", 0.04)),
        q=float(getattr(market, "q", 0.013)),
    )


def _events_before(ctx: Context, exp: str) -> list[dict]:
    from datetime import datetime
    out = []
    end = datetime.strptime(exp, "%Y%m%d").date()
    for ev in ctx.event_calendar:
        raw = ev.get("date")
        if raw is None:
            continue
        d = raw if isinstance(raw, date) else datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
        if ctx.today <= d <= end:
            out.append({**ev, "date": d})
    return out


def iv_points(x) -> float:
    """IV in vol points whether the chain stores decimals (IB) or points (model)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return float("nan")
    return v * 100.0 if v <= 2.0 else v


def put_skew_volpts(puts: pd.DataFrame) -> float:
    """IV(25Δ put) − IV(50Δ put), in vol points, from one expiry's chain."""
    if puts is None or puts.empty:
        return float("nan")
    p25 = closest_row(puts, "delta", -0.25)
    p50 = closest_row(puts, "delta", -0.50)
    return iv_points(p25["iv"]) - iv_points(p50["iv"])


# ---------------------------------------------------------------------------
# Filters and scoring
# ---------------------------------------------------------------------------

def _check_filters(c: Candidate, f: dict) -> dict:
    g = c.net_greeks_dollars()
    loss_usd = -c.max_loss_pts * 100.0
    return {
        "delta": {
            "ok": abs(g["delta_usd"]) <= f["delta_abs_max_usd"],
            "value": g["delta_usd"],
            "rule": f"|Δ| ≤ ${f['delta_abs_max_usd']:.0f}/pt",
        },
        "theta": {
            "ok": g["theta_usd"] >= f["theta_min_usd"],
            "value": g["theta_usd"],
            "rule": f"θ ≥ ${f['theta_min_usd']:.0f}/day",
        },
        "vega": {
            # Calendars: time-weighted vega in the band (term-structure exposure) AND raw parallel
            # vega under a cap. Same-strike calendars read ~0 time-weighted by construction, so the
            # band alone filters almost nothing and would let an IV-crush exposure of any size through.
            "ok": (
                f["vega_min_usd"] <= (g["wtd_vega_usd"] if c.is_calendar else g["vega_usd"]) <= f["vega_max_usd"]
                and (not c.is_calendar or g["vega_usd"] <= f.get("raw_vega_max_usd", float("inf")))
            ),
            "value": g["wtd_vega_usd"] if c.is_calendar else g["vega_usd"],
            "rule": (
                f"time-weighted ν in ${f['vega_min_usd']:.0f}..${f['vega_max_usd']:.0f}, "
                f"raw ν ≤ ${f.get('raw_vega_max_usd', float('inf')):.0f} (now ${g['vega_usd']:.0f})"
                if c.is_calendar else
                f"ν in ${f['vega_min_usd']:.0f}..${f['vega_max_usd']:.0f}"
            ),
        },
        "debit %": {
            "ok": c.debit_pct_width <= f["debit_pct_max"],
            "value": c.debit_pct_width,
            "rule": f"debit ≤ {f['debit_pct_max']:.0f}%",
        },
        "max loss": {
            "ok": loss_usd <= f["max_loss_usd_max"],
            "value": -loss_usd,
            "rule": f"max loss ≤ ${f['max_loss_usd_max']:,.0f}",
        },
    }


def _score(c: Candidate) -> float:
    score = 40.0
    for _, ok, _ in c.conditions:
        score += 5.0 if ok else -4.0
    for v in c.filters.values():
        score += 3.0 if v.get("ok") else -6.0
    risk_usd = max(500.0, -c.max_loss_pts * 100.0)
    theta_eff = (c.net_theta * 100.0) / risk_usd * 100.0   # % of risk per day
    score += float(np.clip(theta_eff * 25.0, -10.0, 10.0))
    if not c.is_calendar:
        # richer shorts against the wings = a cheaper butterfly. Calendars get no price term: the forward
        # vol they pay is shown, not scored, because nothing here says a cheaper one does better.
        score += float(np.clip(c.body_rich * 8.0, -6.0, 6.0))
    return round(float(np.clip(score, 0.0, 100.0)), 1)


def _tag(c: Candidate) -> str:
    conds_ok = all(ok for _, ok, _ in c.conditions)
    prefix = "PUT-BWB" if c.strategy == PUT_BWB else "CAL"
    if conds_ok and c.all_filters_ok and c.net_theta > 0:
        return f"{prefix} FAVORED (conditions + filters)"
    if conds_ok:
        return f"{prefix} COND-OK (filters failing)"
    return "STANDARD"


def finalize(c: Candidate, params: dict) -> Candidate:
    c.filters = _check_filters(c, params["filters"])
    c.score = _score(c)
    c.regime_tag = _tag(c)
    return c


# ---------------------------------------------------------------------------
# Put BWB
# ---------------------------------------------------------------------------

def _sig(n: int) -> str:
    return f"{n} independent big-move signal{'s' if n != 1 else ''} on"


def body_rich_volpts(legs: list[Leg]) -> float:
    """Shorts' IV minus the straight line between the two wings' IVs at the short strike, in vol points.

    Positive: the short strikes are rich against the wings (a cheaper butterfly). Negative: the skew is
    convex there and the butterfly pays for it. A skew that tilts evenly leaves this unchanged.
    """
    longs = sorted((lg for lg in legs if lg.qty > 0), key=lambda lg: lg.strike)
    short = next((lg for lg in legs if lg.qty < 0), None)
    if short is None or len(longs) < 2:
        return float("nan")
    lo, up = longs[0], longs[-1]
    if up.strike <= lo.strike:
        return float("nan")
    w = (short.strike - lo.strike) / (up.strike - lo.strike)
    chord = iv_points(lo.iv) + w * (iv_points(up.iv) - iv_points(lo.iv))
    return float(iv_points(short.iv) - chord)


def bwb_conditions(ctx: Context, body_rich: float, cfg: dict) -> list[tuple[str, bool, str]]:
    floor = cfg.get("body_rich_min_volpts", -0.3)
    return [
        (
            "Shorts rich against the wings",
            body_rich == body_rich and body_rich >= floor,
            f"short-strike IV {body_rich:+.2f} vol pts against the line between the wings (want ≥ {floor:+.1f})",
        ),
        (
            "IV elevated, not extreme",
            cfg["vix_min"] <= ctx.vix <= cfg["vix_max"],
            f"VIX {ctx.vix:.1f} (want {cfg['vix_min']:.0f}–{cfg['vix_max']:.0f})",
        ),
        (
            "IV over realised",
            ctx.rv10 <= 0 or ctx.vix >= ctx.rv10,
            f"VIX {ctx.vix:.1f} vs 10-day realised {ctx.rv10:.1f}",
        ),
        (
            "Not in a deep drawdown",
            ctx.dist_ma200_pct >= cfg["ma200_floor_pct"],
            f"SPX {ctx.dist_ma200_pct:+.1f}% vs 200-day (want ≥ {cfg['ma200_floor_pct']:.0f}%)",
        ),
        (
            "Cluster tolerated",
            not ctx.strong_cluster,
            (
                f"{_sig(ctx.n_signals)} — a 3+ cluster caps the verdict"
                if ctx.strong_cluster else
                f"{_sig(ctx.n_signals)}; a defined-risk BWB is acceptable"
            ),
        ),
    ]


def _bwb_max_loss_pts(legs: list[Leg], debit: float) -> float:
    ks = sorted({lg.strike for lg in legs})
    spots = [0.0] + ks + [ks[-1] + 1000.0]
    vals = []
    for S in spots:
        vals.append(sum(lg.qty * intrinsic(S, lg.strike, lg.right) for lg in legs) - debit)
    return float(min(vals))


def build_put_bwbs(
    expiries: list[Expiry],
    chains: dict,
    ctx: Context,
    settings: dict,
    params: dict,
    account_mode: str = "MGN",
) -> list[Candidate]:
    step = strike_multiple(settings)
    out: list[Candidate] = []
    for e in expiries:
        if not (params["dte_min"] <= e.dte <= params["dte_max"]):
            continue
        if e.kind != "monthly" and not params.get("include_weeklies"):
            continue
        puts = grid_rows(chains.get(("P", e.exp), pd.DataFrame()), step)
        if puts is None or puts.empty:
            continue
        skew = put_skew_volpts(puts)
        by_k = {float(k): row for k, row in zip(puts["strike"], puts.to_dict("records"))}
        seen = set()
        for sd in params["short_deltas"]:
            short = closest_row(puts, "delta", float(sd))
            ks = float(short["strike"])
            for w in params["upper_widths"]:
                for skip in params["skips"]:
                    ku = snap_strike(ks + float(w), step)
                    kl = snap_strike(ks - float(w) - float(skip), step)
                    if ku not in by_k or kl not in by_k:
                        continue
                    key = (e.exp, ks, ku, kl)
                    if key in seen:
                        continue
                    seen.add(key)
                    up, lo = pd.Series(by_k[ku]), pd.Series(by_k[kl])
                    legs = [
                        _leg_from_row(up, +1, e.dte),
                        _leg_from_row(short, -2, e.dte),
                        _leg_from_row(lo, +1, e.dte),
                    ]
                    debit = float(sum(lg.qty * lg.mid for lg in legs))
                    rich = body_rich_volpts(legs)
                    conds = bwb_conditions(ctx, rich, params["conditions"])
                    width = ku - ks
                    actual_skip = (ks - kl) - width
                    c = Candidate(
                        strategy=PUT_BWB,
                        name=f"Put BWB W{int(width)}/skip {int(actual_skip)}",
                        legs=legs,
                        front_exp=e.exp, back_exp=e.exp,
                        front_dte=e.dte, back_dte=e.dte,
                        front_kind=_label_kind(e), back_kind=_label_kind(e),
                        total_debit=debit,
                        net_delta=0, net_theta=0, net_vega=0, net_gamma=0,
                        max_loss_pts=_bwb_max_loss_pts(legs, debit),
                        max_profit_pts=width - debit,
                        debit_pct_width=(debit / width * 100.0) if width else float("nan"),
                        width=width, skip=actual_skip, skew=skew, body_rich=rich,
                        conditions=list(conds),
                        account_mode=account_mode,
                    )
                    c.recompute_from_legs()
                    out.append(finalize(c, params))
    return out


# ---------------------------------------------------------------------------
# Calendars / diagonals
# ---------------------------------------------------------------------------

def forward_vol_volpts(front_iv: float, front_dte: float, back_iv: float, back_dte: float) -> float:
    """Vol implied for the stretch between the two expiries, from the two IVs at one strike (vol points).

    Total variance adds up over time: back² · T_back = front² · T_front + forward² · (T_back − T_front).
    NaN when that would be negative (the back month far below the front: stale quotes or deep backwardation).
    """
    if not (back_dte > front_dte > 0) or front_iv != front_iv or back_iv != back_iv:
        return float("nan")
    var = (back_iv ** 2 * back_dte - front_iv ** 2 * front_dte) / (back_dte - front_dte)
    return float(var ** 0.5) if var > 0 else float("nan")


def calendar_conditions(ctx: Context, front_exp: str, cfg: dict) -> list[tuple[str, bool, str]]:
    """Regime conditions only. The price of the spread (forward vol against the front IV) is reported on the
    candidate, not tested here: in contango the forward vol is above the front IV by construction, so a
    'front IV at or above back IV' test can never pass together with the contango test."""
    ratio = ctx.vix / ctx.vix3m if ctx.vix3m else 1.0
    out = [
        (
            "Low-to-moderate IV",
            cfg["vix_min"] <= ctx.vix <= cfg["vix_max"],
            f"VIX {ctx.vix:.1f} (want {cfg['vix_min']:.0f}–{cfg['vix_max']:.0f})",
        ),
        (
            "Contango",
            ratio < cfg["contango_ratio_max"],
            f"VIX/VIX3M {ratio:.3f} (want < {cfg['contango_ratio_max']:.2f}); VIX9D {ctx.vix9d:.1f}",
        ),
    ]
    if ctx.event_calendar:
        # Every front month 20+ days out has a Fed meeting or CPI before it expires, so "no event before
        # the front expiry" would always fail. The test is the days just after entry; the rest is counted.
        from datetime import timedelta as _td
        win = int(cfg.get("event_window_days", 7))
        events = _events_before(ctx, front_exp)
        soon = [ev for ev in events if ev["date"] <= ctx.today + _td(days=win)]
        out.append((
            f"No event in the next {win} days",
            not soon,
            (
                f"{soon[0].get('name', 'event')} on {soon[0]['date']}" if soon
                else f"none in {win} days; {len(events)} before the front expiry"
            ),
        ))
    out.append((
        "Calm regime",
        (not ctx.cluster) and ctx.dist_ma200_pct >= cfg["ma200_floor_pct"],
        (
            f"{_sig(ctx.n_signals)}; SPX "
            f"{ctx.dist_ma200_pct:+.1f}% vs 200-day — a cluster is a poor fit"
        ),
    ))
    return out


def _cal_max_loss_model(c: "Candidate", ctx: "Context", settings: dict) -> float:
    """Worst front-expiry P&L over a wide spot range (0.3×–1.7× spot), in points.

    The back leg is marked with its remaining time and entry IV. Deep in the
    money a European back option trades below intrinsic (carry), so the loss
    can exceed the simple debit (+ gap) bound by roughly K·r·Δt.
    """
    from .structures import mark_structure
    term = ctx.term or _NULL_TERM
    spots = np.linspace(0.3 * ctx.spot, 1.7 * ctx.spot, 141)
    vals = [mark_structure(c, float(S), term, ctx.r, ctx.q, settings, at_front_expiry=True)
            for S in spots]
    return float(min(vals))


def _cal_max_loss_pts(short: Leg, long: Leg, debit: float) -> float:
    """Bound at front expiry: debit, plus strike gap when the long is further OTM.

    Same-strike calendar: −debit (the long back option is worth at least the
    front's intrinsic, ignoring early-exercise/European-discount effects).
    Diagonal with the long further OTM: −(debit + |strike gap|).
    """
    if short.right == "P":
        gap = max(0.0, short.strike - long.strike)
    else:
        gap = max(0.0, long.strike - short.strike)
    return float(-(debit + gap)) if (debit + gap) > 0 else float(min(-debit, 0.0))


def build_calendars(
    right: str,
    expiries: list[Expiry],
    chains: dict,
    ctx: Context,
    settings: dict,
    params: dict,
    account_mode: str = "MGN",
) -> list[Candidate]:
    right = right.upper()[0]
    strategy = PUT_CAL if right == "P" else CALL_CAL
    if not is_allowed(strategy, account_mode):
        return []
    step = strike_multiple(settings)
    usable = [
        e for e in expiries
        if e.kind == "monthly" or params.get("include_weeklies")
    ]
    monthlies = [e for e in usable if e.kind == "monthly"]
    out: list[Candidate] = []
    for f in usable:
        if not (params["front_dte_min"] <= f.dte <= params["front_dte_max"]):
            continue
        fchain = grid_rows(chains.get((right, f.exp), pd.DataFrame()), step)
        if fchain is None or fchain.empty:
            continue
        later = [m for m in monthlies if m.dte > f.dte]
        backs = []
        for gap in params["back_gaps"]:
            if 1 <= int(gap) <= len(later):
                backs.append(later[int(gap) - 1])
        for b in backs:
            bchain = grid_rows(chains.get((right, b.exp), pd.DataFrame()), step)
            if bchain is None or bchain.empty:
                continue
            bk = {float(k): row for k, row in zip(bchain["strike"], bchain.to_dict("records"))}
            seen = set()
            for dt in params["delta_targets"]:
                short = closest_row(fchain, "delta", float(dt))
                ks = float(short["strike"])
                for shift in params["back_shifts"]:
                    kl = ks - float(shift) if right == "P" else ks + float(shift)
                    kl = snap_strike(kl, step)
                    if kl not in bk or (ks, kl) in seen:
                        continue
                    seen.add((ks, kl))
                    long = pd.Series(bk[kl])
                    legs = [_leg_from_row(short, -1, f.dte), _leg_from_row(long, +1, b.dte)]
                    # Never the long expiring first.
                    if not (legs[1].expiry > legs[0].expiry and b.dte > f.dte):
                        continue
                    debit = float(legs[1].mid - legs[0].mid)
                    # Front against back at the SAME strike (the short's), so skew between two different
                    # strikes is not read as term structure. Interpolated when the back month has no such strike.
                    f_iv = iv_points(short["iv"])
                    if ks in bk:
                        b_iv = iv_points(bk[ks]["iv"])
                    else:
                        bks = sorted(bk)
                        b_iv = float(np.interp(ks, bks, [iv_points(bk[k]["iv"]) for k in bks]))
                    iv_edge = f_iv - b_iv
                    fwd = forward_vol_volpts(f_iv, f.dte, b_iv, b.dte)
                    conds = calendar_conditions(ctx, f.exp, params["conditions"])
                    rem = max(b.dte - f.dte, 0)
                    peak_back = price_leg(legs[1], ks, rem, ctx.term or _NULL_TERM, ctx.r, ctx.q, settings)
                    noun = "calendar" if abs(ks - kl) < 0.5 else f"diagonal {int(abs(ks - kl))}"
                    c = Candidate(
                        strategy=strategy,
                        name=f"{'Put' if right == 'P' else 'Call'} {noun}",
                        legs=legs,
                        front_exp=f.exp, back_exp=b.exp,
                        front_dte=f.dte, back_dte=b.dte,
                        front_kind=_label_kind(f), back_kind=_label_kind(b),
                        total_debit=debit,
                        net_delta=0, net_theta=0, net_vega=0, net_gamma=0,
                        max_loss_pts=_cal_max_loss_pts(legs[0], legs[1], debit),
                        max_profit_pts=float(peak_back - debit),
                        debit_pct_width=(debit / legs[1].mid * 100.0) if legs[1].mid > 0 else float("nan"),
                        width=abs(ks - kl), iv_edge=iv_edge, front_iv=f_iv, fwd_vol=fwd,
                        fwd_premium=(fwd - f_iv) if fwd == fwd else float("nan"),
                        max_profit_is_estimate=True,
                        conditions=list(conds),
                        account_mode=account_mode,
                    )
                    c.recompute_from_legs()
                    c.max_loss_pts = min(c.max_loss_pts, _cal_max_loss_model(c, ctx, settings))
                    out.append(finalize(c, params))
    return out


class _NullTerm:
    """price_leg falls back to the smile only when a leg's IV is unusable."""
    vix = 18.0
    vix9d = None
    vix3m = None
    vix6m = None

    def points(self):
        return [(30.0, 0.18)]


_NULL_TERM = _NullTerm()


# ---------------------------------------------------------------------------
# Ranking, recommendation, rows
# ---------------------------------------------------------------------------

def rank(cands: list[Candidate]) -> list[Candidate]:
    return sorted(cands, key=lambda c: (c.all_filters_ok, c.score), reverse=True)


def recommend_candidates(cands: list[Candidate], strategy: str,
                         ctx: Context | None = None) -> dict[str, Any]:
    why = [
        f"Why this can be favourable ({HEURISTIC_TAG}): {WHY_FAVOURABLE[strategy]}",
    ]
    if not cands:
        return {
            "headline": f"No {STRATEGY_LABELS[strategy]} candidate could be built.",
            "pick": None, "fit": False, "reasons": why, "why": why,
            "ranked": [], "passed_over": None,
        }
    ranked = rank(cands)
    pick = ranked[0]
    fit = "FAVORED" in pick.regime_tag
    conds = [
        f"{'✓' if ok else '✗'} {nm}: {txt}" for nm, ok, txt in pick.conditions
    ]
    filt = [
        f"{'✓' if v['ok'] else '✗'} {k}: {v['rule']} (now {v['value']:+,.1f})"
        for k, v in pick.filters.items()
    ]
    why = why + ["Conditions — " + " · ".join(conds), "Filters — " + " · ".join(filt)]
    if pick.is_calendar:
        why.append(
            "Max loss for a calendar is a front-expiry model bound: the debit, plus the "
            "strike gap when the long leg is further out of the money, plus the carry "
            "discount on a deep in-the-money European back leg (worst case over "
            "0.3×–1.7× spot, entry IVs). An IV collapse can lose more before expiry. "
            "Max profit is an estimate: it assumes the back month keeps today's IV. "
            "The vega filter uses time-weighted vega: if both months moved together a "
            "calendar would be long volatility, but the front month moves more, and on "
            "that basis it is close to neutral. Its real exposure is the gap between "
            "the two months (see front-month vega)."
        )
        if pick.fwd_vol == pick.fwd_vol:
            why.append(
                f"Price, for information: the vol implied between the two expiries at the "
                f"{int(pick.short_leg.strike)} strike is {pick.fwd_vol:.1f}, against {pick.front_iv:.1f} "
                f"in the front month ({pick.fwd_premium:+.1f}). Not scored: nothing here shows a "
                f"cheaper forward vol does better."
            )
    else:
        why.append(
            f"Max loss is the expiry floor below the lower wing: skip "
            f"{int(pick.skip)} + debit {pick.total_debit:.2f} pts. Max profit is at the "
            f"short strike."
        )
    pick.reasons = why
    passed = None
    if not pick.all_filters_ok:
        passed = "No candidate passes every filter; the pick is the best-scoring row."
    headline = f"{pick.kind_label} {pick.short_name} (score {pick.score:.0f})"
    return {
        "headline": headline, "pick": pick, "fit": fit, "reasons": why, "why": why,
        "ranked": ranked, "passed_over": passed,
    }


def candidate_to_row(c: Candidate) -> dict:
    g = c.net_greeks_dollars()
    return {
        "ID": c.id,
        "Strategy": STRATEGY_LABELS[c.strategy],
        "Structure": c.name,
        "DTE_Pair": f"{c.front_dte}" if c.is_same_expiry else f"{c.front_dte}/{c.back_dte}",
        "Front_Exp": c.front_exp,
        "Back_Exp": c.back_exp,
        "Kinds": f"{c.front_kind}/{c.back_kind}",
        "Legs": c.notation,
        "Skip": int(round(c.width if c.is_calendar else c.skip)),
        "Width": int(round(c.width)),
        "Fly_Debit_%": round(c.debit_pct_width, 1),
        "Total_Debit_Pts": round(c.total_debit, 2),
        "Net_Delta_$": round(g["delta_usd"], 1),
        "Net_Theta_$": round(g["theta_usd"], 2),
        "Net_Vega_$": round(g["vega_usd"], 1),
        "Wtd_Vega_$": round(g["wtd_vega_usd"], 1),
        "Front_Vega_$": round(g["front_vega_usd"], 1),
        "Max_Loss_$": round(c.max_loss_pts * 100.0, 0),
        "Max_Profit_$": round(c.max_profit_pts * 100.0, 0),
        "Max_Profit_Is_Est": bool(c.max_profit_is_estimate),
        "IV_Edge": round(c.iv_edge, 2),
        "Fwd_Vol": None if c.fwd_vol != c.fwd_vol else round(c.fwd_vol, 2),
        "Skew": round(c.skew, 2),
        "Body_Rich": round(c.body_rich, 2),
        "Filters_OK": f"{c.n_filters_ok}/{len(c.filters)}",
        "Score": c.score,
        "Regime_Fit": c.regime_tag,
        "Account": c.account_mode,
    }


def ranked_table(cands: list[Candidate], pick: Candidate | None) -> pd.DataFrame:
    if not cands:
        return pd.DataFrame()
    ordered = rank(cands)
    if pick is not None:
        ordered = [pick] + [c for c in ordered if c.id != pick.id]
    return pd.DataFrame([candidate_to_row(c) for c in ordered])


# ---------------------------------------------------------------------------
# Risk grid for any candidate
# ---------------------------------------------------------------------------

def candidate_pnl_grid(c: Candidate, spot: float, term, r: float, q: float,
                       settings: dict, pct_range: float = 0.12, n: int = 161,
                       iv_shock: float = 0.0, extra_days: list[int] | None = None,
                       include_costs: bool = True) -> pd.DataFrame:
    """P&L at T+0, T+N and at the FRONT expiry.

    At front expiry, front legs go to intrinsic and a calendar's back leg is
    marked with its remaining time (back DTE − front DTE) and its own IV.
    """
    from .structures import mark_structure
    strikes = [lg.strike for lg in c.legs] or [spot]
    lo = min(spot * (1 - pct_range), min(strikes) * 0.98)
    hi = max(spot * (1 + pct_range), max(strikes) * 1.02)
    spots = np.linspace(lo, hi, n)
    days = extra_days or [30]
    rows = []
    for S in spots:
        row = {
            "spot": S,
            "pnl_t0": mark_structure(c, S, term, r, q, settings, days_ahead=0,
                                     iv_shock=iv_shock, include_costs=include_costs),
            "pnl_front_expiry": mark_structure(c, S, term, r, q, settings,
                                               at_front_expiry=True, iv_shock=iv_shock,
                                               include_costs=include_costs),
        }
        for d in days:
            if d < c.front_dte:
                row[f"pnl_t{d}"] = mark_structure(c, S, term, r, q, settings, days_ahead=d,
                                                  iv_shock=iv_shock, include_costs=include_costs)
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# One entry point used by DEMO and LIVE
# ---------------------------------------------------------------------------

def build_candidates(strategy: str, expiries: list[Expiry], chains: dict,
                     ctx: Context, settings: dict, account_mode: str = "MGN",
                     overrides: dict | None = None) -> list[Candidate]:
    if not is_allowed(strategy, account_mode):
        return []
    params = strategy_params(strategy, settings, overrides)
    if strategy == PUT_BWB:
        return build_put_bwbs(expiries, chains, ctx, settings, params, account_mode)
    if strategy == PUT_CAL:
        return build_calendars("P", expiries, chains, ctx, settings, params, account_mode)
    if strategy == CALL_CAL:
        return build_calendars("C", expiries, chains, ctx, settings, params, account_mode)
    raise ValueError(f"unknown strategy {strategy}")


def needed_expiries(strategy: str, expiries: list[Expiry], settings: dict,
                    overrides: dict | None = None) -> list[Expiry]:
    params = strategy_params(strategy, settings, overrides)
    if strategy == PUT_BWB:
        return [e for e in expiries if params["dte_min"] <= e.dte <= params["dte_max"]
                and (e.kind == "monthly" or params.get("include_weeklies"))]
    lo, hi = params["front_dte_min"], params["front_dte_max"]
    gaps = max(int(g) for g in params["back_gaps"])
    fronts = [e for e in expiries if lo <= e.dte <= hi
              and (e.kind == "monthly" or params.get("include_weeklies"))]
    if not fronts:
        return []
    monthlies = [e for e in expiries if e.kind == "monthly"]
    last_front = max(f.dte for f in fronts)
    later = [m for m in monthlies if m.dte > last_front][:gaps]
    keep = {e.exp: e for e in fronts + later}
    for f in fronts:
        for m in [m for m in monthlies if m.dte > f.dte][:gaps]:
            keep[m.exp] = m
    return sorted(keep.values(), key=lambda e: e.dte)


def refresh_metrics(c: Candidate, ctx: Context, settings: dict, params: dict) -> Candidate:
    """Recompute debit, greeks, max loss/profit and filters after a quote clean-up."""
    c.recompute_from_legs()
    if c.strategy == PUT_BWB:
        c.max_loss_pts = _bwb_max_loss_pts(c.legs, c.total_debit)
        c.body_rich = body_rich_volpts(c.legs)
        # Quote clean-up re-solves leg IVs; rebuild the conditions so "shorts rich" tests the
        # same reading the card and table show (it was built from the raw chain row before).
        c.conditions = bwb_conditions(ctx, c.body_rich, params["conditions"])
        c.max_profit_pts = c.width - c.total_debit
        c.debit_pct_width = (c.total_debit / c.width * 100.0) if c.width else float("nan")
    else:
        s, ln = c.short_leg, c.long_legs[0]
        c.max_loss_pts = min(_cal_max_loss_pts(s, ln, c.total_debit),
                             _cal_max_loss_model(c, ctx, settings))
        rem = max(c.back_dte - c.front_dte, 0)
        peak = price_leg(ln, s.strike, rem, ctx.term or _NULL_TERM, ctx.r, ctx.q, settings)
        c.max_profit_pts = float(peak - c.total_debit)
        c.debit_pct_width = (c.total_debit / ln.mid * 100.0) if ln.mid > 0 else float("nan")
    return finalize(c, params)
