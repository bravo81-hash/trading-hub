// 11 Dec 2026 (Bhavik): System → Data sources. Every source the hub reads, one dense row each: provider badge, last
// refresh (ET and Melbourne), the date its data is for, a status pill and its own Refresh with a live progress bar.
// Refresh all shows one overall bar. Both bars are the update runner's real progress (polled every second while running).
import { useEffect, useRef, useState } from "react";
import { getJSON } from "../../ui/api";
import { Info, Missing, Panel, Pill } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { useHub } from "../../shell/context";
import { startRefresh } from "../../shell/Refresh";

type When = { iso: string; et: string; mel: string } | null;
type Status = { state: "fresh" | "behind" | "stale" | "never" | "optional" | "failed" | "waiting"; text: string; tone: string; why?: string | null; behind?: number };
export type SourceRow = {
  id: string; label: string; provider: string; step: string | null; step_label: string | null; feeds: string;
  last: When; as_of: string | null; status: Status; detail?: string | null; refreshing: boolean; step_state: string | null; pct: number | null;
};
type Prog = { running: boolean; done: number; total: number; pct: number; current: string | null; current_label: string | null; steps: Record<string, number | null>; source?: string | null; started?: string | null; finished?: string | null };
export type SourcesPayload = { sources: SourceRow[]; counts: Record<string, number>; progress: Prog; now: When; last_session: string; next_auto: When; session: string };

const TONE: Record<string, Tone> = { ok: "g", warn: "a", bad: "r", dim: "n" };
const PROV: Record<string, string> = { TWS: "prov-tws", Yahoo: "prov-yahoo", CBOE: "prov-cboe", Flex: "prov-flex", File: "prov-file", Web: "prov-web" };
const PROV_TIP: Record<string, string> = {
  TWS: "Interactive Brokers TWS, read-only client 50", Yahoo: "Yahoo Finance (free, delayed closes)", CBOE: "CBOE index files",
  Flex: "IBKR Flex statements (built overnight by IBKR)", File: "A file on this PC (ONE export, saved model)", Web: "A public web page",
};

function asOfText(a: string | null): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(a ?? "");
  if (!m) return a;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const wd = d.toLocaleString("en-AU", { weekday: "short" });
  return `${wd} ${d.getDate()} ${d.toLocaleString("en-AU", { month: "short" })}${m[4] ? ` ${m[4]}:${m[5]}` : ""}`;
}

/** A thin bar: a number fills it; null (no estimate yet) animates as indeterminate. */
function Bar({ pct, tone = "b", big = false }: { pct: number | null; tone?: Tone; big?: boolean }) {
  const col = { g: "var(--green)", a: "var(--amber)", r: "var(--red)", b: "var(--blue)", n: "var(--dim)" }[tone];
  return (
    <div className={`dsbar${big ? " big" : ""}${pct == null ? " indet" : ""}`} role="progressbar" aria-valuenow={pct == null ? undefined : Math.round(pct * 100)} aria-valuemin={0} aria-valuemax={100}>
      <i style={{ width: pct == null ? "35%" : `${Math.max(3, Math.min(100, pct * 100))}%`, background: col }} />
    </div>
  );
}

export function useSources(demo?: SourcesPayload | null) {
  const [data, setData] = useState<SourcesPayload | null>(demo ?? null);
  const [err, setErr] = useState<string | null>(null);
  const [kick, setKick] = useState(0);
  const until = useRef(0);   // keep polling briefly after a click, until the run shows up
  useEffect(() => {
    if (demo) return;
    let live = true;
    let t: ReturnType<typeof setTimeout> | undefined;
    const tick = () => getJSON<SourcesPayload>("/api/system/sources").then((d) => {
      if (!live) return;
      setData(d); setErr(null);
      if (d.progress.running || Date.now() < until.current) t = setTimeout(tick, 1000);
    }).catch((e) => { if (live) { setErr(String(e.message ?? e)); t = setTimeout(tick, 5000); } });
    void tick();
    return () => { live = false; if (t) clearTimeout(t); };
  }, [kick, demo]);
  const poke = () => { until.current = Date.now() + 4000; setKick((k) => k + 1); };
  return { data, err, poke };
}

export function DataSources({ demo }: { demo?: SourcesPayload | null }) {
  const { account } = useHub();
  const { data, err, poke } = useSources(demo);
  const [asked, setAsked] = useState<string | null>(null);
  if (!data) return <Panel title="Data sources"><Missing why={err ?? "loading"} /></Panel>;
  const p = data.progress;
  const rows = data.sources;
  const c = data.counts;
  const go = (opts: { scope?: string; steps?: string[] }, label: string) => { setAsked(label); void startRefresh({ ...opts, account }).then(poke); };
  const half = Math.ceil(rows.length / 2);
  const bad = (c.failed ?? 0) + (c.never ?? 0);
  const warn = (c.behind ?? 0) + (c.stale ?? 0) + (c.waiting ?? 0);
  return (
    <div className="ds">
      <div className="ds-top">
        <div className="panel kpi"><div className="lab">Fresh</div><div className="val up">{c.fresh ?? 0}<span className="ds-of"> / {rows.length}</span></div><div className="sub">optional {c.optional ?? 0}</div></div>
        <div className="panel kpi" title="Daily data older than the last finished session, or older than its limit in the session"><div className="lab">Behind / stale</div><div className={`val ${warn ? "wa" : "up"}`}>{warn}</div><div className="sub">last session {asOfText(data.last_session)}</div></div>
        <div className="panel kpi" title="Failed on its last try, or never fetched on this hub"><div className="lab">Failed / never</div><div className={`val ${bad ? "dn" : "up"}`}>{bad}</div><div className="sub">{c.failed ?? 0} failed · {c.never ?? 0} never</div></div>
        <div className="panel kpi" title="The hub refreshes by itself on start, on the first TWS connect, 5 min after the close and on its timer"><div className="lab">Next automatic</div>
          <div className="val ds-when">{data.next_auto ? data.next_auto.et : "off"}</div><div className="sub">{data.next_auto ? data.next_auto.mel : "timer off in Settings"}</div></div>
        <div className="panel kpi ds-all">
          <div className="ds-allhead">
            <div className="lab">Refresh all <Info text="Quick: everything that changes in a session (about 2 min). Everything adds expected moves and Find ideas (about 20 min). TWS steps run one at a time; web sources alongside." /></div>
            <div className="ds-btns">
              <button className="btn" disabled={p.running} onClick={() => go({ scope: "quick" }, "quick")}>Quick</button>
              <button className="btn primary" disabled={p.running} onClick={() => go({ scope: "all" }, "all")}>Everything</button>
            </div>
          </div>
          <Bar pct={p.running ? p.pct : p.finished ? 1 : 0} tone={p.running ? "b" : "g"} big />
          <div className="sub ds-line">{p.running
            ? <><b className="num">{Math.round(p.pct * 100)}%</b> · step {Math.min(p.done + 1, p.total)}/{p.total}{p.current_label ? ` · ${p.current_label}` : ""}</>
            : p.finished ? <>Last run done · {p.done}/{p.total} steps</> : <>No run yet {asked ? "· starting…" : ""}</>}</div>
        </div>
      </div>
      <div className="ds-grid">
        {[rows.slice(0, half), rows.slice(half)].map((part, k) => (
          <div className="panel ds-col" key={k}>
            <div className="ds-row ds-head"><span>Source</span><span title="Last refresh, in US Eastern time and Melbourne time">Last refresh</span><span>Data as of</span><span>Status</span><span /></div>
            {part.map((r) => <SourceLine key={r.id} r={r} busy={p.running} onRefresh={() => r.step && go({ steps: [r.step] }, r.id)} />)}
          </div>
        ))}
      </div>
    </div>
  );
}

function SourceLine({ r, busy, onRefresh }: { r: SourceRow; busy: boolean; onRefresh: () => void }) {
  const tone = TONE[r.status.tone] ?? "n";
  const tip = [r.label, r.feeds && `Feeds: ${r.feeds}`, r.step_label && `Refresh step: ${r.step_label}`, r.detail && `Detail: ${r.detail}`,
    r.status.why && `Status: ${r.status.why}`].filter(Boolean).join("\n");
  const running = r.step_state === "running";
  return (
    <div className={`ds-row${r.refreshing ? " on" : ""}`} title={tip}>
      <span className="ds-src"><span className={`prov ${PROV[r.provider] ?? "prov-web"}`} title={PROV_TIP[r.provider]}>{r.provider}</span><b>{r.label}</b></span>
      <span className="ds-last">{r.last ? <><span className="num">{r.last.et}</span><span className="num muted">{r.last.mel}</span></> : <span className="muted">never</span>}</span>
      <span className={`num ds-asof${r.status.state === "behind" ? " wa" : ""}`}>{asOfText(r.as_of) ?? <span className="muted">—</span>}</span>
      <span><Pill tone={tone}>{r.status.text}</Pill></span>
      <span className="ds-act">
        {r.refreshing ? <span className="ds-prog"><Bar pct={running ? r.pct : 0} tone={running ? "b" : "n"} /><span className="ds-pt num">{running ? (r.pct == null ? "…" : `${Math.round(r.pct * 100)}%`) : "queued"}</span></span>
          : r.step ? <button className="btn ds-btn" onClick={onRefresh} title={busy ? `Queue ${r.step_label} next in the running refresh` : `Refresh: ${r.step_label}`}>{busy ? "Queue" : "Refresh"}</button>
          : <span className="muted ds-auto" title="Refreshes by itself (its own loop or another page)">auto</span>}
      </span>
    </div>
  );
}
