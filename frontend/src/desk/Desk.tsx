// The Desk (C32, 30 Dec 2026, Bhavik: "build it"): his whole hour on one page that never changes shape. Left, what needs him now or every open
// trade; middle, the picture; right, what to do about it. It reads the same list and the same answers as the first layout (useTodayList), so
// he can switch between the two in the middle of a session. Keys: J and K move, Enter goes to the order, or to the next thing.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useHub } from "../shell/context";
import { summary } from "../shell/line";
import { VIEWS } from "../shell/nav";
import { useGet, type J } from "../tabs/market/data";
import { TodayCtx, type Today } from "../tabs/today/ctx";
import { useStepKeys } from "../tabs/today/keys";
import { stockKey } from "../tabs/today/list";
import { Bounce } from "../tabs/today/Bounce";
import { Notes } from "../tabs/today/Notes";
import { OwnAlertTask } from "../tabs/today/OwnAlert";
import { go, useTodayList } from "../tabs/today/useTodayList";
import { Turn } from "../tabs/today/Turn";
import { Wrap } from "../tabs/today/Wrap";
import { HeldLevels, HeldTop } from "../tabs/stocks/Exits";
import { Missing, Pill } from "../ui/components";
import { AllOpen, OpenList, useOpen, type Filter } from "./AllOpen";
import { Lesson, Record, useBooks } from "./After";
import { Before } from "./Before";
import { Seg, Tabs } from "./bits";
import { Held } from "./Held";
import { closeRows, fit, groups, partOf, type Group, type Part, type Row } from "./logic";
import { NewList, NewTrade } from "./NewTrade";
import { Ok } from "./Ok";

const START: Record<Part, string> = { before: "today/brief", last: "today/check", after: "today/record" };
const AFTER = new Set(["record", "lesson", "finish"]), ORDERS = new Set(["stage", "ticket"]);

export default function Desk() {
  const t = useTodayList(), { shell, account } = useHub(), session = shell?.session, natural = partOf(session);
  const [pick, setPick] = useState<{ of: string | undefined; part: Part } | null>(null), part = pick && pick.of === session ? pick.part : natural;      // his choice lasts until the clock moves on
  const [tab, setTab] = useState<"needs" | "open">(t.page === "all" ? "open" : "needs"), [filter, setFilter] = useState<Filter>("All"), [ticks, setTicks] = useState<string[]>([]);
  const open = useOpen(account), due = useGet("/api/review/journal/due"), books = useBooks(account);

  // the orders panel is drawn by the strip: behind it stays the page he came from
  const last = useRef<{ page: string; params: Record<string, string>; at: string } | null>(null), real = !!t.page && !ORDERS.has(t.page);
  if (real) last.current = { page: t.page, params: t.params, at: t.at };
  const here = real ? { page: t.page, params: t.params, at: t.at } : ORDERS.has(t.page) ? last.current ?? { page: START[part].slice(6), params: {}, at: START[part] } : { page: "", params: {}, at: "" };
  const page = here.page === "data" ? "check" : here.page, at = here.page === "data" ? "today/check" : here.at;
  useEffect(() => {      // an address opened from elsewhere brings its own part of the day and its own list
    if (t.page === "all") { setTab("open"); return; }
    const of = AFTER.has(t.page) ? "after" : t.page === "brief" ? "before" : (t.page === "check" || t.page === "data") && part === "after" ? "last" : null;
    if (of && of !== part) setPick(of === natural ? null : { of: session, part: of });
    if (t.page && t.page !== "trade" && !ORDERS.has(t.page)) setTab("needs");
  }, [t.page, session]);      // eslint-disable-line react-hooks/exhaustive-deps

  const one = t.line?.rows.find((r) => r.id === "one"), wrap = t.wrap.data;
  const rowsAfter = closeRows({ record: books.todo ? Math.max(books.todo.length, one?.record ?? 0) : one?.record ?? null, files: books.files.length, review: due.data?.due?.length ?? 0, finished: wrap?.day?.finished ? String(wrap.day.finished).slice(11, 16) : null, open: (wrap?.ends ?? []).filter((x: J) => x.state !== "ok").length });
  const list = useMemo<Group[]>(() => (part === "after" ? [{ id: "close", title: "After the close, in this order", rows: rowsAfter }, ...groups(t.sections, part).filter((g) => g.id === "way")] : groups(t.sections, part)), [t.sections, part, JSON.stringify(rowsAfter)]);      // eslint-disable-line react-hooks/exhaustive-deps
  const rows = list.flatMap((g) => g.rows), idx = rows.findIndex((r) => r.at === at), todo = (r: Row) => r.state === "todo" && r.at !== at;
  const next = rows.slice(idx + 1).find(todo) ?? rows.slice(0, Math.max(0, idx)).find((r) => todo(r) && r.at !== "today/brief") ?? null;
  const goNext = useCallback(() => { if (next) { setTab("needs"); go(next.at); } }, [next?.at]);
  const ctx: Today = { ...t.ctx, next, goNext };

  // #today opens what his day needs first; #today/trade the first trade. Decided once, then the address holds it.
  useEffect(() => {
    if (!t.page && t.ready && session) go(part === "last" ? rows.find((r) => r.state === "todo")?.at ?? "today/check" : START[part], true);
    else if (t.page === "trade" && !t.params.k && !t.params.id && t.firstTrade) go(t.firstTrade.at, true);
  }, [t.page, t.params.k, t.params.id, t.ready, session, part, t.firstTrade?.at]);      // eslint-disable-line react-hooks/exhaustive-deps

  const plans: J[] = useMemo(() => [...(t.plans?.due ?? []), ...(t.plans?.hold ?? [])], [t.plans]), plan: J | null = page === "trade" ? plans.find((r) => (here.params.k ? r.key === here.params.k : r.id === here.params.id)) ?? null : null;
  const id: string | null = page === "trade" ? plan?.id ?? here.params.id ?? open.rows?.find((r) => r.key === here.params.k)?.id ?? null : null;
  const show = (r: J) => go(`today/trade?id=${encodeURIComponent(r.id)}`);
  const move = (k: number) => {
    if (tab === "open") { const o = open.rows ?? [], i = o.findIndex((r) => r.id === id); if (o.length) show(o[(i < 0 ? (k > 0 ? 0 : o.length - 1) : i + k + o.length) % o.length]); return; }
    if (rows.length) go(rows[(idx < 0 ? (k > 0 ? 0 : rows.length - 1) : idx + k + rows.length) % rows.length].at);
  };
  const act = () => { const box = document.querySelector<HTMLInputElement>(".dk-send .input"); if (box) window.dispatchEvent(new Event("desk:act")); else goNext(); };
  const choose = (p: Part) => { setPick(p === natural ? null : { of: session, part: p }); setTab("needs"); go(START[p]); };
  useStepKeys({ Enter: act, j: () => move(1), k: () => move(-1), "1": () => setTab("needs"), "2": () => { setTab("open"); go("today/all"); } }, [rows, idx, tab, open.rows, id, goNext]);

  const first = t.firstTrade ? { label: "the first trade", go: () => go(t.firstTrade!.at) } : null, sum = t.line ? summary(t.line, VIEWS.find((v) => v.at === "today/data")!.needs, t.now) : null;
  const entries: J[] = ((wrap?.entries ?? []) as J[]).filter((e) => e.kind === "entry"), wide = (x: ReactNode) => <div className="wide dk-task">{x}</div>;
  let body: ReactNode = <section className="panel wide muted">Reading your day…</section>;
  if (page === "check") body = <Ok q={t.chk} first={first} />;
  else if (page === "brief") body = <Before man={t.plans ?? null} fresh={{ ok: sum?.tone === "g", text: !sum ? "checking" : sum.tone === "g" ? "all current" : sum.bad.length ? `${sum.bad.length} not current` : "market closed" }} passing={t.ent.data ? ((t.ent.data.cards ?? []) as J[]).filter((c) => c.state === "pass").length : null} first={first} />;
  else if (page === "all") body = <AllOpen o={open} filter={filter} ticks={ticks} />;
  else if (page === "trade") body = id ? <Held key={id} id={id} plan={plan ?? plans.find((r) => r.id === id) ?? null} /> : <Gone why={t.man.err ?? (t.man.data ? here.params.k ? "This trade is not in your open trades any more, or it has no price." : "No open trade needs you." : "Loading your trades…")} name={here.params.k} />;
  else if (page === "stock") body = <StockPage key={here.params.t} q={t.held} t={here.params.t ?? ""} log={wrap?.entries ?? []} plans={plans} />;
  else if (page === "new") body = here.params.c ? <NewTrade q={t.ent} id={here.params.c} entries={entries} /> : <NewList q={t.ent} />;
  else if (page === "record") body = <Record />;
  else if (page === "lesson") body = <Lesson q={due} />;
  else if (page === "turn") body = wide(<Turn q={t.turn} />);
  else if (page === "finish") body = wide(<Wrap q={t.wrap} />);
  else if (page === "notes") body = wide(<Notes q={t.inbox} shown={plans.map((r) => r.key)} />);
  else if (page === "alert") body = wide(<OwnAlertTask q={t.own} id={here.params.id ?? ""} />);
  else if (page === "bounce" || page === "dips") body = wide(<Bounce key={page} start={page === "dips" ? "dips" : "strict"} />);
  return (
    <TodayCtx.Provider value={ctx}>
      <div className="dk fit">
        <aside className="panel dk-side" aria-label="Your list">
          <Seg label="Part of your day" value={part} onChange={choose} items={[{ id: "before", label: "Before" }, { id: "last", label: "Last hour" }, { id: "after", label: "After close" }]} />
          <Tabs value={tab} onChange={(x) => { setTab(x); if (x === "open") go("today/all"); else if (page === "all") go(rows.find((r) => r.state === "todo")?.at ?? START[part]); }} items={[{ id: "needs", label: "Needs me" }, { id: "open", label: `All open${open.rows ? ` ${open.rows.length}` : ""}` }]} />
          {tab === "needs" ? <Needs gs={list} at={at} note={part === "after" ? undefined : t.sections[1].foot} others={part === "after" ? [] : t.sections[1].others ?? []} ready={t.ready} /> : <OpenList o={open} filter={filter} setFilter={setFilter} ticks={ticks} setTicks={(x) => { setTicks(x); if (page !== "all") go("today/all"); }} on={id} open={show} />}
        </aside>
        {body}
      </div>
    </TodayCtx.Provider>
  );
}

function Needs({ gs, at, note, others, ready }: { note?: { text: string; tone?: string }; gs: Group[]; at: string; others: { account: string; n: number }[]; ready: boolean }) {
  const { setAccount } = useHub(), ref = useRef<HTMLDivElement>(null), [h, setH] = useState(480);
  useEffect(() => { if (!ref.current) return; const ob = new ResizeObserver(([e]) => setH(e.contentRect.height)); ob.observe(ref.current); return () => ob.disconnect(); }, []);
  const f = fit(gs, h, at);
  return (
    <>
      <div className="dk-needs" ref={ref}>
        {!ready && !gs.length && <p className="muted">Reading today's list…</p>}
        {f.groups.map((g) => <div key={g.id}><h4>{g.title}</h4>{g.rows.map((r) => <Line key={`${r.at}${r.label}`} r={r} on={r.at === at} />)}</div>)}
        {f.hidden > 0 && <p className="more">And {f.hidden} more: J moves on through them</p>}
      </div>
      {note?.tone === "a" && <button className="link wa" onClick={() => go("today/all")} title="These trades have no price, so no target or stop could be judged">{note.text}</button>}
      {others.map((o) => <button key={o.account} className="link wa" onClick={() => setAccount(o.account)}>{o.n} more in {o.account}</button>)}
      <p className="dk-hint">J and K move, Enter acts</p>
    </>
  );
}

const TXT = { g: "up", r: "dn", a: "wa", b: "bl", n: "muted" } as const;
function Line({ r, on }: { r: Row; on: boolean }) {
  return (
    <button className={`dk-row ${on ? "on" : ""} st-${r.state}`} aria-current={on ? "step" : undefined} title={`${r.label}\n${r.why}`} onClick={(e) => { if (e.detail) e.currentTarget.blur(); go(r.at); }}>
      <span className="clip1"><b>{r.name}</b> {r.rest}{r.note && <span className="wa" title="Flagged on your phone"> ✎</span>}</span>{r.tag ? <Pill tone={r.tag.tone}>{r.tag.text}</Pill> : <span />}
      <span className="muted clip1">{r.why}</span><em className={`num ${r.side ? TXT[r.side.tone] : ""}`}>{r.side?.text ?? ""}</em>
    </button>
  );
}

function Gone({ why, name }: { why: string; name?: string }) {
  return <section className="panel dk-pic wide"><p className="muted"><Missing why={why} /> {why} {name && <span className="num">({name})</span>}</p></section>;
}

/** A stock whose own line or rule fired: his trade on it, or the shares themselves when that is all there is. */
function StockPage({ q, t, log, plans }: { q: { data: J | null; err: string | null }; t: string; log: J[]; plans: J[] }) {
  const [tab, setTab] = useState<string | null>(null), r: J = (q.data?.rows ?? []).find((x: J) => x.ticker === t), was: J = log.find((e) => e.kind === "manage" && e.key === stockKey(t) && e.status !== "open") ?? null;
  if (!r) return <Gone why={q.err ?? (q.data ? `${t} is not in the stocks you hold any more.` : "Loading…")} />;
  const held: J[] = ((r.trades ?? []) as J[]).filter((x) => x.id), first = held.find((x) => x.state === "fired") ?? held[0], on = tab === "stock" || held.some((x) => x.id === tab) ? tab! : first?.id ?? "stock";
  const top = held.length > 0 ? <div className="dk-which">{held.map((x) => <button key={x.id} className={`chip ${x.id === on ? "on" : ""}`} onClick={() => setTab(x.id)}>{held.length > 1 || !x.shape ? x.name : `The ${x.shape}`}{held.some((y) => y.account !== x.account) ? `, ${x.account}` : ""}</button>)}<button className={`chip ${on === "stock" ? "on" : ""}`} onClick={() => setTab("stock")}>{t} itself{r.status === "act" && <span className="dn"> !</span>}</button></div> : null;
  if (on !== "stock") return <Held key={on} id={on} plan={plans.find((p) => p.id === on) ?? null} stock={{ ticker: t, why: r.why ?? first?.why ?? "", log: was }} top={top} />;
  return <><section className="panel dk-pic">{top}<div className="dk-fill dk-page"><HeldTop r={r} /></div></section><section className="panel dk-act"><h3>Levels and drivers</h3><div className="dk-fill dk-page"><HeldLevels r={r} /></div><div className="dk-foot"><button className="btn wide" onClick={() => go(`stocks/ticker?t=${encodeURIComponent(t)}`)}>Everything on {t}</button></div></section></>;
}
