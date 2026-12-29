// Today (23 Dec 2026, Bhavik: "I'm always jumping between the tabs and being confused"): the last hour on one screen. The
// list on the left is every job in order and never goes away; the middle is the one job he is on; look-ups open beside it.
// It replaced the five Session steps and the Stage tab. Keys: 1-4 sections, J/K move, Enter next.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useHub } from "../../shell/context";
import { setBackTo } from "../../shell/backTo";
import { summary } from "../../shell/line";
import { VIEWS, viewOf } from "../../shell/nav";
import { livePlan } from "../../shell/live";
import { useLive } from "../../shell/useLive";
import { useLine } from "../../shell/useLine";
import { postJSON } from "../../ui/api";
import { Pill } from "../../ui/components";
import { useRoute } from "../../ui/route";
import { useGet, type J } from "../market/data";
import StageTab from "../stage";
import { Bounce } from "./Bounce";
import { Brief } from "./Brief";
import { Check } from "./Check";
import { TodayCtx, type Today } from "./ctx";
import { Fresh } from "./Fresh";
import { acctQ, useStepKeys } from "./keys";
import { allItems, buildList, fitList, leftOf, newAt, nextOf, rowOf, stockAt, ticketAt, alertAt, tradeAt, type Item, type Section } from "./list";
import { LookUps } from "./LookUps";
import { Entry, New } from "./New";
import { useOwnAlerts } from "../alerts";
import { Notes } from "./Notes";
import { OwnAlertTask } from "./OwnAlert";
import { Stock } from "./Stock";
import { TicketTask } from "./Ticket";
import { Trade } from "./Trade";
import { Wrap } from "./Wrap";

/** The readings the whole last hour stands on: "Fresh data" is done when every one of them is current. */
const NEEDS = VIEWS.find((v) => v.at === "today/data")!.needs;
const ROW = 27, HEAD = 104;   // one list line; the title above the list and the look-ups under it
const SEEN = "hub.today.seen";
const go = (at: string, quiet = false) => { if (quiet) window.location.replace(`#${at}`); else window.location.hash = at; };

/** The pages he opened today (US day): "Go / no-go" and "Book and events" are done once read. */
function useSeen(day: string | null, at: string): ReadonlySet<string> {
  const read = (): { day: string | null; ats: string[] } => { try { return JSON.parse(localStorage.getItem(SEEN) ?? "null") ?? { day: null, ats: [] }; } catch { return { day: null, ats: [] }; } };
  const [seen, setSeen] = useState(read);
  useEffect(() => {
    if (!day) return;
    setSeen((s) => {
      const ats = s.day === day ? s.ats : [];
      if (s.day === day && ats.includes(at)) return s;
      const nx = { day, ats: [...ats, at] };
      try { localStorage.setItem(SEEN, JSON.stringify(nx)); } catch { /* private window */ }
      return nx;
    });
  }, [day, at]);
  return useMemo(() => new Set(seen.day === day ? seen.ats : []), [seen, day]);
}

/** How many list lines fit the window right now. */
function useRows() {
  const ref = useRef<HTMLElement>(null);
  const [rows, setRows] = useState(22);
  useEffect(() => {
    if (!ref.current) return;
    const ob = new ResizeObserver(([e]) => setRows(Math.max(12, Math.floor((e.contentRect.height - HEAD) / ROW))));
    ob.observe(ref.current);
    return () => ob.disconnect();
  }, []);
  return { ref, rows };
}

export default function TodayTab() {
  const { sub, params } = useRoute();
  const { account, shell } = useHub();
  const { line, now } = useLine();
  const page = sub || "";
  const at = page === "trade" && params.k ? tradeAt(params.k) : page === "stock" && params.t ? stockAt(params.t) : page === "new" && params.c ? newAt(params.c)
    : page === "ticket" && params.id ? ticketAt(params.id) : page === "alert" && params.id ? alertAt(params.id) : page ? `today/${page}` : "today";
  // the plans follow the option prices: a new read of either brings new P&L and new reasons
  const marksAt = Date.parse(line?.rows.find((r) => r.id === "marks")?.at ?? "") || 0;
  const chk = useGet(`/api/session/check${acctQ(account)}`), man = useGet("/api/session/manage", marksAt);   // every account: a trade due in another one is named
  const ent = useGet(`/api/session/enter${acctQ(account)}`), wrap = useGet(`/api/session/wrap${acctQ(account)}`);
  const held = useGet("/api/stocks/held-plans"), bounce = useGet("/api/stocks/bounce"), inbox = useGet("/api/phone/inbox?open_only=true");
  const own = useOwnAlerts(0);
  const [tick, setTick] = useState(0);
  const tix = useGet("/api/stage/tickets", tick);
  const tickets: J[] = tix.data?.tickets ?? [];
  const moving = page === "stage" || page === "ticket" || tickets.some((t) => t.status === "confirmed" || t.status === "staging");
  useEffect(() => { const id = window.setInterval(() => { if (!document.hidden) setTick((x) => x + 1); }, moving ? 5000 : 30_000); return () => window.clearInterval(id); }, [moving]);
  useEffect(() => { const f = () => setTick((x) => x + 1); window.addEventListener("hub:badges", f); return () => window.removeEventListener("hub:badges", f); }, []);

  const day: string | null = wrap.data?.today ?? null, seen = useSeen(day, at);
  const notes: J[] = inbox.data?.notes ?? [];
  const sum = line ? summary(line, NEEDS, now) : null;
  const minute = Math.floor(Date.now() / 60_000);      // the page renders at least every 30 s: an order leaves the list at its open
  const live = useLive(), plans = useMemo(() => man.data && { ...man.data, due: man.data.due?.map((r: J) => livePlan(r, live)), hold: man.data.hold?.map((r: J) => livePlan(r, live)) }, [man.data, live]);      // the P&L as it streams (C30)
  const sections = useMemo(() => buildList({
    account, seen, staging: !!shell?.staging_enabled, notes: inbox.data ? notes : null,
    fresh: sum ? { tone: sum.tone, text: sum.text, bad: sum.bad.length } : null,
    check: chk.data, manage: plans, enter: ent.data, wrap: wrap.data, tickets: tix.data, held: held.data, bounce: bounce.data, alerts: own.d?.alerts ?? null, now: minute * 60_000,
    errs: { check: chk.err, manage: man.err, enter: ent.err },
  }), [account, seen, shell?.staging_enabled, inbox.data, sum?.tone, sum?.text, chk.data, plans, ent.data, wrap.data, tix.data, held.data, bounce.data, minute, own.d, chk.err, man.err, ent.err]);
  const items = allItems(sections), next = nextOf(sections, at), left = leftOf(sections);
  const ready = (chk.data || chk.err) && (man.data || man.err) && line;

  // #today opens the first thing still to do; #today/trade the first trade. Decided once, then the address holds it.
  const firstTrade = sections[1].items.find((i) => i.state === "todo" && i.at.startsWith("today/trade?")) ?? sections[1].items.find((i) => i.at.startsWith("today/trade?"));
  useEffect(() => {
    if (!page && ready) go(items.find((i) => i.state === "todo")?.at ?? "today/finish", true);
    else if (page === "trade" && !params.k && firstTrade) go(firstTrade.at, true);
  }, [page, params.k, !!ready, firstTrade?.at]);
  const here = items[rowOf(items, at)];
  const label = (here && here.state !== "info" ? here.label : viewOf(at)?.label) ?? "Today";
  useEffect(() => { if (page) setBackTo({ at, label }); }, [page, at, label]);

  const goNext = useCallback(() => { if (next) go(next.at); }, [next?.at]);
  const changed = useCallback(() => { man.reload(); wrap.reload(); inbox.reload(); }, [man.reload, wrap.reload, inbox.reload]);
  const clearFlags = useCallback((ref: string) => {
    void Promise.all(notes.filter((n) => n.kind === "flag" && n.ref === ref).map((n) => postJSON(`/api/phone/inbox/${encodeURIComponent(n.id)}`, { done: true }))).catch(() => undefined).finally(inbox.reload);
  }, [inbox.data]);
  const ctx: Today = { next, goNext, go, changed, notes, clearFlags, tickets, log: wrap.data?.entries ?? [] };
  const move = (k: number) => { const i = rowOf(items, at); if (items.length) go(items[(Math.max(0, i) + k + items.length) % items.length].at); };
  const jump = (n: number) => { const s = sections[n].items; go((s.find((i) => i.state === "todo") ?? s[0]).at); };
  useStepKeys({ Enter: goNext, j: () => move(1), k: () => move(-1), "1": () => jump(0), "2": () => jump(1), "3": () => jump(2), "4": () => jump(3) }, [sections, at, goNext]);
  const entries: J[] = ((wrap.data?.entries ?? []) as J[]).filter((e) => e.kind === "entry");

  let body: ReactNode = <div className="panel muted">Reading today's list…</div>;
  if (page === "data") body = <Fresh />;
  else if (page === "check") body = <Check q={chk} />;
  else if (page === "brief") body = <Brief />;
  else if (page === "trade") body = <Trade q={man} k={params.k ?? null} />;
  else if (page === "stock") body = <Stock q={held} t={params.t ?? ""} log={wrap.data?.entries ?? []} />;
  else if (page === "notes") body = <Notes q={inbox} shown={[...(man.data?.due ?? []), ...(man.data?.hold ?? [])].map((r: J) => r.key)} />;
  else if (page === "alert") body = <OwnAlertTask q={own} id={params.id ?? ""} />;
  else if (page === "new") body = params.c ? <Entry q={ent} id={params.c} entries={entries} /> : <New q={ent} entries={entries} />;
  else if (page === "bounce" || page === "dips") body = <Bounce key={page} start={page === "dips" ? "dips" : "strict"} />;
  else if (page === "stage") body = <StageTab />;
  else if (page === "ticket") body = <TicketTask id={params.id ?? ""} q={tix} />;
  else if (page === "finish") body = <Wrap q={wrap} />;
  return (
    <TodayCtx.Provider value={ctx}>
      <div className="td fit">
        <List sections={sections} at={at} left={left} />
        <section className="td-task" aria-label={label}>{body}</section>
      </div>
    </TodayCtx.Provider>
  );
}

function List({ sections, at, left }: { sections: Section[]; at: string; left: number }) {
  const { account, setAccount } = useHub();
  const { ref, rows } = useRows();
  const shown = fitList(sections, rows, at), on = allItems(sections)[rowOf(allItems(sections), at)];
  return (
    <aside className="td-list" ref={ref}>
      <div className="td-h"><b>Today</b><span className={left ? "wa" : "up"}>{left ? `${left} left` : "all done ✓"}{account !== "All" && <span className="muted"> · {account}</span>}</span></div>
      <nav className="td-secs" aria-label="Today's list">
        {shown.map((s) => (
          <div key={s.id} className="td-sec">
            <div className="td-st"><span className="n">{s.n}</span>{s.title}</div>
            {s.items.map((i) => <Row key={`${i.at}${i.label}`} i={i} on={i === on} />)}
            {!!s.more && <button className="td-ft" onClick={() => go(s.id === "trades" ? "risk/plans" : s.id === "finish" ? "today/stage" : "today/new")}>+{s.more} more</button>}
            {s.others?.map((o) => <button key={o.account} className="td-ft wa" onClick={() => setAccount(o.account)} title={`Switch to ${o.account}`}>{o.n} more due in {o.account} →</button>)}
            {s.foot && <button className={`td-ft ${s.foot.tone === "a" ? "wa" : ""}`} onClick={() => go(s.foot!.at)}>{s.foot.text} →</button>}
          </div>))}
      </nav>
      <LookUps />
    </aside>
  );
}

function Row({ i, on }: { i: Item; on: boolean }) {
  return (
    <button className={`td-row st-${i.state} ${on ? "on" : ""}`} aria-current={on ? "step" : undefined} title={i.why} onClick={(e) => { if (e.detail) e.currentTarget.blur(); go(i.at); }}>
      <span className="mk">{i.state === "done" ? "✓" : i.state === "todo" ? "○" : "·"}</span>
      {i.pill && <Pill tone={i.pill.tone}>{i.pill.text}</Pill>}
      <span className="nm">{i.label}{i.note && <span className="wa" title="Flagged on your phone"> ✎</span>}</span>
      {i.right && <span className={`rt num ${{ g: "up", r: "dn", a: "wa", b: "", n: "muted" }[i.right.tone]}`}>{i.right.text}</span>}
    </button>
  );
}
