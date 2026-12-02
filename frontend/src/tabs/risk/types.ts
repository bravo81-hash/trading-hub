// Shapes of /api/risk (backend/trading_hub/risk/service.py). Accounts are aliases, never IDs.
import type { FreshState } from "../../ui/components";

type Money = number | null;

export type Roll = {
  underlying: string; currency: string; positions: number; contracts: number;
  delta: Money; gamma: Money; vega: Money; theta: Money; delta_dollars: Money; gamma_dollars: Money;
  daily_pnl: Money; unrealized_pnl: Money; market_value: Money; daily_pnl_pct_nav: Money;
  greeks_missing: number; estimated_greeks: number; non_live_greeks: number; missing_fields: Record<string, number>;
};
export type TickerRow = Roll & Partial<IvStat>;
export type ExpiryRow = Roll & { expiry: string; expiry_label: string };

export type IvStat = { iv: number; iv_rank: number | null; iv_percentile: number; chg: number; chg_pct: number | null; low_1y: number; high_1y: number; samples: number; iv_as_of: string | null; error?: string };

export type RadarRow = {
  account: string; underlying: string; tradingClass: string; expiry: string; expiry_label: string; strike: number | null; right: string;
  qty: number; dte: number | null; spot: number | null; delta: number | null; intrinsic: number | null; extrinsic: number | null;
  itm: boolean | null; cash_settled: boolean; greeks_source: string | null;
};
export type Radar = { expiring: RadarRow[]; assignment_risk: RadarRow[]; unknown: RadarRow[]; within_days: number; extrinsic_threshold: number };

export type Balances = {
  currency: string | null; NetLiquidation?: number; TotalCashValue?: number; GrossPositionValue?: number; FullInitMarginReq?: number;
  FullMaintMarginReq?: number; ExcessLiquidity?: number; AvailableFunds?: number; BuyingPower?: number; UnrealizedPnL?: number; RealizedPnL?: number;
  headroom_pct: number | null; init_margin_util_pct: number | null;
};

export type Totals = {
  currency: string | null; currencies: string[];
  theta: Money; vega: Money; delta_dollars: Money; gamma_dollars: Money; move_up_1pct: Money; move_down_1pct: Money;
  daily_pnl: Money; unrealized_pnl: Money; missing_greeks: string[]; estimated: string[]; non_live: number;
};

export type View = {
  balances: Balances | null; balances_missing: boolean; nav: Money; nav_currency: string | null;
  radar: Radar; totals: Totals; by_ticker: TickerRow[]; by_expiry: ExpiryRow[];
};

export type RiskResult = {
  captured_at: string; trade_date: string; scope: string; accounts: string[]; missing_accounts: string[];
  worst_headroom_pct: number | null; iv: Record<string, IvStat | { error: string }>; book: View; per_account: Record<string, View>;
};

export type RiskResponse = { status: "ok" | "missing"; freshness: Record<string, FreshState>; result: RiskResult | null };
