// Book → Limits → Risk budget (C24): what every holding of every strategy loses when it goes badly, in one bar per account against one line.
// The line is a limit like the others: it is typed on the Limits page, warns there and beside Send to Stage, and stops nothing.
import { useState } from "react";
import { Panel, Pill, Tag, type Tone } from "../../../ui/components";
import { num, pct } from "../../../ui/fmt";
import { go } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { sayStand, slices, stand, withWaiting, type BAcct, type Budget, type Stand } from "./budgetSum";
import { Head, State, usePaged } from "./common";
import { useRisk, type Meta } from "./data";

const TONE: Record<Stand, Tone> = { over: "r", near: "a", ok: "g", unknown: "a", off: "n" };
export const HUE: Record<string, string> = { index: "--blue", stock_options: "--violet", dips: "--teal", stocks: "--amber", funds: "--dim", hedges: "--green" };
const usd = (v: number) => `${v < 0 ? "−" : ""}$${Math.abs(Math.round(v)).toLocaleString("en-US")}`;
const HOW = "Options: the same bad result as the limit for one trade, such as 28% of its margin for an A14, its stop and 40% more for a trade that has one, or everything paid for a spread, and never less than it has lost already. A stock: 20% down. Index funds, bonds, gold, commodity and managed futures funds: 10% down. "
  + "A short MES takes away from what you hold long. A judgement, not a forecast: they rarely all go wrong together.";

export default function BudgetView() {
  const { account, refreshTick } = useHub();
  const { data, err } = useRisk<Budget & Meta>("/api/risk/budget", {}, refreshTick);
  const [at, setAt] = useState<string | null>(null), [sleeve, setSleeve] = useState<string | null>(null);
  const d = data?.status === "ok" ? data : null, accts = d?.accounts.filter((a) => account === "All" || a.id === account) ?? [], cur = accts.find((a) => a.id === at) ?? accts[0];
  const mine = d && cur ? d.rows.filter((r) => r.account === cur.id && (!sleeve || r.sleeve === sleeve)) : [], [rows, pager] = usePaged(mine, 15);
  if (!d) return <State m={data} err={err} />;
  if (!cur) return <Panel title="Risk budget"><p className="muted">Nothing held in this account.</p></Panel>;
  const biggest = Math.max(1, ...mine.map((r) => Math.abs(r.usd ?? 0))), out = d.left_out.filter((x) => x.account === cur.id), mySlices = slices(d, cur);
  return (
    <div className="bg fit">
      <Panel title="If every trade went badly at once" info={HOW} right={<Head m={data} extra={<Tag kind="heuristic" />} />}>
        <div className="bg-a">{accts.map((a) => <Bar key={a.id} d={d} a={a} on={a.id === cur.id} pick={() => { setAt(a.id); setSleeve(null); }} />)}</div>
        <div className="bg-s">{mySlices.map((s) => (
          <button key={s.key} className={sleeve === s.key ? "on" : ""} aria-pressed={sleeve === s.key} onClick={() => setSleeve(sleeve === s.key ? null : s.key)}>
            <i style={{ background: `var(${HUE[s.key]})` }} /><span>{s.label}</span><em className="muted">{s.n} held{s.unknown ? `, ${s.unknown} without a figure` : ""}</em><b className="num">{s.pct == null ? "—" : pct(s.pct)}</b><b className="num muted">{usd(s.usd)}</b></button>))}</div>
        <p className="muted bg-f">A trade with a stop counts at that stop and 40% more. It does not cover a gap overnight, which can cost more: see the crash limit. Over the line is a warning here and on Send to Stage, never a stop. <button className="link" onClick={() => go("risk", "limits")}>Change the line →</button>{out.length > 0 && <span className="wa" title={out.map((x) => `${x.name}: ${x.why}`).join("\n")}> {out.length} not counted</span>}</p>
      </Panel>
      <Panel title={`${sleeve ? d.sleeves.find((s) => s.key === sleeve)?.label : "Everything"} in ${cur.id}`} right={pager} info="Each holding's own bad result. Hover a row to see how it was worked out.">
        <div className="bg-r">{rows?.map((r) => (
          <div key={r.id} title={`${r.name}: ${r.how}`}><span className="clip1">{r.name}</span><u><i style={{ width: `${(100 * Math.abs(r.usd ?? 0)) / biggest}%`, background: `var(${HUE[r.sleeve]})` }} /></u>
            <b className={`num ${r.usd == null ? "wa" : ""}`}>{r.usd == null ? "no figure" : usd(r.usd)}</b><em className="muted clip1">{r.how}</em></div>))}
          {!mine.length && <p className="muted">Nothing held.</p>}</div>
      </Panel>
    </div>
  );
}

function Bar({ d, a, on, pick }: { d: Budget; a: BAcct; on: boolean; pick: () => void }) {
  const ss = slices(d, a), used = a.nav ? (100 * a.usd) / a.nav : null, gross = ss.reduce((t, s) => t + Math.max(s.pct ?? 0, 0), 0), top = Math.max(gross, a.limit ?? 0, a.trial ?? 0, 1) * 1.1, st = stand(a), next = withWaiting(d.waiting, a.id, used, a.nav, a.limit);
  return (
    <button className={on ? "on" : ""} onClick={pick} aria-pressed={on}>
      <span className="bg-n"><b>{a.id}</b><strong className={`num ${st === "over" ? "dn" : ""}`}>{used == null ? "—" : `${a.unknown ? "at least " : ""}${num(used, 1)}%`}</strong><span className="muted num">of the account, {usd(a.usd)}</span><Pill tone={TONE[st]}>{sayStand(a)}</Pill></span>
      {next && <span className={`num ${next.over ? "wa" : "muted"}`} title="Tickets on Stage or in TWS that haven't filled. The bar is what you hold.">{next.text}</span>}
      <span className="bg-b">{ss.filter((s) => (s.pct ?? 0) > 0).map((s) => <i key={s.key} title={`${s.label}: ${pct(s.pct)}`} style={{ width: `${(100 * s.pct!) / top}%`, background: `var(${HUE[s.key]})` }} />)}
        {a.limit != null && <u style={{ left: `${(100 * a.limit) / top}%` }}><em className="num">{num(a.limit, Number.isInteger(a.limit) ? 0 : 1)}%</em></u>}
        {a.trial != null && a.trial !== a.limit && <u className="try" title="The value you are trying on the Limits page" style={{ left: `${(100 * a.trial) / top}%` }} />}</span>
    </button>
  );
}
