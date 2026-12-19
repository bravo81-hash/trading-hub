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
| **Fly + call diagonal / Flyagonal** | Model not reliable (same two-expiry problem); corrected 130-day version −7.6% a trade | Allantis SPX 9 trades −$2,031 (the older xlsx record of 55 trades was +7%) | **Unproven.** Small size only, judged on real fills |
| **HV7** | No edge in the model (VIDEO_REVIEW / Live Market Console research) | 2 trades +$2,373 | Not a hub card; keep it that way |
| **Stocks PV setups** (BRK26, MA50, WASH) | Walk-forward on 624 tickers 2017-26, exits tested in both halves; survivor-biased | Mixed small single-stock trades: about breakeven | **Keep** with the tested exits |
| **Jade lizard** (Stocks) | Heuristic on stocks; SPX proxy only. Shown only when the term-structure gates pass | none | Keep as an idea card, labelled judgement |
| **ZEBRA, PMCC, ITM diagonal, wheel** | Judgement; the two-expiry ones can't be backtested on hub data | few | Keep as cards; SMSF put spreads beat CSPs on capital (CAPITAL_EFFICIENCY, PR #54) |
| **Macro 40-week trend** | Tested: +2.3% a trade, both halves | n/a | **Keep.** Support pullbacks alone have no edge |
| **Triple oversold bounce** (new) | Signal tested on bars (83% win, both halves); spread model PF 2.85 with the rising 50-day filter (2022-26 PF 2.0) | none | **Add, small** (3% of NAV a trade, clusters share). Paper-trade the first signals (BOUNCE.md) |
| SPX 111, Big Lizard, Tom King weekly PMCC, Carl Allen 21D BWB, 112 | Tested and rejected (new-strategies.md) | n/a | **Stay out** |

## What stands out

1. **The model and the real book disagree on SPX.** A14 SPX should make money gated; for real it lost, almost all from
   over-adjusted trades before the adjustment cap. The rules that fix this are built; the proof will come from the next
   20-30 trades. The Review tab's scoreboard tracks "as planned" vs not.
2. **Short SPX/RUT calendars have neither model nor real support.** They cost $8.9k on 17 trades and the model that
   would justify them misprices them. Pausing them is the clearest improvement available.
3. **Three research PRs are still open** (#44 index backtests, #54 capital efficiency, #61 Live Market Console). Their
   findings are cited across the hub; merging them puts the evidence next to the code that uses it.
4. Real-fill evidence beats model evidence. The cutover-era hub now records every fill; re-run this table in March 2027.
