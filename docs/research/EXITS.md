# Exit, stop and adjustment methodology: stocks/ETFs and SPX/RUT (proposal, 4 Dec 2026)

Status: **proposal for Bhavik to review. Nothing in the hub changes until you pick.** Exits stay advice: the hub never
places an exit order (only Stage builds orders, untransmitted).

Every rule below carries a tag:

- **EXISTING**: already in the hub (ported from options-desk, PV or the FLY app). Kept, changed or dropped.
- **NEW (tested)**: my proposal, backed by a backtest in this PR.
- **NEW (judgement)**: my proposal from experience and market structure, **not tested**. Treat it as a reasoned default, not evidence.

Evidence levels: *model* = SPX/RUT replay on the hub's pricing model (checked against 36 days of real TWS quotes for
single-expiry put shapes only, see `INDEX_BACKTESTS.md`); *bars* = stock/ETF daily bars, survivor-biased; *your fills* = your own
closed trades. Code and raw output: `research/exits_bt/`.

---

## Part 1. Stocks and ETFs

### 1.1 What I tested

16,788 scanner passes (PV's BRK26, MA50 and WASH signals, the same code the Stocks tab runs) on 624 tickers, Oct 2017 to
Nov 2026. Entry at the next open. Stops act intraday, filled at the stop or at the open when the stock gaps through it.
Close-based exits fill at the next open. 0.10% round-trip cost. A rule wins only if it beats the alternatives in **both**
2017-21 and 2022-26. Caveat: the ticker lists are today's survivors, which flatters every long rule equally, so compare rules
with each other, not with zero. These are stock-price rules; an option structure on the stock uses the same levels (1.4).

ATR = average true range, the stock's normal daily range over 20 days. R = the distance from entry to the initial stop.

| Exit rule (all setups) | Avg a trade | Per day | Worst 5% of trades | 2017-21 | 2022-26 |
|---|---|---|---|---|---|
| Hold 20 sessions, no stop (how PV measures its edge) | +2.28% | +10.8bp | −22.1% | +1.69 | +2.69 |
| −8% stop / +20% target (common retail rule) | +1.05% | +3.7bp | −8.9% | +0.45 | +1.47 |
| 2 ATR stop / 3R target | +2.34% | +9.4bp | −16.1% | +2.39 | +2.30 |
| 2 ATR stop, exit on a close below the 50-day | +2.30% | +11.3bp | −12.3% | +2.13 | +2.42 |
| **3 ATR stop, exit on a close below the 50-day** | **+3.00%** | **+12.5bp** | −15.0% | **+3.04** | **+2.97** |
| Tight trailing (breakeven at +1.5R, chandelier 3 ATR after +2R) | +1.42% | +8.2bp | −13.0% | +1.09 | +1.65 |

Per setup, the winners (full tables in `results_stock_exits.txt`, `results_stock_overlays.txt`):

| Setup | Best rule, both halves | Avg | Worst 5% | Runner-up |
|---|---|---|---|---|
| BRK26 (26-week breakout on heavy volume) | 3 ATR stop, exit on a close below the 50-day | +4.19% (2017-21 +3.74, 2022-26 +4.53) | −17.2% | 2 ATR stop + 50-day: +2.77% |
| MA50 (50-day reclaimed on heavy volume) | Stop at the 50-day minus ½ ATR, exit on a close below the 50-day | +2.96% (+3.32, +2.71) | −13.1% | 3 ATR stop + 50-day: +3.10%, a little more tail |
| WASH (washout reversal at a 26-week low) | 2 ATR stop, take profit at 3R | +4.47% (+6.42, +3.22) | −22.6% | 2R target: +3.24% |

What the numbers say, in plain words:

1. **Breakouts and reclaims are trend trades: let them run.** Fixed profit targets cut the winners that pay for everything
   (BRK26 with a 3R target earns 1.6% a trade, with the 50-day trail 2.8-4.2%). Tight trailing stops are worse still.
2. **Give the stop room.** A 3 ATR stop beat 2 ATR for breakouts in both halves: breakouts often retest the breakout level.
   A fixed −8% stop is the worst rule tested: 8% is noise on a volatile name and too loose on a quiet one.
3. **Washouts are mean-reversion trades: take the bounce.** The 50-day is above the price at entry, so a trend trail makes
   no sense there. A 3R target works; holding for a trend does not.
4. **Macro and related-ticker exits did not help as exit triggers.** Exiting when SPY is below its 50-day, when VIX/VIX3M
   turns ≥ 1.0, or when the stock's 3-12 month relative strength turns negative (each only when the stock is also under its
   20-day) **lowered** returns in both halves for every setup (e.g. BRK26 +2.77% → +2.23% with the VIX rule). By the time
   the macro signal fires, the stock's own price has usually already said it. So drivers are shown as context and used for
   sizing and "no adds", never as automatic exits (1.3).

### 1.2 The plan attached to every scanner pass (NEW, tested unless marked)

When a ticker passes, its card carries this plan, filled in with that day's numbers:

| Part | BRK26 | MA50 | WASH |
|---|---|---|---|
| Entry | next session, or a 1-3 day pullback toward the breakout level (EXISTING: PV's "extended: half size, add on pullback") | next session | after an up close in the top 40% of the day's range (EXISTING) |
| Initial stop (R) | entry − 3 ATR | 50-day − ½ ATR (if that is more than 2.5 ATR away, use entry − 2.5 ATR) | entry − 2 ATR |
| Profit | no target. Trail: exit on a **daily close** below the 50-day | no target. Trail: close below the 50-day | take profit at entry + 3R |
| Time | none needed (the trail ends it) | none | review at 60 sessions if neither hit (judgement) |
| Size | risk 0.5-1% of the account per stock trade at the stop (judgement: your A14 sizing logic, applied to R) | same | half of that (WASH is "long, caution": wider tail) |
| Adds | only after a new close above the entry high **and** the stop moved to entry (judgement) | same | never add to a washout |
| Never | widen a stop; average down; hold a short option leg through earnings unless the card says so (EXISTING) | | |

Why size from R: the stop sets the loss, so the same R in dollars makes every trade the same bet. This is the rule that
fixed A14 (size from what the stop can lose, not from conviction) carried over to stocks.

### 1.3 Drivers: what helps or hurts the ticker (NEW, judgement + bars)

Each card gets a driver panel, built from 120 sessions of daily returns: correlation and beta to SPY, the sector ETF,
2-3 peers and the macro series that matter for that business (10-year yield, dollar index, crude, gold). Each driver shows
its own trend state (above or below its 50-day) and an arrow: tailwind, headwind or neutral for this position.

How the drivers are used, and how they are not:

- **Sizing and adds.** When the sector ETF and the main macro driver both point against the position, size is halved for
  new entries and no adds are allowed. (Judgement: it is the same logic as the readiness bar for index trades.)
- **Which line to respect.** When a stop line is touched while drivers are hostile, take the exit without the "one more day"
  hesitation. When drivers are supportive, still take it: the test says price exits beat macro overrides.
- **Never** an automatic exit on a macro reading alone (tested above: it cost money).
- **Events.** Earnings and macro releases (CPI, FOMC, payrolls) inside the next 5 sessions are flagged on the card. A short
  option leg is closed or rolled before earnings unless the structure is built for it (EXISTING PV rule).

### 1.4 Option structures on stocks: how the stock rules translate

Your stock positions are almost all option structures (SMSF). The stock rule decides *whether* the thesis is alive; the
structure rule decides *how* to get out. Structure rules marked EXISTING are PV's cards.

| Structure | Thesis exit (stock) | Structure exits |
|---|---|---|
| ZEBRA / 2×1 call ratio (2 long, 1 short call) | setup trail or stop above | EXISTING: exit or roll down on a close below support, or at ~21 DTE. NEW (judgement, tastylive, 5 Dec): if it falls to the long strike with more than 21 DTE left and the thesis holds, close and re-open at ~70/50 delta. NEW (judgement): when the stock is above the short strike and the position has no extrinsic left, it behaves like 100 shares: manage it as stock. |
| Bull call spread | same | EXISTING: take 50-75% of max; don't hold the last 21 days hoping for the full width. |
| Short put / cash-secured put | same | EXISTING: take 50% of credit; close or roll **out** (not down for a debit) on a daily close through the short strike. NEW (judgement): never take assignment on a stock whose trend rule already says exit. |
| ITM call diagonal (PANW-style) | EXISTING (PV v2.5): close below the 20-day low, a heavy-volume close under the 50-day, or any close below the 200-day | EXISTING: roll the short at 80-90% decay or 5-7 DTE; profit at +50-100% of LEAPS cost; campaign stop −30%. |

### 1.5 Roadmap for current positions (4 Dec 2026, from IBKR positions at 21:36 UTC and today's closes)

Read this as "what would make me act", not a forecast. P&L is not shown here: the hub's Positions tab has the marks. These
positions were not opened on today's scanner signals, so the tested rule that fits a held long is the **50-day trail**; the
200-day line is the PV diagonal rule (EXISTING) and my "hard line" for long-dated calls (judgement).

Market backdrop today: SPY 728 sits on its 200-day (735) and under its 20- and 50-day; VIX 21.7 (+17% today); semis broke
(SMH −6% today, below its 50- and 200-day); health care leads (XLV above all its averages); the dollar is at a 52-week high
(DXY 104.9); 10-year yield 5.02%; crude 83, below its 50- and 200-day.

**Act now (rule already triggered)**

| Position | Where it is | Rule | Plan |
|---|---|---|---|
| NVDA −1 170P, 18 Dec | NVDA 138.81: $31 in the money, 14 days left | short put through the strike; trend broken (below 50-day 195 and 200-day 202, 3-month RS vs SMH −23%) | Close or roll out for a credit before 11 Dec. Don't take assignment of 100 NVDA (≈$17k) in a broken trend. |
| NVDA call ratios Feb 140/170, Mar 125/150 | below the long strikes of Feb, near Mar's | thesis exit: below 50- and 200-day | Exit on any bounce toward 157 (20-day), or now if you want the capital. Headwinds: SMH, QQQ. |
| INTC 45/57.5 ratio, Mar | 58.51, below the 50-day (81) and 200-day (88); RS vs SMH −21% | thesis exit | Long 45 calls still hold intrinsic: sell into strength; plan to be out by the next close below 49 (20-day low). |
| NFLX 70/78 ratio Jun + −1 70P Dec-27 | 57.98, below 50/200-day, RS vs XLC −23% | thesis exit; short put deep in the money | Close the short put first (it is the open-ended risk); the call ratio is a small debit left. |
| GOOGL 265/300 ratio, Feb | 285.39, below 50 (311) and 200 (336); RS vs XLC −13% | thesis exit | It is at its 20-day (285) now: exit here, or at the latest on a close below 262.7 (the year's low). |
| NKE 30/35 ratio Jan + 2 sh (MGN) | 34.74, below 50 and 200; dollar strength is a headwind (beta to DXY −1.4) | thesis exit | Exit; Jan expiry leaves little time for a recovery. |
| SLV 37/43 ratio, Feb | 41.72, below 50 (47.6) and 200 (59.6); dollar at highs | thesis exit | Exit or roll down only on a close back above the 50-day; otherwise out by a close below 37. |
| GLD 330/355 ratio, Feb | 346.91, below 50 (364) and 200 (400); DXY beta −2.1 | thesis exit | Same as SLV: out on a close below 330 (the long strike), or exit now. |
| TSCO −1 40P, 15 Jan | 37.39: $2.6 in the money; above 50-day (35.1) and 200-day (36.2) | short put through the strike (EXISTING: close or roll out) | Trend is repairing, so roll out to Feb/Mar 40 for a credit rather than close. Never roll down for a debit. |

**Hold, with a line**

| Position | Where it is | Exit line (daily close) | Take profit | Drivers |
|---|---|---|---|---|
| AAPL 330/360 ratio, Feb | 345.87, 1 point above the 50-day (344.7) | below 341 (50-day − ½ ATR) | above 360 the short caps it: take it at 50-75% of max | RS strong (+26% vs XLK); has decoupled from semis; dollar a mild headwind |
| DIS 130/140 call spread, Feb | 130.03, at the 52-week high, RSI 71 | below 122.7 (20-day) then 114.6 (50-day) | 50-75% of max (~135-137) | XLC and NFLX correlations +0.6; leading its sector (+28%) |
| JNJ 280/310 call spread, Feb | 268.29, just above the 50-day (267.7) | below 264.5 | 50-75% of max | XLV is the strongest sector; rates a small headwind |
| PANW 410C Apr / −530C Jan diagonal | 466.61, at the 52-week high, RSI 75 | EXISTING diagonal rule: close below the 20-day low (301) is far: use a close below 422 (2 ATR under the 20-day high) as the profit-protecting line (judgement) | EXISTING: +50-100% of the LEAPS cost; roll the short at 5-7 DTE | CRWD +0.88, FTNT +0.72: watch them for the first crack |
| CVX 200/220 ratio, Feb | 212.31, below the 50-day (215.9), above the 200-day (197.9) | below 204 (20-day low); hard line 198 | above 220 | crude and XLE both below their 50-day: headwind; no adds |
| EVN 250 sh (ASX) | A$12.72, above the 50-day (12.35) | below A$12.06 (50-day − ½ ATR) | trail with the 50-day | gold futures below 50/200-day: headwind |

---

## Part 2. SPX and RUT: audit of the existing rules

Same gates as the board: entries only when VIX/VIX3M < 0.90 and VIX9D/VIX < 0.96 (the gates that matter most, see
`INDEX_BACKTESTS.md`). Model replay, every Friday since Nov 2009, 442 gated entries per structure. Returns are % of max loss
after costs. "Both halves" = 2009-17 and 2018-26.

### 2.1 A14 (SPX and RUT put broken-wing butterflies)

| Rule | Status | Finding | Proposal |
|---|---|---|---|
| Target +7% of margin | EXISTING | +5 and +10 were worse for SPX in both halves; for RUT +10 was a little better in both halves (+2.30% vs +1.77%) with a worse tail | **Keep +7** (RUT +10 is a small, optional change). **5 Dec update:** RUT moved to +10 after the replay on your own trades also favoured it in both halves (LIFECYCLE.md) |
| Hard stop −20% | EXISTING | SPX: **the stop is the most expensive rule.** No stop earned +4.06% a trade vs +2.07% (difference +2.0, 95% range +0.5 to +3.8), better in both halves, with a smaller ladder drawdown in the model. RUT: no stop doubles the bad tail (worst 5% −64% vs −37%) | **SPX: fire the −20% stop only when VIX/VIX3M ≥ 0.95 that day** (NEW, tested: +2.36% vs +2.07%, better in both halves, same worst trade −46%). Below 0.95 a −20% breach shows "Review", and the time stop and pace exit still apply. **RUT: keep −20% always.** |
| Time stop 7 DTE | EXISTING | 14 and 21 DTE were slightly worse | **Keep** |
| Pace exit (slow, close at green) | EXISTING (you tested it 11 Nov) | Without it the average is a little higher, per day about the same | **Keep** (it frees margin; your earlier test agreed) |
| Decide line −6% / adjustments (delta beyond ±3 a lot, same lots, > 21 DTE) | EXISTING | **Re-centring the tent hurts.** Approximating the live rule (re-centre after a 1.5% move, > 21 DTE): SPX +2.07% → +0.98%, RUT +1.77% → −0.41%. Moving only the shorts up after a rally also failed in 2018-26. Exiting at −6% instead: worse | **Stop reshaping.** Replace "Decide: adjust if the gates pass" with "Review": hold to target, stop, pace or time. The only adjustment left is a roll **out in time** (your 365 real adjustments said roll-outs helped), marked untested because the model can't price two expiries yet |
| Regime exit: close when VIX/VIX3M ≥ 1.00 | NEW (tested) | RUT: better in both halves (+2.24% vs +1.77%) and a smaller tail (cvar −29 vs −34). SPX: a little worse on average, smaller tail | **RUT: add it.** SPX: covered by the conditional stop above |
| Exit on a close below the shorts | (F49's rule) | SPX: far worse (+0.31%) | Don't add to A14 |

### 2.2 F49 (far-from-the-money put tent)

| Rule | Status | Finding | Proposal |
|---|---|---|---|
| Target +7% | EXISTING | +5 and +10 about the same | Keep |
| Exit on a close below the shorts | EXISTING | Dropping it raises the average but the worst 10% of trades fall from −26% to −40% (2018-26) | **Keep** |
| Time stop 14 DTE | EXISTING | **7 DTE was better in both halves** for SPX (+1.37% vs +1.01%) and RUT (+1.11% vs +0.90%), same tail | **Change to 7 DTE** (NEW, tested). The close-below-shorts exit already guards the last week |
| Never adjusted | EXISTING | not tested (no adjustment rule to compare) | Keep |

### 2.3 Put BWB from the FLY app (60 and 90 DTE)

**Gap found: the hub has no exit card for these.** The FLY app ranks them but never said when to close.

| Finding (gated, model) | Proposal |
|---|---|
| SPX 60: +10% target / 21 DTE is the best rule found (+1.53%); every P&L stop made it worse (−20% stop: +0.65%) | **NEW card: +10% target, out at 21 DTE, no P&L stop; size so the full max loss is affordable** (it counts in the worst-case caps) |
| SPX 90: +1.54% but the worst 5% lose −72% in 2018-26. A close below the shorts cuts that to −21% for +0.89% | Same card **plus exit on a close below the shorts** for 90-day trades: give up some average for a survivable tail |
| RUT 60: no exit rule makes it positive in 2018-26 (best −1.28%) | **Don't trade RUT put BWBs.** Show them on the board as "no edge" |

### 2.4 Structures the model can't price (two expiries)

Allantis (fly + call calendar), TimeEdge, Triple Cal, TimeZone, HV7 and Flyagonal: the model is off by 4-9 vol points beyond
30 days, so I did not backtest them. Their cards stay. Evidence and gaps:

- **Allantis: your fills support the card.** 55 closed trades (130/160 and 160/190, Aug 2025 to Aug 2026): 87% winners,
  about +7.3% of the debit, ~41 days held, worst −4%. The −10% stop was never needed. One calm, rising regime though: the
  5 Nov 2026 fall is after this export. NEW (judgement): add the RUT-style regime exit (close when VIX/VIX3M ≥ 1.00) to every
  calendar-type card: backwardation means front-month vol rising above back-month vol, which is exactly what hurts a
  structure short the front and long the back.
- **Flyagonal has no stop and no time stop in its card.** NEW (judgement): give it −15% (like the other calendars) and keep
  its "2/3 of the duration" time exit.

**Correction, 25 Dec 2026 (BUG-110, BUG-111).** HV7 does not belong in this list: it is a put BWB in one expiry, entered when SPX
falls 2% with VIX at 27 or more, so it gets no VIX/VIX3M exit. "Flyagonal" here means a trade he names that himself (call BWB plus
put diagonal). The hub's own fly + call diagonal is the Allantis shape and uses the Allantis card.

### 2.5 Summary of SPX/RUT changes proposed

1. SPX A14: −20% stop only when VIX/VIX3M ≥ 0.95 (tested). RUT A14: keep −20%, add exit at VIX/VIX3M ≥ 1.00 (tested).
2. A14: stop same-expiry reshaping; "Decide" becomes "Review"; roll-out-in-time is the only adjustment (tested that reshaping hurts; roll-outs untested).
3. F49: time stop 14 → 7 DTE (tested).
4. New put BWB card: +10% / 21 DTE / no P&L stop; 90-day adds close-below-shorts; no RUT put BWBs (tested).
5. Calendar-type cards: exit at VIX/VIX3M ≥ 1.00; Flyagonal gets a −15% stop (judgement, untested).

---

## Part 3. Open decisions for Bhavik

1. **SPX A14 stop. DECIDED 4 Dec 2026 (Bhavik): conditional stop.** The −20% stop fires only when VIX/VIX3M ≥ 0.95 that day;
   below that a breach shows "Review". RUT keeps −20% always. Model-only and daily closes only: a gap through −20% intraday
   in a calm term structure is not modelled.
2. **A14 adjustments.** Stop reshaping (my recommendation, tested) vs keep the delta-band adjustment.
3. **Stocks.** Adopt the per-setup plan in 1.2 for new scanner passes, and the roadmap in 1.5 for current positions.

## Part 4. After you pick: what gets built (UI, one screen each, no scrolling)

- **Stocks → Plan** subtab: the pass's card with entry, stop, trail line and target drawn on the chart, R and size, and the
  driver panel (heatmap of correlation × trend state).
- **Stocks → Held** subtab: one row per position with its line, distance to it in ATR, and status (hold / act / review).
- **Risk & P&L → Plans**: the new SPX/RUT card rules, labelled tested or untested.

## Method notes and limits

- Stocks: Yahoo daily bars from PV's cache; survivor bias; close-to-close signals; no earnings filter.
- Index: model prices, daily closes; the stop can't see intraday moves; costs as in `review/backtest.py`.
- The A14 adjustment test approximates the ±3 delta band with a 1.5% index move from the tent's centre.
- Nothing here was fitted on 2018-26 except where noted: every proposal was checked in both halves.

## Update 5 Dec 2026: lifecycle review

A replay on your 148 closed trades (`docs/research/LIFECYCLE.md`) changed two cards and kept the rest above:
RUT A14 target +7 → +10% of margin, and Allantis closes by day 45 in the trade. The hub now stores daily trade marks.
