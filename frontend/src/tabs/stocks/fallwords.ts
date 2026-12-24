// The shapes and wording of the Falling market page. Plain logic shared by the hub page and the phone, tested in tests/falling.test.ts.
export type Fund = { ticker: string; say: string; price: number | null; as_of: string | null; year_pct: number | null; why: string | null };
export type Order = { ticker: string; n: number; usd: number };
export type Slice = { name: string; held_usd: number | null; held_pct?: number | null; target_usd: number | null; act: "hold" | "buy" | "trim" | null; orders: Order[]; why?: string | null };
export type Outcome = { key: string; label: string; pct: number };
export type Plan = { on: string; spot: number; expiry: string; dte: number; buy: number; sell: number; debit: number; max_loss: number; cost: number; priced: "now" | "close"; priced_at: string | null; max_gain: number; breakeven: number; exit_by: string; iv_pct: number; xs: number[]; expiry_pnl: number[]; exit_pnl: number[] };
export type Falling = {
  trend: { side: "below" | "above" | null; since?: string; as_of?: string; price?: number; average?: number; gap_pct?: number; flips_at?: number; rsi2?: number | null; why?: string };
  cfg: { fund_pct: number; drift_pct: number; put_risk_pct: number };
  book: { as_of: string | null; old: string | null };
  slice: { funds: Fund[]; chart: { t: string[]; lines: { name: string; v: number[] }[] } | null; accounts: Slice[]; test: { avg_year_pct: number; worst_fall_pct: number; years: { label: string; sp: number; fund: number }[] }; evidence: string };
  put: { state: keyof typeof PUT_STATE | null; plan: Plan | null; why: string | null; accounts: { name: string; n: number | null; usd: number | null; why: string | null }[];
    test: { n: number; from: number; avg_pct: number; avg_double_cost_pct: number; by: Outcome[] }; evidence: string };
};

/** Never green: the test says break-even, so the page can't make it look like a signal. */
export const PUT_STATE = {
  only_if_bearish: { label: "Only if you are bearish", tone: "a", sub: "break-even in the test, no edge" },
  not_now: { label: "Not now", tone: "n", sub: "the S&P is over its average" },
} as const;

/** How full an account's slice is, 0 to 100. Null: not known, so no bar is drawn. */
export const fill = (a: Slice): number | null => (a.held_usd == null || !a.target_usd ? null : Math.min(100, Math.max(0, (100 * a.held_usd) / a.target_usd)));

export function ordersText(a: Slice): string {
  if (a.act === "hold") return "On target.";
  if (!a.orders.length && a.why) return a.act === "buy" ? "Under its target." : "Over its target.";
  if (!a.orders.length) return a.act === "buy" ? "Nothing to buy." : "Nothing to sell.";
  return `${a.act === "buy" ? "Buy" : "Sell"} ${a.orders.map((o) => `${Math.abs(o.n)} ${o.ticker}`).join(", ")}`;
}

const MONTH = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
/** The spread as TWS words it. The limit is the model's middle price, so the real one has to be read there. */
export const putOrder = (p: Plan): string => {
  const [y, m, d] = p.expiry.split("-");
  return `BUY 1 ${p.on} ${Number(d)} ${MONTH[Number(m) - 1]} ${y.slice(2)}\n+1 ${p.buy} PUT  −1 ${p.sell} PUT\nLMT about ${p.debit.toFixed(2)}`;
};

/** Whole US$, a loss with its sign in front. */
export const usd = (v: number | null | undefined): string | null => (v == null || !Number.isFinite(v) ? null : `${v < 0 ? "−" : ""}$${Math.abs(Math.round(v)).toLocaleString("en-US")}`);

/** What the reader must know beside the numbers, on the PC and the phone alike. */
export const FUND_NOTE = "Average of six funds, not these three: they started in 2019 to 2022. In the test it came on top of a full book, here it is paid from the account.";
export const PUT_NOTE = "The test bought on Wednesdays only, one trade at a time and without the 1% band. Here you choose the day.";
