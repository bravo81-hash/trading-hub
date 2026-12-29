// The plain logic behind Send to Stage: limits, when Send is allowed, and how legs split into combos. No React here, so
// `npm test` can run it (tests/stage.test.ts).

import type { Impact } from "./bookImpact";

export type Leg = { qty: number; right: string; strike: number; expiry: string; tradingClass?: string; mid?: number | null; /** a future or shares, not an option (source "hedge") */ sec?: "FUT" | "STK"; /** a roll's new leg: the hub refuses it when it would close part of another trade */ opens?: boolean };
export type Combo = { name: string; legs: Leg[] };
type Quote = { bid?: number | null; ask?: number | null; mid?: number | null };
/** What POST /api/stage/check says about a ticket before it is made. `legs` are in the ticket's leg order. */
export type StageCheck = {
  block: string | null;
  warning: { level: string; text: string } | null;
  cash?: { level: "ok" | "short" | "unknown"; text: string } | null;   // the cash behind a lone short put
  prices: { source: "tws" | "yahoo" | "demo" | "marks" | "none"; ts: string | null; text: string; legs: Quote[]; weak: string[] };
  lines: CheckLine[];   // what the hub checked, in reading order (ticket_checks.py)
  nav: number | null;   // this account's own net value in US$, or null: never another account's
  /** What the account and one lot of this trade lose or gain, % of NAV, on a fall and a rise ([one] for a bad result): against the limits in force and the ones he tries. */
  fits?: { key: string; name: string; limit: number | null; trial: number | null; base: number[] | null; lot: number[] | null; how: string | null; why: string | null; /** lots his shares cover */ lots?: number | null; /** holdings that aren't in it */ left?: number }[];
  /** What one lot can lose by its own legs, each order on its own, in US$: `open` when nothing caps it, `usd` null when a leg has no price. */
  worst?: { usd: number | null; open: boolean; orders: number } | null;
  impact?: Impact | null;   // the whole book before this order and what one lot adds
  room?: { name: string; used: number | null; cap: number; waiting?: number[] }[];   // your worst-case caps, % of NAV: open now plus the tickets in `waiting`
};
/** One line of the list beside Send. `info`: a fact to weigh, no rule behind it. */
export type CheckLine = { id: string; label: string; state: "ok" | "warn" | "stop" | "missing" | "info"; text: string };

/** Shares or a future: a price to buy or sell at, not a debit or credit. */
export const plain = (legs: { sec?: string }[]) => legs.some((l) => l.sec);
/** Such a price as the ticket wants it: + to buy, − to sell. */
export const signedLimit = (s: string, legs: { qty: number; sec?: string }[]): string => { const v = parseLimit(s); return !plain(legs) || v == null ? s : String(Math.sign(legs[0].qty) * Math.abs(v)); };
const debit = (x: number) => (x === 0 ? "even" : `${Math.abs(x).toFixed(2)} ${x > 0 ? "debit" : "credit"}`);

/** Where the typed limit sits in the market: between the mid and the price he would get right now, or outside both sides.
 *  A leg without a bid and an ask means it can't be compared, and says so. */
export function limitLine(combos: Combo[], limits: string[], check: StageCheck): CheckLine {
  const line = (state: CheckLine["state"], text: string): CheckLine => ({ id: "limit", label: "Your limit", state, text });
  const n = combos.reduce((s, c) => s + c.legs.length, 0), q = check.prices.legs;
  if (q.length !== n) return line("missing", "can't be compared: the hub has no quotes for these legs");
  let at = 0;
  const parts: { state: CheckLine["state"]; text: string }[] = combos.map((c, i) => {
    const legs = c.legs.map((l, k) => ({ qty: l.qty, ...q[at + k] })), who = combos.length > 1 ? `${c.name}: ` : "", L = parseLimit(limits[i]), cr = plain(c.legs) ? (x: number) => Math.abs(x).toFixed(2) : debit;
    at += c.legs.length;
    if (L == null) return { state: "missing" as const, text: `${who}no limit typed` };
    if (legs.some((l) => l.bid == null || l.ask == null)) return { state: "missing" as const, text: `${who}can't be compared: a leg has no bid and ask` };
    const sum = (f: (l: (typeof legs)[number]) => number) => Math.round(legs.reduce((s, l) => s + l.qty * f(l), 0) * 100) / 100;
    const now = sum((l) => (l.qty > 0 ? l.ask! : l.bid!)), best = sum((l) => (l.qty > 0 ? l.bid! : l.ask!)), mid = Math.round(((now + best) / 2) * 100) / 100;
    if (L > now + 0.005) return { state: "warn" as const, text: `${who}${cr(L)} is worse than the market: it would fill at once at about ${cr(now)}` };
    if (L < best - 0.005) return { state: "warn" as const, text: `${who}${cr(L)} is better than anyone offers (${cr(best)}): it will not fill` };
    return { state: "ok" as const, text: `${who}${cr(L)}; the mid is ${cr(mid)}, filling right now ${plain(c.legs) ? "is" : "costs"} ${cr(now)}` };
  });
  const worst = parts.some((p) => p.state === "warn") ? "warn" : parts.some((p) => p.state === "missing") ? "missing" : "ok";
  return line(worst, parts.map((p) => p.text).join(" · "));
}

/** A target order that stands until it fills: `usd` is what the whole trade would have made at `limit`, `now` the mid of the legs. */
export type Standing = { limit: number; usd: number | null };
/** What the whole trade makes when the closing order fills at `limit` instead of at the target's own price. */
export const standingUsd = (s: Standing, limit: number | null) => (s.usd == null || limit == null ? null : s.usd + 100 * (s.limit - limit));

/** The limit of a target order: what the trade ends at, and whether the price is there already. It is meant to sit away from the market. */
export function standLine(s: Standing, combo: Combo, limit: string | undefined, check: StageCheck): CheckLine {
  const line = (state: CheckLine["state"], text: string): CheckLine => ({ id: "limit", label: "Your target", state, text });
  const L = parseLimit(limit), q = check.prices.legs, usd = standingUsd(s, L);
  if (L == null) return line("missing", "no limit typed");
  const now = net(combo.legs.map((l, i) => ({ qty: l.qty, mid: q.length === combo.legs.length ? q[i].mid : l.mid })));
  const ends = usd == null ? "what the trade would then have made is not known" : `the whole trade then ends at about ${usd < 0 ? "−" : "+"}$${Math.abs(Math.round(usd)).toLocaleString("en-US")}, commissions in`;
  if (usd != null && usd <= 0) return line("warn", `${debit(L)}: ${ends}. That is a loss, not a target`);
  if (now == null) return line("missing", `${debit(L)}: ${ends}. A leg has no price, so the hub can't see how far away it is`);
  if (L >= now) return line("warn", `${debit(L)} is where it trades now (${debit(now)}): it would fill at once`);
  return line("ok", `${debit(L)}: ${ends}. It trades at ${debit(now)} now`);
}

/** What can be lost, in dollars (the larger of the page's figure and the hub's own from the legs, `own`, where orders that can fill alone add up), as a share of this account, and against the worst-case caps he set (Risk > Limits). */
export function sizeLine(maxLoss: number | null | undefined, lots: number, nav: number | null | undefined, room: StageCheck["room"] = [], own?: StageCheck["worst"]): CheckLine {
  const line = (state: CheckLine["state"], text: string): CheckLine => ({ id: "size", label: "Size", state, text });
  if (own?.open) return line("warn", own.orders > 1 ? "nothing caps the loss if one of these orders fills without the other" : "nothing caps what this trade can lose");
  if (own && own.usd == null) return line("missing", "a leg has no price or can't be read, so the largest loss is not known");
  if (own?.usd != null) maxLoss = Math.max(own.usd, Math.abs(maxLoss ?? 0));
  if (maxLoss == null || !Number.isFinite(maxLoss)) return line("missing", "the largest loss is not known for this trade");
  const all = Math.abs(maxLoss) * lots, usd = `$${Math.round(all).toLocaleString("en-US")}`, n = `${lots} lot${lots > 1 ? "s" : ""}${own && own.orders > 1 ? `, its ${own.orders} orders added up` : ""}`;
  if (nav == null || !(nav > 0)) return line("missing", `at most ${usd} can be lost on ${n}; the account's value has not been read, so no share of it`);
  const pct = (100 * all) / nav, head = `at most ${usd} can be lost on ${n}, ${pct.toFixed(1)}% of this account`;
  if (!room.length) return line("info", `${head}. You have no cap set for it`);
  const over = room.find((r) => r.used != null && r.used + pct > r.cap), blind = room.find((r) => r.used == null);
  const withIt = (r: { waiting?: number[] }) => `With it${r.waiting?.length ? ` and ticket${r.waiting.length > 1 ? "s" : ""} ${r.waiting.map((i) => `#${i}`).join(", ")}` : ""}`;
  if (over) return line("warn", `${head}. ${withIt(over)}, ${over.name} at their worst add to ${(over.used! + pct).toFixed(1)}%, over your ${over.cap}% cap`);
  if (blind) return line("missing", `${head}. Your ${blind.cap}% cap on ${blind.name} can't be checked: one of them has no worst case`);
  const near = room.reduce((a, b) => (b.cap - b.used! < a.cap - a.used! ? b : a));
  return line("ok", `${head}. ${withIt(near)}, ${near.name} at their worst add to ${(near.used! + pct).toFixed(1)}% of your ${near.cap}% cap`);
}

/** This many lots against the limits for one trade, a bad day and a crash (Book > Limits), and how many would fit. Over a limit in
 *  force is a warning; over one he is only trying is told, never warned about. Null when he has neither. */
export function fitLine(fits: StageCheck["fits"], lots: number): CheckLine | null {
  if (!fits?.length) return null;
  const line = (state: CheckLine["state"], text: string): CheckLine => ({ id: "fits", label: "Your limits", state, text });
  type Fit = NonNullable<StageCheck["fits"]>[number];
  const naked = (f: Fit) => f.lots != null && lots > f.lots;      // his shares cover only so many: past that nothing caps it
  const cost = (f: Fit, n: number) => Math.max(0, ...f.base!.map((b, i) => -(b + n * f.lot![i])));
  const most = (f: Fit, lim: number) => { let n = 0; while (n < Math.min(50, f.lots ?? 50) && cost(f, n + 1) <= lim + 0.05) n += 1; return n; };
  const known = fits.filter((f) => f.base && f.lot && !naked(f)), real = known.filter((f) => f.limit != null), blind = fits.filter((f) => f.limit != null && !known.includes(f));
  const say = (f: Fit) => `${f.name} ${f.key === "trade" ? "costs" : "would cost the account"} ${cost(f, lots).toFixed(1)}%`;
  const over = real.filter((f) => cost(f, lots) > f.limit! + 0.05), how = known.find((f) => f.key !== "trade" && f.how)?.how, out = known.find((f) => f.left)?.left, note = (how ? ` For a big move ${how}.` : "") + (out ? ` ${out} holding${out > 1 ? "s aren't" : " isn't"} counted: the hub has no US$ figure.` : "");
  const fit = (fs: Fit[], lim: (f: Fit) => number) => Math.min(...fs.map((f) => most(f, lim(f)))), lotsOf = (n: number) => (n === 0 ? "no lot fits" : n >= 50 ? "50 lots or more fit" : `${n} lot${n > 1 ? "s" : ""} fit${n > 1 ? "" : "s"}`);
  const tried = known.filter((f) => f.trial != null && f.trial !== f.limit), tryOver = tried.filter((f) => cost(f, lots) > f.trial! + 0.05);
  const trial = tried.length ? ` The values you are trying: ${tryOver.length ? `over ${tryOver.map((f) => `${f.trial}% for ${f.name}`).join(" and ")}` : "inside all"}, ${lotsOf(fit(tried, (f) => f.trial!))}.` : "";
  if (over.length) return line("warn", `${over.map((f) => `${say(f)}, over your ${f.limit}%`).join("; ")}. ${cap(lotsOf(fit(real, (f) => f.limit!)))}.${note}${trial}`);
  if (blind.length) return line("missing", `can't check ${blind.map((f) => f.name).join(" and ")}: ${naked(blind[0]) ? `your shares cover ${blind[0].lots} lot${blind[0].lots === 1 ? "" : "s"}, and nothing caps the rest` : blind[0].why}.${trial}`);
  if (real.length) return line("ok", `${real.map((f) => `${say(f)} of your ${f.limit}%`).join("; ")}. ${cap(lotsOf(fit(real, (f) => f.limit!)))}.${note}${trial}`);
  return trial ? line("info", trial.trim()) : null;
}
const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

/** Net of the legs' mids (+ debit, − credit), or null when any leg has no mid: a missing price is never zero. */
export const net = (legs: { qty: number; mid?: number | null }[]) =>
  (legs.length && legs.every((l) => l.mid != null) ? Math.round(legs.reduce((s, l) => s + l.qty * (l.mid as number), 0) * 100) / 100 : null);

/** A typed limit as a plain decimal, or null. Number() alone reads " " as 0 and accepts "1e2" and "0x10". */
export const parseLimit = (s: string | undefined): number | null => {
  const t = (s ?? "").trim().replace(/^−/, "-");
  return /^[+-]?(\d+(\.\d*)?|\.\d+)$/.test(t) ? Number(t) : null;
};

/** Starting limits, one per combo, "" where a leg has no price. The hub's own quotes win over the ones on the screen, so
 *  the limit and the quote time beside it are about the same prices. */
export function startLimits(combos: Combo[], check: StageCheck | null): string[] {
  const n = combos.reduce((s, c) => s + c.legs.length, 0);
  const quotes = check?.prices.legs.length === n ? check.prices.legs : null;
  let at = 0;
  return combos.map((c) => {
    const legs = quotes ? c.legs.map((l, i) => ({ qty: l.qty, mid: quotes[at + i].mid })) : c.legs;
    at += c.legs.length;
    return (net(legs) ?? "").toString();
  });
}

/** The lines he has to say he has read before Send lights up: anything amber or not checked. One tick for all of them. */
export const amber = (lines: CheckLine[]) => lines.filter((x) => x.state === "warn" || x.state === "missing");

/** What his tick stands for: the lots, the limits and every amber line as he read it. When one of them changes the box is
 *  empty again. A clock time or an age moves by itself, and the size and cash figures drift with the account's value, so
 *  those alone don't ask twice; a whole point further over a cap, or a tenth more of the cash missing, does. */
export const tickKey = (lines: CheckLine[], lots: number, limits: string[], weak: string[] = []) =>
  [lots, ...limits, ...amber(lines).map((x) => `${x.id}:${x.state}:${x.text.replace(x.id === "size" || x.id === "cash" ? /[\d.,]+/g : /\d+ min\w*|\d{1,2}:\d{2}/g, "")}${howBad(x.text)}`), ...weak].join("|");

/** How bad a size or cash line is, in steps too coarse for drift: whole points of the account over the cap, or tenths of the
 *  cash that is not there. */
function howBad(text: string): string {
  const over = text.match(/add to ([\d.]+)%, over your ([\d.]+)% cap/);
  if (over) return `+${Math.round(Number(over[1]) - Number(over[2]))}`;
  const usd = (m: RegExpMatchArray | null) => (m ? Number(m[1].replace(/,/g, "")) : null);
  const need = usd(text.match(/^\$([\d,]+)/)), free = usd(text.match(/\$([\d,]+) free/)), taken = usd(text.match(/\$([\d,]+) of it already/)) ?? 0;
  return need && free != null ? `-${Math.round((10 * Math.max(need - free + taken, 0)) / need)}` : "";
}

/** Why Send is off, or null when it may go. One rule for every screen that sends to Stage; the server applies its own again. */
export function sendBlock(x: { account: string; check: StageCheck | null; error?: string | null; limits: string[]; seen: boolean; lines?: CheckLine[] }): string | null {
  if (!x.account || x.account === "All") return "Pick one account in the top bar";
  if (!x.check) return x.error ? `Prices not checked: ${x.error}` : "Checking the prices…";
  if (x.check.block) return x.check.block;
  if (x.limits.some((l) => parseLimit(l) == null)) return "Set a limit on every combo, as a plain number such as -1.25";
  if (!x.seen && (x.check.prices.weak.length || amber(x.lines ?? x.check.lines).length)) return "Read the amber lines, then tick the box";
  return null;
}

/** The button names the account: the stock pages keep MGN or SMSF even when the top bar shows both (BUG-54). */
export const sendLabel = (account: string) => (!account || account === "All" ? "Send to Stage" : `Send to Stage · ${account}`);

/** The ticker a position closes under. TWS calls the weeklies SPXW and RUTW; the ticket's legs keep their own class. */
export const rootOf = (underlying: string) => ({ SPXW: "SPX", RUTW: "RUT" } as Record<string, string>)[underlying.toUpperCase()] ?? underlying.toUpperCase();
export const sourceOf = (underlying: string): "index" | "stocks" => (["SPX", "RUT"].includes(rootOf(underlying)) ? "index" : "stocks");

/** An open trade turned round, piece by piece. Each leg keeps its own class: a weekly (SPXW) has to close as a weekly. */
export function closingCombos(strategy: string, legs: (Leg & { root?: string | null })[]): Combo[] {
  const parts = combosFor(strategy, "Close", legs.map((l) => ({ qty: -l.qty, right: l.right, strike: l.strike, expiry: l.expiry, mid: l.mid, tradingClass: l.root ?? undefined })));
  return parts.map((c) => ({ ...c, name: parts.length > 1 ? `Close ${c.name}` : c.name }));
}

function hedgeLabel(legs: Leg[]): string {
  const side = legs.every((l) => l.right === "C") ? "Call" : legs.every((l) => l.right === "P") ? "Put" : "Hedge";
  const exps = new Set(legs.map((l) => String(l.expiry).replace(/-/g, "").slice(0, 8)));
  const strikes = new Set(legs.map((l) => Number(l.strike)));
  if (exps.size === 2) return `${side} ${strikes.size === 1 ? "calendar" : "diagonal"}`;
  if (exps.size === 1) return `${side} vertical`;
  return `${side} hedge`;
}

const expKey = (l: Leg) => String(l.expiry).replace(/-/g, "").slice(0, 8);

/** Name one piece by what it is: fly/BWB (3 legs, one expiry), calendar/diagonal/vertical (2 legs), else by side. */
function pieceLabel(legs: Leg[]): string {
  const side = legs.every((l) => l.right === "C") ? "Call" : legs.every((l) => l.right === "P") ? "Put" : "Mixed";
  if (legs.length === 2) return hedgeLabel(legs);
  if (legs.length === 3 && new Set(legs.map(expKey)).size === 1) {
    const k = [...legs].sort((a, b) => a.strike - b.strike);
    const ratio = k[0].qty === k[2].qty && k[1].qty === -2 * k[0].qty;
    return `${side} ${ratio && k[1].strike - k[0].strike === k[2].strike - k[1].strike ? "fly" : ratio ? "BWB" : "3-leg"}`;
  }
  return legs.length === 1 ? `${side} ${legs[0].strike}` : `${side} side`;
}

function findFly3(sameExp: Leg[]): Leg[] | null {
  const k = [...sameExp].sort((a, b) => a.strike - b.strike);
  for (let i = 0; i < k.length; i++)
    for (let j = i + 1; j < k.length; j++)
      for (let m = j + 1; m < k.length; m++)
        if (k[i].qty === k[m].qty && k[j].qty === -2 * k[i].qty) return [k[i], k[j], k[m]];
  return null;
}

/** Split legs so no piece has more than 4 (the Stage/TWS cap). Puts and calls go apart first; a side with more than
 *  4 legs gives up a 1:-2:1 fly/BWB at one expiry; anything left over goes in chunks of 4. */
function splitLegs(legs: Leg[]): Leg[][] {
  if (legs.length <= 4) return [legs];
  const bySide = ["P", "C"].map((r) => legs.filter((l) => l.right === r)).filter((g) => g.length);
  if (bySide.length > 1) return bySide.flatMap(splitLegs);
  // A 1:-2:1 fly/BWB at one expiry, even when that expiry holds more legs (SMSF put fly + put calendar puts the
  // calendar's short put on the fly's expiry: 4 front puts + 1 back put, 19 Dec 2026, Gemini).
  for (const e of new Set(legs.map(expKey))) {
    const fly = findFly3(legs.filter((l) => expKey(l) === e));
    if (fly) return [fly, ...splitLegs(legs.filter((l) => !fly.includes(l)))];
  }
  const out: Leg[][] = [];
  for (let i = 0; i < legs.length; i += 4) out.push(legs.slice(i, i + 4));
  return out;
}

/** Up to 4 legs → 1 combo. More → one combo per piece, e.g. hub FLY (put fly + call diagonal), Flyagonal
 *  (put calendar + call BWB), SMSF put fly + put calendar, or a 6+ leg position being closed. */
export function combosFor(_strategy: string, label: string, legs: Leg[]): Combo[] {
  const parts = splitLegs(legs);
  if (parts.length === 1) return [{ name: label, legs }];
  const names = parts.map(pieceLabel);
  return parts.map((p, i) => ({ name: names.filter((n) => n === names[i]).length > 1 ? `${names[i]} ${i + 1}` : names[i], legs: p }));
}
