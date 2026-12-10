# Index structures: backtest check, new backtests, filters and score weights (4 Dec 2026)

Code and raw output: `research/index_bt/` (run from `backend/`, e.g. `python ../research/index_bt/run_structures.py`).
Everything here is a **model replay** (Black-76 on the CBOE VIX curve with the skew fitted on your ONE fills), not real fills,
except section 2, which checks that model against 36 days of real recorded TWS quotes.
Entries: every Friday, Oct 2009 to Oct 2026 (about 850 per structure). Returns are % of max loss after costs.
"Out of sample" means: anything chosen (cut points, which side is bad, weights) was chosen on 2009-2017 entries only and
then scored on 2018-2026 entries. Uncertainty uses whole calendar quarters resampled, because overlapping trades are not independent.

## 1. The existing A14 / TimeEdge backtest (`review/backtest.py`)

| Check | Finding |
|---|---|
| Look-ahead | None found in the code. Readings use closes up to the entry day; seasonality uses earlier years only; cost scaling by today's index level is a unit change, not a signal. Same-close fills are slightly optimistic: filling the next session cuts A14 SPX 45 from +0.13% to −0.79% a trade. |
| Thresholds chosen on the full sample | The 0.90 VIX/VIX3M line was picked looking at all years. Split test: it still separates winners from losers in 2018-2026 (A14 SPX 45: +0.59% passing vs −2.51% failing; RUT 60: +1.14% vs −3.07%). It holds. |
| Size of the edge | Ungated, A14 is about break-even: SPX 45 +0.13% a trade (95% range −1.3 to +1.5), RUT 60 +0.37% (−0.9 to +1.6). 2018-2026 alone is negative for both. 21 DTE A14 loses (−0.9%). |
| Costs | The edge is about the size of the costs. With no costs SPX 45 makes +1.95% a trade; at the assumed $25 a combo a side +0.13%; at double slippage −1.57%. Real fill quality decides whether ungated A14 makes money. |
| Pricing assumptions | ±5% on the ATM vol level moves SPX 45 between −0.39% and +0.81% a trade. Skew slope ±20% matters little. |
| Sample size | ~850 entries, but 45-day trades entered weekly overlap about 6 deep: think ~150 independent trades. Hence the wide ranges above. |
| Overfitting | The exit grid (6 targets x 6 stops) and the shape were tuned on the same data the results are shown on. Treat the best grid cell as optimistic. |

## 2. Is the pricing model right? (new: checked against real quotes)

36 recorded days (options-desk recorder, 9 Oct to 3 Dec 2026, SPX and RUT, including the October-November vol spike).
For each structure opened on each recorded day: model price vs quote mids at entry, and model P&L vs quoted P&L on every later recorded day.

| Structure | Entry price error (% of max loss) | P&L drift vs quotes | Daily P&L moves track quotes (correlation) |
|---|---|---|---|
| A14 SPX 45 | +0.5% | −0.7% | 0.95 |
| A14 RUT 60 | +1.2% | +1.7% | 0.80 |
| F49 SPX | +3.1% | +0.9% | 0.95 |
| Put BWB SPX 60 / 90 | +5.8% / 0% | 0% / −1% | 0.97 / 0.99 |
| Fly + call diagonal SPX 60 | +1.1% | +3.3% | 0.90 |
| TimeEdge put calendar 15/22 | +11.5% | +1.5% (mean +6.6%) | 0.79 |
| Put calendar SPX 45/75 | **+23 to +33%** | +6 to +7% | **0.5** |
| Call calendar SPX 45/75 | −8% | +2% | 0.86 |

**Single-expiry put shapes (A14, F49, put BWB) are priced well: their backtests can be trusted as model evidence.**
**Two-expiry structures are not:** the model's vol beyond 30 days is 4-9% too high against real ATM quotes (VIX3M/VIX6M carry more
wing premium than ATM options), so it overprices put calendar debits by a quarter to a third of the risk and shows calendar P&L
better than the quotes did. A tenor correction (`engine.term_fix`, fitted on these 36 days only) shrinks but does not remove the
error, and it flips the 130-day fly + diagonal from break-even to −7.6% a trade. So the calendar, call calendar and fly + diagonal
numbers below are **not usable as evidence** until there are more recorded days.

## 3. New backtests (structures that had none)

Pre-declared exit rule per structure (set before looking at results). Model as built; "corrected" = with the tenor correction.

| Structure | Rule | Avg a trade | 2009-17 | 2018-26 | Corrected | Trust |
|---|---|---|---|---|---|---|
| F49 SPX | +7% target, out on a close below the shorts, 14 DTE | +0.55% | +1.32% | −0.17% | +0.03% | model ok |
| F49 RUT | same | +0.85% | +1.51% | +0.24% | +0.21% | model ok |
| Put BWB SPX 60 (−30d short, 75 up, 25 skip) | +10% target, 21 DTE | +1.03% | +2.00% | +0.13% | +0.18% | model ok |
| Put BWB SPX 90 | same | +2.55% | +3.72% | +1.45% | +1.64% | model ok; 5% worst trades lose −45% or more |
| Put BWB RUT 60 | same | −0.02% | +2.03% | −1.93% | −0.79% | model ok |
| Fly + call diagonal SPX 130 (the 130-day) | +10% target, out at 60 DTE | +0.06% | +0.55% | −0.39% | −7.56% | **not reliable** |
| Fly + call diagonal SPX 60 | +10%, 21 DTE | +4.91% | +6.51% | +3.42% | +4.93% | **not reliable** |
| Put calendar SPX 45/75, −40d / ATM | +15% / −25% of debit, out at 14 DTE | +1.5% / +4.0% | | | 0.0% / +2.5% | **not reliable** |
| Call calendar SPX 45/75, +30d | same | +4.75% | +5.37% | +4.16% | +3.96% | **not reliable** |

Your own record for the 130/160 and 160/190 fly + call calendar (ONE/OptionStrat "Allantis" exports, Aug 2025 to Jun 2026):
55 trades, 87% winners, about +7% a trade over ~44 days. Real fills, but one mostly calm, rising market: it says the structure works
in that regime, not across regimes.

**Plain reading:** none of the single-expiry put structures has a reliable edge on its own after costs since 2018. They earn when the
term-structure gates pass (section 4).

## 4. Filters (out of sample)

Readings tested: VIX, VIX/VIX3M, VIX9D/VIX, VVIX, SKEW, VIX 1-year percentile, SPX vs 200-day and 20-day averages, IV minus realised,
seasonality, and new: HYG/IEF credit (20-day change, vs its 50-day average) and MOVE bond vol (level, 1-year percentile, 20-day change, MOVE/VIX).

What **holds** out of sample for the trusted structures:

| Filter | A14 SPX 45 | A14 RUT 60 | F49 / put BWB |
|---|---|---|---|
| VIX/VIX3M ≥ ~0.90: skip | holds (corrected model) | holds (both models) | no clear effect |
| VIX9D/VIX ≥ ~0.96: skip | holds (both models) | right side, not significant | F49: weak |
| SKEW < ~122: skip | holds (both models) | holds (as built) | no effect |
| Both term-structure gates together | 2018-26: +1.27% vs −0.88% ungated | +1.60% vs −0.62% | F49 SPX +0.37% vs −0.17%; BWB 60 +0.79% vs +0.13% |

**HYG/IEF and MOVE: rejected.** On A14 they point the right way (credit weakening, bond vol high = worse) but never clear the
out-of-sample bar, and once the two term-structure gates are applied they add nothing (all 30 incremental tests on the
trusted structures fail, under both models). The 2 "holds" among all 48 incremental tests are on the untrusted calendar/fly models and are what chance gives.
They are the same stress the VIX curve already sees, one step removed.

Suggested: keep VIX/VIX3M < 0.90 as the A14 gate; add **VIX9D/VIX < 0.96** as an A14 gate (validated on model); add **SKEW below ~122**
as an amber A14 check (holds out of sample, no clear mechanism, so a warning not a block).

## 5. Index score weights (`index/board.py`)

Each backtested entry was given the board's five parts the board's way at entry (edge and P(profit) from a lognormal at the 20-day
realised vol; theta ÷ max loss; history = the same structure's replay in the same VIX/VIX3M band using only trades already closed;
fit = the two term-structure gates). Outcome: realised return per day held.

Rank correlation with the outcome, across the candidates of each Friday (what the board does), 2009-17 / 2018-26:

| Part | Single-expiry puts | All structures |
|---|---|---|
| Edge (expected P&L/day) | +0.10 / +0.06 | +0.16 / +0.14 |
| P(profit) | **−0.19 / −0.17** | **−0.19 / −0.11** |
| Theta ÷ max loss | **+0.27 / +0.21** | **+0.39 / +0.32** |
| History in today's band | +0.07 / +0.10 | +0.32 / +0.30 |
| Fit (gates) | same for every candidate on a day: matters for *whether* to trade, not which | |

Over time within each structure, no part predicts much (all below ±0.2), except fit, which is positive in 2018-26 for A14 RUT and F49.

**Proposed weights: edge 15, P(profit) 0, theta 30, history 35, fit 20** (same for every family: the evidence doesn't support different
weights per family). Out of sample (2018-26) the ranking correlation rises from +0.09 to +0.21 (single-expiry) and from +0.25 to +0.31
(all); with the corrected model from +0.03 to +0.17. P(profit) gets nothing because high-P(profit) shapes earn less per day and lose
more when they lose.

Two cautions for the board:
- A better-ranked list is not a better #1. In 2018-26 the top-scored single-expiry trade did no better than the average candidate
  under any weighting. The gates (section 4) decide whether to trade at all; the score orders the shortlist.
- "History" is a model replay, checked against quotes for single-expiry put shapes only. Label it "model, checked" rather than
  "validated", and don't add replay history for calendars or the fly + diagonal until the model prices them (section 2).

## 6. Guardrails by family (10 Dec 2026, Grok's spec on PR 87)

Same model replay (Friday entries 2009-26, `research/index_bt/band_check.py`, output in `results/bands.txt`, desk.db to 22 Oct 2026).
Average return a trade by VIX/VIX3M at entry, as built / with the tenor correction, and 2018-26 (as built):

| Family | < 0.90 | 0.90-0.95 | 0.95-1.00 | >= 1.00 | Rule now |
|---|---|---|---|---|---|
| A14 SPX 45 | +1.15 / +0.49 | **-1.75 / -3.04** | **-3.02 / -3.37** | -2.85 / -4.65 | block at 0.90 (unchanged) |
| A14 RUT 60 | +2.52 / +1.86 | **-1.30 / -2.46** | **-2.84 / -3.45** | -3.82 / -2.02 | block at 0.90 (unchanged) |
| Put calendar SPX ATM | +7.63 / +5.91 | -0.37 / -1.72 | -3.89 / -4.61 | -3.93 / -5.49 | block at 0.90 (unchanged; model not reliable) |
| F49 SPX | +1.10 / +0.50 | -0.36 / -0.66 | -0.09 / -0.32 | +0.84 / +0.37 (2018-26 -3.57) | amber + one size down 0.90-1.00, block at 1.00 |
| F49 RUT | +1.00 / +0.36 | +0.64 / -0.22 | -0.29 / -0.66 | +1.67 / +1.23 | same |
| Put BWB SPX 60 | +1.44 / +0.46 | +0.62 / -0.10 | +0.24 / -0.20 | +2.21 / +1.86 | same |
| Put BWB SPX 90 | +2.01 / +0.97 | +3.51 / +2.52 | +5.13 / +4.57 | +3.00 / +2.51 | same (does better in the band) |
| Fly + call diag SPX 60 | +7.16 / +7.28 | +4.84 / +4.84 | -1.87 / -2.79 | -5.04 / -4.47 | same (model not reliable) |

Reading: A14 and calendars lose in the 0.90-1.00 band under both models, so their gate stays. F49, put BWB and the fly + diagonal
have no edge there but do not lose either (tails no worse than under 0.90), so blocking them was too blunt: they are now amber
with one size step down (never below quarter size) and blocked only in backwardation.

SPX below its 200-day once both term-structure gates pass: A14 SPX +2.10% (n=21), A14 RUT +0.81%, F49 SPX +1.10%: the
gates already catch the bad below-200 cases for these; put BWB SPX 60 -8.4% (n=21, thin). So the readiness size is now graded
(< 17% Full, < 23% three-quarter, < 30% half, **30-36% quarter**, 36%+ stand aside, heuristic); a non-sit-out Stand aside stops
only A14 and F49 in the Session Check, and VIX 40+ / the HYG crash still stand everything aside. Every gate and the size call say
what level clears them ("VIX <= ~19.9 at VIX3M 22.08", "SPX >= ~7,373"). VIX/VIX3M and VIX9D/VIX now come from one source per
ratio (both live with the chain, else both last closes). Not done: the optional +-1% hysteresis on the 200-day condition.

## What would make this stronger
- Keep the recorder running: ~6 months of daily quotes would let the two-expiry model be fixed and checked properly.
- Real fill slippage on your BWBs (TWS fills vs mid at the time) would settle whether ungated A14 is positive.
