// Shapes of /api/positions (backend/trading_hub/positions/service.py). Accounts are aliases, never IDs.
import type { FreshState } from "../../ui/components";

export type Status = "MATCH" | "MATCH_FIFO_AVG" | "PRICE_DRIFT" | "QTY_MISMATCH" | "IBKR_ONLY" | "ONE_ONLY";

export type Finding = {
  status: Status; label: string; actionable: boolean; acknowledged?: boolean; expected?: boolean; reason?: string;
  ibkr_qty: number | null; ibkr_px: number | null; one_qty: number | null; one_px: number | null;
  px_delta?: number; pnl_divergence?: number | null; underlying?: string;
  expiry_ibkr: string | null; expiry_one: string | null; expiry_offset_days?: number;
};

export type Leg = { account: string; label: string; secType: string; underlying: string; tradingClass: string; expiry: string | null; strike: number | null; right: string | null; qty: number; avg_price: number; multiplier: number };

export type Fill = { account: string; time: string; label?: string; underlying: string; tradingClass: string; expiry: string | null; strike: number | null; right: string | null; side: "BOT" | "SLD"; shares: number; price: number; commission: number | null; secType: string; cancelled_at?: string; allocated_from?: string };

export type SettleLeg = { tradingClass: string; expiry: string; strike: number; right: string; qty: number; open_price: number; settle_price?: number; itm?: boolean };
export type Unsettled = { account: string; ibkr_account: string | null; trade_id: string; trade_name: string; underlying: string; expiry: string; pnl_if_worthless: number; pnl_settled?: number; settlement_note?: string | null; legs: SettleLeg[] };
export type Ghost = { account: string; ibkr_account: string | null; trade_id: string; trade_name: string; underlying: string; expiration: string; reasons: string[]; legs: SettleLeg[] };

export type ActivityLeg = { label?: string; qty?: number; price?: number; [k: string]: unknown };
export type Activity = { account: string; trade_id: string | null; trade_name: string; status: string; status_label: string; timestamp: string; underlying: string; wizard_hint: string; rolled: unknown[]; opened: unknown[]; closed: unknown[]; changed: unknown[] };

export type ImportFile = { account: string; advisor_master: boolean; rows: number; status: "COMPLETE" | "POSSIBLY_INCOMPLETE"; trade_date: string; baseline_source: string | null; commission_pending: number; file_name: string; issues: { instrument: string; expected_qty?: number; position_qty?: number; unexplained_qty?: number; executions?: number }[] };

export type SavedImport = { name: string; account: string; trade_date: string; status: ImportFile["status"] | "NOT_CHECKED"; rows: number; saved_at: string };
export type SavedImports = { on?: string | null; also?: string | null; folder: string | null; keep_days: number; error: string | null; files: SavedImport[] };

export type Naming = { account: string; trade_id: string; current: string; conforms: boolean; warnings: string[]; suggested: string; geometry: string };

export type Recon = {
  reconciled_at: string; one_source: string; one_source_mtime: number | null;
  accounts: Record<string, Finding[]>; unmapped_one_groups: Record<string, number>;
  ghost_trades: Ghost[]; unsettled_trades: Unsettled[]; activity: { by_trade: Activity[] };
  pnl_divergence: { net: number; gross: number; by_account: Record<string, number>; by_ticker: Record<string, number>; worst: { account: string; label: string; status: string; px_delta: number; pnl_divergence: number }[] };
  tolerances: { price_abs: number; price_pct: number; expiry_days: number };
};

export type Held = { ticker: string; accounts: string[]; structures: string[]; legs: string[]; bias: string; multi: boolean; shares: number };

export type Result = {
  captured_at: string; accounts: string[]; legs: Leg[]; fills_today: Fill[]; cancelled_fills: Fill[];
  ibkr_errors: string[]; unlabelled_exec_times: number; import_files: ImportFile[];
  one: { file: string; modified_at: string | null; groups: string[]; trades: number } | null; one_error: string | null;
  recon: Recon | null; naming: Naming[]; held: Record<string, Held>;
};

export type PositionsResponse = { status: "ok" | "missing"; freshness: Record<string, FreshState>; saved_imports?: SavedImports; result: Result | null };
