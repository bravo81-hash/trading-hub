# Triple oversold bounce on SPY, QQQ and IWM (19 Dec 2026)

Source: Bhavik's research session with Claude ("US stock options strategy with Bollinger Bands/RSI", 19 Dec 2026),
Gemini's report on the same question, and Gemini's critique of the TradingView indicator. This page is the hub's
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
| Trend | Close above the 200-day average. |
| Oversold | Bollinger %B (20, 2) under 0.10, **and** RSI(2) under 10, **and** Stochastic %K(14, 3) under 20 ("strict"). |
| Structure | ~30 DTE call debit spread: long the at-the-money call, short the call nearest 0.25 delta. |
| Exit | First close with RSI(2) above 70 (usually 2-5 days), or the 10th trading day. No stop: the debit is the stop. |
| One at a time | One trade per ETF. A repeat signal while it is open is not an add. |
| Size | Debit = 3% of NAV (`stocks.bounce.risk_pct`). ETFs firing together split one trade's budget. |

Gemini's "loose" entry (%B < 0.10 and RSI(2) < 15 **or** %K(5, 3) < 20) is shown as "loose only" for reference.

## 2. Results (TradingView daily bars 2000-2026, entry and exit at the close)

**The ETF alone** (no options): 173 trades, 79% up, +0.91% a trade in about 4 days, profit factor 3.0.
Any day in an uptrend held 4 days: +0.15%, 57% up. Both halves: 2000-12 PF 2.6, 2013-26 PF 3.5.

**The call debit spread** (Black-Scholes; IV = 0.9 x VIX / VXN / RVX with a skew; half-spread + commission costs):

| | Trades | Win | Avg on debit | PF |
|---|---|---|---|---|
| All | 169 | 72% | +11.6% | 2.21 |
| SPY / QQQ / IWM | 60 / 57 / 52 | 75 / 74 / 67% | +12.3 / +15.3 / +6.7% | 2.33 / 3.09 / 1.54 |
| 2003-13 / 2014-26 | 81 / 88 | 72 / 73% | +10.7 / +12.4% | 2.15 / 2.26 |
| 2022-26 only | 37 | 68% | +5.4% | 1.35 |

Losing years: 2011, 2018, 2022, 2023, 2025 (each time a dip that became a trend break). Worst trades lose
almost the whole debit (IWM Jul 2011 −98%, SPY Feb 2025 −93%).

**What it does to the account** (compounding, debit as a % of equity per trade):

| Risk per trade | Every trade full size | Clusters share one budget |
|---|---|---|
| 3% | +2.4% a year, worst drawdown −14% | **+1.7% a year, −7%** (the hub's default) |
| 5% | +4.0%, −23% | +2.9%, −12% |
| 10% | +7.4%, −40% | +5.6%, −22% |

For scale, SPY buy-and-hold made about +9% a year plus dividends with a −55% drawdown. The bounce is uncorrelated
with being long all the time (it's in the market ~32 days a year), so it is an add-on, not a replacement.

## 3. Robustness (PF on the spread)

| Change | PF |
|---|---|
| Costs low / mid / high | 2.51 / 2.21 / 1.60 |
| IV 0.8 / 0.9 / 1.0 / 1.1 x the index | 2.37 / 2.21 / 2.05 / 1.91 |
| 14 / 21 / 30 / 45 / 60 DTE | 2.01 / 2.16 / 2.21 / 2.22 / 2.21 |
| Enter at the next open instead of the last hour | 1.98 |
| Loose entry (Gemini) | 1.85 (325 trades) |
| Long ATM call instead of the spread | 1.84 |

From the research session (not re-run here): Gemini's 45 DTE put credit spread on the same signals won 84% but made
+1.2% a trade (PF 1.47 at 0.20 delta); single stocks with the call spread PF 1.16 (mid costs) and 0.90 (high);
weekly bars gave too few signals; the 15:30 price matched the close's signal on 28 of 35 signal days (2024-26).

## 4. What is validated and what isn't

- **Validated:** the signal on the ETF itself (close-to-close bars, both halves, all three ETFs).
- **Model:** every option number. No recorded SPY/QQQ/IWM option quotes were used. The result survives IV and cost
  changes, but slippage on a 2-leg spread in a fast market is the main risk. Paper-trade the first signals and compare
  the fill with the hub's model debit.
- **Judgement:** the 3% default size and the cluster split (the split halved drawdown in the test).

## 5. In the hub

- Stocks → **Bounce**: one card per ETF with the four tests, the open (virtual) trade and its day count, ENTER / EXIT
  today, the model spread (strikes, debit, max gain, break-even, spreads to buy) and the last signals. Playbook view
  compares the hub rule with Gemini's version.
- Session → Enter shows the bounce line ("SPY enter", "QQQ exit" or "nothing today") next to the Index cards.
- Session → Brief → Rules → Macro lists the three bounce rules.
- IV: the ETF's own ATM IV from the hub's IV sweep when it is under 5 sessions old, else 0.9 x VIX (SPY) / RVX (IWM),
  labelled "model". QQQ has no vol index in the hub, so without a sweep IV it shows no price.
- TradingView: "Triple Oversold Bounce (BB + RSI2 + Stoch)" v4 in Bhavik's account runs the same rule (strict/loose
  switch, SPY/QQQ/IWM scanner, time-gated alerts). Its signals matched the research code bar for bar.
