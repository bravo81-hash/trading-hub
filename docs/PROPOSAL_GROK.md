# PROPOSAL_GROK.md: merged app structure and navigation (Phase 2, blind)

Written by Grok for Bhavik, 2 Dec 2026, from `FEATURES.md` v2 and `PHASE2_BRIEF.md` only. I did not read `PROPOSAL_CLAUDE.md` or `PROPOSALS.md`.

## 1. Top-level sections
Eight tabs, ordered by how a trading day runs. System (settings, data sources, sharing, guide) sits behind a ⚙ icon in the top bar, not in the tab row.
- **Desk (landing):** am I allowed to trade, what needs doing now, how is the market. One screen, charts and tiles, no scrolling.
- **Positions:** IBKR as truth, ONE and OptionStrat checked against it, adjustment mode, import files.
- **Risk & P&L:** Greeks, risk graphs, what-ifs, today's P&L, NAV, weekly grid.
- **Market:** regime, VIX conditions and warnings, breadth, sectors, vol surface and skew, expected moves, calendar, seasonality.
- **Index:** SPX/RUT structure scanners (A14 put BWB, 40/30 fly + call diagonal, calendars) and one "today's pick".
- **Stocks:** PV scan, evidence, options structurer, held structures, diagonal and roll tools.
- **Review:** journal, evidence, backtest, track records, guide, learn and quiz.
- **Stage:** the only place that can stage orders. Visually walled off (section 4).

**Desk shows:** a last-hour banner (ET and AEDT clock, "38 min left in 14:30–16:00 ET", early-close aware); six KPI tiles (open risk % NAV vs limit, today's P&L, net delta and theta, margin headroom, trades due, reconciliation status pill); the "do today" list (H1/H3, compact table with status pills and due badges); a regime strip (risk-on/off, VIX, readiness size call) with sparklines; the event-risk ribbon; today's pick tile (links to Index); alerts (assignment risk, ghost or busted trades). Every tile opens a drawer or jumps to its tab.

## 2. Where each feature goes
| Section | Feature IDs |
|---|---|
| Desk | C10, D5, H1–H3, H5, I5, J2 |
| Positions | A1–A12, A15, C11, G7c |
| Risk & P&L | B1–B5, B7–B9, C1–C9 |
| Market | D1–D4, D4a–D4f, D6, D7, E1–E4 |
| Index | A13, F1–F10, F14, F15, H4, H6 |
| Stocks | E5, G1–G6, G7a, G7b, G7d, G8, G9, G13, G16 |
| Review | B6, G10a–G10d, I1, I1a–I1j, I2, I3, L5, M1–M3 |
| Stage | J1 |
| Global bar | D8, F11 |
| System (⚙) | A14, A16, A17, E6, F12, F13, G11, G14, G15, K1–K11, L1–L4, N1–N9 |
| Proposed drops | G12, I4 (section 7) |

## 3. How overlaps are resolved
1. **Reconciliation + ONE import (A2–A4, A9):** TM's engine wins whole (completeness check, quarantine, advisor allocation, staleness guard, banners). OD's fold-in is not ported. BUG-3/14/15 fixed on the way in. A2 corrections and A3 ONE reader also come from TM.
2. **P&L and NAV (B1–B3):** B1 (IBKR per-ticker P&L) is the headline; B2 (cash method) shows as a check column, and any gap is shown as "unreconciled". One NAV history in SQLite, seeded once from both, then TM's JSON stops. B9: one equity-curve widget with a NAV / closed-trade toggle.
3. **Risk (C1–C7):** one Risk tab. TM's Greeks by ticker/expiry, assignment and margin are the "Book" view; OD's trade cards, book graph, gap what-if and plans are the "Trades / What-if" views. C4 is one margin card, shared with Desk.
4. **SPX structures (F1–F9):** one Index tab, one engine per structure. FLY's live-chain engines (F4, F5, F6) win when TWS is connected; OD's model-priced engines (F1, F3) run offline and supply A14 ranking and backtest. F3 = F5 appear as one card with a "live / model" badge. F7 stays OD's. F8 + F9 become one Pick card: F8's edge per day held picks, F9's verdict and alternatives list sits underneath.
5. **Regime (D1–D3):** three models, one Market page, one shared input cache. Each keeps its own panel and question (D1 for stocks, D2 for big-move risk, D3 for size call). Desk shows one pill per model.
6. **IV history (C3, E2, E5):** one `iv_history` table in the single SQLite DB. TM and PV histories are migrated in. The 15:40 ET recorder (index surface) and the stock IV sweep both write to it.
7. **TWS plumbing (K1):** one `ib_async` layer, one read-only client ID for all views, `ib_insync` dropped. Port is a setting (probe 7496/7497/4001/4002); paper or live is shown, never assumed. Staging keeps its own ID (section 4).
8. **Calendars, maths, launchers, schedulers (N2–N6, A14):** one module each. PV's holiday/early-close calendar is the base (fed to every window and projection). One launcher, one scheduler (OD's update-all plus TM's market-hours daemon, which is A14 = N3), one single-instance guard.
9. **SMSF rules (F11):** one rules module that merges FLY's and PV's rules; a test checks that every case from both old rule sets still gives the same answer. The global account picker drives it.
10. **Sharing (L1–L4):** one Share menu. L1 email stays (reconciliation only). L2 and L4 become one encrypted offline HTML snapshot (private data, passphrase, no server). L3 stays as the public market-only copy, generated and never hand-kept.
11. **Held positions (A12, G7c, A1):** one positions service reads TWS once into A1's snapshot. Positions, Stocks "Held", Risk, and the A13 conflict check all read that snapshot, not TWS.

## 4. Order staging kept separate
- **Visual:** Stage is the last tab, right-aligned, with a permanent amber frame and a banner "ORDER STAGING: nothing transmits". PAPER (green) or LIVE (red) badge is always visible. No other tab has an order button; Index only has "Send candidate to Stage", which passes a candidate id.
- **Process and ID:** Stage runs as its own process and route group with its own fixed TWS client ID (77) and a persistent session so staged orders survive. Read-only views use a separate client ID with `readonly=True`.
- **Safety:** `transmit=False` hard-coded, no config switch; explicit confirm step (tick box plus typing the symbol); account is shown by alias, never raw ID.
- **Code:** all order imports live only in `staging/`. A test scans every read-only package and fails if it imports `Order`, `placeOrder`, `ComboLeg` order builders or similar, or if a read-only connection is made without `readonly=True`. A second test asserts `transmit` is `False` in every staged order.

## 5. Tech stack
Python 3.12 with FastAPI for the backend (async, one TWS service, live updates over SSE, state-changing actions as POST with a token), React + TypeScript (Vite) for the frontend, Apache ECharts for all charts (candles, heatmaps, payoffs, sparklines: dense, fast, one library), one SQLite file (WAL) for everything plus Parquet for bar caches, one YAML settings file with a git-ignored local override, `ib_async` for TWS. Why: persistent connections, drawers and 1–2 click navigation do not fit a rerun-the-script model, and one stack replaces four. **Streamlit (PV/FLY) is retired:** its logic moves into plain Python modules, the screens are rebuilt as React views. **The stdlib `http.server` (TM) is retired:** the engine code is kept, the routes are rebuilt (fixes BUG-16, no more GET actions). **Flask + JS SPA (OD) is retired as a framework:** `desk/` logic and the screen designs carry over, Flask becomes FastAPI, vanilla JS becomes components. The same frontend builds a static read-only mode for the work PC.

## 6. Navigation details
- **Top bar (always visible):** tab row with due-count badges (I5); account picker (All / MGN / SMSF by alias, SMSF rules applied); TWS pill (connected, paper/live, read-only lock); freshness chip per source ("Positions 12s · Greeks 40s · Surface 15:40 ET", turns amber/red when stale, missing data shown as missing); SPY/QQQ/IWM/VIX chips (D8); ET and AEDT clock with session phase and last-hour countdown; ⚙ System.
- **Search / quick-jump:** `Ctrl+K` or `/` finds a ticker, trade, rule, feature or tab and jumps straight there.
- **Shortcuts:** `g` then `d p r m i s v t` jumps to a tab; `a` cycles account; `r` refreshes now; `?` shows the list; `Esc` closes a drawer.
- **Sub-pages:** pill sub-tabs under the bar (for example Index: Pick · A14 · Fly+diag · Calendars), remembered per tab and deep-linkable. Click a row or tile to open a right-hand drawer (legs, Greeks, why, notes, payoff) with no page change. Long text lives behind ⓘ popovers. Work-PC mode is the same UI on a signed "snapshot as of" file, read-only.

## 7. Proposed drops
- G12 PMCC research backtest and PV `research/`, `install_log.txt`, `tools/shoot_app.py`: research and dev helpers, not UI. Archive in the repo.
- I4 September 2026 broker diagnostic and TM `analysis/`: one-off.
- FLY `_backup_*` folders and `fly-launcher_backup_*.ps1`, OD `desk.*backup*.db`: git replaces them.
- OD `site/`: generated output, rebuild it.
- OD `accounts.py:24` NAV seed and the OD recon/import fold-in: migration code and a weaker copy of TM.
- TM `CLAUDE.md` / `AGENTS.md`, TM generated artefacts, `optionstrat_urls.json`: outdated or generated.
- OD README tab table, PV README "client ID 77" note, FLY `CLAUDE_HANDOFF.*` (keep as reference): stale text.

## 8. Open questions for Bhavik
1. During the last hour (14:30–16:00 ET), should the app open on the Desk and keep a live countdown, or jump straight to the Index scanner when you open it in that window?
2. For today's P&L by ticker, do you want IBKR's own figure as the main number with the cash-method figure as a check, or the other way round?
3. Should Stage be a tab in the same app with the amber wall, or a separate window on its own address so it can never share a page with the read-only views?
4. For the locked-down work PC, can it open a local encrypted HTML file with your passphrase, or does it only allow a web link? That decides whether the private snapshot is a file or a hosted page.
5. At cutover, do you want the four old apps kept running side by side until Positions and Risk match for a full week, or switched off tab by tab as each is signed off?

## Nav sketch
```
┌ [Desk] Positions Risk&P&L Market Index Stocks Review │ ▌Stage▐ ┐
│ Acct: All▾  ● TWS paper RO  fresh: 12s  SPY QQQ IWM VIX  ET 14:52 / AEDT 06:52  🔍 ⚙ │
├─────────────────────────────────────────────────────────────────────────┤
│ LAST HOUR  ▓▓▓▓▓▓░░  38 min left (14:30–16:00 ET)                        │
│ [Risk %NAV][Today P&L][Δ / Θ][Margin][Due 3][Recon ✔]                     │
│ ┌ Do today (table, pills) ────────┐ ┌ Regime strip + sparklines ────────┐ │
│ │ A14 #3  decide   ● due          │ │ risk-on · VIX 16 · size: normal   │ │
│ │ BWB #7  exit     ● due          │ ├ Today's pick ─────────────────────┤ │
│ │ ZEBRA   roll     ○ soon         │ │ RUT cal, edge/day 0.8 → Index     │ │
│ └─────────────────────────────────┘ └───────────────────────────────────┘ │
│ Event ribbon: CPI 08:30 ET Thu · Alerts: 1 assignment risk, 0 busted      │
└─────────────────────────────────────────────────────────────────────────┘
 click tile/row → right drawer │ Ctrl+K quick-jump │ g+d/p/r/m/i/s/v/t
```
