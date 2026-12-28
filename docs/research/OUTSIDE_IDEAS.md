# Strategy ideas from outside, checked (28 Dec 2026)

Bhavik asked Gemini and Meta Muse to find strategies on their own, first without seeing the hub, then with it. This page checks what
they brought. Gemini is below; Muse follows when its answer is in. Scripts and output: `research/outside_bt/`.
Daily Yahoo bars adjusted for dividends, 3 Jan 2007 to 24 Dec 2026, 0.05% a side, T-bill interest on idle cash, no tax.

S1 and S2 were first rebuilt from Gemini's written rules. Its own script and five trade lists came later the same day.

## Its own script and trade lists
- Run on fresh Yahoo bars, its script gives its Part 1 table and four trade lists back exactly, dates and weights included, but only
  when three days the US market was shut in 2026 are left in (25 May, 7 September, 26 November; Yahoo has a VIX bar on them). They shift
  its 210-day look-back. Without them S2 made 1.4% in 2026, not 3.9%, and 6.5% a year since 2007, not 6.7%. The rest barely moves.
- The dips list matches the hub's own code on 418 of 419 trades.
- No look-ahead was found.
- The script holds only the three kept strategies. The failed ideas in its table (dual momentum, sectors, put spreads, SVXY and
  others) have no code, so those rows are unchecked.
- No verdict changes.

## Verdicts

| Idea | Gemini's figure | Re-run | Verdict |
|---|---|---|---|
| S1 volatility-managed SPY, up to 1.0x | 9.4% a year, worst fall −33%, Sharpe 0.65 | 9.4%, −32%, 0.66 | Arithmetic right, **edge not there**. Don't add |
| S1 up to 1.5x on margin | 11.2%, −37%, 0.64 | 11.0%, −38%, 0.64 | **No.** Loses to plain SPY before 2007 |
| S2 trend rule on six funds | 6.7%, −9%, 0.73 | 6.4%, −9.5%, 0.69 | **Worth a small card**, as a diversifier |
| S3 25-delta cash-secured puts on SPY | 6.9%, −23%, modelled | Same with its assumptions. Real put-selling index: 7.1%, −37% | **Not proven**: it rests on the assumed option price |

### S1: volatility-managed SPY
- Since 2007 it beat a fixed mix with the same swings (9.4% against 7.8%), but the extra 1.4% a year is not proven (t = 1.2; about 2 is
  the usual bar). Since 2017 it is 0.5% (t = 0.5).
- Years Gemini did not look at: 1989 to 2006 it made 10.1% against 11.1% for simply holding its average weight (88%) in the S&P, with the same worst fall (−42%).
  The 1.5x version fell 51%. From 1962 to 1988 it added 0.1% a year (t = 0.2).
- It beat SPY in 4 of 20 years. The good result rests on 2008. Published work agrees: Cederburg and others (2020) find such portfolios
  generally do no better than the plain ones when run in real time.
- The S&P under its 200-day average, which the hub already shows as a light, had smaller falls in both periods (−21% and −16%).

### S2: trend rule on six funds
At each month end hold SPY, EFA, IEF, TLT, GLD and DBC only where the 210-day return beats T-bills, sized (20% / 6) ÷ 60-day
volatility, never over 100% in all, the rest in T-bills.
- Against SPY: 14% of its moves, +3.5% a year beyond that (t = 2.8). Against the same six funds always held: +2.3% (t = 2.8).
- 2008 +7%, 2022 −2%. In SPY's twelve worst months it lost 0.8% on average, SPY 9.7%.
- Holds up a day late, at double costs, on other days of the month (5.4% to 6.3%) and with other lengths (5.7% to 7.8%).
- 1992 to 2006, five stand-ins without gold: 9.4% a year, worst fall −10%; +1.6% over always holding them (t = 1.5).
- **Limits.** It made less than half of SPY. Since 2017 it made 7.0%, the same as 37% SPY and 63% T-bills, though with a smaller fall
  (−9.5% against −13%). Gemini chose the six funds knowing how they did. As 20% of a SPY book it raised the return from 9.1% to 10.1%
  against 20% in T-bills, and barely changed the worst fall.
- In Australian dollars, unhedged, the swings are 13% and the worst fall −30%: the currency is most of the risk.
- Gemini's feature list names other funds (QQQ and UUP for EFA and IEF). The rule tested is the one above.

### S3: selling puts on SPY
The CBOE put-selling index uses real prices. Since 2007: 7.1% a year, worst fall −37%, nothing beyond its share of the market
(+0.1% a year, t = 0.1). It lost 27% in 2008 where Gemini's model lost 5%. That index sells at the money, so it is not the same trade,
but the gap says the model was kind. 
On Gemini's own model the trade does make about 3 to 4% a year beyond its market share (t over 3), but that comes from pricing the put 1.3 volatility points **above**
the VIX. On 13 recorded days in October 2026 the real 25-delta SPX put sat 0.8 points **below** it. Priced that way about 1.4% is left
(t = 1.6), and at 10% under the VIX nothing (`csp_vol.py`). Thirteen days are few: a lead for a test on recorded prices, not a trade.

The hub's cash-secured put card is on single stocks and has its own test.

## What Gemini said about the hub's tests

| Point | Check |
|---|---|
| The bounce test used bars without dividends | **Right, and it matters.** On adjusted bars the spread's profit factor since 2022 drops from 1.97 to 1.42 (+10.5% to +5.9% a trade). Over all years 3.01 to 2.57. BOUNCE.md is noted |
| The bounce test only fills at the close | Wrong. The next-open fill is in BOUNCE.md. On adjusted bars it gives 2.20 over all years, 1.42 since 2022 |
| The dips test can go over 100% and pays no interest on cash | Right: 31 days over 100% since 2007. With the cap and T-bills: 4.8% a year, worst fall −6%. That is +2.6% a year beyond its market share since 2007 (t = 3.3), but +1.6% since 2017 (t = 1.3). The live page already holds the SMSF to its free cash |
| Pricing off the spot instead of the forward spoils the index tests | **Makes no difference for A14.** SPX 45 days, gated: +1.21% a trade as it was, +1.34% with the forward. RUT 60: +1.57% and +1.54%. It may matter for the long two-expiry trades, which are already marked unreliable |
| A14 has no edge | Half right. It quoted the ungated SPX figures and left out the RUT record (+$2,220 on 38 trades). But gated SPX is +1.2% with a range from −0.4% to +2.5%, and −0.5% at double slippage. RUT stays positive at double slippage (+0.5%), range including zero |
| The 40-week macro rule is weak | **Right as a portfolio.** +2.3% a trade is true, but run with real money: 3.6% a year since 2007, worst fall −38%, and 3.0% since 2017, about what cash paid. No edge beyond its market share (t = −0.1). With 1/24 in each fund: 3.3%, −14% |
| Managed futures at 10%, paid from the account, was never tested | Right. SPY with 10% in the three funds since March 2022: 13.6% a year, worst fall −18%. With 10% in T-bills instead: 13.5%, −20%. About neutral so far |
| Leaders: use SPMO | Fair, and the page already says so. SPMO since November 2015: 16.8% a year against 14.0% for SPY, not proven (t = 1.1), fell 31% against 34% |

## Faults in Gemini's own answer
- Several crisis figures in its second table did not come from its script. Running it gives −22.7% for S1 at 1.5x in 2008 where the table says
  −28.0%, −22.4% for S3 in March 2020 (table −14.8%) and +0.6% for the 40-week rule in 2008 (table −11.4%). Don't use that table's crisis column.
- S1's confidence rose from 75% to 85% and S2's from 70% to 80% with no new test.
- Its A14 model loses everything (−63% a year), which is a fault of the model. It left that out and showed the hub's own figures instead, and said so.
- The tax idea (a badge for the 50% discount after 12 months) uses rules that are ending: see below.

## Its eight features

| Idea | State |
|---|---|
| Book before and after a new trade | Partly there: Stage says how many lots fit the bad day and crash limits. S&P exposure and margin before and after are missing |
| One budget over all strategies | Missing. FALLING.md already says nothing adds them up |
| Rebalance card for S1 and S2 | S2 only |
| Compare hold, roll, halve, close on one graph | There: Manage and the Modeler |
| Fill against mid | There: Review, Signal log |
| Wheel ledger | Partly there: the hub follows a trade through its rolls inside one ONE trade |
| Australian tax badge | Not as described. For individuals and trusts the 50% discount ends for gains from 1 July 2027 (enacted 26 June 2026 according to PwC). Super funds keep their one-third discount. Ask the accountant |
| Record option chains daily | There for SPX and RUT at 15:40 ET. SPY is not recorded |

Sources: PwC, https://www.pwc.com.au/tax/tax-alerts/cgt-and-housing-tax-reform.html; on volatility-managed portfolios,
https://alphaarchitect.com/2021/06/17/the-performance-of-volatility-managed-portfolios/.
