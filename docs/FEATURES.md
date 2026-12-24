# FEATURES.md: inventory of the 4 apps (Phase 1)

Written by Claude, 2 Dec 2026, from the copies in the project folder (`/mnt/project-files/<app>/`, snapshot of 2 Dec 01:49 UTC).
Status: **v2, canonical.** Claude's inventory plus Grok's gap check (2 Dec), each Grok item checked against the code by Claude (review log in section 8). Nothing in the apps was changed.

**This is the only live copy:** `/mnt/project-files/merge-docs/FEATURES.md` (project folder, `merge-docs/`). Older copies are in `merge-docs/archive/` for reference only.

How to read this file:
- Every feature has an ID (`A1`, `C4` …). Phase 2 design and Phase 3 build tick these IDs off, so nothing gets dropped silently.
- App codes: **TM** = TWS Matcher, **PV** = pv_scanner_v2, **OD** = options-desk, **FLY** = spx_fly_app.
- "Overlap" = the same job done in more than one app. "Stale" = looks unused, superseded or a leftover.
- Bugs are in section 6 with `file:line`, numbered **BUG-n** (so they don't clash with feature IDs like B1). They are listed, not fixed.
- "A14" as a feature ID is the TM daemon; "A14" in prose is Bhavik's A14 put-BWB strategy. Read by context.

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
| Tests (run here 2 Dec) | 158: **155 pass, 3 fail** (BUG-1) | 377: **376 pass**, 1 skip (live Yahoo test deselected) | 273: **272 pass**, 1 skip | 192: **185 pass, 7 fail** (BUG-2) |
| Git | Live `~/Downloads/TWS Matcher` has `.git`, origin `bravo81-hash/TWS-Matcher` (not public). A separate `~/Downloads/TWS-Matcher-Share` folder (1 Nov) matches the public `TWS-Matcher-Share` repo; the live app is `TWS Matcher` (per Grok, confirmed the private repo exists) | none found | `~/options-desk` has `.git` (HEAD 2be47af, 13 Nov) with **uncommitted** changes in `desk/longdated.py`, `tests/test_followup.py`, `web/longdated.js`; GitHub `options-desk` (public, Pages + Actions) does not hold everything | none found |

Also on GitHub under the same account (not part of this merge, but related ideas OD already folded in): `Calendar-Scanner`, `Forward-Vol-Scanner`, `Price-Action`, `trade-guardian`, `batman-scanner`, `stfs-eq` (private), `MacroNexus-Pro`, `MOO` (private). `~/trading-desk` is another git repo; **Bhavik: out of scope for now** (2 Dec).

Live vs project copies (Grok, 2 Dec): no live code file is newer than the 2 Dec 01:49 UTC snapshot. Newest code: OD 17 Nov, FLY 20 Nov, PV 30 Nov (v2.5.2), TM 21 Nov (TM data JSON changes daily).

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
| A6 | Adjustment mode: changes since last ONE export, group/sort, replicate in ONE (OptionStrat part dropped 2 Dec) | TM `dashboard.py:1478` | TM only. |
| A7 | ONE ↔ OptionStrat reconciliation (combo matching by leg overlap, account blocks, name hints) | TM `recon_one_os.py`, `/oneos` page; reads OptionStrat `all-active` XLSX | **Dropped 2 Dec 2026 (Bhavik no longer uses OptionStrat).** |
| A8 | OptionStrat URL generator (mirror links per strategy from IBKR truth) | TM `optionstrat_url.py`, "OptionStrat Mirror" card | **Dropped 2 Dec 2026 (Bhavik no longer uses OptionStrat).** |
| A9 | ONE Flex-format import file per account from real IBKR fills | TM `flex_export.py` (`/flex/<acct>.csv`); OD `desk/accounts.py:385 one_import_csv` (`/api/one-import/<acct>.csv`) | **Overlap.** Only TM has the completeness check (`POSSIBLY_INCOMPLETE`, `.stale` quarantine), persistent execution journal and advisor (F-account) fill allocation. See BUG-3, BUG-14, BUG-15. |
| A10 | Naming convention codec + checker for ONE strategy names (OptionStrat side dropped 2 Dec) | TM `naming.py`, `naming_check.py`, `/naming` page | TM only. |
| A11 | Snapshot staleness guard (refuse snapshots older than N minutes, fail closed) | TM `snapshots.py` | TM only. |
| A12 | FA positions per account (shown in PV's Held positions tab, G7c), structure detection (ZEBRA, verticals, calendars, CSP …), "Already held" badges, multiple-structures-on-one-ticker flag, account aliases | PV `scanner/positions.py` | PV only (stocks focus). |
| A13 | Position-conflict check for a proposed structure (opposite side of a held contract = block; same side = flag, or block when `positions.skip_same_side: true`; manual avoid list) | FLY `alternatives.py` | FLY only. See F15. |
| A14 | Market-hours daemon + "Check now" + auto-refresh | TM `dashboard.py:worker/run_cycle` | Same job as N3 (scheduler); listed here for the recon view. Port once. |
| A15 | TM HTTP routes: `/check` and `/risk/check` (Check now, 303 redirect), `/send_email` (sends L1 report), `/api/state` (recon result JSON), `/api/risk` (Greeks + TWS-connected flag) | TM `dashboard.py:2640-2740` | All are GET (see BUG-16). |
| A16 | TM behaviour settings: `tolerances.price_abs/price_pct/expiry_days`, `one_os_price_tol`, `acknowledged[]`, `ignore_one_accounts[]`, `account_map`, `account_codes`, `flex_timezone`, `email.enabled` | TM `config.json` | Values not copied (private). |
| A17 | TM CLI entry points: `reconcile`, `flex_export`, `email_report --send`, `canonical_engine`, `one_reader`, `optionstrat_reader`†, `optionstrat_url`†, `naming`, `naming_check <path>`, `recon_one_os <csv> <xlsx>`†, `performance_analysis`; stale-snapshot override via `snapshots.wants_stale(argv)`; `verify_daily_pnl.py` independent daily-P&L check (writes `risk_daily_validation.json`) | TM `*.py __main__` | Useful as maintenance tools; keep as CLI in the merged app. † OptionStrat tools dropped 2 Dec. |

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
| B10 | Fall from peak to stop and reassess (25 Dec 2026, new, a question from his own 7-8 Nov reviews): one level per account, typed beside the drawdown chart on Review → Scoreboard and drawn on it. Past it, Today's alerts and the phone say "stop and reassess" | hub `review/scoreboard.fall_lines`, `risk/limits.py` key `fall`, `GET /api/review/fall` | Off until he types one. Warns only: it blocks, closes and sizes nothing. No test stands behind any number. A looser level waits for the next US session, like every limit. An account value over 5 sessions old is never called inside. |

### C. Risk and Greeks

| ID | Feature | Where | Notes |
|---|---|---|---|
| C1 | Greeks per ticker and per expiry (delta, theta, vega; delta notional), account selector, coverage warnings when Greeks are missing | TM `market_metrics.py`, `/risk` | Audited 2 Oct (RISK_GREEKS_AUDIT.md). |
| C2 | Short options at assignment risk / expiring soon | TM `/risk` | TM only. |
| C3 | IV rank / percentile per ticker (daily history from IBKR) | TM `market_metrics.py` (`iv_cache.json`) | **Overlap** with E2, E5. |
| C4 | Accounts and margin: headroom, net liq by account | TM `/risk`; OD Market tab "Accounts" | **Overlap.** |
| C5 | Risk graph per open ONE trade (today / chosen date / first expiry, date and IV sliders), Greeks per trade and book, worst case in range | OD Risk grid "Trade cards", `desk/risk.py` | OD only for ONE trades. FLY and PV have risk graphs for *candidate* structures (F7, G6). |
| C6 | Whole book vs % market move (RUT beta), book what-if over a horizon | OD Risk grid "Book graph", "What-if" | OD only. |
| C7 | Gap what-if (±1.5%/±2.5% open gap, live futures, VIX −3 to +6) per account | OD Risk grid "Gap what-if", `desk/risk.py:495` | OD only. |
| C8 | Trade plan per open trade (target, decide line, hard stop, time stop, adjustment allowed) | OD Risk grid "Trade plan", `desk/a14rules.py`, `web/plan.js` | OD only. |
| C9 | Capital use: margin and days tied up by DTE at entry vs closed A14s | OD Risk grid "Capital use" | OD only. |
| C10 | Limits check (% NAV, ids per ticker/account), editable limits | OD Now tab, Rules tab, `desk/limitcfg.py` | OD only. |
| C12 | Limits he can try (24 Dec 2026, new): the most one bad trade, a bad day (5%) and a 10% crash may cost, per account. Typed values answer at once, are remembered as a trial that judges nothing, and are kept together. The older worst-case limits stay beside them and can be switched off. Send to Stage says how many lots fit | hub `risk/badday.py`, `risk/limits.py`, `tabs/risk/trades/limitRules.ts` | Hub only. |
| C13 | Stress test (24 Dec 2026, new, an idea from Optiverse): the whole book at ten SPX moves and six volatility changes, in $ or % of NAV, the usual pair outlined, and which trades make any cell. Second tab: every past day or week since the VIX began replayed on today's trades (1 in 20, 1 in 100, the worst dozen, the days everybody remembers) | hub `risk/stress.py`, `api/risk_trades.py`, `tabs/risk/trades/Stress.tsx` | A model. Stocks move by their own one-year beta to SPX, or one for one when the hub has no year of prices, and that is said. A volatility shift is in points of 30-day volatility; longer options move less. |
| C14 | Target or stop first, beside every open trade (24 Dec 2026, new): the simulation of the trade plan as a column and a bar on Risk graphs, with lines where the target and the stop would be reached today | hub `api/plan.py` (`/odds`), `tabs/risk/trades/TradeGraph.tsx` | Same simulation as G23. Hidden once a way out has been reached; a "too slow" or "roll" advice no longer hides it. |
| C15 | Zoom and move on every risk graph (24 Dec 2026, new): mouse wheel or + and − to zoom, drag to move, double-click or "Whole trade" to go back, a bar under the prices for the part on screen; the P&L axis refits to what is shown. Pinch and drag on the phone | hub `ui/zoom.ts`, `ui/ZoomBits.tsx`, `risk/graph.py` (`frame`, `axis`, `thin`) | A graph opens on the whole trade and its curves run on to half and one and a half times the price. The zoom stays through a price refresh and starts over with another trade. On: Risk graphs, Manage, Today, Ideas (Index, Stocks, Strategies, Modeler), Trade replay, phone Graph and Ideas. The Range slider on Risk graphs is gone; the whole-book curve keeps its own. |
| C16 | Volatility slider that treats expiries differently (24 Dec 2026, new, an idea from Optiverse): on Risk graphs, Book move and the Modeler a shift is in points of 30-day volatility and later options move less; what each expiry gets stands beside the slider. Also: with four trades beside each other on a small screen the Modeler's table no longer runs off its panel | hub `risk/model.py` (`reach`, `shifted`), `risk/graph.py`, `modeler/figures.py` | The stress test's rule: all of it up to 30 days, then less by the square root of time. A rule of thumb, not measured. Limits, Overnight gap and the book's what-if grid still move every option by the full amount. |
| C17 | Exit orders (24 Dec 2026, new, an idea from Optiverse): which open trades have a closing order waiting in TWS and which have none. Each trade is a line from its stop to its target with its P&L now and every order where it would leave the trade; the target order to type is one click away. Also a line on Today and in the phone's Plan | hub `positions/orders.py`, `risk/exits.py`, `api/exits.py`, `tabs/risk/trades/ExitOrders.tsx` | Read only: it reads every open order TWS shows and never changes one. An order staged but not transmitted is not shown by TWS. When the orders can't be read it says unknown, never "none". An order that fits two trades in one account stands on both, marked. |
| C18 | Delta, gamma, theta and vega under a risk graph (24 Dec 2026, new, an idea from OptionNet Explorer): one or all four over the same prices as the graph above, one line a date in the same colours, moving with its zoom. One choice for every risk graph: Risk graphs, Manage, Modeler and the large window | hub `risk/greeklines.py`, `POST /api/risk/greek-lines`, `tabs/risk/trades/GreekLines.tsx` | Model, with the volatility the graph itself uses, the slider included. Not drawn at expiry, where nothing is left of them. A graph without its options' volatility offers none |
| C11 | Cost-basis convention panel (ONE moving average vs IBKR FIFO, divergence by ticker) | TM `/risk` | Related to A4. |

### D. Market regime and conditions

| ID | Feature | Where | Notes |
|---|---|---|---|
| D1 | Regime banner Risk-on/Mixed/Risk-off (SPY/QQQ/IWM vs 50/200-day, VIX), distribution days (info), down-volume "panic" proxy, sector RS | PV `scanner/regime.py` | **Overlap** with D2–D4 in spirit, different inputs. |
| D2 | Validated big-move signals (>3% SPX move in 3 sessions; 7 signals with hit rates since 1990) | FLY `regime.py` | FLY only. Validated out of sample (CLAUDE_HANDOFF.md). |
| D3 | VIX conditions panel, trade readiness size call (VIX level/conditions since 1990, 5 market warnings since 2010, sector rotation since 1999) | OD `desk/vixcond.py`, `desk/readiness.py`, `desk/warnings.py`, readiness bar | OD only. |
| D4 | Market tab: SPY and market warnings, breadth (% above 20/50/200 by sector), volatility, sector rotation map, cross-asset ratios + Canary, watchlist signals (STFS / BB+RSI) | OD `web/market.html`, `desk/market.py` | OD only. |
| D4 sub-IDs | D4a SPY & market warnings, D4b Breadth, D4c Volatility, D4d Sectors, D4e Cross-asset + calendar, D4f Accounts & watchlist signals | OD `web/market.html` | For Phase 3 tick-off. |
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
| F7 | Calendar scanner: every front/back pair ranked by contango, z-score, forward premium, forward vol vs realised; heatmap; TimeEdge/Triple/TimeZone gates; your open calendars | OD Calendar scanner tab, `desk/analytics.py` | OD only for pair ranking. SPX/RUT calendars stay off the new-trade screens, scans and chain fetches while `index.pause_calendars` is on (22 Dec 2026). |
| F8 | Today's pick: Calendar vs A14, SPX vs RUT, edge per day held, one pick | OD `desk/pick.py`, Today's pick tab | Overlap in purpose with F9. |
| F9 | Today's verdict: good day/time to enter and which structure; "Scan all strategies" overview; ranked alternatives #2..N | FLY `verdict.py`, `alternatives.py`, `app.py` | Overlap with F8. |
| F10 | Entry alerts (banner + optional sound) when entry heuristics fit | FLY `app.py` | FLY only. |
| F11 | Account switch MGN/SMSF with SMSF rules (no short call expiring before its long; cash indexes blocked for diagonals) | FLY sidebar; PV header + `options_structures.py` SMSF tags | **Overlap** (two SMSF rule sets; check they agree). |
| F12 | Demo / offline mode (Yahoo + Black-Scholes with VIX skew model, bundled CSV history) | FLY `market.py`, `pricing.py` | FLY only. PV has a demo mode too (`scanner/demo.py`). |
| F14 | FLY screens and controls: top tabs Scan / Risk / Stage / **Details** (full legs and Greeks, validated signals and hit rates, methodology, TWS log); market-data type selector (auto/live/frozen/delayed/delayed-frozen); host/port/client ID with "New random ID"; combo mode (split 2 combos vs unified 5-leg); per-combo lots and limit prices; IV-shock slider; show Both / Front expiry / T+0 | FLY `app.py:396-401,1083,1226-1484,1749` | FLY only. |
| F15 | FLY behaviour flags: `positions.skip_same_side`, `positions.check_live`, `positions.avoid[]`, `ib.prefer_monthly`, `strategies.*.include_weeklies`, `event_calendar[]` | FLY `settings.yaml:105-217` | |
| F13 | "Test TWS connection" diagnostics (subscriptions, market-data type, plain-English IB errors) | FLY sidebar, `ib_live.py`; OD Recorder tab button | Overlap. |

### G. Equity price-volume scanner and single-stock options structurer

| ID | Feature | Where | Notes |
|---|---|---|---|
| G1 | PV scan: long candidates (26w breakout, 50d reclaim, heavy up week, washout), no-new-longs, don't chase, washout watch, persistence and decay, points from measured edge | PV `scanner/engine.py`, Scan tab | PV only. |
| G2 | Universes: TradingView watchlists, Russell 2000 liquid slice (IWM holdings), options universe (~180 names) | PV `scanner/universe.py`, `russell.py` | PV only. |
| G3 | Evidence: walk-forward event study per setup × size; evidence on my list | PV `scanner/evidence.py`, Evidence tab | PV only. |
| G4 | Bar replay (30 bars back) and per-ticker detail (Why / Weekly / Numbers / Edge) | PV Scan tab | PV only. |
| G5 | Options Structurer: chart states, tiers, finalists, chains (TWS or Yahoo), liquidity gate, PASS/CHECK/FAIL | PV `scanner/options_*`, Options tab | PV only. |
| G6 | Structures: bull call, call diagonal/PMCC, ZEBRA, bull put (sell ~20 delta, buy ~5 delta), cash-secured put (extra card), bearish iron reversal hedge, ITM diagonal (income), with payoff chart. 22 Dec 2026: jade lizard, defined-risk big lizard, iron condor and asymmetric iron reversal removed, no edge after costs (`docs/research/STOCK_STRUCTURES.md`) | PV `scanner/options_structures.py` | PV only. |
| G7a | Quick check (1–5 tickers) | PV Options sub-tab | PV only. |
| G7b | Hedge tab (index ETF hedge panel) | PV Options sub-tab | PV only. |
| G7c | Held positions tab (shows A12) | PV Options sub-tab (`app.py:893`) | Same data as A12. |
| G7d | Diagonal finder (7-point LEAPS checklist, "only 6+ of 7" filter) + trade plan, ⚡ Live card | PV Options sub-tab | PV only. |
| G8 | Earnings / ex-dividend checks (Yahoo, ET dates) | PV `options_data.py` | PV only. |
| G9 | Roll monitor for held ITM diagonal (time value left: HOLD / ROLL SOON / ROLL NOW) | PV | PV only. |
| G10a | Track record: PV calls (5/10/20-day outcomes vs SPY and normal, by grade/setup) | PV `scanner/journal.py`, `data/journal.sqlite` | Overlap in idea with I1 (OD journal is real trades). |
| G10b | Structurer record (paper-scored cards at expiry) | PV `options_journal.py` | |
| G10c | Entries (raw journal rows) | PV Track record tab | |
| G10d | Income tool log (ITM diagonal cards) | PV `income_cards` table | |
| G11 | CLI scan (`run_scan_cli.py`: lists, as-of replay, refresh evidence, options, IV sweep, snapshot) | PV | PV only. |
| G12 | PMCC research backtest (out-of-sample, model-priced) | PV `research/pmcc_backtest.py` | Research, not UI. |
| G13 | Scan inputs: data-source radio (Auto / TWS only / Free), default list checkbox, TradingView lists multiselect, **upload a TradingView export**, **paste tickers**, Russell slice checkbox, **force full re-download** | PV `app.py:170-200` | PV only. |
| G14 | CLI flags: mode `auto/tws/free`, `--lists`, `--no-defaults`, `--no-journal`, `--ticker`, `--only-ticker`, `--account MGN/SMSF`, `--no-r2000`, `--hide-held`, `--show-grades` (plus G11's) | PV `run_scan_cli.py:32-50` | |
| G15 | Behaviour switches: `shorts.allow_promote` (graded SHORT side, off), `rules.project_intraday_volume`, `tws.use_rth`, `options.itm_diag.enabled/pullback_entry/short_mode`, `options.journal`, `options.include_pv_longs`, `iv_sweep.auto/include_pv_longs`, `pv_universe.r2000_slice`, `options.smsf_far_dated_diagonals` | PV `settings.yaml` | Shorts-promotion gate is a real feature of G1. |
| G16 | Controls: scan list selector (long / bear / dc / wash / wk / all), "step back N bars" slider, Options filter popover (chart states, hide tickers I hold), "only 6+ of 7" toggle | PV `app.py:342,432,836-838,910` | |
| G17 | Strategy map (6 Dec 2026): stocks = chart state × IV regime from the structurer's own plan(), index = VIX/VIX3M × VIX9D/VIX gates; live marker + 4-session trail; both on Ideas → Strategies → What fits today since 24 Dec 2026 | new (Gemini notes idea, Bhavik picked the mock) | Heuristic placement; index gates validated. |
| G18 | Triple oversold bounce (19 Dec 2026): SPY/QQQ/IWM, close > 200-day, 50-day rising, %B < 0.10, RSI(2) < 10, %K(14) < 20; ~30 DTE call debit spread, exit RSI(2) > 70 or 10 days; Stocks → Bounce, Session → Enter line, rule book, playbook | `stocks/bounce.py`, `/api/stocks/bounce`, `Bounce.tsx` | Research `docs/research/BOUNCE.md`; option prices are model. |
| G19 | Where a held stock trade stands (23 Dec 2026, new): per open ONE trade on a held stock/ETF, total P&L and breakeven with past rolls included, days left, and which of the hub's own exit rules (`exits.STRUCTURE_RULES`) has fired on live marks. Stocks → Held & rolls, Session → Brief, phone Book → Stocks (also shows the earnings, ex-dividend and in-the-money put warnings) | hub `stocks/trade_stand.py` | Judgement rules, not backtested. Shown beside the 50-day status, never changes it. No market mid, no entry price or a leg IBKR no longer holds = missing. |
| G20 | Manage one held trade (24 Dec 2026, new; replaces the Roll page): hold, roll or close on one screen. Every strike and expiry in a grid with the credit or debit, delta, breakeven and time value of each choice, today's and the new risk graph on one chart, extrinsic left, the exit rules and the size of the order. Book → Trades → Manage, and inside Today | hub `stocks/roll.py`, `stocks/roll_chain.py`, `api/manage.py`, `tabs/manage` |
| G21 | Held trades: sort any column, filter by name or ticker and by expiry (24 Dec 2026, new). Plans, Risk graphs, Stocks held, Held by ticker, legs | hub `ui/pick.ts`, `ui/pickbar.tsx` |
| G22 | Modeler (24 Dec 2026, new): type any ticker, the hub reads its price, expiries and the strikes worth looking at from TWS (Yahoo, about 15 min late, when TWS can't). Start from the hub's own structures or from the option chain, compare up to four trades on one risk graph and in one table of figures, move the date and the volatility, see profit and loss by price and date. On an open trade: existing, modeled and combined on one graph. The chosen one goes to Stage like every ticket. Ideas → Modeler | hub `modeler/`, `api/modeler.py`, `tabs/model/` | Hub only. After today everything is the hub's model (Black-Scholes). |
| G23 | Trade plan (24 Dec 2026, new): for every index and stock strategy when and at what price to enter, what to do on the way, and every way out (target, hard stop, close below a strike, exit line, VIX/VIX3M turn, date, roll window, earnings, ex-dividend), drawn as a calendar, a money line, a price ladder and how it tends to end. For an open trade each rule says how near it is. Book → Trades → Trade plans puts all open trades on one calendar. Shown in the Modeler, on Send to Stage, in Manage and from Today | hub `tradeplan/`, `api/plan.py`, `tabs/plan/` | Hub only. The numbers are the ones Exit plans and the stock exit rules already use; a shape with no rule gets a general guide that says so. |
| G24 | Strategies (24 Dec 2026, new; replaces the Desk page, the Playbooks chip and the two Strategy map tabs): every strategy the hub trades, one at a time (the trade drawn at five dates, its plan, its test and the video it came from), side by side, what fits today, and the ones looked at and not used with the reason. Ideas → Strategies; on the phone Ideas → Strategies | hub `strategies/`, `api/strategies.py`, `tabs/strategy/`, `phone/Strategies.tsx` | The plan is built by `tradeplan/`, the test numbers are the ones in `docs/research`. Examples use a made-up price and the hub's model. |
| G25 | Modeler chart (24 Dec 2026, new): daily candles with the 21, 50 and 200-day averages, the range the options expect two times in three, each leg at its strike until it expires, breakevens, and which of the hub's strategies fit this chart and these option prices | hub `modeler/look.py`, `tabs/model/Look.tsx` | A stock's fit is the structurer's own list for its chart state and IV; an index's is its gates, minus what the verdict says to stand aside from. |
| G26 | Ideas for a held trade (24 Dec 2026, new): what it could become (ZEBRA into a diagonal, more time, one more call sold, the short call bought back, a put rolled down and out, half off), each priced from one reading and drawn against what he holds now, up to three compared. The chosen one goes to Stage. A held diagonal warns when its short call moves nearly as much as its long one | hub `modeler/repairs.py`, `tabs/model/logic.ts` | Judgement, not tested. Never leaves a short call uncovered and never rolls a put for a debit. |
| G27 | Ideas worked out ahead (24 Dec 2026, new): once an hour in the US session, from 20 minutes after the open and never in the last hour, the hub prices the same ideas as G26 for every held stock trade that needs a decision or that he flagged on the phone, at most 8 a round, and keeps them with their time for the phone | hub `api/ahead.py` | judgement, same as G26 |
| G28 | Trade finder (24 Dec 2026, new, an idea from OptionStrat): a ticker, the price he expects, a date and the most he would risk; the hub prices the structures that fit from one reading, sizes them to that risk and ranks them by payoff, by odds or balanced. The pick opens in the Modeler | hub `modeler/finder.py`, `POST /api/modeler/find`, `tabs/model/Find.tsx`, `Target.tsx` | It ranks what pays if he is right and shows no edge; the page says so. Fees and a quarter of the spread are taken off. What the verdict says to stand aside from carries its warning |
| G29 | Strikes he can drag on the Modeler's graph (24 Dec 2026, new, an idea from OptionStrat): a flag per modeled option, green bought and red sold, that jumps between listed strikes while the graph and the figures follow. Shift moves all of them, arrow keys move one strike | `tabs/model/Handles.tsx`, `logic.ts` (`slide`, `rowsOf`) | It edits the model only. A strike another option of the same kind stands on is passed over. On a change to a held trade, the options that close what he holds have a grey flag and stay put |
| G30 | Index dips in shares (25 Dec 2026, new): SPY, QQQ, IWM bought at the next US open after RSI(2) closes under 10 in an uptrend, sold at the open after it closes over 70 or after 10 trading days. Decided on finished days only, for one look a day while the US market is shut. Shares per account (free cash is the limit in SMSF), 20% per ETF and 40% with the strict signal, both halved for his first 20 trades. Ideas → Stocks → Bounce → Every dip, Today's list, a phone alert, the phone's own page (Ideas → Dips, and its To do list; view only), a TradingView copy | hub `stocks/dips.py`, `tabs/stocks/Dips.tsx`, `phone/alerts.py`, `frontend/src/phone/Dips.tsx` | Tested on daily bars, next-open fills (`docs/research/DIPS.md`). The edge has shrunk since 2018. |
| G31 | Leaders (25 Dec 2026, new): the 20 strongest of the 500 most traded US stocks, picked again once a month, as 20 small charts, a map, the test against the S&P 500 fund and the odds of a triple. Beside each stock his TradingView template "Multi-Bagger - Investment.SK" as three lights, and the company's accounts. On the phone too, under Ideas (N10) | `stocks/leaders.py`, `sources/yahoo_weekly.py`, `/api/stocks/leaders`, `tabs/stocks/Leaders.tsx`, `phone/Leaders.tsx` | Heuristic: the lead over the index fund is not proven. Research `docs/research/MULTIBAGGERS.md`. Look-only |

### H. Rules, plans and daily actions

| ID | Feature | Where | Notes |
|---|---|---|---|
| H1 | Now tab: can I open anything, am I within limits, what do I do with what I hold, read of the week, rules-not-dollars log | OD `web/now.js` | OD only. Newer than the README. |
| H2 | Rules tab: searchable rulebook, change your limits | OD `desk/rulebook.py`, `a14rules.py` | OD only. |
| H3 | Actions tab: do today (exit/close/decide), new trades, coming up, A14 ladder, event risk, overnight, stress, pre-close, market conditions, orders & alerts to have in TWS, data check | OD `web/actions.js` | OD only. |
| H4 | Strategy gates (TimeEdge, Triple Calendar, TimeZone) | OD Term structure + Calendar tabs | OD only. |
| H5 | PV Rules tab (rules, ITM diagonal trade plan from settings.yaml) | PV Rules tab | PV only. |
| H6 | Plain-English recommendation per structure | FLY | FLY only. |
| H7 | Session tab: guided trading workflow in four steps (Check go/no-go verdict, Manage trades due, Enter one best structure per strategy, Stage & wrap with a session log); opens itself at the last-hour window, usable any time in market hours; stale positions, marks or chain block new entries | new (5 Dec 2026, `docs/design/MOCK_SESSION.html`) | Hub only. |
| H8 | Today (23 Dec 2026, replaces the Session tab's steps): the last hour as one list that stays on the left (Ready?, Open trades, New trades, Stage and finish) with one task open beside it. Trades due, flagged on the phone or waiting on Stage are items of their own; a trade due in another account is named. Market, Events, Limits, Rules and the plan check open next to the task; leaving Today leaves a button back to it. Beside Send, a check list: prices, limit against mid and natural price, most that can be lost as a share of the account, clash with open trades, exit plan, verdict. Old or model prices stop a new trade; everything else warns | hub `tabs/today/`, `ticket_checks.py`, `POST /api/stage/check` | new |

### I. Journals, evidence and backtests

| ID | Feature | Where | Notes |
|---|---|---|---|
| I1 | Trade journal of real ONE trades: Trades, Table, Overview, Edge (R), Confidence (Wilson/bootstrap), Discipline, Risk taken, Behaviour, Review, Settings; notes/tags/tickets/overrides/pre-commits; JSON export/import | OD `desk/journal.py`, `positions.py`, `web/journal*.js` | OD only. |
| I2 | Evidence: closed TimeEdge/TimeZone/Flyagonal trades (OptionStrat before June, ONE after) vs conditions at entry | OD Evidence tab, `desk/trades.py`, `conditions.py` | OD only. Pre-June history comes from OptionStrat files: import it once as history; no live OptionStrat link. |
| I3 | Backtest "your rules replayed since 2009" (A14 exits by DTE, year by year, term structure, re-centring, same-close vs next-day) | OD `desk/backtest.py` | OD only. |
| I4 | September 2026 broker diagnostic report (one-off) | TM `analysis/` | One-off. |
| I5 | Due-items count: `/api/journal/due` (`journal.due()`) and the per-tab count badges (`nbadge`) on Now, Actions, Pick, Risk, Market, A14, P&L etc. | OD `app.py:263`, `web/index.html:26-29` | Badges are a nav pattern worth keeping in the merged UI. |
| I6 | Signal and fill log (Review → Signal log): every Index, Stocks and Bounce idea when it appears on live quotes (legs with bid/ask, gates, exit rule), a paper result at real quotes once a day until its exit rule fires, and your IBKR fills matched to the idea. Refused Index ideas are followed too. Append-only, hash-chained | New, 22 Dec 2026 (Meta Muse review, brief 17): `review/signals.py`, `review/signals_loop.py` | Forward evidence, not a backtest. Exit rules are heuristic: Index = the trade cards in `risk/plans.py`, Stocks = the card's own rule (`exits.CARD_EXITS`, also used by the card replay), Bounce = its own rule. Frozen or delayed quotes decide nothing. Followed is a sample, named beside the averages (`signals.SAMPLE`): Index the first accepted and first refused idea of a day, Stocks the Take ideas once per stock and structure in 10 sessions, Bounce every signal. Fills are matched up to five sessions back; one from a day the hub was off only if TWS still lists it. |
| I7 | Trade replay (24 Dec 2026, new, an idea from Optiverse): any trade of ONE's report, open or closed, from its first fill: price with the strikes held, P&L, each step (opened, moved, rolled, part off, closed, expired), a slider and Play, and the risk graph as it stood each day | hub `story/`, `api/story.py`, `tabs/story/` | Review → Trade replay, and Manage → Story so far. Days in between are the model's; the hub's own daily marks are green dots; the end is the real result. |
| I8 | Why it won or lost (24 Dec 2026, new, an idea from Optiverse): each result split into time, price move, volatility, costs and what can't be explained, per trade, per option, per strategy and since the last close | hub `story/split.py`, `tabs/story/Why.tsx` | The parts always add up to the real result (Shapley shares of a Black-Scholes model). A fill that doesn't fit the day's price is refused with the reason. "Since the last close" needs the leg prices the hub keeps from now on (table `trade_marks`). |
| I9 | Best and worst so far (24 Dec 2026, new, an idea from Optiverse): the highest and lowest profit of each open trade since entry, what it gave back, and whether it was at its target or past its stop before. Book → Trades → Best and worst, in Story so far, and on the phone | hub `story/extremes.py` (table `trade_range`), `tabs/story/BestWorst.tsx`, `range.ts`, `phone/Trade.tsx` | Read every five minutes in the US session, from fully live prices only and not in the first 15 minutes. Days before the hub kept it are worked out from daily prices and marked ≈ |
| I1 sub-IDs | I1a Trades, I1b Table, I1c Overview, I1d Edge, I1e Confidence, I1f Discipline, I1g Risk taken, I1h Behaviour, I1i Review, I1j Settings | OD Journal tab | For Phase 3 tick-off. |

### J. Orders

| ID | Feature | Where | Notes |
|---|---|---|---|
| J1 | Stage Cboe BAG combo (split fly + diagonal or unified 5-leg) with `transmit=False`, confirmation checkbox, persistent staging connection (client 77) so staged orders survive | FLY `orders.py`, `staging_session.py`, Stage tab | **The only order-capable code in all 4 apps.** Every other app promises read-only. Phase 2 must decide how to isolate this. |
| J2 | "Orders & alerts to have in TWS" (suggested GTC target + 2 alerts per open trade; text only) | OD Actions | Read-only. |
| J11 | Roll a held stock trade as one order (24 Dec 2026, new): closes the held legs and opens the replacement, at most the lots he holds, same tick, type-the-ticker and `transmit=False` as every ticket | hub `tickets.py`, `ticket_claims.py` | Stocks and ETFs only. Index trades still roll as a close and a new trade. |
| J12 | The plan is saved with the ticket (24 Dec 2026, new): his own target, stop, exit date and reason. It joins the open trade once ONE shows it (same account, ticker and contracts), and from then on his numbers decide on Manage, Today and Exit plans | hub `tradeplan/store.py`, `stocks/trade_stand.py` | Saves numbers and words only. Nothing here builds an order. |

### K. Data sources

| ID | Source | Used by |
|---|---|---|
| K1 | TWS / IBKR API: positions, executions, account summary, `reqPnL`/`reqPnLSingle`, option chains + model Greeks, historical bars, IV | All four (4 separate connection layers, 2 libraries) |
| K2 | ONE Summary / Detail Report CSV exports | TM, OD |
| K3 | OptionStrat exports (`all-active` XLSX, `all-expired-by-symbol` XLSX) | TM (active), OD (expired). **Dropped 2 Dec** except a one-time import of past expired trades for I2. |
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
| N9 | OD behaviour settings: `auto_update.enabled` + `open_min/closed_min/surface_min`, `record.time_et`, `risk.stress.limit_pct/cap_pct`, `risk.cash_flows[]` (manual deposits/withdrawals into NAV/P&L), `config.local.json` overrides (`account_map`, `account_labels`, `name_fixes`) | OD `config.json`, `config.local.json` | Account IDs not copied. |
| N10 | Phone companion (19 Dec 2026, new): read-only phone app (Galaxy Fold folded/unfolded) fed by an encrypted copy the hub pushes to a private GitHub repo; phone notes, flags and watch adds come back to System → Phone | hub `phone/`, `api/phone.py`, `frontend/src/phone/` | new |
| N11 | Separate Markets, Index and Stocks pages folded into the main tabs (22 Dec 2026): Stocks → Ideas → Quick screen (saved bars, no chain; Update bars fetches free daily bars for names that are behind), the ticker drawer's Desk strategies (removed later the same day, mostly losing structures), Index → Fetch chains per index, Close on Stage and Visual Lab from Session → Manage, Trade graphs and Plans. Old addresses open the matching tab. A new SPX or RUT trade gets a red warning next to Send and on its Stage ticket when its structure reads Stand aside or the day reads Manage only; it can still be sent (Bhavik's choice). Not carried over: the page's own Allow / Stand down switch, its own verdict and size, the other-account clash block, the rejected list | hub `stocks/quick_screen.py`, `desk/book.py`, `snapshot.entry_warning`, `api/stage.py`; `frontend/src/tabs/stocks/Screen.tsx`, `tabs/risk/trades/CloseToStage.tsx` | new |
| N12 | One map and one data line (23 Dec 2026, new): the seven tabs become four areas named by what you do, the same on the PC and the phone: Today, Book, Ideas, Review; System sits behind the gear. Every page has one plain line saying what it is for, Ctrl+K finds it by name, purpose or old name, and old addresses still open. One line on every screen says whether TWS is live and whether what that screen uses is current; amber names what is old, and Refresh (key R) reads only that. One clock with the time to the close | hub `shell/nav.ts`, `shell/line.ts`, `shell/DataLine.tsx`, `system/dataline.py`, `GET /api/system/line` | new |
| N13 | Phone in the same four areas (23 Dec 2026, new): Today (To do, Go / no-go, Events), Book, Ideas (Index, Stocks, Market, Rules, Desk), Review. The bar on top answers "is this from today's session?" in two parts, the age of the PC's copy and when this screen's figures were read; tap it for every reading and the reason. ⚑ flags a trade, stock or idea for the last hour: it goes through the encrypted notes and joins Today on the PC. The phone never trades or stages | hub `frontend/src/phone/` (`asof.ts`, `todo.ts`, `Fresh.tsx`) | new |
| N14 | The separate Desk page (`/desk`, Options Live Trading Desk v18) taken out (24 Dec 2026): what it did better is in G24 to G26, on the hub's own prices. An old bookmark opens Ideas → Strategies. Not carried over: its own price feed, the strategies the tests rejected, and repair graphs that counted future income as already earned. `/api/desk/*` stays | hub `app.py`, `api/desk.py` | |
| N15 | The phone shows each open trade in full (24 Dec 2026, new): Plan (dates, money line, how it ends, every rule and where it stands), Graph, Story, Why, Ideas and Legs, plus the stress test, past market days and his limits under Book. View only, in the encrypted copy | hub `phone/Trade.tsx`, `phone/Stress.tsx`, `phone/payload.py`, `/api/story/open` | view of G23, C12 to C14, I7, I8, G27 |
| N16 | Phone alerts (24 Dec 2026, new, an idea from Optiverse): the phone gets a notification when an open trade reaches its target, its stop or exit line, or its exit date or roll, only in the hours he chooses. The bell in the phone app and System → Phone alerts show the day as a bar with the US session on it, three switches, and what was sent | hub `phone/alerts.py`, `phone/push.py`, `api/phone.py`, `ui/AlertBits.tsx`, `ui/hours.ts`, `phone/AlertsPage.tsx`, `phone-public/sw.js` | The rules are the trade plan's own. Told once per rule; again only on a later day after it stopped being true. Outside his hours it waits and goes out only if still true. Never on old prices or the demo book. The message is sealed for his phone (Web Push), so the push service can't read it. Needs the PC, the hub and TWS running. |
| N17 | My alerts (24 Dec 2026, new, an idea from Tented): "tell me when" on his own conditions, up to four that must all be true at once: price, P&L, position delta, one option's delta, days left, a date, a New York time, held for some minutes. Each condition is a line with the mark, the price now and the trade's strikes and breakevens, and the mark can be dragged. A planned change from the Modeler is saved with it and opens there, priced again, when it comes true. Book → Trades → My alerts, a button in Manage and the Modeler, a step in Today, the bell and the trade on the phone | hub `own_alerts/`, `api/own_alerts.py`, `phone/alerts.py`, `ui/CondRail.tsx`, `ui/ownalerts.ts`, `tabs/alerts/`, `tabs/today/OwnAlert.tsx`, `phone/OwnAlerts.tsx` | It only tells. Nothing is staged or sent. Prices are read each minute, P&L and delta every 5, in the US session only. A value that can't be read never counts as true and breaks the held time. "Chance it gets there" is a model's estimate from the options' volatility, no trend. |
| N18 | One hub on the Mac Mini, opened from the trading PC (24 Dec 2026, new): the hub starts and restarts by itself on a Mac, reads from whichever TWS holds the one IBKR login (the PC's first, else the Mac's), stages into that same TWS, and is opened from the PC over a private link. The PC's launcher hands it each new ONE report. One command packs the whole hub into an encrypted file for the move | `core/tws.py` (`places`, `logged_in`), `staging/runner.py` (`follow_hub`), `core/security.py` (`private_ok`), `positions/report_in.py`, `system/move.py`, `launcher/mac/`, `launcher/common.ps1`, `docs/MAC.md` | Switched on by settings only: without them everything is as before. The hub still listens on 127.0.0.1 only. A TWS counts as logged in when it can fetch a daily bar of SPX. Not yet tried with two real TWS programs. |
| N19 | Day and night colors on the phone (25 Dec 2026, new): a sun or moon button on top of every phone screen. Until it is tapped the app follows the phone's own setting. The app says when it was made (tap the reading at the top left) | hub `src/phone/look.ts`, `src/phone/Fresh.tsx` | Before this the phone app was always dark, whatever PR 160 did to the day colors |

---

## 3. Main overlaps (to settle in Phase 2)

1. **Reconciliation and ONE import files (A2–A4, A9; BUG-3, BUG-14, BUG-15)**: TM and OD both do it. TM's version is stricter (completeness check, quarantine, advisor allocation, staleness guard, ghost/unsettled/busted banners). OD's copy (from the "fold-in") lacks these. Keep TM's engine.
2. **P&L and NAV (B1–B3)**: two methods for "today by ticker" and two NAV histories written in parallel (`nav_history.json` and `account_daily`).
3. **Risk (C1–C7)**: TM has per-ticker/per-expiry Greeks, IV rank, assignment, margin. OD has risk graphs, book what-if, gap what-if, plans. Complementary; merge into one Risk area.
4. **SPX structures (F1–F9)**: the 130-day fly + call calendar exists in both OD (model) and FLY (live chain + staging). Put BWB exists in both (OD A14 scanner, FLY BWB). Calendars in both. Two "today's pick/verdict" engines.
5. **Regime / conditions (D1–D3)**: three regime models (PV risk-on/off, FLY validated big-move signals, OD readiness/VIX conditions). They answer different questions but share inputs.
6. **IV history (C3, E2, E5)**: three separate stores (TM `iv_cache.json`, PV `iv_history` in SQLite, OD recorded surface in `desk.db`).
7. **TWS plumbing (K1)**: four connection layers, two libraries (`ib_async` vs `ib_insync`), seven client IDs, two default ports.
8. **Calendars, pricing maths, launchers, schedulers (N2–N6, A14)**: four copies each. A14 (TM daemon) and N3 (schedulers) are one job.
11. **Held positions (A12, G7c, A1, OD risk positions)**: PV, TM and OD each read positions from TWS on their own client ID.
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
| TM | 155 passed, **3 failed** | All 3 in `tests/test_execution_corrections.py` (advisor allocation). Cause found: BUG-1. |
| PV | 376 passed, 1 skipped | `test_live_yahoo_options.py` deselected (needs internet). |
| OD | 272 passed, 1 skipped | Clean. |
| FLY | 185 passed, **7 failed** | All 7 are Streamlit UI tests asserting "no error box". With Yahoo unreachable the app uses bundled history, which shows a real "BIG-MOVE WINDOW" `st.error` banner. Test is data-dependent (BUG-2). |

---

## 6. Bugs and errors found (not fixed)

Severity: **High** = can show wrong numbers or wrong trade info; **Med** = wrong in some situations; **Low** = cosmetic, fragile or housekeeping.

| ID | Sev | Where | What |
|---|---|---|---|
| BUG-1 | Med | `TWS Matcher/flex_export.py:371` (fix: use `(now or utcnow) - updated`, the pattern at `:173-176`) | `update_execution_journal(now=…)` takes a `now` argument but checks the previous session's age with the wall clock `datetime.now(timezone.utc)`. Live use is mostly fine, but any replay with `now` set (and the 3 advisor tests, whose fixture is dated 20 Nov) silently drops the previous-session baseline once it is >7 days old, so advisor (F-account) fills are not split and completeness reads COMPLETE instead of POSSIBLY_INCOMPLETE. Tests have been failing since ~27 Nov. |
| BUG-2 | Low | `spx_fly_app/spx_fly_app/tests/test_app_ui.py:88`, `tests/test_alternatives.py:350` | UI tests assert zero `st.error` elements, but the regime banner (`regime.py:255`) is rendered as an error whenever the market data has ≥2 signals. 7 tests fail whenever the market is volatile or Yahoo is offline. |
| BUG-3 | High | `options-desk/desk/accounts.py:385-414` vs TM `flex_export.py` | OD's ONE import CSV has no completeness check: if an execution is missed (reconnect, settlement, advisor master fill) it still serves a normal-looking import file. TM quarantines this case. Importing an incomplete file pushes wrong fills into ONE. |
| BUG-4 | Med | `options-desk/desk/market.py:476` (`releases_past`) | Uses the laptop's local date (Melbourne). During the US session the Melbourne date is already the next day, so releases dated today (US) drop out of "events before expiry" for calendar checks. |
| BUG-5 | Low | `options-desk/desk/vixcond.py:192` | Weekday notes ("Monday: VIX has risen on 62% of Mondays…", Friday note) use the Melbourne weekday. During the US Monday session it is Tuesday in Melbourne, so the Monday note never shows at trade time; the Friday note shows on US Thursday evenings instead; the third-Friday expiry-week note (`:198`) too. Wording and cache timing only, so Low (Grok). Same local-date cache keys at `vixcond.py:151` and `warnings.py:134`. |
| BUG-6 | Low | `options-desk/desk/risk.py:699` | Time to expiry for IV-from-mid uses naive local `datetime.now()` against the expiry date: up to ~16 h off in Melbourne, which skews IV on near-expiry legs. |
| BUG-7 | Low | `options-desk/desk/journal.py:240`, `desk/positions.py:102`, `desk/risk.py:390,653` | More local-date (`date.today()`) uses where the US session date is meant. Most only shift a cache or a 14-day window by a day; `journal.py:240` can look up NAV for a US date that does not exist yet. |
| BUG-8 | Low | `TWS Matcher/market_metrics.py:589,617` | `date.today()` (local) used for IV-cache freshness and history duration. The 2 Oct audit moved DTE to New York dates, but these two remain. |
| BUG-9 | Med | `spx_fly_app/spx_fly_app/settings.yaml:99` | Fallback client ID 42 collides with OD's risk/accounts client 42 when "Random client ID" is unticked; the second connection is refused (IB error 326). |
| BUG-10 | Med | `spx_fly_app/spx_fly_app/settings.yaml:98` | Default port 7497 (paper) while every other app uses live 7496. Live scans fail until changed in the sidebar; staging could go to a paper session if paper TWS is also running. |
| BUG-11 | Low | `TWS Matcher/performance_analysis.py:230`, `analysis/*.py`, `spx_fly_app/fly-launcher.ps1:7-8`, `options-desk/desk/accounts.py:24` | Hard-coded `C:\Users\bhavi\...` and `~/Downloads/...` paths. FLY and PV are run from `Downloads`. |
| BUG-12 | Low | many files | Broad `except Exception` blocks: TM 21, PV 60 (11 bare `pass`), OD 61 (7 `pass`), FLY 53 (27 `pass`). Some will hide data failures; to be reviewed per chunk in Phase 3. |
| BUG-13 | Low | `options-desk/site/` | Stale build output (see section 4): if `cloud/build.py` is not the only writer, the public site can serve old JS. |
| BUG-14 | Med | `options-desk/desk/accounts.py:385-395` (`LOCAL_TZ` Sydney at `:23`); filename `app.py:513` | ONE import file picks fills by **Sydney** calendar date. From April to early October (AEST vs EDT) the US session 09:30-16:00 ET is 23:30-06:00 Sydney, so one session's fills split across two files. Not visible now (AEDT/EST puts the whole session on one Sydney date). TM uses the US trading date. (Grok, confirmed.) |
| BUG-15 | Low | `options-desk/desk/accounts.py:396-403` | Commission still `None` is counted as 0 in NetCash but written blank in IBCommission, so a fill imported before IBKR's commission callback has the wrong NetCash. TM keeps the later, richer version. (Grok, confirmed.) |
| BUG-16 | Low | `TWS Matcher/dashboard.py:2640-2671` | State-changing actions are plain GETs with no token (`/send_email` sends email, `/check`, `/risk/check` start cycles). Bound to 127.0.0.1, but any web page in the same browser could trigger them. Merged app: POST + token. (Grok, confirmed.) |
| BUG-17 | High | hub `risk/feed.py`, `risk/metrics.py` (found 16 Dec 2026, fixed in the PR that adds this row) | Risk legs were marked at IB's model price (tick 106 `optPrice`), not the market, and ONE commissions were left out of `one_pnl`. Deep ITM SPX legs made a trade's P&L swing hundreds of dollars between refreshes (Do today: 1.MAR/APR.130/160 at +$696 "Close: target" while live bid/ask mids gave about −$410). Now: bid/ask mid, commissions counted, and a trade with a leg off a market quote gets "Check P&L" instead of a P&L-driven action. |
| BUG-18 | High | hub `risk/gap.py`, `market/surface.py`, `core/calendar.py` (22 Dec 2026 review, fixed in the PR that adds this row) | The ±5% day limit overstated one account's loss about threefold and blocked its entries. June 2027's monthly settles on Thursday 17 June (Juneteenth), the recorder looked for the Friday, and a leg missing from the recorded surface kept its vol while the other side of the same time spread slid. Now the monthly date is worked out from the holiday calendar everywhere, and both sides slide. |
| BUG-19 | High | hub `stocks/bounce.py` (22 Dec 2026 review, fixed) | One IV source stores percent (13.79), the pricing wants a fraction (0.1379): Bounce priced spreads at 1,379% vol. Now converted, and a vol outside 3–300% is refused and says so. |
| BUG-20 | Med | hub `phone/payload.py`, `frontend/src/phone/Book.tsx` (22 Dec 2026 review, fixed) | The phone's running P&L line added deposits and an account's first capture as profit, and the daily bars were blank. Now it is the same day P&L as the PC's weekly table. |
| BUG-21 | Med | hub `frontend/src/tabs/session/Manage.tsx`, `frontend/src/tabs/review/journal.tsx` (22 Dec 2026 review, fixed) | Manage counted trades with an unverified P&L as "on Hold, nothing to do today", so two trades past their target on last marks were hidden; they now read "not judged" and are named. The Journal's "Exits due" listed closed trades with no post-mortem as if they were open; it now says "Post-mortems to write" and a click opens the trade. |
| BUG-22 | Med | hub `phone/service.py` (22 Dec 2026, found on deploy, fixed) | Restarting the hub with TWS closed emptied positions, Greeks and today's P&L on the phone, because the hub only holds them in memory. The last good reading of each TWS-fed view is now kept in the database and stands in until TWS opens; the phone's top bar says what time it is from. |
| BUG-23 | Med | hub `risk/limits.py`, `risk/gap.py`, `session/check.py` (22 Dec 2026, found on deploy, fixed) | With TWS closed, legs without a volatility were priced at a stand-in (their expiry's average, or 20%), and the stress limit was judged on the result: an account read "over your limit" that was inside it on live volatilities. The figure is now shown as an estimate, and the limit reads "can't be checked": no new entries in that account until the volatilities are back, and no false alert. Worst-case caps don't use volatility and still count. |
| BUG-24 | High | hub `index/a14.py`, `index/board.py`, `api/index.py` (22 Dec 2026, fixed) | Fetching one index's chain (SPX, say) stamped the whole saved chain with the new time, so the other index's old quotes read as fresh. Each index now keeps its own time, the board judges each one on it, and the shared chain age is the oldest of them. |
| BUG-25 | Low | hub old `workspaces.py`, then `stocks/desk_study.py` (22 Dec 2026, fixed; the file is gone since) | The separate Stocks page picked strikes off the last close even with TWS open, and after moving a leg to a listed strike and expiry it still showed the target days and delta. Legs now show their own expiry, days and delta, and the spot is live when TWS is. |
| BUG-26 | High | hub `frontend/src/tabs/index/board.tsx`, `send.tsx` (22 Dec 2026, fixed) | Index → Trades: in a window about 740 px high the Send to Stage button sat below the cut edge of the panel, with no way to scroll to it. Legs and Stage are now two tabs, the send box is shorter, and a panel that still runs out of room scrolls instead of hiding. |
| BUG-27 | Med | hub old `workspaces.py`, now `stocks/quick_screen.py` (22 Dec 2026, fixed) | The fast stock screen read only the market store, which holds the index, sector and held names, so most of a watchlist was silently missing. It now takes the newest of the last Find ideas scan, the Stocks bar cache and the market store, and Update bars fetches the names that are behind. |
| BUG-28 | Med | hub `stocks/data.py` (22 Dec 2026, fixed) | Daily bar cache: names with an old parquet file beside the newer CSV were read from the parquet, which this Python can't open, so about 600 names looked uncached and every Find ideas run downloaded ten years of bars for each again. The newest readable file now wins, the weekly full refresh keeps its clock on CSV files too, and a split (saved prices no longer match the vendor's) triggers a full download instead of gluing the new month onto old prices. |
| BUG-29 | High | hub `stocks/options_data.py` (22 Dec 2026, fixed) | After hours a stock's price was taken from the middle of its bid/ask, however wide. LMT read 1.9% under its close, so strikes, deltas and the "Now" line were off for Find ideas and Desk strategies run while the market was closed. The middle now counts only when the quote is under 1% wide; else the last trade, else the previous close, and Desk strategies says which. |
| BUG-30 | High | hub `stocks/data.py`, `stocks/quick_screen.py`, `stocks/exits.py` (22 Dec 2026, fixed) | A Find ideas run in the last hour saves the day's bar as it stands, and after the close that bar was shown as the day's close (NXPI 1.9% off) while Update bars said nothing was behind. The hub now remembers when bars were fetched, marks such prices "early", prefers a finished bar of the same day and fetches it on Update bars. The exit check on held stocks had the same root: it always used the last Find ideas run's bars, however old; it now takes the newest saved. |
| BUG-31 | Low | hub `frontend/src/tabs/session/Enter.tsx`, `index.tsx` (22 Dec 2026, fixed) | Session → Enter: in a window about 740 px high the strikes and the reason on each card were cut in half, because the clock tile wrapped to three lines and took the height. The text now keeps its lines and the small payoff picture shrinks instead. |
| BUG-32 | High | hub `tickets.py`, new `ticket_prices.py`, `api/stage.py`, `staging/runner.py` (23 Dec 2026, second Meta Muse review, fixed) | Send to Stage believed the page: a request could call model prices "LIVE", a chain fetched yesterday counted as live, and an expired limit could be retried. The hub now looks up every leg's quote itself, refuses a new trade on old, model or demo prices, and shows the quote time on the ticket. A confirmed ticket keeps the account it was confirmed for, and the staging process re-reads its settings before each one. |
| BUG-33 | High | hub `frontend/src/tabs/risk/trades/CloseToStage.tsx`, `index/conflicts.py` (23 Dec 2026, fixed) | Close on Stage sent a fixed limit built from marks that could be IB's model price, without a word, and closes of XSP, SPXW and RUTW were refused. Weak legs are now named, the limit can be edited, and the button says what it doesn't close (shares). |
| BUG-34 | High | hub `stocks/data.py`, `stocks/quick_screen.py`, `stocks/exits.py` (23 Dec 2026, fixed) | After BUG-30, Update bars at 16:20 could get Yahoo's same early bar again and then call it the day's close for good. The same bar sent again within two hours stays "early" and is asked for again; a bar nobody can date never beats a finished one; demo bars are never used for the Quick screen or held stocks; and an exit judged on an early price says so. |
| BUG-35 | Med | hub `stocks/cash.py` (new), `api/stage.py`, `api/stocks.py` (23 Dec 2026, fixed) | The cash-secured put card said "Allowed" in the SMSF without looking at the cash. It now compares the strike's cost with IBKR's Available Funds in US$: short of cash is blocked in the SMSF, MGN is told the put is on margin, and a missing figure reads "not checked". |
| BUG-36 | Med | hub `review/signals.py`, `review/signals_loop.py` (23 Dec 2026, fixed; `VERSION` 3) | The signal log flattered itself: trades whose worthless wing lost its quote at expiry dropped out of the average, short puts were judged at support instead of their own strike, the cash-secured put was never followed, ideas on old quotes were followed, and rows cut off the end went unnoticed. Results from older rules now stay in their own row, with a 95% range by market period. |
| BUG-37 | Med | hub `phone/service.py`, `phone/payload.py`, `frontend/src/phone/asof.ts` (23 Dec 2026, fixed) | After BUG-22 the phone could show an old reading as current: only the top bar said so, it never ran out, the demo book could be kept as yours, and one bad row stopped the whole copy. Each screen now says what time its positions are from, a kept reading stands in for at most 4 days, and anything unusable goes out as missing with the reason. |
| BUG-38 | Low | hub `api/index.py` (23 Dec 2026, fixed) | The paused SPX/RUT calendars were off the screens but their own addresses still answered and fetched chains. They now say the calendars are paused; held calendars and the Stage warning are unchanged. |
| BUG-39 | Low | hub `positions/flex_export.py`, `snapshot.py`, `phone/crypt.py`, `ui/fill.tsx` (23 Dec 2026, fixed) | Smaller points from the same review: two advisor masters on one contract could both claim the same client shares; a stock ticket gave no warning when the account was over its limits; the Flex token was called "keyring" when it sat in a file; a price equal to the mid was called "worse than mid". |
| BUG-40 | Med | hub `positions/structures.py` (23 Dec 2026, fixed) | Two bull call spreads at the same strikes (+2/-2) were named a ZEBRA plus a naked short call, so Held plans showed ZEBRA exit advice and an alarming short call in the SMSF. Now only long calls in excess of the short calls above them make a ZEBRA. |
| BUG-41 | High | hub `core/clock.py`, `index/board.py`, `snapshot.py`, `ticket_prices.py` (23 Dec 2026, fixed) | The same SPX, RUT and FLY option quotes had three age limits: 30 minutes on Check, 60 on Stage, and on Index the whole day, where they were still called live. One screen could say stale while another scored them. Now one limit (`clock.QUOTE_MAX_MIN`, 30 minutes in the session) decides on every screen, and quotes that pass it stop being scored at that moment, not at the next fetch. |
| BUG-42 | Med | hub `system/update.py`, `system/sources.py`, `index/board.py`, `tabs/system/` (23 Dec 2026, fixed) | The screens promised "refreshes every 5 min" and a "Next automatic" time while automatic chain and market refresh has been off by default since 18 Dec. They now say what does update by itself. In the last hour SPX, RUT and VIX quotes refresh by themselves again (System → Settings → Index switches it off). |
| BUG-43 | Low | hub `system/update.py` (23 Dec 2026, fixed) | The two automatic Find ideas checks looked for a `running` field the job never had, so a build already going was not seen and could be asked for again. |
| BUG-44 | Med | hub `staging/orders.py`, `staging/runner.py`, `tabs/today/list.ts`, `tabs/stage/` (23 Dec 2026, fixed) | Every staged ticket said "TWS did not confirm it", though the orders were in TWS and filled. IBKR reports nothing about an order it holds with transmit off, so silence is normal. Staging now asks TWS a plain question after a silent order and warns only when TWS doesn't answer. It also follows each staged order, so Stage and Today say press Transmit, working, part filled, filled, cancelled or dropped. |
| BUG-45 | High | hub `stocks/cash.py`, `ticket_claims.py` (new), `tickets.py`, `api/stage.py`, `ticket_checks.py`, `core/smsf.py` (23 Dec 2026, third review, Gemini and Meta Muse, fixed) | The cash check looked at one-leg tickets of one contract only: a put sold ten times, or two puts on one ticket, went through the SMSF unchecked, as did cash nobody could read, and two tickets could spend the same cash. It now adds up the strike cost of every bare put on the ticket and on the other open tickets, checks again at confirm, and blocks the SMSF when the cash is unknown or over 15 minutes old. |
| BUG-46 | High | hub `ticket_claims.py`, `tickets.py`, `staging/runner.py`, `tabs/stage/` (23 Dec 2026, fixed) | The same contracts could be closed twice: two close tickets, or a close beside one already sent. Each contract is now claimed by one ticket until TWS says it is filled or gone; "It isn't in TWS" releases it. A sent ticket no longer says the order is in TWS, because the hub can't see an order held with transmit off. |
| BUG-47 | High | hub `phone/payload.py`, `phone/service.py`, `session/check.py`, `frontend/src/phone/` (23 Dec 2026, fixed) | A demo run on the PC could reach the phone and the limits check as if it were the real book, and lists with something missing said "Nothing due". Demo views go out as missing with the reason; an empty list says "Not known" when a part of it is missing. |
| BUG-48 | Med | hub `core/bars.py` (new), `stocks/data.py`, `stocks/exits.py`, `stocks/quick_screen.py`, `market/store.py`, `review/signals_loop.py` (23 Dec 2026, fixed) | BUG-30 and 34 again by other routes: Stooq bars, a forced Yahoo refresh and a bar saved before fetch times were kept could still pass as the day's close. One function now says close, still forming, early or undated for every source. |
| BUG-49 | Med | hub `stocks/trade_stand.py`, `tabs/stocks/TradeStand.tsx`, `frontend/src/phone/` (23 Dec 2026, fixed) | Held trades: a rule for "a daily close" fired on a dip during the day, profit rules ignored the losses of earlier rolls, option prices of any age counted, and a spread with a flat zero side listed 258 breakevens. Each check now says which date and which prices it used. |
| BUG-50 | Med | hub `positions/import_store.py`, `core/security.py`, `api/positions.py` (23 Dec 2026, fixed) | ONE import files: account names that look alike could overwrite each other's file, a link in the folder was followed, a failed IBKR request with no fills could delete a checked file, and the files could be fetched without the page's token. |
| BUG-51 | Med | hub `review/signals.py`, `review/signals_loop.py`, `positions/fill_history.py` (new), `market/chain.py`, `stocks/exits.py`, `tabs/review/signals.tsx` (23 Dec 2026, fixed; `VERSION` 4) | Signal log: the page named one sampling rule for all sources, fills made while the hub was off never matched, frozen quotes, yesterday's close and an hours-old VIX/VIX3M could fire a paper exit, and an expired trade settled on the 15:50 price. The paper trades, the cards and the card replay also closed by different rules; there is one now (`exits.CARD_EXITS`). |
| BUG-52 | Low | hub `tabs/review/signals.tsx`, `tabs/market/views.tsx`, `tabs/market/Strip.tsx` (23 Dec 2026, fixed) | With real data three screens scrolled at 1440x740: Signal log (By rule 66 px, Ideas 150 px), Sectors (20 px) and Readiness by structure (48 px). Badges and dates broke onto a second line, and demo data had shorter names. Tables there now size to the window. To check a screen, measure `.page`, not the document: only `.page` scrolls. |
| BUG-53 | Low | hub `tabs/stocks/Structure.tsx`, `Structurer.tsx`, `ui/fit.tsx` (23 Dec 2026, fixed) | Ideas > Stocks > All structures scrolled 28 to 305 px inside a stock at 1440x740 (the demo had no stock ideas loaded, so the sweep missed it). The figures now sit under the table and the chart beside it; rules, notes and legs open in the drawer; a playbook gets the full width and Stage the wide column. Market > Volatility was 1 px too tall: a fitted table now gives up a row for that too. |
| BUG-54 | High | hub `tabs/stocks/Structurer.tsx`, `tabs/index/send.tsx` (since 10 Dec, fixed 23 Dec 2026) | Ideas > Stocks > All structures made its Stage ticket for the account Find ideas last ran for, not the one picked: with SMSF picked after an MGN run it checked, and would have sent, an MGN ticket. A note said so but pointed at a button that is not on the page. The ticket now follows the account picked, and every Send to Stage button names its account. |
| BUG-55 | High | hub `staging/runner.py`, `ticket_claims.py` (23 Dec 2026, fixed) | A ticket cut off by a crash of the staging process was marked failed and then held nothing: its close or its cash could be used a second time while the first order might already be in TWS. It now keeps its contracts and cash until it is looked at in TWS. An order that went out also counts when only reading TWS's answer failed. |
| BUG-56 | High | hub `staging/orders.py` (23 Dec 2026, fixed) | "Already in TWS" was decided by the order's name alone. Account, side, size and legs are compared now; a different order under that name stops the ticket and says so. |
| BUG-57 | Med | hub `stocks/data.py`, `stocks/ideas.py`, `stocks/options_pipeline.py`, `frontend/src/phone/Ideas.tsx` (23 Dec 2026, fixed) | Stock ideas built during the session showed the price of that moment as the day's close, on the PC and the phone. The header and the price now say "today, still open", "before the close" or "time unknown". |
| BUG-58 | Low | hub `review/signals.py`, `research/structures_bt/card_exact.py` (23 Dec 2026, fixed; `VERSION` 5) | A stock paper trade took profit after commission, the card replay before it, so the same trade could close on different days. Both decide on the mid before costs; one test runs both. Results stay after costs. Rows logged earlier keep their rule. |
| BUG-59 | Med | hub `api/stage.py`, `stocks/cash.py`, `tabs/index/send.tsx`, `tabs/index/stage.ts` (23 Dec 2026, fixed) | Check list: the tick stayed on after what it stood for had changed, the lots stayed after switching account, the size line was missing for FLY and A14, the caps ignored tickets sent today that are not in the book yet, and a long put in one order counted as cover for a short put in another. |
| BUG-60 | Med | hub `tabs/stocks/Structurer.tsx`, `Structure.tsx`, `tabs/market/Strip.tsx` (from the fixes for BUG-52 and 53, fixed 23 Dec 2026) | All structures, inside a stock: the account picker, the age of the chains and positions and "built for" were hidden with the panel above. They sit beside the tabs now. Reward to risk, friction and liquidity leave a narrow table, so the line under it gives them. Readiness: a click shows a structure's whole reason, which was cut to two lines. |
| BUG-61 | Med | hub `phone/service.py`, `frontend/src/phone/asof.ts` (23 Dec 2026, fixed) | Phone: a database error stopped the whole copy, a reading that was sent but not stored was called missing, a kept row without a reading could stand in as an empty book, and an old copy still said "fine" for days left and closes. |
| BUG-62 | Med | hub `staging/orders.py` (23 Dec 2026, fixed) | "Already in TWS" compared everything but the price: an order under the same name at another limit was taken for the ticket's own. The limit counts now; a different one stops the ticket. |
| BUG-63 | Low | hub `stocks/options_pipeline.py`, `stocks/data.py` (23 Dec 2026, fixed) | A stock bar with no known download time got the time of the current run, so an old one could read as the day's close. It says "time unknown" now. Only possible when the hub could not write down its download times. |
| BUG-64 | Med | hub `api/stage.py` (23 Dec 2026, fixed) | Size caps: adding lots to contracts already held was not counted until the book caught up. A ticket counts until it has filled and the book holds as many contracts as IBKR. |
| BUG-65 | Low | hub `tabs/index/stage.ts` (23 Dec 2026, fixed) | The tick survived when the size went much further over a cap, or much more cash was missing. It clears at each whole point of the account, or tenth of the cash needed; small drift still asks nothing. |
| BUG-66 | Low | hub `staging/runner.py`, `review/signals.py`, `phone/service.py` (23 Dec 2026, fixed) | A ticket cut off by a crash was dated at the restart, so yesterday's could block today's close until TWS connected. The diagonal's paper stop is a share of the debit, as on its card. A kept phone reading dated in the future is refused. |
| BUG-67 | Low | hub `api/stage.py` (23 Dec 2026, fixed) | Size caps: the book's contracts were matched by date and strike alone. A monthly that ONE and IBKR date differently stayed counted twice after it filled, and a weekly could stand in for a monthly. Class and settlement day are compared now. |
| BUG-68 | Low | hub `staging/orders.py`, `review/signals.py`, `stocks/data.py` (23 Dec 2026, fixed; `VERSION` 6) | "Already in TWS" also compares order type and how long the order stands. The diagonal's stop changed without a new version, so two rules could share one average. A run whose download times were all lost says "time unknown". |
| BUG-69 | High | hub `launcher/`, `staging/__main__.py` (24 Dec 2026, fixed) | Nothing could be staged for 6 hours: staging was closed overnight, almost certainly by a Claude app update (the deploy had started it from a Claude session), and nothing brought it back. The launcher starts things only when TWS opens, and the desktop button started the hub alone. Now the launcher looks at both every 30 s and restarts what stopped, the button starts both, Windows starts them (not as a child of the caller), Today shows "not running" in red, and staging keeps `data/staging.log`. |
| BUG-70 | High | hub `staging/orders.py`, `staging/runner.py`, `ticket_claims.py` (24 Dec 2026, fixed) | A size he changed in TWS was ignored: a ticket for 1 lot that filled at 2 still counted as 1 in the caps, the cash check and the close check. The order's own size counts now, or what filled if that is more, and the ticket says the size differs. |
| BUG-71 | Med | hub `risk/feed.py`, `risk/limits.py`, `session/check.py` (24 Dec 2026, fixed) | With the ONE report a day behind, legs already closed at IBKR read "no live volatility", and contracts opened since were left out of the limits without a word. The limits now say the ONE report is behind, and room worked out without something he holds is a warning, not a pass. |
| BUG-72 | Med | hub `stocks/pipeline` roll page (24 Dec 2026, fixed) | Find ideas doesn't fetch the strikes he is already short, so the old Roll page had no price for the leg to buy back and stayed blank. The Manage screen reads its own strikes for the one trade he opens (`stocks/roll_chain.py`). |
| BUG-73 | High | hub `session/check.py`, `today/Brief.tsx` (24 Dec 2026, fixed) | "Limits room" and Today's "Open risk" set every open A14's worst case, added up, against the 7.5% limit for one A14, so the figure looked far over a limit it has nothing to do with. Both now show the limit with the largest part used, beside its own figure. |
| BUG-74 | Med | hub `core/db.py` (24 Dec 2026, fixed) | Two threads writing to the one database connection at the same moment could end each other's transaction ("cannot commit - no transaction is active"), and that save failed. Commits and rollbacks now take turns (`tests/test_db_threads.py`). |
| BUG-75 | Med | hub `tradeplan/rules.py` (24 Dec 2026, fixed) | With a very wide market a trade that pays a credit at the mid costs money if filled at once. The plan then named that cost as the least credit to accept. It now says to wait at the mid or leave it, and what filling at once would cost. |
| BUG-76 | Med | hub `modeler/repairs.py` (24 Dec 2026, fixed) | Ideas for a held trade had none for a short put with more than about 100 days left: only expiries up to 100 days out were looked at, and the screen blamed the prices. The later expiry is now counted from the put he holds, its own strike there is always read, and buying a lower put is offered too. |
| BUG-77 | Med | hub `risk/feed.py`, `risk/metrics.py` (24 Dec 2026, fixed) | A trade with one leg read "no underlying price" when TWS sent no quote for that option, though the same stock's price was there from another trade. It takes that price now; another stock's price never stands in. The log names the options TWS sent nothing for. |
| BUG-78 | Low | hub `ui/pagelist.tsx` (24 Dec 2026, fixed) | Lists that page (Manage, Trade plans) always showed ten rows when they opened before their trades were read, so on a small window the last one was cut off. They count the rows that fit now. |
| BUG-79 | Low | hub `story/split.py` (24 Dec 2026, fixed) | Why it won or lost could split a result on daily prices nowhere near the strike (a stock split since the entry), so the parts were huge and meant nothing. It now says so and gives no split. |
| BUG-80 | Med | hub `story/marks.py` (24 Dec 2026, fixed) | "Since the last close" could start from an overnight price: index options quote all night, and a reading at 11 PM New York was kept as that day's close. Only prices from the open to 15 minutes after the close are kept now, and overnight ones kept before are ignored. |
| BUG-81 | Med | hub `story/split.py` (24 Dec 2026, fixed) | Why it won or lost gave a few closed trades huge opposite parts, such as time at eleven times the loss and volatility at thirteen times the gain. An option closed an hour before it expired "implied" 195% volatility, only because the hub knows that day's close and not the price of the minute. Such a price no longer sets a volatility. The split also goes session by session now, on the closes the price really passed through. |
| BUG-82 | Med | hub `risk/graph.py`, `api/risk_trades.py`, `api/manage.py` (24 Dec 2026, fixed) | A risk graph always showed ±10% (±8% to ±15% on some pages) however wide the trade, so a far wing or part of the tent was cut off, and "Max loss in range" could miss the real one. It now opens on every strike, the breakevens and 1.5 expected moves to the first expiry. Best and worst are taken over that view and say when it gets worse beyond it. The "Worst" column still means within ±10%. |
| BUG-83 | Low | hub `risk/plans.py` (24 Dec 2026, fixed) | The closing order to type in TWS rounded half strikes: 97.5 was printed as 98. |
| BUG-84 | High | frontend `phone/` (24 Dec 2026, fixed) | `Alerts.tsx` beside `alerts.ts`: the same import on Windows, so PR 153 did not build on the PC. Renamed, and a test refuses names that differ only by capitals. |
| BUG-85 | Medium | hub `stocks/exits.py` (`Peers.top`), `stocks/trade_stand.py` (24 Dec 2026, fixed) | Finding the scanned stocks most like each holding took 3.6 s on the PC about once a minute, and whichever of Manage, Trade plans or Exit orders came next waited for it. One array sum now, the same answer. |
| BUG-86 | Low | hub `story/extremes.py` (24 Dec 2026, fixed) | A price read overnight could stand as a trade's best or worst. It is still shown as the P&L now, and counts only in the session, past its first 15 minutes. |
| BUG-87 | Low | hub `core/tws.py`, `staging/runner.py` (24 Dec 2026, fixed) | After a move to the other computer's TWS the first connection always failed ("Peer closed connection during the handshake") and the next came half a minute later: ib_async took the end of the old socket for a refusal by the new TWS. The hub and staging now wait until the old socket is closed (`let_go`). |
| BUG-88 | High | hub `core/quotes.py`, `ticket_prices.py` (24 Dec 2026, fixed) | A late or frozen TWS quote read as live on the ticket. Each such leg is now named and needs his tick. With the market shut the last closing quotes are still fine. |
| BUG-89 | High | hub `risk/exits.py`, `risk/feed.py` (24 Dec 2026, fixed) | Exit orders matched contracts a day apart, so tomorrow's 0DTE order counted as cover for today's trade. Only names of one and the same monthly are treated as equal now. An order for more than he holds, or one order shared by two trades, no longer counts as a full exit twice. |
| BUG-90 | High | hub `tickets.py`, `ticket_checks.py` (24 Dec 2026, fixed) | Selling the long call out of a ZEBRA or a diagonal could leave a short call with nothing behind it and no word about it. Stopped in SMSF or when it is a leftover, a warning for a plain new one in MGN. |
| BUG-91 | Medium | hub `tickets.py`, `api/stage.py` (24 Dec 2026, fixed) | A roll that risks more than what it replaces did not count toward the caps. What it adds now does, also while it waits in TWS. |
| BUG-92 | High | hub `modeler/finder.py` (24 Dec 2026, fixed) | The Trade finder sized lots without the bid/ask and fees of getting in, so a trade could lose more than he typed. Its odds are now after costs, a loss near a price of zero is seen, and strikes read earlier in the day are skipped. |
| BUG-93 | High | hub `risk/model.py`, `modeler/figures.py`, `tradeplan/odds.py` (24 Dec 2026, fixed) | What the model misses on a price today was carried to expiry, so a fly's best and worst case at expiry were off by that much. It now runs out with each option's own expiry. A deliberate difference from the old app. |
| BUG-94 | Medium | hub `tradeplan/` (24 Dec 2026, fixed) | A trade with no possible profit got a target below zero, and one with no floor on its loss no word about it. Both are now said. The odds look at every session, name what they leave out (rolls, adjusting, VIX, earnings) and are priced at his limit, not the mid. |
| BUG-95 | Medium | hub `risk/stress.py` (24 Dec 2026, fixed) | Trades with a stand-in volatility or late prices were in the stress total without a name. They are named now, and an inverse fund counts as a hedge. |
| BUG-96 | Medium | hub `story/` (24 Dec 2026, fixed) | An index monthly was settled on the wrong price (it settles on the open, which the hub doesn't keep), and options changed by a split were read as plain ones. Both are refused with the reason. What the model can't explain has its own column. |
| BUG-97 | Medium | hub `phone/alerts.py` (24 Dec 2026, fixed) | A target or stop alert could fire, or clear, on a late price. It now waits for a live one. Prices with a time still to come are refused. |
| BUG-98 | Medium | hub `risk/limits.py`, `api/stage.py` (24 Dec 2026, fixed) | Keeping a limit for all accounts and one for a single account together could lose the single one, and a misspelled account was accepted. The page's own largest loss can no longer make a trade look smaller than its legs say. |
| BUG-99 | Low | hub `launcher/common.ps1` (24 Dec 2026, fixed) | A program that stops as soon as it starts was started every 30 seconds for ever. Waits of 1, 2, 4 and 8 minutes, then 15, with a line in `data/launcher.log`. |
| BUG-100 | Medium | hub `modeler/`, `api/modeler.py` (24 Dec 2026, fixed) | The Modeler could mark a strategy as fitting over an earnings date, call a stretched shape by a card's name, treat the SPX monthly and weekly of one day as the same contract, and offer a roll of more than four legs. |
| BUG-101 | High | hub `api/modeler.py` (24 Dec 2026, fixed) | Opening SPX or RUT in the Modeler failed: the stand-aside marks were only worked out for stocks. My own slip in BUG-100, found by the review of PR 157. |
| BUG-102 | High | hub `tickets.py` (24 Dec 2026, fixed) | A sold call could lean on a call bought by another order of the same ticket, or on one already being sold. Each order now needs its own cover, and what is on its way out covers nothing. A leg is a whole number, at most 50 for one lot. |
| BUG-103 | Medium | hub `core/quotes.py`, `ticket_prices.py`, `stocks/options_data.py` (24 Dec 2026, fixed) | A TWS quote that didn't say whether it was live passed as live. Find ideas now keeps what TWS says, and an unknown one needs his tick. His own alerts no longer count a frozen price. |
| BUG-104 | Medium | hub `api/stage.py`, `risk/badday.py` (24 Dec 2026, fixed) | For a trade whose loss has no cap the page's own figure stood in for it on the size lines. |
| BUG-105 | Medium | hub `modeler/finder.py` (24 Dec 2026, fixed) | A diagonal or calendar was sized on its modeled loss at the first expiry. At least what it costs counts now, and Most lost shows it with the cost of getting in. |
| BUG-106 | Medium | hub `phone/alerts.py`, `api/own_alerts.py` (24 Dec 2026, fixed) | An alert from the night went out in the morning though no live price confirmed it, and an own alert he had put away or changed was still sent. |
| BUG-107 | Low | hub `story/extremes.py` (24 Dec 2026, fixed) | A price of the evening could still be a best or worst by way of the replay's last day (rest of BUG-86). |
| BUG-110 | Medium | hub `market/vix_readiness.py`, `risk/plans.py`, `tradeplan/rules.py`, `strategies/not_used.yaml` (25 Dec 2026, fixed) | HV7 was described as a trade over two expiries, listed as an opportunity though the test found no edge, and given the calendars' entry rule and curve exit, which its own entry (VIX at 27 or more) breaks at once. It is a put BWB in one expiry. A fall of 2% with VIX at 27+ still counts in the odds, as a fact. |
| BUG-111 | Medium | hub `review/signals.py`, `tradeplan/rules.py`, `desk/playbooks.yaml`, `strategies/library.yaml` (25 Dec 2026, fixed) | The hub's fly + call diagonal carried the name, exit card and video text of the Flyagonal, which is a call BWB with a put diagonal for 4 to 14 days. It is his Allantis shape and now uses that card: +7%, −10%, 2 days left, day 45. Signal log rules version 7; older rows keep theirs. Trades he names Flyagonal himself keep the Flyagonal card. |
| BUG-112 | Medium | hub `src/phone/version.ts`, `phone-public/sw.js` (25 Dec 2026, fixed) | An installed phone app could stay on an old version: Android keeps it in memory for days, the browser may keep the page for ten minutes, and nothing said which version it was. The app now looks for a newer build each time it is opened and loads it, never while a sheet or a note is open. |
| BUG-113 | Medium | hub `api/stocks.py` bounce route (25 Dec 2026, fixed) | TWS's newest daily bar was put behind the saved bars even when the days between were missing (a hub that had been off), so RSI(2) could be wrong. All bars since the newest saved one are read now, up to 15 days. Also: the picked chip on Bounce looked like the others |
| BUG-114 | Medium | hub `modeler/figures.py` unquoted, `src/tabs/model/index.tsx` (25 Dec 2026, fixed) | In the Modeler, a strike dragged onto one without a bid and ask took the graph away, and the flags with it, so it could not be dragged back. The leg now goes back to its last priced strike, the page says which contract had no price, and the next drag or arrow key passes over it. Found in the live test. |
| BUG-115 | High | hub `core/tws.py` answer and renew, `api/positions.py`, `api/risk.py`, `api/pnl.py` and the TWS reads they use (25 Dec 2026, fixed) | After the PC slept, positions, prices and P&L stopped refreshing until the hub was restarted: an answer from TWS had got lost, the hub waited for it without a limit, and every later read joined the same wait. Each request and each whole read now has a time limit, a read that runs out says so on the page, and two positions reads in a row without an answer make the hub connect to TWS again. Found in the live test. |
| BUG-116 | Medium | hub `stocks/held_closes.py`, `api/pnl.py` (25 Dec 2026, fixed) | Rules judged on the daily close (such as the ZEBRA's "close at or below the long strike") read "not checked" the day after an evening without a Refresh: the bars of held stocks came only with Refresh or Find ideas. The hub now fetches the finished closes of held stocks from Yahoo by itself, from 15 minutes after the bell, and tries again every half hour while one is missing. After a hub start, P&L is read as soon as TWS connects instead of up to five minutes later. Found in the live test. |
| BUG-117 | Medium | hub `pnl/today.py`, `market/surface.py` (25 Dec 2026, fixed) | On a half day the closing P&L and the volatility record waited for the usual 16:15 and 15:40, three hours after the bell, so they were lost when the PC was switched off at the close. Both now go by the day's real close (13:15 and 12:40 on a half day). Found in the live test. |
| BUG-120 | Medium | hub `api/stocks.py` bounce route (25 Dec 2026, fixed) | Yahoo's saved bars skipped 22 Dec. The dips gave no answer until Refresh data was pressed, and the strict bounce worked RSI(2) out over the gap without a word. A day missing inside the 210 sessions the averages look back over is now filled from TWS; when it can't be, neither rule answers and the page says why |
| BUG-123 | High | hub `stocks/dips.py`, `api/stocks.py`, `phone/alerts.py`, dips pages (review of 25 Dec 2026, fixed) | The index dips trusted a closing price from the bell on, and one nobody could date; it now needs 15 minutes to settle, and an undated one counts as early. TWS's newer bars were raw prices behind dividend-adjusted ones, so an ex-dividend day looked like a fall: they are read adjusted (`ADJUSTED_LAST`), and the saved ones are put on that scale. An alert not sent yet kept an old share count, or stood beside its opposite. An open page kept saying Buy after the open. All dips together are shown as a share of the account, amber over 100%. The rule was picked from about 35, so its tag is "heuristic" |

### Security notes (not bugs in logic, but need action)

- `TWS Matcher/config.json` holds a real Gmail app password in plain text, and it now sits in the shared project folder. Recommend rotating it and moving secrets to environment variables or Windows Credential Manager in the merged app.
- `options-desk/data/flex_key.json` (IBKR Flex token) and `data/snapshot_key.json` (snapshot key) are also in the project folder in plain text.
- `TWS-Matcher-Share` and `options-desk` GitHub repos are public. The merged-app repo should be private.
- Grok checked `.gitignore`: OD `config.local.json`, `data/flex_key.json`, `data/snapshot_key.json`, `data/desk.db` and TM `config.json`, `canonical_positions.json`, `nav_history.json`, `flex_export/` are not tracked. OD `config.json` is tracked in the public repo; Claude checked the project copy: `account_map` and `account_labels` are empty and the only account ID is the placeholder `U1234567`. OK.

---

## 7. Things the merged app must preserve (non-negotiables found in the code)

- IBKR is the single source of truth; ONE is compared to it (TM brief). OptionStrat dropped 2 Dec 2026.
- Read-only by default. Order staging (J1) only with `transmit=False`, an explicit confirmation, and a separate client ID.
- All decision dates in US Eastern time (several past bugs were Melbourne-date bugs).
- Missing data is shown as missing, never as zero or PASS (TM audit, PV v2.5.1).
- Private data (account IDs, NAV, fills) never goes to the public cloud copy or HTML snapshot.
- Labels on what is validated vs heuristic (FLY big-move signals validated; structure rules heuristic; PV grades experimental).

---

---

## 8. Review log: Grok's gap check, checked by Claude (2 Dec 2026)

Grok's original section is kept unchanged in `archive/FEATURES_grok_2026-12-02.md`. 26 items: **25 accepted (one with a severity change to BUG-5), 1 accepted with a correction (Git row), 0 rejected.** All are now merged into sections 1–6 above.

| Grok item | Verdict | Reason (checked in code) |
|---|---|---|
| A15 TM routes | Accept → A15 | `dashboard.py:2640` `do_GET` handles `/check`, `/risk/check`, `/send_email`, `/api/state`, `/api/risk`. |
| A16 TM settings | Accept → A16 | Keys present in `config.json`. |
| A17 TM CLI entry points | Accept → A17 | 12 `__main__` blocks found; `verify_daily_pnl.py` exists. |
| G13 PV scan inputs | Accept → G13 | `app.py:170-200` has the radio, uploader, paste box, force re-download. |
| G14 PV CLI flags | Accept → G14 | Flags in `run_scan_cli.py`. |
| G15 PV switches | Accept → G15 | Keys in `settings.yaml`; shorts-promotion gate is real. |
| G16 PV controls | Accept → G16 | Minor controls, given an ID for tick-off. |
| F14 FLY tabs/controls | Accept → F14 | `app.py:1749` tabs Scan/Risk/Stage/Details. |
| F15 FLY flags | Accept → F15 | `settings.yaml:105,137,211,217`; A13 note corrected (same-side can block). |
| I5 journal due + badges | Accept → I5 | `app.py:263` `journal.due()`; badges exist on most nav buttons, not only four, so the list was widened. |
| N9 OD settings | Accept → N9 | Keys in `config.json`. |
| C3 cross-ref wrong | Accept | My error: should be E2/E5. Fixed. |
| Bug/feature ID clash | Accept | Bugs renamed **BUG-1…BUG-16** everywhere. "A14" ambiguity noted in the header instead of renumbering, to avoid churn. |
| A14 = N3 | Accept | Cross-referenced; overlap list item 8. |
| A12 = G7 held tab | Accept | G7 split; G7c points to A12. |
| G7/G10/I1/D4 too coarse | Accept | Split into G7a–d, G10a–d; sub-IDs added for I1a–j and D4a–f. |
| Git row | Accept, corrected | Private `bravo81-hash/TWS-Matcher` exists (this session can't open it, which fits a private repo). OD uncommitted changes recorded. Section 1 updated. |
| BUG-1 agree | Accept | Fix hint added. |
| BUG-3 agree | Accept | No change. |
| BUG-4 agree | Accept | No change. |
| BUG-5 → Low | Accept | Impact is wording and cache timing. Severity lowered. |
| BUG-14 Sydney-date import | Accept, severity Med | `accounts.py:389` uses `LOCAL_TZ = Australia/Sydney`; `app.py:507` passes `?date=` or nothing (Sydney today). Split happens Apr–early Oct only. |
| BUG-15 commission None | Accept | `accounts.py:396` `comm = r["commission"] or 0.0`, `:403` writes blank. |
| BUG-16 GET actions | Accept | All actions are in `do_GET`; no token. |
| Live vs project copies | Accept | Recorded in section 1. |
| Security / .gitignore | Accept | Recorded in section 6; Claude checked the tracked OD `config.json` holds only a placeholder account. |
