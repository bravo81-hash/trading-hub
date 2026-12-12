> **Status (12 Dec 2026, Bhavik):** Step 2 approved for **Jade Lizard (Stocks) only**, built in the PR that added this file.
> **SPX 111: checked 12 Dec, not recommended (see the next section).** Before that it was ON HOLD, not approved for Step 2. Its far-OTM put is naked and every number below is model-priced.
> Before any build it needs (1) a check of the model's 111 credits and marks against real SPX option quotes, and
> (2) crash-stress sizing (a −20% SPX move, not Reg-T margin). Big Lizard, Tom King weekly PMCC, Carl Allen 21 DTE BWB
> and 112 are rejected as below. Report written by Gemini (Step 1), committed as received apart from this note.
> Gemini's file:line pointers were checked on 12 Dec: `options_structures.py` jade at 663, big_lizard at 757, short_mode
> at 932 (not 922), and the shared gates live in `trading_hub/snapshot.py` + `index/board.py` (`TS_MAX`, `FRONT_MAX`).

## SPX 111: real-quote check and crash sizing (Claude, 12 Dec 2026)

Script `research/index_bt/check_111.py`, output `results/check_111.txt` and `check_111_fix.txt`. Data: options-desk's
recorded TWS SPX quotes, 41 days (9 Oct to 10 Dec 2026, 15:40 ET), Gemini's shape (long ~30 delta put, short 50 points
below, short ~12 delta put). Legs priced from each day's quoted smile, because the recorder keeps only some strikes.

| | 45 DTE | 60 DTE |
|---|---|---|
| Entries checked | 19 | 25 |
| 12-delta put: model IV / quoted IV | 1.02 | 1.01 |
| Entry credit: model / quotes (median) | 26.1 / 22.4 pts (**model +23%**) | 32.9 / 27.6 pts (**model +17%**) |
| Entry error, % of Reg-T margin | −0.64% | −0.68% |
| P&L drift vs quotes afterwards | −0.01% | +0.01% |
| Daily P&L changes, correlation with quotes | 0.97 | 0.97 |
| With `term_fix`: credit model / quotes | 0.98 | 0.93 |

- **Prices:** the naked put's vol is right, but the model's whole-trade credit is about a fifth too rich. On Reg-T margin
  that's about 0.65% a trade, which is about half of Gemini's gated `raw` edge (+1.39%). The `term_fix` run prices the
  credit about right, so its result is the honest one: **+0.74% a trade, 95% CI −0.44 to +1.52, 2018–26 only +0.13%.**
  After entry the model tracks quotes well (0.97 correlation, no drift).
- **Crash sizing:** a −20% SPX gap costs **$25k to $49k a lot** from intrinsic value alone (more with the vol jump
  before expiry), against about $63k to $67k Reg-T margin. To keep one lot's crash loss within a 10%-of-NAV stress cap,
  MGN needs **about $250k to $500k NAV per lot**.
- **Caveat:** these are 41 days from one regime (Oct–Dec 2026), the same days the `term_fix` was fitted on.

**Verdict: don't build SPX 111.** Once the credit is priced honestly, the edge isn't distinguishable from zero in 2018–26,
and the tail needs a large account per lot. Look again only if more recorded days (2027) show the `term_fix` edge holding.

# New strategies evaluation: Step 1 backtests (12 Dec 2026)

Status: **Step 1 research only — no UI, rule, or staging code changed.** Review verdicts before any Step 2 build begins.

## Methodology & data boundaries

- **Engine & sources reused (zero new price sources added):**
  - **Index options:** `backend/trading_hub/review/backtest.py` and `research/index_bt/engine.py` (Black-76 on the CBOE `VIX9D..VIX1Y` total-variance curve with the SPX put skew fitted on your ONE fills, sticky moneyness, after costs). Data pulled via the hub's existing `sources/cboe.py` and `sources/yfinance_src.py` (`2009-10-01` to `2026-12-11`, 4,319 trading days).
  - **Model trust boundary (`docs/research/INDEX_BACKTESTS.md` §2):** Single-expiry SPX put structures are validated against 36 days of recorded TWS quotes (0.95–0.99 daily P&L correlation; ATM vol error <1% at 19–27 DTE, +4–5% at 38–53 DTE). **Call-side skew above spot is flat-extrapolated** (fitted on puts only), and **two-expiry structures are unreliable** (4–9 vol pts off beyond 30 DTE). Every index result is shown both as-built (`raw`) and with the `engine.term_fix` tenor-correction sensitivity (`fix`).
  - **Missing data (stopped rather than invented):** The hub has **no historical single-stock or ETF option chains** (no stock IV skew/bid-ask history) and **no `/ES` futures option history**. Strategies requiring those data are stopped on those underlyings rather than fabricating option prices.
- **Metrics:** Returns are % of allocated capital/max risk after costs (`COMM = $1.36/leg`, `SLIP = $0.25/combo` scaled to spot). 95% confidence intervals use quarter-block bootstrap (`research/index_bt/common.py`) to account for overlapping trades. Portfolio max drawdown (`Max DD`) and annualized ROC (`Ann ROC`) assume equal capital tranches (`1/4` per trade for 45–60 DTE weekly/A14 strategies; `1/3` per trade for 21 DTE 3-tranche strategies).
- **Hub shared gates ("one verdict", PR #92):** `VIX/VIX3M < 0.90` and `VIX9D/VIX < 0.96`.

---

## Executive summary & verdicts

| # | Strategy | Data tested | Closest hub strategy | Verdict | Core reason |
|---|---|---|---|---|---|
| 1 | **Jade Lizard** | Missing for stocks; SPX 45D model proxy (+ prior 4/7/10D SPX) | `stocks/options_structures.py:jade` (already built), SPX PCS, A14 | **ADD WITH CHANGES** | Already built in Stocks (heuristic). SPX 45D proxy shows real DD reduction vs PCS (`-36.8%` vs `-64.9%`, `+3.58%`/trade gated), but call skew is extrapolated and single-stock history is missing. Wire existing stock `jade` into `snapshot.py` gates, add 39–60 DTE option & `playbooks.yaml` entry; do **not** add to Index. |
| 2 | **Big Lizard** | Missing for stocks; SPX 50D model proxy | `stocks/options_structures.py:big_lizard` (already built, marked "Not recommended"), Jade Lizard | **REJECT** | ATM short straddle carries severe crash/bear-market risk (`-147.3%` max DD, `-100%` worst trades, `-28.3%`/trade in 2022), 98% fail to hit 25% TP, and no room to roll call spread down. Keep existing warning card or leave out of build queue. |
| 3 | **Tom King weekly PMCC (8/21 EMA)** | **Stopped for options P&L** (no ETF/stock option history; two-expiry model unreliable); SPY/QQQ/GLD daily-bar regime check | `stocks/options_structures.py:itm_diag` (already has `short_mode()`), `diagonal` | **REJECT** | Cannot validate two-expiry options P&L with hub data. Daily-bar check (2010–2026) shows 8/21 EMA flips **21–23×/year** and `down` mode (where Tom King sells 60–70Δ ITM calls) precedes the **strongest 5-day snap-back rallies** (`+0.49%` SPY, `+0.50%` QQQ, 35% chance of >+2% rally). |
| 4 | **111 / 112 (Bear Trap)** | SPX 45D & 60D model replay; **stopped** for Equity 111 & `/ES` 112 (missing data) | A14 SPX 45, FLY Put BWB SPX 60 | **ADD WITH CHANGES** | **SPX 111 only (MGN margin account only)** behind shared hub gates (`+1.39%` raw / `+0.74%` fix, 95.2% win, `+2.15%` in 2022), sized by **-20% crash stress loss** (worst trade `-206%` of Reg-T margin in Feb 2020). **Reject 112** (2× tail risk for +20 bps) and **reject SMSF defined-risk 111** (protective wing erases 2018–26 edge to `0.00%`). |
| 5 | **Carl Allen 21-DTE red-day SPX Put BWB** | Full SPX 21D model replay (`2009–2026`, <1% vol error at 21D) | **A14 SPX 45** (direct clash), A14 SPX 21, F49 SPX | **REJECT** | Loses money as specified (`-0.16%`/trade, `-1.67%` in 2018–26, `-247.6%` max DD). **Clashes with A14's VIX/VIX3M < 0.90 gate on 60.2% of entries**, losing `-1.33%`/trade there (`-3.75%` in 2018–26). Even when gated, CI crosses zero (`[-2.51, +5.45]`), 2022 averages `-18.1%`/trade, and ann ROC (`+4.38%`) is under half of A14 (`+10.50%`). |

---

## Existing hub benchmarks (SPX, 2009–2026, model)

| Benchmark | Trades | Win % | Avg / trade [95% CI] | Avg Win / Loss | Worst | Held | Max DD | Ann ROC | 2009–17 / 2018–26 |
|---|---|---|---|---|---|---|---|---|---|
| A14 SPX 45 (ungated, −20% stop) | 854 | 73.7% | +0.04% [−1.28, +1.35] | +6.7% / −18.6% | −73.0% | 21.0d | −168.2% (4t) | +0.46% | +0.80 / −0.67 |
| A14 SPX 45 (gated, −20% stop) | 478 | 78.5% | +1.08% [−0.62, +2.49] | +6.5% / −18.7% | −50.3% | 20.4d | −78.1% (4t) | +7.67% | +1.59 / +0.61 |
| **A14 SPX 45 (hub live: gated, cond stop ≥0.95)** | **478** | **79.3%** | **+1.48% [−0.22, +2.83]** | **+6.7% / −18.4%** | **−50.3%** | **20.6d** | **−78.1% (4t)** | **+10.50%** | **+2.08 / +0.92** |
| A14 SPX 45 (hub live, `term_fix`) | 478 | 76.8% | +0.50% [−1.15, +1.94] | +6.3% / −18.7% | −53.2% | 21.6d | −102.1% (4t) | +3.55% | +1.26 / −0.21 |
| A14 SPX 21 (gated, −20% stop) | 478 | 67.6% | −0.59% [−2.11, +0.74] | +7.6% / −17.7% | −77.1% | 10.2d | −221.0% (3t) | −5.57% | −1.10 / −0.11 |
| F49 SPX 49 (gated, 7 DTE) | 479 | 82.9% | +1.45% [−0.15, +2.82] | +5.4% / −17.5% | −43.4% | 36.9d | −96.1% (4t) | +10.28% | +2.19 / +0.75 |
| FLY Put BWB SPX 60 (gated, +10%, 21 DTE) | 479 | 76.2% | +1.36% [−0.61, +3.19] | +6.3% / −14.4% | −102.2% | 38.2d | −97.7% (4t) | +9.66% | +2.12 / +0.65 |

---

## Strategy 1: Jade Lizard

**Playbook rules tested:** 45 DTE (playbook: 39–60 DTE), short ~25Δ put + 1-EM long put wing (defined-risk, matching `stocks/options_structures.py:jade`) + ~22Δ short call spread picked for zero upside risk (`credit ≥ call width`, call spread ≈ 33% of width). Exits: 50% of credit TP, 3× credit stop, 21 DTE time exit.

**Data limitation (STOP for single stocks):** The hub has **no historical single-stock option chains or skew**, so stock Jade Lizards cannot be backtested without inventing data. Below is the **SPX 45-DTE model proxy** (plus the hub's prior `research/index_bt/short_jade.py` 4/7/10-DTE SPX test from `VIDEO_REVIEW.md`). Note that `engine.py` flat-extrapolates call-side skew above spot, so call-spread credits are model-optimistic.

| Variant (SPX model proxy) | Trades | Win % | Avg / trade [95% CI] | Avg Win / Loss | Worst | Held | Max DD (4t) | Ann ROC | 2009–17 / 2018–26 |
|---|---|---|---|---|---|---|---|---|---|
| SPX Jade Lizard 45D (ungated) | 681 | 84.9% | +2.62% [+0.69, +4.26] | +7.3% / −23.8% | −73.7% | 21.3d | −68.9% | +26.20% | +3.63 / +1.79 |
| SPX Jade Lizard 45D (VIX 1Y pct > 50) | 274 | 83.6% | +1.48% [−1.83, +4.33] | +7.1% / −27.0% | −73.7% | 20.2d | −79.0% | +6.05% | +4.27 / −0.22 |
| **SPX Jade Lizard 45D (Hub gates)** | **380** | **85.8%** | **+3.58% [+1.94, +4.88]** | **+7.6% / −20.4%** | **−64.7%** | **21.7d** | **−36.8%** | **+20.16%** | **+4.00 / +3.28** |
| SPX Jade Lizard 45D (Hub gates, `term_fix`) | 328 | 84.5% | +3.13% [+1.35, +4.48] | +7.3% / −19.4% | −67.5% | 22.3d | −44.3% | +15.21% | +3.45 / +2.91 |
| *Closest benchmark:* SPX Put Credit Spread 45D (gated) | 479 | 83.7% | +2.15% [+0.40, +3.70] | +7.0% / −22.9% | −65.4% | 15.4d | −64.9% | +15.22% | +3.01 / +1.33 |
| *Closest benchmark:* SPX PCS 45D (gated, `term_fix`) | 479 | 82.7% | +1.92% [+0.12, +3.41] | +7.2% / −23.2% | −65.7% | 15.7d | −69.6% | +13.61% | +2.87 / +1.03 |
| *Prior test (`VIDEO_REVIEW.md`):* SPX Short Jade 7D (25% TP) | ~850 | 82.0% | −0.30% [−2.90, +2.00] | — | −103% (p5) | — | — | — | Break-even after costs |

**Comparison & findings:**
- Adding the zero-upside-risk call spread on top of a 45-DTE put credit spread **improved both avg return (`+3.58%` vs `+2.15%`) and max drawdown (`-36.8%` vs `-64.9%`)**, holding up in both halves (`+4.00%` / `+3.28%`) and under `term_fix` (`+3.13%`). In 2022, gated Jade averaged `-5.11%` (n=18) vs A14's `-1.06%`.
- Filtering by `VIX 1Y pct > 50` alone (without term-structure gates) **hurt** (`+1.48%`, 2018–26 `-0.22%`) because high VIX often coincides with backwardation. The hub's `VIX/VIX3M < 0.90` gate is far superior to raw IVR.
- **Already in the hub:** `stocks/options_structures.py:663` (`jade`) already builds defined-risk stock Jade Lizards with the 70/30 rule and 3× credit stop note, though it currently targets 24–45 DTE and has no `desk/playbooks.yaml` entry.

**Verdict: `ADD WITH CHANGES`**
- Do **not** add an Index SPX Jade Lizard (it duplicates short-downside exposure already carried by A14/F49, and call-side skew in `engine.py` is unvalidated).
- Keep Jade Lizard in **Stocks** where it already lives, with two small Step 2 changes: (1) plug its eligibility into the shared `snapshot.py` regime/term-structure gate (never raw IVR alone) and allow the 39–60 DTE window; (2) add a `jade` entry to `desk/playbooks.yaml` labelled `heuristic (no stock option history)`.

---

## Strategy 2: Big Lizard

**Playbook rules tested:** 50 DTE (playbook: 45–60 DTE), short ATM straddle + 1-EM long put wing (defined-risk, matching `stocks/options_structures.py:big_lizard`) + widest OTM long call with `credit ≥ call width` keeping a ≥10% upside profit floor. Exits: 25% of credit TP, 3× credit stop, 21 DTE time exit.

**Data limitation (STOP for single stocks):** Same as Jade Lizard — **no historical single-stock option chains** exist in the hub. Tested on the **SPX 50-DTE model proxy** below.

| Variant (SPX model proxy) | Trades | Win % | Avg / trade [95% CI] | Avg Win / Loss | Worst | Held | Max DD (4t) | Ann ROC | 2009–17 / 2018–26 |
|---|---|---|---|---|---|---|---|---|---|
| SPX Big Lizard 50D (ungated) | 854 | 79.9% | +5.52% [+2.12, +8.95] | +16.9% / −39.6% | −100.4% | 31.0d | −201.7% | +69.37% | +8.11 / +3.12 |
| SPX Big Lizard 50D (VIX 1Y pct > 50) | 357 | 81.2% | +4.85% [−0.63, +10.14] | +16.1% / −43.7% | −100.4% | 30.8d | −136.2% | +25.78% | +10.51 / +1.41 |
| SPX Big Lizard 50D (Hub gates) | 479 | 80.8% | +6.74% [+2.95, +9.97] | +17.4% / −38.2% | −100.0% | 31.1d | −147.3% | +47.78% | +9.48 / +4.16 |
| SPX Big Lizard 50D (Hub gates, `term_fix`) | 479 | 79.7% | +5.87% [+2.05, +9.17] | +17.1% / −38.2% | −100.1% | 31.1d | −155.2% | +41.64% | +8.65 / +3.26 |

**Comparison & why the headline return is misleading:**
- **98% of trades (470/479) never hit the 25% target** and held all the way to the 21 DTE exit. The structure is a net-long-delta short ATM straddle, so the 2009–2026 bull market (`SPX +573%`) flattered the mean while masking extreme downside convexity.
- **4× worse drawdown than Jade Lizard (`-147.3%` vs `-36.8%`) and ~2× worse than A14 (`-78.1%`)**, repeatedly printing **−93% to −100% full max losses** (`2020-02-14`, `2018-09-28`, `2010-04-23`, `2019-05-03`, `2022-04-08`) and averaging **`-28.27%` per trade in 2022** (vs `-5.11%` for Jade and `-1.06%` for A14).
- **Zero intra-cycle defense:** Because the short call is already ATM, there is no room to roll the call spread down when the underlying sells off.
- **Already in the hub:** `stocks/options_structures.py:757` already includes `big_lizard` as an extra Rich-IV card explicitly tagged `BIG_LIZARD_VERDICT = "Not recommended"`.

**Verdict: `REJECT`**
- Do not promote Big Lizard to a first-class strategy or add it to Index/Rule cards. Jade Lizard dominates it on risk-adjusted drawdown and defensibility.

---

## Strategy 3: Tom King weekly PMCC (8/21 EMA short-call selector)

**Playbook rules:** 12-month 80–90Δ LEAPS + 7 DTE short call whose strike shifts weekly by daily 8/21 EMA (`8 > 21` bull → 20–30Δ OTM; flat → ~50Δ ATM; `8 < 21` bear → 60–70Δ ITM) on liquid ETFs (`SPY`, `QQQ`, `GLD`) above their 200-day MA.

**Data limitation (STOP for options P&L backtest):**
1. **No historical ETF/single-stock option chains** exist in the hub (`SPY`, `QQQ`, `GLD`, or stocks).
2. **Two-expiry model pricing is unvalidated:** `INDEX_BACKTESTS.md §2` explicitly established that the hub's vol model overprices options beyond 30 DTE by **4–9 vol points** and flagged two-expiry structures as *"not usable as evidence"*.
3. **7-DTE short calls** sit below the hub's 11-DTE recorded-quote validation floor (`VIDEO_REVIEW.md`).
- Per Step 1 rules, we **stop** rather than fabricating synthetic LEAPS + 7-DTE option chains.

**What we CAN verify with existing hub data (daily bars 2010–2026 via `yfinance_src`, filtered to `Close > 200D MA`, matching `options_structures.py:short_mode` ±0.5% flat band):**

| Ticker (>200D MA) | Mode flips / yr | `up` (8 > 21) avg 5d ret / P(>+2%) | `flat` avg 5d ret / P(>+2%) | `down` (8 < 21) avg 5d ret / P(>+2%) |
|---|---|---|---|---|
| **SPY** (3,448d) | **22.6 / yr** | +0.19% / 7.8% (56.7% of days) | +0.22% / 15.3% (34.1%) | **+0.49% / 28.5%** (9.2%) |
| **QQQ** (3,439d) | **22.1 / yr** | +0.29% / 17.1% (61.0% of days) | +0.33% / 24.8% (27.0%) | **+0.50% / 34.7%** (12.0%) |
| **GLD** (2,476d) | **20.7 / yr** | +0.29% / 23.2% (49.9% of days) | +0.01% / 15.2% (38.3%) | **+0.42% / 19.5%** (11.8%) |

**Comparison with closest hub strategies (`itm_diag` and `diagonal`):**
- `stocks/options_structures.py:922–960` **already implements** `short_mode()` using the daily 8/21 EMA gap, and `VIDEO_REVIEW.md:47` notes that the 20–30Δ OTM uptrend short was already tested (2022–25) and dropped (`DYN_DEFAULT` keeps `up`/`flat` at `0.60–0.65Δ` ITM and `down` at `0.65–0.70Δ` ITM).
- The daily-bar check shows **why** the 8/21 EMA selector struggles on liquid ETFs above the 200D MA:
  1. **Severe whipsaw:** The signal flips **21–23 times per year** (nearly every second week), churning weekly rolls.
  2. **Wrong-way timing on pullbacks:** In an uptrend (`> 200D MA`), when 8 EMA dips below 21 EMA (`down` mode), SPY/QQQ/GLD are short-term oversold and deliver their **strongest 5-day snap-back rallies** (34.7% chance of a >+2% 5-day surge on QQQ, 28.5% on SPY). Selling a 60–70Δ ITM weekly call right there caps the rebound and triggers repeated upside roll friction.

**Verdict: `REJECT`**
- Missing/unreliable two-expiry option data prevents validating an options edge, and existing daily-bar evidence shows high whipsaw and adverse pullback timing. Keep the hub's existing `diagonal` (PMCC) and `itm_diag` (fixed ITM short) unchanged.

---

## Strategy 4: 111 / 112 (Bear Trap)

**Playbook rules tested (SPX single-expiry put structure):** 45–60 DTE, long 1× ~30Δ put / short 1× put (`50` SPX pts scaled to spot below) + short 1× (`111`) or 2× (`112`) far-OTM ~12Δ put, entered for a net credit. Exits: 50% of entry credit TP or 21 DTE time exit. Capital denominator: standard Reg-T naked-put margin (`max(15% S − OTM, 10% K) + credit` per naked put). Also tested a **defined-risk SMSF variant** adding a 4Δ long put tail wing.

**Data limitation:** **Stopped for Equity 111 (Suhib)** and **Futures `/ES` 112 (Murray)** — the hub has no historical single-stock or futures option chains. **SPX 111 and 112** are single-expiry put shapes and are fully testable on the hub's validated SPX model (`2009–2026`).

| Variant (SPX, 2009–2026, model) | Trades | Win % | Avg / trade [95% CI] | Avg Win / Loss | Worst | Held | Max DD (4t) | Ann ROC | 2009–17 / 2018–26 |
|---|---|---|---|---|---|---|---|---|---|
| SPX 111 60D (ungated, Reg-T) | 854 | 95.0% | +2.83% [+1.84, +3.73] | +3.9% / −17.4% | −206.3% | 19.5d | −94.7% | +35.55% | +2.68 / +2.97 |
| SPX 111 60D (VIX 1Y pct > 30, Reg-T) | 494 | 93.9% | +3.82% [+2.07, +5.43] | +5.4% / −20.1% | −206.3% | 20.1d | −94.7% | +28.15% | +4.29 / +3.46 |
| **SPX 111 60D (Hub gates, Reg-T)** | **479** | **95.2%** | **+1.39% [+0.30, +2.10]** | **+2.3% / −16.3%** | **−206.3%** | **19.7d** | **−51.6%** | **+9.88%** | **+1.64 / +1.16** |
| SPX 111 60D (Hub gates, Reg-T, `term_fix`) | 479 | 94.2% | +0.74% [−0.44, +1.52] | +1.9% / −17.4% | −211.1% | 19.6d | −79.3% | +5.21% | +1.38 / +0.13 |
| SPX 111 45D (Hub gates, Reg-T) | 479 | 93.9% | +0.96% [+0.25, +1.48] | +1.7% / −10.5% | −126.3% | 12.9d | −31.6% | +6.78% | +1.14 / +0.79 |
| SPX 112 60D (ungated, Reg-T) | 854 | 94.0% | +3.03% [+2.01, +3.93] | +4.3% / −16.3% | −207.3% | 20.4d | −95.8% | +38.13% | +2.89 / +3.16 |
| SPX 112 60D (Hub gates, Reg-T) | 479 | 93.7% | +1.61% [+0.51, +2.36] | +2.7% / −14.2% | −207.3% | 20.9d | −51.8% | +11.45% | +1.89 / +1.35 |
| SPX 112 60D (Hub gates, Reg-T, `term_fix`) | 479 | 93.1% | +0.93% [−0.21, +1.78] | +2.2% / −16.9% | −212.1% | 20.9d | −77.9% | +6.61% | +1.56 / +0.34 |
| SPX 111 Defined-Risk 60D (+4Δ wing, gated) | 277 | 98.2% | +0.35% [−0.52, +0.77] | +0.8% / −23.5% | −98.8% | 11.9d | −24.7% | +1.48% | +0.72 / −0.11 |
| SPX 111 Defined-Risk 60D (gated, `term_fix`) | 327 | 98.2% | +0.35% [−0.41, +0.75] | +0.8% / −21.6% | −99.2% | 11.6d | −24.8% | +1.75% | +0.66 / 0.00 |
| *Closest benchmark:* A14 SPX 45 (hub live) | 478 | 79.3% | +1.48% [−0.22, +2.83] | +6.7% / −18.4% | −50.3% | 20.6d | −78.1% | +10.50% | +2.08 / +0.92 |

**Comparison & tail-risk check:**
- **Positive edge on SPX 111 (gated):** Gated SPX 111 60D delivers `+1.39%`/trade (`[+0.30, +2.10]`), 95.2% win rate, `+9.88%` ann ROC, lower 4-tranche max DD than A14 (`-51.6%` vs `-78.1%`), and **made money in 2022 (`+2.15%`/trade vs A14's `-1.06%`)** because the embedded put debit spread cushions steady grind-downs.
- **The tail risk is extreme and real:** Because the far-OTM put is naked, a fast crash (`2020-02-14`) blew through both the trap and the 12Δ put for **`-206.3%` of initial Reg-T margin** (4× A14's `-50.3%` worst trade). Under `term_fix`, the 2018–26 avg thins to `+0.13%` (CI `[-0.44, +1.52]`).
- **112 vs 111:** Doubling the naked put (`112`) adds only `+0.22%` avg return while doubling dollar crash exposure (still `-207%` of doubled Reg-T margin). Not worth the extra tail risk.
- **SMSF defined-risk 111 fails:** Adding a 4Δ protective put wing collapses the edge to `+0.35%` (`0.00%` in 2018–26) while still suffering `-99%` wing losses.

**Verdict: `ADD WITH CHANGES`**
- **Build SPX 111 only (MGN margin account only)** — **reject 112**, **reject SMSF/defined-risk 111**, and **do not build Equity 111 or `/ES` 112** (missing data).
- Mandatory Step 2 guardrails: (1) plug into `snapshot.py` shared `VIX/VIX3M < 0.90` & `VIX9D/VIX < 0.96` gates (and `core/smsf.py` blocks it in SMSF); (2) size by **−20% crash stress loss** (not Reg-T margin) so a Feb-2020 event cannot breach account risk caps; (3) label as `model, undefined-risk`.

---

## Strategy 5: Carl Allen 21-DTE red-day SPX Put BWB (Head-to-Head vs A14)

**Playbook rules tested:** 21 DTE SPX 1:2:1 Put BWB with strict 2:1 wings (`25/50` pts scaled to spot), scrolled OTM until entry credit is 12–15% of the narrow wing (aim 13.5%, ~32Δ/28Δ/21Δ). Entry: red day (`−1.5% ≤ r_1d ≤ −0.5%`), `14 ≤ VIX ≤ 25`, avoiding fresh 20-day highs, max 3 staggered tranches. Exits: GTC close at 2% of narrow wing (`$0.50` on 25-wide), stop at 2× initial credit loss (BTC at 3× credit), hard exit at 7 DTE, never roll.

**Model accuracy:** At 21 DTE, `engine.TERM_FIX` is `1.009` (**<1% ATM vol error** vs recorded TWS quotes). This is the hub's highest-confidence model window.

### Head-to-head results (2009–2026, SPX)

| Strategy / Variant | Trades | Win % | Avg / trade [95% CI] | Avg Win / Loss | Worst | Held | Max DD | Ann ROC | 2009–17 / 2018–26 | 2022 avg |
|---|---|---|---|---|---|---|---|---|---|---|
| **A14 SPX 45 (hub live: gated, cond stop)** | **478** | **79.3%** | **+1.48% [−0.22, +2.83]** | **+6.7% / −18.4%** | **−50.3%** | **20.6d** | **−78.1% (4t)** | **+10.50%** | **+2.08 / +0.92** | **−1.06%** |
| A14 SPX 21 (gated, −20% stop) | 478 | 67.6% | −0.59% [−2.11, +0.74] | +7.6% / −17.7% | −77.1% | 10.2d | −221.0% (3t) | −5.57% | −1.10 / −0.11 | — |
| **Carl Allen 21D (exact, 3t, 2× cr stop)** | **432** | **73.8%** | **−0.16% [−2.80, +2.29]** | **+10.2% / −29.4%** | **−61.5%** | **10.9d** | **−247.6% (3t)** | **−1.38%** | **+1.80 / −1.67** | **−15.20%** |
| Carl Allen 21D (unlimited tranches) | 468 | 74.6% | +0.21% [−2.18, +2.54] | +10.2% / −29.1% | −61.5% | 11.0d | −211.0% (3t) | +1.89% | +2.14 / −1.27 | — |
| Carl Allen 21D (`term_fix=True`, ungated) | 432 | 73.4% | −0.35% [−2.78, +2.27] | +10.2% / −29.5% | −61.5% | 11.1d | −255.4% (3t) | −2.98% | +1.47 / −1.76 | — |
| Carl Allen 21D (next-day fill `lag=1`) | 438 | 74.0% | −1.09% [−3.97, +1.62] | +10.0% / −32.6% | −77.2% | 10.9d | −304.1% (3t) | −9.40% | +0.68 / −2.45 | — |
| Carl Allen 21D (no stop, 3t) | 425 | 76.0% | −0.93% [−4.04, +2.13] | +10.1% / −35.9% | −102.4% | 11.8d | −387.4% (3t) | −7.80% | +1.07 / −2.50 | — |
| **Carl Allen 21D + Hub gates (`<0.90/<0.96`)** | **120** | **75.8%** | **+1.85% [−2.51, +5.45]** | **+10.0% / −23.8%** | **−61.5%** | **11.7d** | **−74.9% (3t)** | **+4.38%** | **+1.91 / +1.81** | **−18.08%** |
| Carl Allen 21D + Hub gates (`term_fix`) | 120 | 75.8% | +1.43% [−2.98, +4.91] | +9.9% / −25.1% | −61.1% | 11.8d | −75.7% (3t) | +3.38% | +0.93 / +1.68 | — |
| Carl Allen 21D + Hub gates (`lag=1`) | 121 | 76.9% | +1.40% [−2.84, +5.22] | +9.9% / −26.7% | −59.0% | 11.7d | −75.0% (3t) | +3.36% | +1.49 / +1.36 | — |
| Carl Allen 21D + Hub gates (−20% risk stop) | 120 | 75.0% | +2.26% [−1.44, +5.34] | +10.1% / −21.4% | −46.5% | 11.2d | −56.4% (3t) | +5.35% | +1.70 / +2.55 | — |

### Direct conflict analysis: Carl Allen vs A14

| Carl Allen 21D entry split by hub's A14 gate | Trades (% of Carl's entries) | Win % | Avg / trade [95% CI] | Max DD (3t) | Ann ROC | 2009–17 / 2018–26 |
|---|---|---|---|---|---|---|
| **A14 gate PASSES (`VIX/VIX3M < 0.90`)** | 172 (39.8%) | 76.2% | +1.60% [−2.20, +4.82] | −94.9% | +5.44% | +2.15 / +1.22 |
| **A14 gate BLOCKS (`VIX/VIX3M ≥ 0.90`)** | **260 (60.2%)** | 72.3% | **−1.33% [−4.53, +1.99]** | **−237.5%** | **−6.78%** | +1.59 / **−3.75** |

**Does Carl Allen add edge or just duplicate/conflict with A14?**
1. **Direct rule conflict on 60.2% of entries:** Because Carl Allen specifically hunts −0.5% to −1.5% red days with VIX 14–25, **60.2% of its signals fire when `VIX/VIX3M ≥ 0.90`** — the exact regime where the hub's validated A14 gate blocks new BWBs. On those 260 clashing entries, Carl Allen **loses `-1.33%` per trade (`-3.75%` in 2018–26, `-237.5%` max DD)**. Following Carl's entry rule would directly contradict the hub's "one verdict" gate and lose money doing it.
2. **No statistically reliable edge even when subordinated to hub gates:** Once restricted to `VIX/VIX3M < 0.90` & `VIX9D/VIX < 0.96`, Carl Allen fires only **120 times in 17 years (~7 trades/year)**. Its `+1.85%` average has a wide CI crossing zero (`[-2.51%, +5.45%]`), its annualized ROC (`+4.38%`, or `+3.38%` `term_fix`) is **less than half of A14 SPX 45 (`+10.50%`)**, and in 2022 it still lost **`-18.08%` per trade** (vs A14's `-1.06%`).
3. **Duplicates downside-BWB risk:** Quarterly return correlation with A14 SPX 45 is positive (`+0.354` raw, `+0.162` gated), and both lose on sharp multi-day SPX drops. Adding a 21-DTE SPX Put BWB alongside 45-DTE A14 and 60-DTE FLY Put BWB adds screen clutter and gate confusion without improving portfolio risk/return.

**Verdict: `REJECT`**
- Keep Carl Allen's rules purely as read-only reference text in `backend/trading_hub/desk/playbooks.yaml` (already added in PR #96, marked `verdict: differs`). Do not build it into the Index scanner or Rule cards.

---

## Step 2 build scope (pending your review)

Only two strategies passed with changes, and neither requires a new price source or touching TWS staging:
1. **PR 1 — Jade Lizard (Stocks refinement):** Plug existing `stocks/options_structures.py:jade` into `snapshot.py` regime/term-structure gates, support 39–60 DTE window, add `jade` playbook entry to `desk/playbooks.yaml`, and verify `tests/test_one_verdict.py`.
2. **PR 2 — SPX 111 Bear Trap (Index, MGN only):** Add SPX 111 structure builder (60 DTE, 30Δ PDS + 12Δ short put, 50% TP / 21 DTE exit), gated by `snapshot.py` (`VIX/VIX3M < 0.90` & `VIX9D/VIX < 0.96`), blocked in SMSF (`core/smsf.py`), sized by −20% crash stress loss, with Rule card, playbook entry, single-viewport T+ risk graph, and `test_one_verdict.py` coverage.

**Rejected (do not build):** Big Lizard, Tom King weekly 8/21 EMA PMCC, Carl Allen 21-DTE red-day SPX Put BWB, 112, SMSF defined-risk 111, Equity 111, and `/ES` 112.
