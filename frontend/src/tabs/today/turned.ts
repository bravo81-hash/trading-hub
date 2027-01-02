// The "Market turned" list (C37, 2 Jan 2027, Bhavik: "how can app help me make that switch to manage or close the existing trades"). What the hub's
// answer (api/risk/switch) becomes in the lists and on the page. No React here, so `npm test` runs it, and the phone uses the same functions.
import type { HedgeAsk } from "../risk/trades/hedgeStage";
import type { Item, Tone } from "./list";

export type Step = "calm" | "caution" | "turned" | "back" | "unknown";
export type Signal = { id: string; name: string; state: "g" | "a" | "r"; value: number; line: number; calm?: number; text: string; basis: string };
export type TurnRow = { id: string | null; key: string | null; name: string; account: string | null; underlying: string; kind: string; shape?: string | null; pnl: number | null; dte: number | null; label: string; why: string | null; group?: string };
export type HedgeRow = { account: string; smsf: boolean; tool: "MES" | "SH"; long: number; have: number; want: number; n: number | null; usd: number | null; need: number | null; excess: number | null; /** How many the free money allows, and their size. null: not known. */ fits?: number | null; fits_usd?: number | null; off: boolean; why: string | null };
export type Choice = { id: string; name: string; tone: "g" | "a" | "r" | "n"; text: string; suggested?: boolean; at: string | null };
export type TurnData = {
  switch: { step: Step; label: string; do: string; why: string | null; since: string | null; was?: Step | null; day: string | null; new: boolean; signals: Signal[] | null; soon: { step: Step; label: string; curve: number; crosses: boolean } | null };
  choices: Choice[];
  book: { status: string; why?: string; demo?: boolean; as_of?: string | null; groups?: { id: string; title: string; say: string; rows: TurnRow[] }[]; look?: TurnRow[]; /** Nothing fired, but not every rule could be checked. */ unread?: TurnRow[]; leave?: TurnRow[]; hedge?: { status: string; why?: string; rows: HedgeRow[] } };
};

export const STEPS: { id: Step; label: string; say: string; tone: Tone }[] = [
  { id: "calm", label: "Calm", say: "Trade as usual", tone: "g" }, { id: "caution", label: "Caution", say: "Tents out at 0.95", tone: "a" },
  { id: "turned", label: "Turned", say: "Close, then hedge half", tone: "r" }, { id: "back", label: "Back on", say: "Hedge off", tone: "g" }];

/** Only the account he is looking at. A stock held in two accounts is in both. */
export function mine(d: TurnData, account: string) {
  const here = (r: { account: string | null }) => account === "All" || !r.account || r.account.split(", ").includes(account), b = d.book;
  const unread = (b.unread ?? []).filter(here), groups = (b.groups ?? []).map((g) => ({ ...g, rows: g.rows.filter(here), unread: unread.filter((r) => r.group === g.id).length })), hedge = (b.hedge?.rows ?? []).filter(here);
  return { groups, n: groups.reduce((s, g) => s + g.rows.length, 0), look: (b.look ?? []).filter(here), unread, leave: (b.leave ?? []).filter(here), hedge };
}

/** What is left to do about the hedge in this step: put it on, take it off, or nothing. */
export const hedgeDue = (step: Step, rows: HedgeRow[]) => rows.filter((r) => (step === "turned" ? r.n == null || r.n > 0 : step === "back" && r.off));

/** Its row in Today. Nothing while the market is calm. His to do once a day, and only when the step is new or something has to be closed or hedged. */
export function turnItem(d: TurnData | null, account: string, seen: ReadonlySet<string>): Item | null {
  const s = d?.switch;
  if (!d || !s || s.step === "calm") return null;
  const at = "today/turn";
  if (s.step === "unknown") return { at, label: "Did the market turn?", state: "info", why: `Not known: ${s.why ?? "a reading is missing"}`, pill: { tone: "n", text: "Unknown" } };
  const m = mine(d, account), due = hedgeDue(s.step, m.hedge).length, todo = s.new || m.n > 0 || due > 0;
  const bits = [d.book.status !== "ok" ? "Your trades can't be read now" : m.n ? `${m.n} trade${m.n > 1 ? "s" : ""} to close` : s.step === "back" || m.unread.length ? "" : "Nothing to close", m.unread.length ? `${m.unread.length} not checked` : "", due ? (s.step === "back" ? "take the hedge off" : "then the hedge") : ""].filter(Boolean);
  const step = STEPS.find((x) => x.id === s.step)!;
  return { at, label: s.step === "turned" ? "The market turned" : s.step === "caution" ? "Market caution" : "Market back on", state: !todo ? "info" : seen.has(at) ? "done" : "todo", why: bits.join(", ") || "The 200-day light went off", pill: { tone: step.tone, text: s.new ? "New" : step.label } };
}

/** The close list cut to `rows` lines, first things first. */
export function cut<T extends { rows: unknown[] }>(groups: T[], rows: number): { groups: T[]; hidden: number } {
  let left = Math.max(1, rows), hidden = 0;
  const out = groups.map((g) => { const keep = g.rows.slice(0, left); left -= keep.length; hidden += g.rows.length - keep.length; return { ...g, rows: keep }; });
  return { groups: out, hidden };
}

/** Where a reading sits on its own scale, 0 to 100, and where its lines are. */
export function meter(s: Signal): { at: number; lines: { at: number; text: string }[]; low: "r" | "g" } {
  const clip = (x: number) => Math.min(98, Math.max(2, x));
  if (s.id === "curve") { const f = (v: number) => clip((100 * (v - 0.8)) / 0.25); return { at: f(s.value), lines: [...(s.calm != null ? [{ at: f(s.calm), text: s.calm.toFixed(2) }] : []), { at: f(s.line), text: s.line.toFixed(2) }], low: "g" }; }
  return { at: clip(50 + 5 * (100 * (s.value / s.line - 1))), lines: [{ at: 50, text: s.id === "fast" ? "50-day" : "200-day" }], low: "r" };      // 10% either side of the average
}

const usd = (x: number) => `$${Math.abs(Math.round(x)).toLocaleString("en-US")}`;
/** One account's hedge in a sentence, and whether a ticket makes sense now. */
export function hedgeSay(step: Step, r: HedgeRow): { text: string; tone: Tone; go: boolean } {
  if (r.why || r.n == null) return { text: `Can't be sized: ${r.why ?? "a reading is missing"}`, tone: "a", go: false };
  if (r.off && step === "back") return { text: `Take the hedge off today: about ${usd(r.have)} of it is on`, tone: "b", go: false };
  const have = r.have > 0 ? `, ${usd(r.have)} hedged already` : "";
  if (r.n <= 0) return { text: r.long > 0 ? `Long ${usd(r.long)}${have}. Enough, nothing to add` : "Not long any more, so no hedge", tone: "g", go: false };
  const size = r.tool === "MES" ? `short ${r.n} MES` : `about ${usd(r.usd ?? 0)} of SH`, short = r.fits != null && r.fits < r.n;
  const text = `Still long ${usd(r.long)}${have}. Half: ${size}${r.need != null && !(r.smsf && short) ? `, ${r.smsf ? "costs" : "holds back"} ${usd(r.need)}` : ""}`;
  const blind = r.fits == null, less = blind ? ". Free money not known, so the size isn't checked" : !short ? "" : `. Free: ${usd(r.excess ?? 0)}, ${r.fits! > 0 ? `so the ticket is for ${r.tool === "MES" ? `${r.fits} MES` : usd(r.fits_usd ?? 0)}` : "too little for a ticket. Close first, then look again"}`;
  return step === "turned" ? { text: text + less, tone: short || blind ? "a" : "n", go: !short || r.fits! > 0 } : { text: `Not yet. If it turns: ${size}`, tone: "n", go: false };
}
/** The ticket it starts: half of what is still long, or as much of it as the free money allows. He can change the size on the ticket. */
export function hedgeAsk(r: HedgeRow): HedgeAsk | null {
  const cut = r.fits != null && r.n != null && r.fits < r.n, n = cut ? r.fits! : r.n ?? 0, usd = cut ? r.fits_usd : r.usd;
  return n <= 0 ? null : r.tool === "MES" ? { source: "hedge", symbol: "MES", side: -1, n, name: "Hedge: MES short" } : usd ? { source: "hedge", symbol: "SH", side: 1, n: 0, usd, name: "Hedge: SH shares" } : null;
}
