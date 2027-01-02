// Ideas › Strategies › Trade plans (G34, 1 Jan 2027, Bhavik: "all the trade plans in dot points ... make it visually rich ... don't give me text dump").
// One strategy on one screen: its picture and six boxes of dot points. The words come from strategies/plans.yaml, the numbers from the rules themselves.
import { useEffect, useState, useSyncExternalStore } from "react";
import { Pill } from "../../ui/components";
import { day } from "../../ui/fmt";
import { goWith } from "../../ui/route";
import { Wants } from "./draw";
import type { Library } from "./logic";
import { Gauge, Mini, PartBox, Picture } from "./PlanBits";
import { partsOf, type Pic, type TradePlan } from "./plans";

/** What each option trade is drawn from: its example's result at the first expiry, in the range it opens on. */
export function picsOf(lib: Library): Record<string, Pic> {
  return Object.fromEntries(lib.rows.map((r) => {
    const g = r.example.graph, [lo, hi] = g.view ?? [-Infinity, Infinity], on = g.levels.flatMap((x, i) => (x >= lo && x <= hi ? [i] : []));
    return [r.id, { xs: on.map((i) => g.levels[i]), ys: on.map((i) => g.expiry[i]), legs: r.example.legs, spot: r.example.plan.spot ?? null }];
  }));
}

/** The groups as tabs and the strategies of the open one, with their pictures. */
export function Picker({ lib, cur, on, sub }: { lib: Library; cur: TradePlan; on: (id: string) => void; sub?: (p: TradePlan) => React.ReactNode }) {
  const { groups, rows } = lib.plans, pics = picsOf(lib);
  return (
    <nav className="panel tp-list" aria-label="Strategies">
      <div className="tp-groups" role="tablist">{groups.map((g) => <button key={g.id} role="tab" aria-selected={g.id === cur.group} className={g.id === cur.group ? "on" : ""} title={g.say} onClick={() => on(rows.find((r) => r.group === g.id)!.id)}>{g.label}<i>{rows.filter((r) => r.group === g.id).length}</i></button>)}</div>
      <small className="muted">{groups.find((g) => g.id === cur.group)?.say}</small>
      {rows.filter((r) => r.group === cur.group).map((r) => (
        <button key={r.id} className={`row ${r.id === cur.id ? "on" : ""}`} aria-current={r.id === cur.id} onClick={() => on(r.id)} title={r.say}>
          <Mini p={r} pic={pics[r.id] ?? null} /><span><b>{r.name}</b>{sub ? sub(r) : <em className={r.tone}>{r.status_label}</em>}</span></button>))}
    </nav>
  );
}

const NARROW = "(max-width: 1240px)", onWidth = (f: () => void) => { const q = window.matchMedia(NARROW); q.addEventListener("change", f); return () => q.removeEventListener("change", f); };

export function TradePlans({ lib, id }: { lib: Library; id: string | null }) {
  const { rows } = lib.plans, p = rows.find((r) => r.id === id) ?? rows[0], pic = picsOf(lib)[p.id] ?? null, at = rows.indexOf(p), go = (x: string) => goWith("strategy", "plans", { id: x });
  const [before, setBefore] = useState(false), old = before && !!p.was;
  const slim = useSyncExternalStore(onWidth, () => window.matchMedia(NARROW).matches);   // the strike names need more of a small picture
  const step = (n: number) => go(rows[(at + n + rows.length) % rows.length].id);
  useEffect(() => {
    const f = (e: KeyboardEvent) => { if (e.ctrlKey || e.metaKey || e.altKey || (e.target as HTMLElement).closest("input,select,textarea,[role=dialog]")) return; if (e.key === "ArrowRight") step(1); else if (e.key === "ArrowLeft") step(-1); };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  });
  return (
    <div className="tp fit">
      <Picker lib={lib} cur={p} on={go} />
      <section className="panel tp-main">
        <header><div><h3>{p.name} <Pill tone={p.tone}>{p.status_label}</Pill> <Wants w={p.wants} /></h3><p>{p.say}</p></div>
          <div className="tp-go"><button className="btn" onClick={() => step(-1)} aria-label="Previous strategy" title="Previous (←)">←</button><span className="num muted">{at + 1} of {rows.length}</span><button className="btn" onClick={() => step(1)} aria-label="Next strategy" title="Next (→)">→</button>
            {p.library && <button className="btn" onClick={() => goWith("strategy", "how", { id: p.id })} title="Its example trade, its test and the video">Test and example</button>}
            <button className="btn" onClick={() => goWith("strategy", "cards", { id: p.id })}>Flashcards</button><button className="btn primary" onClick={() => { location.hash = p.open; }} title="The page where the hub checks it today">Check it today →</button></div></header>
        <div className={`tp-body ${p.sketch ? "sk" : ""}`}>
          <div className="tp-left">
            {p.note && <div className="tp-note">{p.note}</div>}
            {p.was && <div className="tp-was"><div role="group" aria-label="Which version"><button className={old ? "" : "on"} aria-pressed={!old} onClick={() => setBefore(false)}>Now</button><button className={old ? "on" : ""} aria-pressed={old} onClick={() => setBefore(true)}>Before {day(p.was.until)?.replace(/^\w+\s/, "")}</button></div><p>{p.why}</p></div>}
            <div className="tp-pic"><Picture p={p} pic={pic} tall={1.3} tags={slim ? 54 : true} /></div>
            <Gauge p={p} />
            <div className="tp-test"><span><i>The test</i><b>{p.test}</b></span><span><i>Entry rules</i><b>{p.proof[0]}</b></span><span><i>Exit rules</i><b>{p.proof[1]}</b></span></div>
          </div>
          <div className="tp-parts">{partsOf(p).filter((x) => !old || x.id !== "turn").map((x) => <PartBox key={x.id} p={p} part={x.id} old={old} mark />)}</div>
        </div>
      </section>
    </div>
  );
}
