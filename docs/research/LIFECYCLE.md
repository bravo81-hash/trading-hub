# Trade lifecycle: how open profit turned into closed losses (5 Dec 2026)

Question (Bhavik): most trades, stocks included, were in profit at some point, but without good exits quite a few
became losers. Is that true, and should any hub rule change?

Approved 5 Dec 2026 and built in this change: (1) RUT A14 target +10%, (2) Allantis out by day 45 in the trade,
(3) the hub saves each open trade's daily mark. Scripts and full output: `research/lifecycle/`.

## Data and method

- 148 closed trades from the hub's Review journal (entries 24 Nov 2025 to 23 Nov 2026), split into halves at 23 Jul 2026.
- A daily P&L path for each trade, rebuilt from ONE's Detail Report fills (the journal's per-leg prices are averaged
  and can't give mid-trade marks). Mark = cash from fills so far + the open position at that day's close.
- Open positions priced with Black-Scholes on the index close, ATM IV from the VIX term structure (RVX for RUT), put skew
  fitted to 74 TWS chain snapshots, less the model's own error on the entry day. Real ONE marks (options-desk
  `trade_pnl`, 21 Oct to 4 Dec 2026) replace the model wherever they exist: 15% of trade-days.
- Check against real ONE marks: median error 1.4% of margin, p90 4.3%; calendars about 2%. Good enough for levels
  of 5-10% of margin, not for 1-2% distinctions.
- Levels are % of ONE margin, as the hub's plan cards use. A rule is replayed on the trade as actually managed up to
  the trigger, exiting at that day's mark less 0.5% of margin for the spread. "Both halves" = better than what
  happened in each half. t = mean difference over its spread, with MGN/SMSF mirror trades counted once.
- Limits: daily closes only (an intraday touch can be missed), 148 trades in one year, model marks for 85% of days.

## What the paths show

| Group | n | Win | Avg % margin | Median peak | Median give-back | Up ≥5% then closed red |
|---|---|---|---|---|---|---|
| All | 148 | 72% | +1.2 | +6.7 | 4.3 | 7 |
| A14 SPX | 43 | 77% | −0.1 | +5.6 | 1.9 | 0 |
| A14 RUT | 38 | 68% | +3.3 | +8.1 | 5.8 | 1 |
| Allantis | 14 | 71% | −0.4 | +13.9 | 11.9 | 2 |
| TimeEdge / TimeZone | 23 | 74% | +0.3 | +3.6 | 4.3 | 0 |

- **A14 winners don't give back.** 36 of 81 A14s reached +7%. None of them closed red; they finished at +12.3% on
  average after a median 9 more trading days. A fixed +7% exit lost money against what you did in both halves.
- **A14 losses come from trades that never got going**, and from long, heavily adjusted trades: 11+ adjustments
  (20 trades, −$31.5k) and 46+ days held (35 trades, −$39.2k, win rate 51%).
- **Allantis gives back most of its gains.** Median peak +13.9% around day 25-30; median close +2% at day 66.
- **Trailing stops, break-even locks and P&L stops didn't help** in any group strong enough to count (best t 1.0).
- Stock debit spreads (6 trades, 17% win) were the one clear "up then red" group; too few to set a rule.

## Rules tested against what you did

| Rule | Group | Avg a trade (1st / 2nd half) | vs actual (t) | Result |
|---|---|---|---|---|
| Target +7 (current card) | A14 RUT | 6.54 / −5.97 | −4.05 (−2.5) | |
| **Target +10** | A14 RUT | 10.78 / −4.99 | −0.92 (−1.0) | **Beats +7 in both halves → adopted.** Matches EXITS.md 2.1 (model: +2.30% vs +1.77%, both halves) |
| Target +10 | A14 SPX | 7.39 / −8.09 | −0.33 (−0.8) | Worse than holding; SPX keeps +7 (EXITS.md: +10 worse for SPX) |
| Target +7 (current card) | Allantis | 0.12 / 8.12 | +4.51 (3.7) | Card target is right; it just wasn't taken |
| **Max 45 days** | Allantis | 4.14 / 8.36 | +6.64 (2.4) | **Better in both halves → adopted** |
| Max 45 days | All trades | 3.00 / 2.29 | +1.40 (2.8) | Driven by Allantis and IF; A14 alone t 1.1, not adopted there |
| Lock 0 after +3 | All | 1.94 / 1.01 | +0.20 (0.2) | Too small to matter |
| Stop −20 | A14 RUT | 12.39 / −9.99 | −2.10 (−1.3) | Kept: t −1.3 is too weak to overturn the model test in EXITS.md |
| Close at 4th adjustment | A14 4+ adj | 6.04 / 0.97 | +1.18 (0.6) | Smaller tail but not significant; EXITS.md already stops reshaping |

## Changes built (5 Dec 2026)

1. **RUT A14 target +10% of margin** (`risk/plans.py`, card `tp_by`). SPX A14 stays +7%. A saved target still wins.
2. **Allantis closes by day 45 in the trade** (card `max_days`). Plans show "Close: days in trade" and the adjust
   gate says no (close, don't roll) once past day 45. Unknown days in trade never reads as a close or a pass.
3. **Daily marks.** After every risk refresh the hub stores each fully priced open trade's P&L
   (`review/journal.snapshot_open` into `trade_pnl`, last mark of the session wins). P&L = realised P&L from ONE's
   Detail fills at moving-average cost, less commissions, plus open legs at the IBKR mid. Trades with any unpriced leg
   or an unreadable fill are skipped, not stored as zero. Side effect: adjusted trades are now priced in the Risk
   views instead of shown as unpriced. Keys drop ONE's account number prefix (`1.A14+HV7#191` → `A14+HV7#191`) so the
   journal finds them. options-desk marks from 21 Oct to 4 Dec are copied in at deploy, so the journal's MFE/MAE and
   give-back start with six weeks of history.

## Not changed

- RUT A14 −20% stop, SPX conditional stop, no reshaping (EXITS.md, tested on 2018-26 model paths).
- TimeEdge/TimeZone: targets looked better in both halves (+10: t 2.7) but the replay can't price two expiries well
  and EXITS.md 2.4 already adds a regime exit. Revisit once the hub has a few months of its own daily marks.
- Stock and single-name option exits: 31 trades, no rule significant.
