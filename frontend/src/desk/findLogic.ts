// The plain rules of the new layout's Find (C32 step 3): four pages made of the seventeen it had, and one list of new trades out of the index
// trades, the stock ideas and the dips. No React here, so `npm test` runs it (tests/findPages.test.ts).
import { dipAt, dipLine, dipPill, type DipRow } from "../tabs/stocks/dipwords.ts";   // the extension lets `npm test` run this file as it is
import { pageAt, type PageOf } from "./bookLogic.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
export type FindId = "ranked" | "index" | "build" | "play";
export const FIND: PageOf<FindId>[] = [
  { id: "ranked", label: "Ranked", say: "Every new trade the hub sees today, in one list, with its picture and its order.", at: "stocks/ideas",
    more: [{ at: "stocks/ideas?v=full", label: "Stock ideas" }, { at: "stocks/bounce", label: "Bounce" }, { at: "stocks/falling", label: "Falling market" }, { at: "stocks/trend", label: "Fund trend" }, { at: "stocks/leaders", label: "Leaders" }, { at: "stocks/screen", label: "Quick screen" }, { at: "stocks/scanner", label: "All scanned" }, { at: "stocks/structurer", label: "All structures" }] },
  { id: "index", label: "Index board", say: "The SPX and RUT trades side by side: which may be opened today, and what stops the others.", at: "index/board",
    more: [{ at: "index/board?v=full", label: "Every structure" }, { at: "index/cal", label: "Calendars" }, { at: "index/detail", label: "Rule cards" }] },
  { id: "build", label: "Build", say: "Say where you expect a price and by when, or build any trade yourself.", at: "model/find", more: [{ at: "model/trade", label: "Modeler" }] },
  { id: "play", label: "Playbook", say: "How each strategy works, when to use it and what its test said.", at: "strategy/how",
    more: [{ at: "strategy/plans", label: "Trade plans" }, { at: "strategy/cards", label: "Flashcards" }, { at: "strategy/compare", label: "Side by side" }, { at: "strategy/fit", label: "What fits today" }, { at: "strategy/out", label: "Looked at, not used" }] },
];
export const findAt = (at: string, v?: string) => pageAt(FIND, at, v);
/** Drawn by the new layout itself; Build and Playbook are the pages they always were. */
export const isFindPage = (at: string, v?: string): boolean => { const p = findAt(at, v); return !!p && p.more == null && (p.page.id === "ranked" || p.page.id === "index"); };

export type Src = "Index" | "Stocks" | "Dips";
/** `ok`: passes. `wait`: something to weigh or to wait for. `no`: fails a rule, or there is nothing today. */
export type Stand = "ok" | "wait" | "no";
export type Idea = { id: string; src: Src; name: string; rest: string; why: string; stand: Stand; tag: { tone: "g" | "a" | "r" | "b" | "n"; text: string }; side: string | null };

const CARD: Record<string, [Stand, Idea["tag"]]> = { pass: ["ok", { tone: "g", text: "Passes" }], wait: ["wait", { tone: "a", text: "Wait" }], fail: ["no", { tone: "r", text: "Fails" }], watch: ["no", { tone: "n", text: "Watch only" }], none: ["no", { tone: "n", text: "None" }] };
const IDEA: Record<string, [Stand, Idea["tag"]]> = { Take: ["ok", { tone: "g", text: "Passes" }], Watch: ["wait", { tone: "a", text: "Look first" }], Held: ["wait", { tone: "b", text: "You hold it" }], Skip: ["no", { tone: "n", text: "No trade" }] };

/** The name of an index trade without its ticker twice: "A14 put BWB". */
export const cardName = (c: J): string => { const s = c.row?.sym ?? String(c.label).match(/\b(SPX|RUT)\b/)?.[1]; return s ? String(c.label).replace(new RegExp(`\\s*(·\\s*)?\\b${s}\\b\\s*(·\\s*)?`), " ").trim() : String(c.label); };
export function indexIdeas(cards: J[]): Idea[] {
  return cards.map((c) => { const [stand, tag] = CARD[c.state] ?? CARD.none, sym = c.row?.sym ?? String(c.label).match(/\b(SPX|RUT)\b/)?.[1];
    return { id: `c:${c.id}`, src: "Index", name: sym ?? cardName(c), rest: sym ? cardName(c) : "", why: c.why ?? "", stand, tag, side: c.row && !c.row.stale && c.row.score != null ? `score ${c.row.score}` : null, order: c.row && !c.row.stale ? -(c.row.score ?? 0) : 0 }; })
    .sort((a, b) => a.order - b.order).map(({ order: _, ...x }) => x as Idea);
}
/** The scan's own order is kept: it puts the best first. `old`: why the scan is too old, then nothing in it passes as of today. */
export function stockIdeas(rows: J[], old: string | null = null): Idea[] {
  return rows.map((r) => { const [stand, tag] = old && r.verdict === "Take" ? ["wait" as const, { tone: "a" as const, text: "Old scan" }] : IDEA[r.verdict] ?? IDEA.Skip, rr = r.best?.rr;
    return { id: `s:${r.ticker}`, src: "Stocks", name: r.ticker, rest: r.best?.name ?? "", why: r.verdict === "Skip" ? r.skip_why ?? "No structure passed" : r.verdict_why?.length ? r.verdict_why.join("; ") : r.state ?? r.signal?.setup ?? "", stand, tag, side: rr != null ? `${Number(rr).toFixed(1)} to 1` : null }; });
}
/** SPY, QQQ and IWM: shares at the next open, or the stricter signal as a spread. Selling one he holds is the Desk's work, not a new trade. */
export function dipIdeas(b: J, now: number): Idea[] {
  const strict: J[] = b?.rows ?? [];
  return ((b?.dips?.rows ?? []) as DipRow[]).map((x) => { const r = dipAt(x, now), fires = strict.find((y) => y.ticker === r.ticker)?.action === "enter", buy = r.status === "ok" && (r.action === "buy" || r.action === "add") && !r.passed;
    return { id: `d:${r.ticker}`, src: "Dips", name: r.ticker, rest: "dip, shares", why: fires ? "The strict signal fires today: a call spread or the double-size shares, not both" : r.status === "ok" ? dipLine(r) : r.why ?? "No answer", stand: buy || fires ? "ok" : r.status === "ok" ? "no" : "wait",
      tag: fires && !buy ? { tone: "g", text: "Fires" } : r.status === "ok" ? dipPill(r) : { tone: "a", text: "Not known" }, side: null }; });
}

export type Shelf = { id: Stand; title: string; rows: Idea[] };
/** One list: what passes, then what needs a look, then the rest with its reason. Inside each the order it came in: index trades, dips (they have an hour), then stocks. */
export function shelves(all: Idea[], src: Src | "All"): Shelf[] {
  const mine = all.filter((x) => src === "All" || x.src === src), T: [Stand, string][] = [["ok", "Passes every rule"], ["wait", "Look first"], ["no", "Not today, and why"]];
  return T.map(([id, title]) => ({ id, title, rows: mine.filter((x) => x.stand === id) })).filter((s) => s.rows.length);
}
/** The page of the list that holds `on`, cut so that headings and rows fit `height`. */
export function pagesOf(ss: Shelf[], height: number, row = 47, head = 27): Shelf[][] {
  const out: Shelf[][] = [[]]; let left = height;
  for (const s of ss) { let cur: Shelf | null = null;
    for (const r of s.rows) {
      const need = row + (cur ? 0 : head);
      if (left < need && out[out.length - 1].length) { out.push([]); left = height; cur = null; }
      if (!cur) { cur = { ...s, rows: [] }; out[out.length - 1].push(cur); left -= head; }
      cur.rows.push(r); left -= row;
    } }
  return out;
}

export type GateRow = { name: string; mark: string; tone: string; value: string; tip: string };
/** What stops an index trade first, then what is weak or unknown, then what is fine. FLY's own numbered filters have no names, so they are one line. */
export function gateRows(gates: J[]): GateRow[] {
  const fly = gates.filter((x) => /^filter \d+$/.test(x.name)), rest = gates.filter((x) => !fly.includes(x)), ok = fly.filter((x) => x.ok === true).length;
  const all: J[] = [...rest, ...(fly.length ? [{ name: "FLY filters", ok: ok === fly.length, value: `${ok} of ${fly.length}`, rule: "How many of FLY's own filters it passes" }] : [])];
  const rank = (x: J) => (x.ok === false ? 0 : x.ok === true ? 3 : x.warn ? 1 : 2);
  return all.sort((a, b) => rank(a) - rank(b)).map((x) => { const k = rank(x);
    return { name: x.name, mark: ["✕", "!", "?", "✓"][k], tone: ["dn", "wa", "muted", "up"][k], value: typeof x.value === "number" ? x.value.toLocaleString("en-US", { maximumFractionDigits: 2 }) : x.value != null && x.value !== true && x.value !== false ? String(x.value) : k === 2 ? "no data" : "", tip: [x.name, x.rule].filter(Boolean).join(": ") }; });
}

/** A small picture of a trade: expiry and today, on one scale, as SVG paths in a box of `w` by `h`. */
export function sketch(levels: number[], expiry: number[], today: number[] | null, spot: number, view: number[] | null, w: number, h: number): { exp: string; now: string | null; zero: number; at: number | null; up: string } | null {
  const lo = view?.[0] ?? levels[0], hi = view?.[1] ?? levels[levels.length - 1], i = levels.flatMap((x, k) => (x >= lo && x <= hi ? [k] : []));
  if (i.length < 2 || !(hi > lo)) return null;
  const ys = i.flatMap((k) => [expiry[k], ...(today ? [today[k]] : [])]), top = Math.max(0, ...ys), low = Math.min(0, ...ys), span = top - low || 1;
  const X = (x: number) => (w * (x - lo)) / (hi - lo), Y = (y: number) => 4 + ((h - 8) * (top - y)) / span, line = (v: number[]) => i.map((k, n) => `${n ? "L" : "M"}${X(levels[k]).toFixed(1)},${Y(v[k]).toFixed(1)}`).join(" ");
  const exp = line(expiry), z = Y(0);
  return { exp, now: today ? line(today) : null, zero: z, at: spot >= lo && spot <= hi ? X(spot) : null, up: `${exp} L${X(levels[i[i.length - 1]]).toFixed(1)},${z.toFixed(1)} L${X(levels[i[0]]).toFixed(1)},${z.toFixed(1)} Z` };
}
