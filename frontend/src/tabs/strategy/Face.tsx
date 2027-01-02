// One flashcard, both sides. A click turns it.
import { useEffect, useState } from "react";
import { Wants } from "./draw";
import { Gauge, Icon, PartBox, Picture } from "./PlanBits";
import { PARTS, partsOf, STEPS, type Card, type Pic, type TradePlan } from "./plans";

export function Face({ c, p, pic, flipped, onFlip, group, touch, small }: { c: Card; p: TradePlan; pic: Pic | null; flipped: boolean; onFlip: () => void; group: string; /** A phone: no strike tags on the small picture. */ touch?: boolean; /** Too narrow for six boxes: three steps instead. */ small?: boolean }) {
  const part = PARTS.find((x) => x.id === c.part), tone = part?.tone ?? (c.part === "name" ? "--blue" : "--teal"), secret = c.part === "name";
  const [step, setStep] = useState(0);
  useEffect(() => setStep(0), [c.id]);
  return (
    <div className={`fc ${flipped ? "on" : ""}`} style={{ "--c": `var(${tone})` } as React.CSSProperties} onClick={onFlip} role="button" tabIndex={0} aria-label={flipped ? "Answer. Turn back" : "Question. Turn for the answer"}>
      <div className="fc-in" key={c.id}>
        <div className="fc-side front" aria-hidden={flipped}>
          <header><span>{group}</span>{!secret && <Wants w={p.wants} />}</header>
          <div className="fc-pic"><Picture p={p} pic={pic} tags={!touch && c.part !== "setup"} /></div>
          <h2>{secret ? "Which trade is this?" : p.name}</h2>
          <p className="ask">{part && <Icon part={part.id} />}{secret ? p.say : part ? part.ask : "Say the whole plan: when, when not, entry, setup, exit, and if the market turns."}</p>
          <footer>{touch ? "Tap" : "Click"} to turn</footer>
        </div>
        <div className="fc-side back" aria-hidden={!flipped}>
          <header><b>{p.name}</b><span>{part?.title ?? (secret ? "The name" : "The whole plan")}</span></header>
          {c.part === "plan" && small ? <><nav className="fc-steps" onClick={(e) => e.stopPropagation()}>{STEPS.filter((s) => s.id !== "turn" || !!p.turn?.length).map((s, i) => <button key={s.id} className={i === step ? "on" : ""} tabIndex={flipped ? 0 : -1} onClick={() => setStep(i)}>{s.label}</button>)}</nav>
            <div className="fc-two">{STEPS[step].parts.map((x) => <PartBox key={x} p={p} part={x} />)}</div></>
            : c.part === "plan" ? <div className="fc-all">{partsOf(p).map((x) => <PartBox key={x.id} p={p} part={x.id} />)}</div>
            : secret ? <div className="fc-name"><h2>{p.name}</h2><p>{p.test}</p><i className={p.tone}>{p.status_label}</i></div>
              : <div className="fc-one"><PartBox p={p} part={part!.id} bare />{part!.id === "exit" && <Gauge p={p} />}{(touch ? part!.id === "setup" : part!.id !== "exit") && <div className="fc-pic"><Picture p={p} pic={pic} tags={small ? 38 : true} /></div>}</div>}
        </div>
      </div>
    </div>
  );
}
