// One Refresh, at the right end of the data line on every screen (23 Dec 2026; before, a Refresh all, a button per tab and
// a fetch button on most pages). It reads again what is not current on this screen; its menu has Quick and Everything.
// Clicking a reading on the data line refreshes that one. All drive POST /api/system/update (scope=quick|all, or steps=a,b). TWS steps run one at a time on the
// hub; web steps run alongside. When a run ends, every page reloads (the "hub:refreshed" event) and a toast lists
// what failed or was skipped.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { getJSON, postJSON } from "../ui/api";
import { age } from "../ui/fmt";
import { go } from "../ui/route";
import { refreshSteps, type RowId } from "./line";
import { useLine } from "./useLine";

export type Step = { key: string; label: string; feeds: string; tws?: boolean; state: "waiting" | "running" | "done" | "partial" | "skipped" | "failed"; detail?: string; secs?: number };
export type UpdateStatus = {
  running: boolean; scope: string | null; step: string | null; started: string | null; finished: string | null;
  steps: Step[]; progress?: { done: number; total: number }; sub?: { stage?: string; pct?: number; msg?: string };
  find_built?: string | null;
};

/** Which step refreshes a freshness source (status-bar and panel chips). Sources with no step aren't clickable. */
export const SOURCE_STEP: Record<string, string | string[]> = {
  ibkr_positions: "positions", one_report: "positions", ibkr_risk: "risk", risk_marks: "risk", ibkr_pnl: "pnl",
  ibkr_flex: "flex", index_chain: "index_chain", stocks_bars: "macro", yahoo_chains: ["positions", "held_chains"],
  yahoo: "market", stooq: "market", cboe: "market", members: "market", ishares: "market", breadth: "market",
  forexfactory: "heads", tradingview_cal: "heads", fed_fomc: "heads",
};

const SHORT: Record<string, string> = { positions: "positions", risk: "risk", pnl: "P&L", index_chain: "SPX and RUT quotes",
  fly_chains: "FLY chains", held_chains: "held options", expected: "expected moves", find: "Find ideas" };

// --- one shared store, so the button, the data line and the chips all see the same run ----------------
let cur: UpdateStatus | null = null;
let toast: { tone: "g" | "a" | "r"; text: string; lines: string[] } | null = null;
const subs = new Set<() => void>();
const emit = () => subs.forEach((f) => f());
let timer: number | null = null;
let wasRunning = false;
let mine = false;   // a run this page started: only those end in a toast (the 15-min automatic runs stay quiet)

async function poll() {
  try {
    const s = await getJSON<UpdateStatus>("/api/system/update");
    cur = s;
    if (wasRunning && !s.running) finished(s);
    wasRunning = s.running;
    emit();
    if (s.running) schedule(1500);
  } catch { schedule(5000); }
}
function schedule(ms: number) {
  if (timer != null) window.clearTimeout(timer);
  timer = window.setTimeout(() => { timer = null; void poll(); }, ms);
}
function finished(s: UpdateStatus) {
  window.dispatchEvent(new Event("hub:refreshed"));
  if (!mine) return;
  mine = false;
  const offline = s.steps.filter((x) => x.state === "skipped" && /TWS is not connected/.test(x.detail ?? ""));
  const bad = s.steps.filter((x) => x.state === "failed");
  const soft = s.steps.filter((x) => (x.state === "partial" || x.state === "skipped") && !offline.includes(x));
  const lines = [
    ...(offline.length ? [`– TWS offline: ${offline.length} TWS step${offline.length > 1 ? "s" : ""} skipped (${offline.map((x) => SHORT[x.key] ?? x.key).join(", ")})`] : []),
    ...[...bad, ...soft].map((x) => `${x.state === "failed" ? "✗" : "–"} ${x.label}${x.detail ? `: ${x.detail}` : ""}`),
  ];
  soft.push(...offline);
  toast = bad.length ? { tone: "r", text: `${bad.length} of ${s.steps.length} failed`, lines }
    : soft.length ? { tone: "a", text: `Done · ${soft.length} skipped or partial`, lines }
    : { tone: "g", text: `Read again: ${s.steps.map((x) => SHORT[x.key] ?? x.label).join(", ")}`, lines: [] };
  window.setTimeout(() => { toast = null; emit(); }, bad.length ? 15000 : 6000);
}

export async function startRefresh(opts: { scope?: string; steps?: string[]; account?: string }) {
  const q = new URLSearchParams();
  if (opts.scope) q.set("scope", opts.scope);
  if (opts.steps?.length) q.set("steps", opts.steps.join(","));
  if (opts.account && opts.account !== "All") q.set("account", opts.account);
  try {
    await postJSON(`/api/system/update?${q}`);
  } catch (e) {
    toast = { tone: "r", text: "Refresh didn't start", lines: [String((e as Error).message ?? e)] };
    emit();
    return;
  }
  wasRunning = true;
  mine = true;
  void poll();
}

export function useRefresh(): { s: UpdateStatus | null; toast: typeof toast } {
  const v = useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => cur, () => cur);
  const t = useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => toast, () => toast);
  useEffect(() => { if (cur == null) void poll(); }, []);
  return { s: v, toast: t };
}

/** Steps this run covers that are still to finish, e.g. "3 of 7 · risk". */
function stepLine(s: UpdateStatus): string {
  const p = s.progress ?? { done: s.steps.filter((x) => !["waiting", "running"].includes(x.state)).length, total: s.steps.length };
  const run = s.steps.filter((x) => x.state === "running").map((x) => SHORT[x.key] ?? x.label);
  const sub = s.sub?.stage ? ` · ${s.sub.stage} ${Math.round((s.sub.pct ?? 0) * 100)}%` : "";
  return `${Math.min(p.done + 1, p.total)} of ${p.total}${run.length ? ` · ${run.join(" + ")}` : ""}${sub}`;
}

/** The one Refresh. `needs`: the readings this screen uses, so it knows what is not current here. Key r presses it. */
export function RefreshHere({ account, needs, also = [] }: { account: string; needs: readonly RowId[]; also?: readonly string[] }) {
  const { s, toast: t } = useRefresh();
  const { line } = useLine();
  const [menu, setMenu] = useState(false);
  const [tip, setTip] = useState(false);
  const ref = useRef<HTMLSpanElement>(null);
  const running = !!s?.running;
  const p = s?.progress;
  const { steps, fixes } = refreshSteps(line, needs, also);
  const names = steps.map((k) => SHORT[k] ?? k).join(", ");
  const built = s?.find_built ? (Date.now() - Date.parse(s.find_built)) / 3_600_000 : null;
  const frac = running && p?.total ? (p.done + 0.5) / p.total : 0;
  const r = ref.current?.getBoundingClientRect();
  const press = () => { if (!running && steps.length) void startRefresh({ steps, account }); };
  const pressed = useRef(press);
  pressed.current = press;
  useEffect(() => { const f = () => pressed.current(); window.addEventListener("hub:refresh-here", f); return () => window.removeEventListener("hub:refresh-here", f); }, []);
  // the menu closes on Escape, a click outside it, or a change of page
  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(false);
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    const down = (e: MouseEvent) => { const t = e.target as Node; if (!ref.current?.contains(t) && !(t as Element).closest?.(".rfa-menu")) close(); };
    window.addEventListener("keydown", key); window.addEventListener("mousedown", down); window.addEventListener("hashchange", close);
    return () => { window.removeEventListener("keydown", key); window.removeEventListener("mousedown", down); window.removeEventListener("hashchange", close); };
  }, [menu]);
  const label = running && s ? stepLine(s) : steps.length === 1 && steps[0] === "find" ? "Find ideas" : fixes ? "Refresh what's old" : "Refresh";
  return (
    <span ref={ref} className={`rfa ${fixes && !running ? "fix" : ""}`} onMouseEnter={() => setTip(true)} onMouseLeave={() => setTip(false)}>
      <button className="btn rfa-main" disabled={running || !steps.length} onClick={press}
        title={running ? "" : steps.length ? `Reads again: ${names}${steps.includes("find") ? " (about 18 min, in the background)" : ""}\nKey r${line?.auto ? `\n\n${line.auto.text}` : ""}` : "This page uses no live data"}>
        <span className={running ? "spin" : ""}>⟳</span> <span className="rfa-l">{label}</span>
      </button>
      <button className="btn rfa-more" disabled={running} onClick={() => setMenu((m) => !m)} aria-label="refresh more">▾</button>
      {running && <i className="rfa-bar" style={{ width: `${Math.round(frac * 100)}%` }} />}
      {menu && r && createPortal(
        <div className="rfa-menu" style={{ top: r.bottom + 4, left: Math.max(8, r.right - 300) }} onMouseLeave={() => setMenu(false)}>
          <button onClick={() => { setMenu(false); void startRefresh({ scope: "quick", account }); }}>
            <b>Everything quick</b><span>Positions, risk, P&L, market, events, statements, all option quotes · about 5 min</span></button>
          <button onClick={() => { setMenu(false); void startRefresh({ scope: "all", account }); }}>
            <b>Everything</b><span>The same plus expected moves and macro, then Find ideas (about 18 min, in the background)
              {built != null && Number.isFinite(built) ? <em className={built > 24 ? "wa" : ""}> · ideas built {age(built * 60)} ago</em> : <em className="wa"> · no ideas built yet</em>}</span></button>
          <button onClick={() => { setMenu(false); go("today", "data"); }}><b>What is read when</b><span>{line?.auto?.text ?? "Every reading, its age and its source"}</span></button>
        </div>, document.body)}
      {tip && running && s && r && createPortal(
        <div className="statusbar-tip" style={{ top: r.bottom + 8, left: Math.max(8, r.left - 120) }}>
          <b>{stepLine(s)}</b>
          {s.steps.map((x) => <div key={x.key} className="rfa-row"><span className={`rfa-st ${x.state}`}>{ST[x.state]}</span>{x.label}{x.secs != null ? ` · ${Math.round(x.secs)}s` : ""}</div>)}
        </div>, document.body)}
      {t && createPortal(
        <div className={`toast t-${t.tone}`} role="status">
          <b>{t.text}</b>{t.lines.map((l) => <div key={l}>{l}</div>)}
        </div>, document.body)}
    </span>
  );
}

const ST: Record<Step["state"], string> = { waiting: "·", running: "⟳", done: "✓", partial: "◐", skipped: "–", failed: "✗" };

/** Refresh one freshness source (a clickable chip). False when the source has no refresh step. */
export function refreshSource(source: string, account?: string): boolean {
  const step = SOURCE_STEP[source];
  if (!step) return false;
  void startRefresh({ steps: Array.isArray(step) ? step : [step], account });
  return true;
}
