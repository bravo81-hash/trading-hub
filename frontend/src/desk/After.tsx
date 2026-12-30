// After the close (C32): what he has to write down in ONE, and the lesson of each closed trade. IBKR's fills are the source; which ONE trade a fill
// belongs to is the hub's best guess, so it says so. The hub writes nothing into ONE.
import { useState } from "react";
import { useHub } from "../shell/context";
import { startRefresh } from "../shell/Refresh";
import { download, postJSON } from "../ui/api";
import { Missing, Pill, Tag } from "../ui/components";
import { day, num, timeET } from "../ui/fmt";
import { useGet, type J } from "../tabs/market/data";
import type { Activity, Result } from "../tabs/positions/types";
import { useToday } from "../tabs/today/ctx";

const WHAT: Record<string, [string, "g" | "a" | "b" | "n"]> = { NEW_TRADE: ["New", "b"], TRADE_CLOSED: ["Closed", "g"], ROLLED: ["Rolled", "a"], ADJUSTED: ["Changed", "a"], LEG_CLOSED: ["Part closed", "a"] };
type Leg = { label?: string; from?: string; to?: string; qty?: number; px?: number; from_px?: number; to_px?: number };
const said = (a: Activity) => [...(a.rolled as Leg[]).map((x) => `${x.from} to ${x.to}`), ...(a.closed as Leg[]).map((x) => `Close ${num(x.qty) ?? ""} ${x.label ?? ""}`), ...(a.opened as Leg[]).map((x) => `${num(x.qty, 0, true) ?? ""} ${x.label ?? ""}`), ...(a.changed as Leg[]).map((x) => `${x.label ?? ""}`)].map((s) => s.trim()).filter(Boolean);
const prices = (a: Activity) => [...(a.rolled as Leg[]).flatMap((x) => [x.from_px, x.to_px]), ...([...a.closed, ...a.opened, ...a.changed] as Leg[]).map((x) => x.px)].filter((x): x is number => x != null);

export function useBooks(account: string) {
  const { refreshTick } = useHub(), q = useGet("/api/positions", refreshTick), r = q.data?.result as Result | undefined, mine = (a: string) => account === "All" || a === account;
  const recon = r?.recon ?? null, diff = recon ? Object.entries(recon.accounts).filter(([a]) => mine(a)).flatMap(([, f]) => f).filter((f) => f.actionable && !f.acknowledged) : null;
  return { q, r, todo: recon?.activity.by_trade.filter((t) => mine(t.account)) ?? null, diff, files: r?.import_files.filter((f) => mine(f.account)) ?? [], names: r?.naming.filter((n) => !n.conforms && mine(n.account)) ?? [], ghosts: recon?.ghost_trades.filter((g) => mine(g.account)) ?? [] };
}

export function Record() {
  const { account } = useHub(), { go, goNext, next } = useToday(), b = useBooks(account), [err, setErr] = useState<string | null>(null), [copied, setCopied] = useState(false), why = b.q.err ?? "positions not read yet";
  const rows = b.todo ?? [], n = b.diff?.length ?? null, one = b.r?.one, full = b.files.filter((f) => f.rows);
  const text = rows.map((a) => `${timeET(a.timestamp.replace(" ", "T")) ?? ""}\t${a.account}\t${a.trade_name}\t${a.status_label}\t${said(a).join("; ")}\t${a.wizard_hint}`).join("\n");
  const tile = (l: string, v: React.ReactNode, at: string, tip: string, cls = "") => <button title={tip} onClick={() => go(at)}><span>{l}</span><b className={cls}>{v}</b></button>;
  return (
    <>
      <section className="panel dk-pic" aria-label="Record in ONE">
        <div className="dk-head"><div><h2><b>{b.todo ? (rows.length ? `${rows.length} thing${rows.length > 1 ? "s" : ""} to put in ONE` : n ? "Nothing new today, but ONE and IBKR differ" : "ONE is up to date") : "ONE has not been checked"}</b></h2><span className="muted">{one ? <>From IBKR's fills since the ONE report of {timeET(one.modified_at, true) ?? "an unknown time"} <Tag kind="heuristic" /></> : b.r?.one_error ?? why}</span></div></div>
        <div className="dk-fill"><table className="dk-legs"><thead><tr><th>Filled</th><th>Trade in ONE</th><th>What to enter</th><th className="r">Price</th><th /></tr></thead><tbody>{rows.slice(0, 9).map((a) => { const w = said(a), p = prices(a), t = WHAT[a.status] ?? [a.status_label, "n"]; return (
          <tr key={`${a.timestamp}${a.trade_id}${a.account}`} title={a.wizard_hint}><td className="num">{timeET(a.timestamp.replace(" ", "T")) ?? <Missing why="no time" />}</td><td><b>{a.trade_name}</b>{account === "All" && <span className="muted"> {a.account}</span>}</td><td>{w.slice(0, 3).map((x) => <div key={x}>{x}</div>)}{w.length > 3 && <div className="muted">and {w.length - 3} more</div>}</td><td className="r num">{p.length ? p.slice(0, 3).map((x, i) => <div key={i}>{num(x, 2)}</div>) : <Missing why="no price on the fill" />}</td><td className="r"><Pill tone={t[1]}>{t[0]}</Pill></td></tr>); })}</tbody></table>
          {!rows.length && <p className="muted">{b.todo ? "No option filled since the ONE report." : why}</p>}{rows.length > 9 && <p className="muted">And {rows.length - 9} more: <button className="link" onClick={() => go("positions")}>open the full ONE check</button></p>}</div>
        <div className="dk-four">{tile("Lots and strikes", n == null ? <Missing why={why} /> : n ? `${n} differ` : "All match", "positions", "IBKR against ONE, leg by leg", n ? "wa" : n === 0 ? "up" : "")}{tile("Only in ONE", b.r?.recon ? b.ghosts.length || "None" : <Missing why={why} />, "positions", "Trades ONE has and IBKR hasn't", b.ghosts.length ? "wa" : "")}{tile("Names", b.r ? (b.names.length ? `${b.names.length} to tidy` : "All good") : <Missing why={why} />, "positions/naming", "Trade names the hub can't read a strategy from")}{tile("Cost basis", "Check", "positions/cost", "Why ONE and IBKR show a different open P&L")}</div>
      </section>
      <section className="panel dk-act"><h3>Two ways to do it</h3>
        <div className="dk-ways">{full.map((f) => <div key={f.account}><button className="go wide" onClick={() => { setErr(null); download(`/api/positions/import/${encodeURIComponent(f.account)}.csv`, f.file_name).catch((e) => setErr(e.message)); }}>Download the import file, {f.account}</button><p className={f.status === "COMPLETE" ? "muted" : "wa"}>{f.rows} fill{f.rows > 1 ? "s" : ""}. {f.status === "COMPLETE" ? "Complete" : `May miss fills: ${f.issues.map((i) => i.instrument).join(", ") || "check it against TWS"}`}{f.commission_pending ? `. ${f.commission_pending} without commission yet` : ""}</p></div>)}
          {!full.length && <p className="muted">No fills today, so there is no import file.</p>}
          <button className="btn wide" disabled={!rows.length} onClick={() => void navigator.clipboard?.writeText(text).then(() => setCopied(true)).catch((e) => setErr(String(e)))}>{copied ? "Copied" : "Copy the lines"}</button><p className="muted">To type them in yourself. In ONE you still link each fill to its trade.</p></div>
        <h3>Then</h3><p className="muted dk-say">Save ONE's report as always. The hub sees it and this list empties by itself.</p>{err && <p className="dn">{err}</p>}
        <div className="dk-foot"><button className="btn wide" onClick={() => void startRefresh({ steps: ["positions"], account })}>Check IBKR and ONE again</button><button className="go wide" disabled={!next} onClick={goNext}>{next ? `Next: ${next.label.replace(/^\d\. /, "")}` : "All done for today"}</button></div></section>
    </>
  );
}

const ASK = [["lesson", "What will you do the same, or not again?"], ["cause", "Why did it end like this?"], ["emotion", "How did it feel?"], ["rule_broken", "A rule you broke, if any"]] as const;
const nameOf = (x: J) => [x.ticker, x.strategy].filter(Boolean).join(" ") || x.decision;
/** The closed trades that went well past their plan and have no lesson yet (review/journal.py `due`), one at a time. */
export function Lesson({ q }: { q: { data: J | null; err: string | null; reload: () => void } }) {
  const { goNext, next, go } = useToday(), due: J[] = q.data?.due ?? [], [on, setOn] = useState<string | null>(null), t = due.find((x) => x.decision === on) ?? due[0] ?? null, [f, setF] = useState<Record<string, string>>({}), [err, setErr] = useState<string | null>(null);
  const save = () => t && postJSON("/api/review/journal/review", { decision: t.decision, cause: f.cause ?? "", emotion: f.emotion ?? "", rule_broken: f.rule_broken ?? "", lesson: f.lesson ?? "" }).then(() => { setErr(null); setF({}); setOn(null); q.reload(); window.dispatchEvent(new Event("hub:badges")); }).catch((e) => setErr(e.message));
  return (
    <>
      <section className="panel dk-pic" aria-label="Write the lesson"><div className="dk-head"><div><h2><b>{q.data ? (due.length ? `${due.length} trade${due.length > 1 ? "s" : ""} went well past the plan and ${due.length > 1 ? "have" : "has"} no lesson` : q.data.status === "ok" ? "No lesson is owed" : "No closed trades read yet") : "Reading your closed trades…"}</b></h2><span className="muted">{q.err ?? "Closed trades come from the ONE report. One line is enough."}</span></div></div>
        {t && <div className="dk-fill dk-lesson"><h3>{nameOf(t)}{t.exit && <span className="muted"> closed {day(t.exit)}</span>}</h3>{!!t.why?.length && <p className="wa">Well past the plan: {(t.why as string[]).join(", ")}</p>}{ASK.map(([k, l], i) => <label key={k}><span>{l}</span>{i === 0 ? <textarea className="input" rows={3} maxLength={2000} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} /> : <input className="input" value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} />}</label>)}{err && <p className="dn">{err}</p>}<div><button className="go" disabled={!Object.values(f).some((x) => x.trim())} onClick={save}>Save the lesson</button></div></div>}</section>
      <section className="panel dk-act"><h3>Still to write</h3><div className="dk-list">{due.slice(0, 12).map((x) => <div key={x.decision}><span><button className={`plain clip1 ${x === t ? "bl" : ""}`} onClick={() => { setOn(x.decision); setF({}); }}>{nameOf(x)}</button></span><b className="muted num">{day(x.exit)?.replace(/^\w+\s/, "")}</b></div>)}{!due.length && <p className="muted">Nothing.</p>}{due.length > 12 && <p className="muted">And {due.length - 12} more</p>}</div>
        <div className="dk-foot"><button className="btn wide" onClick={() => go("review/journal")}>Open the whole journal</button><button className="go wide" disabled={!next} onClick={goNext}>{next ? `Next: ${next.label.replace(/^\d\. /, "")}` : "All done for today"}</button></div></section>
    </>
  );
}
