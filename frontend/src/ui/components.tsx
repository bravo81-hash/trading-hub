// Shared building blocks (style checklist item 2). Tabs compose these; they don't restyle them.
import { CSSProperties, ReactNode, useEffect, useMemo, useState } from "react";
import { age, pnl, signClass } from "./fmt";
import { nextSort, sortRows, type Sort, type SortVal } from "./pick";
import { SOURCE_STEP, refreshSource } from "../shell/Refresh";

/** Missing data: an em dash with the reason on hover. Never 0, never PASS. */
export function Missing({ why }: { why: string }) {
  return <span className="missing" title={`Missing: ${why}`}>—</span>;
}

/** Render a formatted value, or <Missing/> when the formatter returned null. */
export function V({ v, why, className }: { v: string | null | undefined; why: string; className?: string }) {
  return v == null ? <Missing why={why} /> : <span className={`num ${className ?? ""}`}>{v}</span>;
}

/** ⓘ with a plain-English explanation on hover. */
export function Info({ text }: { text: string }) {
  return <span className="info" title={text} aria-label={text}>ⓘ</span>;
}

export function Panel(props: { title?: ReactNode; info?: string; link?: { label: string; onClick: () => void }; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${props.className ?? ""}`}>
      {(props.title || props.link || props.right) && (
        <div className="ph">
          <h3>{props.title}{props.info && <Info text={props.info} />}</h3>
          {props.right}
          {props.link && <button className="link" onClick={props.link.onClick}>{props.link.label}</button>}
        </div>
      )}
      {props.children}
    </section>
  );
}

/** KPI tile. `value` already formatted; null shows as missing with `why`. */
export function Tile(props: { label: string; info?: string; value: string | null | undefined; why?: string; valueClass?: string; sub?: ReactNode; meter?: { fill: number; tone: Tone; limit?: number }; onClick?: () => void; children?: ReactNode }) {
  return (
    <div className={`panel kpi ${props.onClick ? "click" : ""}`} onClick={props.onClick}>
      <div className="lab">{props.label}{props.info && <Info text={props.info} />}</div>
      <div className={`val ${props.valueClass ?? ""}`}><V v={props.value} why={props.why ?? "no data yet"} /></div>
      {props.sub && <div className="sub">{props.sub}</div>}
      {props.meter && <Meter {...props.meter} />}
      {props.children}
    </div>
  );
}

export type Tone = "g" | "a" | "r" | "b" | "n";
const toneVar: Record<Tone, string> = { g: "var(--green)", a: "var(--amber)", r: "var(--red)", b: "var(--blue)", n: "var(--dim)" };

/** 0..1 fill; `limit` (0..1) draws the limit marker. */
export function Meter({ fill, tone, limit }: { fill: number; tone: Tone; limit?: number }) {
  const w = Math.max(0, Math.min(1, fill)) * 100;
  return (
    <div className="meter">
      <i style={{ width: `${w}%`, background: toneVar[tone] }} />
      {limit !== undefined && <b style={{ left: `${Math.min(1, limit) * 100}%` }} />}
    </div>
  );
}

export function Pill({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`pill p-${tone}`}>{children}</span>;
}

/** Evidence label (style checklist item 7). */
export function Tag({ kind }: { kind: "validated" | "heuristic" | "model" | "live" | "read-only" }) {
  const cls = kind === "validated" ? "tag validated" : kind === "live" ? "tag live" : "tag";
  return <span className={cls}>{kind}</span>;
}

export function RuleId({ id }: { id: string }) {
  return <span className="rule">{id}</span>;
}

export function Dot({ tone }: { tone: Tone }) {
  return <span className={`dot ${tone}`} />;
}

export function Badge({ n, hot }: { n?: number | null; hot?: boolean }) {
  if (!n) return null;
  return <span className={hot ? "badge hot" : "badge"}>{n}</span>;
}

/** Sub-tabs as pills. The parent keeps the value in the URL hash (see useRoute). */
/** Second-level view switch inside a panel (an underline, lighter than the SubTabs pills). */
export function ITabs<T extends string>({ items, value, onChange }: { items: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="itabs" role="tablist" style={{ borderBottom: "none" }}>
      {items.map((x) => <button key={x.id} role="tab" aria-selected={value === x.id} className={value === x.id ? "on" : ""} onClick={() => onChange(x.id)}>{x.label}</button>)}
    </div>
  );
}

export function SubTabs<T extends string>({ items, value, onChange }: { items: { id: T; label: string; badge?: number }[]; value: T; onChange: (id: T) => void }) {
  return (
    <div className="subtabs" role="tablist">
      {items.map((i) => (
        <button key={i.id} role="tab" aria-selected={i.id === value} className={i.id === value ? "on" : ""} onClick={() => onChange(i.id)}>
          {i.label}<Badge n={i.badge} />
        </button>
      ))}
    </div>
  );
}

export type Column<R> = { key: string; label: ReactNode; render: (r: R) => ReactNode; align?: "r"; title?: string; /** A class for its cells, for a page that hides some columns. */ cls?: string;
  /** What the column sorts by; with it, a click on the header sorts (up, down, the page's own order). */ sort?: (r: R) => SortVal };
export type Sorter<R> = { rows: R[] | null | undefined; at: Sort; click: (key: string) => void };

/** One column title; with a `sort` it is a button. */
export function Th<R>({ c, s }: { c: Column<R>; s: Sorter<R> }) {
  const on = s.at?.key === c.key;
  const cls = [c.align, c.cls].filter(Boolean).join(" ") || undefined;
  if (!c.sort) return <th className={cls} title={c.title}>{c.label}</th>;
  return <th className={cls} title={c.title} aria-sort={on ? (s.at!.desc ? "descending" : "ascending") : undefined}>
    <button className={`th-sort ${on ? "on" : ""}`} title={c.title ?? "Sort"} onClick={() => s.click(c.key)}>{c.label}<i>{on ? (s.at!.desc ? "▼" : "▲") : "↕"}</i></button></th>;
}

/** The rows in the order he clicked. FitTable sorts before it pages and hands the result to Table as `sorter`. */
export function useSorted<R>(columns: Column<R>[], rows: R[] | null | undefined): Sorter<R> {
  const [at, setAt] = useState<Sort>(null);
  const val = at ? columns.find((c) => c.key === at.key)?.sort : undefined;
  const out = useMemo(() => (rows && val ? sortRows(rows, val, at!.desc) : rows), [rows, at]);   // eslint-disable-line react-hooks/exhaustive-deps
  return { rows: out, at, click: (key) => setAt((s) => nextSort(s, key)) };
}

export type TableProps<R> = { sorter?: Sorter<R>; columns: Column<R>[]; rows: R[] | null | undefined; rowKey: (r: R) => string; onRowClick?: (r: R) => void; selected?: string | null; empty?: string; missingWhy?: string };

/** Table: rows open the drawer via onRowClick; `selected` highlights a row. */
export function Table<R>(props: TableProps<R>) {
  const { columns } = props;
  const own = useSorted(columns, props.sorter ? null : props.rows), s = props.sorter ?? own;
  const rows = props.sorter ? props.rows : own.rows;
  return (
    <table>
      <thead>
        <tr>{columns.map((c) => <Th key={c.key} c={c} s={s} />)}</tr>
      </thead>
      <tbody>
        {rows == null ? (
          <tr><td className="empty" colSpan={columns.length}><Missing why={props.missingWhy ?? "not loaded"} /> {props.missingWhy ?? "Not loaded"}</td></tr>
        ) : rows.length === 0 ? (
          <tr><td className="empty" colSpan={columns.length}>{props.empty ?? "Nothing here."}</td></tr>
        ) : (
          rows.map((r) => {
            const k = props.rowKey(r);
            const cls = [props.onRowClick ? "click" : "", props.selected === k ? "sel" : ""].join(" ").trim();
            return (
              <tr key={k} className={cls || undefined} onClick={props.onRowClick ? () => props.onRowClick!(r) : undefined}>
                {columns.map((c) => <td key={c.key} className={[c.align, c.cls].filter(Boolean).join(" ") || undefined}>{c.render(r)}</td>)}
              </tr>
            );
          })
        )}
      </tbody>
    </table>
  );
}

/** Heatmap table: P&L cells tinted green/red by size against the largest cell (token colours only). */
export type HeatRow = { key: string; label: ReactNode; title?: string; strong?: boolean; cells: number[]; cellTitle: (j: number) => string };
export function HeatTable({ corner, cols, rows }: { corner: ReactNode; cols: { key: string; label: ReactNode; title?: string }[]; rows: HeatRow[] }) {
  const full = Math.max(1, ...rows.flatMap((r) => r.cells.map(Math.abs)));
  return (
    <table className="heat">
      <thead><tr><th>{corner}</th>{cols.map((c) => <th key={c.key} className="r" title={c.title}>{c.label}</th>)}</tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.key} style={r.strong ? { fontWeight: 600 } : undefined}>
          <td className={r.strong ? "" : "muted"} title={r.title}>{r.label}</td>
          {r.cells.map((v, j) => {
            const w = Math.round(Math.min(Math.abs(v) / full, 1) * 40);
            const bg = `color-mix(in srgb, var(${v >= 0 ? "--green" : "--red"}) ${w}%, transparent)`;
            return <td key={j} className={`r num ${signClass(v)}`} style={{ background: bg }} title={r.cellTitle(j)}>{pnl(v)}</td>;
          })}
        </tr>
      ))}</tbody>
    </table>
  );
}

/** Right-hand drawer (372 px). Esc closes it. */
export function Drawer({ title, sub, onClose, children }: { title: ReactNode; sub?: ReactNode; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <aside className="drawer" aria-label="details">
      <div className="dh">
        <div><h2>{title}</h2>{sub && <div className="muted" style={{ fontSize: 11.5, marginTop: 2 }}>{sub}</div>}</div>
        <button className="x" onClick={onClose} aria-label="close">✕</button>
      </div>
      {children}
    </aside>
  );
}

/** Read-only text to copy into TWS (orders/alerts are never placed from here). */
export function TwsText({ text }: { text: string }) {
  return <div><span className="tag">read-only</span><pre className="tws">{text}</pre></div>;
}

/** Freshness of one source for a panel header (style checklist item 6). */
/** 8 Dec: "pending" = asked, the other side isn't ready (IBKR still building a Flex statement): amber, never red. */
/** 13 Dec (sync audit #3): `view` = the Data sources status for the same source (adds "behind"); chips follow it first. */
export type FreshView = { state: "fresh" | "behind" | "stale" | "never" | "failed" | "waiting" | "optional" | null; text?: string | null; tone?: string | null; behind?: number | null; why?: string | null; as_of?: string | null; source_id?: string; label?: string };
export type FreshState = { label: string; state: "ok" | "stale" | "pending" | "failed" | "missing" | "optional"; age_min: number | null; error: string | null; last_ok: string | null; note?: string | null; source?: string; as_of?: string | null; optional?: boolean; view?: FreshView | null };
const freshTone: Record<FreshState["state"], Tone> = { ok: "g", stale: "a", pending: "a", failed: "r", missing: "n", optional: "n" };
const viewTone: Record<string, Tone> = { fresh: "g", behind: "a", stale: "a", waiting: "a", failed: "r", never: "n", optional: "n" };
/** The chip's tone: the Data sources view when there is one (behind = amber), else the source's own state. */
export function freshToneOf(f: FreshState | null | undefined): Tone {
  if (!f) return "n";
  const v = f.view?.state;
  return v && viewTone[v] ? viewTone[v] : freshTone[f.state];
}
/** 11 Dec: the date the data is FOR ("10 Dec"), from a source's as_of (a date or an ISO time). Null when unknown. */
export function asOfShort(as_of?: string | null): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(as_of ?? "");
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return `${d.getDate()} ${d.toLocaleString("en-AU", { month: "short" })}`;
}
/** Grok 8 Dec: a pending chip reads "waiting · to 4 Dec" (the full note is in the tooltip), not "Flex Flex waiting on IBKR · through 2026-12-04". */
export function pendingShort(note?: string | null): string {
  const m = /through (\d{4})-(\d{2})-(\d{2})/.exec(note ?? "");
  if (!m) return "waiting";
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return `waiting · to ${d.getDate()} ${d.toLocaleString("en-AU", { month: "short" })}`;
}
/** A source's freshness. Click it to refresh just that source (when the hub has a step for it). */
export function FreshChip({ f, label, onRefresh }: { f: FreshState | null | undefined; label?: string; onRefresh?: () => void }) {
  const name = label ?? f?.label ?? "source";
  const tone = freshToneOf(f);
  const behind = f?.view?.state === "behind";
  const cls = tone === "a" ? "chip warn" : tone === "r" ? "chip bad" : "chip";
  const asOf = asOfShort(f?.view?.as_of ?? f?.as_of);
  const tip0 = !f ? "never fetched" : f.state === "optional" ? "optional: a manual tool, never needed" : f.state === "pending" ? (f.note ?? "waiting") : f.error ?? (f.last_ok ? `last update ${f.last_ok}` : "never fetched");
  const tipV = f?.view?.text && f.view.state !== "fresh" ? `Data sources: ${f.view.text}${f.view.why ? ` (${f.view.why})` : ""}\n` : "";
  const tip = tipV + (asOf ? `${tip0}\nData as of ${f?.view?.as_of ?? f?.as_of}` : tip0);
  const click = onRefresh ?? (f?.source && SOURCE_STEP[f.source] ? () => { refreshSource(f.source!); } : undefined);
  return (
    <span className={`${cls}${click ? " clickable" : ""}`} title={click ? `${tip}\nClick to refresh this source` : tip} onClick={click} role={click ? "button" : undefined}>
      <Dot tone={tone} />{name}{" "}
      {!f || f.state === "missing" ? <Missing why="never fetched" /> : f.state === "optional" ? <span className="muted">optional</span> : f.state === "failed" ? "failed" : f.state === "pending" ? pendingShort(f.note) : behind ? (f.view?.behind ? `${f.view.behind} behind` : "behind") : age(f.age_min)}
      {asOf && f?.state !== "missing" && <span className="asof" title={`Data as of ${f?.view?.as_of ?? f?.as_of}`}>· {asOf}</span>}
    </span>
  );
}

/** A one-line alert across a panel: red = act now, amber = check, green = all clear, blue = info. */
export function Banner({ tone, title, children }: { tone: Tone; title: ReactNode; children?: ReactNode }) {
  return (
    <div className={`banner b-${tone}`} role={tone === "r" ? "alert" : "status"}>
      <b>{title}</b>{children && <div className="bb">{children}</div>}
    </div>
  );
}

/** 13 Dec (sync audit #1): the FLY engine's own yes/no for a family or card. Same pill on the Index board, Session Check
 *  and the Index strategy map; the short word shows, the full reason is in the tooltip. Null for A14/F49 (no engine). */
export type Engine = { source?: string; state: "ok" | "wait" | "skip" | "missing"; decision?: string | null; label?: string | null; why?: string | null; text?: string | null; key?: string | null };
const engineTone: Record<string, Tone> = { ok: "g", wait: "a", skip: "r", missing: "n" };
export function engineShort(e: Engine): string { return (e.text ?? `FLY says ${e.state}`).split(" · ")[0].replace(/^FLY says /, "FLY: ").replace(/^FLY verdict missing$/, "FLY: missing"); }
export function EnginePill({ e, style }: { e: Engine | null | undefined; style?: CSSProperties }) {
  if (!e) return null;
  return <span className={`pill p-${engineTone[e.state] ?? "n"}`} style={{ whiteSpace: "nowrap", flexShrink: 0, ...style }}
    title={`${e.text ?? engineShort(e)}${e.label ? `\nFLY label: ${e.label}` : ""}\nThe FLY engine's own verdict (its size and state come from the session gates).`}>{engineShort(e)}</span>;
}
/** 13 Dec (sync audit #6): the snapshot's per-family VIX gate: pass | one_size_down | blocked | missing (never a pass). */
export const GATE_LABEL: Record<string, string> = { pass: "pass", one_size_down: "1 size down", blocked: "blocked", missing: "missing", watch: "watch only" };
export const GATE_TONE: Record<string, Tone> = { pass: "g", one_size_down: "a", blocked: "r", missing: "n", watch: "n" };
