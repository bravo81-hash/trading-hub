// The pictures of the "Market turned" list (C37), the same on the PC and on the phone: the four steps, the three readings, the order to close in.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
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

/** What to close, in order, then the hedge. `rows`: how many trades fit when no line wraps; where one does, trades make room, never the hedge. */
export function Order({ groups, rows, hedge, step, open, more, act }: { groups: { id: string; title: string; say: string; rows: TurnRow[]; unread?: number }[]; rows: number; hedge: { rows: HedgeRow[]; why: string | null }; step: Step; open: (r: TurnRow) => void; more: (n: number) => ReactNode; act?: (r: HedgeRow) => ReactNode }) {
  const ol = useRef<HTMLOListElement>(null), [less, setLess] = useState({ key: "", n: 0 });
  useLayoutEffect(() => {
    const p = ol.current?.parentElement;
    if (!p) return;
    const key = [rows, p.clientWidth, p.clientHeight, ...groups.map((g) => g.rows.length), hedge.why, ...hedge.rows.map((r) => hedgeSay(step, r).text)].join("|"), n = less.key === key ? less.n : 0, over = p.scrollHeight - p.clientHeight;
    if (less.key !== key) setLess({ key, n: 0 });
    else if (over > 1 && n < rows - 1) setLess({ key, n: Math.min(rows - 1, n + Math.ceil(over / 44)) });
  });
  const c = cut(groups, rows - less.n), total = (i: number) => groups[i].rows.length;
  return (
    <ol className="tn-order" ref={ol}>
      {c.groups.map((g, i) => <li key={g.id} className={total(i) ? "" : g.unread ? "ask" : "none"}><h4><i>{total(i) ? i + 1 : g.unread ? "?" : "✓"}</i>{g.title}{!!g.unread && <em className="wa">{g.unread} not checked</em>}<span>{total(i) ? g.say : g.unread ? "nothing else is past its line" : "none past its line"}</span></h4>
        {g.rows.map((r) => <button key={`${r.id ?? r.name}`} onClick={() => open(r)} title={r.why ?? undefined}><b className="clip1">{r.name}</b><span className="muted">{r.account}</span><span className="w clip1">{r.why ?? r.label}</span><em className={`num ${signClass(r.pnl)}`}>{pnl0(r.pnl) ?? (r.kind === "shares" ? "shares" : "—")}</em></button>)}</li>)}
      {c.hidden > 0 && <li className="more">{more(c.hidden)}</li>}
      <li className="hedge"><h4><i>4</i>{step === "back" ? "The hedge comes off" : "Hedge half of what is still long"}<span title="A short put you roll stays in the book: the hedge for it shows here after the roll.">in one go, as if all of the above are closed</span></h4>
        {hedge.why && <p className="wa">{hedge.why}</p>}{!hedge.why && !hedge.rows.length && <p className="muted">Nothing is long, so there is nothing to hedge.</p>}
        {hedge.rows.map((r) => { const s = hedgeSay(step, r); return <div key={r.account}><b>{r.account}</b><span className={s.tone === "a" ? "wa" : s.tone === "b" ? "bl" : ""}>{s.text}</span>{s.go && act?.(r)}</div>; })}</li>
    </ol>
  );
}

const WORD = { g: "Yes", a: "Your call", r: "No", n: "Not known" } as const;
export function Choices({ xs, open }: { xs: Choice[]; open?: (at: string) => void }) {
  return <div className="tn-new">{xs.map((c) => <div key={c.id} className={`t-${c.tone} ${c.suggested ? "on" : ""}`}><b>{c.name}{c.suggested && <i>default</i>}</b><em>{c.id === "out" ? "" : WORD[c.tone]}</em><span>{c.text}</span>{open && c.at && <button className="link" onClick={() => open(c.at!)}>Look at it</button>}</div>)}</div>;
}
