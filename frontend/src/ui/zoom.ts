// Zoom and drag for every graph with a price along the bottom (C15): the sums, and the mouse and touch handling. The PC and the phone
// draw with different builds of ECharts, so nothing here imports it. The sums have no DOM in them: `npm test` runs them.
export type Win = [number, number];
/** `full`: how far out he can go. `view`: what the graph opens on. `win`: where he is now, or null while he has not touched it.
 * `now`: the same as of this instant, for a mouse that is faster than the drawing. */
export type Zoom = { full: Win; view: Win; win: Win | null; now: () => Win; set: (w: Win | null) => void; home?: number;
  /** The price under the pointer, on whichever of the graphs that share this zoom it is. */ bus?: Bus };
export type Bus = { x: number | null; hear: Set<(x: number | null) => void> };
const tell = (b: Bus | undefined, x: number | null) => { if (b && b.x !== x) { b.x = x; b.hear.forEach((f) => f(x)); } };
type J = any;   // an ECharts option: the two builds have different types for the same shape

/** No closer than this share of the whole width: past it a curve is two points and a straight line. */
const CLOSEST = 0.01;

/** Kept inside `full` and no narrower than CLOSEST: moved back in when it sticks out, not cut. */
export function clamp([a, b]: Win, [lo, hi]: Win): Win {
  const w = Math.min(Math.max(b - a, (hi - lo) * CLOSEST), hi - lo), mid = (a + b) / 2, from = Math.min(Math.max(mid - w / 2, lo), hi - w);
  return [from, from + w];
}

/** `k` below 1 zooms in. The price under the pointer (`at`, 0 left to 1 right) stays where it is. */
export function zoomAt([a, b]: Win, k: number, at: number, full: Win): Win {
  const p = a + (b - a) * at, w = Math.min(Math.max((b - a) * k, (full[1] - full[0]) * CLOSEST), full[1] - full[0]);
  return clamp([p - w * at, p + w * (1 - at)], full);
}

/** Moved by a share of its own width; + is to higher prices. */
export const pan = ([a, b]: Win, share: number, full: Win): Win => clamp([a + (b - a) * share, b + (b - a) * share], full);

/** + and − keep the price now in place while it is on screen, else the middle. */
export function step(z: Zoom, k: number): Win {
  const [a, b] = z.now(), at = z.home != null && z.home > a && z.home < b ? (z.home - a) / (b - a) : 0.5;
  return zoomAt([a, b], k, at, z.full);
}

const NICE = [1, 2, 2.5, 5, 10];
/** The P&L axis for what is on screen: the lowest and highest point of every line between the two prices, on round figures. `rows`: how many
 * lines there is room for; the ends stop a quarter of a step past the lines, so little of the height is wasted. Zero joins when it is close, because above or below it is what he looks for. */
export function fitY(lines: [number, number][][], [a, b]: Win, rows = 5): { min: number; max: number; interval: number } | null {
  let lo = Infinity, hi = -Infinity;
  const see = (y: number) => { if (Number.isFinite(y)) { lo = Math.min(lo, y); hi = Math.max(hi, y); } };
  for (const pts of lines) for (let i = 0; i < pts.length; i++) {
    const [x, y] = pts[i];
    if (y == null) continue;
    if (x >= a && x <= b) see(y);
    const n = pts[i + 1];
    if (n && n[1] != null) for (const e of [a, b]) if (x < e && n[0] > e) see(y + ((n[1] - y) * (e - x)) / (n[0] - x));   // where the line crosses the edge
  }
  if (lo > hi) return null;
  const span = Math.max(hi - lo, 1e-6 * Math.max(Math.abs(hi), 1));
  if (lo > 0 && lo < 0.25 * span) lo = 0;
  if (hi < 0 && -hi < 0.25 * span) hi = 0;
  const pad = 0.04 * (hi - lo > 1e-5 ? hi - lo : 1),       // gamma lives far below 1
     raw = (hi - lo + 2 * pad) / rows, mag = 10 ** Math.floor(Math.log10(raw)), interval = NICE.find((n) => n * mag >= raw - 1e-12)! * mag;
  const q = interval / 4;
  return { min: Math.floor((lo - pad) / q) * q, max: Math.ceil((hi + pad) / q) * q, interval };
}

/** The lines of an option as [price, P&L] points. */
export const linesOf = (option: J): [number, number][][] => (option.series ?? []).flatMap((s: J) => (s.type === "line" && Array.isArray(s.data) && Array.isArray(s.data[0]) ? [s.data] : []));

/** Round prices with at least `least` pixels between them: the columns of the table under the graph. */
export function colStep([a, b]: Win, width: number, least = 54): number {
  const raw = ((b - a) * least) / Math.max(width, least), mag = 10 ** Math.floor(Math.log10(raw));
  return NICE.find((n) => n * mag >= raw - 1e-12)! * mag;
}

/** The columns on screen: round prices with half a step either side. The first and last may stick out and are cut by the edge. */
export function columns(w: Win, width: number, least: number): { step: number; at: number[] } {
  if (!(w[1] > w[0])) return { step: 1, at: [] };
  const step = colStep(w, width, least), at: number[] = [];
  for (let i = Math.floor(w[0] / step + 0.5); i * step - step / 2 < w[1]; i++) at.push(+(i * step).toPrecision(12));
  return { step, at };
}

const round = (v: number, n: number) => Math.abs(v / n - Math.round(v / n)) < 1e-6;
const list = (a: J): J[] => (Array.isArray(a) ? a : [a ?? {}]);
/** The pixels of the plot, and the price now: its own mark stands on the axis, so a round price behind it keeps quiet. */
export type Room = { px: number; home?: number; /** He has zoomed: "Whole trade" stands beside the buttons. */ moved?: boolean };
const BUTTONS = 36;   // pixels of the plot's right end that the zoom buttons cover, on the scale along the top
/** The axes for a window, to be merged into what is drawn. A second axis (`conv`: what a value on the first one is there, as in % from the
 * price) follows the first. */
export function axes(option: J, w: Win, height: number, room?: Room): J {
  const y = fitY(linesOf(option), w, Math.min(6, Math.max(2, Math.floor((height - 40) / 40))));
  const gap = (w[1] - w[0]) / 8, digits = gap >= 1 ? 0 : gap >= 0.1 ? 1 : 2;      // 100, 101, 102, and once closer 100.0, 100.5
  const plain = (v: number) => v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const label = list(option.xAxis)[0].unit === "%" ? (v: number) => `${v > 1e-9 ? "+" : v < -1e-9 ? "−" : ""}${plain(Math.abs(v))}%` : plain;      // along the bottom: how far the market moves, in % (C31)
  const hidden = (v: number, words: string) => room?.home != null && (Math.abs(v - room.home) * room.px) / (w[1] - w[0]) < 3.5 * words.length + 24;
  const top = (x: J, a: number, b: number) => (room && x.position === "top" ? { axisLabel: { formatter: (v: number) => (((b - v) * room.px) / (b - a) < (room.moved ? 3 : 1) * BUTTONS ? "" : x.axisLabel.formatter(v)) } } : {});
  const all = (axis: J, first: J, lo: number, hi: number) => (Array.isArray(axis) ? [first, ...axis.slice(1).map((x) => ({ min: x.conv(lo), max: x.conv(hi), ...top(x, x.conv(lo), x.conv(hi)) }))] : first);
  return { xAxis: all(option.xAxis, { min: w[0], max: w[1], axisLabel: { formatter: (v: number) => (hidden(v, label(v)) ? "" : label(v)) } }, w[0], w[1]),
    ...(y ? { yAxis: all(option.yAxis, { min: y.min, max: y.max, minInterval: y.interval, maxInterval: y.interval, axisLabel: { showMinLabel: round(y.min, y.interval), showMaxLabel: round(y.max, y.interval) } }, y.min, y.max) } : {}) };
}

/** Where the figures pop up: beside the pointer, on the side with room, and below the buttons in the corner. */
export function beside(pt: [number, number], size: { contentSize: [number, number]; viewSize: [number, number] }): [number, number] {
  const [w, h] = size.contentSize, [W, H] = size.viewSize, right = pt[0] + 18 + w <= W;
  return [right ? pt[0] + 18 : Math.max(0, pt[0] - 18 - w), Math.max(UNDER, Math.min(pt[1] - h / 2, H - h))];
}
const UNDER = 36;   // pixels: the buttons end above this, on the phone too

/** See-through, so the curves behind it stay in sight (Bhavik, 29 Dec 2026); the edge around each letter keeps the figures readable on top of them. */
const EDGE = [[1, 0, 1], [-1, 0, 1], [0, 1, 1], [0, -1, 1], [0, 0, 2], [0, 0, 2], [0, 0, 4], [0, 0, 4], [0, 0, 4], [0, 0, 6]].map(([x, y, blur]) => `${x}px ${y}px ${blur}px var(--panel2)`).join(",");
const GLASS = `background-color:color-mix(in srgb,var(--panel2) 40%,transparent);box-shadow:none;text-shadow:${EDGE};`;
/** The whole option at a window. The prices at the two edges are never round, so they get no label. The bar needs a little room below. */
export function framed(option: J, w: Win, height: number, room?: Room, words: J[] = []): J {
  const x = axes(option, w, height, room), edge = { showMinLabel: false, showMaxLabel: false };
  const join = (was: J, now: J, base: J, last: J) => { const n = list(now), out = list(was).map((a, i) => ({ ...a, ...n[i], axisLabel: { ...(i ? {} : base), ...a?.axisLabel, ...n[i]?.axisLabel, ...(i ? edge : last) } })); return Array.isArray(was) ? out : out[0]; };
  return { ...option, fit: undefined, ...(words.length ? { series: list(option.series).map((s) => words.find((n) => n.name === s.name) ?? s) } : {}), animation: false, ...(option.tooltip ? { tooltip: { ...option.tooltip, extraCssText: GLASS, position: (pt: [number, number], _p: J, _d: J, _r: J, size: J) => beside(pt, size) } } : {}), grid: { ...option.grid, bottom: (option.grid?.bottom ?? 24) + 7 },
    xAxis: join(option.xAxis, x.xAxis, { hideOverlap: true }, edge), yAxis: join(option.yAxis, x.yAxis, {}, {}) };
}

type Inst = { setOption: (o: J, notMerge?: boolean) => void; getHeight: () => number; getWidth: () => number; dispatchAction: (a: J) => void };
export type Drawn = { inst: unknown; option: unknown; words?: string };
/** Draws all of it when the graph changed, and only the axes while he zooms: that is what keeps the wheel smooth. */
export function draw(inst: Inst, option: J, z: Zoom | undefined, drawn: Drawn): void {
  if (!z) inst.setOption(option, true);
  else {
    // a risk graph (`fit`) moves its words apart for the prices on screen; they are sent again only when that changed something
    const w = z.now(), h = inst.getHeight(), px = Math.max(1, inst.getWidth() - (option.grid?.left ?? 0) - (option.grid?.right ?? 0));
    const words: J[] = option.fit?.(w, px) ?? [], said = JSON.stringify(words), room = option.fit ? { px, home: z.home, moved: !!z.win } : undefined;
    if (drawn.inst === inst && drawn.option === option) inst.setOption({ ...axes(option, w, h, room), ...(said !== drawn.words ? { series: words } : {}) });
    else inst.setOption(framed(option, w, h, room, words), true);
    drawn.words = said;
  }
  drawn.inst = inst; drawn.option = option;
}

const FAR = 5;   // pixels before a press becomes a drag, so a tap still shows the figures at that price
/** The wheel zooms where the pointer is, a drag (or shift and the wheel, or a sideways swipe on a touchpad) moves, two fingers pinch, and a
 * double click goes back. `margins`: the space left and right of the plot, in pixels. Returns how to undo it. */
export function wire(el: HTMLElement, get: () => Zoom | undefined, margins: () => [number, number], calm: () => void): () => void {
  const wide = () => { const [l, r] = margins(); return { l, w: Math.max(el.clientWidth - l - r, 1) }; };
  const at = (x: number) => { const { l, w } = wide(); return Math.min(1, Math.max(0, (x - el.getBoundingClientRect().left - l) / w)); };
  const down = new Map<number, number>();
  let from = 0, moving = false;
  const wheel = (e: WheelEvent) => {
    const z = get();
    if (!z) return;
    e.preventDefault();
    const px = e.deltaMode === 1 ? 32 : e.deltaMode === 2 ? 400 : 1, side = e.shiftKey ? e.deltaY || e.deltaX : Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : 0;
    if (side) return z.set(pan(z.now(), (side * px) / wide().w, z.full));
    const turn = Math.max(-240, Math.min(240, e.deltaY * px)) * (e.ctrlKey ? 0.01 : 0.0018);     // ctrl: how a browser reports a pinch on a touchpad
    z.set(zoomAt(z.now(), Math.exp(turn), at(e.clientX), z.full));
  };
  const point = (e: PointerEvent) => { const z = get(); if (z) { const [a, b] = z.now(), { l, w } = wide(), p = (e.clientX - el.getBoundingClientRect().left - l) / w; tell(z.bus, p < 0 || p > 1 ? null : a + (b - a) * p); } };
  const leave = (e: PointerEvent) => { if (e.pointerType !== "touch") tell(get()?.bus, null); };      // a finger that is lifted leaves the figures standing
  const press = (e: PointerEvent) => {
    point(e);
    if (e.button !== 0 || !get()) return;
    down.set(e.pointerId, e.clientX);
    if (down.size === 1) { from = e.clientX; moving = false; }
  };
  const move = (e: PointerEvent) => {
    point(e);
    const z = get(), was = down.get(e.pointerId);
    if (!z || was == null) return;
    if (down.size === 1) {
      if (!moving && Math.abs(e.clientX - from) < FAR) return;
      if (!moving) { moving = true; el.setPointerCapture?.(e.pointerId); el.style.cursor = "grabbing"; }
      z.set(pan(z.now(), -(e.clientX - was) / wide().w, z.full));
    } else {
      const [p, q] = [...down.keys()], other = down.get(e.pointerId === p ? q : p)!;
      const d0 = Math.max(Math.abs(was - other), 12), d1 = Math.max(Math.abs(e.clientX - other), 12);
      moving = true;
      z.set(zoomAt(pan(z.now(), -(e.clientX - was) / 2 / wide().w, z.full), d0 / d1, at((e.clientX + other) / 2), z.full));
    }
    down.set(e.pointerId, e.clientX);
    calm();
  };
  const up = (e: PointerEvent) => {
    down.delete(e.pointerId);
    from = [...down.values()][0] ?? 0;
    if (!down.size) { el.style.cursor = ""; }
  };
  const twice = () => get()?.set(null);
  // a drag that ends over something clickable must not click it (the chart's own click, the backdrop of the large window)
  const click = (e: MouseEvent) => { if (moving) { e.stopPropagation(); e.preventDefault(); moving = false; } };
  const on: [string, (e: never) => void, AddEventListenerOptions?][] = [["wheel", wheel, { passive: false }], ["pointerdown", press], ["pointermove", move], ["pointerup", up], ["pointercancel", up], ["pointerleave", leave], ["dblclick", twice], ["click", click, { capture: true }]];
  on.forEach(([k, f, o]) => el.addEventListener(k, f as EventListener, o));
  return () => on.forEach(([k, f, o]) => el.removeEventListener(k, f as EventListener, o));
}
