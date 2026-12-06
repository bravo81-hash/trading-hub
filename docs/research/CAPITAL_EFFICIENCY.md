# Capital efficiency of the strategies (5 Dec 2026)

Question (Bhavik, 5 Dec): are my strategies capital efficient? Rank them, and fix the ones that aren't.

**Measure.** Return on capital = P&L ÷ (capital tied up × days held) × 365: the annualised return on the money each
trade locked up while it was open. Capital = ONE's Margin/MaxAbsRisk figure: the max loss for defined-risk trades, the
cash held for cash-secured puts. Risk-adjusted = that return ÷ the average loss of the worst 10% of trades (CVaR10),
from the model backtest. Labels: **real** = your closed trades; **model** = the replay in `INDEX_BACKTESTS.md`
(trusted for single-expiry put shapes only); **carry** = today's theta ÷ capital, what the book earns if nothing
moves (not an expected return).

Code: `research/capital_eff/journal_stats.py` (reads the hub's `/api/review/journal`), output `results_journal.txt`.

## 1. Your real record (148 closed trades, mostly Jun to Nov 2026, both accounts)

| Strategy | Trades | Win | P&L | Return on capital, a year | Note |
|---|---|---|---|---|---|
| **All** | 148 | 72% | −$5.2k | **−3%** | the Oct-Nov selloff sits inside this window |
| A14 | 81 | 73% | −$5.0k | −4.5% | uses 65% of all capital-days. SPX −9%, RUT +7% |
| Allantis (fly + call calendar) | 14 | 71% | −$2.0k | −7% | one 177-day SMSF trade lost $4.7k; the other 13: +12% |
| TimeEdge + TimeZone (short calendars) | 23 | 74% | −$6.8k | −100% or worse | little capital, but lumpy losses |
| Long-dated iron fly (IF) | 2 | 50% | −$0.6k | −5% | |
| F49 | 6 | 100% | +$3.6k | very high | 3 mirrored pairs, 10 days, one rebound: no evidence yet |
| CSPs (SMSF) | 4 | 100% | +$3.4k | +91% | one SPCX trade made +20% in 7 days |
| Stock spreads, ICs, ZEBRA, long calls | 15 | 40% | −$0.5k | negative | the Jun-Sep "S2/S3" stock option set |

Six months, one volatile stretch, and MGN/SMSF often mirror the same trade, so these are small samples.
They show *where capital went* more reliably than *what each strategy earns*.

### The clearest real finding: A14 capital grows on the losers

| A14 | Adjustments | Capital per lot at close | Trades | Return on capital |
|---|---|---|---|---|
| SPX | 0-3 | $3.2k | 16 | +175% |
| SPX | 4-10 | $5.5k | 16 | +42% |
| SPX | 11+ | **$14.5k** | 11 | **−35%** (−$20.8k) |
| RUT | 0-3 / 4-10 / 11+ | $3.0k / $3.2k / $4.3k | 6 / 23 / 9 | +146% / +53% / −82% |

SPX A14s adjusted 11+ times ended with 4.5× the capital per lot of the rest and lost $20.8k, more than the whole
A14 book lost. Partly cause and effect run the other way (bad trades get adjusted more), but the adjustments added
capital to trades that were already losing. The same shows by entry: Jul-Sep A14s entered at ≤50 DTE made +$26.6k;
those entered at 51+ DTE lost $28.3k, because they were still open (and being adjusted) in the Oct-Nov drop.

## 2. Model backtest, 2018-2026 (out of sample), return on max loss while the trade is on

| Structure | Rule | Return on capital, a year | Worst 10% average loss | Return ÷ tail |
|---|---|---|---|---|
| A14 RUT 60 | gated (VIX/VIX3M < 0.90 and VIX9D/VIX < 0.96) | **+22%** | −36% | **0.60** |
| A14 SPX 45 | gated | **+20%** | −36% | **0.56** |
| Put BWB SPX 90 | ungated | +8% | −61% | 0.13 |
| Put BWB SPX 60 | gated | +7% | −44% | 0.17 |
| F49 RUT | gated | +6% | −23% | 0.28 |
| F49 SPX | gated | +4% | −26% | 0.17 |
| A14 SPX 45 / RUT 60 | **ungated** | −14% / −8% | | |
| Calendars, fly + diagonal | | not usable (model misprices them) | | |

Tail figures are from all trades of each structure (ungated), so they are a little worse than the gated ones.
Gates pass on about 56% of Fridays; capital sits idle the rest of the time.

## 3. The open book now (carry: theta ÷ capital, a year)

| Strategy | Capital | Theta a day | Carry |
|---|---|---|---|
| F49 (6) | $56.7k | $130 | 83% |
| Allantis (3, MGN) | $28.9k | $68 | 86% |
| IF Oct '27 | $14.8k | $7 | 17% |
| CSP NVDA Dec | $15.7k cash | $11 | 26% (now deep ITM: behaves like stock) |
| CSP TSCO Jan | $3.2k cash | $2 | 24% |
| CSP NFLX Dec '27 | $6.0k cash | $1 | **7%** |
| ZEBRAs (8), BCS (2), DCS PANW | $35k | −$60 | negative (stock replacement, pays for delta) |
| IF MAR '27 (MGN:7) | **$63k** by ONE's figure | unpriced in the hub | about 44% of MGN's NAV in one trade |

SMSF: 95% of NAV tied up, the 5% stress test is over its 10% limit, and $25.5k of it is NVDA (CSP + 2 ZEBRAs).

## 4. Ranking (judgement, from sections 1-3)

1. **A14, gated, ≤ ~60 DTE, few adjustments.** Best model return on capital and best return per unit of tail.
   Your real A14s with ≤3 adjustments were the best trades in the book. Inefficient only when ungated or nursed.
2. **F49.** The best carry per dollar in the book and the smallest tail, but the model edge is modest (4-6% a year gated).
   Efficient way to hold theta; don't expect more than a cash-plus return over a full cycle.
3. **Allantis (fly + call calendar).** Your 55-trade record (Aug 2025-Jun 2026) is about +7% per 44 days, roughly
   +58% a year on capital, in a calm market. High carry now. The model can't check it, so this rank rests on your fills.
4. **Put BWB SPX 60/90.** +7-8% a year, and the 90-day version has the worst tail per dollar of return.
5. **ZEBRA.** Efficient *as stock replacement*: ~$4.8k carried about the delta of 100 NVDA shares (~$16.6k at entry), 3.5× less cash. But it is leveraged stock:
   its return is the stock pick, and the stock-option set has been negative.
6. **CSPs in the SMSF.** Fine per trade, but cash-secured means 100% of the strike is locked. The least capital-efficient
   structure you run, and long-dated ones (NFLX Dec '27, 7% carry) are the worst.
7. **Long-dated iron flies.** 17% carry on Oct '27; MAR '27 ties up the largest single block of capital in either account.
8. **Short-dated calendars (TimeEdge/TimeZone) and stock debit spreads/ICs.** Negative in your record, unpriceable by the model.

## 5. What would make them more efficient

| Change | Why | Evidence |
|---|---|---|
| **Cap A14 capital at ~1.5× entry max loss.** An adjustment that would push past it means close or roll out in time, not add risk | The 11+ adjustment SPX A14s grew to 4.5× capital per lot and lost $20.8k | real (sec. 1), causality partly reversed |
| **Only open A14 when both gates pass** (already the hub's rule since #45) | Ungated A14 is −8 to −14% a year on capital since 2018; gated +20-22% | model, out of sample |
| **Keep A14 entries ≤ ~60 DTE** | Less capital per unit of theta; the 51+ DTE entries sat through the selloff | real, confounded with timing; model uses 45/60 |
| **SMSF: put credit spreads instead of CSPs** where you don't actually want the shares | NVDA example: 170/150 put spread ≈ $8 credit on $12 of risk, ~$1.2k capital vs $15.7k for the CSP (13× less), ~2/3 of the premium kept | priced with a model at entry, judgement |
| ... and **size the spread to the same dollar risk you'd accept, not to the freed cash** | Filling the freed cash with more spreads is leverage, not efficiency. The freed cash earns interest instead | judgement |
| **No CSPs beyond ~60 DTE** | Carry falls to single digits (NFLX Dec '27: 7% a year) | real carry |
| **Re-check MAR '27 IF on MGN** (narrow the 5650 put wing or close part) | One trade = ~44% of MGN's NAV by ONE's max risk, and the hub can't price it (4 closed legs missing from the ONE report) | real |
| **Pause short-dated calendars** until the recorder has ~6 months of quotes | Negative record and the model can't price two-expiry trades yet | real + INDEX_BACKTESTS sec. 2 |
| **Portfolio margin: not worth it** | SMSF can't (IBKR Australia gives SMSFs cash accounts only). MGN qualifies (US$143k vs US$110k minimum), but A14/F49/BWB wings sit inside the PM stress range, so their requirement barely drops; the gain would be on stock and naked shorts, which MGN barely holds, and PM adds forced-liquidation risk if MGN dips under US$100k | IBKR docs, judgement |

Sources: IBKR Australia account types (SMSF = cash account, no borrowing, options up to level 3):
https://www.interactivebrokers.com/support/faq/content/ib-australia-account-types-product-1117409435 ;
IBKR risk-based margin minimums: https://www.interactivebrokers.com/support/faq/content/risk-based-margin-considerations-1163246347

## What would make this stronger
- IBKR's own margin per trade (TWS what-if or the account's maintenance margin by position) instead of ONE's max-risk figure.
- A full year of closed trades through a calm and a volatile stretch, per strategy, before reranking 2-4.
