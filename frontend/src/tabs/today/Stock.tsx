// Today › a stock you hold whose exit line or exit rule has fired: the trade's hold / roll / close board (the one of
// Book › Manage), the stock itself behind a second tab, and done or skipped. Nothing here places an order.
import { useState } from "react";
import { ManageBoard } from "../manage/Board";
import { postJSON } from "../../ui/api";
import { ITabs, Missing } from "../../ui/components";
import { HeldLevels, HeldTop } from "../stocks/Exits";
import { TradeStand } from "../stocks/TradeStand";
import type { J } from "../market/data";
import { Foot, useToday, type Q } from "./ctx";
import { goWith } from "../../ui/route";
import { useStepKeys } from "./keys";
import { stockKey } from "./list";

export function Stock({ q, t, log }: { q: Q; t: string; log: J[] }) {
  const { changed, goNext, go } = useToday();
  const [note, setNote] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tab, setTab] = useState<string | null>(null);
  const r: J = (q.data?.rows ?? []).find((x: J) => x.ticker === t);
  const key = stockKey(t), was: J = log.find((e) => e.kind === "manage" && e.key === key && e.status !== "open");
  const put = (status: "done" | "skipped" | "open", n?: string) => postJSON("/api/session/log", { kind: "manage", key, label: `Exit ${t} (stock)`, status, note: n, data: { why: r?.why } })
    .then(() => { setErr(null); setNote(null); changed(); if (status !== "open") goNext(); }).catch((e) => setErr(e.message));
  useStepKeys({ d: () => r && put("done"), s: () => r && setNote("") }, [t, !!r, goNext]);
  if (!r) return <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}><div className="panel"><Missing why={q.err ?? "not held"} /> {q.data ? `${t} is not in the held stocks any more.` : q.err ?? "Loading…"}</div><Foot /></div>;
  // the trade whose rule fired comes first: that is why he is here
  const held: J[] = ((r.trades ?? []) as J[]).filter((x) => x.id), first = held.find((x) => x.state === "fired") ?? held[0];
  const on = tab === "stock" || held.some((x) => x.id === tab) ? tab : first?.id ?? "stock";
  return (
    <div className="td-body" style={{ gridTemplateRows: held.length ? "auto minmax(0, 1fr) auto" : "minmax(0, 1fr) auto" }}>
      {held.length > 0 && <ITabs value={on as string} onChange={setTab} items={[...held.map((x) => ({ id: x.id as string, label: `${held.length > 1 || !x.shape ? x.name : `The ${x.shape}`}${held.some((y) => y.account !== x.account) ? ` · ${x.account}` : ""}` })), { id: "stock", label: <>{t} itself{r.status === "act" && <span className="dn"> ●</span>}</> }]} />}
      {on !== "stock" ? <ManageBoard key={on as string} id={on as string} /> : <div className="td-two">
        <div className="panel td-col"><HeldTop r={r} /><h3>Where the trade stands</h3><TradeStand trades={r.trades ?? []} why={q.data?.trades_why} at={q.data?.marks_at} /></div>
        <div className="panel td-col td-side2"><h3>Levels and drivers</h3><HeldLevels r={r} /></div>
      </div>}
      <Foot>
        <Decide was={was} note={note} setNote={setNote} put={put} />
        {on !== "stock" && <button className="btn" onClick={() => goWith("risk", "manage", { id: on as string, v: "plan" })} title="Every rule of this trade on one page: how near each one is, and the dates to come">Whole plan</button>}
        <button className="btn" onClick={() => go(`stocks/ticker?t=${encodeURIComponent(t)}`)}>Everything on {t}</button>
        {err && <span className="dn">{err}</span>}
      </Foot>
    </div>
  );
}

/** Done / skip with a note / undo: the same three for a trade and a stock. */
export function Decide({ was, note, setNote, put, main = true, doneText = "✓ Done in TWS" }: { was: J | null | undefined; note: string | null; setNote: (n: string | null) => void; put: (s: "done" | "skipped" | "open", n?: string) => void; main?: boolean; doneText?: string }) {
  if (note != null) return <>
    <input className="input" autoFocus style={{ flex: "1 1 260px" }} placeholder="Why skip? e.g. hold to tomorrow's close, CPI first" value={note}
      onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && note.trim()) put("skipped", note.trim()); if (e.key === "Escape") setNote(null); }} />
    <button className="btn amb" disabled={!note.trim()} onClick={() => put("skipped", note.trim())}>Skip</button>
    <button className="btn" onClick={() => setNote(null)}>Cancel</button></>;
  if (was) return <><span className="muted">{was.status === "done" ? "Done" : "Skipped"} at {String(was.ts).slice(11, 16)} ET{was.note ? `: “${was.note}”` : ""}</span><button className="btn" onClick={() => put("open")}>Undo</button></>;
  return <><button className={main ? "go grn" : "btn"} onClick={() => put("done")}>{doneText} <span className="k">D</span></button>
    <button className="btn" onClick={() => setNote("")}>Skip, with a note <span className="k">S</span></button></>;
}
