// Trade plans and flashcards on the phone (G34): the PC's own plans, pictures and cards, out of the hub's copy. To read and to learn.
import { useMemo, useState } from "react";
import { Face } from "../tabs/strategy/Face";
import { Gauge, Mini, PartBox, Picture } from "../tabs/strategy/PlanBits";
import { partsOf, STEPS, type Mode, type Pic, type Plans, type TradePlan } from "../tabs/strategy/plans";
import { useDeck } from "../tabs/strategy/useDeck";
import type { J } from "./data";
import { arr } from "./h";
import { Chip, Dot, Paged, Pills, Sheet } from "./ui";

const TONE: Record<string, string> = { g: "ok", a: "warn", n: "n" };
/** The pictures: the phone's own copy of each option trade's example. */
export const phonePics = (d: J): Record<string, Pic> => Object.fromEntries(arr(d.strategies).map((s) => [s.id, { xs: arr(s.xs), ys: arr(s.ys), legs: arr(s.legs), spot: s.spot ?? null }]));

export function PlanList({ d, wide }: { d: J; wide: boolean }) {
  const x = d.trade_plans as Plans, pics = useMemo(() => phonePics(d), [d]), [g, setG] = useState(x.groups[0].id), [open, setOpen] = useState<TradePlan | null>(null), [step, setStep] = useState(STEPS[0].id), [before, setBefore] = useState(false), o = open, out = step === "out", bad = step === "bad", parts = bad ? [] : wide && o ? partsOf(o).map((q) => q.id) : STEPS.find((s) => s.id === step)!.parts;
  const how = o && arr(d.strategies).find((s) => s.id === o.id);
  return (
    <div className="col fill">
      <Pills small value={g} on={setG} options={x.groups.map((q) => ({ id: q.id, label: q.label }))} />
      <Paged key={g} items={x.rows.filter((r) => r.group === g)} rowH={64} cols={wide ? 2 : 1} render={(r) => (
        <div key={r.id} className="rulecard srow" onClick={() => { setStep(STEPS[0].id); setBefore(false); setOpen(r); }}><Mini p={r} pic={pics[r.id] ?? null} w={64} h={34} /><div><b>{r.name}</b><span className="dim tiny">{r.say}</span></div><Dot t={TONE[r.tone]} /></div>)} />
      <Sheet open={!!o} onClose={() => setOpen(null)} title={o?.name ?? ""}>
        {o && <div className="pplan">
          <div className="rowx"><Chip t={TONE[o.tone]}>{o.status_label}</Chip>{o.was && <button className="plink" onClick={() => setBefore(!before)}>{before ? "Show it as it is now" : "As it was before"}</button>}</div>
          {o.was && o.why && !out && <p className="tiny dim">Changed: {o.why}</p>}
          {o.note && <div className="tp-note">{o.note}</div>}
          <Pills small value={step} on={setStep} options={[...(wide ? [{ id: STEPS[0].id, label: "The plan" }] : STEPS.filter((s) => s.id !== "turn" || !!o.turn?.length).map(({ id, label }) => ({ id, label }))), ...(how ? [{ id: "bad", label: "Goes wrong" }] : [])]} />
          {(wide || !out) && <div className="tp-pic"><Picture p={o} pic={pics[o.id] ?? null} tags={wide ? true : 38} /></div>}{(wide ? !bad : out) && <Gauge p={o} />}
          <div className="pboxes">{parts.map((q) => <PartBox key={q} p={o} part={q} old={before && !!o.was} mark />)}</div>
          {how && bad && <div className="cmp"><b className="tiny dn">How it goes wrong</b><p>{how.wrong}</p><b className="tiny up">What to do then</b><p>{how.fix}</p></div>}
          {(wide || !out) && <p className="tiny dim">Test: {o.test}. Entry rules: {o.proof[0].toLowerCase()}. Exit rules: {o.proof[1].toLowerCase()}.</p>}
        </div>}
      </Sheet>
    </div>
  );
}

export function PhoneCards({ d, wide }: { d: J; wide: boolean }) {
  const x = d.trade_plans as Plans, pics = useMemo(() => phonePics(d), [d]), [on, setOn] = useState("all"), [mode, setMode] = useState<Mode>("ask"), q = useDeck(x.rows, mode, on, "hubPhone.cards"), p = q.cur && x.rows.find((r) => r.id === q.cur!.sid)!;
  return (
    <div className="col fill pcards">
      <Pills small value={on} on={setOn} options={[{ id: "all", label: "All" }, ...x.groups.map((g) => ({ id: g.id, label: g.label }))]} />
      <div className="fc-bar"><div><i style={{ width: `${q.cards.length ? (100 * q.done) / q.cards.length : 0}%` }} /></div><span className="num">{q.done} of {q.cards.length}</span>
        <button className={`plink ${q.mix ? "on" : ""}`} onClick={q.shuffle}>{q.mix ? "Shuffled" : "Shuffle"}</button><button className="plink" onClick={() => setMode(mode === "ask" ? "plan" : "ask")}>{mode === "ask" ? "Whole plans" : "Questions"}</button></div>
      {q.cur && p ? <><Face c={q.cur} p={p} pic={pics[p.id] ?? null} flipped={q.flipped} onFlip={q.flip} group={x.groups.find((g) => g.id === p.group)!.say} touch small={!wide} />
        <div className="fc-acts">{q.flipped ? <><button className="fc-no" onClick={q.again}>Again</button><button className="fc-yes" onClick={q.got}>I knew it</button></> : <button className="fc-turn" onClick={q.next}>Skip</button>}</div></>
        : <div className="fc-done"><b>✓</b><h2>You know all {q.cards.length}</h2><button className="fc-turn" onClick={q.restart}>Start again</button></div>}
    </div>
  );
}
