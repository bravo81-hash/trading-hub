# Triple oversold bounce on SPY, QQQ and IWM (19 Dec 2026)

Source: Bhavik's research session with Claude ("US stock options strategy with Bollinger Bands/RSI", 19 Dec 2026),
Gemini's report on the same question, Gemini's critique of the TradingView indicator, and Gemini's later note on
Supertrend and moving-average filters (which led to the rising 50-day filter). This page is the hub's
independent re-check, run with the hub's own signal code (`backend/trading_hub/stocks/bounce.py`) so the screen and
the research can't drift apart. Script and full output: `research/bounce_bt/`.

**Verdict: worth trading, small.** The signal is real and held up in both halves of 26 years. The option layer is
model-priced, so paper-trade a few signals against real fills first. It is in the market about 30 days a year, so it
adds a few % a year to NAV at sensible size: a satellite next to A14, not a core strategy.

## 1. The rule

Daily bars, decided after 15:30 ET on the forming bar (the hub reads it from TWS; TradingView alerts fire 15:30-15:48).

| Part | Rule |
|---|---|
| Universe | SPY, QQQ, IWM only. Single stocks failed (below). |
| Trend | Close above the 200-day average, **and** the 50-day average higher than 10 sessions ago (added 19 Dec). |
| Oversold | Bollinger %B (20, 2) under 0.10, **and** RSI(2) under 10, **and** Stochastic %K(14, 3) under 20 ("strict"). |
| Structure | ~30 DTE call debit spread: long the at-the-money call, short the call nearest 0.25 delta. |
| Exit | First close with RSI(2) above 70 (usually 2-5 days), or the 10th trading day. No stop: the debit is the stop. |
| One at a time | One trade per ETF. A repeat signal while it is open is not an add. |
| Size | Debit = 3% of NAV (`stocks.bounce.risk_pct`). ETFs firing together split one trade's budget. |

Gemini's "loose" entry (%B < 0.10 and RSI(2) < 15 **or** %K(5, 3) < 20) was shown as "loose only" for reference until 28 Dec 2026. Bhavik had
the note removed: about twice the trades, a lower profit factor, and nothing to do on it.

## 2. Results (TradingView daily bars 2000-2026, entry and exit at the close)

Full output: `research/bounce_bt/results.txt` (with the 50-day filter) and `results_no_slope.txt` (without).

**The ETF alone** (no options): 143 trades, 83% up, +1.14% a trade in about 4 days, profit factor 5.3.
Any day in an uptrend held 4 days: +0.15%, 57% up. Both halves: 2000-12 PF 6.3, 2013-26 PF 4.7.

**The call debit spread** (Black-Scholes; IV = 0.9 x VIX / VXN / RVX with a skew; half-spread + commission costs):

| | Trades | Win | Avg on debit | PF | Without the 50-day filter |
|---|---|---|---|---|---|
| All | 140 | 76% | +13.9% | **2.85** | 169, 72%, +11.6%, 2.21 |
| SPY / QQQ / IWM | 51 / 49 / 40 | 78 / 76 / 73% | +16.4 / +14.8 / +9.7% | 3.88 / 3.16 / 1.91 | 2.33 / 3.09 / 1.54 |
| 2003-13 / 2014-26 | 68 / 72 | 77 / 75% | +14.5 / +13.3% | 3.19 / 2.59 | 2.15 / 2.26 |
| 2022-26 only | 29 | 76% | +11.0% | 2.02 | 1.35 |

**Checked again 28 Dec 2026 on bars adjusted for dividends** (`research/outside_bt`, IWM's volatility from VIX): the ETF result holds, the
spread's profit factor goes from 3.01 to 2.57 over all years and from 1.97 to **1.42 since 2022**. The table above uses bars that are not adjusted, so
their recent years are too kind.

The 50-day filter drops 29 trades, mostly dips taken while the trend was rolling over (2011 turned from −10% to +8%
a trade, 2022 from −23% to −6%). 2018 and 2023 still lost. Worst trades still lose most of the debit (QQQ Feb 2025
−91%, IWM Oct 2018 −82%).

**What it does to the account** (compounding, debit as a % of equity per trade):

| Risk per trade | Every trade full size | Clusters share one budget |
|---|---|---|
| 3% | +2.5% a year, worst drawdown −11% | **+1.6% a year, −7%** (the hub's default) |
| 5% | +4.0%, −18% | +2.6%, −12% |
| 10% | +7.6%, −33% | +5.1%, −22% |

Sharing the budget across ETFs that fire together cuts growth about as much as drawdown (growth per unit of
drawdown ≈ 0.22 either way), so it is a cap on one bad day across all three, not an edge. The research session found
the same. For scale, SPY buy-and-hold made about +9% a year plus dividends with a −55% drawdown; the bounce is in the
market ~26 days a year, an add-on, not a replacement.

## 3. Robustness (PF on the spread, 50-day filter on)

| Change | PF |
|---|---|
| Costs low / mid / high | 3.27 / 2.85 / 2.01 |
| IV 0.8 / 0.9 / 1.0 / 1.1 x the index | 3.04 / 2.85 / 2.63 / 2.47 |
| 14 / 21 / 30 / 45 / 60 DTE | 2.49 / 2.72 / 2.85 / 2.90 / 2.89 |
| Enter at the next open instead of the last hour | 2.53 |
| Loose entry (Gemini) | 2.02 (287 trades) |
| Long ATM call instead of the spread | 2.25 |

From the research session (not re-run here): filters Gemini suggested all tested worse or no better: daily
Supertrend (bearish on 158 of 169 signal days), weekly Supertrend instead of the 200-day (PF 1.86), price above the
50-day (22 trades left), 8/21 EMA (18 left), golden cross (removed nothing), rising 200-day (2.17), and a close above
the 5-day exit (2.84 → 2.38). Dropping RSI(2) and keeping %B + Stochastic + the 50-day filter was the runner-up (PF 2.48,
more trades). Gemini's 45 DTE put credit spread won 84% but made +1.2% a trade (PF 1.47); single stocks with the call
spread PF 1.16 (mid costs); weekly bars gave too few signals; the 15:30 price matched the close's signal on 28 of 35
signal days (2024-26). TradingView's Strategy Tester trades shares, not the spread, so it can't judge the exit.

## 4. What is validated and what isn't

- **Validated:** the signal on the ETF itself (close-to-close bars, both halves, all three ETFs).
- **Model:** every option number. No recorded SPY/QQQ/IWM option quotes were used. The result survives IV and cost
  changes, but slippage on a 2-leg spread in a fast market is the main risk. Paper-trade the first signals and compare
  the fill with the hub's model debit.
- **Judgement:** the 3% default size and the cluster split (the split halved drawdown in the test).

## 5. In the hub

- Stocks → **Bounce**: one card per ETF with the five tests, the open (virtual) trade and its day count, ENTER / EXIT
  today, the model spread (strikes, debit, max gain, break-even, spreads to buy) and the last signals. Playbook view
  compares the hub rule with Gemini's version.
- Session → Enter shows the bounce line ("SPY enter", "QQQ exit" or "nothing today") next to the Index cards.
- Session → Brief → Rules → Macro lists the three bounce rules.
- IV: the ETF's own ATM IV from the hub's IV sweep when it is under 5 sessions old, else 0.9 x VIX (SPY) / RVX (IWM),
  labelled "model". QQQ has no vol index in the hub, so without a sweep IV it shows no price.
- TradingView: "Triple Oversold Bounce (BB + RSI2 + Stoch)" v5 in Bhavik's account runs the same rule (strict/loose
  switch, rising 50-day switch on by default, SPY/QQQ/IWM scanner, time-gated alerts). Its signals matched the research
  code bar for bar. `stocks.bounce` rules `use_slope: false` in the hub gives the v4 rule.
- The plain dip (trend + RSI(2) only) in shares, for one look a day after the close: [DIPS.md](DIPS.md).
