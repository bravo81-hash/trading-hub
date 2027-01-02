// Today (23 Dec 2026, Bhavik: "I'm always jumping between the tabs and being confused"): the last hour on one screen. The
// list on the left is every job in order and never goes away; the middle is the one job he is on; look-ups open beside it.
// It replaced the five Session steps and the Stage tab. Keys: 1-4 sections, J/K move, Enter next.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useHub } from "../../shell/context";
import { Pill } from "../../ui/components";
import { type J } from "../market/data";
import StageTab from "../stage";
import { Bounce } from "./Bounce";
import { Brief } from "./Brief";
import { Check } from "./Check";
import { TodayCtx } from "./ctx";
import { Fresh } from "./Fresh";
import { useStepKeys } from "./keys";
import { Turn } from "./Turn";
import { allItems, fitList, rowOf, type Item, type Section } from "./list";
import { LookUps } from "./LookUps";
import { Entry, New } from "./New";
import { Notes } from "./Notes";
import { OwnAlertTask } from "./OwnAlert";
import { Stock } from "./Stock";
import { TicketTask } from "./Ticket";
import { Trade } from "./Trade";
import { go, useTodayList } from "./useTodayList";
import { Wrap } from "./Wrap";

const ROW = 27, HEAD = 104;   // one list line; the title above the list and the look-ups under it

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
  const { page, params, at, chk, man, ent, wrap, held, inbox, own, turn, tix, sections, items, left, ready, firstTrade, label, ctx, goNext } = useTodayList();
  // #today opens the first thing still to do; #today/trade the first trade. Decided once, then the address holds it.
  useEffect(() => {
    if (!page && ready) go(items.find((i) => i.state === "todo")?.at ?? "today/finish", true);
    else if (page === "trade" && !params.k && firstTrade) go(firstTrade.at, true);
  }, [page, params.k, ready, firstTrade?.at]);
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
  else if (page === "turn") body = <Turn q={turn} />;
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
