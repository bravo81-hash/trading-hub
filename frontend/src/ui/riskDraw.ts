// What stands on and around a risk graph (C20, 26 Dec 2026, after Optiverse): the expiry line in green and red, breakevens, best and worst,
// strikes, the usual range, the P&L now, target and stop, and the second scales. The PC and the phone draw with different builds of ECharts,
// so nothing here imports it. No DOM either: colours come in through `tok`. `npm test` runs it.
import { num, pnl0 } from "./fmt.ts";

type J = any;   // an ECharts option: the two builds have different types for the same shape
export type Pt = [number, number | null];

/** Where a curve crosses zero (linear between its points). */
export function crossings(levels: number[], ys: number[]): number[] {
  const out: number[] = [];
  for (let i = 1; i < ys.length; i++) if ((ys[i - 1] < 0) !== (ys[i] < 0)) out.push(levels[i - 1] + ((levels[i] - levels[i - 1]) * -ys[i - 1]) / (ys[i] - ys[i - 1]));
  return out;
}

/** A price on a risk graph and in the figures about it: one way, so a breakeven reads the same everywhere. */
export const priceText = (x: number): string => num(x, x < 1000 ? 2 : 0) ?? "";

/** The curve cut at zero: the part in profit and the part at a loss, each with gaps where the other one is. They meet on the zero line. */
export function halves(levels: number[], ys: number[]): { up: Pt[]; down: Pt[] } {
  const up: Pt[] = [], down: Pt[] = [];
  for (let i = 0; i < ys.length; i++) {
    if (i && (ys[i - 1] < 0) !== (ys[i] < 0)) { const x = crossings([levels[i - 1], levels[i]], [ys[i - 1], ys[i]])[0]; up.push([x, 0]); down.push([x, 0]); }
    up.push([levels[i], ys[i] >= 0 ? ys[i] : null]); down.push([levels[i], ys[i] < 0 ? ys[i] : null]);
  }
  return { up, down };
}

/** The options as strikes on the axis, lowest first: how many are bought and sold at each. Two expiries, or a call and a put, share a mark. */
export function strikes(legs: { qty: number; strike: number }[]): { x: number; bought: number; sold: number }[] {
  const m = new Map<number, { x: number; bought: number; sold: number }>();
  for (const l of legs) { const r = m.get(l.strike) ?? { x: l.strike, bought: 0, sold: 0 }; if (l.qty > 0) r.bought += l.qty; else r.sold -= l.qty; m.set(l.strike, r); }
  return [...m.values()].sort((a, b) => a.x - b.x);
}

export type Foot = { /** Where its words stand. */ x: number; bought: number; sold: number; /** The strikes it speaks for. */ of: number[] };
/** Strikes whose words would sit on each other share one mark in the middle, with their contracts added up. Zoomed in they part again.
 * `px`: how many pixels one point of price is. `rich`: with the number of contracts, not only the arrows. */
export function feet(ks: { x: number; bought: number; sold: number }[], px: number, rich: boolean): Foot[] {
  const wide = (f: Foot) => Math.max(11 * (+!!f.bought + +!!f.sold), rich ? 6.5 * (words(f).length) : 0);
  const out: Foot[] = [];
  for (const k of ks) {
    out.push({ x: k.x, bought: k.bought, sold: k.sold, of: [k.x] });
    for (let i = out.length - 1; i > 0 && (out[i].x - out[i - 1].x) * px < (wide(out[i]) + wide(out[i - 1])) / 2 + 4; i--) {
      const of = [...out[i - 1].of, ...out[i].of];
      out.splice(i - 1, 2, { x: (of[0] + of[of.length - 1]) / 2, bought: out[i - 1].bought + out[i].bought, sold: out[i - 1].sold + out[i].sold, of });
    }
  }
  return out;
}
const words = (f: { bought: number; sold: number }) => [f.bought ? `+${f.bought}` : "", f.sold ? `−${f.sold}` : ""].filter(Boolean).join(" ");

/** Above or below its point for each price along the zero line, or null where neither side has room: the point stays, the figures under the graph name it. */
export function sides(at: number[], wide: number[], first: "top" | "bottom"): ("top" | "bottom" | null)[] {
  const end = { top: -Infinity, bottom: -Infinity }, other = first === "top" ? "bottom" : "top";
  return at.map((x, i) => {
    const s = [first, other].find((k) => x - wide[i] / 2 > end[k as "top"] + 4) as "top" | "bottom" | undefined;
    if (s) end[s] = x + wide[i] / 2;
    return s ?? null;
  });
}

/** The middle of the first space from the left, in pixels, that holds `need` between the marks (each about 24 wide) and ends before `end`. */
export function gap(marks: number[], need: number, end: number): number | null {
  for (const from of [0, ...marks.map((m) => m + 12)]) if (from >= 0 && from + need <= end && marks.every((m) => m + 12 <= from || m - 12 >= from + need)) return from + need / 2;
  return null;
}

/** The lowest point of a line while the market moves up to 10% either way (`xs`: its moves, as fractions), as the backend's `worst` does. Not the edge of the graph: that moves with the days left
 *  and the volatility, so the same trade read a little different each time (BUG-245). `on`: it goes lower past those 10%. */
export function worstNear(xs: number[], ys: number[], within = 0.1): { pnl: number; i: number; on: boolean } | null {
  const ks = xs.flatMap((x, k) => (Math.abs(x) <= within + 1e-9 ? [k] : []));
  if (!ks.length) return null;
  const i = ks.reduce((b, k) => (ys[k] < ys[b] ? k : b), ks[0]), past = i === ks[0] ? ys[i - 1] : i === ks[ks.length - 1] ? ys[i + 1] : undefined;
  return { pnl: ys[i], i, on: past != null && past < ys[i] - 1e-6 };
}

/** The chance the price ends below `x` at expiry, on the graph's own volatility and no drift. `sd`: one standard deviation in points. */
export function below(x: number, spot: number, sd: number | null | undefined): number | null {
  if (!sd || !(x > 0) || !(spot > 0)) return null;
  const v = sd / spot, z = Math.log(x / spot) / v + v / 2, t = 1 / (1 + 0.2316419 * Math.abs(z));
  const tail = (Math.exp(-z * z / 2) / Math.sqrt(2 * Math.PI)) * t * (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  return z > 0 ? 1 - tail : tail;
}

/** A colour let through by `a`. ECharts fades a line's label and symbol with the line itself, so the line's own colour is made paler instead. */
export function fade(c: string, a: number): string {
  const h = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(c.trim())?.[1];
  if (!h) return c;
  const x = h.length === 3 ? [...h].map((d) => d + d).join("") : h;
  return `rgba(${[0, 2, 4].map((i) => parseInt(x.slice(i, i + 2), 16)).join(",")},${a})`;
}

/** Series that only draw, and must not be read out: their names start with this. */
export const QUIET = "\u200b";
type End = { pnl: number; x: number; /** It goes on past the graph, so it is no best or worst. */ on: boolean };
export type Around = {
  levels: number[]; /** At expiry; null when he has hidden that line. */ ys: number[] | null; spot: number; tok: (name: string) => string;
  /** One standard deviation by the first expiry, in points. */ sd?: number | null; legs?: { qty: number; strike: number }[]; now?: number | null; best?: End | null; worst?: End | null;
  /** The target and the stop, in dollars. */ goals?: { usd: number; label: string; tone: string }[];
  /** How a price is said; on a graph over the market's move, in %. */ say?: (x: number) => string;
  /** With words on it: there is room for them. */ rich: boolean;
  /** The prices on screen and the pixels they have: what tells whether words would sit on each other. Without it nothing is moved. */ room?: { win: [number, number]; px: number };
};
/** The two series with words in them, for the prices on screen: an option carries this as `fit`, and zoom.ts asks it again as he zooms. */
export const fitted = (a: Around) => (win: [number, number], px: number): J[] => around({ ...a, room: { win, px } }).filter((s) => s.name === QUIET + "marks" || s.name === QUIET + "dots");

const CLOSE = 0.045;   // breakevens nearer to each other than this share of the graph share the space for their price
/** Everything drawn on the plot besides the curves. */
export function around(a: Around): J[] {
  const { tok, spot, rich } = a, out: J[] = [], fs = rich ? 11 : 10;
  const pill = (c: string) => ({ color: tok("--bg"), backgroundColor: c, padding: [2, 5], borderRadius: 4, fontSize: fs, fontWeight: 700 });
  if (a.ys) {
    const h = halves(a.levels, a.ys), part = (id: string, data: Pt[], c: string) => ({ name: QUIET + id, type: "line", data, silent: true, showSymbol: false, connectNulls: false, z: 2, lineStyle: { color: tok(c), width: 2.2 }, itemStyle: { color: tok(c) }, areaStyle: { color: tok(c), opacity: 0.13, origin: 0 } });
    out.push(part("up", h.up, "--green"), part("down", h.down, "--red"));
  }
  // a small best over a deep loss: the words along the top would sit on each other, so the breakevens go below the zero line and the range keeps only its shade
  const deep = a.ys ? Math.max(...a.ys) - Math.min(...a.ys) : 0, low = !!a.ys && !!a.best && a.best.pnl > 0 && a.best.pnl < 0.2 * deep;
  const left = a.best && a.ys && !a.best.on && a.best.x > spot - 0.4 * a.sd! && a.best.x < spot + a.sd!;
  // both stand along the top: in a narrow window the range keeps only its shade when "best" is in the way
  const px = a.room ? a.room.px / (a.room.win[1] - a.room.win[0]) : 0, mid = a.sd ? (left ? (spot - a.sd) * px + 51 : (spot + a.sd) * px - 51) : 0, hit = !!px && !!a.ys && !!a.best && !a.best.on && Math.abs(a.best.x * px + 50 - mid) < 92;
  const areas = a.sd ? [[2, 0.045], [1, 0.07]].map(([n, o]) => [{ xAxis: spot - n * a.sd!, itemStyle: { color: tok("--amber"), opacity: o }, label: { show: rich && n === 1 && !low && !hit, position: left ? "insideTopLeft" : "insideTopRight", distance: 5, color: tok("--amber"), fontSize: 11, formatter: `usual range ±${num(a.sd, a.sd! < 10 ? 1 : 0)}` } }, { xAxis: spot + n * a.sd! }]) : [];
  const ks = strikes(a.legs ?? []), per = a.room ? a.room.px / (a.room.win[1] - a.room.win[0]) : 0, seen = (x: number) => !a.room || (x >= a.room.win[0] && x <= a.room.win[1]);
  const marksAt: Foot[] = a.room ? feet(ks.filter((k) => seen(k.x)), per, rich) : ks.map((k) => ({ ...k, of: [k.x] })), own = new Set(marksAt.filter((f) => f.of.length === 1).map((f) => f.x));
  const foot = (k: { bought: number; sold: number }) => ({ position: "start", distance: rich ? -27 : -13, rotate: 0, align: "center", lineHeight: 12, fontSize: 10, rich: { b: { color: tok("--green"), fontSize: 11 }, s: { color: tok("--red"), fontSize: 11 } },
    formatter: `${rich ? [k.bought ? `{b|+${k.bought}}` : "", k.sold ? `{s|−${k.sold}}` : ""].filter(Boolean).join(" ") + "\n" : ""}${k.bought ? "{b|▲}" : ""}${k.sold ? "{s|▼}" : ""}` });
  // the words "worst" stand low, where the strikes have their marks: in the first space from the left that is wide enough, else nowhere
  const tall = a.ys ? Math.max(...a.ys) - Math.min(...a.ys) : 0, loss = a.worst && !a.worst.on && a.ys ? a.worst.pnl : null, need = 6.2 * `worst ${pnl0(loss ?? 0)}`.length + 6;
  const end = (a.room?.px ?? 0) - ((a.goals ?? []).some((g) => Math.abs(g.usd - (loss ?? 0)) < 0.3 * tall) ? 95 : 0), at = a.room && gap(marksAt.map((f) => (f.x - a.room!.win[0]) * per), need, end);
  const lines: J[] = [
    { yAxis: 0, lineStyle: { color: tok("--muted"), type: "solid", width: 1.2 }, label: { show: false } },
    { xAxis: spot, lineStyle: { color: tok("--amber"), type: "dotted", width: 1.4 }, label: { position: "start", distance: 3, formatter: a.say?.(spot) ?? num(spot, spot < 1000 ? 2 : 0), ...pill(tok("--amber")) } },
    ...(a.goals ?? []).map((g) => ({ yAxis: g.usd, lineStyle: { color: fade(tok(g.tone), 0.75), type: "dashed", width: 1.2 }, label: { position: a.goals!.some((o) => o.usd > g.usd && o.usd - g.usd < CLOSE * 3 * tall) ? (rich ? "insideEndBottom" : "insideStartBottom") : rich ? "insideEndTop" : "insideStartTop", formatter: `${g.label} ${pnl0(g.usd)}`, color: tok(g.tone), fontSize: fs } })),
    ...(a.worst && !a.worst.on && a.ys ? [{ yAxis: a.worst.pnl, lineStyle: { color: fade(tok("--red"), 0.6), type: "dotted", width: 1 }, label: { show: rich && !a.room, position: "insideStartTop", formatter: `worst ${pnl0(a.worst.pnl)}`, color: tok("--red"), fontSize: fs } }] : []),
    ...(a.now != null ? [{ yAxis: a.now, lineStyle: { color: fade(tok("--text"), 0.4), type: "dotted", width: 1 }, label: { position: "start", distance: 2, formatter: short(a.now), ...pill(tok(a.now < 0 ? "--red" : "--green")) } }] : []),
    // a strike: a faint line with its mark at the foot, green for bought and red for sold
    ...ks.map((k) => ({ xAxis: k.x, lineStyle: { color: fade(tok(k.bought && k.sold ? "--muted" : k.sold ? "--red" : "--green"), 0.22), type: "solid", width: 1 },
      label: own.has(k.x) ? foot(k) : { show: false } })),
    ...marksAt.filter((f) => f.of.length > 1).map((f) => ({ xAxis: f.x, lineStyle: { color: "transparent", width: 1 }, label: foot(f) })),
  ];
  out.push({ name: QUIET + "marks", type: "line", data: [], silent: true, z: 1, ...(areas.length ? { markArea: { silent: true, animation: false, data: areas } } : {}), markLine: { symbol: "none", silent: true, animation: false, data: lines } });
  const be = a.ys ? crossings(a.levels, a.ys) : [], wide = a.levels[a.levels.length - 1] - a.levels[0];
  const name = (x: number) => a.say?.(x) ?? priceText(x), shown = be.filter(seen);
  const put = a.room ? sides(shown.map((x) => (x - a.room!.win[0]) * per), shown.map((x) => (fs * 0.62) * name(x).length), low ? "bottom" : "top") : [];
  const side = (x: number, i: number) => (a.room ? put[shown.indexOf(x)] ?? null : low || (i && x - be[i - 1] < CLOSE * wide) ? "bottom" : "top");
  const plate = { backgroundColor: fade(tok("--panel"), 0.9), borderRadius: 3, padding: [1, 3] };      // a line may run behind the words
  const dots: J[] = [
    ...be.map((x, i) => ({ coord: [x, 0], symbol: "diamond", symbolSize: rich ? 11 : 9, itemStyle: { color: tok("--panel"), borderColor: tok("--text"), borderWidth: 1.8 },
      label: { show: side(x, i) != null, position: side(x, i) ?? "top", distance: 4, formatter: name(x), color: tok("--text"), fontSize: fs, fontWeight: 600, ...plate, textBorderColor: tok("--panel"), textBorderWidth: 3 } })),
    ...(a.best && !a.best.on && a.ys ? [{ coord: [a.best.x, a.best.pnl], symbol: "circle", symbolSize: rich ? 11 : 8, itemStyle: { color: "transparent", borderColor: tok("--green"), borderWidth: 2 }, label: { show: rich, position: !a.room || (a.room.win[1] - a.best.x) * per > 110 ? "right" : (a.room.win[1] - a.best.x) * per > 50 ? "bottom" : "left", distance: 6, textBorderColor: tok("--panel"), textBorderWidth: 3, formatter: `best ${pnl0(a.best.pnl)}`, ...plate, color: tok("--green"), fontSize: fs, fontWeight: 600 } }] : []),
    ...(rich && loss != null && at != null ? [{ coord: [a.room!.win[0] + at / per, loss], symbol: "circle", symbolSize: 1, itemStyle: { color: "transparent" }, label: { show: true, position: "top", distance: 3, formatter: `worst ${pnl0(loss)}`, ...plate, color: tok("--red"), fontSize: fs, textBorderColor: tok("--panel"), textBorderWidth: 3 } }] : []),
    ...(a.now != null ? [{ coord: [spot, a.now], symbol: "circle", symbolSize: 9, itemStyle: { color: tok("--amber"), borderColor: tok("--panel"), borderWidth: 1.5 }, label: { show: false } }] : []),
  ];
  out.push({ name: QUIET + "dots", type: "line", data: [], silent: true, z: 6, markPoint: { silent: true, animation: false, data: dots } });
  return out;
}

const short = (v: number) => { const a = Math.abs(v); return `${v < 0 ? "−" : "+"}${a >= 10000 ? `${(a / 1000).toFixed(0)}k` : a >= 1000 ? `${(a / 1000).toFixed(1)}k` : a.toFixed(0)}`; };
const pc = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${+Math.abs(v).toFixed(1)}%`;
/** The scale along the top: how far each price is from now. */
export const topAxis = (spot: number): J => ({ type: "value", position: "top", conv: (x: number) => 100 * (x / spot - 1), axisLabel: { formatter: pc, hideOverlap: true }, splitLine: { show: false }, axisTick: { show: false } });
/** The scale on the right: the P&L as a share of the margin. */
export const marginAxis = (margin: number): J => ({ type: "value", position: "right", conv: (y: number) => (100 * y) / margin, axisLabel: { formatter: pc }, splitLine: { show: false } });

/** What pops up at a price. `more`: rows of a name and a figure under the curves. */
export function tipHtml(ps: unknown, o: { spot: number; say?: (x: number) => string; sd?: number | null; margin?: number | null; more?: (x: number) => [string, string][]; money: (v: number | null) => string | null }): string {
  const all = (Array.isArray(ps) ? ps : [ps]) as { value: [number, number | null]; marker: string; seriesName: string }[], rows = all.filter((p) => !p.seriesName.startsWith(QUIET) && p.value?.[1] != null);
  const x = (rows[0] ?? all[0])?.value?.[0];
  if (x == null) return "";
  const cell = 'style="text-align:right;padding:0 0 0 14px;border:0"', p = below(x, o.spot, o.sd), more = o.more?.(x) ?? [];
  return `${o.say ? `<b>${o.say(x)}</b>` : `<b>${num(x, 2)}</b> <span style="color:var(--muted)">${pc(100 * (x / o.spot - 1))} from now</span>`}<table style="border-spacing:0;line-height:1.45">${rows.map((r) => `<tr><td style="padding:0;border:0">${r.marker} ${r.seriesName}</td><td ${cell}><b>${o.money(r.value[1]) ?? "—"}</b></td>${o.margin ? `<td ${cell}><span style="color:var(--muted)">${pc((100 * r.value[1]!) / o.margin)}</span></td>` : ""}</tr>`).join("")}</table>`
    + (more.length ? `<div style="border-top:1px solid var(--line);margin-top:4px;padding-top:3px;display:grid;grid-template-columns:auto auto auto auto;gap:0 10px">${more.map(([k, v]) => `<span style="color:var(--muted)">${k}</span><b style="text-align:right">${v}</b>`).join("")}</div>` : "")
    + (p != null ? `<div style="color:var(--muted);margin-top:3px">Ends below this at expiry: about ${Math.round(100 * p)}%</div>` : "");
}
