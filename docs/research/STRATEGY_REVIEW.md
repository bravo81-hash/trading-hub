# Is every strategy in the hub worth trading? (19 Dec 2026)

One page across all the research in `docs/research/` plus the real closed trades in the hub's journal (148 trades,
Nov 2025 to 1 Dec 2026, exported 5 Dec). "Model" = backtest on modelled option prices; "real" = your fills.
Return on capital = P&L ÷ (margin × days held) × 365.

## Verdicts

| Strategy | Evidence | Real trades (to 1 Dec) | Verdict |
|---|---|---|---|
| **A14 RUT** put BWB | Model, gated: about +22%/yr on max loss. Single-expiry pricing checked against 36 days of real quotes | 38 trades, 68% win, **+$2,220**, +7%/yr on capital | **Keep.** Best real result of the index book |
| **A14 SPX** put BWB | Model, gated: about +20%/yr on max loss. Ungated ≈ break-even (edge ≈ costs) | 43 trades, 77% win, **−$7,184**, −9%/yr on capital. The losses came from heavily adjusted trades (11+ adjustments, up to 4.5× the capital per lot) | **Keep, but on probation.** Trade only under the gates and the no-reshape / roll-out-only rule (both built 5-10 Dec). If the next ~20 gated trades are still negative, halve it |
| **F49** far-OTM put tent | Model 4-6%/yr on max loss; 2018-26 SPX about flat | 6 trades, 6 wins, **+$3,570** | **Keep** (small) |
| **Put BWB** (FLY) | Model +1.0% (60 DTE) to +2.6% (90 DTE) a trade, priced well | none | **Keep small**; 90 DTE is the better tenor; worst 5% lose −45% or more |
| **SPX/RUT calendars** (TimeEdge, TimeZone, FLY calendars) | Model **not reliable** for two-expiry structures (debit overpriced by 23-33% of risk vs real quotes) | SPX TimeEdge 14 trades **−$6,687**; RUT TimeZone 3 **−$2,193**; QQQ TimeEdge 6 **+$2,086** | **Paused on SPX/RUT** (Bhavik, 19 Dec 2026): family rows say Stand aside; switch `index.pause_calendars` in System → Settings → Index. QQQ small sample |
| **Fly + call diagonal (Allantis)** | Model not reliable (same two-expiry problem); corrected 130-day version −7.6% a trade | Allantis SPX 9 trades −$2,031 (the older xlsx record of 55 trades was +7%) | **Unproven.** Small size only, judged on real fills |
| **HV7** | No edge in the model (VIDEO_REVIEW / Live Market Console research) | 2 trades +$2,373 | Not a hub card; keep it that way |
| **Stocks PV setups** (BRK26, MA50, WASH) | Walk-forward on 624 tickers 2017-26, exits tested in both halves; survivor-biased | Mixed small single-stock trades: about breakeven | **Keep** with the tested exits |
| **Jade lizard, big lizard, iron condor, asymmetric iron reversal** (Stocks) | Model on 78 names, 2017-26: −3.8%, −2.1%, −5.4% and −0.9% a trade after half costs (STOCK_STRUCTURES.md) | none | **Removed** 22 Dec 2026 |
| **ZEBRA, bull call spread** (Stocks) | Cards replayed exactly (23 Dec, his real commission): 0.0% and −11.8% a trade crossing a normal bid-ask, +11.5% and +8.1% at the mid; the edge is the stocks' own rise | few | **Keep** ZEBRA on tight quotes; bull call loses unless filled near the mid |
| **Bull put spread** (20/5 delta), **cash-secured put** | Cards replayed exactly (23 Dec, his real commission): +0.4% of the risk (range includes zero; −1.1% on a $30 stock) and +0.43% of the strike (range above zero), 83-85% won | few | **Keep, small.** New shape and new card 22 Dec 2026. On capital, SMSF put spreads beat CSPs (CAPITAL_EFFICIENCY, PR #54) |
| **PMCC, ITM diagonal** | PMCC card replayed: −4.8% crossing a normal bid-ask, +3.9% at the mid, one short-call cycle; ITM diagonal −1.5% (first test). The rolling can't be tested on hub data | few | PMCC loses unless filled near the mid |
| **Macro 40-week trend** | Tested: +2.3% a trade, both halves | n/a | **Keep.** Support pullbacks alone have no edge |
| **Triple oversold bounce** (new) | Signal tested on bars (83% win, both halves); spread model PF 2.85 with the rising 50-day filter (2022-26 PF 2.0) | none | **Add, small** (3% of NAV a trade, clusters share). Paper-trade the first signals (BOUNCE.md) |
| SPX 111, Big Lizard, Tom King weekly PMCC, Carl Allen 21D BWB, 112 | Tested and rejected (new-strategies.md) | n/a | **Stay out** |

## Ranked by edge (22 Dec 2026)

Average per trade after costs, model unless noted. The order weighs the test, how far the test can be trusted and the real
trades. Index and stock numbers come from different tests, so compare inside a list.

**Index**

| # | Strategy | Test | Verdict |
|---|---|---|---|
| 1 | A14 on RUT | +1.6% | Keep trading it |
| 2 | F49 on SPX / RUT | +0.75% / +0.24% | Keep; small edge, good real record |
| 3 | A14 on SPX | +0.9% | Tests fine, real trades lost. Small size, no reshaping |
| 4 | FLY put BWB on SPX | +0.65%, worst trade −102% | Small only |
| 5 | Fly + call diagonal (Allantis) | the model can't price two expiries | Unproven, judged on real fills |
| 6 | SPX/RUT calendars | same | Paused, now hidden from the new-trade screens |

**Stocks and ETFs**

| # | Strategy | Test | Verdict |
|---|---|---|---|
| 1 | Oversold bounce (SPY/QQQ/IWM) | 83% of signals won, both halves | Paper-trade first |
| 1b | Index dips in shares (SPY/QQQ/IWM), 25 Dec 2026 | +0.69% a trade, +0.45% since 2018, 73% won (DIPS.md) | Small: the edge is shrinking. Half size for 20 trades |
| 2 | Macro 40-week trend | +2.3% a trade, both halves | Keep |
| 3 | MA50 reclaim | +3.3% a trade in shares, better than any uptrend day in both halves | Keep |
| 4 | Cash-secured put, wide bull put spread | card replay 23 Dec: +0.43% of the strike (range above zero); +0.4% of the risk (range includes zero; loses on a $30 stock) | Keep, small |
| 5 | ZEBRA | card replay: 0.0% of the risk, +5.5% on tight quotes (both ranges include zero); leverage on the stock's own rise | Keep, tight quotes only |
| 6 | Breakout (BRK26) | no better than any uptrend day, except on large caps | Keep for large caps |
| 7 | Bull call spread, PMCC, ITM diagonal | card replay: −11.8% and −4.8% crossing a normal bid-ask, +8.1% and +3.9% at the mid; ITM diagonal −1.5% (first test) | Loses unless filled near the mid; Bhavik decides |
| Hedge | Bearish iron reversal | loses on average, pays when the index falls more than 5% | Hedge only |

The scanner-setup numbers (MA50, BRK26; WASH was no better than any other day) are from a one-off run on 300 names on
22 Dec 2026; no script was kept.

## What stands out

1. **The model and the real book disagree on SPX.** A14 SPX should make money gated; for real it lost, almost all from
   over-adjusted trades before the adjustment cap. The rules that fix this are built; the proof will come from the next
   20-30 trades. The Review tab's scoreboard tracks "as planned" vs not.
2. **Short SPX/RUT calendars have neither model nor real support.** They cost $8.9k on 17 trades and the model that
   would justify them misprices them. Pausing them is the clearest improvement available.
3. **Three research PRs are still open** (#44 index backtests, #54 capital efficiency, #61 Live Market Console). Their
   findings are cited across the hub; merging them puts the evidence next to the code that uses it.
4. Real-fill evidence beats model evidence. The cutover-era hub now records every fill; re-run this table in March 2027.
