// The new layout on the phone (C32, 30 Dec 2026): what Desk lists, what hold, roll and close compare, and the clock on top. Plain logic,
// tested in tests/phoneDesk.test.ts. Everything comes from the hub's copy: what isn't in it is said, never guessed.
import type { J } from "../data";
import { et, session } from "../asof.ts";
import { dipLine, dipPill } from "../../tabs/stocks/dipwords.ts";
import { interp } from "../../desk/logic.ts";
import { due, type Todo } from "../todo.ts";
import { turnItem } from "../../tabs/today/turned.ts";

const arr = (x: unknown): J[] => (Array.isArray(x) ? x : []);
const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);

export type Layout = "old" | "new";
export const LAYOUT = "hubPhone.layout";
/** The first layout opens until he picks the other, as on the PC. */
export const layoutOf = (saved: string | null): Layout => (saved === "new" ? "new" : "old");

export type Tone = "r" | "a" | "g" | "b" | "n";
export type Line = { id: string; kind: "trade" | "stock" | "card" | "dip" | "alerts" | "expiring" | "turn"; name: string; rest: string; why: string; tag: { tone: Tone; text: string }; pnl?: number | null; ref?: J };
export type Group = { id: string; title: string; rows: Line[] };

const first = (s: unknown) => String(s ?? "").split(/(?<=[a-z0-9)%])\. /)[0].replace(/\.$/, "");
/** "SPX" and "A14 · Main": the ticker first, as on the PC's Desk. */
export const nameOf = (t: J) => ({ name: String(t.underlying ?? "Trade"), rest: [t.strategy || t.whole?.name || "trade", t.account].filter(Boolean).join(" · ") });
const toneOf = (t: J): Tone => { const x = t.do?.tone; return x === "r" || x === "a" || x === "g" || x === "b" ? x : due(t) ? "r" : "n"; };
export const tradeLine = (t: J): Line => ({ id: t.id, kind: "trade", ...nameOf(t), why: first(t.do?.why ?? t.plan?.why ?? "No plan in this copy"), tag: { tone: due(t) || t.do ? toneOf(t) : "n", text: t.do?.label ?? t.plan?.label ?? "No plan" }, pnl: t.pnl_now ?? null, ref: t });

/** "Exit: below 50 & 200" is a word to act on and its reason. */
function stockLine(x: Todo): Line {
  const m = x.label.match(/^(Exit|Review|Hold|Watch): (.+)$/), act = x.tone === "act";
  const why = m ? [m[2][0].toUpperCase() + m[2].slice(1), x.why !== m[2] ? x.why : ""].filter(Boolean).join(", ") : x.why;
  return { id: x.id, kind: "stock", name: x.id, rest: "stock you hold", why: first(why), tag: { tone: act ? (m?.[1] === "Exit" || !m ? "r" : "a") : "n", text: act ? m?.[1] ?? x.label : "Look" }, ref: x.ref };
}
/** A plan that says act, or the stock board's own "roll" or "close" (which has no plan card). */
export const acts = (t: J): boolean => due(t) || (!t.plan?.label && (t.do?.rank ?? 9) <= 1 && (t.do?.tone === "r" || t.do?.tone === "a"));

const PASS = new Set(["ok", "pass", "go"]);
/** What needs him, in the PC's groups: close, roll or decide; new trades that pass; only a look. */
export function needs(d: J, list: Todo[], alertsMet: number): Group[] {
  const act: Line[] = [], look: Line[] = [], fresh: Line[] = [];
  for (const x of list) {
    if (x.kind === "trade") { const l = tradeLine(x.ref); (due(x.ref) ? act : look).push(due(x.ref) ? l : { ...l, tag: { tone: "n", text: "Flagged" } }); }
    else if (x.kind === "stock") (x.tone === "act" ? act : look).push(stockLine(x));
    else { const p = dipPill(x.ref); (x.ref.action === "sell" ? act : fresh).push({ id: x.id, kind: "dip", name: x.id, rest: "index dip", why: first(dipLine(x.ref)), tag: { tone: x.ref.action === "sell" ? "a" : "b", text: p.text }, ref: x.ref }); }
  }
  for (const c of arr(d?.decision?.cards)) if (PASS.has(String(c.state)))
    fresh.push({ id: String(c.id), kind: "card", ...cardName(c), why: [c.size, first(c.why)].filter(Boolean).join(", "), tag: { tone: "b", text: "Open" }, ref: c });
  if (alertsMet) act.unshift({ id: "alerts", kind: "alerts", name: alertsMet > 1 ? `${alertsMet} of your alerts` : "One of your alerts", rest: "", why: "Came true, as the hub saw it", tag: { tone: "a", text: "Alert" } });
  const soon = arr(d?.risk?.expiring).length;
  if (soon) look.push({ id: "expiring", kind: "expiring", name: `${soon} option${soon > 1 ? "s" : ""}`, rest: `expire${soon > 1 ? "" : "s"} within 7 days`, why: arr(d.risk.expiring).slice(0, 3).map((x) => `${x.underlying} ${x.strike}${x.right}`).join(", "), tag: { tone: "a", text: "Look" } });
  const t = turnItem(d?.turn?.switch ? (d.turn as never) : null, "All", new Set()), turn: Line[] = t ? [{ id: "turn", kind: "turn", name: t.label, rest: "", why: first(t.why), tag: t.pill! }] : [];
  return [{ id: "market", title: "The market", rows: turn }, { id: "due", title: "Close, roll or decide", rows: act }, { id: "new", title: "New trades that pass", rows: fresh }, { id: "look", title: "Only a look", rows: look }].filter((g) => g.rows.length);
}
/** "Put BWB · SPX" reads ticker first; a card without one keeps its name. */
export function cardName(c: J): { name: string; rest: string } {
  const m = String(c.label ?? c.id).match(/^(.*?) · ([A-Z]{2,5})$/) , w = String(c.what ?? "").match(/^([A-Z]{2,5}) /);
  return m ? { name: m[2], rest: m[1] } : w ? { name: w[1], rest: String(c.label ?? c.id) } : { name: String(c.label ?? c.id), rest: "" };
}

/** Rows cut into screens that fit: a page never ends on a heading, and a group that runs on repeats its heading. */
export function pages(gs: Group[], height: number, row = 54, head = 24): Group[][] {
  const out: Group[][] = [[]];
  let left = height;
  for (const g of gs) for (const [i, r] of g.rows.entries()) {
    let page = out[out.length - 1], cur = page[page.length - 1], need = row + (i === 0 || cur?.id !== g.id ? head : 0);
    if (need > left && page.length) { out.push([]); page = out[out.length - 1]; cur = undefined as never; left = height; need = row + head; }
    if (cur?.id === g.id) cur.rows.push(r); else page.push({ ...g, rows: [r] });
    left -= need;
  }
  return out;
}

export type Choice = { id: "hold" | "roll" | "close"; label: string; cash: number | null; flat: number | null; down: number | null; ends: string | null; name?: string };
const MULT = 100;
/** Hold, roll and close side by side, from the hub's copy: hold is the graph's last line, close is every option at its middle price, and a
 *  roll is there only when the hub worked one out ahead. `ends` null: today. */
export function choices(t: J): Choice[] {
  const levels: number[] = arr(t.levels) as unknown as number[], last = arr(t.steps)[arr(t.steps).length - 1], spot = t.spot;
  const at = (xs: number[], ys: unknown, m: number) => (isNum(spot) && Array.isArray(ys) && ys.every(isNum) ? interp(xs, ys as number[], spot * m) : null);
  const legs = arr(t.legs), priced = legs.length > 0 && !t.unquoted && legs.every((l) => isNum(l.mid)), pnl = isNum(t.pnl_now) && !t.unquoted ? t.pnl_now : null;
  const out: Choice[] = [{ id: "hold", label: "Hold", cash: 0, flat: at(levels, last?.ys, 1), down: at(levels, last?.ys, 0.93), ends: t.whole?.first ?? t.first_exp ?? legs.map((l) => String(l.expiry)).sort()[0] ?? null }];
  const i = rollOf(t);
  if (i) { const xs = arr(t.ideas.levels) as unknown as number[]; out.push({ id: "roll", label: "Roll", name: i.name, cash: isNum(i.net) ? i.net : null, flat: at(xs, i.after?.ys, 1), down: at(xs, i.after?.ys, 0.93), ends: arr(i.legs).filter((l) => l.qty < 0).map((l) => String(l.expiry)).sort()[0] ?? null }); }
  out.push({ id: "close", label: "Close", cash: priced ? legs.reduce((s, l) => s + l.qty * l.mid * MULT, 0) : null, flat: pnl, down: pnl, ends: null });
  return out;
}
/** The change that moves it to a later date, when the hub worked one out. */
export const rollOf = (t: J): J | null => arr(t.ideas?.ideas).find((i) => new Set(arr(i.legs).map((l) => String(l.expiry))).size > 1 && arr(i.legs).some((l) => l.qty > 0) && arr(i.legs).some((l) => l.qty < 0)) ?? null;

/** What the clock says: the hub's own word wins while its copy is new, because the phone knows no early closes. */
export function clock(d: J, now: number): { text: string; hot: boolean } {
  const n = et(now), s = session(d, now), age = now - Date.parse(d?.built ?? ""), hub = age < 45 * 60_000 ? d?.hub?.session : null;
  if (!s.open || arr(d?.pnl?.calendar?.closed).includes(n.day as never) || hub === "closed" || hub === "post") return { text: s.open || n.min >= 960 || n.wd % 6 === 0 ? "Market closed" : "Before the open", hot: false };
  const left = 960 - n.min, last = left <= 90;
  if (hub === "last_hour" && !last) return { text: "The last hour, early close", hot: true };
  return { text: left < 91 ? `${left} min to the close` : `${Math.floor(left / 60)} h ${String(left % 60).padStart(2, "0")} to the close`, hot: last };
}

/** The verdict on top. From an old copy it is only what the hub said then, so it never shows green. */
export function verdict(d: J, old: boolean): { tone: "g" | "a" | "r" | "n"; text: string } {
  const v = d?.decision?.verdict ?? {};
  if (!v.label) return { tone: "n", text: "No verdict in this copy" };
  const tone = v.tone === "g" || v.tone === "a" || v.tone === "r" ? v.tone : "n", text = tone === "g" ? "OK to trade" : String(v.label).split(" · ")[0];
  return old ? { tone: "n", text: `Then: ${text}` } : { tone, text };
}
