"""Defined-risk structure builder: (chart state, IV regime, ticker tier, account) + an option chain
-> 1-2 concrete candidate structures with prices, risk, friction and plain-English rules.

Prices are per share; dollar figures are per 1 structure (x100). "Mid" = bid/ask midpoint;
"natural" = buy at the ask, sell at the bid (a conservative fill). Payoffs are at expiry for
same-expiry structures; the call diagonal is estimated at the short call's expiry with
Black-Scholes at today's IV.

Research and education only, not personal financial advice. Look-only: proposals are text.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np

from trading_hub.core import quotes

from .options_data import AFTER_HOURS_NOTE, FDA_NOTE, earnings_cross
from .options_math import bs_greeks, bs_price

ASSUMED_IV = 0.30      # only ever used with the label "assumed 30% IV (no IV or HV)" (diagonal payoff estimate); never silent

LIQUID_TIERS = ("Index / Liquid ETF", "Mega-Cap Liquid")
NAMES = {
    "bull_call": "Bull Call Debit Spread",
    "diagonal": "Call Diagonal (PMCC)",
    "zebra": "ZEBRA (2:1 call back-ratio)",
    "bull_put": "Bull Put Credit Spread",
    "asym_ir": "Asymmetric Bullish Iron Reversal",
    "jade": "Defined-Risk Jade Lizard",
    "bear_ir": "Bearish Iron Reversal Hedge",
    "iron_condor": "Iron Condor (neutral, defined risk)",
    "itm_diag": "ITM Diagonal (income)",
    "big_lizard": "Defined-Risk Big Lizard",
}
DEBIT_KEYS = ("bull_call", "zebra", "diagonal")
SHORT_PREMIUM_KEYS = ("bull_put", "jade", "asym_ir", "iron_condor", "diagonal", "itm_diag", "big_lizard")


# from: pv scanner/options_structures.py:37
def cfg(settings: dict) -> dict:
    return settings.get("options", {}) or {}


# from: pv scanner/options_structures.py:41
def tv_url(ticker: str) -> str:
    t = ticker.upper().replace("-", ".")
    t = {"SPX": "SP:SPX", "RUT": "TVC:RUT"}.get(t, t)
    return f"https://www.tradingview.com/chart/?symbol={t}"


# from: pv scanner/options_structures.py:48
@dataclass
class Leg:
    qty: int
    right: str
    strike: float
    expiry: str
    dte: int
    bid: float
    ask: float
    mid: float
    iv: float | None
    delta: float | None
    theta: float | None
    vega: float | None
    stale: bool

    def label(self) -> str:
        return f"{'+' if self.qty > 0 else ''}{self.qty} {self.expiry} {self.strike:g}{self.right}"


# from: pv scanner/options_structures.py:68
@dataclass
class Structure:
    key: str
    name: str
    ticker: str
    legs: list[Leg]
    spot: float
    expiry: str = ""
    dte: str = ""
    net_mid: float = 0.0            # + debit / - credit, per share
    net_nat: float | None = 0.0     # None when a leg has no two-sided quote
    nat: dict = field(default_factory=dict)          # the same card at the bid/ask, dollars per structure (quotes.at_fill)
    width: float | None = None      # reference wing for friction %
    friction: float = 0.0           # sum of |qty| x (ask - bid), per share
    friction_pct_width: float | None = None
    friction_pct_debit: float | None = None
    max_profit: float | None = None   # per share; None = unlimited above
    max_loss: float = 0.0
    rr: float | None = None
    breakevens: list[float] = field(default_factory=list)
    flat_zone: tuple | None = None
    liquidity: str = "PASS"         # PASS | CHECK | FAIL
    liquidity_note: str = ""
    earnings: str | None = None
    smsf: str = "Allowed"           # Allowed | Blocked | Check
    smsf_note: str = ""
    notes: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    greeks: dict = field(default_factory=dict)          # net delta/theta/vega x100; a value is None unless EVERY leg has it
    greeks_note: str = ""                                # why a net Greek is None (which legs have no value)
    estimated: bool = False
    zero_upside_risk: bool | None = None
    tv: str = ""
    ok: bool = True
    reason: str = ""
    entry_cost: float | None = 0.0         # v2.3: |natural - mid| per share = the cost of crossing to the natural price
    entry_cost_pct: float | None = None
    checks: list[str] = field(default_factory=list)     # reasons for CHECK beyond liquidity (earnings unknown, stale legs)
    earnings_short: bool = False                         # v2.4: a premium-selling short leg is open through earnings
    earnings_span: bool = False                          # v2.4.1: a debit structure spans earnings (note only)
    exdiv_risk: bool = False                             # v2.4.4: a short ITM call is open through an ex-dividend date
    extra: dict = field(default_factory=dict)            # v2.4.4: structure-specific numbers (ITM diagonal health line)

    @property
    def kind(self) -> str:
        return "debit" if self.net_mid >= 0 else "credit"

    def summary(self) -> str:
        return " / ".join(l.label() for l in self.legs)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["kind"] = self.kind
        d["summary"] = self.summary()
        return d


# ---------------------------------------------------------------- chain helpers

# from: pv scanner/options_structures.py:124
def _rows(chain, exp, right):
    """Quotes usable for strike selection. v2.3 (review #9): stale rows (no two-sided quote; mid from last)
    are left out whenever the expiry has enough two-sided rows; after hours, when almost nothing is two-sided, they
    are used but every leg is marked stale, so the card can only be a CHECK."""
    rows = [r for r in chain["expiries"][exp]["calls" if right == "C" else "puts"] if r.get("mid") and r.get("delta") is not None]
    two = [r for r in rows if r.get("two_sided", not r.get("stale"))]
    return two if len(two) >= 4 else rows


# from: pv scanner/options_structures.py:133
def _px(row, qty, mode="natural"):
    """Conservative fill per share: natural = buy at the ask / sell at the bid; 'half' = mid -/+ half the friction."""
    if mode == "mid":
        return row["mid"]
    if not row.get("two_sided", not row.get("stale")) or not row.get("ask"):
        return row["mid"]
    half = (row["ask"] - row["bid"]) / 2
    adj = half if mode == "natural" else half / 2
    return row["mid"] + adj if qty > 0 else row["mid"] - adj


# from: pv scanner/options_structures.py:144
def _zr_mode(settings):
    return str(cfg(settings).get("zero_risk_price", "natural"))


# from: pv scanner/options_structures.py:148
def _exp_for(chain, bucket):
    for e, v in chain["expiries"].items():
        if v.get("bucket") == bucket:
            return e
    return None


# from: pv scanner/options_structures.py:155
def _leg(row, qty, right, exp, dte) -> Leg:
    return Leg(qty, right, row["strike"], exp, dte, row["bid"], row["ask"], row["mid"], row.get("iv"),
               row.get("delta"), row.get("theta"), row.get("vega"), bool(row.get("stale")))


# from: pv scanner/options_structures.py:160
def _by_delta(rows, target, lo=None, hi=None):
    pool = [r for r in rows if (lo is None or abs(r["delta"]) >= lo) and (hi is None or abs(r["delta"]) <= hi)]
    pool = pool or rows
    if not pool:
        return None
    return min(pool, key=lambda r: (abs(abs(r["delta"]) - target), r["stale"]))


# from: pv scanner/options_structures.py:168
def _payoff(legs, S):
    return sum(l.qty * (max(S - l.strike, 0) if l.right == "C" else max(l.strike - S, 0)) for l in legs)


CREDIT_KEYS = {"bull_put", "jade", "iron_condor", "asym_ir", "big_lizard"}     # sell premium by design
# v2.4.2 (re-review): the call diagonal's SHORT front-month call sells inflated pre-report IV, so it gets the earnings
# CHECK when that short leg expires on/after the report (a short leg expiring before earnings is fine). One rule for
# the earnings check and the "Earnings" regime.
# v2.4.4: the ITM diagonal (income) is a net debit but its short ITM call is what earns, so it is a premium seller here
EARNINGS_SHORT_KEYS = CREDIT_KEYS | {"diagonal", "itm_diag"}
DEBIT_KEYS = {"bull_call", "zebra"}                              # pay premium by design: note only
DEBIT_GATE_KEYS = DEBIT_KEYS | {"itm_diag"}                      # v2.4.4: friction vs the net debit applies too


# from: pv scanner/options_structures.py:182
def sells_premium(st: Structure) -> bool:
    """v2.4.1: True for credit / net-short-vega structures (the ones the earnings short-leg CHECK is for).
    Named credit structures and (v2.4.2) the call diagonal always; bull call and ZEBRA never; anything else (e.g. the bear iron reversal)
    when it is a net credit at mid or net short vega."""
    if st.key in EARNINGS_SHORT_KEYS:
        return True
    if st.key in DEBIT_KEYS:
        return False
    vega = (st.greeks or {}).get("vega")        # None (a leg without vega) is unknown, not "net long"
    return st.net_mid < 0 or (vega is not None and vega < 0)


# from: pv scanner/options_structures.py:193
def _finish(st: Structure, settings: dict, chain: dict, at_expiry: bool = True) -> Structure:
    c = cfg(settings)
    legs = st.legs
    st.net_mid = round(sum(l.qty * l.mid for l in legs), 4)
    nat = quotes.natural([asdict(l) for l in legs])   # 22 Dec 2026: a dead 0/0 quote used to read as a credit here
    st.net_nat = None if nat is None else round(nat, 4)
    st.friction = round(sum(abs(l.qty) * max(l.ask - l.bid, 0) for l in legs), 4)
    st.tv = tv_url(st.ticker)
    pick = {"delta": lambda l: l.delta, "theta": lambda l: l.theta, "vega": lambda l: l.vega}
    st.greeks, gaps = {}, []
    for k, f in pick.items():
        miss = [l.label() for l in legs if f(l) is None]
        if miss:        # one leg without the value makes the structure total unknowable: None, never a quiet partial sum
            st.greeks[k] = None
            gaps.append(f"net {k} unavailable: no {k} for {', '.join(miss)}")
        else:
            st.greeks[k] = round(sum(l.qty * f(l) for l in legs) * 100, 2)
    st.greeks_note = "; ".join(gaps)
    exps = sorted({l.expiry for l in legs})
    st.expiry = " / ".join(exps)
    st.dte = " / ".join(str(d) for d in sorted({l.dte for l in legs}))
    for e in exps:
        w = earnings_cross(chain, e)
        if w:
            st.earnings = w
    # v2.4 (re-review A): any short leg that expires on/after the report sells premium through it, whatever the
    # expiry bucket. Default: CHECK; options.earnings_short_leg: drop removes the card instead (see propose).
    # v2.4.1 (re-review note): only structures that SELL premium / are net short vega get the CHECK. Debit structures
    # (bull call, call diagonal, ZEBRA, a net-debit bear iron reversal) keep an informational "spans earnings" note.
    ed = chain.get("earnings")
    short_x = sorted({l.expiry for l in legs if l.qty < 0 and ed and ed <= l.expiry})
    if short_x:
        if sells_premium(st):
            st.checks.append(f"Short leg expiring {', '.join(short_x)} is open through earnings on {ed}: it sells premium "
                             "across the report.")
            st.earnings_short = True
        else:
            st.notes.append(f"Spans earnings on {ed} (short leg expiring {', '.join(short_x)}): a debit structure, "
                            "so information only; expect an IV move around the report.")
            st.earnings_span = True
    if at_expiry:
        ks = sorted({l.strike for l in legs})
        pts = [0.0] + ks + [ks[-1] * 3]
        vals = [_payoff(legs, s) - st.net_mid for s in pts]
        slope_up = sum(l.qty for l in legs if l.right == "C")
        st.max_profit = None if slope_up > 0 else round(max(vals), 4)
        st.max_loss = round(-min(vals), 4) if min(vals) < 0 else 0.0
        bes = []
        for (a, va), (b, vb) in zip(zip(pts, vals), zip(pts[1:], vals[1:])):
            if va == 0 and a > 0:
                bes.append(a)
            elif va * vb < 0:
                bes.append(a + (b - a) * (-va) / (vb - va))
        st.breakevens = sorted({round(x, 2) for x in bes})
        flats = [(a, b) for (a, va), (b, vb) in zip(zip(pts[1:-1], vals[1:-1]), zip(pts[2:-1], vals[2:-1]))
                 if abs(va - vb) < 1e-9 and b > a]
        if flats:
            a, b = max(flats, key=lambda x: x[1] - x[0])
            st.flat_zone = (a, b, round(vals[pts.index(a)], 4))
    if st.max_profit is not None and st.max_loss > 0:
        st.rr = round(st.max_profit / st.max_loss, 2)
    _nat(st)
    # liquidity gate
    lim_w = float(c.get("max_friction_pct_width", 15))
    lim_d = float(c.get("max_friction_pct_debit", 25))
    if st.width:
        st.friction_pct_width = round(st.friction / st.width * 100, 1)
    if st.net_mid > 0 and st.key in DEBIT_GATE_KEYS:
        st.friction_pct_debit = round(st.friction / st.net_mid * 100, 1)
    # v2.3 (answer 4): soft limit on the cost of entering at the natural price (natural - mid), hard limit on the
    # full round-trip friction (sum of all bid-ask spreads)
    st.entry_cost = None if st.net_nat is None else round(abs(st.net_nat - st.net_mid), 4)
    soft_w, soft_d = float(c.get("check_entry_pct_width", 5)), float(c.get("check_entry_pct_debit", 10))
    soft = []
    if st.width and st.entry_cost is not None:
        st.entry_cost_pct = round(st.entry_cost / st.width * 100, 1)
        if st.entry_cost_pct > soft_w:
            soft.append(f"entering at the natural price costs {st.entry_cost_pct:.1f}% of the {st.width:g} width (soft limit {soft_w:g}%)")
    if st.key in DEBIT_GATE_KEYS and st.net_mid > 0 and st.entry_cost is not None:
        pd_ = st.entry_cost / st.net_mid * 100
        if pd_ > soft_d:
            soft.append(f"natural-vs-mid cost {pd_:.0f}% of the debit (soft limit {soft_d:g}%)")
    bad = []
    if st.friction_pct_width is not None and st.friction_pct_width > lim_w:
        bad.append(f"round-trip bid-ask {st.friction_pct_width:.0f}% of the {st.width:g} width (hard limit {lim_w:.0f}%)")
    if st.key in DEBIT_GATE_KEYS and st.friction_pct_debit is not None and st.friction_pct_debit > lim_d:
        bad.append(f"round-trip bid-ask {st.friction_pct_debit:.0f}% of the net debit (hard limit {lim_d:.0f}%)")
    if st.key == "itm_diag":
        # v2.4.4: the short ITM call's extrinsic is the whole income, so its own bid-ask is judged against that extrinsic,
        # with the same soft / hard limits as a debit (natural - mid vs 10%, full spread vs 25%)
        # v2.4.5 (review Q3): this spread is paid every 2-3 weeks (10-12 times over one LEAPS), so 5% soft / 15% hard
        sh = next(l for l in legs if l.qty < 0)
        ext = max(sh.mid - max(st.spot - sh.strike, 0), 0)
        spr = max(sh.ask - sh.bid, 0)
        ic = c.get("itm_diag", {}) or {}
        s_soft, s_hard = float(ic.get("short_spread_soft_pct", 5)), float(ic.get("short_spread_hard_pct", 15))
        if ext <= 0:
            bad.append(f"short {sh.strike:g} call has no extrinsic value at mid")
        else:
            if spr / ext * 100 > s_hard:
                bad.append(f"short call bid-ask {spr:.2f} is {spr / ext * 100:.0f}% of its {ext:.2f} extrinsic (hard limit {s_hard:g}%)")
            elif spr / 2 / ext * 100 > s_soft:
                soft.append(f"short call natural-vs-mid {spr / 2:.2f} is {spr / 2 / ext * 100:.0f}% of its {ext:.2f} extrinsic "
                            f"(soft limit {s_soft:g}%; paid every cycle)")
    _exdiv_check(st, chain, settings)
    stale = [l for l in legs if l.stale]
    if stale:
        st.checks.append(f"{AFTER_HOURS_NOTE}: {len(stale)} leg(s) have no two-sided quote.")
    if chain.get("earnings_unknown"):
        st.checks.append("Earnings date unknown: confirm the next report date before trading (a short leg could sell "
                         "premium straight through it).")
    if bad:
        st.liquidity = "FAIL"
        st.liquidity_note = "Too wide to trade at a fair price: " + "; ".join(bad) + "."
    elif soft or st.checks:
        st.liquidity = "CHECK"
        st.liquidity_note = " ".join(([("Wide-ish: " + "; ".join(soft) + ".")] if soft else []) + st.checks)
    else:
        st.liquidity = "PASS"
        st.liquidity_note = (f"Natural-vs-mid cost ${st.entry_cost * 100:,.0f} per structure"
                             + (f" = {st.entry_cost_pct:.1f}% of the width" if st.entry_cost_pct is not None else "")
                             + f"; round-trip friction ${st.friction * 100:,.0f}"
                             + (f" = {st.friction_pct_width:.1f}% of the width" if st.friction_pct_width is not None else "")
                             + (f", {st.friction_pct_debit:.1f}% of the debit" if st.friction_pct_debit is not None else "") + ".")
    if chain.get("after_hours") and st.liquidity == "PASS":
        st.notes.append("Quotes are from after the close: re-check live in TWS before acting.")
    return st


def _nat(st: Structure) -> None:
    st.nat = quotes.at_fill([asdict(l) for l in st.legs], st.net_mid * 100, st.max_loss * 100,
                            None if st.max_profit is None else st.max_profit * 100)


# from: pv scanner/options_structures.py:311
def _exdiv_check(st: Structure, chain: dict, settings: dict | None = None) -> None:
    """v2.4.4: a short in-the-money call can be assigned early the day before an ex-dividend date when the dividend is
    worth more than the extrinsic value left in it. CHECK when that is possible before the leg expires, or the ex-date
    is unknown. v2.4.5 (review bug 3): the extrinsic left on the ex-date is the Black-Scholes value of the call with the
    days left after the ex-date at today's IV (minus intrinsic), not square-root-of-time scaling (which roughly doubled
    it for in-the-money calls near expiry). The ITM diagonal gets
    the CHECK whenever an ex-date falls before its short call expires."""
    div = chain.get("dividend")
    if not div:
        return
    for l in st.legs:
        if not (l.qty < 0 and l.right == "C" and l.strike < st.spot):
            continue
        ext = max(l.mid - (st.spot - l.strike), 0.0)
        if div.get("status") == "unknown":
            st.checks.append("Ex-dividend date unknown: a short in-the-money call can be assigned early the day before an "
                             "ex-date. Confirm the next ex-date before holding it.")
            st.exdiv_risk = True
            return
        exd = div.get("ex_div")
        raw = div.get("amount")
        amt = None if raw is None or raw != raw else float(raw)      # an unknown dividend amount is not a zero dividend
        if not exd or exd > l.expiry:
            continue
        if amt is None:
            st.checks.append(f"Ex-dividend {exd} falls before the short {l.strike:g} call expires ({l.expiry}) but the dividend amount "
                             "is unknown, so early-assignment risk cannot be priced. Confirm the amount before holding it.")
            st.exdiv_risk = True
            return
        try:
            left = max((pd_ts(l.expiry) - pd_ts(exd)).days, 0)
        except Exception:
            left = 0
        r = float(cfg(settings or {}).get("rate", 0.04))
        intr = max(st.spot - l.strike, 0.0)
        if left > 0 and not l.iv:
            st.checks.append(f"Ex-dividend {exd} falls before the short {l.strike:g} call expires ({l.expiry}) and the {amt:g} dividend "
                             "cannot be compared with the extrinsic left: this leg has no implied vol. Check early assignment by hand.")
            st.exdiv_risk = True
            return
        ext_at = max(bs_price(st.spot, l.strike, max(left, 0.5) / 365, r, l.iv, "C") - intr, 0.0) if left > 0 else 0.0
        est = " (estimated date)" if div.get("status") == "estimated" else ""
        if amt > ext_at:
            st.checks.append(f"Ex-dividend {exd}{est} before the short {l.strike:g} call expires ({l.expiry}): the {amt:g} dividend "
                             f"beats the ~{ext_at:.2f} extrinsic left by then, so early assignment is likely. Close or roll it before "
                             "the ex-date.")
            st.exdiv_risk = True
            return
        if st.key == "itm_diag":
            st.checks.append(f"Ex-dividend {exd}{est} falls before the short call expires ({l.expiry}); the {amt:g} dividend is under "
                             f"the ~{ext_at:.2f} extrinsic left by then, but watch it and close before the ex-date if extrinsic runs low.")
            st.exdiv_risk = True
            return


# from: pv scanner/options_structures.py:354
def pd_ts(x):
    import pandas as pd
    return pd.Timestamp(x)


# ---------------------------------------------------------------- builders

# from: pv scanner/options_structures.py:361
def _em(chain, exp, S, cs=None):
    """One expected move to this expiry: S x ATM IV x sqrt(T) (two-sided ATM quote, else HV20). None when neither
    is available (no assumed 30% IV)."""
    dte = chain["expiries"][exp]["dte"]
    rows = [r for r in _rows(chain, exp, "C") + _rows(chain, exp, "P") if r.get("iv")]
    iv = None
    if rows:
        atm = min(rows, key=lambda r: abs(r["strike"] - S))
        iv = atm["iv"]
    if not iv and cs is not None and cs.hv20:
        iv = cs.hv20 / 100
    if not iv:
        return None
    return S * iv * np.sqrt(max(dte, 1) / 365)


# from: pv scanner/options_structures.py:374
def bull_call(chain, cs, settings, account):
    """v2.3 (review #8): pick the short strike first (25-30 delta, else about one expected move above spot), cap the
    width at ~1.25 expected moves, then require a debit of 25-42% of the width."""
    exp = _exp_for(chain, "mid")
    if not exp:
        return None, "no 55-95 DTE expiry"
    c = cfg(settings)
    dte = chain["expiries"][exp]["dte"]
    calls = _rows(chain, exp, "C")
    S = chain["spot"]
    jumped = cs.state == "Jumped / Extended Today"
    em = _em(chain, exp, S, cs)
    if em is None:
        return None, "no implied vol or HV20 to size the expected move (not priceable)"
    dlo, dhi = c.get("bull_call_short_delta", [0.25, 0.30])
    shorts = [r for r in calls if dlo <= r["delta"] <= dhi and r["strike"] > S]
    if shorts:
        Sh = min(shorts, key=lambda r: (abs(r["delta"] - (dlo + dhi) / 2), r.get("stale", False)))
        why_short = f"{Sh['delta']:.2f} delta"
    else:
        up = [r for r in calls if r["strike"] > S]
        if not up:
            return None, "no call above spot"
        Sh = min(up, key=lambda r: abs(r["strike"] - (S + em)))
        why_short = f"about one expected move (±{em:.2f}) above spot"
    max_w = float(c.get("bull_call_max_width_em", 1.25)) * em
    lo_d, hi_d = (0.33, 0.50) if jumped else (0.40, 0.60)
    longs = [r for r in calls if lo_d <= r["delta"] <= hi_d and r["strike"] < Sh["strike"]]
    best = None
    for L in longs:
        w = Sh["strike"] - L["strike"]
        if w <= 0 or w > max_w:
            continue
        ratio = (L["mid"] - Sh["mid"]) / w
        fr = (L["ask"] - L["bid"] + Sh["ask"] - Sh["bid"]) / w
        if 0.25 <= ratio <= 0.42:
            sc = abs(ratio - 0.33) + fr
            if best is None or sc < best[0]:
                best = (sc, L)
    if best is None:
        return None, (f"short call {Sh['strike']:g} ({why_short}) has no {lo_d:.2f}-{hi_d:.2f} delta long call within "
                      f"{max_w:.1f} points (1.25 expected moves) that makes the debit 25-42% of the width")
    L = best[1]
    st = Structure("bull_call", NAMES["bull_call"], chain["ticker"], [_leg(L, 1, "C", exp, dte), _leg(Sh, -1, "C", exp, dte)], S,
                   width=Sh["strike"] - L["strike"])
    st = _finish(st, settings, chain)
    st.notes.append(f"Short call {Sh['strike']:g} picked first ({why_short}; one expected move ≈ {em:.2f}). "
                    f"Debit is {st.net_mid / st.width * 100:.0f}% of the {st.width:g} width (target 25-42%, about 2:1 or better).")
    if jumped:
        st.notes.append("Extended today: start HALF size and add the other half on a 1-3 day pullback or when it turns back up.")
    st.rules = [f"Wrong if: a daily close below support {cs.support:.2f}." if cs.support else "Set an invalidation level from the chart.",
                "Take profits at 50-75% of the max; do not hold the last 21 days hoping for the full width.",
                "Max loss is the debit paid: size it so a full loss is a normal, survivable loss."]
    return st, ""


# from: pv scanner/options_structures.py:428
def diagonal(chain, cs, settings, account):
    far, near = _exp_for(chain, "far"), _exp_for(chain, "near")
    if not far or not near:
        return None, "needs a 24-45 DTE and a 110-150 DTE expiry"
    dfar, dnear = chain["expiries"][far]["dte"], chain["expiries"][near]["dte"]
    L = _by_delta(_rows(chain, far, "C"), 0.70, 0.62, 0.78)
    if L is None:
        return None, "no ~70 delta long call"
    shorts = sorted([r for r in _rows(chain, near, "C") if 0.18 <= r["delta"] <= 0.40 and r["strike"] > L["strike"]],
                    key=lambda r: abs(r["delta"] - 0.30))
    S = chain["spot"]
    mode = _zr_mode(settings)
    for Sh in shorts:
        debit = _px(L, 1, mode) - _px(Sh, -1, mode)        # v2.3 (review #2): tested at the natural price, not mid
        width = Sh["strike"] - L["strike"]
        if width > debit:
            st = Structure("diagonal", NAMES["diagonal"], chain["ticker"],
                           [_leg(L, 1, "C", far, dfar), _leg(Sh, -1, "C", near, dnear)], S, width=width)
            st = _finish(st, settings, chain, at_expiry=False)
            _diag_payoff(st, settings)
            st.zero_upside_risk = True
            st.notes.append(f"Zero upside risk at the {'natural' if mode == 'natural' else 'conservative'} price: strike width "
                            f"{width:g} > net debit {debit:.2f} (mid {st.net_mid:.2f}), so a straight rally through "
                            f"{Sh['strike']:g} still locks in at least {width - debit:+.2f}/share.")
            st.notes.append(f"The short call pays {Sh['mid'] / L['mid'] * 100:.0f}% of the long call's cost in its first cycle.")
            st.rules = ["Roll the short call at ~80% of its profit or 7-10 DTE, for a credit.",
                        "Never roll the short strike below your adjusted breakeven (debit minus credits collected).",
                        "Exit if the long call gets inside ~50 DTE without progress, or the position loses 35-40% of the debit.",
                        f"Wrong if: a daily close below support {cs.support:.2f}." if cs.support else "Set a chart invalidation level."]
            return st, ""
    return None, "no short call keeps the strike width above the natural-price debit (would have upside risk)"


# from: pv scanner/options_structures.py:461
def _diag_payoff(st: Structure, settings):
    r = float(cfg(settings).get("rate", 0.04))
    front = min(l.dte for l in st.legs)
    unpriced = [l.label() for l in st.legs if l.dte != front and not l.iv]
    if unpriced:        # the later leg is valued with Black-Scholes; no IV on it means an assumed one, and the card says so
        st.notes.append(f"Payoff estimate uses assumed 30% IV (no IV or HV) for {', '.join(unpriced)}.")
    grid = np.linspace(st.spot * 0.4, st.spot * 2.0, 600)
    vals = []
    for S in grid:
        v = 0.0
        for l in st.legs:
            if l.dte == front:
                v += l.qty * (max(S - l.strike, 0) if l.right == "C" else max(l.strike - S, 0))
            else:
                v += l.qty * bs_price(S, l.strike, (l.dte - front) / 365, r, l.iv or ASSUMED_IV, l.right)
        vals.append(v - st.net_mid)
    vals = np.array(vals)
    st.max_profit = round(float(vals.max()), 4)
    st.max_loss = round(max(st.net_mid, float(-vals.min())), 4)
    st.rr = round(st.max_profit / st.max_loss, 2) if st.max_loss > 0 else None
    sgn = np.sign(vals)
    st.breakevens = [round(float(grid[i]), 2) for i in range(1, len(grid)) if sgn[i] != sgn[i - 1]]
    st.estimated = True
    _nat(st)
    st.notes.append("Profit/loss is estimated at the short call's expiry with Black-Scholes at today's IV.")


# from: pv scanner/options_structures.py:484
def zebra(chain, cs, settings, account):
    if cs.tier not in LIQUID_TIERS:
        return None, "ZEBRA is for liquid ETFs and mega-caps (two ITM calls are costly to cross on thinner chains)"
    exp = _exp_for(chain, "mid")
    if not exp:
        return None, "no 55-95 DTE expiry"
    dte = chain["expiries"][exp]["dte"]
    calls = _rows(chain, exp, "C")
    L = _by_delta(calls, 0.70, 0.62, 0.80)
    Sh = _by_delta([r for r in calls if L and r["strike"] > L["strike"]], 0.50, 0.42, 0.60)
    if L is None or Sh is None:
        return None, "no ~70 / ~50 delta calls"
    S = chain["spot"]
    st = Structure("zebra", NAMES["zebra"], chain["ticker"], [_leg(L, 2, "C", exp, dte), _leg(Sh, -1, "C", exp, dte)], S)
    st = _finish(st, settings, chain)
    intrinsic = 2 * max(S - L["strike"], 0) - max(S - Sh["strike"], 0)
    extr = st.net_mid - intrinsic
    st.notes.append(f"Net extrinsic {extr:+.2f}/share ({extr / S * 100:+.2f}% of spot): close to zero means little time decay "
                    "while it waits; it behaves like ~100 shares above the short strike.")
    st.rules = ["Upside is open-ended like stock; max loss is the debit if it closes below the lower strike.",
                "Exit or roll down if a daily close breaks the setup's support, or with ~21 DTE left.",
                "If the stock falls to the long strike with more than 21 DTE left and you still want the position, close it and "
                "re-open at ~70/50 delta so the long calls stay in the money (judgement).",
                f"Wrong if: a daily close below {cs.support:.2f}." if cs.support else "Set a chart invalidation level."]
    return st, ""


# from: pv scanner/options_structures.py:509
def bull_put(chain, cs, settings, account):
    exp = _exp_for(chain, "near")
    if not exp:
        return None, "no 24-45 DTE expiry"
    dte = chain["expiries"][exp]["dte"]
    puts = _rows(chain, exp, "P")
    S = chain["spot"]
    sup = cs.support if cs.support and cs.support < S else S * 0.96
    cands = [r for r in puts if r["strike"] <= sup and 0.10 <= abs(r["delta"]) <= 0.35]
    if not cands:
        return None, f"no put at or below support {sup:.2f} with 10-35 delta"
    Sp = max(cands, key=lambda r: r["strike"])
    best = None
    for Lp in puts:
        w = Sp["strike"] - Lp["strike"]
        if w <= 0 or w > 0.08 * S:
            continue
        cr = Sp["mid"] - Lp["mid"]
        if cr <= 0:
            continue
        sc = abs(cr / w - 0.30)
        if best is None or sc < best[0]:
            best = (sc, Lp)
    if best is None:
        return None, "no protective long put within 8% below the short put"
    Lp = best[1]
    min_cr = float(cfg(settings).get("bull_put_min_credit_pct", 20)) / 100      # v2.3 (answer 7): was 10%
    if (Sp["mid"] - Lp["mid"]) < min_cr * (Sp["strike"] - Lp["strike"]):
        return None, (f"credit {Sp['mid'] - Lp['mid']:.2f} is under {min_cr * 100:.0f}% of the {Sp['strike'] - Lp['strike']:g} "
                      "width: not worth the risk (low IV, or a pinned/takeover stock)")
    st = Structure("bull_put", NAMES["bull_put"], chain["ticker"], [_leg(Sp, -1, "P", exp, dte), _leg(Lp, 1, "P", exp, dte)], S,
                   width=Sp["strike"] - Lp["strike"])
    st = _finish(st, settings, chain)
    st.notes.append(f"Short put {Sp['strike']:g} sits at/below support {sup:.2f}: wins if the stock rises, chops or dips a little.")
    if -st.net_mid / st.width < 0.25:
        st.notes.append(f"Thin credit: {-st.net_mid / st.width * 100:.0f}% of the width (risking {st.max_loss / max(-st.net_mid, 1e-9):.1f}x "
                        "the credit). Better after a pullback or when IV is richer.")
    if cs.tier == "Range-Bound Cyclical":
        st.notes.append("This is the defined-risk version of selling naked/cash-secured puts on a range-bound name: "
                        "the long put stops one bad gap from wiping out a year of credits.")
    st.rules = ["Take profits at 50% of the credit; close or roll out if a daily close breaks the short strike.",
                "Max loss = width minus credit; capped upside (a base-hit structure, not a runner)."]
    return st, ""


# from: pv scanner/options_structures.py:554
def asym_ir(chain, cs, settings, account):
    if cs.tier not in LIQUID_TIERS:
        return None, ("a 4-leg structure on a thinner chain loses too much to bid-ask friction "
                      "(only liquid ETFs and mega-caps)")
    exp = _exp_for(chain, "mid")
    if not exp:
        return None, "no 55-95 DTE expiry"
    dte = chain["expiries"][exp]["dte"]
    puts, calls = _rows(chain, exp, "P"), _rows(chain, exp, "C")
    S = chain["spot"]
    sup = cs.support if cs.support and cs.support < S else S * 0.96
    sp_c = [r for r in puts if r["strike"] <= sup and abs(r["delta"]) <= 0.35]
    if not sp_c:
        return None, "no short put below support"
    best = None
    for Sp in sorted(sp_c, key=lambda r: -r["strike"])[:4]:
        for Lp in [r for r in puts if 0.012 * S <= Sp["strike"] - r["strike"] <= 0.035 * S]:
            wp = Sp["strike"] - Lp["strike"]
            credit = Sp["mid"] - Lp["mid"]
            for Lc in [r for r in calls if r["strike"] >= S * 0.995 and 0.25 <= r["delta"] <= 0.52]:
                for Sc in [r for r in calls if 2 * wp <= r["strike"] - Lc["strike"] <= 3.5 * wp]:
                    wc = Sc["strike"] - Lc["strike"]
                    net = (Lc["mid"] - Sc["mid"]) - credit
                    loss, prof = wp + net, wc - net
                    if loss <= 0:
                        continue
                    funded = net <= 0.35 * wp
                    key = (funded, prof / loss if funded else -net)
                    if best is None or key > best[0]:
                        best = (key, Sp, Lp, Lc, Sc)
    if best is None:
        return None, "no put wing / call spread combination fits (2-3.5x wider call spread above spot)"
    _, Sp, Lp, Lc, Sc = best
    wp = Sp["strike"] - Lp["strike"]
    st = Structure("asym_ir", NAMES["asym_ir"], chain["ticker"],
                   [_leg(Lc, 1, "C", exp, dte), _leg(Sc, -1, "C", exp, dte), _leg(Sp, -1, "P", exp, dte), _leg(Lp, 1, "P", exp, dte)],
                   S, width=wp)
    st = _finish(st, settings, chain)
    if st.liquidity == "FAIL":
        return None, f"4-leg {st.liquidity_note[0].lower()}{st.liquidity_note[1:]}"
    st.notes.append(f"Narrow {wp:g}-wide put credit spread pays for most of a {Sc['strike'] - Lc['strike']:g}-wide call debit spread: "
                    "a pullback into the flat zone costs little, a breakout pays more than the downside risks.")
    st.rules = ["Close the whole thing on a daily close below the short put; take profits at 50-75% of the call spread's max.",
                "A $0 iron reversal is NOT free: the risk sits in the put wing."]
    return st, ""


JADE_CALL_SHARE = 1 / 3   # call spread credit / its width (tastylive 70-30 rule)


JADE_DTE = (39, 60)


# from: pv scanner/options_structures.py:601
def jade(chain, cs, settings, account):
    if cs.tier not in LIQUID_TIERS:
        return None, "Jade Lizard is for liquid names only (4 legs)"
    # 12 Dec 2026 (new-strategies Step 2): 39-60 DTE (the playbook's window, tested on the SPX proxy at 45) when the
    # chain holds such an expiry, nearest 45; else the usual 24-45 DTE near expiry
    win = [(e, v["dte"]) for e, v in chain["expiries"].items() if JADE_DTE[0] <= v["dte"] <= JADE_DTE[1]]
    exp = min(win, key=lambda x: (abs(x[1] - 45), x[0]))[0] if win else _exp_for(chain, "near")
    if not exp:
        return None, f"no {JADE_DTE[0]}-{JADE_DTE[1]} DTE or 24-45 DTE expiry"
    dte = chain["expiries"][exp]["dte"]
    puts, calls = _rows(chain, exp, "P"), _rows(chain, exp, "C")
    S = chain["spot"]
    sup = cs.support if cs.support and cs.support < S else S * 0.96
    sp_c = [r for r in puts if r["strike"] <= sup and abs(r["delta"]) <= 0.35]
    Sp = max(sp_c, key=lambda r: r["strike"]) if sp_c else _by_delta(puts, 0.25)
    if Sp is None:
        return None, "no short put (no put quote with a mid and a delta)"
    lp_c = [r for r in puts if r["strike"] < Sp["strike"]]
    if not lp_c:
        return None, "no long put"
    Lp = min(lp_c, key=lambda r: abs((Sp["strike"] - r["strike"]) - S * 0.03))
    Sc = _by_delta([r for r in calls if r["strike"] > S], 0.22, 0.15, 0.32)
    if Sc is None:
        return None, "no OTM short call"
    pick = None
    mode = _zr_mode(settings)
    best = None
    for Lc in sorted([r for r in calls if r["strike"] > Sc["strike"]], key=lambda r: r["strike"]):
        # v2.3 (review #2): the credit that must cover the call wing is the natural-price credit
        wc = Lc["strike"] - Sc["strike"]
        cs_cr = _px(Sc, -1, mode) - _px(Lc, 1, mode)
        credit = (_px(Sp, -1, mode) - _px(Lp, 1, mode)) + cs_cr
        if credit >= wc:
            # 5 Dec 2026 (tastylive 70-30 rule, heuristic): the call spread pays about a third of its width, so the
            # total credit beats the width with room to spare. Was: the widest wing still covered (credit ≈ width,
            # almost no gain left on a rally).
            sc = abs(cs_cr / wc - JADE_CALL_SHARE)
            if best is None or sc < best[0]:
                best = (sc, Lc)
    if best is not None:
        pick = (best[1], True)
    if pick is None:
        up = [r for r in calls if r["strike"] > Sc["strike"]]
        if not up:
            return None, "no long call above the short call"
        pick = (min(up, key=lambda r: r["strike"]), False)
    Lc, zero_up = pick
    st = Structure("jade", NAMES["jade"], chain["ticker"],
                   [_leg(Sp, -1, "P", exp, dte), _leg(Lp, 1, "P", exp, dte), _leg(Sc, -1, "C", exp, dte), _leg(Lc, 1, "C", exp, dte)],
                   S, width=Sp["strike"] - Lp["strike"])
    st = _finish(st, settings, chain)
    st.zero_upside_risk = zero_up
    wc = Lc["strike"] - Sc["strike"]
    cr_nat = -(st.net_mid if st.net_nat is None else st.net_nat)   # a dead quote already makes the card a CHECK
    st.notes.append(f"Zero upside risk: natural-price credit {cr_nat:.2f} (mid {-st.net_mid:.2f}) ≥ call spread width {wc:g}."
                    if zero_up else
                    f"UPSIDE RISK: natural-price credit {cr_nat:.2f} (mid {-st.net_mid:.2f}) < call spread width {wc:g}, so a "
                    f"rally above {Lc['strike']:g} loses up to {wc - cr_nat:.2f}/share at a normal fill.")
    if zero_up:
        # same pricing (zero_risk_price mode) as the pick above, so the shares match what was chosen
        cs_m = _px(Sc, -1, mode) - _px(Lc, 1, mode)
        tot_m = (_px(Sp, -1, mode) - _px(Lp, 1, mode)) + cs_m
        st.notes.append(f"70-30 shape: the call spread pays {cs_m / wc * 100:.0f}% of its {wc:g} width (aim ~33%) and "
                        f"{cs_m / tot_m * 100:.0f}% of the credit (aim ~30%); a rally above {Lc['strike']:g} keeps "
                        f"{tot_m - wc:+.2f}/share (heuristic).")
    if cs.state in ("Jumped / Extended Today", "Fresh Breakout"):
        st.notes.append("At the top of its range: a jade lizard works best after a pullback, not after a run. "
                        "Consider waiting for a dip (heuristic).")
    st.rules = ["Best in Rich IV, after a pullback. Take 50% of the credit; close before the price breaks through the "
                "call spread (usually a 20-30% winner then).",
                "If the short put is tested, roll the call spread down for more credit; under 21 DTE roll the put out in time.",
                "The downside risk is the put wing minus the total credit.",
                _credit_stop(st),
                f"Built at {JADE_DTE[0]}-{JADE_DTE[1]} DTE (aim 45) when the chain has it, else 24-45 DTE. Shown only while the "
                "Index regime gates pass (VIX/VIX3M under 0.90, VIX9D/VIX under 0.96): the SPX 45 DTE proxy earned its edge "
                "there. Heuristic for stocks (no stock option history)."]
    return st, ""


def _credit_stop(st: Structure) -> str:
    """6 Dec 2026 (Ross Young, judgement, untested): close a lizard when it has lost 3x the credit taken in. With the hub's
    put wing the loss is capped anyway, so say which comes first."""
    cr = -st.net_mid
    if cr <= 0:
        return "Stop: close at a loss of 3x the credit received (Ross Young; judgement, untested)."
    stop = 3 * cr
    tail = (f" The put wing caps the loss at {st.max_loss:.2f}/share, under 3x the credit, so the wing is the stop here."
            if st.max_loss and st.max_loss <= stop else f" That is {stop:.2f}/share, before the put wing's {st.max_loss:.2f} cap.")
    return f"Stop: close at a loss of 3x the credit received ({cr:.2f} credit at mid; Ross Young; judgement, untested).{tail}"


BIG_LIZARD_VERDICT = ("Not recommended (Claude's review, 6 Dec 2026). It sells the at-the-money put, so it takes far more "
                      "downside than the jade lizard for the bigger credit, with no room to roll the call spread down. No stock "
                      "option history to test it; the closest tested trade (short SPX jade) was break-even after costs, and "
                      "stock premium-selling ranked low on return on capital. Built defined-risk (a put wing); for the SMSF, confirm IBKR accepts the 4-leg combo in its order preview.")
BIG_LIZARD_FLOOR = 0.10   # keep at least this share of the credit as the guaranteed gain above the call wing


def big_lizard(chain, cs, settings, account):
    """6 Dec 2026 (Ross Young / Theta Profits, Bhavik asked for it): short at-the-money straddle + a long OTM call so the
    total credit beats the call wing (no upside risk). The hub adds a put wing about one expected move below (defined
    risk, as with its jade lizard). Shown as an extra card in Rich IV with BIG_LIZARD_VERDICT. Heuristic, untested."""
    if cs.tier not in LIQUID_TIERS:
        return None, "Big Lizard is for liquid names only (4 legs)"
    cands = [(e, v["dte"]) for e, v in chain["expiries"].items() if 24 <= v["dte"] <= 95]
    if not cands:
        return None, "no 24-95 DTE expiry"
    exp, dte = min(cands, key=lambda x: abs(x[1] - 50))          # aim 45-60 DTE (the video's window)
    puts, calls = _rows(chain, exp, "P"), _rows(chain, exp, "C")
    S = chain["spot"]
    both = sorted({r["strike"] for r in puts} & {r["strike"] for r in calls}, key=lambda k: abs(k - S))
    if not both:
        return None, "no at-the-money strike quoted for both a put and a call"
    K = both[0]
    Sp = next(r for r in puts if r["strike"] == K)
    Sc = next(r for r in calls if r["strike"] == K)
    em = _em(chain, exp, S, cs)
    if em is None:
        return None, "no implied vol or HV20 to size the put wing (not priceable)"
    lp_c = [r for r in puts if r["strike"] < K]
    if not lp_c:
        return None, "no long put below the at-the-money strike"
    Lp = min(lp_c, key=lambda r: abs((K - r["strike"]) - max(em, 0.03 * S)))
    mode = _zr_mode(settings)
    put_cr = _px(Sp, -1, mode) - _px(Lp, 1, mode)
    covered = []
    for Lc in sorted([r for r in calls if r["strike"] > K], key=lambda r: r["strike"]):
        wc = Lc["strike"] - K
        credit = put_cr + _px(Sc, -1, mode) - _px(Lc, 1, mode)
        if credit >= wc:
            covered.append((Lc, credit, wc))
    if not covered:
        return None, "the credit does not cover any call wing: no zero-upside-risk Big Lizard at these quotes"
    floor_ok = [x for x in covered if x[1] - x[2] >= BIG_LIZARD_FLOOR * x[1]]
    # widest wing that still keeps a 10% floor (more credit, lower downside breakeven); else the tightest covered wing
    Lc, credit, wc = max(floor_ok, key=lambda x: x[2]) if floor_ok else min(covered, key=lambda x: x[2])
    st = Structure("big_lizard", NAMES["big_lizard"], chain["ticker"],
                   [_leg(Sp, -1, "P", exp, dte), _leg(Lp, 1, "P", exp, dte), _leg(Sc, -1, "C", exp, dte), _leg(Lc, 1, "C", exp, dte)],
                   S, width=K - Lp["strike"])
    st = _finish(st, settings, chain)
    st.zero_upside_risk = True
    st.extra["verdict"] = BIG_LIZARD_VERDICT
    st.notes.append(f"Zero upside risk: credit {credit:.2f} ({mode} price) ≥ the {wc:g}-wide call wing, so above "
                    f"{Lc['strike']:g} it keeps {credit - wc:+.2f}/share. Peak profit is at {K:g} at expiry (heuristic).")
    st.notes.append(f"Put wing {Lp['strike']:g} is about one expected move (±{em:.2f}) under the short put: the hub's "
                    "defined-risk version (the video's Big Lizard is a naked put).")
    st.notes.append(BIG_LIZARD_VERDICT)
    st.rules = ["Best on an IV spike when you expect a pin or a slow drift up; not in low IV or an accelerating selloff.",
                "Take 25-30% of the max profit (it behaves like a straddle), or close early on a fast move.",
                "There is no room to roll the call spread down (it is already at the money). Under 21 DTE with IV still high, "
                "roll the whole trade out in time.",
                _credit_stop(st),
                "The downside risk is the put wing minus the total credit."]
    return st, ""


# from: pv scanner/options_structures.py:650
def bear_ir(chain, cs, settings, account):
    exp = _exp_for(chain, "near") or _exp_for(chain, "mid")
    if not exp:
        return None, "no 24-95 DTE expiry"
    dte = chain["expiries"][exp]["dte"]
    puts, calls = _rows(chain, exp, "P"), _rows(chain, exp, "C")
    S = chain["spot"]
    near = lambda rows, k: min(rows, key=lambda r: abs(r["strike"] - k)) if rows else None
    Lp = near(puts, S * 0.955)
    Sp = near([r for r in puts if Lp and r["strike"] < Lp["strike"]], S * 0.925)
    Sc = near([r for r in calls if r["strike"] > S], S * 1.065)
    Lc = near([r for r in calls if Sc and r["strike"] > Sc["strike"]], S * 1.095)
    if not all((Lp, Sp, Sc, Lc)):
        return None, "missing strikes"
    wp, wc = Lp["strike"] - Sp["strike"], Lc["strike"] - Sc["strike"]
    # v2.3 (review #15): friction is measured against the call wing, where the risk sits
    st = Structure("bear_ir", NAMES["bear_ir"], chain["ticker"],
                   [_leg(Lp, 1, "P", exp, dte), _leg(Sp, -1, "P", exp, dte), _leg(Sc, -1, "C", exp, dte), _leg(Lc, 1, "C", exp, dte)],
                   S, width=wc)
    st = _finish(st, settings, chain)
    net, nat = st.net_mid, st.net_mid if st.net_nat is None else st.net_nat
    paid = f"net {'debit' if net > 0 else 'credit'} {abs(net):.2f} at mid, {'debit' if nat > 0 else 'credit'} {abs(nat):.2f} natural"
    if nat > 0.10 * wp:
        st.checks.append(f"Not paid for: {paid}, more than 10% of the {wp:g}-wide put spread (put skew).")
        if st.liquidity == "PASS":
            st.liquidity = "CHECK"
            st.liquidity_note = st.checks[-1] + " " + st.liquidity_note
    st.notes.append(f"Crash hedge for a long book (the Ravish 'iron reversal'): a {wp:g}-wide put debit spread ~4-5% below, funded "
                    f"by a {wc:g}-wide call credit spread ~6-7% above ({paid}). Flat in between; the call wing loses only if the "
                    "index rips (your longs gain then).")
    st.rules = ["Enter after a green day, not during the panic.",
                "Take 50-100% of max profit on a fast drop; closing it also removes the upside cap so the book catches the bounce.",
                "An index hedge does not protect a single stock's own bad news."]
    return st, ""


# from: pv scanner/options_structures.py:686
def iron_condor(chain, cs, settings, account):
    """v2.3 (review #10): the neutral short-premium path for Range / Chop. Short ~16-20 delta put and call, equal
    wings capped at ~4% of spot; needs a mid credit of at least 20% of the width."""
    if cs.tier not in LIQUID_TIERS:
        return None, "iron condor is for liquid ETFs/indexes and mega-caps (4 legs)"
    exp = _exp_for(chain, "near")
    if not exp:
        return None, "no 24-45 DTE expiry"
    dte = chain["expiries"][exp]["dte"]
    puts, calls = _rows(chain, exp, "P"), _rows(chain, exp, "C")
    S = chain["spot"]
    Sp = _by_delta([r for r in puts if r["strike"] < S], 0.18, 0.12, 0.25)
    Sc = _by_delta([r for r in calls if r["strike"] > S], 0.18, 0.12, 0.25)
    if Sp is None or Sc is None:
        return None, "no 12-25 delta short put and call"
    best = None
    for pct in (0.015, 0.02, 0.025, 0.03, 0.04):
        Lp = min([r for r in puts if r["strike"] < Sp["strike"]] or [None], key=lambda r: abs(Sp["strike"] - r["strike"] - pct * S) if r else 0)
        Lc = min([r for r in calls if r["strike"] > Sc["strike"]] or [None], key=lambda r: abs(r["strike"] - Sc["strike"] - pct * S) if r else 0)
        if Lp is None or Lc is None:
            continue
        w = max(Sp["strike"] - Lp["strike"], Lc["strike"] - Sc["strike"])
        cr = (Sp["mid"] - Lp["mid"]) + (Sc["mid"] - Lc["mid"])
        if w <= 0 or cr <= 0:
            continue
        key = (cr / w >= 0.20, -abs(cr / w - 0.33))
        if best is None or key > best[0]:
            best = (key, Lp, Lc, w, cr)
    if best is None:
        return None, "no wings within 4% of spot"
    _, Lp, Lc, w, cr = best
    if cr / w < 0.20:
        return None, f"credit {cr:.2f} is under 20% of the {w:g} wing: not worth the two-sided risk"
    st = Structure("iron_condor", NAMES["iron_condor"], chain["ticker"],
                   [_leg(Lp, 1, "P", exp, dte), _leg(Sp, -1, "P", exp, dte), _leg(Sc, -1, "C", exp, dte), _leg(Lc, 1, "C", exp, dte)],
                   S, width=w)
    st = _finish(st, settings, chain)
    if st.liquidity == "FAIL":
        return None, f"4-leg {st.liquidity_note[0].lower()}{st.liquidity_note[1:]}"
    st.notes.append(f"Range trade: profit zone {Sp['strike']:g}-{Sc['strike']:g} (shorts near 16-20 delta), credit {cr:.2f} = "
                    f"{cr / w * 100:.0f}% of the {w:g} wing. Pays if the range holds into expiry; the risk is a breakout either way.")
    st.rules = ["Take 50% of the credit; close the tested side (or all) if a daily close breaks the range.",
                "Do not hold through earnings or the last 7-10 days (gamma).",
                "Max loss = wing width minus credit."]
    return st, ""


# ---------------------------------------------------------------- v2.4.4: ITM diagonal (income)

# from: pv scanner/options_structures.py:735
def _icfg(settings: dict) -> dict:
    return cfg(settings).get("itm_diag", {}) or {}


# from: pv scanner/options_structures.py:739
def itm_regime(cs) -> str:
    """v2.4.8 (trade plan): which ITM diagonal entry this chart state is. 'range' = Range / Chop (the backtested ITM short),
    'pullback' = an uptrend pulled back to its 20/50-day MA (Tom King's LEAPS entry), '' = neither."""
    return {"Range / Chop": "range", "Pullback to Support": "pullback"}.get(getattr(cs, "state", ""), "")


# from: pv scanner/options_structures.py:745
def vol_expanding(cs, settings: dict | None = None) -> bool:
    """v2.4.8: ATR10 / ATR60 above options.itm_diag.vol_state_max (1.3, the STFS regime 'EXPANDING' line). The backtest's
    best single rule: stand aside (no new entry; a held position gets an exit flag)."""
    r = getattr(cs, "atr10_60", None)
    return r is not None and r > float(_icfg(settings or {}).get("vol_state_max", 1.3))


DYN_DEFAULT = {"up": [0.60, 0.65], "flat": [0.60, 0.65], "down": [0.65, 0.70]}


# from: pv scanner/options_structures.py:755
def _g(cs, k, d=None):
    """A ChartState field from the object or from its to_dict() form (the finder reads the saved dicts)."""
    return cs.get(k, d) if isinstance(cs, dict) else vars(cs).get(k, d)


# from: pv scanner/options_structures.py:760
def short_mode(cs, settings: dict | None = None) -> str:
    """v2.4.9 (Tom King's Dynamic PMCC): the weekly short's mode from the daily EMA(8) vs EMA(21) gap. 'up' when EMA 8 is
    more than options.itm_diag.dynamic_flat_band_pct (0.5% of the close) above EMA 21, 'down' when that far below, else
    'flat'. '' when the gap is unknown or options.itm_diag.short_mode is not 'dynamic'."""
    ic = _icfg(settings or {})
    if str(ic.get("short_mode", "fixed")).lower() != "dynamic":
        return ""
    m = _g(cs, "ema_mode")            # v2.5.1: the hysteresis mode (no daily flapping at the flat-band line)
    if m in ("up", "flat", "down"):
        return m
    gap = _g(cs, "ema8_21_gap")
    if gap is None:
        return ""
    band = float(ic.get("dynamic_flat_band_pct", 0.5))
    return "up" if gap > band else "down" if gap < -band else "flat"


# from: pv scanner/options_structures.py:777
def extrinsic_floor(spot: float, ic: dict) -> float:
    """v2.5.1 (review R5): the least time value a new short may carry, scaled to the price: min_short_extrinsic_pct of spot
    (0.33% = about $2 on QQQ, where the $2 rule was tested) but never under min_short_extrinsic_abs. A flat $2 rarely
    fits a $100 stock and is trivial on SPX-size prices."""
    pct = float(ic.get("min_short_extrinsic_pct", 0.33))
    return round(max(float(ic.get("min_short_extrinsic_abs", 0.30)), pct / 100.0 * float(spot or 0)), 2)

# from: pv scanner/options_structures.py:784
def short_mode_band(mode: str, settings: dict | None = None) -> tuple[float, float]:
    dd = (_icfg(settings or {}).get("dynamic_short_delta") or {}).get(mode) or DYN_DEFAULT[mode]
    return _band(dd, DYN_DEFAULT[mode])


# from: pv scanner/options_structures.py:789
def itm_rules(ic: dict, ext: float | None, support: float | None, entry: str = "range") -> list[str]:
    """v2.5.0: the ITM diagonal's management and exit rules (the trade plan), shared by the live card and the finder's
    trade plan. ext = the short call's time value collected (or an estimate), support = the invalidation level."""
    lo, hi = ic.get("roll_left_pct", [10, 20])
    d_lo2, d_hi2 = ic.get("roll_dte", [5, 7])
    return [f"Watch the short call's time value (shown on every refresh): roll when only {lo}-{hi}% of the "
                f"{('%.2f ' % ext) if ext else ''}time value collected is left, or at {d_lo2}-{d_hi2} DTE. No fixed-price resting order on the short alone: an in-the-money "
                "call's price tracks the stock, so it would fill on a ~1% dip and leave the LEAPS unhedged.",
                "If you want a resting order, use a combo roll (buy back this short, sell the next 14-21 DTE ITM call) and "
                "keep it re-priced daily.",
                ("Exit on a close below the 20-day low (the trend broke: it is flagged on any volume), a heavy-volume close under the 50-day, "
                 "or any close below the 200-day MA. "
                 "A heavy-volume break UP is not an exit for a pullback entry: let the short roll and take profits at the target."
                 if entry == "pullback" else
                 "Exit on a heavy-volume (1.5-2x the 50-day average) close outside the range either way, a quiet light-volume "
                 "slide to the range bottom, or a heavy-volume washout below it (the card flags these from the daily bars)."),
                "Close or roll the short call before any ex-dividend date where the dividend beats its remaining extrinsic.",
                "Roll the LEAPS out to a new 0.80-0.92 delta call (10-18 months) at about 60 DTE or when its delta falls to 0.60-0.65; "
                "never sell a short call below the LEAPS strike.",
                "Each roll: re-read the mode (daily EMA 8 vs 21) and pick the new short from its delta band. Roll early, mid-week, "
                "once 80-90% of the time value is gone.",
                "Tested short (price at or just under the short strike, no exit fired): roll down and out a week for a net "
                "credit; never pay to roll down. One or two red days are a holding day, not a reason to buy the short back.",
                f"Profit: close the whole campaign at +{ic.get('profit_target_pct', [50, 100])[0]}% of the LEAPS cost if it comes "
                f"early, and by +{ic.get('profit_target_pct', [50, 100])[1]}% at the latest.",
                f"Vol warning: when ATR10/ATR60 goes above {float(ic.get('vol_state_max', 1.3)):g}, no new entries and consider closing both legs "
                "(unproven out of sample: it cut drawdown in 2024-26, not in 2022-23); re-enter only through the same gates.",
                "Campaign exits (track by hand for now): close everything at a 30% loss of the original LEAPS cost net of all "
                "short-call P&L, or when campaign P&L gives back 35% from its peak.",
                "Never let an in-the-money short expire; on a big rally through the short strike, take the money and run.",
                f"Wrong if: a daily close below support {support:.2f}." if support else "Set an invalidation level from the range low."]


# from: pv scanner/options_structures.py:822
def diag_checklist(cs, settings: dict) -> dict:
    """v2.4.9 Diagonal finder: Tom King's LEAPS checklist + the backtest's rules on one chart, from bars only (no chain).
    Works on a ChartState or its dict. Returns {'checks': [(label, ok, detail)], 'passed', 'total', 'ready', 'mode'}.
    ok is True / False, or None when the input is missing. 'ready' = every required check passes."""
    ic = _icfg(settings)
    vmax, rmin, rmax = float(ic.get("vol_state_max", 1.3)), float(ic.get("rsi_min", 35)), float(ic.get("rsi_ideal_max", 50))
    near_pct = float(ic.get("pullback_near_pct", 1.5))
    c, m20, m50, m200 = (_g(cs, k) for k in ("close", "ma20", "ma50", "ma200"))
    w8, w21, rsi, rising, vr = (_g(cs, k) for k in ("wk_ema8", "wk_ema21", "rsi14", "rsi_rising", "atr10_60"))
    tier = _g(cs, "tier", "")
    near = [n for n, m in (("20-day", m20), ("50-day", m50)) if c and m and abs(c / m - 1) * 100 <= near_pct]
    gap = _g(cs, "ema8_21_gap")

    def yes(v):
        return None if v is None else bool(v)
    checks = [
        ("Liquid (mega cap or liquid ETF)", tier in LIQUID_TIERS, tier or "n/a"),
        ("Above the 200-day MA", yes(c and m200 and c > m200) if (c and m200) else None,
         f"{c:.2f} vs {m200:.2f}" if c and m200 else "n/a"),
        ("Weekly EMA 8 > 21", yes(w8 > w21) if (w8 and w21) else None, f"{w8:.2f} vs {w21:.2f}" if w8 and w21 else "n/a"),
        (f"RSI(14) {rmin:g}-{rmax:g} and rising", None if rsi is None else bool(rmin <= rsi <= rmax and rising is not False),
         "n/a" if rsi is None else f"{rsi:.0f}" + (" rising" if rising else " falling" if rising is False else "")),
        (f"Pullback to the 20/50-day MA (within {near_pct:g}%)", bool(near) if c and (m20 or m50) else None,
         " and ".join(near) if near else "not near either"),
        (f"Vol calm (ATR10/60 ≤ {vmax:g})", None if vr is None else bool(vr <= vmax), "n/a" if vr is None else f"{vr:.2f}"),
        ("No close below the 20-day low in 5 days", None if _g(cs, "low20_break5") is None else not bool(_g(cs, "low20_break5")), ""),
    ]
    mode = _g(cs, "ema_mode") or ""
    if not mode and gap is not None:
        band = float(ic.get("dynamic_flat_band_pct", 0.5))
        mode = "up" if gap > band else "down" if gap < -band else "flat"
    passed = sum(1 for x in checks if x[1] is True)
    return {"checks": checks, "passed": passed, "total": len(checks), "ready": passed == len(checks), "mode": mode,
            "ema8_21_gap": gap}


# from: pv scanner/options_structures.py:858
def _third_friday(y: int, m: int):
    import datetime as _dt
    d = _dt.date(y, m, 1)
    return d + _dt.timedelta(days=(4 - d.weekday()) % 7 + 14)


# from: pv scanner/options_structures.py:864
def _listed_day(d):
    """v2.5.1 (review R8): an expiry that lands on a market holiday (Good Friday) is listed the day before."""
    import datetime as _dt

    import pandas as pd

    from .weekly import holidays
    hol = holidays()
    while d.weekday() >= 5 or pd.Timestamp(d) in hol:
        d -= _dt.timedelta(days=1)
    return d


# from: pv scanner/options_structures.py:875
def plan_expiries(today, ic: dict) -> tuple:
    """v2.5.0: the expiries the plan targets, from the calendar (no chain): the short = the first Friday at or after
    short_dte[0] days; the LEAPS = a January third Friday inside leaps_dte if there is one (the most liquid LEAPS month),
    else the monthly third Friday nearest the middle of that window. Returns (short_date, short_dte, leaps_date, leaps_dte)."""
    import datetime as _dt
    s_lo = int((ic.get("short_dte") or [14, 21])[0])
    l_lo, l_hi = (int(x) for x in (ic.get("leaps_dte") or [300, 560]))
    d = today + _dt.timedelta(days=s_lo)
    short = _listed_day(d + _dt.timedelta(days=(4 - d.weekday()) % 7))
    monthly = [_listed_day(_third_friday(today.year + k // 12, k % 12 + 1)) for k in range(today.month - 1, today.month - 1 + 36)]
    inside = [x for x in monthly if l_lo <= (x - today).days <= l_hi]
    jan = [x for x in inside if x.month == 1]
    mid = (l_lo + l_hi) / 2
    leaps = (jan or sorted(inside, key=lambda x: abs((x - today).days - mid)) or [monthly[-1]])[0]
    return short, (short - today).days, leaps, (leaps - today).days


# from: pv scanner/options_structures.py:892
def _step(px: float, leaps: bool) -> float:
    if px >= 500:
        return 10.0 if leaps else 5.0
    if px >= 100:
        return 5.0 if leaps else 2.5
    if px >= 25:
        return 2.5 if leaps else 1.0
    return 1.0 if leaps else 0.5


# from: pv scanner/options_structures.py:902
def _strike_for_delta(S: float, T: float, r: float, sig: float, target: float, step: float, q: float = 0.0) -> tuple[float, float]:
    """The listed-looking strike (multiple of step) whose BS call delta is closest to target."""
    best = None
    k = max(step, round(S * 0.3 / step) * step)
    while k <= S * 1.3:
        dl = bs_greeks(S, k, T, r, sig, "C", q)["delta"]
        if best is None or abs(dl - target) < abs(best[1] - target):
            best = (k, dl)
        k += step
    return best


# from: pv scanner/options_structures.py:914
def diag_plan(cs, settings: dict, today=None) -> dict:
    """v2.5.0 Diagonal finder: the full trade plan for one chart, from its daily bars only (no chain): structure, target
    expiries and strikes, estimated prices (Black-Scholes at the chart's own realised vol, so a guide only: the live
    numbers come from Quick check), entry, management, exits and sizing. Works on a ChartState or its dict."""
    import types

    from .timeutil import now_et
    ic = _icfg(settings)
    today = today or now_et().date()     # v2.5.1 (review B1): the US market date (ET), not the PC's Melbourne date
    S = float(_g(cs, "close") or 0)
    if S <= 0:
        return {"ok": False, "why": "no price"}
    ck = diag_checklist(cs, settings)
    r = float(cfg(settings).get("rate", 0.04))
    h20, h60 = _g(cs, "hv20"), _g(cs, "hv60")
    hv = [x for x in (h20, h60) if x]
    sig = max(0.12, (sum(hv) / len(hv) / 100) if hv else 0.25)
    l_lo, l_hi = _band(ic.get("long_delta"), [0.80, 0.92])
    mode = short_mode(cs, settings)
    if mode:
        d_lo, d_hi = short_mode_band(mode, settings)
    elif _g(cs, "state") == "Pullback to Support":
        d_lo, d_hi = _band(ic.get("pullback_short_delta"), [0.60, 0.65])
    else:
        d_lo, d_hi = _band(ic.get("short_delta"), [0.65, 0.70])
    se, sd, le, ld = plan_expiries(today, ic)
    Ts, Tl = sd / 365, ld / 365
    tk = str(_g(cs, "ticker") or "").upper()
    q = float((ic.get("plan_div_yield_pct") or {}).get(tk, 0.0)) / 100.0     # v2.5.1 (R7): index-ETF dividend yield
    net_max = float(ic.get("net_delta_max", 0.30))
    lk, ldl = _strike_for_delta(S, Tl, r, sig, (l_lo + l_hi) / 2, _step(S, True), q)
    d_t = min(d_hi, max((d_lo + d_hi) / 2, ldl - net_max))        # v2.5.1 (R3): aim the short so net delta stays in the income range
    sk, sdl = _strike_for_delta(S, Ts, r, sig, d_t, _step(S, False), q)
    if sk <= lk:
        sk = lk + _step(S, False)
        sdl = bs_greeks(S, sk, Ts, r, sig, "C", q)["delta"]
    lp, sp = bs_price(S, lk, Tl, r, sig, "C", q), bs_price(S, sk, Ts, r, sig, "C", q)
    ext = max(sp - max(S - sk, 0.0), 0.0)
    debit = lp - sp
    wk = ext / max(sd / 7, 1)
    floor = extrinsic_floor(S, ic)
    kind = "range" if _g(cs, "state") == "Range / Chop" else "pullback"
    stop = float(ic.get("campaign_stop_pct", 30))
    t_lo, t_hi = ic.get("profit_target_pct", [50, 100])
    ns = cs if not isinstance(cs, dict) else types.SimpleNamespace(**cs)
    gates_ok, gates = itm_chart_gates(ns, settings)
    support = _g(cs, "support")
    warn = []
    if ext < floor:
        warn.append(f"Estimated short time value {ext:.2f} is under the {floor:g} floor: the live card will skip this "
                    "cycle unless the real chain pays more (try the next weekly out).")
    if not gates_ok:
        warn.append("The live ITM-DIAG card applies extra chart gates and would not build today: " + "; ".join(gates) + ".")
    if ldl - sdl > net_max + 0.02:
        warn.append(f"Estimated net delta {ldl - sdl:.2f} is above the {net_max:.2f} income cap: the live card will show a CHECK "
                    "unless a flatter pair exists in the chain.")
    if _g(cs, "tier") == "Mega-Cap Liquid":
        warn.append("Single stock: no earnings before the short expires, and check the ex-dividend date (an in-the-money "
                    "short can be assigned early the day before it). Quick check reads both.")
    return {
        "ok": True, "ticker": _g(cs, "ticker"), "ready": ck["ready"], "passed": ck["passed"], "total": ck["total"],
        "mode": mode or "fixed", "spot": round(S, 2), "vol_used": round(sig * 100, 1),
        "structure": "ITM diagonal (Dynamic PMCC, income): buy 1 LEAPS call, sell 1 shorter-dated call above its strike, 1:1",
        "kind": kind, "floor": floor, "net_delta_max": net_max, "div_yield_pct": round(q * 100, 2),
        "legs": [
            {"Leg": "Buy (long)", "Expiry": le.isoformat(), "DTE": ld, "Strike": lk, "Delta": round(ldl, 2),
             "Target delta": f"{l_lo:.2f}-{l_hi:.2f}", "Est. price": round(lp, 2)},
            {"Leg": "Sell (short)", "Expiry": se.isoformat(), "DTE": sd, "Strike": sk, "Delta": round(sdl, 2),
             "Target delta": f"{d_lo:.2f}-{d_hi:.2f}" + (f" ({mode} mode)" if mode else ""), "Est. price": round(sp, 2)},
        ],
        "net_debit": round(debit, 2), "net_debit_usd": round(debit * 100), "net_delta": round(ldl - sdl, 2),
        "short_extrinsic": round(ext, 2), "per_week": round(wk, 2), "per_week_pct_leaps": round(wk / lp * 100, 2) if lp else None,
        "stop_usd": round(lp * 100 * stop / 100), "target_usd": [round(lp * 100 * t_lo / 100), round(lp * 100 * t_hi / 100)],
        "gates_ok": gates_ok, "gates": gates, "warnings": warn,
        "entry": [
            "All 7 finder checks pass (✅ Ready) and vol is calm (ATR10/60 ≤ " + f"{float(ic.get('vol_state_max', 1.3)):g}).",
            "Run ⚡ Quick check: trade only if its ITM-DIAG card is PASS (live strikes, spreads, earnings, ex-dividend).",
            f"Enter as one combo order at or near the mid; the short must carry at least {floor:.2f} of time value "
            f"({float(ic.get('min_short_extrinsic_pct', 0.33)):g}% of spot).",
            f"Size: the {stop:g}% campaign stop (of the LEAPS cost) should be 2-3% of the account per trade; all LEAPS together "
            "5-10% of it.",
        ],
        "manage": itm_rules(ic, ext, support, kind),
    }


# from: pv scanner/options_structures.py:1000
def itm_chart_gates(cs, settings: dict) -> tuple[bool, list[str]]:
    """Chart-only gates (known before any chain is fetched). Returns (ok, reasons: the failures, or the passes).
    Both entries: mega-cap or liquid ETF, vol not EXPANDING (v2.4.8: ATR10/ATR60 ≤ 1.3).
    Range / Chop: ADX(14) under ~20, ATR%(14) in the bottom third of its own trailing year.
    v2.4.8 Pullback to Support (options.itm_diag.pullback_entry): close above the 200-day MA, weekly EMA 8 > 21, RSI(14)
    ≥ 35, and no close below the prior 20-day low in the last 5 bars (Tom King's LEAPS checklist + the backtest)."""
    ic = _icfg(settings)
    if not ic.get("enabled", True):
        return False, ["ITM diagonal turned off (options.itm_diag.enabled)"]
    adx_max, atr_max = float(ic.get("adx_max", 20)), float(ic.get("atr_pctile_max", 33.3))
    vmax = float(ic.get("vol_state_max", 1.3))
    adx, atrp, n = getattr(cs, "adx14", None), getattr(cs, "atr_pctile", None), getattr(cs, "atr_n", 0)
    vr = getattr(cs, "atr10_60", None)
    reg = itm_regime(cs)
    if reg == "pullback" and not ic.get("pullback_entry", True):
        reg = ""
    fails, passes = [], []
    if not reg:
        fails.append(f"chart state is {cs.state}, not Range / Chop" + (" or Pullback to Support" if ic.get("pullback_entry", True) else ""))
    if cs.tier not in LIQUID_TIERS:
        fails.append(f"{cs.tier}: needs a mega-cap or liquid ETF (tight ITM quotes)")
    if vr is not None and vr > vmax:
        fails.append(f"vol EXPANDING: ATR10/ATR60 {vr:.2f} > {vmax:g} (stand aside until it calms)")
    elif vr is not None:
        passes.append(f"vol calm: ATR10/ATR60 {vr:.2f} ≤ {vmax:g}")
    if reg == "pullback":
        c, ma200 = getattr(cs, "close", None), getattr(cs, "ma200", None)
        w8, w21 = getattr(cs, "wk_ema8", None), getattr(cs, "wk_ema21", None)
        rsi, rmin = getattr(cs, "rsi14", None), float(ic.get("rsi_min", 35))
        if not (c and ma200 and c > ma200):
            fails.append(f"close {'n/a' if c is None else f'{c:.2f}'} is not above the 200-day MA "
                         f"{'n/a' if ma200 is None else f'{ma200:.2f}'} (no exceptions)")
        else:
            passes.append(f"above the 200-day MA {ma200:.2f}")
        if not (w8 and w21 and w8 > w21):
            fails.append(f"weekly EMA 8 {'n/a' if w8 is None else f'{w8:.2f}'} is not above EMA 21 "
                         f"{'n/a' if w21 is None else f'{w21:.2f}'}")
        else:
            passes.append(f"weekly EMA 8 {w8:.2f} > 21 {w21:.2f}")
        if rsi is None or rsi < rmin:
            fails.append(f"RSI(14) {'n/a' if rsi is None else f'{rsi:.0f}'} is under {rmin:g}")
        else:
            passes.append(f"RSI(14) {rsi:.0f} ≥ {rmin:g}")
        if getattr(cs, "low20_break5", False):
            fails.append("a close below the prior 20-day low in the last 5 bars (the trend broke)")
    elif reg == "range":
        if adx is None or adx >= adx_max:
            fails.append(f"ADX(14) {'n/a' if adx is None else f'{adx:.0f}'} is not under {adx_max:g} (a trend is running)")
        if atrp is None or atrp > atr_max:
            fails.append(f"ATR% percentile {'n/a (under 60 days of history)' if atrp is None else f'{atrp:.0f}'} is not in the "
                         f"bottom third of its last {n or 'n/a'} days")
        if not fails:
            passes = [f"ADX(14) {adx:.0f} < {adx_max:g}", f"ATR% percentile {atrp:.0f} ≤ {atr_max:.0f} ({n} days)"] + passes
    if fails:
        return False, fails
    return True, passes


VOL_INDEX = {"SPY": "^VIX", "QQQ": "^VXN", "IWM": "^RVX"}     # v2.4.5 (review Q2): the index ETFs rank on their vol index


# from: pv scanner/options_structures.py:1061
def itm_iv_gate(iv: dict | None, settings: dict) -> tuple[bool, str]:
    """v2.4.5 (review Q2): SPY / QQQ / IWM use today's VIX / VXN / RVX against its own year (Yahoo history, cached);
    v2.4.6: always the PERCENTILE (share of the last 252 days lower), never min-max rank. Single stocks use their own IV
    percentile from 20 saved days. The IV/HV stand-in is gone: with
    fewer than 20 saved IV days the card is not proposed ("IV history building")."""
    ic = _icfg(settings)
    iv = iv or {}
    cap = float(ic.get("iv_rank_max", 30))
    if iv.get("regime") in ("Earnings", "Unknown", None):
        return False, f"IV regime {iv.get('regime')}: {iv.get('basis', 'no IV')}"
    vi = iv.get("vol_index") or {}
    vp = vi.get("pctile") if vi.get("pctile") is not None else vi.get("rank")
    if vp is not None:       # v2.4.6: percentile (share of the last 252 days lower), not min-max rank
        return (vp < cap, f"{vi['sym'].lstrip('^')} percentile {vp:.0f} {'<' if vp < cap else '≥'} {cap:g} "
                          f"({vi.get('n', 0)} days; level {vi.get('level') or 0:.1f})")
    if iv.get("pctile") is None and iv.get("rank") is not None:
        return (iv["rank"] < cap, f"IV Rank {iv['rank']:.0f} {'<' if iv['rank'] < cap else '≥'} {cap:g}")
    if iv.get("pctile") is not None:
        return (iv["pctile"] < cap, f"IV percentile {iv['pctile']:.0f} ({iv.get('n_hist', 0)} saved days) "
                                    f"{'<' if iv['pctile'] < cap else '≥'} {cap:g}")
    need = int(cfg(settings).get("iv_rank_min_days", 20))
    return False, (f"IV history building ({iv.get('n_hist', 0)}/{need} saved IV days): no IV rank yet"
                   + (f"; {vi['sym'].lstrip('^')} history unavailable" if vi.get("sym") else ""))


# from: pv scanner/options_structures.py:1086
def _band(v, default):
    """A [lo, hi] delta band from settings; a single number means exactly that target ± 0.025."""
    if v is None:
        v = default
    if isinstance(v, (int, float)):
        return float(v) - 0.025, float(v) + 0.025
    return float(v[0]), float(v[1])


# from: pv scanner/options_structures.py:1095
def itm_exit_flags(cs, settings: dict | None = None, entry: str = "range") -> list[tuple[str, str]]:
    """Price-volume exit triggers for the ITM diagonal, from the daily bars. v2.4.6: judged on the last COMPLETED bar
    (cs.flag_close when today's bar is still forming; today's partial bar is shown separately as 'so far').
    RANGE entry (the tent): BREAK_UP = a close above the prior 20-day range high on heavy volume (>= 1.5x the 50-day
    average); BREAK_DN = ANY close below the range low, whatever the volume (a quiet break is the most bearish kind);
    WASHOUT = a close below it on >= 2x volume; SLIDE = a quiet drift into the bottom of the range.
    PULLBACK entry (v2.5.1, trend exits): a heavy break UP is the trend resuming, not an exit, and a drift to the range
    bottom is the pullback itself, so only BREAK_DN / WASHOUT (close below the 20-day low) and BELOW_200 (close under the
    200-day MA) apply. VOL_EXP (ATR10/60 > 1.3) applies to both and is judged first, so missing range data cannot hide it."""
    ic = _icfg(settings or {})
    heavy, wash = float(ic.get("exit_heavy_vol", 1.5)), float(ic.get("exit_washout_vol", 2.0))
    hi, lo = getattr(cs, "rng_hi20", None), getattr(cs, "rng_lo20", None)
    c = getattr(cs, "flag_close", None) if getattr(cs, "partial", False) else None
    c = c if c is not None else getattr(cs, "close", None)
    v1, v5, r5 = getattr(cs, "vol_r1", None), getattr(cs, "vr5", None), getattr(cs, "ret5", None)
    trend = entry == "pullback"
    out = []
    if vol_expanding(cs, settings):       # v2.4.8 (trade plan): the backtest's best stand-aside rule (v2.5.1: before the range test)
        out.append(("VOL_EXP", f"Vol EXPANDING: ATR10/ATR60 {cs.atr10_60:.2f} > {float(ic.get('vol_state_max', 1.3)):g}: consider closing both legs "
                               "and standing aside (a warning, not a command: it protected in 2024-26 but not in 2022-23 and cost return out of sample)."))
    ma200 = getattr(cs, "ma200", None)
    if trend and c and ma200 and c < ma200:
        out.append(("BELOW_200", f"Close {c:.2f} is under the 200-day MA {ma200:.2f}: the uptrend this entry needs is gone: exit."))
    ma50 = getattr(cs, "ma50", None)
    if trend and c and ma50 and c < ma50 and (v1 or 0) >= heavy:
        # v2.5.2 (review judgment call 5): a plain close under the 50-day would whipsaw a pullback entry (it sits on the 20/50-day
        # MA), but a heavy-volume close under it is the PV playbook's own exit
        out.append(("BELOW_50_HEAVY", f"Heavy-volume close ({v1:.1f}x the 50-day volume) under the 50-day MA {ma50:.2f}: the pullback "
                                      "is failing: exit."))
    if not (hi and lo and c) or hi <= lo:
        return out
    if c > hi and (v1 or 0) >= heavy and not trend:
        out.append(("BREAK_UP", f"Heavy-volume break above the range high {hi:.2f} ({v1:.1f}x the 50-day volume): exit; "
                                "a rally caps this trade and the range is over."))
    if c < lo and (v1 or 0) >= wash:
        out.append(("WASHOUT", f"Heavy-volume washout below the range low {lo:.2f} ({v1:.1f}x): exit. Not a short signal, but "
                               "this position becomes a long call on the way down."))
    elif c < lo and (v1 or 0) >= heavy:
        out.append(("BREAK_DN", f"Heavy-volume break below the range low {lo:.2f} ({v1:.1f}x the 50-day volume): exit."))
    elif c < lo:
        out.append(("BREAK_DN", f"Close {c:.2f} below the range low {lo:.2f} on {(v1 if v1 is not None else 0):.1f}x volume: a quiet "
                                "break lower is the more bearish kind, and net delta climbs as it falls: exit."))
    pos = (c - lo) / (hi - lo)
    if not trend and lo <= c and pos <= float(ic.get("exit_slide_pos", 0.15)) and v5 is not None and v5 < 1.0 and (r5 or 0) < 0:
        out.append(("SLIDE", f"Quiet slide to the range bottom (bottom {pos * 100:.0f}% of {lo:.2f}-{hi:.2f}, volume {v5:.2f}x over "
                             "5 days): exit. Light-volume drift lower is the more bearish kind, and net delta climbs as it falls."))
    return out


# from: pv scanner/options_structures.py:1144
def itm_so_far(cs) -> str | None:
    """v2.4.6: today's forming bar, labelled 'so far' (not a flag): its close vs the range and session-scaled volume."""
    sf = getattr(cs, "so_far", None)
    if not getattr(cs, "partial", False) or not sf:
        return None
    vr = sf.get("vol_ratio")
    return (f"So far today ({sf['frac'] * 100:.0f}% of the session): close {sf['close']:.2f} is {sf['vs_range']} the "
            f"{cs.rng_lo20:.2f}-{cs.rng_hi20:.2f} range on {'n/a' if vr is None else f'{vr:.1f}x'} volume (scaled to a full day). "
            f"Exit flags use yesterday's completed bar ({cs.flag_date}).")


# from: pv scanner/options_structures.py:1155
def so_far_break(cs, settings: dict | None = None) -> str | None:
    """v2.4.8 (v2.4.7 review gap): today's unfinished bar already outside the prior 20-day range. Below the range low at
    any volume, or above the high on heavy session-scaled volume. Not a completed-bar flag, but the card is a CHECK
    (wait for the close) instead of a PASS. Returns the reason or None."""
    sf = getattr(cs, "so_far", None)
    if not getattr(cs, "partial", False) or not sf:
        return None
    heavy = float(_icfg(settings or {}).get("exit_heavy_vol", 1.5))
    vr = sf.get("vol_ratio")
    if sf.get("vs_range") == "below":
        return (f"Today so far ({sf['frac'] * 100:.0f}% of the session) is below the range low {cs.rng_lo20:.2f} "
                f"(close {sf['close']:.2f}): a break-down may be forming, wait for the close before trusting a PASS.")
    if sf.get("vs_range") == "above" and (vr or 0) >= heavy:
        return (f"Today so far ({sf['frac'] * 100:.0f}% of the session) is above the range high {cs.rng_hi20:.2f} on "
                f"{vr:.1f}x volume (scaled to a full day): a heavy break-out may be forming, wait for the close.")
    return None


# from: pv scanner/options_structures.py:1173
def tv_monitor(spot: float, strike: float, short_mid: float | None, collected: float | None, dte: int | None,
               settings: dict | None = None) -> dict:
    """v2.4.5 (review bug 1): the short ITM call's time value left (mid - intrinsic) vs what was collected, recomputed on
    every refresh. Replaces the fixed-price GTC buy-to-close (which really fired on a ~1% dip, not on decay).
    state: HOLD | ROLL SOON (≤ 20% left or ≤ 7 DTE) | ROLL NOW (≤ 10% left or ≤ 5 DTE)."""
    ic = _icfg(settings or {})
    lo, hi = ic.get("roll_left_pct", [10, 20])
    d_lo, d_hi = ic.get("roll_dte", [5, 7])
    if short_mid is None or not collected:
        return {"left": None, "pct": None, "state": "n/a", "text": "Short call not in the fetched chain: check its time value in TWS."}
    left = max(short_mid - max(spot - strike, 0.0), 0.0)
    pct = left / collected * 100
    if pct <= lo or (dte is not None and dte <= d_lo):
        state = "ROLL NOW"
    elif pct <= hi or (dte is not None and dte <= d_hi):
        state = "ROLL SOON"
    else:
        state = "HOLD"
    text = (f"Time value left {left:.2f} = {pct:.0f}% of the {collected:.2f} collected"
            + (f", {dte} DTE" if dte is not None else "") + f": {state.lower()} "
            f"(roll at {lo}-{hi}% left or {d_lo}-{d_hi} DTE).")
    return {"left": round(left, 2), "pct": round(pct, 0), "state": state, "text": text, "collected": round(collected, 2), "dte": dte}


# from: pv scanner/options_structures.py:1197
def heavy_range_break(flags, cs, settings, entry: str = "range") -> bool:
    """v2.4.6: a heavy-volume close outside the range either way (BREAK_UP, WASHOUT, or a heavy BREAK_DN). v2.5.1: for a
    pullback entry a break UP is the trend resuming, so only the downside breaks (and BELOW_200) drop a new entry."""
    heavy = float((_icfg(settings or {})).get("exit_heavy_vol", 1.5))
    up = () if entry == "pullback" else ("BREAK_UP",)
    return any(c in up + ("WASHOUT", "BELOW_200", "BELOW_50_HEAVY") or (c == "BREAK_DN" and (getattr(cs, "vol_r1", None) or 0) >= heavy) for c, _ in flags)


# from: pv scanner/options_structures.py:1205
def itm_diagonal(chain, cs, settings, account, iv=None, held: bool = False, held_entry: str | None = None):
    """Tom King-style 'lazy' ITM poor man's covered call: long LEAPS call (options.itm_diag.long_delta band, leaps_dte
    window) + a short call (short_delta band, or the dynamic EMA 8/21 mode band) at 14-21 DTE. An INCOME design: net delta
    stays near-flat (8-15 percent of a share, capped at options.itm_diag.net_delta_max; outside it the card is a CHECK).
    Net debit, long vega / short gamma; the payoff is a tent that peaks at the short strike, a big rally loses a little
    (debit > width) and a drop loses a lot. Two entries: Range / Chop (range exits) and Pullback to Support (trend exits,
    v2.5.1). A separate income tool, not a PV signal (journalled on its own). v2.5.2: tested 2022-25, model-priced (research/pmcc_backtest.py)."""
    ic = _icfg(settings)
    ok, why = itm_chart_gates(cs, settings)
    held_gate_fail = None
    if not ok:
        if not held or not ic.get("enabled", True):
            return None, "; ".join(why)
        held_gate_fail = why      # v2.5.1 (review B7): a held position keeps its card (a CHECK + exit pill), it does not vanish
    reg = itm_regime(cs)
    # v2.5.2 (review bug 2): a held position is judged by the entry it was opened with (the logged kind, default range: the
    # safer default, it fires more often), the same rule income_watch uses, never by today's chart state
    entry_kind = ("pullback" if held_entry == "pullback" else "range") if held else ("pullback" if reg == "pullback" else "range")
    held_notes: list[str] = []
    flags = itm_exit_flags(cs, settings, entry_kind)
    if flags and not held and heavy_range_break(flags, cs, settings, entry_kind):
        # v2.4.6 (review): for a NEW entry a heavy-volume range break means the setup is over; a held position keeps the card
        # as a CHECK with the exit pill instead
        return None, "range broke on heavy volume (" + flags[0][1].split(":")[0] + "): not a new entry"
    ok_iv, iv_why = itm_iv_gate(iv, settings)
    # v2.4.8 (trade plan): options.itm_diag.iv_gate block | info. In the QQQ backtest the VXN-percentile gate allowed 3 of
    # 47 weeks (-$159) while the vol-state rule did best, so 'info' shows the IV read without blocking the card.
    # Earnings / unknown IV always blocks.
    iv_mode = str(ic.get("iv_gate", "check")).lower()      # v2.5.1 (review R2): block | check (default) | info
    if not ok_iv and (iv_mode == "block" or (iv or {}).get("regime") in ("Earnings", "Unknown", None)):
        if not held:
            return None, iv_why
        held_notes.append("Held position: " + iv_why)      # v2.5.2 (review bug 4): a held card becomes a CHECK, it does not go missing
    short_e, leaps_e = _exp_for(chain, "itm_short"), _exp_for(chain, "itm_leaps")
    if not short_e or not leaps_e:
        return None, (f"needs a {(ic.get('short_dte') or [14, 21])[0]}-{(ic.get('short_dte') or [14, 21])[1]} DTE and a "
                      f"{(ic.get('leaps_dte') or [300, 560])[0]}-{(ic.get('leaps_dte') or [300, 560])[1]} DTE (LEAPS) expiry in the chain")
    sd, ld = chain["expiries"][short_e]["dte"], chain["expiries"][leaps_e]["dte"]
    s_lo, s_hi = ic.get("short_dte", [14, 21])
    l_min = int((ic.get("leaps_dte") or [300, 560])[0])
    if not (s_lo - 3 <= sd <= s_hi + 4) or ld < l_min - 10:
        return None, f"no expiry close enough: short {sd} DTE (wants {s_lo}-{s_hi}), LEAPS {ld} DTE (wants {l_min}+)"
    S = chain["spot"]
    ed = chain.get("earnings")
    if ed and ed <= short_e:
        if not held:
            return None, f"earnings {ed} fall before the short call expires ({short_e}): no income trade across a report"
        held_notes.append(f"Held position: earnings {ed} fall before the short call expires ({short_e}): decide whether to close or "
                          "roll the short before the report.")
    # v2.4.5 (review low): the delta bands are exactly the settings (no hidden widening)
    l_lo, l_hi = _band(ic.get("long_delta"), [0.75, 0.85])
    if reg == "pullback":     # v2.4.8: a pullback inside an uptrend sells a less-deep ITM short (more room to recover)
        d_lo, d_hi = _band(ic.get("pullback_short_delta"), [0.60, 0.65])
        n_lo, n_hi = ic.get("pullback_net_delta", [0.12, 0.25])
    else:
        d_lo, d_hi = _band(ic.get("short_delta"), [0.65, 0.70])
        n_lo, n_hi = ic.get("net_delta", [0.08, 0.15])
    mode = short_mode(cs, settings)
    if mode:              # v2.4.9 (Tom King's Dynamic PMCC): the short's delta follows the daily EMA 8/21 trend mode
        d_lo, d_hi = short_mode_band(mode, settings)
        # v2.5.1 (review R3): the dynamic bands stay an INCOME design: net delta is capped (default 0.30), so the 'up' mode
        # (a near-ATM short) only pairs with a shallower LEAPS; a wider pair is a CHECK, never a silent PASS
        net_max = float(ic.get("net_delta_max", 0.30))
        n_lo, n_hi = max(round(l_lo - d_hi, 2), 0.05), min(round(l_hi - d_lo, 2), net_max)
        if n_lo > n_hi:
            n_lo = max(n_hi - 0.10, 0.05)
    itm_only = not mode or d_lo >= 0.55   # an 'up' mode short may sit at or just above the money
    ld_t, mid_d, mid_n = (l_lo + l_hi) / 2, (d_lo + d_hi) / 2, (n_lo + n_hi) / 2
    longs = [r for r in _rows(chain, leaps_e, "C") if l_lo <= r["delta"] <= l_hi]
    if not longs:
        return None, f"no {l_lo:.2f}-{l_hi:.2f} delta LEAPS call"
    shorts = [r for r in _rows(chain, short_e, "C") if (r["strike"] < S or not itm_only) and d_lo <= r["delta"] <= d_hi]
    pairs = [(L, Sh) for L in longs for Sh in shorts if Sh["strike"] > L["strike"]]
    if not pairs:
        return None, (f"no {'in-the-money ' if itm_only else ''}{d_lo:.2f}-{d_hi:.2f} delta call at {sd} DTE above the LEAPS strike"
                      + (f" ({mode} mode)" if mode else ""))
    # v2.4.5 (review low): a pair with a one-sided (stale) quote loses to any two-sided pair, not just on a tie;
    # then net delta inside the band, then closest to each leg's target delta
    L, Sh = min(pairs, key=lambda p: (bool(p[0].get("stale") or p[1].get("stale")),
                                      not (n_lo <= p[0]["delta"] - p[1]["delta"] <= n_hi),
                                      abs(p[0]["delta"] - p[1]["delta"] - mid_n) + abs(p[0]["delta"] - ld_t) + abs(p[1]["delta"] - mid_d)))
    st = Structure("itm_diag", NAMES["itm_diag"], chain["ticker"], [_leg(L, 1, "C", leaps_e, ld), _leg(Sh, -1, "C", short_e, sd)],
                   S, width=None)
    st = _finish(st, settings, chain, at_expiry=False)
    _diag_payoff(st, settings)
    r = float(cfg(settings).get("rate", 0.04))
    intr = max(S - Sh["strike"], 0.0)
    ext = max(Sh["mid"] - intr, 0.0)
    floor = extrinsic_floor(S, ic)      # v2.5.1 (review R5): scales with the price (0.33% of spot, about $2 on QQQ)
    if ext < floor and not held:
        # v2.4.8 (trade plan): never sell a short with too little time value (provisional: the QQQ 2026 test used a flat $2)
        return None, (f"short {Sh['strike']:g} call has only {ext:.2f} of time value (floor {floor:.2f} = "
                      f"{float(ic.get('min_short_extrinsic_pct', 0.33)):g}% of spot): skip this cycle")
    net_d = round(L["delta"] - Sh["delta"], 3)
    width = Sh["strike"] - L["strike"]
    debit = st.net_mid
    up_loss = round(debit - width, 2)               # + = what a big rally costs at most (before the LEAPS' leftover time value)
    moves = []
    for m in ic.get("payoff_moves", [-0.10, -0.05, 0.0, 0.10, 0.20]):
        S1 = S * (1 + m)
        if not L.get("iv"):      # the LEAPS cannot be priced after the move: missing, not an assumed 30% IV
            moves.append({"move": round(m * 100), "pnl": None, "pct": None, "why": "no implied vol on the LEAPS"})
            continue
        v = bs_price(S1, L["strike"], max(ld - sd, 1) / 365, r, L["iv"], "C") - max(S1 - Sh["strike"], 0.0) - debit
        moves.append({"move": round(m * 100), "pnl": round(v, 2), "pct": round(v / debit * 100, 1) if debit > 0 else None})
    mon = tv_monitor(S, Sh["strike"], Sh["mid"], ext, sd, settings)
    st.extra = {"net_delta": net_d, "net_delta_target": [n_lo, n_hi], "short_intrinsic": round(intr, 2),
                "short_extrinsic": round(ext, 2), "short_extrinsic_pct_leaps": round(ext / L["mid"] * 100, 2) if L["mid"] else None,
                "short_strike_vs_spot_pct": round((Sh["strike"] / S - 1) * 100, 2), "short_strike": Sh["strike"],
                "short_expiry": short_e, "leaps_strike": L["strike"], "leaps_expiry": leaps_e,
                "width": round(width, 2), "upside_loss": up_loss,
                "upside_loss_pct": round(up_loss / debit * 100, 1) if debit > 0 else None, "payoff_moves": moves,
                "monitor": mon, "leaps_delta": L["delta"], "short_delta": Sh["delta"],
                "adx14": getattr(cs, "adx14", None), "atr_pct14": getattr(cs, "atr_pct14", None),
                "atr_pctile": getattr(cs, "atr_pctile", None), "atr_n": getattr(cs, "atr_n", 0), "iv_gate": iv_why,
                "gates": itm_chart_gates(cs, settings)[1] + ([iv_why] if ok_iv else []), "exit_flags": flags,
                "so_far": itm_so_far(cs), "held": bool(held), "income_tool": True, "entry": reg or "held",
                "atr10_60": getattr(cs, "atr10_60", None), "rsi14": getattr(cs, "rsi14", None),
                "short_mode": mode, "ema8_21_gap": getattr(cs, "ema8_21_gap", None)}   # entry_kind added below
    if mode:
        st.notes.append(f"Dynamic short: {mode} mode (daily EMA 8 vs 21 gap {getattr(cs, 'ema8_21_gap', 0):+.2f}% of price) "
                        f"-> {d_lo:.2f}-{d_hi:.2f} delta short. Up = more room for the LEAPS, down = more intrinsic cushion.")
    if not ok_iv:
        if iv_mode == "check" and not held:
            st.checks.append(f"IV is above the income cap (options.itm_diag.iv_gate: check): {iv_why}. A long-vega trade bought when "
                             "vol is elevated; wait or accept the risk.")
        else:
            st.notes.append(f"IV gate is info only (options.itm_diag.iv_gate: {iv_mode}): {iv_why}.")
    for hn in held_notes:
        st.checks.append(hn)
    if held_gate_fail:
        st.checks.append("Held position: the chart gates no longer pass (" + "; ".join(held_gate_fail) + "). Not a new entry: "
                         "manage it by the exit rules.")
    # v2.5.1 (review B5): missing data never passes quietly
    if getattr(cs, "atr10_60", None) is None and not held:
        st.checks.append("Vol state unknown (under 65 daily bars): the ATR10/ATR60 stand-aside rule could not be checked.")
    if reg == "pullback" and getattr(cs, "low20_break5", None) is None:
        st.checks.append("20-day-low break check unknown (under 65 daily bars).")
    per_wk = ext / max(sd, 1) * 7
    tgt = float(ic.get("weekly_extrinsic_pct", 0.75))
    st.extra["extrinsic_per_week_pct"] = round(per_wk / S * 100, 2)
    st.notes.append(f"Time value {ext:.2f} over {sd} days = {per_wk:.2f} a week ({per_wk / S * 100:.2f}% of spot; plan target "
                    f"{tgt:g}-1%)" + ("." if per_wk / S * 100 >= tgt else ": below target, a thin cycle."))
    if ext < floor:
        st.checks.append(f"Short call time value {ext:.2f} is under the {floor:.2f} floor: roll to a strike nearer the money or skip.")
    brk = so_far_break(cs, settings)
    if brk:
        st.extra["so_far_break"] = brk
        st.checks.append(brk)
    if reg == "pullback":
        rsi, rising = getattr(cs, "rsi14", None), getattr(cs, "rsi_rising", None)
        rmax = float(ic.get("rsi_ideal_max", 50))
        if rsi is not None and (rsi > rmax or rising is False):
            st.checks.append(f"Entry timing: RSI(14) {rsi:.0f}" + (f" is above {rmax:g}" if rsi > rmax else "")
                             + (" and" if rsi > rmax and rising is False else "") + (" is falling" if rising is False else "")
                             + ": the plan waits for RSI 35-50 and rising.")
    if st.extra["so_far"]:
        st.notes.append(st.extra["so_far"])
    if st.extra["exit_flags"]:
        st.checks.append(("Held position: " if held else "") + "Price-volume exit trigger: " + st.extra["exit_flags"][0][1])
    if st.checks and st.liquidity == "PASS":       # v2.4.8: any check (exit flag, so-far break, floor, timing) -> CHECK
        st.liquidity, st.liquidity_note = "CHECK", " ".join(st.checks)
    in_band = n_lo <= net_d <= n_hi
    if not in_band:      # v2.4.5: the delta bands are exact, so a pair outside the net-delta target is a CHECK, not a PASS
        st.checks.append(f"Net delta {net_d:+.2f} is outside the {n_lo:+.2f} to {n_hi:+.2f} target with these delta bands.")
        if st.liquidity == "PASS":
            st.liquidity, st.liquidity_note = "CHECK", st.checks[-1]
    st.notes.insert(0, "Separate income tool (a volatility-regime trade), not a PV signal: it is kept out of the PV evidence "
                       "and paper-logged on its own.")
    st.notes.append(f"Net delta {net_d:+.2f} per share ({'inside' if in_band else 'outside'} the {n_lo:+.2f} to {n_hi:+.2f} target): "
                    f"LEAPS {L['delta']:.2f} − short {Sh['delta']:.2f}.")
    st.notes.append(f"Short {Sh['strike']:g} call ({st.extra['short_strike_vs_spot_pct']:+.1f}% vs spot) = {intr:.2f} intrinsic + "
                    f"{ext:.2f} extrinsic; the extrinsic ({st.extra['short_extrinsic_pct_leaps'] or 0:.1f}% of the LEAPS cost) is "
                    f"the income for this {sd}-day cycle.")
    ups = [m["pct"] for m in moves if m["move"] > 0 and m["pct"] is not None]
    st.extra["rally_loss_pct"] = round(min(ups), 1) if ups else None
    cmp_w = (f"because the debit {debit:.2f} is more than the {width:g} strike width. Hard floor: debit − width = "
             f"{up_loss:.2f} ({st.extra['upside_loss_pct'] or 0:.0f}% of the debit) if the LEAPS had no time value left."
             if debit > width else
             f"the debit {debit:.2f} is under the {width:g} strike width, so a rally above the short strike still earns up to "
             f"{-up_loss:.2f} per share at the short's expiry (before the LEAPS' leftover time value).")
    st.notes.append(f"Profit peaks if the stock closes right at {Sh['strike']:g} on {short_e} (a tent). "
                    + (f"A big rally loses a little: about {abs(min(ups)):.0f}% of the debit at the short call's expiry (the "
                       "+10% / +20% rows), " if ups and min(ups) < 0 else "A big rally earns little or gains a little: ") + cmp_w)
    st.notes.append(f"Crash risk: in a selloff the short call's delta falls away and net delta climbs toward the LEAPS' "
                    f"{L['delta']:.2f}, so it behaves like a long call on the way down. Long vega / short gamma: suits calm markets.")
    st.rules = itm_rules(ic, ext, cs.support, entry_kind)
    st.extra["entry_kind"] = entry_kind
    st.extra["net_delta_max"] = float(ic.get("net_delta_max", 0.30))
    st.extra["provisional"] = ("Tested 2022-25 out of sample, model-priced (not real chains): vol rule unproven, floor no effect, long delta and LEAPS DTE kept, "
                               "dynamic up band removed.")
    return st, ""


BUILDERS = {"bull_call": bull_call, "diagonal": diagonal, "zebra": zebra, "bull_put": bull_put,
            "asym_ir": asym_ir, "jade": jade, "bear_ir": bear_ir, "iron_condor": iron_condor, "itm_diag": itm_diagonal,
            "big_lizard": big_lizard}


# from: pv scanner/options_structures.py:1400
def plan(state: str, regime: str, tier: str) -> list[str]:
    """Preferred structures for a chart state x IV regime x ticker tier, best first."""
    rich, cheap = regime == "Rich", regime == "Cheap"
    if state == "Hedge Candidate":
        return ["bear_ir"]            # v2.4 (re-review D): the hedge panel offers hedges only
    if state == "Fresh Breakout":
        order = ["diagonal", "bull_put", "bull_call"] if rich else ["bull_call", "zebra", "diagonal"]
    elif state == "Jumped / Extended Today":
        order = ["bull_call", "bull_put", "diagonal", "asym_ir"] if not cheap else ["bull_call", "asym_ir", "diagonal"]
    elif state == "Pullback to Support":
        order = ["bull_put", "jade", "asym_ir"] if rich else (["zebra", "bull_call", "bull_put"] if cheap else ["bull_put", "bull_call", "asym_ir"])
        if rich:
            order.append("big_lizard")     # 6 Dec 2026: extra card in Rich IV only, shown with its "not recommended" verdict
        # v2.4.8 (trade plan): Tom King's LEAPS entry is a pullback in an uptrend. v2.5.1 (review R4): the ITM diagonal
        # (income) is last in the plan and propose() adds it as an EXTRA card, so it never displaces the default PV
        # structure (call debit spread / put credit spread). Not offered in Rich IV (expensive LEAPS); its builder applies
        # the 200-day / weekly EMA / RSI / vol-state gates
        if not rich:
            order.append("itm_diag")
    elif state == "Range / Chop":
        # v2.4.4: the ITM diagonal (income) leads when IV is cheap and sits behind the condor in normal IV; its builder
        # applies the ADX / ATR% / IV-rank / tier gates and says why when it does not fit
        # v2.4.5 (review low): Cheap IV only (its IV gate is the Cheap test, so under Normal it was always "not proposed")
        order = (["iron_condor", "jade", "bull_put", "big_lizard"] if rich else
                 (["itm_diag", "diagonal", "bull_put"] if cheap else ["iron_condor", "diagonal", "bull_put"]))
    else:
        order = []
    if tier == "Range-Bound Cyclical" and "bull_put" in order:
        order.remove("bull_put")
        order.insert(0, "bull_put")
    if regime == "Earnings":           # v2.3 (answer 5): event IV, so no premium selling across the report
        # v2.4.2: the diagonal stays; _finish CHECKs it (or propose drops it) only if its short leg spans the report
        order = [k for k in order if k not in SHORT_PREMIUM_KEYS or k == "diagonal"] or []
    return order


CASH_INDEXES = ("SPX", "RUT", "XSP", "NDX", "VIX", "DJX", "OEX", "XEO", "MRUT", "NANOS")


# from: pv scanner/options_structures.py:1437
def smsf_tag(st: Structure, tier: str, settings: dict) -> Structure:
    """v2.4.5 (user, 26 Nov): far-dated call diagonals / PMCC / ITM diagonals are allowed in the SMSF on single stocks
    AND ETFs (INSM ~115/24 DTE call diagonal accepted). Only cash-settled index time spreads stay blocked. The rule is a
    setting: options.smsf_far_dated_diagonals allow | block (block restores the old ≤ smsf_max_diagonal_dte limit)."""
    c = cfg(settings)
    max_dte = int(c.get("smsf_max_diagonal_dte", 180))
    rule = str(c.get("smsf_far_dated_diagonals", "allow")).lower()
    cash = {str(x).upper() for x in (c.get("smsf_cash_indexes") or CASH_INDEXES)}
    if st.key in ("diagonal", "itm_diag"):
        long_dte = max(l.dte for l in st.legs)
        if st.ticker.upper() in cash:
            st.smsf, st.smsf_note = "Blocked", "SMSF: IBKR rejects call calendars/diagonals on cash-settled index options in the cash account."
        elif rule == "block" and long_dte > max_dte:
            st.smsf, st.smsf_note = "Blocked", (f"SMSF: far-dated (>{max_dte} DTE) call time spreads blocked by your setting "
                                                "(options.smsf_far_dated_diagonals: block).")
        else:
            st.smsf, st.smsf_note = "Allowed", (f"SMSF: single-stock / ETF call diagonals are allowed (long leg {long_dte} DTE; INSM "
                                                "~115/24 DTE accepted; SPY long-dated ITM diagonal verified, 26 Nov 2026). IBKR's order preview "
                                                "is the final word.")
            # v2.4.7: verified by the user via IBKR's order preview on SPY (26 Nov 2026): no 'unverified' flag any more
            if tier == "Index / Liquid ETF" or long_dte > 180:
                st.extra["smsf_verified"] = "SMSF verified (SPY long-dated ITM diagonal, IBKR order preview, 26 Nov 2026)"
    elif st.key in ("asym_ir", "jade", "bear_ir", "iron_condor", "big_lizard"):
        st.smsf, st.smsf_note = "Check", "SMSF: confirm IBKR accepts this same-expiry 4-leg combo (its order preview is the final word)."
    else:
        st.smsf, st.smsf_note = "Allowed", "Defined-risk vertical/long calls: fine in both accounts."
    return st


# from: pv scanner/options_structures.py:1466
def propose(cs, chain: dict, iv: dict, account: str, settings: dict, state_override: str | None = None,
            held_itm: bool = False, held_entry: str | None = None) -> dict:
    """{'top': [Structure,...] (1-2), 'skipped': [(name, reason)], 'plan': [...]}"""
    account = (account or "MGN").upper()
    regime = iv.get("regime", "Normal")
    order = plan(cs.state, regime, cs.tier) if state_override is None else plan(state_override, regime, cs.tier)
    if held_itm and "itm_diag" not in order and cs.state != "Hedge Candidate":
        order = order + ["itm_diag"]       # v2.5.2 (review bug 1): a held / logged ITM diagonal always gets its card, whatever the chart / IV says
    built, skipped = [], []
    if regime == "Earnings":
        skipped.append(("Premium-selling structures", iv.get("basis", "earnings inside the near expiry")))
    # v2.3 (review #6): a diagonal is net long vega; in Rich IV only offer it when the front month is richer
    # v2.4 (re-review D): the same gate wherever the diagonal appears in Rich IV, not only on Fresh Breakout
    if "diagonal" in order and regime == "Rich":
        term = chain.get("term") or {}
        fr, bk = term.get("near"), term.get("far")
        if not (fr and bk and fr > bk):
            was_first = order[0] == "diagonal"
            order = [k for k in order if k != "diagonal"]
            if was_first and "bull_put" in order:
                order = ["bull_put"] + [k for k in order if k != "bull_put"]
            skipped.append((NAMES["diagonal"], f"Rich IV but the front month is not richer than the back month "
                            f"(near {fr if fr is not None else 'n/a'}% vs far {bk if bk is not None else 'n/a'}%): "
                            "a diagonal would buy expensive volatility"))
    for k in order:
        try:
            st, why = (BUILDERS[k](chain, cs, settings, account, iv=iv, held=held_itm, held_entry=held_entry) if k == "itm_diag"
                       else BUILDERS[k](chain, cs, settings, account))
        except Exception as e:        # v2.3 (review #11): one builder failing never drops the whole ticker
            st, why = None, f"builder error ({type(e).__name__}: {e})"
        if st is None:
            skipped.append((NAMES[k], why))
            continue
        if st.earnings_short and str(cfg(settings).get("earnings_short_leg", "check")).lower() == "drop":
            skipped.append((st.name, st.checks[-1] if st.checks else "short leg open through earnings"))
            continue
        smsf_tag(st, cs.tier, settings)
        if account == "SMSF" and st.smsf == "Blocked":
            skipped.append((st.name, st.smsf_note))
            continue
        if cs.ticker and cs.tier != "Index / Liquid ETF":
            st.notes.append(FDA_NOTE)
        if cs.hv20 is not None and cs.hv20 < 12 and cs.tier != "Index / Liquid ETF":
            st.notes.append(f"Realised volatility is unusually low for a stock (HV20 {cs.hv20:.0f}%): it may be pinned by a "
                            "pending takeover. Check the news before using options on it.")
        built.append(st)
    if not order:
        skipped.append(("All bullish structures", f"Chart state '{cs.state}': no defined-risk bullish structure fits right now. "
                        "Wait for a fresh breakout, a pullback to support or a range, or use it as a hedge/watch name."))
    rank = {"PASS": 0, "CHECK": 1, "FAIL": 2}
    built.sort(key=lambda s: rank[s.liquidity])          # stable: keeps the plan order within a status
    extra_income = ([s for s in built if s.key == "itm_diag"]
                    if (held_itm or (cs.state if state_override is None else state_override) == "Pullback to Support") else [])
    extra_lizard = [s for s in built if s.key == "big_lizard"]   # 6 Dec 2026: extra card, never a replacement
    core = [s for s in built if s not in extra_income and s not in extra_lizard]
    top = core[:2] + extra_income[:1] + extra_lizard[:1]   # v2.5.1: on a pullback the income card is an extra third card
    for s in core[2:]:
        skipped.append((s.name, "lower priority for this chart state / IV (backup)"))
    # v2.3: say it plainly when nothing passes (v2.5.1: judged on the PV structures, not the extra income card)
    no_trade = None
    pv = core[:2]                          # v2.5.2: judged on the PV structures (the extra income card never counts)
    if order and not any(s.liquidity == "PASS" for s in pv):
        no_trade = ("No tradable structure today: " +
                    ("nothing passes the liquidity gate at these quotes; the cards below need live two-sided quotes "
                     "or a better fill (CHECK) or are too wide (FAIL)." if pv else
                     "no structure could be built from this chain" + (" (only the income card was built)." if extra_income else ".")))
    return {"top": top, "skipped": skipped, "plan": [NAMES[k] for k in order], "no_trade": no_trade}


# from: pv scanner/options_structures.py:1534
def payoff_curve(st: dict, settings: dict, n: int = 121) -> tuple[list[float], list[float]]:
    """(prices, P&L per structure in $) at the first expiry, for charts. Later-dated legs use Black-Scholes."""
    r = float(cfg(settings).get("rate", 0.04))
    S0 = st["spot"]
    legs = st["legs"]
    front = min(l["dte"] for l in legs)
    ks = [l["strike"] for l in legs]
    lo, hi = min(min(ks), S0) * 0.85, max(max(ks), S0) * 1.12
    xs = list(np.linspace(lo, hi, n))
    ys = []
    for S in xs:
        v = 0.0
        for l in legs:
            if l["dte"] == front:
                v += l["qty"] * (max(S - l["strike"], 0) if l["right"] == "C" else max(l["strike"] - S, 0))
            else:
                if not l.get("iv"):      # a later-dated leg with no IV cannot be valued: no curve (the UI shows it as missing)
                    raise ValueError(f"no implied vol for the {l['strike']:g}{l['right']} leg: payoff curve not priceable")
                v += l["qty"] * bs_price(S, l["strike"], (l["dte"] - front) / 365, r, l["iv"], l["right"])
        ys.append(round((v - st["net_mid"]) * 100, 2))
    return [round(x, 2) for x in xs], ys
