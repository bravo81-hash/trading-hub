// What an index dip asks for, in words (G30, 25 Dec 2026). Used by the Bounce page and Today's list. No React here, so `npm test` runs it.
export type DipAction = "buy" | "add" | "sell" | "hold" | "none";
export type Due = { et: string; mel: string; iso: string };
export type DipAccount = { name: string; n: number | null; usd: number | null; why: string | null };
export type DipTest = { key: string; label: string; value: number | null; limit: number | null; pass: boolean };
export type DipTrade = { signal: string; buy_day: string | null; buy: number | null; day: number; days_left: number; move_pct: number | null; why?: string };
export type DipRow = {
  ticker: string; status: "ok" | "old" | "missing"; why?: string; as_of?: string; action: DipAction | null; price?: number; due?: Due; passed?: boolean;
  strict?: boolean; size_pct?: number; total_pct?: number; half?: boolean; tests?: DipTest[]; accounts?: DipAccount[]; trade?: DipTrade | null;
  if_closed_now?: { action: DipAction; price: number; rsi2: number | null } | null;
  history?: { buy: string; sell: string; days: number; why: string; strict: boolean; pct: number }[];
  stats?: { n: number; win_pct: number | null; avg_pct: number | null; from: string | null };
  chart?: { t: string[]; c: number[]; sma200: (number | null)[]; sma50: (number | null)[]; rsi2: (number | null)[]; buys: [string, number][]; adds: [string, number][]; sells: [string, number][] };
};
export type Dips = { status: string; rows: DipRow[]; size: { size_pct: number; strict_pct: number; half: boolean }; evidence: string; buy: string[]; sell: string[]; due: Due | null; passed: boolean | null; orders_pct?: number; after_pct?: number };
type Tone = "g" | "r" | "a" | "b" | "n";

const ORDER = new Set(["buy", "add", "sell"]);
/** Orders still in time, at `at`, for the open they are meant for. */
export const dipsDue = (b: { dips?: Dips } | null | undefined, at = Date.now()): DipRow[] =>
  (b?.dips?.rows ?? []).map((r) => dipAt(r, at)).filter((r) => r.status === "ok" && ORDER.has(r.action ?? "") && !r.passed);

/** How much of each account all the dips take once the orders are filled. Over 100% means borrowing. */
export function dipLoad(d: Pick<Dips, "after_pct">): { text: string; over: boolean } | null {
  return d.after_pct ? { text: `all dips together ${Math.round(d.after_pct)}% of the account${d.after_pct > 100 ? ": borrowed money" : ""}`, over: d.after_pct > 100 } : null;
}

const SESSION_MS = 6.5 * 3600e3;
/** The answer as it stands at `at`. The page may stay open, and the phone may read a copy, hours later: an order whose open has passed is history, and once
 *  that day has closed too (`over`) the hub has a newer answer that isn't on this screen. */
export function dipAt(r: DipRow, at: number): DipRow & { over: boolean } {
  const open = Date.parse(r.due?.iso ?? "");
  return { ...r, passed: !!r.passed || at >= open, over: !Number.isNaN(open) && at >= open + SESSION_MS };
}

/** "Tue 29 Dec 01:30": the open in Melbourne. */
export const opensAt = (d?: Due | null) => (d?.mel ?? "").replace(/ MEL$/, "") || "—";

/** The word on the card. After the open the order is history: the test filled there. */
export function dipPill(r: DipRow): { tone: Tone; text: string } {
  const p = !!r.passed;
  switch (r.action) {
    case "buy": return p ? { tone: "b", text: "Bought at the open" } : { tone: "g", text: "Buy" };
    case "add": return p ? { tone: "b", text: "Second half bought" } : { tone: "g", text: "Buy second half" };
    case "sell": return p ? { tone: "n", text: "Sold at the open" } : { tone: "a", text: "Sell" };
    case "hold": return { tone: "b", text: "Holding" };
    case "none": return { tone: "n", text: "No dip" };
    default: return { tone: "a", text: "No answer" };
  }
}

/** The one sentence under the name: what to do, or what it is waiting for. */
export function dipLine(r: DipRow): string {
  const t = r.trade, open = opensAt(r.due), p = !!r.passed;
  if (r.action === "buy") return p ? "The test bought at the open that has passed. If you missed it, leave this one." : `Market order to buy, before ${open} your time.`;
  if (r.action === "add") return p ? "The stricter signal fired and the test bought its second half at the open that has passed." : `The stricter signal fired too. Buy the same again before ${open} your time.`;
  if (r.action === "sell") return `${t?.why === "rsi" ? "RSI(2) closed above 70" : "Ten trading days are up"}. ${p ? "The test sold at the open that has passed: if you still hold it, sell." : `Sell all of it with a market order before ${open} your time.`}`;
  if (r.action === "hold") return `Nothing to do. Sell after RSI(2) closes above 70, or in ${t?.days_left} trading day${t?.days_left === 1 ? "" : "s"}.`;
  const no = (r.tests ?? []).filter((x) => !x.pass).map((x) => x.key);
  if (no.includes("trend")) return "Below its 200-day average, so dips are off for now.";
  if (no.includes("rising50")) return "Its 50-day average is falling, so dips are off for now.";
  return "In an uptrend. Waiting for a close with RSI(2) below 10.";
}
