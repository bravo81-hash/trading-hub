// Session step 4: the orders from this session (tick each one once it is placed in TWS, or drop it), the checks before
// you finish, the session log, and the book now against when the session started. "Finish session" closes the day.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Missing, Pill, TwsText } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { pnl } from "../../ui/fmt";
import { Chart } from "../../ui/Chart";
import { go } from "../../ui/route";
import { tok, type J } from "../market/data";
import { useStepKeys } from "./common";

type Q = { data: J | null; err: string | null; loading: boolean; reload: () => void };
const ST: Record<string, { tone: Tone; label: string }> = {
  to_place: { tone: "a", label: "to place" }, placed: { tone: "g", label: "placed" }, dropped: { tone: "n", label: "dropped" }, passed: { tone: "n", label: "not today" },
  done: { tone: "g", label: "done" }, skipped: { tone: "a", label: "skipped" }, open: { tone: "n", label: "reopened" } };
const MARK: Record<string, string> = { ok: "✓", warn: "!", fail: "✕", missing: "?" };

export function Wrap({ q, onChange }: { q: Q; onChange: () => void }) {
  const d: J = q.data;
  const [msg, setMsg] = useState<string | null>(null);
  useStepKeys({}, []);
  if (!d) return <div className="panel"><Missing why={q.err ?? "loading"} /> {q.err ?? "Loading the session log…"}</div>;
  const entries: J[] = d.entries ?? [];
  const orders = entries.filter((e) => e.kind === "entry" && e.status !== "passed");
  const set = (e: J, status: string) => postJSON("/api/session/log", { kind: e.kind, key: e.key, label: e.label, status, note: e.note, account: e.account })
    .then(() => { setMsg(null); onChange(); }).catch((x) => setMsg(x.message));
  const finish = () => postJSON("/api/session/finish").then(() => { setMsg(null); onChange(); }).catch((x) => setMsg(x.message));
  const open = d.ends.filter((x: J) => x.state !== "ok").length;
  return (
    <div className="sx-body" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gridTemplateRows: "auto minmax(0, 1fr) auto" }}>
      <div style={{ gridColumn: "1 / 3" }}>
        {d.staging_enabled ? <Banner tone="b" title="Staging is on">Orders sent from Index or step 3 wait on the Stage tab for your confirm; you still press Transmit in TWS. <a onClick={() => go("stage")}>Open Stage →</a></Banner>
          : <Banner tone="a" title="Staging is off until the cutover week ends">The hub sends no orders. Copy each order into TWS, then tick it here.</Banner>}
      </div>
      <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
        <div className="ph"><h3>New orders from this session</h3><span className="muted" style={{ fontSize: 11.5 }}>{orders.filter((e) => e.status === "placed").length} placed · {orders.filter((e) => e.status === "to_place").length} to place</span></div>
        {!orders.length && <div className="muted">No new entries added today. Closes from step 2 are in the log on the right.</div>}
        {orders.slice(0, 4).map((e) => (
          <div key={e.key} className="card" style={{ display: "grid", gridTemplateColumns: "auto minmax(0, 1fr) auto", gap: "4px 10px", alignItems: "center" }}>
            <Pill tone={ST[e.status]?.tone ?? "n"}>{ST[e.status]?.label ?? e.status}</Pill>
            <b style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{e.label}</b>
            <span style={{ display: "flex", gap: 6 }}>
              {e.status === "to_place" && <><button className="btn" onClick={() => navigator.clipboard?.writeText(e.data?.text ?? "")}>Copy</button>
                <button className="btn primary" onClick={() => set(e, "placed")}>Placed ✓</button><button className="btn" onClick={() => set(e, "dropped")}>Drop</button></>}
              {e.status !== "to_place" && <button className="btn" onClick={() => set(e, "to_place")}>Undo</button>}
            </span>
            {e.status === "to_place" && e.data?.text && <div style={{ gridColumn: "1 / 4" }}><TwsText text={e.data.text} /></div>}
          </div>
        ))}
        {orders.length > 4 && <div className="note">+{orders.length - 4} more</div>}
        {d.tickets?.length > 0 && <div className="note">Stage tickets today: {d.tickets.map((t: J) => `#${t.id} ${t.name} (${t.status})`).join(" · ")}</div>}
        <div className="ph" style={{ marginTop: 6 }}><h3>Before you finish</h3><span className="muted" style={{ fontSize: 11.5 }}>{open ? `${open} open` : "all clear"}</span></div>
        <div className="sx-log">
          {d.ends.map((x: J) => (
            <div key={x.label} title={x.why ?? ""}><span className={x.state === "ok" ? "up" : x.state === "missing" ? "muted" : "wa"}>{MARK[x.state]}</span>
              <span>{x.label}</span><Pill tone={x.state === "ok" ? "g" : x.state === "missing" ? "n" : "a"}>{x.value ?? "unknown"}</Pill></div>))}
        </div>
      </div>
      <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
        <div className="ph"><h3>Session log</h3><span className="muted" style={{ fontSize: 11.5 }}>{d.day ? `started ${String(d.day.started).slice(11, 16)} ET` : "starts when you open step 1 in market hours"}</span></div>
        <div className="sx-log" style={{ maxHeight: "40%", overflow: "hidden" }}>
          {d.day?.verdict && <div><span className="muted num">{String(d.day.started).slice(11, 16)}</span><span>Check: <b>{d.day.verdict.label}</b></span><Pill tone="n">auto</Pill></div>}
          {entries.slice(-7).map((e) => (
            <div key={`${e.kind}${e.key}`} title={e.note ?? ""}><span className="muted num">{String(e.ts).slice(11, 16)}</span>
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{e.label}{e.note ? <span className="muted"> · “{e.note}”</span> : null}</span>
              <Pill tone={ST[e.status]?.tone ?? "n"}>{ST[e.status]?.label ?? e.status}</Pill></div>))}
          {!entries.length && !d.day && <div className="muted" style={{ gridTemplateColumns: "1fr" }}>Nothing logged today.</div>}
        </div>
        <Book start={d.book_start} now={d.book_now} />
      </div>
      <div className="sx-next" style={{ gridColumn: "1 / 3" }}>
        <span className="keys">{msg ? <span className="dn">{msg}</span> : d.day?.finished ? `Session finished at ${String(d.day.finished).slice(11, 16)} ET.` : "Every due trade done or skipped with a note, every order placed or dropped, then finish."}</span>
        <span style={{ flex: 1 }} />
        <button className="btn" onClick={() => go("session", "enter")}>Back to entries</button>
        <button className="go grn" onClick={finish} disabled={!d.day}>{d.day?.finished ? "Finished ✓" : "Finish session"}</button>
      </div>
    </div>
  );
}

function Book({ start, now }: { start: J | null; now: J | null }) {
  const opt = useMemo<echarts.EChartsOption | null>(() => {
    if (!now?.xs) return null;
    const pts = (b: J) => b.xs.map((x: number, i: number) => [100 * x, b.today[i]]);
    return {
      grid: { left: 50, right: 10, top: 20, bottom: 22 }, legend: { top: 0, right: 0, itemHeight: 2, textStyle: { fontSize: 11 } }, tooltip: { trigger: "axis" },
      xAxis: { type: "value", axisLabel: { formatter: (v: number) => `${v > 0 ? "+" : ""}${v}%` } }, yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${(v / 1000).toFixed(0)}k` } },
      series: [...(start?.xs ? [{ type: "line" as const, name: "session start", data: pts(start), lineStyle: { color: tok("--dim"), type: "dashed" as const } }] : []),
        { type: "line" as const, name: "now", data: pts(now), lineStyle: { color: tok("--blue"), width: 2 },
          markLine: { symbol: "none", silent: true, label: { show: false }, lineStyle: { color: tok("--muted") }, data: [{ yAxis: 0 }, { xAxis: 0 }] } }],
    };
  }, [start, now]);
  const row = (label: string, k: string) => <div><b>{label}</b>{start ? `${pnl(start[k]) ?? "—"} → ` : ""}<span>{pnl(now?.[k]) ?? "—"}</span></div>;
  return (
    <>
      <div className="ph" style={{ marginTop: 4, marginBottom: 2 }}><h3>Book: session start → now</h3><span className="muted" style={{ fontSize: 11 }}>Greeks and curve: the hub's model, not IBKR's</span></div>
      <div className="sx-pt" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>{row("Δ $ per 1%", "delta_1pct")}{row("Θ / day", "theta")}{row("Vega / pt", "vega")}</div>
      {opt ? <Chart option={opt} style={{ flex: 1, height: "auto", minHeight: 110 }} /> : <div className="muted"><Missing why="no option marks yet" /> Book not priced yet.</div>}
    </>
  );
}
