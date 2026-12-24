# TradingView alongside the hub

TradingView (TV) is the study and prep tool at work, and a second screen during live markets. The hub stays the
source of truth for anything that needs IBKR or ONE (positions, risk, P&L, the Index board, staging). TV copies
of hub rules are labelled as mirrors; where they differ, the hub wins.

## 1. Scripts in TradingView (reviewed 5 Dec 2026)

New, saved next to the old ones (nothing overwritten or deleted):

| Script | What it is |
|---|---|
| **Hub Vol Gates (A14)** | VIX/VIX3M (gate < 0.90; bands 0.834 / 0.90 / 1.00), VIX9D/VIX (gate < 0.96, readiness step at 0.90), SKEW amber **under** 122. Table with PASS/FAIL/n-a and an A14 verdict; alert conditions for each crossing. Uses CBOE symbols on the chart's timeframe. |
| **PV Screener (hub v2.5.2)** | Copy of "PV Screener (PA v3)" brought to the hub's Stocks rules: DiagMode with the v2.5.1 hysteresis (no daily flapping), 'up' band now 0.60-0.65d, new DaysToEarnings column. Evidence inputs checked against the hub's seed: unchanged. |
| **Earnings & Ex-Div Timing (hub)** | Chart lines for the next earnings and ex-dividend date (announced, or estimated from the last four and marked "est."), table with days to each, whether a 45 DTE short leg spans earnings (hub: CHECK), last Friday expiry before earnings, dividend size. Screener columns: DaysToEarnings, EarnInDTE, DaysToExDiv, DivAmount, DivPctOfPrice. |
| **Triple Oversold Bounce (BB + RSI2 + Stoch)** (19 Dec 2026, v5) | Mirror of Stocks → Bounce (G18): strict/loose switch, rising 50-day switch (on), BUY only on a new trade (grey dot for a repeat), EXIT on RSI(2) > 70 or 10 days, SPY/QQQ/IWM scanner with a cluster warning, alerts that fire only 15:30-15:48 ET on the live bar (set them "Once per bar"). Early-close days get no alert. |
| **Index Dip Buy (hub)** (25 Dec 2026) | Mirror of Bounce → Every dip (G30): buy, second half, sell or hold for SPY, QQQ and IWM in one table, with dividend-adjusted daily bars. Use it on a daily SPY chart with one alert, "Any alert() function call": it speaks after the US close and only when there is an order for the next open. Source: `docs/tradingview/index-dip-buy.pine`. |

Old scripts:

| Script | Verdict |
|---|---|
| IVTS = VIX/VIX3M | Outdated. Pulls 1-minute data, so on a daily chart history is short; lines at 0.90/0.95/1.00 miss the hub's 0.834 steep line; no VIX9D/VIX or SKEW. Replaced by Hub Vol Gates. |
| VIX - Z score | Fine as context (not a hub gate). Uses `lookahead_on` on daily data: on an intraday chart its history shows each day's final close early. |
| SDEX, TDEX and VIX Signals | Context only, not in the hub. TDEX is plotted but not in the bias sum (looks deliberate). |
| PV Scanner v2.4.9 · Screener (v1) and PV Screener (PA v3) | Superseded by PV Screener (hub v2.5.2). |
| Multi-Strategy Options Screener (MSOS) | Heuristic, never tested, overlaps the hub. Bug: `primary_strategy` is a `var` never reset, so once a setup shows it sticks after the scores fall. It has no plots, so the Pine Screener can't use it. Suggest retiring. |

## 2. Hub fix found in the review

The Index board warned on SKEW **at or above** 122. The backtest (INDEX_BACKTESTS.md s4, `filters_fix.txt`) found the
**low** tercile (SKEW under ~122) was the losing one for A14 SPX 45 (holds out of sample). The warning is now amber
**under** 122. Before this fix it was amber almost every day (SKEW is usually 130-160) and silent on the bad days.

Two lines exist for VIX9D/VIX on purpose: 0.90 steps A14 size down one (Market readiness), 0.96 is the Index board gate.

## 3. Watchlists for prep and live use

TV-native, no automation needed (fastest at work):
- Pine Screener, watchlist "Liquid 100" (or an STFS list), indicator *PV Screener (hub v2.5.2)*, filter Long = 1, or DiagReady = 1.
- Same with *Earnings & Ex-Div Timing (hub)*, filter DaysToEarnings ≤ 14 or DaysToExDiv ≤ 10 for CSP / covered-call timing.

Auto-updating positions list (Bhavik chose this, 5 Dec): after each positions cycle the hub writes
`data/tradingview/positions.txt` (TradingView import format, one section per account alias, no account IDs).
A daily scheduled Claude run copies it into the "Hub · Positions" watchlist, adding and removing symbols so the list
matches. Your own "My Positions" list is never touched. Scans stay on demand in TradingView (above).

## 4. What to move from the hub to TradingView (recommendation, nothing changed)

- **Keep in the hub:** anything from IBKR or ONE: positions, risk, P&L, reconciliation, Index board and gates (live TWS
  levels), journal, staging.
- **Let TV do:** price and level alerts (they run on TV's servers when the PC is off and reach the phone), long chart
  history, and intraday "what is breaking out now" with the PV screener during live hours. Then the hub's Stocks scan can
  run once after the close instead of during the session, which takes the heaviest job off the live hub.
- **Market → Volatility** (3.3 screens tall) could drop its long history charts in favour of a TV layout link and keep
  only today's numbers and gates.
- One source per number: gate verdicts come from the hub; the TV gates indicator is a mirror for when the hub isn't there.

## 5. Webhooks into the hub (read-only)

TV can only post to a public address on port 80/443 and can't add headers. The hub must stay localhost-only, so:

- A separate listener, `python -m trading_hub.alerts.receiver`, on 127.0.0.1:8801 answers only `POST /tv/<secret>` and
  stores the alert as a note (table `tv_alerts`). Everything else is 404, nothing is read back out, body cap 4 KB, 30 a
  minute, optional allowlist of TV's four sender IPs (`tradingview.require_tv_ips`). It can't place or stage orders.
- The hub shows them at `GET /api/alerts/tradingview` (no screen yet).
- Secret: 24+ random characters in the OS keyring (`keyring set trading-hub tv_webhook`), or
  `tradingview.webhook_secret` in settings.local.yaml. Without it the listener refuses to start.
- Reaching it: a tunnel to 127.0.0.1:8801 only. Tailscale Funnel (`tailscale funnel --bg 8801`, stable
  `https://<pc>.<tailnet>.ts.net`) or a named Cloudflare Tunnel (sets `CF-Connecting-IP`, so the IP allowlist works).
  Never forward port 8800.
- In TV: webhook URL `https://<tunnel>/tv/<secret>`, message JSON such as
  `{"ticker":"{{ticker}}","kind":"pv","msg":"{{strategy.order.comment}}"}` or plain text. TV requires two-factor
  sign-in before it allows webhooks, and webhook alerts can't be created through the Claude connector.
