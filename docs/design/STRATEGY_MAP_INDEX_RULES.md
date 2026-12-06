# Index strategy map: rules audit and placement (7 Dec 2026, Grok)

Axes: x = VIX/VIX3M, y = VIX9D/VIX. Every structure is rated by the code the Rule cards run. Leg reasoning is used
only where the rules say nothing about an axis, and it can add a caution but never turn a rule pass into a fail.

| Structure | Hub rules (go / skip) | Legs and greeks | Leg-based regime reasoning | Placement |
|---|---|---|---|---|
| A14 put BWB | board `TS_MAX` VIX/VIX3M < 0.90; board `FRONT_MAX` VIX9D/VIX < 0.96 (backtest 2009-26, out of sample); SKEW < 122 amber only | +1/−2/+1 put BWB, one expiry; θ+ vega− Γ− Δ+ | rules cover both axes | x < 0.90, y < 0.96 (rule, solid ring) |
| F49 put fly | board `TS_MAX` < 0.90 | +1/−2/+1 balanced put fly; θ+ vega− Γ− Δ≈0 | short-gamma body: front inversion = a fast week through the body | x < 0.90 (rule), y < 1.00 (heuristic, dashed) |
| Put BWB (FLY) | board `TS_MAX`; FLY `bwb_conditions`: VIX 15–30, VIX ≥ RV10, SPX ≥ −10% vs 200-day, no 3+ cluster, shorts rich vs wings (chain); FLY verdict | long put, 2× ~25–30Δ shorts, cheaper lower wing; θ+ vega− Γ− Δ+ | fixed tail below the skip: front inversion is the gap risk it can't hedge | x < 0.90 (rule), y < 1.00 (heuristic) |
| Fly + call diagonal (FLY) | board `TS_MAX`; FLY `score_structure`/`apply_sym_vs_bwb_tag`: balanced when debit ≤ 8.2% of wing and VIX3M ≥ 19, BWB when the balanced fly > 8.5% and VIX3M < 21; FLY verdict (Yes only with live quotes in 14:30–16:00 ET; a 3+ cluster caps it at Marginal) | put fly + short front call / long back call; θ+ vega≈0 Γ− Δ≈0 | short-gamma core, the back call is an upside vega hedge; front stress hurts the core more than the hedge pays | x < 0.90 (rule), y < 1.00 (heuristic) |
| Put calendar (FLY) | board `TS_MAX` (stricter than FLY's contango < 1.0); FLY `calendar_conditions`: VIX 11–22, VIX/VIX3M < 1.0, no event in 7 days, no cluster and SPX ≥ −5% vs 200-day; FLY verdict | short front put, long later put; θ+ vega+ (back) Γ− Δ≈0/− | long back-month vega + short front gamma: contango, a calm front, a flat-to-slightly-down drift | x < 0.90 (rule), y < 1.00 (heuristic) |
| Call calendar (FLY) | as the put calendar; not allowed in SMSF (FLY `allowed_strategies`, IBKR cash-index rule) | short front call, long later call; θ+ vega+ (back) Γ− Δ≈0/+ | likes a slow grind up with low front IV; front stress comes with sell-offs that strand the call spread | x < 0.90 (rule), y < 1.00 (heuristic); 🔒 in SMSF |

State per structure: **fit** (every rule passes and FLY's verdict is Yes), **wait** (rules pass, FLY says
Marginal: outside 14:30–16:00 ET, model or delayed prices, an event within 1–2 sessions for the BWB/calendars, or a 3+ cluster),
**skip** (any rule fails, or FLY says No), **missing** (a rule has no data). The Rule card's verdict is the last
word, so the map can't show "fits" where the card says skip.

SMSF: only the call calendar is locked. The fly + call diagonal stays: in SMSF, FLY swaps the call diagonal for a
short call vertical, a call debit spread or a put calendar/diagonal. #73 locked it, which was wrong.
