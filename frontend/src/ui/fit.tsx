// One screen, no scrolling (Bhavik, 4 Dec): tables show as many rows as the window has room for and page the rest,
// and charts give up height before the page starts to scroll. Both measure the page they are on, so a banner that
// appears, a smaller window or a wider drawer is taken into account.
import { CSSProperties, RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import type * as echarts from "echarts";
import { Chart } from "./Chart";
import type { Zoom } from "./zoom";
import { Table, TableProps, useSorted } from "./components";

/** Pixels free under `el`'s own column (negative: the page scrolls by that much because of it). Columns beside it do not
 * count: a short table next to a long one must not shrink. */
function room(page: HTMLElement, el: HTMLElement): number {
  const box = (x: Element) => x.getBoundingClientRect();
  const pad = (x: Element) => { const s = getComputedStyle(x); return parseFloat(s.paddingBottom || "0") + parseFloat(s.borderBottomWidth || "0"); };
  let below = 0;
  for (let c: HTMLElement = el; c !== page; c = c.parentElement!) {
    const p = c.parentElement!, sibs = [...p.children].filter((x) => box(x).height > 0);
    const end = Math.max(...sibs.map((x) => box(x).bottom));
    const s = getComputedStyle(p);
    const cols = s.display.includes("grid") && s.gridTemplateColumns.split(" ").length > 1;
    const row = cols ? Math.max(...sibs.filter((x) => Math.abs(box(x).top - box(c).top) < 3).map((x) => box(x).bottom)) : box(c).bottom;
    below += Math.max(0, end - row) + pad(p);
  }
  return page.clientHeight - (box(el).bottom - box(page).top + page.scrollTop + below);
}

/** Calls `use(free, page height)` after each layout and whenever the page or anything on it changes size. `use` must
 * settle: it sets state only when the size really has to change. */
function useRoom(el: RefObject<HTMLElement>, use: (free: number, h: number) => void) {
  const fn = useRef(use);
  fn.current = use;
  useLayoutEffect(() => {   // after every render, before the browser paints: the first thing on screen already fits
    const page = el.current?.closest<HTMLElement>(".page");
    if (page && el.current) fn.current(room(page, el.current), page.clientHeight);
  });
  useLayoutEffect(() => {
    const page = el.current?.closest<HTMLElement>(".page");
    if (!page) return;
    let raf = 0;
    const ask = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; if (el.current) fn.current(room(page, el.current), page.clientHeight); }); };
    const ro = new ResizeObserver(ask);
    const watch = () => { ro.observe(page); [...page.children].forEach((c) => ro.observe(c)); };
    const mo = new MutationObserver(() => { watch(); ask(); });
    watch();
    mo.observe(page, { childList: true });
    ask();
    return () => { cancelAnimationFrame(raf); ro.disconnect(); mo.disconnect(); };
  }, [el]);
}

/** A table that pages instead of scrolling. `min`: rows always shown, however small the window. */
export function FitTable<R>({ min = 5, start = 12, ...t }: TableProps<R> & { min?: number; start?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [n, setN] = useState(start);
  const [first, setFirst] = useState(0);
  const cap = useRef({ h: 0, total: 0, n: Infinity });  // after a shrink, do not grow back at the same window size
  const total = t.rows?.length ?? 0;
  const sorter = useSorted(t.columns, t.rows);
  useEffect(() => setFirst(0), [sorter.at]);
  useRoom(box, (free, h) => {
    const trs = [...(box.current?.querySelectorAll<HTMLElement>("tbody > tr") ?? [])];
    if (!trs.length || !t.rows?.length) return;
    const c = cap.current;
    if (c.h !== h || c.total !== total) cap.current = { h, total, n: Infinity };
    const rowH = trs.reduce((s, x) => s + x.getBoundingClientRect().height, 0) / trs.length || 30;
    if (free < -0.5) {
      const next = Math.max(min, Math.min(n, trs.length) - Math.ceil(-free / rowH));
      cap.current.n = Math.min(cap.current.n, next);
      if (next < n) setN(next);
    } else if (trs.length >= n && n < total && free > rowH * 1.4) {
      const next = Math.min(total, cap.current.n, n + Math.floor(free / rowH));
      if (next > n) setN(next);
    }
  });
  useEffect(() => { if (first >= total && first > 0) setFirst(0); }, [first, total]);
  const at = Math.min(first, Math.max(0, total - 1));
  const rows = sorter.rows ? sorter.rows.slice(at, at + n) : sorter.rows;
  return (
    <div ref={box}>
      <Table {...t} rows={rows} sorter={sorter} />
      {total > n && (
        <div className="muted num" style={{ display: "flex", gap: 6, alignItems: "center", justifyContent: "flex-end", fontSize: 11.5, paddingTop: 5 }}>
          <button className="btn" style={{ padding: "1px 8px" }} disabled={at === 0} onClick={() => setFirst(Math.max(0, at - n))} aria-label="Previous rows">‹</button>
          {at + 1}–{Math.min(total, at + n)} of {total}
          <button className="btn" style={{ padding: "1px 8px" }} disabled={at + n >= total} onClick={() => setFirst(at + n)} aria-label="Next rows">›</button>
        </div>
      )}
    </div>
  );
}

/** A chart of `height` px that shrinks (to `min` at the least) when the page would otherwise scroll.
 * `share`: two charts stacked in one column take half each. */
export function FitChart({ option, height, min = 150, share = 1, style, onClick, zoom }: { option: echarts.EChartsOption; height: number; min?: number; share?: number; style?: CSSProperties; onClick?: (p: unknown) => void; zoom?: Zoom }) {
  const box = useRef<HTMLDivElement>(null);
  const [h, setH] = useState(height);
  useEffect(() => setH(height), [height]);
  useRoom(box, (free) => {
    const next = Math.round(Math.min(height, Math.max(min, h + free * share)));
    if (next < h || next - h > 2) setH(next);   // one pixel too tall is already a scroll bar
  });
  return <div ref={box}><Chart option={option} style={{ ...style, height: h }} onClick={onClick} zoom={zoom} /></div>;
}
