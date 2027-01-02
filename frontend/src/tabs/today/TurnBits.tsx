// The pictures of the "Market turned" list (C37), the same on the PC and on the phone: the four steps, the three readings, the order to close in.
import type { ReactNode } from "react";
import { pnl0, signClass } from "../../ui/fmt";
import { cut, hedgeSay, meter, STEPS, type Choice, type HedgeRow, type Signal, type Step, type TurnRow } from "./turned";

export function Strip({ step }: { step: Step }) {
  return <ol className="tn-strip">{STEPS.map((s) => <li key={s.id} className={`t-${s.tone} ${s.id === step ? "on" : ""}`} aria-current={s.id === step ? "step" : undefined}><b>{s.label}</b><span>{s.say}</span></li>)}</ol>;
}

const MARK = { g: "✓", a: "!", r: "✕" } as const;
export function Signals({ xs }: { xs: Signal[] }) {
  return <div className="tn-sig">{xs.map((s) => { const m = meter(s); return (
    <div key={s.id} className={`t-${s.state}`}><b><i>{MARK[s.state]}</i>{s.name}</b>
      <div className={`tn-bar low-${m.low}`} style={{ "--a": `${m.lines[0].at}%`, "--b": `${m.lines[m.lines.length - 1].at}%` } as React.CSSProperties}>{m.lines.map((l) => <u key={l.text} style={{ left: `${l.at}%` }}><em className="num">{l.text}</em></u>)}<i className="now" style={{ left: `${m.at}%` }} /></div>
      <span className="num">{s.text}</span></div>); })}</div>;
}

/** What to close, in order, then the hedge. `rows`: how many trades fit. */
export function Order({ groups, rows, hedge, step, open, more, act }: { groups: { id: string; title: string; say: string; rows: TurnRow[] }[]; rows: number; hedge: { rows: HedgeRow[]; why: string | null }; step: Step; open: (r: TurnRow) => void; more: (n: number) => ReactNode; act?: (r: HedgeRow) => ReactNode }) {
  const c = cut(groups, rows), total = (i: number) => groups[i].rows.length;
  return (
    <ol className="tn-order">
      {c.groups.map((g, i) => <li key={g.id} className={total(i) ? "" : "none"}><h4><i>{total(i) ? i + 1 : "✓"}</i>{g.title}<span>{total(i) ? g.say : "none past its line"}</span></h4>
        {g.rows.map((r) => <button key={`${r.id ?? r.name}`} onClick={() => open(r)} title={r.why ?? undefined}><b className="clip1">{r.name}</b><span className="muted">{r.account}</span><span className="w clip1">{r.why ?? r.label}</span><em className={`num ${signClass(r.pnl)}`}>{pnl0(r.pnl) ?? (r.kind === "shares" ? "shares" : "—")}</em></button>)}</li>)}
      {c.hidden > 0 && <li className="more">{more(c.hidden)}</li>}
      <li className="hedge"><h4><i>4</i>{step === "back" ? "The hedge comes off" : "Hedge half of what is still long"}<span>in one go, sized after the closes above</span></h4>
        {hedge.why && <p className="wa">{hedge.why}</p>}{!hedge.why && !hedge.rows.length && <p className="muted">Nothing is long, so there is nothing to hedge.</p>}
        {hedge.rows.map((r) => { const s = hedgeSay(step, r); return <div key={r.account}><b>{r.account}</b><span className={s.tone === "a" ? "wa" : s.tone === "b" ? "bl" : ""}>{s.text}</span>{s.go && act?.(r)}</div>; })}</li>
    </ol>
  );
}

const WORD = { g: "Yes", a: "Your call", r: "No", n: "Not known" } as const;
export function Choices({ xs, open }: { xs: Choice[]; open?: (at: string) => void }) {
  return <div className="tn-new">{xs.map((c) => <div key={c.id} className={`t-${c.tone} ${c.suggested ? "on" : ""}`}><b>{c.name}{c.suggested && <i>default</i>}</b><em>{c.id === "out" ? "" : WORD[c.tone]}</em><span>{c.text}</span>{open && c.at && <button className="link" onClick={() => open(c.at!)}>Look at it</button>}</div>)}</div>;
}
