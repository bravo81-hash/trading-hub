# FEATURES.md: inventory of the 4 apps (Phase 1)

Written by Claude, 2 Dec 2026, from the copies in the project folder (`/mnt/project-files/<app>/`, snapshot of 2 Dec 01:49 UTC).
Status: **draft, waiting for Grok's gap check** (see `GROK_BRIEF.md`). Nothing in the apps was changed.

How to read this file:
- Every feature has an ID (`A1`, `C4` …). Phase 2 design and Phase 3 build tick these IDs off, so nothing gets dropped silently.
- App codes: **TM** = TWS Matcher, **PV** = pv_scanner_v2, **OD** = options-desk, **FLY** = spx_fly_app.
- "Overlap" = the same job done in more than one app. "Stale" = looks unused, superseded or a leftover.
- Bugs are in section 6 with `file:line`. They are listed, not fixed.

---

## 1. The four apps at a glance

| | TM (TWS Matcher) | PV (pv_scanner_v2 v2.5.2) | OD (options-desk) | FLY (spx_fly_app) |
|---|---|---|---|---|
| Job | IBKR ↔ ONE ↔ OptionStrat position reconciliation, risk & Greeks, daily P&L, ONE import files | Daily price-volume stock scanner + single-stock options structurer (look-only), learning tool | Index-options desk: market regime, vol surface, SPX/RUT scanners, risk grid, journal, P&L & recon | SPX structure scanner: 40/30 put fly + call diagonal, put BWB, put/call calendars; **stages orders** |
| Stack | Python stdlib `http.server`, server-rendered HTML + inline SVG charts | Streamlit + Plotly | Flask API + vanilla JS SPA (`web/`), custom JS charts | Streamlit + Plotly/matplotlib |
| Size (non-test code) | ~9.1k lines (`dashboard.py` 2.8k) | ~10.5k lines | ~19.2k lines (Python + JS) | ~9.6k lines |
| Port | 8787 | 8502 | 8810 | 8501 |
| TWS library | `ib_async` | `ib_insync` | `ib_async` | `ib_insync` |
| TWS client IDs | 17 | 78 (read-only) | 41 recorder, 42 risk/accounts, 43 chains, 45 index bars | random 100–16000 (fallback 42), staging 77 |
| TWS port default | 7496 live | auto-probe 7496/7497/4001/4002 | 7496 | **7497 paper** |
| Orders | Read-only | Read-only (a test enforces no order code) | Read-only (`readonly=True`) | **Stages BAG combos, `transmit=False` only** |
| Storage | JSON files (`canonical_positions.json`, `one_positions.json`, `nav_history.json`, `iv_cache.json`, `flex_export/execution_journal.json` …) | `data/journal.sqlite`, `cache/` parquet/CSV, `evidence.json`, `settings.yaml` | `data/desk.db` SQLite (~28 MB), `config.json` + `config.local.json`, encrypted snapshot git repo | `settings.yaml`, bundled CSV history in `data/` |
| Launch | `launch_dashboard.bat`; `tws_watcher.pyw` in Startup starts it ~90 s after TWS starts | `run_windows.bat` / `run_mac.command`; `fly-launcher.ps1` opens it when TWS starts | `Start Options Desk.cmd`; Startup "Options Desk (recorder)"; `launcher/desk-launcher.ps1` opens page when TradingView/TWS starts | `run_windows.bat` / `run_mac.command`; `fly-launcher.ps1` |
| Tests (run here 2 Dec) | 158: **155 pass, 3 fail** (B1) | 377: **376 pass**, 1 skip (live Yahoo test deselected) | 273: **272 pass**, 1 skip | 192: **185 pass, 7 fail** (B2) |
| Git | GitHub repo `TWS-Matcher-Share` (public) exists; local folder has no `.git` in the project copy | none found | `~/options-desk` on the laptop has `.git`; GitHub `options-desk` (public, GitHub Pages + Actions) | none found |

Also on GitHub under the same account (not part of this merge, but related ideas OD already folded in): `Calendar-Scanner`, `Forward-Vol-Scanner`, `Price-Action`, `trade-guardian`, `batman-scanner`, `stfs-eq` (private), `MacroNexus-Pro`, `MOO` (private). `~/trading-desk` on the laptop is another git repo (core/desk/scan/pine) not in the project folder. **Question for Bhavik: is `trading-desk` a fifth app to include?**

---

## 2. Feature inventory by functional area

### A. Positions and reconciliation

| ID | Feature | Where | Notes |
|---|---|---|---|
| A1 | Canonical IBKR position snapshot (all accounts, legs normalised: account, conId, class, expiry, strike, right, signed qty, per-share avg price) | TM `canonical_engine.py` | The "IBKR truth" schema. Writes `canonical_positions.json`. |
| A2 | Today's fills incl. execution corrections (later execId version replaces original; 0-share correction cancels) | TM `canonical_engine.apply_execution_corrections`; OD `desk/accounts.py:364 drop_corrected_fills` | **Overlap.** TM also shows "orders cancelled by IBKR after filling". |
| A3 | ONE position reader from Summary/Detail Report CSV (newest in Downloads/Documents), order-prefix normalisation (`1.A14+HV7`), SPX/SPXW, ONE's expiry+1 symbol quirk | TM `one_reader.py`; OD `desk/one.py`, `desk/risk.py:load_open_trades` | **Overlap.** TM originally planned to read ONE's `.mdb`; it now uses CSV (README) — `.mdb` text in CLAUDE.md/AGENTS.md is stale. |
| A4 | IBKR ↔ ONE reconciliation: missing legs both ways, qty mismatch, **fill-price drift** with tolerance, FIFO vs moving-average cost-basis info, acknowledged legs, expected broker-only stock | TM `reconcile.py`, dashboard main page; OD `desk/risk.py:300 reconcile`, P&L & Recon tab, Risk grid check | **Overlap.** TM's is more complete (price-drift classes, acknowledgements, stale-snapshot guard). |
| A5 | Banners: all matched; structure matches but price differs; **unsettled expiries in ONE**; **orders busted by IBKR**; **ghost trades in ONE** (open in report, no position) | TM `dashboard.py:1014-1120` | TM only. High value. |
| A6 | Adjustment mode: changes since last ONE export, group/sort, replicate in ONE + OptionStrat | TM `dashboard.py:1478` | TM only. |
| A7 | ONE ↔ OptionStrat reconciliation (combo matching by leg overlap, account blocks, name hints) | TM `recon_one_os.py`, `/oneos` page; reads OptionStrat `all-active` XLSX | TM only. |
| A8 | OptionStrat URL generator (mirror links per strategy from IBKR truth) | TM `optionstrat_url.py`, "OptionStrat Mirror" card | TM only. Generated live each cycle (`dashboard.py:255`). |
| A9 | ONE Flex-format import file per account from real IBKR fills | TM `flex_export.py` (`/flex/<acct>.csv`); OD `desk/accounts.py:385 one_import_csv` (`/api/one-import/<acct>.csv`) | **Overlap.** Only TM has the completeness check (`POSSIBLY_INCOMPLETE`, `.stale` quarantine), persistent execution journal and advisor (F-account) fill allocation. See B6. |
| A10 | Naming convention codec + checker for ONE/OptionStrat strategy names | TM `naming.py`, `naming_check.py`, `/naming` page | TM only. |
| A11 | Snapshot staleness guard (refuse snapshots older than N minutes, fail closed) | TM `snapshots.py` | TM only. |
| A12 | FA positions per account, structure detection (ZEBRA, verticals, calendars, CSP …), "Already held" badges, multiple-structures-on-one-ticker flag, account aliases | PV `scanner/positions.py` | PV only (stocks focus). |
| A13 | Position-conflict check for a proposed structure (opposite side of a held contract = block; same side = flag; manual avoid list) | FLY `alternatives.py` | FLY only. |
| A14 | Market-hours daemon + "Check now" + auto-refresh | TM `dashboard.py:worker/run_cycle` | OD has scheduled jobs too (see N3). |

### B. P&L, NAV and performance

| ID | Feature | Where | Notes |
|---|---|---|---|
| B1 | Today's P&L by ticker (IBKR `reqPnLSingle`, incl. closed contracts and stocks, persisted day universe, FX translation, unreconciled residual shown) | TM `daily_pnl.py`, Risk page card | **Overlap** with B2. |
| B2 | Today by ticker (value now − value at last close + cash from fills) | OD `desk/accounts.py`, P&L tab "Today" | Different method from B1. Phase 2 must pick or show both. |
| B3 | NAV history and change per account | TM `nav_history.json` (`_log_nav`); OD `account_daily` table (seeded once from TM's file, `desk/accounts.py:46`) | **Overlap.** Two NAV histories growing in parallel. |
| B4 | Weekly / monthly P&L grid per account ($ or %), NAV chart | OD P&L tab "Weekly" | OD only. |
| B5 | IBKR Flex statements import (NAV, deposits, withdrawals; replaces captured NAV) | OD `desk/flex.py`, Recorder tab | OD only. |
| B6 | Process scoreboard | OD P&L tab "Scoreboard", `desk/process.py` | OD only. |
| B7 | ONE trade performance diagnostics (closed/open summaries, duplicate IDs, close-month cohorts) | TM `performance_analysis.py` (CLI) | TM only, not in UI. |
| B8 | IBKR Activity Statement parser + historical trade attribution (proof of concept) | TM `broker_history.py`, `trade_attribution.py`, `analysis/` | TM only, not in UI. README says "not yet deployed". |
| B9 | Equity curve | TM Risk page; OD Journal Overview (cumulative P&L) | Overlap (different scope: NAV vs closed trades). |

### C. Risk and Greeks

| ID | Feature | Where | Notes |
|---|---|---|---|
| C1 | Greeks per ticker and per expiry (delta, theta, vega; delta notional), account selector, coverage warnings when Greeks are missing | TM `market_metrics.py`, `/risk` | Audited 2 Oct (RISK_GREEKS_AUDIT.md). |
| C2 | Short options at assignment risk / expiring soon | TM `/risk` | TM only. |
| C3 | IV rank / percentile per ticker (daily history from IBKR) | TM `market_metrics.py` (`iv_cache.json`) | **Overlap** with E6, G9. |
| C4 | Accounts and margin: headroom, net liq by account | TM `/risk`; OD Market tab "Accounts" | **Overlap.** |
| C5 | Risk graph per open ONE trade (today / chosen date / first expiry, date and IV sliders), Greeks per trade and book, worst case in range | OD Risk grid "Trade cards", `desk/risk.py` | OD only for ONE trades. FLY and PV have risk graphs for *candidate* structures (F7, G6). |
| C6 | Whole book vs % market move (RUT beta), book what-if over a horizon | OD Risk grid "Book graph", "What-if" | OD only. |
| C7 | Gap what-if (±1.5%/±2.5% open gap, live futures, VIX −3 to +6) per account | OD Risk grid "Gap what-if", `desk/risk.py:495` | OD only. |
| C8 | Trade plan per open trade (target, decide line, hard stop, time stop, adjustment allowed) | OD Risk grid "Trade plan", `desk/a14rules.py`, `web/plan.js` | OD only. |
| C9 | Capital use: margin and days tied up by DTE at entry vs closed A14s | OD Risk grid "Capital use" | OD only. |
| C10 | Limits check (% NAV, ids per ticker/account), editable limits | OD Now tab, Rules tab, `desk/limitcfg.py` | OD only. |
| C11 | Cost-basis convention panel (ONE moving average vs IBKR FIFO, divergence by ticker) | TM `/risk` | Related to A4. |

### D. Market regime and conditions

| ID | Feature | Where | Notes |
|---|---|---|---|
| D1 | Regime banner Risk-on/Mixed/Risk-off (SPY/QQQ/IWM vs 50/200-day, VIX), distribution days (info), down-volume "panic" proxy, sector RS | PV `scanner/regime.py` | **Overlap** with D2–D4 in spirit, different inputs. |
| D2 | Validated big-move signals (>3% SPX move in 3 sessions; 7 signals with hit rates since 1990) | FLY `regime.py` | FLY only. Validated out of sample (CLAUDE_HANDOFF.md). |
| D3 | VIX conditions panel, trade readiness size call (VIX level/conditions since 1990, 5 market warnings since 2010, sector rotation since 1999) | OD `desk/vixcond.py`, `desk/readiness.py`, `desk/warnings.py`, readiness bar | OD only. |
| D4 | Market tab: SPY and market warnings, breadth (% above 20/50/200 by sector), volatility, sector rotation map, cross-asset ratios + Canary, watchlist signals (STFS / BB+RSI) | OD `web/market.html`, `desk/market.py` | OD only. |
| D5 | Heads-up warnings: event risk ribbon, overnight futures (ES/NQ/RTY, VIX futures), 11 stress signals, pre-close checklist | OD `desk/heads.py`, Actions sub-tabs | OD only. |
| D6 | Economic calendar (Forex Factory, TradingView, built-in `KNOWN` list) | OD `desk/market.py` | **Overlap**: FLY uses a manual `event_calendar:` in settings.yaml; PV uses Yahoo earnings/ex-div. |
| D7 | Seasonality (seasonal path, months, turn of month, weekday, presidential cycle) | OD Seasonality tab, `desk/season.py` | OD only. |
| D8 | Status bar chips: SPY/QQQ/IWM/VIX, time in ET and AEDT, data source, TWS badge | PV header; OD data strip/freshness | Overlap (UI). |

### E. Volatility: term structure, skew, surface, expected moves

| ID | Feature | Where | Notes |
|---|---|---|---|
| E1 | SPX vol term structure (VIX9D…VIX1Y), VIX/VIX3M with z-score | OD Term structure tab; FLY reads VIX/VIX9D/VIX3M/VIX6M | Overlap (FLY uses it as inputs only). |
| E2 | Daily SPX/RUT surface recorder (15:40 ET, ~300 quotes/symbol), IV from mids vs put-call-parity forward | OD `desk/recorder.py`, Recorder tab | OD only. |
| E3 | Skew & IV: ATM IV, 25Δ skew, 10Δ−25Δ slope, risk reversal, z-scores, IBKR IV30, CBOE SKEW/RVX | OD Skew tab | OD only. |
| E4 | Expected moves for every held underlying (straddle, 1σ/2σ, cone with your strikes) | OD Expected moves tab, `desk/expected.py` | OD only. |
| E5 | IV regime per stock (IV/HV, IV percentile after 20 days, IV Rank after 120), automatic daily Yahoo IV sweep 10:00–16:00 ET | PV `scanner/options_data.py`, `scanner/iv_auto.py` | **Overlap** with C3, E2 (three separate IV histories). |
| E6 | Realised vol / ATR / HV helpers | PV, FLY, OD (`volmath.py`) | Overlap (utility). |

### F. SPX/RUT structure scanners (index premium selling)

| ID | Feature | Where | Notes |
|---|---|---|---|
| F1 | A14 scanner: put broken-wing butterflies on SPX/RUT across expiries, placements, wing widths; ranks by expected P&L at planned exit, theta/risk, P(profit); heatmap; trend vs 20-day; own A14 history | OD `desk/a14.py`, A14 tab | **Overlap** with F4. |
| F2 | F49 far-OTM put tent | OD `desk/f49.py`, A14 tab sub-tab | OD only. |
| F3 | 130-day structure: 40Δ/30Δ put fly + short 30Δ call + long call next monthly (delta-flat), model-priced from recorded surface | OD `desk/longdated.py` | **Same structure as F5** (FLY handoff asked OD to port it). OD = model prices, no live chain, no staging. |
| F4 | Put BWB scanner (one expiry 30–150 DTE, short 2× at −0.30/−0.25Δ, wing grid, skew test, filters) | FLY `strategies.py` | **Overlap** with F1. |
| F5 | Fly + call diagonal: 40/30 balanced and broken-wing put fly + 30Δ call diagonal, DTE pairs 60/90…160/190, risk graph with IV shock | FLY `structures.py`, `engine.py` | Overlap with F3. |
| F6 | Put / call calendar-diagonal scanners (front 20–120 DTE, back 1–3 monthlies) | FLY `strategies.py` | **Overlap** with F7. |
| F7 | Calendar scanner: every front/back pair ranked by contango, z-score, forward premium, forward vol vs realised; heatmap; TimeEdge/Triple/TimeZone gates; your open calendars | OD Calendar scanner tab, `desk/analytics.py` | OD only for pair ranking. |
| F8 | Today's pick: Calendar vs A14, SPX vs RUT, edge per day held, one pick | OD `desk/pick.py`, Today's pick tab | Overlap in purpose with F9. |
| F9 | Today's verdict: good day/time to enter and which structure; "Scan all strategies" overview; ranked alternatives #2..N | FLY `verdict.py`, `alternatives.py`, `app.py` | Overlap with F8. |
| F10 | Entry alerts (banner + optional sound) when entry heuristics fit | FLY `app.py` | FLY only. |
| F11 | Account switch MGN/SMSF with SMSF rules (no short call expiring before its long; cash indexes blocked for diagonals) | FLY sidebar; PV header + `options_structures.py` SMSF tags | **Overlap** (two SMSF rule sets; check they agree). |
| F12 | Demo / offline mode (Yahoo + Black-Scholes with VIX skew model, bundled CSV history) | FLY `market.py`, `pricing.py` | FLY only. PV has a demo mode too (`scanner/demo.py`). |
| F13 | "Test TWS connection" diagnostics (subscriptions, market-data type, plain-English IB errors) | FLY sidebar, `ib_live.py`; OD Recorder tab button | Overlap. |

### G. Equity price-volume scanner and single-stock options structurer

| ID | Feature | Where | Notes |
|---|---|---|---|
| G1 | PV scan: long candidates (26w breakout, 50d reclaim, heavy up week, washout), no-new-longs, don't chase, washout watch, persistence and decay, points from measured edge | PV `scanner/engine.py`, Scan tab | PV only. |
| G2 | Universes: TradingView watchlists, Russell 2000 liquid slice (IWM holdings), options universe (~180 names) | PV `scanner/universe.py`, `russell.py` | PV only. |
| G3 | Evidence: walk-forward event study per setup × size; evidence on my list | PV `scanner/evidence.py`, Evidence tab | PV only. |
| G4 | Bar replay (30 bars back) and per-ticker detail (Why / Weekly / Numbers / Edge) | PV Scan tab | PV only. |
| G5 | Options Structurer: chart states, tiers, finalists, chains (TWS or Yahoo), liquidity gate, PASS/CHECK/FAIL | PV `scanner/options_*`, Options tab | PV only. |
| G6 | Structures: bull call, call diagonal/PMCC, ZEBRA, bull put, asymmetric iron reversal, jade lizard, iron condor, bearish iron reversal hedge, ITM diagonal (income) with payoff chart | PV `scanner/options_structures.py` | PV only. |
| G7 | Quick check (1–5 tickers), Hedge tab, Held positions tab, Diagonal finder + trade plan | PV Options sub-tabs | PV only. |
| G8 | Earnings / ex-dividend checks (Yahoo, ET dates) | PV `options_data.py` | PV only. |
| G9 | Roll monitor for held ITM diagonal (time value left: HOLD / ROLL SOON / ROLL NOW) | PV | PV only. |
| G10 | Track record: paper journal of PV calls (5/10/20-day outcomes), structurer record, income cards | PV `scanner/journal.py`, `options_journal.py`, `data/journal.sqlite` | Overlap in idea with I1 (OD journal is real trades). |
| G11 | CLI scan (`run_scan_cli.py`: lists, as-of replay, refresh evidence, options, IV sweep, snapshot) | PV | PV only. |
| G12 | PMCC research backtest (out-of-sample, model-priced) | PV `research/pmcc_backtest.py` | Research, not UI. |

### H. Rules, plans and daily actions

| ID | Feature | Where | Notes |
|---|---|---|---|
| H1 | Now tab: can I open anything, am I within limits, what do I do with what I hold, read of the week, rules-not-dollars log | OD `web/now.js` | OD only. Newer than the README. |
| H2 | Rules tab: searchable rulebook, change your limits | OD `desk/rulebook.py`, `a14rules.py` | OD only. |
| H3 | Actions tab: do today (exit/close/decide), new trades, coming up, A14 ladder, event risk, overnight, stress, pre-close, market conditions, orders & alerts to have in TWS, data check | OD `web/actions.js` | OD only. |
| H4 | Strategy gates (TimeEdge, Triple Calendar, TimeZone) | OD Term structure + Calendar tabs | OD only. |
| H5 | PV Rules tab (rules, ITM diagonal trade plan from settings.yaml) | PV Rules tab | PV only. |
| H6 | Plain-English recommendation per structure | FLY | FLY only. |

### I. Journals, evidence and backtests

| ID | Feature | Where | Notes |
|---|---|---|---|
| I1 | Trade journal of real ONE trades: Trades, Table, Overview, Edge (R), Confidence (Wilson/bootstrap), Discipline, Risk taken, Behaviour, Review, Settings; notes/tags/tickets/overrides/pre-commits; JSON export/import | OD `desk/journal.py`, `positions.py`, `web/journal*.js` | OD only. |
| I2 | Evidence: closed TimeEdge/TimeZone/Flyagonal trades (OptionStrat before June, ONE after) vs conditions at entry | OD Evidence tab, `desk/trades.py`, `conditions.py` | OD only. |
| I3 | Backtest "your rules replayed since 2009" (A14 exits by DTE, year by year, term structure, re-centring, same-close vs next-day) | OD `desk/backtest.py` | OD only. |
| I4 | September 2026 broker diagnostic report (one-off) | TM `analysis/` | One-off. |

### J. Orders

| ID | Feature | Where | Notes |
|---|---|---|---|
| J1 | Stage Cboe BAG combo (split fly + diagonal or unified 5-leg) with `transmit=False`, confirmation checkbox, persistent staging connection (client 77) so staged orders survive | FLY `orders.py`, `staging_session.py`, Stage tab | **The only order-capable code in all 4 apps.** Every other app promises read-only. Phase 2 must decide how to isolate this. |
| J2 | "Orders & alerts to have in TWS" (suggested GTC target + 2 alerts per open trade; text only) | OD Actions | Read-only. |

### K. Data sources

| ID | Source | Used by |
|---|---|---|
| K1 | TWS / IBKR API: positions, executions, account summary, `reqPnL`/`reqPnLSingle`, option chains + model Greeks, historical bars, IV | All four (4 separate connection layers, 2 libraries) |
| K2 | ONE Summary / Detail Report CSV exports | TM, OD |
| K3 | OptionStrat exports (`all-active` XLSX, `all-expired-by-symbol` XLSX) | TM (active), OD (expired) |
| K4 | yfinance (bars, chains, earnings, ex-div, AUD/USD, futures) | PV, OD, FLY |
| K5 | CBOE index CSVs (VIX family, SKEW, VVIX, RVX, VXN) | OD |
| K6 | Forex Factory + TradingView calendars | OD |
| K7 | iShares IWM holdings (Russell 2000) | PV |
| K8 | Wikipedia S&P 500 / Nasdaq-100 members; State Street SPY weights | OD |
| K9 | IBKR Flex Web Service (statements) | OD |
| K10 | Stooq (optional, needs key) | PV |
| K11 | Bundled CSV history | FLY `data/` |

### L. Sharing and offline outputs

| ID | Feature | Where | Notes |
|---|---|---|---|
| L1 | Email report (frozen self-contained reconciliation, body + HTML attachment, Gmail SMTP) | TM `email_report.py` | |
| L2 | Offline HTML snapshot for the locked-down work PC (~7 MB, charts, evidence, replay, quiz, privacy scrub) | PV `scanner/snapshot.py` | |
| L3 | Cloud copy on GitHub Pages (market data only, GitHub Actions every 30 min, validation gate) | OD `cloud/build.py`, `site/` | |
| L4 | Encrypted cloud snapshot of private data (passphrase, git) | OD `desk/snapshot.py`, Recorder tab | |
| L5 | Journal JSON export/import | OD | |

Overlap: four different "see it elsewhere" mechanisms (L1–L4).

### M. Guides and learning

| ID | Feature | Where |
|---|---|---|
| M1 | Guide page | TM `/guide`; OD Guide tab (daily routine, glossary, what to do when something looks wrong) |
| M2 | Learn tab, Quiz me, bar replay | PV |
| M3 | Hover explanations, "ℹ How this works" per tab | PV, OD |

### N. Infrastructure and settings

| ID | Feature | Where |
|---|---|---|
| N1 | Settings files: TM `config.json`; PV `settings.yaml` (very large); OD `config.json` + `config.local.json`; FLY `settings.yaml` | All |
| N2 | Auto-start when TWS starts: TM `tws_watcher.pyw`; FLY+PV `fly-launcher.ps1`; OD `desk-launcher.ps1` + Startup recorder | All (overlap) |
| N3 | Background scheduler: OD "Update all", auto-update every 15 min (US hours) / 60 min; TM daemon; PV IV sweep thread | Overlap |
| N4 | Single-instance guard: OD named mutex; PV bat checks port; TM `_is_tws_matcher_running` | Overlap |
| N5 | NYSE holiday / early-close calendar, ET session clock | PV `scanner/calendar.py`, `timeutil.py`; FLY `market.py`; OD in `heads.py`/`market.py`; TM `is_rth` | Overlap (4 versions) |
| N6 | Black-Scholes / Black-76 / implied vol | PV `options_math.py`; FLY `pricing.py` (+VIX skew model); OD `a14.py`, `volmath.py`; TM `market_metrics.py` (diagnostic theta) | Overlap (4 versions) |
| N7 | Dark/light theme toggle | OD; TM dark only; Streamlit defaults for PV/FLY | |
| N8 | Self-updater | OD `desk/updater.py` | OD only |

---

## 3. Main overlaps (to settle in Phase 2)

1. **Reconciliation and ONE import files (A2–A4, A9)**: TM and OD both do it. TM's version is stricter (completeness check, quarantine, advisor allocation, staleness guard, ghost/unsettled/busted banners). OD's copy (from the "fold-in") lacks these. Keep TM's engine.
2. **P&L and NAV (B1–B3)**: two methods for "today by ticker" and two NAV histories written in parallel (`nav_history.json` and `account_daily`).
3. **Risk (C1–C7)**: TM has per-ticker/per-expiry Greeks, IV rank, assignment, margin. OD has risk graphs, book what-if, gap what-if, plans. Complementary; merge into one Risk area.
4. **SPX structures (F1–F9)**: the 130-day fly + call calendar exists in both OD (model) and FLY (live chain + staging). Put BWB exists in both (OD A14 scanner, FLY BWB). Calendars in both. Two "today's pick/verdict" engines.
5. **Regime / conditions (D1–D3)**: three regime models (PV risk-on/off, FLY validated big-move signals, OD readiness/VIX conditions). They answer different questions but share inputs.
6. **IV history (C3, E2, E5)**: three separate stores (TM `iv_cache.json`, PV `iv_history` in SQLite, OD recorded surface in `desk.db`).
7. **TWS plumbing (K1)**: four connection layers, two libraries (`ib_async` vs `ib_insync`), seven client IDs, two default ports.
8. **Calendars, pricing maths, launchers, schedulers (N2–N6)**: four copies each.
9. **SMSF rules (F11)**: PV and FLY each encode SMSF limits.
10. **Sharing (L1–L4)**: four mechanisms.

---

## 4. Stale or redundant items

| Item | Why it looks stale |
|---|---|
| `spx_fly_app/_backup_2026-11-17/`, `_backup_claude_2026-11-17/`, `_backup_pre_alts_2026-11-17/`, `_backup_pre_creditfix_2026-11-20/`, `fly-launcher_backup_2026-11-22.ps1` | Hand-made backups; git would replace them. |
| `options-desk/site/` | Build output of `cloud/build.py`, and out of date versus `web/` (missing `now.js`, `f49.js`, `heads.js`, `longdated.js`, `jstats.js`, `jviews.js`). Should be generated, not kept by hand. |
| `options-desk/data/desk.backup-before-yf-reload.db` (12 MB), `desk.before-flex.db` (28 MB) | One-off backups. |
| `options-desk/README.md` tab table | Missing Now, Rules, Actions, Seasonality, F49, 130-day structure. |
| OD P&L & Recon fold-in of TM (`desk/accounts.py`, `desk/risk.py:reconcile`) | Duplicates TM with fewer safety checks while TM still runs daily. |
| `options-desk/desk/accounts.py:24` one-off seed from `~/Downloads/TWS Matcher/nav_history.json` | Migration code; only needed once. |
| TM `CLAUDE.md` / `AGENTS.md` | Original build brief (`.mdb` reader, open questions) no longer matches the app (CSV reader, questions answered). |
| TM `flex_export/ONEImport_*_POSSIBLY_INCOMPLETE.csv`, `session_report_preview.html`, `dashboard.*.log` | Generated artefacts in the source folder. |
| TM `analysis/` (September report scripts, notebook, 1.4 MB JSON) | One-off diagnostic. |
| TM `optionstrat_urls.json` (24 Jul) | Stale output of the CLI (`optionstrat_url.py main`). The dashboard generates URLs live and does not write it. |
| PV `research/`, `install_log.txt`, `tools/shoot_app.py` | Research/dev helpers. |
| FLY `CLAUDE_HANDOFF.md/.pdf` | Handoff to OD (done as `longdated.py`). Keep as reference only. |
| PV README note "SPX fly app uses client ID 77" | FLY's scan ID is random; 77 is its staging ID only. |

---

## 5. Test results (run in a clean Linux container, 2 Dec 2026, no TWS, Yahoo blocked)

| App | Result | Comment |
|---|---|---|
| TM | 155 passed, **3 failed** | All 3 in `tests/test_execution_corrections.py` (advisor allocation). Cause found: bug B1. |
| PV | 376 passed, 1 skipped | `test_live_yahoo_options.py` deselected (needs internet). |
| OD | 272 passed, 1 skipped | Clean. |
| FLY | 185 passed, **7 failed** | All 7 are Streamlit UI tests asserting "no error box". With Yahoo unreachable the app uses bundled history, which shows a real "BIG-MOVE WINDOW" `st.error` banner. Test is data-dependent (B2). |

---

## 6. Bugs and errors found (not fixed)

Severity: **High** = can show wrong numbers or wrong trade info; **Med** = wrong in some situations; **Low** = cosmetic, fragile or housekeeping.

| ID | Sev | Where | What |
|---|---|---|---|
| B1 | Med | `TWS Matcher/flex_export.py:371` | `update_execution_journal(now=…)` takes a `now` argument but checks the previous session's age with the wall clock `datetime.now(timezone.utc)`. Live use is mostly fine, but any replay with `now` set (and the 3 advisor tests, whose fixture is dated 20 Nov) silently drops the previous-session baseline once it is >7 days old, so advisor (F-account) fills are not split and completeness reads COMPLETE instead of POSSIBLY_INCOMPLETE. Tests have been failing since ~27 Nov. |
| B2 | Low | `spx_fly_app/spx_fly_app/tests/test_app_ui.py:88`, `tests/test_alternatives.py:350` | UI tests assert zero `st.error` elements, but the regime banner (`regime.py:255`) is rendered as an error whenever the market data has ≥2 signals. 7 tests fail whenever the market is volatile or Yahoo is offline. |
| B3 | High | `options-desk/desk/accounts.py:385-414` vs TM `flex_export.py` | OD's ONE import CSV has no completeness check: if an execution is missed (reconnect, settlement, advisor master fill) it still serves a normal-looking import file. TM quarantines this case. Importing an incomplete file pushes wrong fills into ONE. |
| B4 | Med | `options-desk/desk/market.py:476` (`releases_past`) | Uses the laptop's local date (Melbourne). During the US session the Melbourne date is already the next day, so releases dated today (US) drop out of "events before expiry" for calendar checks. |
| B5 | Med | `options-desk/desk/vixcond.py:192` | Weekday notes ("Monday: VIX has risen on 62% of Mondays…", Friday note) use the Melbourne weekday. During the US Monday session it is Tuesday in Melbourne, so the Monday note never shows at trade time; the Friday note shows on US Thursday evenings instead. Same local-date cache keys at `vixcond.py:151` and `warnings.py:134`. |
| B6 | Low | `options-desk/desk/risk.py:699` | Time to expiry for IV-from-mid uses naive local `datetime.now()` against the expiry date: up to ~16 h off in Melbourne, which skews IV on near-expiry legs. |
| B7 | Low | `options-desk/desk/journal.py:240`, `desk/positions.py:102`, `desk/risk.py:390,653` | More local-date (`date.today()`) uses where the US session date is meant. Most only shift a cache or a 14-day window by a day; `journal.py:240` can look up NAV for a US date that does not exist yet. |
| B8 | Low | `TWS Matcher/market_metrics.py:589,617` | `date.today()` (local) used for IV-cache freshness and history duration. The 2 Oct audit moved DTE to New York dates, but these two remain. |
| B9 | Med | `spx_fly_app/spx_fly_app/settings.yaml:99` | Fallback client ID 42 collides with OD's risk/accounts client 42 when "Random client ID" is unticked; the second connection is refused (IB error 326). |
| B10 | Med | `spx_fly_app/spx_fly_app/settings.yaml:98` | Default port 7497 (paper) while every other app uses live 7496. Live scans fail until changed in the sidebar; staging could go to a paper session if paper TWS is also running. |
| B11 | Low | `TWS Matcher/performance_analysis.py:230`, `analysis/*.py`, `spx_fly_app/fly-launcher.ps1:7-8`, `options-desk/desk/accounts.py:24` | Hard-coded `C:\Users\bhavi\...` and `~/Downloads/...` paths. FLY and PV are run from `Downloads`. |
| B12 | Low | many files | Broad `except Exception` blocks: TM 21, PV 60 (11 bare `pass`), OD 61 (7 `pass`), FLY 53 (27 `pass`). Some will hide data failures; to be reviewed per chunk in Phase 3. |
| B13 | Low | `options-desk/site/` | Stale build output (see section 4): if `cloud/build.py` is not the only writer, the public site can serve old JS. |

### Security notes (not bugs in logic, but need action)

- `TWS Matcher/config.json` holds a real Gmail app password in plain text, and it now sits in the shared project folder. Recommend rotating it and moving secrets to environment variables or Windows Credential Manager in the merged app.
- `options-desk/data/flex_key.json` (IBKR Flex token) and `data/snapshot_key.json` (snapshot key) are also in the project folder in plain text.
- `TWS-Matcher-Share` and `options-desk` GitHub repos are public. The merged-app repo should be private.

---

## 7. Things the merged app must preserve (non-negotiables found in the code)

- IBKR is the single source of truth; ONE and OptionStrat are compared to it (TM brief).
- Read-only by default. Order staging (J1) only with `transmit=False`, an explicit confirmation, and a separate client ID.
- All decision dates in US Eastern time (several past bugs were Melbourne-date bugs).
- Missing data is shown as missing, never as zero or PASS (TM audit, PV v2.5.1).
- Private data (account IDs, NAV, fills) never goes to the public cloud copy or HTML snapshot.
- Labels on what is validated vs heuristic (FLY big-move signals validated; structure rules heuristic; PV grades experimental).
