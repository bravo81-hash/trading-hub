// Shapes of /api/stocks/* (backend/trading_hub/stocks/service.py). Numbers may be null: missing stays missing.
import type { Fill } from "../../ui/fill";

export type Side = "LONG" | "BEAR" | "SHORT" | "SKIP" | "INDEX";

export type Pick = {
  ticker: string; side: Side; setup: string; setup_name: string; tf: string; bars_ago: number; grade: string; score: number;
  reasons: [string, string][]; one_line: string; invalidation: string; invalidation_level: number | null; option_theme: string;
  close: number | null; vol_ratio: number | null; wk_vol_ratio: number | null; wk_ret: number | null;
  pct_from_hi: number | null; pct_from_lo: number | null; rs: number | null; rs_pct: number | null;
  size: string; size_src: string; market_cap: number | null; edge20: number | null; edge_n: number; edge_scope: string;
  oos_edge: number | null; oos_n: number; exp_edge: number | null;
  dont_chase: string; washout_watch: string; weekly_watch: string; skip_reason: string; when: string;
  date: string; source: string; tv_symbol: string; lists: string; held: string | null; spark: number[];
};

export type Regime = {
  label: string; lean: string; tone?: string; points: number; notes: string[];
  vix: { level: number | null; chg5: number | null; pct_rank_1y: number | null } | null;
  breadth: { pct_above_50?: number | null; pct_above_200?: number | null } | null;
  indexes: Record<string, { close: number; chg_pct: number; vs50: number; vs200: number; dist_days: number; off_high_pct: number }>;
};

export type Scan = {
  status: "ok" | "missing"; note?: string; at: string; asof: string | null; mode: string; lists: string[]; primary: string;
  sources_used: string[]; notes: string[]; missing: string[]; projected: boolean | null; secs: number; regime: Regime | null;
  n_tickers: number; picks: Pick[]; evidence: { label: string | null; generated: string | null };
};

export type Bar = { date: string; open: number; high: number; low: number; close: number; volume: number; live?: boolean };
export type Replay = { status: string; ticker: string; back: number; note?: string; pick: Pick | null; bars: Bar[]; scan_last_bar?: string | null };
/** 11 Dec 2026: GET /api/stocks/latest-bar/{ticker}: the scan's newest candle vs the last finished session, and TWS's latest bar. */
export type LatestBar = { status: string; ticker: string; note?: string | null; scan_last_bar?: string | null; last_session?: string | null;
  sessions_behind?: number | null; stale?: boolean; bar?: Bar | null; newer?: boolean; forming?: boolean; invalidation?: number | null; side?: string | null; beyond?: boolean | null };

export type Universes = {
  watchlists: Record<string, number>; default_lists: string[];
  my_positions: { tickers: string[]; status: string; note: string };
  r2000: { n: number; built: string; as_of: string | null }; data_modes: string[];
};

export type Leg = { qty: number; right: string; strike: number; expiry: string; dte: number; bid: number | null; ask: number | null; mid: number | null; iv: number | null; delta: number | null; theta: number | null; vega: number | null; stale: boolean };

export type Structure = {
  key: string; name: string; ticker: string; legs: Leg[]; spot: number; expiry: string; dte: string | number; net_mid: number | null; net_nat: number | null;
  width: number | null; friction: number | null; friction_pct_width: number | null; friction_pct_debit: number | null;
  max_profit: number | null; max_loss: number | null; rr: number | null; breakevens: number[]; liquidity: "PASS" | "CHECK" | "FAIL"; liquidity_note: string;
  smsf: string; smsf_note: string; notes: string[]; rules: string[]; greeks: { delta?: number | null; theta?: number | null; vega?: number | null } | null; greeks_note?: string;
  nat?: Fill | null; estimated: boolean; entry_cost_pct: number | null; ok: boolean; reason: string; kind: string; summary: string; tv: string | null;
  payoff: { x: number[]; y: number[] } | null; checks: [string, boolean, string][] | unknown[];
  extra?: { verdict?: string } & Record<string, unknown>;
  /** 12 Dec 2026: the jade lizard follows the decision snapshot's regime gates (a blocked card is moved to skipped). */
  regime_gate?: { status: "pass" | "missing"; text: string; basis: string };
};

export type ChartState = { ticker: string; state: string; reasons: string[]; tier: string; close: number; date: string; ma20: number; ma50: number; ma200: number; atr: number; support: number | null; ext_atr: number | null; rsi14: number | null; hedge: boolean; also: string[]; score: number };
export type IvRegime = { iv: number | null; hv20: number | null; ratio: number | null; rank: number | null; pctile: number | null; regime: string; basis: string };

export type Monitor = { state?: string; text?: string; left?: number | null; pct?: number | null; collected?: number | null; dte?: number | null };
export type IncomeWatch = { source: string; basis: string; short: string; leaps: string; monitor: Monitor | null; exit_flags: unknown; so_far: unknown; so_far_break: unknown };

export type StructRow = {
  cs: ChartState; iv: IvRegime; chain: { source: string; spot: number; atm_iv: number | null; earnings: string | null; notes: string[]; fetched: string | null };
  expiries: Record<string, number>; top: Structure[]; skipped: [string, string][]; plan: string[]; no_trade: string | null;
  held: string; held_detail: string[]; income_watch: IncomeWatch | null; manual: boolean;
};

export type Structurer = {
  status: "ok" | "missing"; note?: string; at: string; account: string; secs: number; rows: StructRow[]; hedges: Record<string, unknown>[]; errors: string[];
  state_counts: Record<string, number>; n_screened: number; demo: boolean; data_source: string; hide_held: boolean;
  universe: { mode: string; n_universe: number; n_screened: number }; positions_source: string | null; rejected?: unknown; rejected_text?: string[];
};

export type RollGate = { status: "ok" | "fail" | "missing"; pct_month?: number | null; text: string; proposal?: string | null; credit?: number | null; risk?: number | null; months?: number | null; tag?: string };
export type RollRow = { ticker: string; short?: string; leaps?: string; source?: string; basis?: string; monitor?: Monitor | null; exit_flags?: [string, string][] | null; roll_gate?: RollGate | null };
export type DiagRow = { ticker: string; state: string; checklist: { checks: [string, boolean, string][]; passed: number; total: number; ready: boolean; mode: string }; plan: Record<string, unknown> | null };
export type EvidenceRow = Record<string, string | number | null>;
export type Evidence = { status: string; label: string; generated: string; caveat: string; n_tickers: number; rows: EvidenceRow[] };
export type IvView = { status: string; sweep: { state: string; done: number; total: number; text: string; tip: string }; window: string };
