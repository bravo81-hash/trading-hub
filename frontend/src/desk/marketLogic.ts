// The plain rules of the new layout's Market (C35): one wall of eight tiles made of the eight pages it had. Each tile says one thing in a sentence, with a
// small picture, and opens in place. The PC and the phone build the same tiles from the same rules. No React here: tests/marketPages.test.ts runs it.
import { num, pct } from "../ui/fmt.ts";   // the extensions let `npm test` run this file as it is
import { pageAt, type PageOf } from "./bookLogic.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
export type TileId = "spy" | "vol" | "breadth" | "em" | "sectors" | "cross" | "events" | "watch";
export const MARKET: PageOf<"wall">[] = [
  { id: "wall", label: "The wall", say: "The market in eight tiles. Click one to open it here.", at: "market/spy",
    more: [{ at: "market/spy?v=full", label: "SPY & warnings" }, { at: "market/breadth?v=full", label: "Breadth" }, { at: "market/vol?v=full", label: "Volatility" }, { at: "market/em?v=full", label: "Expected moves" }, { at: "market/sectors?v=full", label: "Sectors" }, { at: "market/cross?v=full", label: "Cross-asset & calendar" }, { at: "market/watch?v=full", label: "Watchlist" }, { at: "stocks/macro", label: "Macro ETFs" }] },
];
const OWN = new Set(["market/spy", "market/breadth", "market/vol", "market/em", "market/sectors", "market/cross", "market/watch"]);
/** The wall, or a tile open on it. With ?v=full the page of before. */
export const isWall = (at: string, v?: string): boolean => OWN.has(at) && v !== "full";
export const marketAt = (at: string, v?: string) => (isWall(at, v) ? { page: MARKET[0], more: null } : pageAt(MARKET, at, v));
/** Which tile an address opens. `market/spy` alone is the wall itself; the calendar shares its old page with the bonds. */
export function tileAt(at: string, one?: string): TileId | null {
  const sub = at.split("/")[1];
  if (one === "events" || one === "spy") return one;
  return sub === "spy" || !OWN.has(at) ? null : (sub as TileId);
}
export const addressOf = (id: TileId): string => (id === "spy" ? "market/spy?one=spy" : id === "events" ? "market/cross?one=events" : `market/${id}`);
export const fullOf = (id: TileId): string => `market/${id === "events" ? "cross" : id}?v=full`;

export type Tone = "g" | "a" | "r" | "n";
export type Pt = [string, number | null];
export type Pic = { kind: "line"; lines: { name: string; pts: Pt[] }[]; mark?: { at: number; label: string } } | { kind: "bars"; unit: string; rows: { name: string; v: number; text: string }[] } | { kind: "list"; rows: { a: string; b: string; tone: Tone }[] };
export type Fact = { k: string; v: string | null; why?: string; tone?: Tone };
export type Tile = { id: TileId; name: string; value: string | null; /** Why there is no value. */ miss: string; sub: string; tone: Tone; say: string; pic: Pic | null; facts: Fact[]; /** The day the numbers are from. */ date: string | null; late: boolean; kind?: "heuristic" };

/** What the tiles are made of, the same for both: the PC fills it from its answers, the phone from the hub's copy. */
export type Src = { regime?: J; big?: J; asof?: J; size?: string | null; warnings?: J; spy?: Pt[]; /** The phone gets the averages ready. */ spyLines?: { name: string; pts: Pt[] }[]; term?: J; gates?: J; band?: J; breadth?: J; expected?: J; expectedDay?: string | null; sectors?: J; cross?: J; heads?: J; watch?: J[]; macro?: J[]; /** Why a part didn't come, by tile. */ why?: Partial<Record<TileId, string | null>> };

const fin = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
const sg = (x: number, d = 1) => pct(x, true, d) ?? "—";
export const points = (h: J): Pt[] => (Array.isArray(h) ? h : []).map((p: J) => (Array.isArray(p) ? [String(p[0]), fin(p[1]) ? p[1] : null] : [String(p?.d), fin(p?.v) ? p.v : null]) as Pt);
/** The average of the last `n` closes, day by day; none until there are `n`. */
export function average(pts: Pt[], n: number): Pt[] {
  return pts.map(([d], i) => { const w = i < n - 1 ? [] : pts.slice(i - n + 1, i + 1).map((p) => p[1]).filter(fin); return [d, w.length === n ? w.reduce((a, b) => a + b, 0) / n : null]; });
}
const short = (sym: string) => sym.split(":").pop() ?? sym;
const list = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);

function spy(s: Src): Omit<Tile, "late"> {
  const x = s.regime?.indexes?.SPY, up50 = fin(x?.vs50) ? x.vs50 >= 0 : null, up200 = fin(x?.vs200) ? x.vs200 >= 0 : null, sig: J[] = s.big?.signals ?? [], unk = sig.filter((y) => y.on == null).length, w = s.warnings, pts = s.spy ?? [];
  const say = up200 == null ? "Its averages aren't known yet." : up50 == null ? `${up200 ? "Above" : "Below"} its 200-day average.` : up50 === up200 ? `${up50 ? "Above" : "Below"} its 50- and 200-day averages.` : up200 ? "Above its 200-day average, but under its 50-day." : "Back over its 50-day average, but still under its 200-day.";
  return { id: "spy", name: "S&P 500", value: num(x?.close, 2), miss: "no SPY bars yet", sub: fin(x?.chg_pct) ? `SPY ${sg(x.chg_pct)}` : "SPY", tone: up200 == null ? "n" : !up200 ? "r" : up50 === false ? "a" : "g", say, kind: "heuristic",
    pic: s.spyLines?.[0]?.pts.length ? { kind: "line", lines: s.spyLines } : pts.length > 1 ? { kind: "line", lines: [{ name: "SPY", pts }, { name: "50-day", pts: average(pts, 50) }, { name: "200-day", pts: average(pts, 200) }].filter((l) => l.pts.some((p) => p[1] != null)).map((l) => ({ ...l, pts: l.pts.slice(-130) })) } : null,
    facts: [{ k: "From its 200-day", v: fin(x?.vs200) ? sg(x.vs200) : null, tone: up200 === false ? "r" : "n" }, { k: "From its 50-day", v: fin(x?.vs50) ? sg(x.vs50) : null },
      { k: "Big-move signals on", v: s.big ? `${s.big.n_on ?? "—"} of ${sig.length - unk}` : null, tone: s.big?.cluster ? "a" : "n" }, ...(w ? [{ k: "Market warnings on", v: `${w.total6} of 6${w.unknown?.length ? `, ${w.unknown.length} not known` : ""}` }] : []),
      { k: "Regime", v: s.regime?.label ?? null }, { k: "Readiness", v: s.size?.startsWith("Unknown") ? null : s.size ?? null, why: "a reading is missing", tone: s.size?.startsWith("Stand") ? "r" : "n" }],
    date: s.asof?.banner ?? null };
}

function vol(s: Src): Omit<Tile, "late"> {
  const g = s.gates ?? {}, lim = g.limits ?? {}, soft = lim.term ?? 0.9, hard = lim.term_hard ?? 1, front = lim.front ?? 0.96, now = s.term?.vix_hist ?? s.term?.hist ?? {}, vix = points(now.VIX), v3 = points(now.VIX3M), last = g.vix ?? vix.at(-1)?.[1] ?? null, ex = s.term?.extra ?? {};
  const r = g.term ?? s.term?.ratio?.now ?? null, f = g.front ?? null, tone: Tone = !fin(r) ? "n" : r >= hard ? "r" : r >= soft ? "a" : "g";
  const say = !fin(r) ? "The curve isn't known, so its gate can't pass." : r >= hard ? "The next month costs more than three months out: stress. The gate is shut." : r >= soft ? "The next month costs nearly as much as three months out: tension is building." : "The curve is normal: the next month costs less than three months out.";
  const live = g.src === "live" ? g.said ?? "live" : null;
  return { id: "vol", name: "Volatility", value: fin(last) ? `VIX ${num(last, 1)}` : null, miss: "no VIX yet", sub: fin(r) ? `VIX / VIX3M ${num(r, 2)}` : "VIX / VIX3M not known", tone, say,
    pic: vix.length > 1 ? { kind: "line", lines: [{ name: "VIX", pts: vix.slice(-130) }, ...(v3.length > 1 ? [{ name: "VIX3M", pts: v3.slice(-130) }] : [])] } : null,
    facts: [{ k: "VIX / VIX3M", v: fin(r) ? `${num(r, 2)}, gate ${num(soft, 2)}` : null, tone }, { k: "VIX9D / VIX", v: fin(f) ? `${num(f, 2)}, gate ${num(front, 2)}` : null, tone: fin(f) && f >= front ? "r" : "n" },
      ...["VVIX", "RVX", "SKEW"].map((k): Fact => ({ k: k === "RVX" ? "RVX, the RUT's VIX" : k, v: fin(ex[k]?.now) ? `${num(ex[k].now, 1)}${fin(ex[k].pct) ? `, ${ex[k].pct <= 25 ? "low" : ex[k].pct >= 75 ? "high" : "normal"} for the year` : ""}` : null })), ...(live ? [{ k: "VIX read", v: live }] : [])],
    date: g.src === "live" ? null : g.asof ?? s.term?.date ?? null };
}

function breadth(s: Src): Omit<Tile, "late"> {
  const b = s.breadth?.series ?? {}, at = (k: string) => b[`BR.${k}`] ?? b[k] ?? {}, m = at("SPX.50"), now = m.now, was = m.then5, d = fin(now) && fin(was) ? now - was : null, h = points(m.hist);
  const p = (k: string, unit = "%"): string | null => (fin(at(k).now) ? `${num(at(k).now, 0)}${unit}` : null);
  return { id: "breadth", name: "Breadth", value: fin(now) ? `${num(now, 0)}%` : null, miss: m.why ?? "not worked out yet", sub: "of stocks over their 50-day", tone: !fin(now) ? "n" : now >= 50 ? "g" : now >= 30 ? "a" : "r", kind: "heuristic",
    say: !fin(now) ? "How many stocks take part isn't known." : `${now >= 50 ? "Most stocks take part" : "Fewer than half the stocks take part"}${d == null ? "" : Math.abs(d) < 1 ? ", as a week ago" : d > 0 ? ", more than a week ago" : ", fewer than a week ago"}.`,
    pic: h.length > 1 ? { kind: "line", lines: [{ name: "Over their 50-day", pts: h }, ...(points(at("SPX.200").hist).length > 1 ? [{ name: "Over their 200-day", pts: points(at("SPX.200").hist) }] : [])], mark: { at: 50, label: "half" } } : null,
    facts: [{ k: "A week ago", v: fin(was) ? `${num(was, 0)}%` : null }, { k: "Over their 20-day", v: p("SPX.20") }, { k: "Over their 200-day", v: p("SPX.200") }, { k: "Nasdaq 100, 50-day", v: p("NDX.50") }, { k: "Up less down today", v: fin(at("SPX.AD").now) ? sg(at("SPX.AD").now, 0) : null }, { k: "At a 52-week low", v: fin(at("SPX.NL").now) ? `${num(at("SPX.NL").now, 1)}%` : null }],
    date: h.at(-1)?.[0] ?? m.date ?? null };
}

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "20270122" or "2027-01-22" as "22 Jan". */
export const dm = (s: string): string => { const x = String(s ?? "").replace(/-/g, ""); return /^\d{8}/.test(x) ? `${+x.slice(6, 8)} ${MON[+x.slice(4, 6) - 1]}` : String(s ?? ""); };
function em(s: Src): Omit<Tile, "late"> {
  const all: [string, J][] = Object.entries(s.expected ?? {}), pcts = (v: J) => (v?.expiries ?? []).filter((e: J) => fin(e.sd) && fin(v.spot) && v.spot > 0).map((e: J) => ({ e, p: (100 * e.sd) / v.spot })), spx = pcts(s.expected?.SPX), first = spx[0];
  const others = all.filter(([k]) => k !== "SPX").map(([k, v]) => ({ k, x: pcts(v)[0] })), name = (e: J) => (e.expiry ? dm(e.expiry) : `${e.dte} days`);
  return { id: "em", name: "Expected moves", value: first ? `±${num(first.p, 1)}%` : null, miss: all.length ? "no option quote for SPX" : "not fetched yet, it needs TWS", sub: first ? `SPX to ${name(first.e)}` : "SPX", tone: "n",
    say: first ? "What options price in for SPX: two times in three it should end inside this." : "What options price in isn't known.",
    pic: spx.length ? { kind: "bars", unit: "±%", rows: spx.slice(0, 7).map(({ e, p }: J) => ({ name: name(e), v: p, text: `±${num(p, 1)}%` })) } : null,
    facts: others.slice(0, 6).map(({ k, x }) => ({ k: x ? `${k} to ${name(x.e)}` : k, v: x ? `±${num(x.p, 1)}%` : null, why: "no option quote" })), date: s.expectedDay ?? null };
}

function sectors(s: Src): Omit<Tile, "late"> {
  const x = s.sectors ?? {}, rows = ((x.rows ?? []) as J[]).filter((r) => !r.na && fin(r.rs)).sort((a, b) => b.rs - a.rs), top = rows[0], end = rows.at(-1), rose = rows.filter((r) => fin(r.rsRank) && fin(r.rsThenRank)).map((r) => ({ r, by: r.rsThenRank - r.rsRank })).sort((a, b) => b.by - a.by)[0];
  return { id: "sectors", name: "Sectors", value: top ? `${top.sym} leads` : null, miss: "no sector bars yet", sub: end ? `${end.sym} lags` : "", tone: "n",
    say: x.risk_on == null ? "Which way money moves isn't known." : `${x.risk_on ? "Money is in the riskier sectors" : "Money is in the safer sectors"}. ${x.beat} of ${x.live} beat the S&P 500 over 20 days.`,
    pic: rows.length ? { kind: "bars", unit: "% against the S&P 500", rows: rows.map((r) => ({ name: r.sym, v: r.rs, text: sg(r.rs) })) } : null,
    facts: [...(top ? [{ k: `Best: ${top.name}`, v: sg(top.rs) }, { k: `Worst: ${end.name}`, v: sg(end.rs) }] : []), { k: "Over their 50-day", v: fin(x.above50) ? `${x.above50} of ${x.live}` : null }, { k: "The RUT's big sectors", v: fin(x.rut_sectors_rs) ? sg(x.rut_sectors_rs) : null }, ...(rose && rose.by > 0 ? [{ k: "Moved up most in 5 days", v: `${rose.r.sym}, ${rose.by} place${rose.by > 1 ? "s" : ""}` }] : [])],
    date: x.ratio?.dates?.at(-1) ?? x.date ?? null };
}

function cross(s: Src): Omit<Tile, "late"> {
  const c = s.cross?.canary, ps = ((s.cross?.pairs ?? []) as J[]).filter((p) => !p.na && fin(p.now) && fin(p.sma20) && p.sma20), good = c?.state ? /^(full|100% risk on)/i.test(c.state) : null, on = (s.macro ?? []).filter((r) => r.status === "trend").map((r) => r.ticker as string);
  return { id: "cross", name: "Bonds, gold, risk", value: c?.state ? (good ? "Risk on" : /100% crash/i.test(c.state) ? "Risk off" : "Half risk on") : null, miss: "needs a year of bars", sub: "by bonds and emerging markets", tone: good == null ? "n" : good ? "g" : /100% crash/i.test(c.state) ? "r" : "a", kind: "heuristic",
    say: ps.length ? `${ps.filter((p) => p.above).length} of ${ps.length} pairs are over their 20-day average: the first name leads the second.` : "The pairs aren't known yet.",
    pic: ps.length ? { kind: "bars", unit: "% from its 20-day average", rows: ps.map((p) => ({ name: p.pair, v: 100 * (p.now / p.sma20 - 1), text: sg(100 * (p.now / p.sma20 - 1)) })) } : null,
    facts: [...["EEM", "AGG", "IEF"].map((k): Fact => ({ k: `${k} momentum`, v: fin(c?.[k]) ? num(c[k], 2, true) : null, tone: fin(c?.[k]) && c[k] < 0 ? "r" : "n" })), { k: "Where to shelter", v: c?.sleeve ?? null }, ...(s.macro ? [{ k: "Macro ETFs with their trend on", v: on.length ? on.slice(0, 5).join(", ") + (on.length > 5 ? ` and ${on.length - 5} more` : "") : (s.macro ?? []).some((r) => r.status !== "missing") ? "none" : null, why: "no weekly bars yet" }] : [])],
    date: s.cross?.pairs?.[0]?.dates?.at(-1) ?? s.cross?.pairs?.[0]?.d?.at(-1) ?? null };
}

/** The coming releases and big earnings, soonest first. A calendar that didn't come is said, never read as a quiet week. */
export function coming(h: J, now: number): { at: number; what: string; when: string; big: boolean }[] {
  const m: J[] = (h?.macro ?? []).filter((x: J) => (x.importance ?? 0) >= 1).map((x: J) => ({ at: Date.parse(x.date), what: String(x.title).replace(/ \(schedule\)$/, ""), when: x.zones ?? "", big: true })), e: J[] = (h?.earnings ?? []).filter((x: J) => x.top || (x.weight ?? 0) >= 1).map((x: J) => ({ at: Date.parse(x.when), what: `${x.sym} earnings`, when: x.zones ?? x.session ?? "", big: !!x.top }));
  return [...m, ...e].filter((x) => x.at >= now).sort((a, b) => a.at - b.at);
}
function events(s: Src, now: number): Omit<Tile, "late"> {
  const h = s.heads, xs = coming(h, now), next = xs[0], hours = next ? (next.at - now) / 3_600_000 : null, down: string[] = h?.score?.feeds_down ?? [], gone = down.length > 0 || h?.score?.level === "unknown";
  const inn = hours == null ? "" : hours < 1 ? "in under an hour" : hours < 36 ? `in ${Math.round(hours)} h` : `in ${Math.round(hours / 24)} days`;
  return { id: "events", name: "Coming up", value: next ? next.what : h && !gone ? "Nothing big" : null, miss: h ? "the calendar didn't come" : "not fetched yet", sub: next ? inn : "", tone: hours != null && hours <= 24 ? "a" : gone ? "a" : "n",
    say: gone ? "Part of the calendar didn't come, so there may be more than this." : !next ? "No big release in the hub's calendar." : hours! <= 24 ? "It comes within a day. Expect jumps around it." : "Nothing big within a day.",
    pic: xs.length ? { kind: "list", rows: xs.slice(0, 9).map((x) => ({ a: x.what, b: x.when, tone: x.at - now <= 86_400_000 ? "a" : "n" })) } : null,
    facts: [{ k: "Event risk, next 24 hours", v: h?.score?.level && h.score.level !== "unknown" ? ({ green: "Low", amber: "Medium", red: "High" } as Record<string, string>)[h.score.level] ?? h.score.level : null, why: "part of the calendar is missing", tone: h?.score?.level === "red" ? "r" : h?.score?.level === "amber" ? "a" : "n" }, { k: "Stress readings on", v: h?.stress?.n != null ? `${h.stress.n} of ${h.stress.of}` : null }], date: null };
}

function watch(s: Src): Omit<Tile, "late"> {
  const w = s.watch ?? [], ok = w.filter((r) => fin(r.close)), near = ok.filter((r) => r.stfs?.active && (r.stfs.near || r.stfs.breaking)), far = ok.filter((r) => r.bb), word = (r: J): { b: string; tone: Tone } => (r.stfs?.active && r.stfs.breaking ? { b: "Breaking out", tone: "g" } : r.stfs?.active && r.stfs.near ? { b: "Near its trigger", tone: "a" } : r.bb ? { b: `Stretched, ${r.bb} side`, tone: "a" } : { b: r.stfs?.kind_label ?? "no setup", tone: "n" });
  const rows = [...near, ...far.filter((r) => !near.includes(r)), ...ok.filter((r) => !near.includes(r) && !far.includes(r))];
  return { id: "watch", name: "Your watchlist", value: ok.length ? `${ok.length} name${ok.length > 1 ? "s" : ""}` : null, miss: w.length ? "no bars for them yet" : "it is empty or didn't come", sub: `${near.length} near a setup`, tone: near.length ? "a" : "n", kind: "heuristic",
    say: near.length ? `${list(near.slice(0, 4).map((r) => short(r.sym)))} ${near.length > 1 ? "are" : "is"} at or near the trigger.` : ok.length ? "None is near its trigger today." : "Nothing to show.",
    pic: rows.length ? { kind: "list", rows: rows.map((r) => ({ a: short(r.sym), ...word(r) })) } : null,
    facts: [{ k: "Stretched", v: ok.length ? (far.length ? far.map((r) => short(r.sym)).join(", ") : "none") : null }, { k: "Strongest against SPY", v: (() => { const t = ok.filter((r) => fin(r.rs)).sort((a, b) => b.rs - a.rs)[0]; return t ? `${short(t.sym)}, ${sg(t.rs)}` : null; })() }, ...(w.length > ok.length ? [{ k: "Without prices", v: w.filter((r) => !fin(r.close)).map((r) => short(r.sym)).join(", "), tone: "a" as Tone }] : [])], date: null };
}

/** The eight tiles. Numbers older than the last finished session are marked: `asof.behind.banner` says how many sessions the prices lag. */
export function tiles(s: Src, now: number): Tile[] {
  const base = s.asof?.banner ?? null, behind = (s.asof?.behind?.banner ?? 0) > 0;
  return [spy(s), vol(s), breadth(s), em(s), sectors(s), cross(s), events(s, now), watch(s)].map((t) => ({ ...t, miss: s.why?.[t.id] ?? t.miss, late: !!t.date && !!base && (behind ? t.date <= base : t.date < base) }));
}
