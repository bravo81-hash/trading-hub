# Ported from FLY verdict.py (spx_fly_app). Logic unchanged unless marked "hub:".
"""Today's verdict: is today a good day and time to enter, and which structure?

Rule-based heuristic, not a backtested edge. Uses the existing (untested)
SYM / BWB entry rules, the validated big-move regime flags, session time
in ET, and quote quality. Direction is not predicted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta, date
from zoneinfo import ZoneInfo

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.market.regime import Regime
from .structures import Structure, compact_notation

ET = ZoneInfo("America/New_York")

DECISION_YES = "yes"
DECISION_MARGINAL = "marginal"
DECISION_NO = "no"

LABELS = {
    DECISION_YES: "Yes — enter",
    DECISION_MARGINAL: "Marginal — wait / size down",
    DECISION_NO: "No — skip",
}

KIND_BALANCED = "Balanced fly + call diagonal"
KIND_BWB = "BWB + call diagonal"
KIND_BALANCED_SMSF_VERT = "Balanced fly + short call vertical"
KIND_BALANCED_SMSF_DEBIT = "Balanced fly + call debit spread"
KIND_BWB_SMSF_VERT = "BWB + short call vertical"
KIND_BWB_SMSF_DEBIT = "BWB + call debit spread"
KIND_BALANCED_SMSF_PUT_CAL = "Balanced fly + put calendar"
KIND_BALANCED_SMSF_PUT_DIAG = "Balanced fly + put diagonal"
KIND_BWB_SMSF_PUT_CAL = "BWB + put calendar"
KIND_BWB_SMSF_PUT_DIAG = "BWB + put diagonal"

HEURISTIC_NOTE = "rule-based (heuristic, not backtested)"


@dataclass
class SessionStatus:
    open: bool
    label: str          # preferred | rth | opening | closed
    message: str
    time_et: str
    in_preferred: bool = False


@dataclass
class Verdict:
    decision: str
    label: str
    structure_kind: str | None
    structure_name: str | None
    pick_id: str | None
    legs: str | None
    chips: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    session: SessionStatus | None = None
    data_quality: str = "Model"
    quotes_ok: bool = True
    heuristic_note: str = HEURISTIC_NOTE
    favored: bool = False

    @property
    def colour(self) -> str:
        return {"yes": "green", "marginal": "amber", "no": "red"}.get(self.decision, "amber")


def session_status(now: datetime | None = None) -> SessionStatus:
    """US cash-session clock in Eastern Time.

    - Before 09:30 or after 16:00 ET (and weekends): closed.
    - 09:30–10:00: opening — wait for opening volatility to settle.
    - 10:00–14:30: open, outside the preferred window.
    - 14:30–16:00: his preferred late-session window.
    """
    et = clock.now_et(now)  # hub: aware ET; a naive `now` is read as ET

    t = et.time()
    stamp = et.strftime("%H:%M ET")
    closed_msg = "Market closed — verdict uses frozen data; re-check in session"
    # hub: NYSE holidays and 13:00 early closes (core.calendar), not just weekends and 16:00
    close = nyse.close_time(et.date())
    # the last 90 minutes of the session (14:30–16:00 on a normal day)
    pref = (datetime.combine(et.date(), close) - timedelta(minutes=90)).time() if close else dtime(14, 30)

    if close is None or t < dtime(9, 30) or t >= close:
        return SessionStatus(
            open=False, label="closed", message=closed_msg,
            time_et=stamp, in_preferred=False,
        )
    if t < dtime(10, 0):
        return SessionStatus(
            open=True, label="opening",
            message="Wait for opening volatility to settle",
            time_et=stamp, in_preferred=False,
        )
    window = f"{pref.strftime('%H:%M')}–{close.strftime('%H:%M')} ET"
    if t < pref:
        return SessionStatus(
            open=True, label="rth",
            message=f"Open, outside the preferred {window} window",
            time_et=stamp, in_preferred=False,
        )
    return SessionStatus(
        open=True, label="preferred",
        message=f"In the preferred {window} window",
        time_et=stamp, in_preferred=True,
    )


def events_within(
    today: date | None = None,
    sessions: int = 2,
    calendar: list[dict] | None = None,
) -> list[dict]:
    """Events in the next ``sessions`` trading sessions.

    ``calendar`` is a list of ``{name, date}`` (a date or YYYY-MM-DD).
    There is no live event feed in this app; callers that have one pass it
    in. An empty calendar yields an empty list.
    """
    if not calendar:
        return []
    if today is None:
        today = clock.us_date()
    # trading-session horizon (hub: NYSE trading days, holidays skipped)
    end = today
    for _ in range(sessions):
        end = nyse.next_trading_day(end)
    out = []
    for ev in calendar:
        raw = ev.get("date")
        if raw is None:
            continue
        if isinstance(raw, datetime):
            d = raw.date()
        elif isinstance(raw, date):
            d = raw
        else:
            d = datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
        if today <= d <= end:
            item = dict(ev)
            item["date"] = d
            item["days"] = (d - today).days
            out.append(item)
    return out


def _structure_kind(st: Structure | None) -> tuple[str | None, str | None, str | None]:
    if st is None:
        return None, None, None
    if hasattr(st, "kind_label") and hasattr(st, "strategy"):
        # Candidate from strategies.py (Put BWB, calendars/diagonals).
        return st.kind_label, st.short_name, st.notation
    is_bwb = abs(st.skip) >= 0.51
    ck = getattr(st, "call_kind", "diagonal")
    if ck == "short_vertical":
        kind = KIND_BWB_SMSF_VERT if is_bwb else KIND_BALANCED_SMSF_VERT
    elif ck == "debit_spread":
        kind = KIND_BWB_SMSF_DEBIT if is_bwb else KIND_BALANCED_SMSF_DEBIT
    elif ck == "put_calendar":
        kind = KIND_BWB_SMSF_PUT_CAL if is_bwb else KIND_BALANCED_SMSF_PUT_CAL
    elif ck == "put_diagonal":
        kind = KIND_BWB_SMSF_PUT_DIAG if is_bwb else KIND_BALANCED_SMSF_PUT_DIAG
    else:
        kind = KIND_BWB if is_bwb else KIND_BALANCED
    skip_bit = "balanced" if not is_bwb else f"BWB −{int(round(st.skip))}pt"
    if ck in ("put_calendar", "put_diagonal"):
        name = f"{st.front_dte}/{st.back_dte} DTE {skip_bit}"
    elif getattr(st, "account_mode", "MGN") == "SMSF" or st.front_exp == st.back_exp:
        name = f"{st.front_dte} DTE {skip_bit}"
    else:
        name = f"{st.front_dte}/{st.back_dte} DTE {skip_bit}"
    return kind, name, compact_notation(st)


def _regime_chip(reg: Regime | None) -> tuple[str, str]:
    """Return (Calm|Elevated|Stress, chip text)."""
    if reg is None:
        return "Calm", "Regime n/a"
    n = reg.n_on
    if reg.strong_cluster:
        level = "Stress"
    elif reg.cluster:
        level = "Elevated"
    else:
        level = "Calm"
    return level, f"{level} — {n} signal{'s' if n != 1 else ''} on"


def todays_verdict(
    *,
    pick: Structure | None,
    recommendation: dict | None = None,
    regime: Regime | None = None,
    session: SessionStatus | None = None,
    data_quality: str | None = None,
    quotes_ok: bool | None = None,
    events: list[dict] | None = None,
    mode: str = "DEMO",
    now: datetime | None = None,
    settings: dict | None = None,
) -> Verdict:
    """Decide Yes / Marginal / No and name the better structure.

    Yes — enter, only when all of these hold:
      - the pick is tagged FAVORED (the actual SYM/BWB rule, not a candidate
        tag or a high score alone) and theta / calendar IV are acceptable
        (``recommendation['fit']``);
      - the US cash session is in the 14:30–16:00 ET window;
      - quotes are usable *and live* (TWS live marks). DEMO, frozen, model,
        delayed or mixed prices always cap the verdict at Marginal — this
        cannot be bypassed in MGN or SMSF mode;
      - no event in the next 1–2 sessions;
      - not a strong (3+ independent signal) big-move cluster.

    Marginal — wait / size down, when the structure would otherwise be
    favoured but the clock, quote source, a nearby event, or a stress
    cluster argues for waiting or sizing down.

    No — skip, when the entry rule is not met, quotes are unusable, or
    nothing could be built.
    """
    sess = session if session is not None else session_status(now)
    rec = recommendation or {}
    favored = bool(rec.get("fit"))
    if not favored and pick is not None:
        # Be robust if a caller didn't run recommend().
        tag = (pick.regime_tag or "")
        favored = "FAVORED" in tag.upper()

    dq = data_quality or (pick.data_quality if pick is not None else "Model")
    ok = pick.quotes_ok if (quotes_ok is None and pick is not None) else (
        True if quotes_ok is None else bool(quotes_ok)
    )
    kind, name, legs = _structure_kind(pick)
    pick_id = pick.id if pick is not None else None
    nearby = list(events or [])

    chips: list[str] = []
    reasons: list[str] = []

    # --- chips we almost always want (trim to 2–3 at the end) ---
    regime_level, regime_chip = _regime_chip(regime)
    is_candidate = pick is not None and hasattr(pick, "verdict_chips")
    if is_candidate:
        chips.extend(pick.verdict_chips)
    elif pick is not None:
        debit = pick.debit_pct_width
        if debit <= 8.2:
            debit_chip = f"Fly debit {debit:.1f}% of width (cheap)"
        elif debit > 8.5:
            debit_chip = f"Fly debit {debit:.1f}% of width (expensive)"
        else:
            debit_chip = f"Fly debit {debit:.1f}% of width"
        chips.append(debit_chip)
        if regime is not None and regime.vix3m == regime.vix3m:
            v = regime.vix3m
            if v >= 19.0:
                chips.append(f"VIX3M {v:.1f} (high band — favours balanced)")
            elif v < 21.0:
                chips.append(f"VIX3M {v:.1f} (moderate — BWB if the fly is expensive)")
            else:
                chips.append(f"VIX3M {v:.1f}")
    chips.append(regime_chip)
    chips.append(sess.message)

    if nearby:
        ev = nearby[0]
        when = "today" if ev.get("days", 1) == 0 else (
            "tomorrow" if ev.get("days") == 1 else f"in {ev.get('days')} days"
        )
        ev_chip = f"Event: {ev.get('name', 'macro')} {when}"
        chips.append(ev_chip)
        reasons.append(ev_chip + " — size down or wait until it is through.")

    live_mode = (mode or "").upper().startswith("LIVE")
    if live_mode:
        if dq in {"Frozen", "Mixed", "Model"}:
            q_chip = f"{dq} quotes drive this verdict — re-check with live data"
            chips.append(q_chip)
            reasons.append(q_chip)
        elif dq == "Live":
            chips.append("Live quotes")
    else:
        if dq == "Model":
            chips.append("DEMO — model prices, not live quotes")
        else:
            chips.append(f"{dq} prices")

    if not ok:
        chips.append("Quotes unusable — wide or stale bid/ask")

    # --- decision --------------------------------------------------------
    decision = DECISION_NO

    def _yes_clock_ok() -> bool:
        return sess.label == "preferred"

    # Only live TWS quotes can produce Yes. DEMO, Frozen, Model, Delayed
    # and Mixed always cap at Marginal. This applies in MGN and SMSF alike
    # — account mode is not a bypass.
    live_quotes = bool(live_mode) and str(dq) == "Live"
    quotes_block_yes = (not ok) or (not live_quotes)
    event_block_yes = bool(nearby)
    stress = bool(regime is not None and regime.strong_cluster)

    if pick is None:
        decision = DECISION_NO
        reasons.insert(0, "No structure could be built from the current chain.")
        kind = name = legs = pick_id = None
    elif not ok:
        decision = DECISION_NO
        reasons.insert(0, "Quotes are unusable (wide spread, mid below intrinsic, or a failed IV). Do not enter on this scan.")
    elif not favored:
        decision = DECISION_NO
        reasons.insert(
            0,
            pick.not_met_reason if is_candidate else (
                "The entry heuristic is not met (the balanced fly is not cheap "
                "in a high-VIX3M band, and the broken wing is not favoured by "
                "an expensive symmetrical debit in a moderate band)."
            ),
        )
    else:
        # Favoured by the actual rule.
        if not _yes_clock_ok() or quotes_block_yes or event_block_yes or stress:
            decision = DECISION_MARGINAL
            if sess.label == "closed":
                reasons.insert(0, sess.message)
            elif sess.label == "opening":
                reasons.insert(0, sess.message)
            elif sess.label == "rth":
                reasons.insert(0, sess.message + " — wait for 14:30 ET, or treat as a smaller size.")
            if quotes_block_yes:
                if not live_mode:
                    reasons.insert(
                        0,
                        "DEMO uses model prices, not live quotes — the verdict "
                        "is capped at Marginal. Only live TWS quotes in the "
                        "14:30–16:00 ET window can be Yes.",
                    )
                else:
                    reasons.append(
                        f"Marks are {dq.lower()}, not live — do not size a full entry on them."
                    )
            if event_block_yes:
                reasons.append("A known event is within 1–2 sessions.")
            if stress:
                reasons.append(
                    "A strong big-move cluster is on. If you still enter, size down"
                    + (" and keep the risk defined." if is_candidate else
                       " and stay with a defined-risk medium-long balanced fly.")
                )
        else:
            decision = DECISION_YES
            reasons.insert(
                0,
                f"The entry heuristic favours the {kind} ({name}) in the "
                f"preferred 14:30–16:00 ET window, with usable {dq.lower()} quotes.",
            )

    def _rank(c: str) -> int:
        cl = c.lower()
        if "market closed" in cl or "opening volatility" in cl or "frozen data" in cl:
            return 0
        if "event:" in cl:
            return 1
        if (
            "unusable" in cl or "frozen" in cl or "model prices" in cl
            or "demo" in cl or "drive this verdict" in cl
        ):
            return 2
        if "outside the preferred" in cl or "preferred 14:30" in cl:
            return 3
        if "debit" in cl or cl.startswith("conditions"):
            return 4
        if "vix3m" in cl:
            return 5
        if cl.startswith("calm") or cl.startswith("elevated") or cl.startswith("stress"):
            return 6
        return 7

    slim, seen = [], set()
    for c in sorted(chips, key=_rank):
        if c in seen:
            continue
        seen.add(c)
        slim.append(c)
        if len(slim) == 3:
            break

    # For Yes / Marginal, always name the structure. For No, still name it
    # so he can see what was looked at, but the decision is skip.
    return Verdict(
        decision=decision,
        label=LABELS[decision],
        structure_kind=kind,
        structure_name=name,
        pick_id=pick_id,
        legs=legs,
        chips=slim[:3],
        reasons=reasons + [r for r in (rec.get("reasons") or []) if r][:4],
        session=sess,
        data_quality=dq,
        quotes_ok=ok,
        heuristic_note=HEURISTIC_NOTE,
        favored=favored,
    )
