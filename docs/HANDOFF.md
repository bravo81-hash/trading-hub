# HANDOFF.md: who owns what right now

Read this first, every session. Keep it short: update your own rows, don't rewrite others'.
Builders: **Claude** and **Grok** split the build chunks and review each other's PRs; **Bhavik** decides trading behaviour (see "Phase 3 build plan"). Feature IDs refer to `FEATURES.md`; bugs are `BUG-n`.

## Where the shared files live (one copy only)
Canonical: `docs/` in the private repo `bravo81-hash/trading-hub` (design references in `docs/design/`). The project folder `merge-docs/` is a frozen snapshot from before PR #1.
Grok reads the repo directly; Bhavik no longer needs to pass files across after the merge.
Older versions: `docs/archive/` (reference only, don't edit).

## Current phase
Phase 1 (inventory) **done** 2 Dec. Phase 2 structure and navigation **approved** 2 Dec (`PROPOSALS.md`). Desk design reference chosen (`mocks/MOCK_DESK_FINAL.html`). Repo `trading-hub` set up (PR #1, merged 2 Dec). **Phase 3 (build) started 2 Dec**: plan below.

## Phase 3 build plan (agreed 2 Dec 2026)

Bhavik's rule: Claude and Grok split the chunks (Grok about 60% by effort, because Bhavik has more Grok usage), each reviews the other's PRs, and both stop style drift. Ask Bhavik only for: trading-behaviour decisions, credentials or access, and disagreements tagged `needs-bhavik`.

### Code layout (so chunks don't collide)
```
backend/trading_hub/
  core/        clock, calendar, pricing, volmath, db, tws (read-only conn), freshness   shared, see "Shared code"
  sources/     yahoo, cboe, calendars (FF/TV), flex, one_csv, ishares, ...             one module per data source (K-IDs)
  positions/ risk/ pnl/ market/ index/ stocks/ review/ desk/ system/                    one package per tab (domain logic, no HTTP)
  api/         <tab>.py  one FastAPI router per tab, mounted in app.py
  staging/     the ONLY order-capable code (own process, client ID 77)
frontend/src/
  ui/          shared kit: Tile, Table, Drawer, Pills, Chip, Badge, Chart (ECharts theme), fmt.ts, api.ts
  tabs/<tab>/  one folder per tab
```
- **Shared code** (`core/`, `sources/`, `frontend/src/ui/`, `theme.css`, `app.py`, `settings.example.yaml`): change only in a small, separate commit with a one-line reason in the PR; the reviewer checks it doesn't break the other builder's open chunk. If you need a new shared helper, add it, don't copy it into your tab.
- Old-app ports keep a `# from: <app> <file>:<line>` comment at the top of each ported function, so reviewers can diff behaviour.
- Every chunk adds tests. Port the old app's tests for that code when they exist; numbers must match the old app on the same input (golden values), unless the change is a listed BUG-n fix.

### Chunks

Effort: S ≈ half a day, M ≈ 1 day, L ≈ 2 days, XL ≈ 3+ days (for one builder). Split (14 chunks): Claude 7 chunks (about 9.5 days, ~37%), Grok 7 chunks (about 16 days, ~63%).

| # | Chunk | Owner | Reviewer | Feature IDs | Bugs | Effort | Needs |
|---|---|---|---|---|---|---|---|
| P1 | **Shared maths**: complete `core/clock.py` (holidays, 13:00 early closes; keep its API, turn the xfail green) with PV's calendar as base; one pricing module (BS, Black-76, IV) with FLY `pricing.py` + VIX skew as base; vol helpers; tests reconciled against all 4 apps | Grok | Claude | N5, N6, E6 | BUG-6 | M | nothing (start now) |
| P2 | **Backend foundation**: SQLite (WAL) + migrations, read-only TWS service (client 50, `readonly=True`, reconnect, one connection for all reads), freshness registry, POST token, single-instance guard | Claude | Grok | K1 (conn), N4, N1 (loader) | BUG-9, BUG-10, BUG-16 | M | nothing (start now) |
| P3 | **UI kit + shell**: `ui/` components from `MOCK_DESK_FINAL.html`, ECharts theme, top bar and status bar (chips, clocks, last-hour countdown, account picker defaulting to MGN), opens on Index in the last hour, drawer, Ctrl+K, `g`+letter keys, theme toggle | Claude | Grok | D8, F11 (picker), I5 (badge slot), M3 (ⓘ), N7 | | M | P2 |
| C1 | **Positions & reconciliation**: canonical IBKR snapshot, fills + corrections, ONE reader, recon + banners, adjustment mode, ONE import file with completeness check, naming checker, FA positions/structures, staleness guard, cost-basis panel | Claude | Grok | A1–A6, A9–A12, A16, C11, K2 (reader) | BUG-1, BUG-3, BUG-11, BUG-14, BUG-15 | XL | P2, P3 |
| C2 | **Risk book + P&L**: Greeks per ticker/expiry, assignment, IV rank, accounts/margin, today's P&L (OD method headline, IBKR check column), NAV history + Flex, weekly/monthly grid, equity curve | Claude | Grok | B1–B5, B7, B8 (backend/CLI, no UI), B9, C1–C4, K9 (reader) | BUG-7, BUG-8 | L | C1 |
| C3 | **Risk trades & what-ifs**: per-trade risk graph, book vs % move, gap what-if, trade plans, capital use, limits check + editable limits | Grok | Claude | C5–C10 | BUG-6 (if not in P1) | L | P1, C1 |
| C4 | **Market**: regime banner, validated big-move signals, VIX conditions/readiness, Market sub-tabs D4a–f, economic calendar, seasonality, term structure, surface recorder, skew, expected moves; sources K4–K6, K8 | Grok | Claude | D1–D4, D6, D7, E1–E4, K4–K6, K8 | BUG-4, BUG-5 | XL | P1, P2, P3 |
| C5 | **Index scanners**: F1 (A14 put BWB), F2 (F49), F3 (130-day), F4 put BWB, F5 fly + diagonal, F6/F7 calendars, H4 gates, F8/F9 pick + verdict + alternatives, H6 plain-English reason, A13 conflict check vs held positions, F15 flags, SMSF rules module `core/smsf.py` (merges PV + FLY rules, used by C6 too) | Grok | Claude | F1–F9, F11 (rules), F14, F15, H4, H6, A13 | BUG-2 | XL | P1, C1 (A13), C4 (inputs) |
| C6 | **Stocks**: PV scan, universes, evidence, replay, Options Structurer + structures, quick check, hedge, held tab, diagonal finder, earnings/ex-div, roll monitor, stock IV sweep, scan inputs and controls; sources K7, K10 | Grok | Claude | E5, G1–G9, G13, G16, K7, K10 | | XL | P1, P2, P3 (C1 for G7c) |
| C7 | **Review**: trade journal (I1a–j), evidence (I2, incl. one-time OptionStrat import), backtest, PV track records, scoreboard, journal export, Learn/Quiz | Grok | Claude | B6, G10a–d, I1, I2, I3, L5, M2 | BUG-7 (journal.py) | L | P2, P3 |
| C8 | **Desk (landing)**: KPI tiles, do-today table, regime strip, event ribbon, pick tile, alerts, entry alerts, rules link, TWS order/alert text, tab badges | Claude | Grok | H1–H3, H5, D5, F10, I5, J2 | | M | C1, C2, C4, C5 |
| C9 | **System (⚙)**: settings UI, scheduler + Check now, routes, CLI, launcher, self-updater, demo mode, TWS diagnostics, sharing (email, public site, encrypted offline file), guide | Grok | Claude | A14 (TM daemon), A15, A17, F12, F13, G11, G14, G15, K2/K9 (settings UI only), K3 (one-time), K11, L1–L4, M1, N2, N3, N8, N9 | BUG-12 (sweep), BUG-13 | L | most others |
| C10 | **Stage**: Cboe BAG combo staging in its own process, client 77, `transmit=False`, typed-symbol confirm, off switch | Claude | Grok | J1 | | M | P3, C5 |
| X | **Cutover check**: side-by-side Positions and Risk vs the old apps for a full week; then switch old apps off | Claude | Grok | | | S | C1, C2 |

Not ported: A7, A8 (OptionStrat). Archived in repo, no UI: G12, I4. Naming clash: "A14" the strategy is F1; feature ID A14 is TM's daemon.

**Who owns which `core/` file while P1 and P2 run together:** P1 owns `clock.py` (extends it), `calendar.py`, `pricing.py`, `volmath.py`; P2 owns `db.py`, `tws.py`, `freshness.py`, `security.py`, `single_instance.py`. `core/__init__.py`: additive changes only.

### Split change (2 Dec 2026, 19:51 UTC)
Grok is nearly out of weekly usage, so Bhavik moved everything left to **Claude**: finishing C3, C4, C6 and C7 from Grok's open PRs, then C5, C8, C10, C9 and X. Grok does only the smallest parts if any. **Merging:** Claude merges its own PRs once CI is green on the head and every Codex finding is fixed (Bhavik's choice); Grok may spot-check afterwards.

**C5 ships as one PR** (built in two passes). Pass 1: F1, F2, F3, F4, F7, F8, H4, A13, F11 rules (`core/smsf.py`), F15 flags, the Index tab. Pass 2, the FLY engine in `index/fly/`: F5 fly + call diagonal (live chain or labelled model prices), F6 put/call calendars, put BWB, F9 verdict + "Scan all" + alternatives #2..N, H6 reasons, SMSF hedge variants, the IV-shock slider of F14. The rest of F14 goes elsewhere: market-data type and client ID are the hub's one read-only connection (P2), combo mode, lots and limit prices are Stage (C10), the TWS log is System (C9). BUG-2 (FLY's Streamlit UI tests) does not carry over: the hub has no Streamlit UI, and the big-move banner is a red banner by design.

**C8 Desk.** `desk/heads.py` is OD's D5 heads-up (event score from releases and S&P earnings, ES/NQ/RTY since the cash close, VX settlements, leader spillover, the 11 stress signals), every source cached in `market_meta` with its own clock and error. It also feeds the Risk gap view's "Futures now" row (`risk/feed.live_futures`, at most 30 minutes old). `desk/rulebook.py` is H2 (OD's rule book, numbers read from the code) plus H5 (PV's rules, setups and ITM diagonal plan); limits are still changed in Risk → Limits. `desk/tws_text.py` is J2, plain text from each plan's `close_at` and `at`. `/api/desk/badges` feeds the tab badges (I5). The Desk screen composes the other tabs' routes on the client, as OD's Now/Actions did; F10 entry alerts come from the FLY "Scan all" verdicts.

**C9 System.** `system/update.py` is N3/A14 "Update all" (OD updater): positions, risk and P&L (skipped, and saying so, while TWS is down), then market data, heads-up and Flex, one at a time, each step done / partial / failed / skipped with the reason; the timer runs it every `scheduler.open_min` (15) / `closed_min` (60). `system/settings_ui.py` writes an allow-list of behaviour switches (N9, G15) to `settings.ui.yaml` (git-ignored, read after settings.local.yaml); account IDs and secrets are never shown or written there. `system/diag.py` is F13 (port, session, one SPX quote, IB codes in plain words). Sharing: `report.py` L1 e-mail (aliases only, refused if an ID or address would leak; SMTP password in the OS keyring), `share.py` L4/L2 encrypted offline HTML (AES-GCM, PBKDF2, passphrase used once) and L3 public market-only page with the leak gate (publishing it stays manual). `updater.py` N8 is fast-forward only. `python -m trading_hub` is the CLI (A17, G11/G14 `scan`). `launcher/` is N2 (starts the hub when TWS, IB Gateway or TradingView starts). The hub also serves `frontend/dist` when built. BUG-12 sweep: the silent `except: pass` blocks in ported code now log or catch only the expected error. BUG-13 doesn't carry over: `site/build/` is written only by the public-page builder.

**8 Dec refresh + Stocks layout (Grok's spec on PR 75).** `system/update.py` has scopes: `quick` (positions, risk, P&L, market, heads-up, Flex if due, Index chain, the four FLY chains), `all` (adds expected moves, macro bars and Find ideas), one per tab (`TAB_STEPS`) and `steps=a,b`; the automatic timer keeps the old set. TWS steps run one at a time, web steps alongside. The status bar has Refresh all (Quick / Everything); each tab's Refresh sits at the right end of the context strip; freshness chips refresh their own source (`shell/Refresh.tsx`). Flex "still building" (IBKR LATER codes) is `fresh.pending` (amber), not failed. TWS badge: green LIVE, teal PAPER, red TWS offline. Stocks tabs are Ideas · Held & rolls · Macro · Map · Evidence; a ticker opens in a wide drawer (`TickerDrawer.tsx`), and `#stocks/ticker?t=X&s=key` deep-links it from the strategy map.

**C10 Stage (J1).** Index sends a ticket (combos by class, expiry, strike, right; a signed limit per combo, + debit / − credit; lots; one account alias) to `stage_tickets`. On the Stage tab you tick the box and type the symbol to confirm. A separate process places confirmed tickets as Cboe BAG orders with `transmit=False` on client 77 and writes back `staged` or `failed`; you transmit in TWS. The hub never imports `staging/`. Run it with `python -m trading_hub.staging` next to the hub; it refuses to start while `staging.enabled` is false (the default until cutover), holds its own lock so only one copy runs, and sends a heartbeat the Stage tab shows. SMSF rules (`core/smsf.py`) are checked when the ticket is made and again at confirm. Each order carries the IBKR account ID for the ticket's alias (from `settings.local.yaml`; no ID, no order). The process claims a ticket (`staging`) before placing it, and on restart marks any ticket left in `staging` failed ("check TWS"), so a crash never places it twice. Since 16 Dec 2026 Stocks sends tickets too (`source: stocks`; Ideas > Stage sub-tab and the structure card's Stage tab): single-stock/ETF options routed SMART (cash indexes refused), stock legs qualified on their own expiry only, and a one-leg ticket is staged as a plain option order (BUY for a debit, SELL for a credit), never a one-leg BAG. Since 22 Dec 2026 (Meta Muse review): tickets expire (60 min unconfirmed, 10 min confirmed), confirm needs a live IBKR positions read and a connected staging process and re-runs the clash check, a close is checked against what the account holds, modelled prices are refused on every route, client conIds are ignored, "staged" is written only after TWS acknowledges the order (silence reads "unconfirmed: look in TWS", never failed, so it is not sent twice), and a part-failed ticket can send only its unplaced combos again. Held monthly SPX/RUT options are dated Thursday by TWS and Friday by the hub: compare them with `index/conflicts.settle_expiry`.

**Phone companion (N10, 19 Dec 2026).** `phone/` builds a phone-shaped copy from the hub's own GET routes (fields picked by name, so the POST token never leaves), scrubs it, refuses to send it if an account ID or e-mail survives, encrypts it (AES-256-GCM, random key in the OS keyring) and pushes it every `phone.every_min` to the `snapshot` branch of a PRIVATE repo (parent-less commit + forced ref, so no history piles up; a public repo is refused). The phone app (`frontend/src/phone/`, `npm run build:phone`, published by `.github/workflows/phone-pages.yml` to `<owner>.github.io/trading-hub/phone/`) holds the repo, a fine-grained token (that repo only, Contents read/write) and the key from a one-time QR code (System → Phone; secrets in the URL fragment). It reads the copy with the GitHub API, and writes encrypted notes (note / flag / watch only) to `inbox/`; the hub imports and deletes them each cycle into `phone_inbox`, shown in System → Phone and as a status-bar chip. Nothing on the phone can reach an order path. Layout: under 600 px bottom tabs (Fold cover screen), 600 px and up side rail + two columns (inner screen); lists page by swipe, no scrolling. 22 Dec: phone adds Market → Breadth (+ cross-asset), Plan → Rules (playbooks vs hub rule), Review → Evidence, and a Desk tab: the build copies `static/desk.html` in with `desk-shim.js`, which answers the page's `/api/...` calls from the copy's `desk` section (live positions, VIX gates, volatility, IV + 120 daily bars for the desk tickers and held stocks, refreshed hourly); Twelve Data calls stay live.

**Bounce (G18, 19 Dec 2026).** `stocks/bounce.py` is the triple oversold bounce on SPY/QQQ/IWM (pure functions, also imported by `research/bounce_bt`). `/api/stocks/bounce` reads the macro bar cache (SPY/QQQ/IWM are macro drivers, so Macro's Refresh data tops them up), appends today's forming bar from TWS when connected, and prices the spread with the ETF's sweep IV (≤5 sessions old) or 0.9 × VIX/RVX (labelled model; QQQ has no vol index in the hub). Stocks → Bounce, a line on Session → Enter, three rule-book cards, playbook `bounce`. Size: `stocks.bounce.risk_pct` (3), split across ETFs firing together.

**Index dips (G30, 25 Dec 2026).** `stocks/dips.py` is the plain dip in shares: pure functions on `bounce.indicators`, also run by `research/dip_bt`. `/api/stocks/bounce` returns it under `dips`, apart from `action` (the paper log and the strict card read that one). Only bars of closed sessions decide (`finished`); a hole or an old bar gives no answer; the forming bar is a hint (`if_closed_now`). The order is for the next open (`due`), after which it is history (`passed`). Sizes: `stocks.bounce.dip_*`. The phone alert (`alerts.dip_round`) reads the route once after each close, retries every 15 minutes while bars are old, and never sends after that open. The phone copy carries `stocks/bounce?live=false` (`payload._dips`); that call reads no TWS, so `_dip_bars` lends it the bars TWS sent last. A bar read before its own close (`read_at`) never decides. A day Yahoo left out is filled from TWS (`fill`), and with a hole left (`hole`) neither the dips nor the strict card answers. The phone judges by `due` whether the open has passed (`dipwords.dipAt`).

**X cutover check.** `trading_hub/cutover.py`: `python -m trading_hub cutover` (run it a few times a day, for example from Task Scheduler, with TWS Matcher on 8787 and the hub both running) compares every reconciliation line (status, IBKR and ONE quantities) and the Greeks per underlying (within 2% or $5) per account alias, and appends one line to `data/cutover.jsonl`. `cutover --report` says ready once every run matched on 5 trading days in a row. A run where either app is unreachable is "not compared", never a pass. Then switch the old apps off (and their launchers), and turn `staging.enabled` on.

### Order
1. Now, in parallel: **P1 (Grok)** and **P2 (Claude)**.
2. Then: **P3 (Claude)**; Grok starts **C4 Market** backend (sources and maths need no UI kit) and does its screens once P3 is merged.
3. Then in parallel: **C1 → C2 (Claude)** and **C4 → C6 (Grok)**.
4. Then: **C3, C5, C7 (Grok)**; **C8, C10 (Claude)** once C5 is merged.
5. Last: **C9 (Grok)**, then the cutover week **X**.
If a chunk is blocked on the other builder, take the next unblocked chunk of your own and say so in "Now".

### Review pairing and merging
- The owner opens a **draft PR** early, marks it ready when CI is green, and writes in the PR: feature IDs ticked, BUG-n fixed, what was tested against the old app, and screenshots of any new screen at 1440 px.
- The other builder reviews within its next session: correctness first, then the style checklist below. Both bots post as `bravo81-hash`, so GitHub won't accept a formal Approve: post a review **comment** that starts with `Verdict: Approved` or `Verdict: Changes needed`. That line counts as the approval.
- Owner fixes, reviewer approves. **The reviewer merges** (squash) once it has approved and CI is green (Bhavik, 2 Dec). Never merge your own PR, and never merge a PR tagged `needs-bhavik`.
- Each builder updates only its own rows in "Now" and "Needs review".
- Disagreement you can't settle in two rounds on the PR: write both options in the PR, tag it `needs-bhavik`, and move on.

### Style checklist (reviewers apply to every PR with UI)
Reference: `docs/design/MOCK_DESK_FINAL.html` and `final_1440.png`.
1. **Colours only from tokens** in `theme.css` (`--bg --panel --panel2 --line --text --muted --dim --green --red --amber --blue --violet --teal`). No new hex values in components. Green = gain/OK, red = loss/breach, amber = warning/stale/staging only, blue = links/selection.
2. **Shared components only**: tiles, tables, drawers, pills, chips, badges and charts come from `frontend/src/ui/`. No one-off copies. A missing variant is added to `ui/` in its own commit.
3. **Type**: 13 px base Inter/Segoe UI; numbers use the `.num` class (tabular figures); monospace only for order/alert text and IDs.
4. **Numbers** via `ui/fmt.ts`: money `$12,345` (no cents above $1,000), signed P&L `+$1,234`/`−$1,234` coloured, percent one decimal, Greeks to sensible precision, dates `Wed 3 Dec`, times `HH:MM ET` with Melbourne beside when the time is a decision time.
5. **Missing is missing**: show `—` with a tooltip saying why (source, last update). Never `0`, never PASS, never an empty green.
6. **Freshness**: every data panel shows its source and age via the freshness chip; amber when stale, red when failed.
7. **Labels**: validated signals carry a "validated" tag; heuristics say "heuristic"; model-priced vs live gets a "model / live" badge.
8. **Layout**: 46 px top bar, 34 px status bar, 16 px page padding, panels with 10 px radius (inner cards 8 px) and 1 px `--line` border; sub-tabs as pills (remembered and deep-linkable via the URL hash); details open in the right-hand drawer, not new pages.
9. **Charts**: ECharts through `ui/Chart` with the shared theme (dark, token colours, same tooltip and axis style). No Plotly, no other chart library.
10. **Words**: plain English, sentence case, no jargon without an ⓘ popover. Tab and sub-tab names as in `PROPOSALS.md`.
11. **Safety**: no order code outside `staging/`; no `date.today()` / naive `datetime.now()` for trading dates; no account IDs or secrets; state-changing routes are POST with the token.
12. **Check at 1280 and 1440 px**: no horizontal scroll, nothing clipped.

## Now

Updated 6 Dec 2026. The Phase 3 chunks (P1–P3, C1–C10, X) are all merged; see "Done" and the PR list on GitHub for detail.

| Item | Owner | Status | Next step |
|---|---|---|---|
| Phase 3 build (P1–P3, C1–C10, cutover check X) | Claude (Grok: P1, parts of C3/C4/C6/C7) | Done 2–3 Dec | X: run `python -m trading_hub cutover` until 5 clean trading days, then switch the old apps off |
| Follow-ups since (Index/Stocks redesign, exit rules, Session tab, TradingView inbox, macro ETFs, launcher, live-data fixes) | Claude | Merged 3–6 Dec (#16–#60) | — |
| Research PRs | Claude | Open: #44 (Index backtests), #54 (capital efficiency), #61 (Live Market Console + HV7) | Bhavik reads and merges or closes |
| Grok's 6 Dec audit | Claude | Bugs fixed in PR #62 (merged). Layout (Bhavik chose the mock `design/MOCK_LAYOUT_6DEC.html`): Desk is Session step 0 Brief, Risk has 6 sub-tabs, one context strip in the shell | Grok reviews `staging/`, `risk/`, `core/` PRs when he has usage |
| Merging | Bhavik | Since 5 Dec merges from sessions are blocked: Bhavik presses Merge once CI is green | — |

### Pick-up list (12 Dec 2026, for whoever has usage: Claude, Grok or Gemini)

Everything up to PR #98 (Jade Lizard on Stocks) is merged and deployed on the trading PC. Deploys happen only when Bhavik
says "deploy". Merges from bot sessions are blocked: open the PR, get CI green, and Bhavik presses Merge.

| Item | State | What to do |
|---|---|---|
| Stand-in VVIX/RVX closes (`market/service.py` `VIX_MIRROR`) | In the PR after #98 | Merge, deploy, then check after a US close that readiness isn't "data missing" |
| SPX 111 | Checked against recorded quotes: not recommended (`docs/research/new-strategies.md`, top) | Nothing to build. Look again only with more recorded days in 2027 |
| Monday US session | Watch | All tabs show one snapshot id and verdict while chains refresh. Check `data/hub.log` "chain quotes" timings. Held warnings fill in on Exit plans and Rolls & hedges |
| `data/stocks/last_ideas.pkl` is about 500 MB | Restores fine (checked hub.log 12 Dec) | Optional: save less (drop bar frames the Ideas tab doesn't read) |
| Cutover check X | Open | `python -m trading_hub cutover` until 5 clean trading days, then the old apps go off (Bhavik's call) |
| Open threads waiting on Bhavik | — | "Make Desk and Index screens actionable" and "Find winners that turned into losers" are ready for review. "Review Live Market Console for hub ideas" needs his answer |

## Needs review

| Change | Author | Reviewer | Where | Result |
|---|---|---|---|---|
| FEATURES.md v1 | Claude | Grok | `merge-docs/FEATURES.md` | Done: 26 additions |
| Grok additions | Grok | Claude | FEATURES.md section 8 | Done: 26 accepted (1 corrected), 0 rejected |

## Decisions log (Bhavik's choices)

| Date | Decision |
|---|---|
| 2 Dec 2026 | 4-phase plan agreed (inventory, design, build in chunks, ongoing). One builds, the other reviews. |
| 2 Dec 2026 | Blind proposals in `PROPOSALS.md` for major decisions; merge pass lists A vs B; Bhavik picks conflicts. |
| 2 Dec 2026 | No merged-app repo exists yet; one will be created. |
| 2 Dec 2026 | `~/trading-desk` stays out of scope for now. |
| 2 Dec 2026 | Phase 2 structure approved (`PROPOSALS.md`): FastAPI + React/TS + ECharts; tabs Desk · Positions · Risk & P&L · Market · Index · Stocks · Review, Stage as separate-process tab; one read TWS client ID + 77 staging; L2+L4 merged into one encrypted offline file. |
| 2 Dec 2026 | Desk design: Claude's layout plus Grok's leg deltas, rule IDs, pick metrics (strikes/credit/max risk/POP), ET+Melbourne event times, read-only suggested TWS order/alert text. `MOCK_DESK_FINAL.html` is the style reference. |
| 2 Dec 2026 | OptionStrat dropped (no longer used): A7, A8, OptionStrat parts of A6/A10/A17, live K3. Past OptionStrat trades imported once for I2. |
| 2 Dec 2026 | Phase 3: Claude and Grok split build chunks (Grok ~60% by effort), each reviews the other's PRs and guards style; Bhavik only for trading-behaviour decisions, credentials/access. |
| 2 Dec 2026 | The reviewing bot merges a PR it approved once CI is green; Bhavik isn't asked to merge. |
| 11 Dec 2026 | One decision snapshot (`backend/trading_hub/snapshot.py`): every tab reads one VIX/VIX3M reading, one size per structure family, one card per strategy and one day's verdict. Rule cards' own pick is gone; its checks are labelled detail under the shared verdict. `tests/test_one_verdict.py` fails if two routes disagree. |
| 2 Dec 2026 | Last hour (14:30–16:00 ET) opens on Index; default account MGN; today's P&L headline = OD method, IBKR figure as check; Stocks stays top-level; old apps run in parallel until Positions and Risk match for a full week. |
| 22 Dec 2026 | Signal and fill log (I6): `review/signals.py` writes, `review/signals_loop.py` feeds it once a minute from data the hub already has, plus one read-only TWS quote pass in the last 15 minutes. Rows are never updated, deleted or backfilled. Changing a logging or exit rule means raising `signals.VERSION`. |
| 22 Dec 2026 | App review: Greeks shown as numbers always come from IBKR (`/api/risk`); curves, pace and T+ lines are the hub's model and are labelled so. Tables that can outgrow the window use `FitTable`, charts `FitChart` (`frontend/src/ui/fit.tsx`); a one-screen view gets the class `fit`. No hard-coded `calc(100vh - …)` heights. The IBKR Flex token can be pasted in Risk & P&L → Weekly (kept in the OS keyring; since 23 Dec under Book → P&L → Weekly & monthly). |
| 22 Dec 2026 | No separate workspaces: `/markets`, `/index` and `/stocks` are gone as pages (N11) and only redirect. A new screen goes into a tab and reads the shared snapshot. Stage warns on a Stand aside trade but never refuses it for that (`snapshot.entry_warning`); closing trades get no warning. |
| 22 Dec 2026 | Strategies ranked by edge (`docs/research/STRATEGY_REVIEW.md`, `STOCK_STRUCTURES.md`); the noise goes. Stock cards are bull call, diagonal, ZEBRA, bull put 20/5, cash-secured put, ITM diagonal and the bearish hedge. A new structure needs a test after costs first. A paused family (`session/check.paused`) is left out of the new-trade screens and the signal log, but staging one still warns. Changing a stock structure's shape means raising `options_structures.SHAPES`. |
| 23 Dec 2026 | Second Meta Muse review (PRs 122-132, `docs/FEATURES.md` BUG-32 to 39). Staging: the hub looks up every leg's quote itself (`ticket_prices.py`); a new ticket on old, model or demo prices is refused, a close is only warned. Changes under `staging/` or `tickets.py` need the staging process restarted too, which drops untransmitted orders from TWS. Phone: a kept reading stands in for at most 4 days (`phone.service.KEEP_DAYS`); kept readings sit in the hub's database as plain text, like the rest of it. A stock ticket is warned about the account's limits only, not the VIX gates. |
| 23 Dec 2026 | A number on a stock card must come from a replay of that exact card: `options_structures.TESTED` is checked against `research/structures_bt/card_exact.txt` by a test. Change a card's rule, run `card_exact.py` again. |
| 23 Dec 2026 | Gemini's Options Goddess trade manager page is not part of the hub (guessed prices and volatility). What came over is G19: the hub's own exit rules checked on each held stock trade. New exit rules for these shapes go in `exits.STRUCTURE_RULES` and `stocks/trade_stand.py` together. |
| 23 Dec 2026 | Layout (N12, N13, H8), chosen by Bhavik as the best of Claude's, Gemini's and Meta Muse's proposals. `shell/nav.ts` is the only map: a new page is one entry there (address, name, one plain line, the readings it uses in `needs`), and the menu, search, data line and Refresh follow from it. A page never makes its own freshness bar, clock or refresh button. Everything for the last hour is an item in `tabs/today/list.ts`; anything he may want to check meanwhile is a look-up beside the task, not a link away. SPX, RUT and FLY option quotes are current for 30 minutes (`clock.QUOTE_MAX_MIN`), the same limit on every screen; stock chains keep the 60 minutes of Stage. The phone has the same four areas and must keep reading copies from an older hub. Left out: Gemini's focus mode (Today already shows one task) and its nine pages in three merges. |
| 23 Dec 2026 | Third review (Gemini and Meta Muse, PRs 133-137; BUG-45 to 51). Which builder choices Bhavik has accepted is in `docs/DECISIONS.md`: update the row there, don't assume. Staging: `ticket_claims.py` is the one place that says which contracts and cash other tickets already hold. Bars: `stocks/data.close_kind` is the one answer to "is this the day's close". Stock exits: `exits.CARD_EXITS` is the one exit per card for the signal log and the card replay; changing it means a new replay and a higher `signals.VERSION`. |
| 23 Dec 2026 | Python packages are pinned in `backend/constraints.txt` (made by `uv pip compile`, same file for Windows and CI). To update: run the command at the top of that file with `--upgrade`, run the tests, commit both. |
| 23 Dec 2026 | Why the backend check was red on PR 127 and PR 131, from the Actions logs: neither was a flaky test. PR 127 (run 50949004528, 22 Dec 12:55 AEDT): two golden tests in `test_risk_goldens.py` failed because the alert wording in `risk/limits.py` had been changed. PR 131 (run 50966975731, 22 Dec 14:52 AEDT): `test_no_order_code.py` refused a `getattr()` with a computed name in `stocks/options_data.py`. The next commit fixed each, and both were merged on a green run. |
| 23 Dec 2026 | Fourth review (Gemini and Meta Muse, PRs 138-141; BUG-55 to 61). Not changed, with the reason: a bar from yesterday can't be promoted to a close by today's scan (the download that brings today's bar also overwrites the days before it); the ONE folder path shows `~`, nothing private; account names that differ only in capitals can't both exist in the hub; import files dated ahead go 7 days after their date. Staging code changed: restart the staging process too. `signals.VERSION` is 5, so the averages of the stock paper trades start a new group. A page inside `.page` that hides a panel must keep the account and the data's age visible. |
| 23 Dec 2026 | Fifth review (Gemini and Meta Muse, PR 142; BUG-62 to 66). Whether the book shows a ticket is a question of numbers (`api/stage._waiting`: filled, and the book holds what IBKR holds), never of the same strikes. Not changed: one tick for all amber lines, and paper exits judged in the last 15 minutes (both in `docs/DECISIONS.md`). Staging code changed: restart the staging process too. |
| 23 Dec 2026 | Sixth review (Gemini and Meta Muse, PR 143; BUG-67 and 68). Any change to a paper exit raises `signals.VERSION`, however rare the case. Not changed: a combo's open/close flag is always the default, so there is nothing to compare; an error while handing over an order is not counted as sent, because `ib_async` does all its checks before it sends. |
| 24 Dec 2026 | Staging stopped overnight (BUG-69). When deploying from a Claude session, start the hub, staging and the launcher through Windows (`Start-Module` in `launcher/common.ps1`), never with `Start-Process`: a child of the session is closed when the Claude app updates. Restart the launcher too when `launcher/` changes, since the running one keeps its old script. |
| 24 Dec 2026 | A size changed in TWS counts (BUG-70), and the limits say when the ONE report is behind IBKR (BUG-71). Contracts IBKR holds that ONE lacks are named, not yet priced into the stress figure. |
| 24 Dec 2026 | Manage screen (G20, G21, J11): `api/manage.py` gives one held trade with its rolls; `stocks/roll_chain.py` reads the strikes for that trade only. The old Roll page is gone. A roll ticket has `rolling: true` and counts only for the lots he holds (`tickets.mark_roll`). |
| 24 Dec 2026 | Modeler (G22) and trade plan (G23, J12). `modeler/chain.py` reads one ticker a few strikes at a time and keeps it in `st.extras["stocks"]["models"]`; `ticket_prices` finds a modeled ticket's quotes there. `tradeplan/rules.py` only collects the numbers of `risk/plans.CARDS` and `stocks/trade_stand`: change a rule there, never in the plan. Table `trade_plans` (migration `trade_plans:1`). His own stock numbers reach the exit checks as `t["own_plan"]`, index ones as percentages in `PlanStore`. Not seen live yet: the Modeler's TWS reading. |
| 24 Dec 2026 | Limits (C12): `risk/badday.py` works out what each open trade adds; `limitRules.ts` repeats only the sums, so a typed value answers at once: change both together. A value can be set per account (key `stress@MGN` in `risk_limit_changes`). The trial is one row in `risk_limit_trial`; nothing that judges reads it, except one extra sentence beside Send to Stage. |
| 24 Dec 2026 | Strategies page (G24), Modeler chart and held-trade ideas (G25, G26); `/desk` is gone (N14). A strategy's text lives in `strategies/library.yaml`, a rejected one in `not_used.yaml`; its example, graph and plan are built from the hub's own code, so change the rule there, not the text. `core/db.Connection.mutex` guards commit and rollback only: never hold it while taking `state.lock`. The phone's cache is `hub-phone-v4`. |
| 24 Dec 2026 | Stress test (C13), odds for every open trade (C14), Trade replay (I7), Why it won or lost (I8). `story/` is pure apart from `service.py`: `events` (fills to steps), `split` (the parts), `replay` (one frame per day). `api/risk.check_now` saves each fully live trade's leg prices to `trade_marks`; nothing older exists, so "since the last close" starts the day after the first session with it. `demo=true` uses `story/demo.py`, whose fills follow the demo index. `useRows` (`ui/pagelist.tsx`) measured nothing when its list appeared late: fixed (BUG-78). |
| 24 Dec 2026 | Phone (N15) and ideas worked out ahead (G27). `api/ahead.py` runs only when phone sync is on, TWS is connected and the book is real; its answer sits in `st.extras["ahead"]` and a trade whose legs changed since drops out. The phone reuses the PC's own sums (`tabs/plan/logic.ts`, `stressSum.ts`, `limitRules.ts`), so a change there shows on both. A phone newer than the PC says "Not in the PC's copy yet". `phone/demoPlan.ts` is the made-up data for the unpaired app. The phone's cache is `hub-phone-v5`. |
| 24 Dec 2026 | Zoom on every risk graph (C15), BUG-82. `graph.trade_graph(rng=None)` gives `view` (the two prices it opens on) and an uneven axis with a point on every strike; two graphs drawn together share one `graph.frame`. A chart gets it with `useZoom(key, levels, view, spot)` passed as `zoom` to `Chart`/`FitChart` (PC) or the phone's `Chart`; `ui/zoom.ts` holds the sums and the mouse and touch handling, without ECharts' own zoom, so the P&L axis can refit. |
| 24 Dec 2026 | Exit orders (C17) and phone alerts (N16). `positions/orders.py` reads every open order in the same cycle as the positions; `risk/exits.match` pairs them with trades. Alerts: `alerts.check` runs each minute, judges a new reading once (`note_down`), and sends what waits. The phone's switches and push address arrive as an inbox note of kind `alerts`, which `store_note` hands on and never lists. The signing key is the secret `phone_push`; a new pairing key forgets every phone. |
| 24 Dec 2026 | Trade finder (G28), best and worst (I9), Greeks under the graph (C18), dragging strikes (G29). `modeler/finder.py` is pure; the route reads the verdict once and passes it on (`snapshot.entry_warning(..., snap=)`), since reading it per ticker made a search slow. `story/extremes.save` runs in the five-minute risk cycle. `graph` legs must carry `vol` and `exp_at` or the Greeks menu stays hidden. A second chart shares the zoom of the one above with `bare`. |
| 24 Dec 2026 | His own alerts (N17). `own_alerts/rules.py` is pure: `clean` checks what he typed, `judge` one condition, `step` the whole alert with its held time. `service.once` runs each minute; tickers he holds nothing in are read with one-off snapshots so no stream is touched. Table `own_alerts`. A met alert goes to the phone through `phone/alerts.py` as group `own`. Not the TradingView inbox, which is the older package `alerts/`. |
| 24 Dec 2026 | The Mac (N18). `docs/MAC.md` is the guide. `tws.places` names each TWS; `TwsService` picks one and writes it to table `tws_where`, and the staging process goes where that says and nowhere else. `tailscale serve` is the only way in from another computer: `security.request_ok` wants its name and his login. `launcher/mac/install.sh` writes two launchd agents. The CI job `mac` runs the tests and that installer on macOS. |
| 24 Dec 2026 | Gemini and Meta Muse reviews of PRs 144 to 156, BUG-88 to 100. `risk/model._gaps` and `let_go` hold what the model misses per leg; everything that draws P&L over time must use them. `tests/test_risk_goldens.py` adds it back to compare with the old app. Judged wrong or left: remaining = 0 does not bring back a finished order (ib_async's default before a status, and filled ones are left out); weighing the finder's band by likelihood changes next to nothing; a stop reached at night and no longer true in the morning stays unsent by design; the straight-line beta and the one interest rate stay as rules of thumb. |
| 24 Dec 2026 | Meta Muse review of PR 157, BUG-101 to 107. Wrong: keeping a limit for all and one for an account does not lose the second when they start on different days (tested). Still open: the planned change on an own alert keeps no account or base of its own; the Mac points (tailnet rule for the TWS forward, proof of the TWS location, local access on the Mac) belong to N18 and come before the move. |
| 25 Dec 2026 | Review of all his old apps on both computers and GitHub. Built from it: BUG-110, BUG-111 and the fall-from-peak level (B10). "fly" in the code is the fly + call diagonal and maps to the Allantis card; "Flyagonal" is only for trades he names that himself. `fall` is a key in `risk/limits.KEYS` but not a row on the Limits page and not judged in `evaluate`. |
| 25 Dec 2026 | Leaders (G31). `stocks/leaders.py` holds the rule and is imported by `research/leaders_bt`; `lists/leaders_evidence.json` is written by that script, never by hand. The update step `leaders` runs at start and after the close and skips unless a pick day has passed or the bars are six days old. Names = `lists/leaders_seed.csv` plus the iShares Russell 1000 file; that download has not been tried from the hub yet. The phone gets it hourly as `leaders` in the copy. |

## Done

| Date | What | By |
|---|---|---|
| 2 Dec 2026 | Phase 1 inventory draft: FEATURES.md, HANDOFF.md, GROK_BRIEF.md | Claude |
| 2 Dec 2026 | Gap check: 11 missed features, 6 wrong entries, 4 bug checks, 3 new bugs, 2 notes | Grok |
| 2 Dec 2026 | Verified Grok's additions, fixed bug-ID clash (BUG-n), merged to FEATURES.md v2 | Claude |

## Rules of the road
- Don't modify the four original apps until the merged app replaces them. Build in the new repo.
- Each Phase 3 chunk = one branch + one pull request (Grok: `grok/<chunk>`; Claude: its session branch, one chunk at a time). The reviewer reviews the diff, the FEATURES.md IDs it ticks and the style checklist, not the whole app.
- Bugs in FEATURES.md section 6 are fixed inside the chunk that ports that code, and ticked there.
- Never commit secrets (Gmail password, Flex token, snapshot key, account IDs).
