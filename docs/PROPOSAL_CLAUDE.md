# PROPOSAL_CLAUDE.md: merged app structure and navigation (Phase 2, blind)

Claude, 2 Dec 2026. Written from FEATURES.md v2 and the app code, without seeing Grok's proposal.

**Idea in one line:** organise by the question Bhavik is asking ("what do I do today", "is my book right", "how much can I lose", "what's the market doing", "what should I open"), not by which old app a feature came from. Seven sections, one landing cockpit, a gear menu for rules/system/guide, and one order-staging area that looks and behaves differently from everything else.

## 1. Top-level sections

| # | Section | Job |
|---|---|---|
| 1 | **Today** (landing) | Cockpit. Tiles: can I open anything + limits (H1), do-today actions (H3), today's pick (F8/F9 summary), book health (green/amber/red from A5 banners), today's P&L (B1), readiness + regime row (D1–D3 summary), event ribbon and overnight (D5), entry alerts (F10). Every tile clicks through to its full page. |
| 2 | **Book** | Positions and reconciliation: IBKR truth, IBKR↔ONE, ONE↔OptionStrat, fills and ONE import files, naming. |
| 3 | **Risk** | Greeks, assignment, margin, trade cards, book graph, what-ifs, trade plans, capital use, limits. |
| 4 | **Market** | Conditions, breadth, sectors, cross-asset, calendar, seasonality, and the volatility pages. |
| 5 | **Index trades** | SPX/RUT scanners and today's pick. Each candidate has a "Stage…" button that hands a frozen ticket to section 7. |
| 6 | **Stocks** | PV scan, evidence, replay, options structurer, diagonal finder, roll monitor. |
| 7 | **Journal & performance** | P&L, NAV, scoreboard, trade journal, evidence, backtests, scanner records. |
| — | **Stage** | The only order-capable page (see 4). Set apart on the right of the nav, amber. |

Secondary menu (gear icon): **Rules**, **Data & system**, **Guide**.

## 2. Where each feature goes

| Section → sub-pages | Feature IDs |
|---|---|
| Today | H1, H3, J2, D5, F10, I5 (badges, app-wide); tiles read from A5, B1, D1–D3, F8/F9 |
| Book → Positions · IBKR↔ONE · Adjustments · ONE↔OptionStrat · Fills & import · Naming | A1–A12, A16 |
| Risk → Greeks · Trade cards · Book graph · What-if · Plans · Capital & margin · Limits | C1–C11 |
| Market → Conditions · Breadth & sectors · Cross-asset · Calendar · Seasonality · Vol (term structure, skew, surface, expected moves, IV) | D1–D4 (D4a–f), D6, D7, E1–E6 |
| Index trades → Today's pick · Put BWB / A14 · F49 · 130-day fly + diagonal · Calendars · Details | F1–F9, F11, F12, F14, F15, H4, H6 |
| Stocks → Scan · Evidence · Ticker detail & replay · Options structurer · Diagonals · Hedge · Held | G1–G9, G13, G15, G16 |
| Stage | J1, A13 |
| Journal & performance → P&L today · Weekly/monthly · NAV · Scoreboard · Trade journal · Evidence · Backtest · Scanner records | B1–B9, I1 (I1a–j), I2–I4, G10a–d, L5 |
| Rules | H2, H5 (limit editing for C10) |
| Data & system → Connections · Recorder · Data sources · Freshness · Share & export · Settings · CLI | K1–K11, N1–N9, L1–L4, F13, A14, A15, A17, G11, G12, G14 |
| Guide | M1–M3 |
| Global status bar | D8 |

## 3. Overlaps

1. **Recon and ONE import (A2–A4, A9):** TM's engine wins. OD's fold-in is removed, which fixes BUG-3, BUG-14, BUG-15.
2. **Today's P&L (B1 vs B2):** TM's `reqPnLSingle` is the headline number; OD's method is a "check" column, with the difference flagged when over a tolerance. **NAV (B3):** one table; Flex statements (B5) are the authority, live capture fills today only; `nav_history.json` imported once.
3. **Risk (C1–C7):** complementary, one Risk section; TM's Greeks table on top, OD's graphs below.
4. **SPX structures:** one engine per structure family. Put BWB = OD A14 scanner plus FLY's filters (skew test, short-delta grid). 130-day fly + diagonal = FLY's live chain (needed to stage), OD's model pricing as the fallback when TWS is off. Calendars = OD pair ranking plus FLY's strategy filters. **One "Today's pick"** = OD's edge-per-day ranking plus FLY's verdict, ranked alternatives and plain-English reason (H6).
5. **Regime (D1–D3):** not blended into one score. One Conditions panel, three labelled rows: trend regime (PV), big-move signals (FLY, marked *validated*), VIX readiness (OD). Shared inputs fetched once.
6. **IV history (C3, E2, E5):** one `iv_daily` table with a `source` column (IBKR / Yahoo sweep / recorded surface). OD surface recorder kept as is.
7. **TWS (K1):** one connection service on `ib_async`, one port setting (default 7496 live), fixed client-ID plan (fixes BUG-9, BUG-10). Read connections are `readonly=True`.
8. **Calendars, pricing maths, scheduler, launcher, single-instance guard (N2–N6, A14):** one shared `core/` copy each; one scheduler runs TM's cycle, OD's updates and PV's IV sweep.
9. **SMSF rules (F11):** one rule set, the union of PV's and FLY's, with both apps' tests.
10. **Sharing (L1–L4):** kept, all under one "Share & export" page, sharing one privacy scrub.
11. **Held positions (A12, G7c):** one positions service from A1 feeds Book, Risk, Stocks and Stage.

## 4. Order staging kept separate

- **Visually:** amber section, separate from the main nav, with a permanent **LIVE / PAPER** badge and account name. The page shows a frozen ticket (legs, prices, conflict check A13), not a live scanner.
- **Flow:** a scanner's "Stage…" button creates a ticket; Stage shows it; a confirm checkbox plus typed account name enables the button. No staging from any other page.
- **Code:** a single `orders/` module is the only code allowed to call `placeOrder`, enforced by a test (PV already has one). `transmit=False` hard-coded and asserted. Own client ID (77). A setting can switch staging off entirely.

## 5. Tech stack

Build on **OD's Flask + vanilla JS SPA**: it's the biggest, newest UI, already uses `ib_async`, has sub-tabs, badges and dark/light theme. **Plotly.js** for new charts, because PV and FLY already build Plotly figures in Python and the backend can send that JSON straight to the page, which saves rewriting their payoff and risk charts. OD's own charts stay until replaced. **Storage:** one SQLite database (WAL), one settings file plus a local override file, secrets in Windows Credential Manager via `keyring`. **Retired:** Streamlit (PV, FLY) and TM's stdlib server. Their engine modules are kept as Python packages; only their UI is rewritten. All state-changing routes are POST with a token (BUG-16). All decision dates in US Eastern.

## 6. Navigation details

- **Status bar (always visible):** SPY/QQQ/IWM/VIX, ET and Melbourne time, session state, TWS badge (port, live/paper), data-freshness dot per source, book-health dot.
- **Global account picker:** All / each account; every page filters by it.
- **Ticker drawer:** search any ticker (Ctrl+K) to open a side panel with everything about it: position, Greeks, expected move, PV scan detail, journal notes. Saves hopping between sections.
- **Keys:** 1–7 jump to sections, Ctrl+K command palette for any sub-page.
- **Sub-pages:** a second tab row, as in OD; deep links by URL; count badges on sections and sub-pages (I5); "ℹ How this works" on every panel (M3).

```
[Today][Book][Risk][Market][Index trades][Stocks][Journal]    [STAGE ▲]  ⚙
SPY ▲0.4  VIX 14.2 | 10:42 ET / 02:42 MEL | TWS 7496 LIVE ● | data ● | book ●
Today: [Can I open?][Do today 3][Pick: A14 RUT][Book: 1 amber][P&L +$412][Regime][Events]
```

## 7. Proposed drops

OD P&L & Recon fold-in (replaced by TM's engine). Random TWS client IDs (F14 "New random ID"), replaced by the fixed plan. FLY and PV demo modes become one demo mode. `options-desk/site/` becomes build output only. All `_backup_*` folders and the one-off NAV seed code. I4 (September report) archived, not ported.

## 8. Open questions for Bhavik

1. Do you use the Stocks (PV) side daily? If only weekly, it could move into the gear menu to keep the top bar shorter.
2. Should staging stay in the app (isolated as above) or remain a separate small app?
3. Laptop only, or do you also need the work PC copy (L2) and the cloud copy (L3) after the merge?
4. Which "today's P&L" do you trust now, TM's or OD's?
5. Default account view on open: All, or one account?
