// C3 Risk trades & what-ifs: API types and the one fetch hook every C3 view uses.
import { useCallback, useEffect, useRef, useState } from "react";
import { getJSON } from "../../../ui/api";
import type { FreshState } from "../../../ui/components";
import type { RiskResponse, Totals } from "../types";
import type { BRow, LeftOut, Waiting } from "./budgetSum";
import type { Each, Value } from "./limitRules";

export type Meta = { status: "ok" | "missing"; why?: string; freshness: FreshState; as_of: string | null; source: string | null; demo: boolean; model: true; unmatched_legs?: number; unmapped_one_accounts?: string[]; unclassified_trades?: number; /** C30: every option price in it streams now, and when the oldest was read. */ live?: boolean; live_at?: string | null };
export type Leg = { qty: number; strike: number; right: "C" | "P"; expiry: string; root?: string | null; am_settled: boolean; open_price: number | null; mid: number | null; vol: number; iv_src: string; exp_at: string };
export type VolShift = { expiry: string; pts: number }[];
export type TradeInfo = {
  id: string; name: string; account: string; underlying: string; strategy: string | null; spot: number; margin: number | null;
  one_pnl: number | null; pnl_now: number | null; basis: "live" | "snapshot" | "full" | "partial"; quotes?: string[]; unquoted?: string[]; marked: boolean; total_pct: number | null;
  day_chg: number | null; entered: string | null; dit_now: number | null; entry_dte: number | null; beta: number; first_exp: string | null; legs: Leg[];
};
/** Vega in one expiry: as it is, and weighted to 30 days. */
export type VegaRow = { expiry: string; days: number; weight: number; vega: number; wvega: number };
export type Greeks = { delta: number; gamma: number; theta: number; vega: number; dollar_delta_1pct: number; /** Second degree and weighted vega (C20): not in an older hub's answer. */ wvega?: number; vanna?: number; wvanna?: number; charm?: number; vomma?: number; wvomma?: number; by_expiry?: VegaRow[] };
export type Worst = { pnl: number; move: number };
export type TradeGraph = {
  id: string; status: "ok" | "missing"; why?: string; /** Volatility moves with the price on these curves (SPX and RUT). */ follow?: boolean; xs: number[]; levels: number[]; /** The two prices the graph opens on: the whole trade. The curves run on past them. */ view?: [number, number]; /** What the volatility slider adds to each expiry, in points. */ vol_shift?: VolShift; spot: number; /** One standard deviation of the price by the first expiry, in points. */ sd?: number | null; today: number[]; dated: number[]; expiry: number[];
  worst: { today: Worst; dated: Worst; expiry: Worst }; at: string; greeks: Greeks; trade: TradeInfo;
  steps?: { label: string; days: number; ys: number[]; worst: Worst }[];
};
export type TradesResp = Meta & { trades: TradeGraph[] };
export type WhatIfRow = { account: string; spx_delta: number; worst: number; nav_pct: number | null; excess: number | null; available: number | null; currency: string; excess_after: number | null; unpriced?: number };
export type WhatIf = { status: "ok" | "missing"; why?: string; sd_pct: number; horizon_days: number; vix: number; spx: number; sds: number[]; spx_levels: number[]; ivs: { pts: number; label: string }[]; grid: number[][]; accounts: WhatIfRow[]; partial: string[] };
export type BookResp = Meta & {
  xs: number[]; account: string; total: { today: number[]; dated: number[] }; accounts: Record<string, { today: number[]; dated: number[] }>;
  n_trades: number; unmarked: number; greeks_guessed?: number; pnl_now: number; day_chg: number | null; day_chg_missing: number; delta_1pct: number; theta: number; vega: number; wvega?: number; vega_by_expiry?: VegaRow[]; worst: Worst | null; skipped: string[]; what_if: WhatIf;
};
export type GapGrid = { total: number[][]; accounts: { label: string; cells: number[][] | null; unpriced?: number; guessed?: number; legs?: number }[] };
export type GapResp = Meta & {
  at: string; rows: string[]; gaps: (number | null)[]; vols: (string | number)[]; joint: number[]; beta: number; futures: Record<string, number> | null; futures_ts: string | null; futures_why?: string | null; no_smile?: string[];
  slid: string[]; mode: "strike" | "moneyness"; modes: Record<"strike" | "moneyness", GapGrid>; n_trades: number;
  unpriced_total: number; guessed?: number; legs?: number;
  overnight: { gamma_1pct: number; sd_pct: number; down2: number; up2: number; at: string; vix: number; down2_flat?: number; up2_flat?: number; joint?: boolean; dv_down_pts?: number; dv_up_pts?: number } | null;
};
export type CloseAt = { side: "Sell" | "Buy"; px: number; units: number; ratio: string; shape: string; lots: number | null; cash: number; n_legs: number; total: number; now: number | null };
export type Level = { past?: boolean; dn?: number | null; up?: number | null } | null;
export type Plan = {
  act: "exit" | "close" | "decide" | "review" | "marks" | "slow" | "hold"; label: string; why: string; pri: number; tp: number | null; decide: number | null; stop: number | null;
  dte: number; time_dte: number | null; max_days?: number | null; dit?: number | null; move: number | null; adj: { ok: string; why: string; vs?: string }; how: string; delta?: number | null; partial?: boolean; unverified?: boolean;
  lv: { tp: number | null; decide: number | null; stop: number | null }; band: [number, number] | null; close_at: CloseAt | null; stop_close_at: CloseAt | null;
  at: { decide: Level; stop: Level; stop_iv: Level }; custom: boolean; notes: string | null; basis: string;
};
export type PlanRow = { key: string; id: string; name: string; account: string; underlying: string; strategy: string | null; total_pct: number | null; pnl_now: number; unquoted?: string[]; spot: number; entered: string | null; dit: number | null; expiries?: string[]; plan: Plan };
export type Saved = { trade_key: string; target_pct: number | null; decide_pct: number | null; stop_pct: number | null; time_dte: number | null; adjust: string | null; notes: string | null; updated_at: string };
export type PlansResp = Meta & { plans?: PlanRow[]; unpriced?: { id: string; name: string; account: string; strategy: string | null; why: string }[]; cards?: Record<string, Record<string, unknown>>; rule?: Record<string, number | string>; saved: Record<string, Saved> };
export type Bucket = { bucket: string; n: number; margin: number; share: number; pnl: number; return_pct: number | null; avg_days: number; per_day_so_far: number | null; pace_now: number | null; benchmark: { per_day: number; n: number; dit: number } | null };
export type Split = { key: string; n: number; margin: number; pnl: number; theta_day: number; share: number };
export type SlowRow = { id: string; name: string; account: string; entry_dte: number | null; entered: string | null; margin: number; dit_now: number | null; usual_hold: number | null; overstay: boolean; total_pct: number | null; per_day: number | null; pace_now: number | null; gap_day: number | null; slow_here: boolean; slow_so_far: boolean; theta_day: number | null };
export type CapitalResp = Meta & {
  speed: { target: number; slow: number; source: string }; book_pace: number | null; pace_missing: string[]; partial_marks: string[]; theta_day: number; margin: number; slow_margin: number; slow_share: number; slow_n: number; gap_day: number;
  skipped?: string[]; buckets: Bucket[]; slow: SlowRow[]; by_account: Split[]; by_ticker: Split[]; by_strategy: Split[]; by_expiry: Split[];
};
export type Cap = { key: string; pct: number | null; cap: number | null; over: boolean; n: number; open_ended: number; unpriced: number };
export type A14 = { ids: Record<string, number>; cap: number; lim: number | null; over: { id: string; name: string; pct: number | null; before: boolean }[]; worst_usd: number | null; worst_pct: number | null; unpriced: number; largest: number | null; alerts: string[] };
export type LimitAcct = { label: string; checked: boolean; reason: string | null; left_out?: string | null; unchecked_reasons: string[]; nav_usd: number | null; a14: A14 | null; stress: { move: number; down: number | null; up: number | null; pct: number | null; limit: number | null; ten: (number | null)[]; mode: string; strike_pct: number | null; guessed?: number }; crash: { down: number | null; up: number | null; pct: number | null; limit: number | null }; one: { limit: number | null; largest: number | null; name: string | null; over: { id: string; name: string; pct: number }[]; unknown: number }; tightest: { what: string; pct: number; limit: number } | null; cap: number | null; caps: Cap[]; over: boolean; alerts: string[] };
export type LimitChange = { id: number; made: string; key: string; old: number | null; new: number | null; effective: string };
export type LimitsConfig = { values: Record<string, Value>; trial: { made: string; values: Record<string, number | null> } | null; pending: LimitChange[]; log: LimitChange[]; names: Record<string, string>; strategies: string[]; move: number; today: string };
export type LimitsResp = Meta & { config: LimitsConfig; accounts?: LimitAcct[]; each?: Each[]; budget?: BRow[]; waiting?: Waiting[]; left_out?: LeftOut[] };

export const ok = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);

/** How often a graph on live prices is drawn again (C30). */
export const LIVE_MS = 2500;
/** GET a C3 route with query params; re-fetches when the URL or the shell's refresh tick changes, and every `every` ms (null path: nothing to ask).
 *  The next question waits for the last answer, and an answer to an older question never replaces a newer one's. */
export function useRisk<T>(path: string | null, params: Record<string, string | number | undefined>, tick: number, every = 60_000) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => [k, String(v)])).toString();
  const url = path && (q ? `${path}?${q}` : path), at = useRef(url), busy = useRef<string | null>(null);
  at.current = url;
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    if (!url || busy.current === url) return;
    busy.current = url;
    getJSON<T>(url).then((d) => { if (at.current === url) { setData(d); setErr(null); } }).catch((e) => { if (at.current === url) setErr(String(e.message ?? e)); })
      .finally(() => { if (busy.current === url) busy.current = null; });
  }, [url]);
  useEffect(() => { load(); const id = window.setInterval(() => { if (!document.hidden) load(); }, every); return () => window.clearInterval(id); }, [load, tick, every]);
  return { data, err, reload: load };
}

export const GREEKS_NOTE = "IBKR's own Greeks, the same totals as Risk → Greeks. The curves on this page are a Black-Scholes model without interest or dividends, so their slope can differ a little.";

/** IBKR's Greek totals for the account picked in the top bar: the one set of Greeks every tab shows. */
export function useIbkrTotals(account: string, tick: number): { t: Totals | null; why: string } {
  const { data, err } = useRisk<RiskResponse>("/api/risk", {}, tick);
  const r = data?.result ?? null;
  const v = r ? (account === "All" ? r.book : r.per_account[account] ?? null) : null;
  return { t: v?.totals ?? null, why: err ?? (!data ? "loading" : !r ? "no IBKR risk snapshot yet" : v?.totals.missing_greeks.length ? "a leg has no Greeks from IBKR" : "nothing from IBKR for this account") };
}

/** The shell's account picker ("All" / alias) as the C3 `account` query value. */
export const acctParam = (a: string) => (a === "All" ? "ALL" : a);
