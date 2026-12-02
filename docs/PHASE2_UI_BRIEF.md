# PHASE2_UI_BRIEF.md: blind UI mock of the Desk screen

> **Done 2 Dec 2026.** Both mocks and the chosen `MOCK_DESK_FINAL.html` now live in `docs/design/`. Paths below are as written at the time.

Same brief for Claude and Grok. Written 2 Dec 2026.

## The rule: blind
Make your mock **on your own**. Don't look at the other bot's mock until yours is saved.

## What to mock
The **Desk** tab (landing page) of the merged app, as agreed in `PROPOSALS.md` ("Approved" section and part 2). Read those two parts first; they are the spec.

Must show:
- **Top bar:** tabs `Desk · Positions · Risk & P&L · Market · Index · Stocks · Review │ Stage` (Stage amber, set apart, badges with due counts), account picker (showing MGN), TWS pill (connected, LIVE/PAPER, read-only lock), freshness chips per source, SPY/QQQ/IWM/VIX, ET and Melbourne clocks with session phase and last-hour countdown, ⚙, search.
- **KPI tiles:** open risk % NAV vs limit, today's P&L (OD method, IBKR figure as a small check value), net delta and theta, margin headroom, items due, reconciliation status.
- **Do today** table (exit / close / decide / adjust, with status pills).
- **Regime strip:** three separate pills (trend regime, big-move signals marked "validated", VIX readiness size call) with sparklines.
- **Event ribbon** (next releases in ET) and **alerts** (assignment risk, ghost/busted trades, entry alerts).
- **Today's pick** tile linking to Index.
- One **drawer** shown open on the right (e.g. a clicked do-today row: legs, Greeks, plan, payoff mini-chart), to show how drill-down works.

## Rules
- **One self-contained HTML file.** Inline CSS and JS. Charts with ECharts from a CDN (`cdn.jsdelivr.net/npm/echarts@5.5.0`); no other external files.
- **Fake but realistic data** (SPX/RUT A14 put BWBs, calendars, a stock diagonal). No real account IDs or NAV.
- **Dark theme first**, fits 1440×900 without scrolling; should still read on a 1280-wide laptop.
- Static: clicks don't need to work, except opening/closing the drawer if cheap.
- Keep it cheap: one screen only, no framework, no build step.

## Where to save
- Grok: `MOCK_DESK_GROK.html` (give it to Bhavik to put in `merge-docs/mocks/`).
- Claude: `merge-docs/mocks/MOCK_DESK_CLAUDE.html`.

Bhavik opens both side by side and picks one, or says "A's layout with B's tiles". The winner becomes the design reference for every other screen.
