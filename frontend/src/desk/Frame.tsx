// The frame of the new layout (C32): the rail with the five places, the bar that answers "can I trust this screen", and the strip that
// always shows his orders. The page itself is drawn by App.tsx, the same pages for both layouts.
import { useEffect, useMemo, useState } from "react";
import { indexPrices, sameTime } from "../shell/live";
import { summary, type RowId } from "../shell/line";
import { RefreshHere, startRefresh } from "../shell/Refresh";
import { Warnings } from "../shell/TopBar";
import type { Shell } from "../shell/types";
import { useLine } from "../shell/useLine";
import { useLive } from "../shell/useLive";
import { useHub } from "../shell/context";
import { postJSON } from "../ui/api";
import { Dot, Missing, Pill, Tag, type Tone } from "../ui/components";
import { num, pct, pnl0, signClass } from "../ui/fmt";
import { useGet, type J } from "../tabs/market/data";
import { Ticket } from "../tabs/stage";
import { TodayCtx, type Today } from "../tabs/today/ctx";
import { acctQ } from "../tabs/today/keys";
import { inTws, ticketAt, todays } from "../tabs/today/list";
import { ICON } from "./icons";
import { chips, notReady, PLACES, type Chip, type Place } from "./logic";

const go = (at: string) => { window.location.hash = at; };
const Icon = ({ d }: { d: string }) => <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>;

export function Rail({ place, badges, onGo, onTheme, onOld }: { place: Place; badges: Record<string, number>; onGo: (at: string) => void; onTheme: () => void; onOld: () => void }) {
  const count: Partial<Record<Place, [number | undefined, string]>> = { desk: [badges.session, "open trades need a decision today, over all accounts"], book: [badges.alerts, "of your own alerts came true"], market: [badges.market, "market alerts"], log: [badges.review, "closed trades wait for their lesson"] };
  return (
    <nav className="nx-rail" aria-label="Places">
      {PLACES.map((p) => { const [n, tip] = count[p.id] ?? []; return (
        <button key={p.id} className={place === p.id ? "on" : ""} aria-current={place === p.id ? "page" : undefined} onClick={() => onGo(p.at)} title={`${p.say}${n ? `\n${n} ${tip}` : ""}\ng then ${p.key}`}>
          <Icon d={ICON[p.id]} />{p.label}{!!n && <b className={p.id === "desk" ? "hot" : ""}>{n}</b>}</button>); })}
      <span className="spacer" />
      <button className="sm" onClick={onOld} title="Back to the layout you had. You stay on the same page, nothing is lost, and the switch here is at the top right of that one.">
        <Icon d="M9 7H5V3M5 7a8 8 0 1 1-1 7" />Old look</button>
      <button className="sm" onClick={onTheme} title="Day or night colours" aria-label="Day or night colours"><Icon d="M19 14.5A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.5z" /></button>
      <button className={place === "setup" ? "on" : ""} onClick={() => onGo("system")} title="Settings, data sources, computers, phone, guide"><Icon d={ICON.setup} />Set-up</button>
    </nav>
  );
}

const hm = (m: number) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`);
function Clock({ shell }: { shell: Shell | null }) {
  if (!shell) return <span className="nx-clock dn"><b>Hub not reachable</b></span>;
  const w = shell.clock, left = w?.minutes_left ?? null, to = w?.minutes_to_start ?? null, s = shell.session;
  const head = s === "last_hour" && left != null ? `${hm(left)} to the close` : s === "open" && to != null ? `Your hour starts in ${hm(to)}` : s === "open" && left != null ? `${hm(left)} to the close`
    : s === "pre" ? "Before the open" : s === "post" ? "After the close" : "Market closed";
  return <span className={`nx-clock ${s === "last_hour" ? "last" : ""}`} title={w?.close ? `The close is ${w.close} in New York, ${w.close_mel} in Melbourne` : "No session today"}><b className="num">{head}</b><span className="num">{shell.et} <i>New York</i><em>NY</em> · {shell.melbourne} <i>Melbourne</i><em>Melb</em></span></span>;
}

/** SPX, RUT and VIX: live, else the newest price the hub has and when it is from. */
function Quotes() {
  const d = useLive(), xs = indexPrices(d, ["SPX", "RUT", "VIX"]), one = sameTime(xs);
  return <span className="nx-qs">{xs.map((x) => (
    <span key={x.s} className={`nx-q ${x.live || x.px == null ? "" : "old"}`} title={x.tip}>{x.s} {x.px == null ? <Missing why={x.tip} /> : <b className="num">{num(x.px, x.s === "VIX" ? 1 : 0)}</b>}{x.chg != null && <em className={`num ${x.s === "VIX" ? "muted" : signClass(x.chg)}`}>{pct(x.chg, true)}</em>}{x.when && !one && <i>{x.when}</i>}</span>))}{one && <i title={xs[0].tip}>{one}</i>}</span>;
}

export function Bar({ shell, account, setAccount, needs, page, also, onSearch }: { shell: Shell | null; account: string; setAccount: (a: string) => void; /** All that is on screen. */ needs: readonly RowId[]; /** What the open page itself stands on: read again when nothing is old. */ page: readonly RowId[]; also?: readonly string[]; onSearch: () => void }) {
  const { line, now, asked } = useLine(), chk = useGet(`/api/session/check${acctQ(account)}`), v = chk.data?.verdict, sum = summary(line, needs, now);
  const open = shell?.session === "open" || shell?.session === "last_hour", tws = shell?.tws, away = open && tws && !tws.connected;
  const ok = !v ? { t: "n" as Tone, s: chk.err ? "Not checked" : "Checking…" } : v.state === "closed" ? { t: "n" as Tone, s: "Market closed" } : v.state === "go" ? { t: (v.tone ?? "g") as Tone, s: v.tone === "a" ? `OK to trade: ${String(v.label).toLowerCase()}` : "OK to trade" } : { t: (v.tone ?? "r") as Tone, s: /^Manage only/.test(v.label) ? "Nothing new today" : v.label };
  const old = sum.bad.map((r) => r.label), where = shell?.twin?.name ? `, on the ${shell.twin.name}` : tws?.place ? `, on the ${tws.place}` : "";
  const fresh = !asked ? { t: "n" as Tone, s: "Asking the hub…" } : away ? { t: "r" as Tone, s: "TWS is away" } : old.length ? { t: sum.tone, s: old.length > 1 ? `${old.length} not current` : `${old[0]} not current` } : sum.tone === "g" ? { t: "g" as Tone, s: `All fresh${tws?.mode === "paper" ? ", paper" : ", live"}${where}` } : { t: sum.tone, s: sum.text.split(":")[0] };
  return (
    <header className="nx-bar">
      <button className="nx-ok" onClick={() => go("today/check")} title={v ? `${v.label}: ${v.why}` : chk.err ?? ""}><Dot tone={ok.t} /><b className="clip1">{ok.s}</b></button>
      <Quotes />
      <Warnings shell={shell} onGo={go} />
      <span className="spacer" />
      <button className={`nx-fresh ${fresh.t === "a" || fresh.t === "r" ? (fresh.t === "a" ? "wa" : "dn") : ""}`} onClick={() => go("today/data")} title={`${sum.text}${sum.detail ? `\n${sum.detail}` : ""}${away ? `\nTWS: ${tws?.last_error ?? "not connected"}` : ""}\n\nClick for every reading and its age.`}><Dot tone={fresh.t} /><span className="clip1">{fresh.s}</span></button>
      <RefreshHere account={account} needs={sum.bad.length ? needs : page} also={also} />
      <span className="nx-seg" role="group" aria-label="Account">{(shell?.accounts?.length ? ["All", ...shell.accounts] : [account]).map((a) => <button key={a} className={a === account ? "on" : ""} aria-pressed={a === account} onClick={() => setAccount(a)} title={a === "All" ? "Every account (key a: the next one)" : a}>{a}</button>)}</span>
      <Clock shell={shell} />
      <button className="nx-find" onClick={onSearch} title="Any page, by its name or by what it is for">Search <span>Ctrl K</span></button>
    </header>
  );
}

/** Every order of today, whatever account is picked: an order must never hide. */
function useOrders() {
  const [n, setN] = useState(0), q = useGet("/api/stage/tickets", n), all: J[] = q.data?.tickets ?? [];
  const day = new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" }), rows = todays(q.data, day), quick = all.some((t) => t.status === "confirmed" || t.status === "staging");
  useEffect(() => { const f = () => setN((x) => x + 1), id = window.setInterval(() => { if (!document.hidden) f(); }, quick ? 4000 : 20_000); window.addEventListener("hub:badges", f); return () => { window.clearInterval(id); window.removeEventListener("hub:badges", f); }; }, [quick]);
  return { rows, list: chips(rows, inTws), data: q.data, reload: q.reload };
}

const what = (t: J) => (t.closing ? (t.standing ? "target" : "close") : t.rolling ? "roll" : t.hedge ? "hedge" : "new");
export function Strip({ at, account }: { at: string; account: string }) {
  const o = useOrders(), wants = at.startsWith("today/stage") || at.startsWith("today/ticket"), [open, setOpen] = useState(wants);
  const id = new URLSearchParams(at.split("?")[1] ?? "").get("id"), [pick, setPick] = useState<number | null>(null);
  useEffect(() => { if (wants) { setOpen(true); if (id) setPick(Number(id)); } }, [wants, at, id]);
  useEffect(() => { if (!open) return; const f = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [open]);
  const sig = o.rows.map((t) => `${t.id}${t.status}${(t.result?.orders ?? []).join("")}`).join("|"), [tick, setTick] = useState(0);
  useEffect(() => setTick((x) => x + 1), [sig]);
  const after = useGet("/api/stage/after", tick), view: J = (after.data?.views ?? []).find((v: J) => v.id === account) ?? null, now = view?.now;
  const why = after.err ?? after.data?.why ?? "not worked out yet", bad = now && view.nav ? (100 * now.day) / view.nav : null, stuck = o.data?.enabled ? notReady(o.data) : null;
  return (
    <>
      {open && <OrdersPanel o={o} pick={pick} setPick={setPick} close={() => { setOpen(false); if (wants) go("today"); }} view={view} why={why} move={after.data?.move} crash={after.data?.crash} stuck={stuck} />}
      <footer className="nx-strip">
        <button className={`nx-ord ${open ? "on" : ""}`} aria-expanded={open} onClick={() => setOpen(!open)}>Orders <span>{open ? "▾" : "▴"}</span></button>
        <span className="nx-chips">{o.list.slice(0, 4).map((c) => <button key={c.id} onClick={() => { setPick(c.id); setOpen(true); }} title={`${c.name}: ${c.text}`}><Dot tone={c.tone} /><b className="clip1">{c.name}</b><em className={TXT[c.tone]}>{c.text}</em></button>)}
          {o.list.length > 4 && <button onClick={() => setOpen(true)}>+{o.list.length - 4} more</button>}
          {!o.list.length && <span className="muted">{o.data ? "No order today." : "Asking for your orders…"}</span>}
          {stuck && <span className="wa clip1" title={stuck}>{stuck}</span>}</span>
        <span className="nx-tot num" title={`${account === "All" ? "Every account" : account}, open trades at the hub's own model (heuristic), in US$. The bad day is the one your limits use. S&P +1%: each name by its own beta, shares too.`}>
          {now ? <><span>{after.data.move}% day <b className={bad != null ? "dn" : ""}>{bad != null ? pct(bad) : pnl0(now.day)}</b></span><span><b>{pnl0(now.delta)}</b> S&P +1%</span><span><b>{pnl0(now.theta)}</b> a day</span>{view.left.length > 0 && <span className="wa" title={`Not in these sums, no price: ${view.left.join(", ")}`}>{view.left.length} left out</span>}</> : <Missing why={why} />}</span>
      </footer>
    </>
  );
}
const TXT: Record<Tone, string> = { g: "up", a: "wa", r: "dn", b: "bl", n: "muted" };

function OrdersPanel({ o, pick, setPick, close, view, why, move, crash, stuck }: { o: ReturnType<typeof useOrders>; pick: number | null; setPick: (n: number | null) => void; close: () => void; view: J; why: string; move?: number; crash?: number; stuck: string | null }) {
  const wrap = useGet("/api/session/wrap"), { account } = useHub(), t = o.rows.find((x) => x.id === pick) ?? o.rows.find((x) => x.id === o.list[0]?.id) ?? null;
  const ctx = useMemo<Today>(() => ({ next: null, goNext: () => undefined, go, changed: wrap.reload, notes: [], clearFlags: () => undefined, tickets: o.rows, log: wrap.data?.entries ?? [] }), [wrap.data, wrap.reload, o.rows]);
  const [err, setErr] = useState<string | null>(null);
  const rows: [string, string, number | null | undefined, number | null | undefined, "pct" | "usd", string?][] = view ? [
    [`${move}% down day`, "What your limits measure", view.now.day, view.after.day, "pct"], [`${crash}% crash`, "Every trade at once", view.now.crash, view.after.crash, "pct"],
    ["Money tied up", "Margin and cash behind your trades", view.tied, view.tied_after, "pct", view.tied_why], ["Moves with the market", "US$ if the S&P rises 1%", view.now.delta, view.after.delta, "usd"], ["Time pays", "US$ a day", view.now.theta, view.after.theta, "usd"]] : [];
  const show = (v: number | null | undefined, k: "pct" | "usd", why?: string) => (v == null ? <Missing why={why ? `not known: ${why}` : "not known: a price or an account value is missing"} /> : k === "pct" && view.nav ? pct((100 * v) / view.nav) : pnl0(v));
  return (
    <section className="nx-op" aria-label="Orders">
      <div className="nx-op-l">
        <h3>Orders today</h3>
        {o.list.map((c: Chip) => { const x = o.rows.find((r) => r.id === c.id)!; return (
          <button key={c.id} className={x === t ? "on" : ""} onClick={() => { setPick(c.id); if (window.location.hash.includes("today/ticket")) go(ticketAt(c.id)); }}><b className="clip1">{c.name}</b><Pill tone={c.tone}>{what(x)}</Pill><span className="muted">{x.account}</span><em className={TXT[c.tone]}>{c.text}</em></button>); })}
        {!o.list.length && <p className="muted">Nothing sent today. A close, a roll or a new trade you put in TWS shows here until it has filled.</p>}
        {stuck && <p className="wa">{stuck}{o.data?.waits_for_github && <button className="btn" onClick={() => { if (confirm("Send orders from this computer for the next two hours without asking GitHub? Only do this when the hub isn't running on the other computer.")) postJSON("/api/twin/send-here").then(() => { setErr(null); o.reload(); }).catch((e) => setErr(e.message)); }}>The other one is off: send from here</button>}{err}</p>}
      </div>
      <div className="nx-op-m">{t ? <TodayCtx.Provider value={ctx}><h3>{t.name}</h3><div className="td-ticket"><Ticket key={t.id} first={t} done={() => { o.reload(); window.dispatchEvent(new Event("hub:badges")); }} /></div></TodayCtx.Provider> : null}</div>
      <div className="nx-op-r">
        <div className="nx-h"><h3>Your book when they all fill</h3><Tag kind="heuristic" /><button className="x" onClick={close} aria-label="Close" title="Close (Esc)">✕</button></div>
        {view ? <><table className="nx-ba num"><thead><tr><th>{account === "All" ? "All accounts" : account}</th><th className="r">Now</th><th className="r">After</th></tr></thead>
          <tbody>{rows.map(([l, tip, a, b, k, no]) => <tr key={l}><td title={tip}>{l}</td><td className="r">{show(a, k)}</td><td className="r"><b>{show(b, k, no)}</b></td></tr>)}</tbody></table>
          {!view.n && <p className="muted">No order waits, so both are the same.</p>}
          {view.tied != null && view.tied_after == null && !view.out.length && <p className="wa">Money tied up after isn't known: {view.tied_why}</p>}
          {view.out.length > 0 && <p className="wa">Not counted: {view.out.map((x: J) => `${x.name} (${x.why})`).join(", ")}</p>}</> : <p className="muted"><Missing why={why} /> {why}</p>}
        <p className="note">You press Transmit in TWS. The hub never does.</p>
      </div>
    </section>
  );
}

export const refreshOld = (account: string, steps: string[]) => startRefresh({ steps, account });
