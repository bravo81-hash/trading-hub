# PROPOSALS.md: merged app structure and navigation (Phase 2 merge pass)

Claude, 2 Dec 2026. Inputs: `PROPOSAL_CLAUDE.md` and `PROPOSAL_GROK.md`, both written blind from `PHASE2_BRIEF.md`.
**Status: approved 2 Dec 2026** (see below). Part 2 is the agreed structure.

---

## Approved by Bhavik, 2 Dec 2026

**Picks:** 1B 2B 3B 4B 5B 6A. So: FastAPI + React (TypeScript) + ECharts; today's P&L and NAV in "Risk & P&L"; one read-only TWS client ID plus 77 for staging; work-PC snapshot and encrypted snapshot merged into one encrypted offline file (L1 email and L3 public site kept); tabs Desk · Positions · Risk & P&L · Market · Index · Stocks · Review │ Stage; Stage is a tab with its own process behind it.

**Answers to the open questions:**
1. **Last hour (14:30–16:00 ET, early-close aware):** the app opens straight on **Index**. Outside that window it opens on Desk. The last-hour countdown stays in the top bar.
2. **Cutover:** the four old apps keep running until Positions and Risk match the old apps for a **full week**. Only then are they switched off.
3. **Stocks (PV) is used daily:** Stocks stays a top-level tab.
4. **Default account on open: MGN.** The account ID itself lives only in the git-ignored local settings file, never in the repo.
5. **Today's P&L: OD's method is the headline** (value now − value at last close + cash from fills, B2). IBKR's per-ticker figure (B1) becomes the check column, with the gap flagged when over a tolerance. This reverses what both proposals suggested; part 2 below is updated to match.

Part 2 below is now the agreed structure.

**Later change (2 Dec 2026):** Bhavik no longer uses OptionStrat. A7 (ONE↔OptionStrat recon), A8 (OptionStrat links), the OptionStrat side of A6/A10 and live K3 are dropped; past OptionStrat trades are imported once for I2. Next: one UI mock round (Desk screen), then the private repo and Phase 3.

---

## Part 1. What you needed to decide (answered above)

We agree on about 80% (part 2). Six conflicts, each with my recommendation. Reply like "1B 2B 3B 4B 5B 6A", or with changes.

| # | Question | A | B | Recommend |
|---|---|---|---|---|
| 1 | **Tech stack** | Claude: keep OD's Flask + plain JavaScript page, Plotly charts. Fastest start, OD screens work on day one. | Grok: FastAPI + React (TypeScript) + ECharts. Async backend fits the TWS library natively, live updates, reusable drawers and tiles across ~60 sub-pages. | **B.** PV, FLY and TM screens must be rebuilt anyway, so OD's existing page saves less than it seems. ECharts handles dense heatmaps, candles and dark mode better than Plotly. Cost: a Node build step on the laptop and OD's screens get rebuilt too. |
| 2 | **Where today's P&L and NAV live** | Claude: in Journal & performance. | Grok: in "Risk & P&L", next to Greeks and what-ifs. | **B.** You check P&L and risk together during the day. The scoreboard, journal and records stay in Review. |
| 3 | **TWS client IDs** | Claude: a fixed set of IDs (recorder, risk, chains, bars, staging), as OD does now. | Grok: one read-only ID for all views, plus 77 for staging. | **B.** OD needed several IDs because it ran several processes. In one app, one connection can carry all read requests. Fewer IDs, no clashes (fixes BUG-9). |
| 4 | **Sharing outputs (L1–L4)** | Claude: keep all four, under one "Share & export" page. | Grok: merge the work-PC HTML snapshot (L2) and the encrypted cloud snapshot (L4) into one encrypted offline file; keep email (L1) and the public market-only site (L3). | **B, if your work PC can open a local HTML file and type a passphrase.** If it only allows web links, A. |
| 5 | **Tab names** | Claude: Today · Book · Risk · Market · Index trades · Stocks · Journal | Grok: Desk · Positions · Risk & P&L · Market · Index · Stocks · Review | **B** (goes with 2B; "Positions" is plainer than "Book"). |
| 6 | **Stage: tab or separate window** | Tab in the same app, amber wall, but its own process and client ID behind it. "Send to Stage" is one click from a scanner. | Separate window on its own address, so it never shares a page with read-only views. | **A.** Both options keep the code and connection fully separate (part 2). A tab keeps the scanner → stage step quick; the amber frame and LIVE/PAPER badge make it obvious where you are. |

### Open questions (both proposals, deduplicated)
1. **Last hour (14:30–16:00 ET):** should the app open on Desk with a countdown, or jump straight to Index? (Grok)
2. **Cutover:** keep the four old apps running until Positions and Risk match for a full week, or switch off tab by tab as each is signed off? (Grok)
3. **Stocks side:** do you use PV daily? If only weekly, Stocks could move into the ⚙ menu to shorten the tab row. (Claude)
4. **Default account on open:** All, or one account? (Claude)
5. **Today's P&L:** both of us propose IBKR's own per-ticker figure as the headline, with OD's cash method as a check column. Say if you trust OD's more. (both)

---

## Part 2. Combined plan (where we agree, or the ideas combine without conflict)

Matches Bhavik's picks.

**Tabs:** `Desk (landing; Index in the last hour) · Positions · Risk & P&L · Market · Index · Stocks · Review │ Stage` and a ⚙ menu for System (settings, data, sharing, guide).

**Desk:** last-hour banner with ET and Melbourne clocks, early-close aware (Grok). KPI tiles: open risk % NAV vs limit, today's P&L (OD method, IBKR figure as check), net delta/theta, margin headroom, items due, reconciliation pill (Grok's six, which cover Claude's "book health" and "can I open"). Do-today table (H1–H3), regime strip with one pill per model, event ribbon (D5), today's pick tile, alerts (assignment, ghost/busted trades, entry alerts F10). Rules (H2, H5) one click away. Every tile opens a drawer or jumps to its tab.

**Overlaps (identical or near-identical in both):**
- Reconciliation and ONE import: TM's engine whole; OD's fold-in not ported; fixes BUG-3, 14, 15.
- Risk: one area. TM's Greeks, assignment, margin as the "Book" view; OD's trade cards, book graph, what-ifs, plans as "Trades / What-if" views.
- SPX structures: one engine per structure. Live chain (FLY) when TWS is connected, OD's model pricing offline, shown as one card with a "live / model" badge. Put BWB keeps OD's ranking, heatmap and history plus FLY's filters. One Pick card: OD's edge-per-day ranking on top, FLY's verdict, alternatives and plain-English reason underneath.
- Regime: three models stay separate (not blended), one shared input cache, one pill each on Desk, FLY's signals marked "validated".
- IV history: one table in the single SQLite file, with the source recorded; the 15:40 ET surface recorder and the stock IV sweep both write to it.
- Shared code: one calendar module (PV's holiday/early-close calendar as the base), one pricing module, one scheduler (OD update-all + TM daemon), one launcher, one single-instance guard.
- SMSF: one rules module merging PV's and FLY's, tested against every case from both; driven by the global account picker.
- Held positions: one positions service reads TWS once; Positions, Stocks, Risk and the A13 conflict check all read that.
- NAV: one history in SQLite, seeded once from TM and OD, Flex statements as the authority for past days.

**Order staging (both proposals, combined):** amber frame, banner "ORDER STAGING: nothing transmits", permanent PAPER/LIVE badge, account by alias. Only "Send candidate to Stage" from Index can create a ticket. Own process, own client ID 77, persistent session. `transmit=False` hard-coded with no setting to change it. Confirm by tick box plus typing the symbol. All order code only in `staging/`, with a test that fails if any read-only package imports order code or connects without `readonly=True`, and a test that every staged order has `transmit=False`. Plus Claude's addition: a setting to switch staging off entirely.

**Navigation:** top bar with tab badges (I5), account picker (default MGN), TWS pill (connected, paper/live, read-only lock), freshness chip per source (amber/red when stale, missing shown as missing), SPY/QQQ/IWM/VIX, clocks with session phase. `Ctrl+K` finds any ticker, trade, rule or page. Click any row or tile to open a right-hand drawer (Grok); searching a ticker opens a ticker drawer with everything about it across tabs: position, Greeks, expected move, scan detail, journal notes (Claude). Shortcuts: `g` + letter for tabs, `a` cycles account, `r` refreshes, `?` shows keys. Sub-tabs as pills, remembered and deep-linkable. ⓘ popovers for long explanations. The same frontend builds a read-only "snapshot as of" mode for the work PC (Grok).

**Storage and safety:** one SQLite file (WAL), Parquet for bar caches, one settings file plus a git-ignored local override, secrets in Windows Credential Manager. All state-changing actions are POST with a token (BUG-16). All decision dates in US Eastern.

**Drops (both agree):** OD's recon/import fold-in and NAV seed code, OD `site/` as a hand-kept folder (rebuilt by the build only), all `_backup_*` folders and backup databases, stale docs (TM `CLAUDE.md`/`AGENTS.md`, README tab table), generated artefacts. I4 (September report) and G12 (PMCC research backtest) archived in the repo, not in the UI. Random TWS client IDs go (follows from 3B). FLY and PV demo modes become one demo mode.

### Where every feature goes (combined)
| Tab | Feature IDs |
|---|---|
| Desk | H1–H3, H5, D5, F10, I5 (badges, app-wide), J2; tiles read from A5, B1, C4, C10, D1–D3, F8/F9 |
| Positions | A1–A6, A9–A12, C11, G7c (view); A7, A8 dropped |
| Risk & P&L | B1–B5, B7–B9, C1–C10 |
| Market | D1–D4 (D4a–f), D6, D7, E1–E4 |
| Index | A13, F1–F9, F14, F15, H4, H6 |
| Stocks | E5, G1–G9 (G7a–d), G13, G16 |
| Review | B6, G10a–d, I1 (I1a–j), I2, I3, L5, M2 |
| Stage | J1 |
| Top bar | D8, F11 |
| ⚙ System | A14–A17, E6, F12, F13, G11, G14, G15, K1–K11, L1–L4, M1, M3, N1–N9 |
| Archived | G12, I4 |

---

## Part 3. Side by side (for reference)

| Heading | Claude | Grok | Merge |
|---|---|---|---|
| 1. Sections | 7 + Stage, P&L with Journal, Rules/Guide in ⚙ | 7 + Stage, P&L with Risk, Rules on Desk, Guide in Review | Grok's shape (decisions 2, 5); Guide in ⚙ and `?`, Learn/Quiz (M2) in Review |
| Landing | "Today": tiles incl. pick, book health, P&L, regime, events, entry alerts | "Desk": last-hour banner, six KPI tiles, do-today table, regime strip, pick, alerts | Grok's layout plus entry alerts and limits tile |
| 2. Mapping | E5 under Market; C10 in Risk; A15 in Book | E5 under Stocks; C10 on Desk; A15 in Positions | E5 → Stocks (stock IV); C10 lives in Risk, tile on Desk; A15 (routes) → System |
| 3. Overlaps | Same on 1–11 except BWB engine detail and client IDs | Same; adds PV calendar as base, one equity-curve widget with NAV/closed-trade toggle | Combined; decision 3 |
| 4. Staging | Tab, typed account name, staging on/off setting | Tab + own process, typed symbol, two code tests | Grok's plus the off switch; decision 6 |
| 5. Stack | Flask + vanilla JS + Plotly.js | FastAPI + React/TS + ECharts, SSE live updates | Decision 1 |
| 6. Navigation | Ticker drawer, 1–7 keys, Ctrl+K | Row/tile drawers, `g`+letter keys, last-hour countdown, freshness per source, work-PC static mode | Both combined |
| 7. Drops | Fold-in, random IDs, two demo modes → one, `site/`, backups, I4 | Fold-in, `site/`, backups, I4, G12, stale docs | Union |
| 8. Questions | Stocks daily?, staging in app?, work PC/cloud?, which P&L?, default account | Last hour?, which P&L?, Stage window?, work PC file vs link?, cutover? | Deduplicated in part 1 |
