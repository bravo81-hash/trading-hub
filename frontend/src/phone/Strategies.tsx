// Every strategy on the phone: its payoff, when it fits, how it goes wrong and what the test said. To read, nothing to act on.
import { useState } from "react";
import { num } from "../ui/fmt";
import { spark } from "../tabs/strategy/logic";
import type { J } from "./data";
import { arr, isNum } from "./h";
import { PhoneCards, PlanList } from "./Plans";
import { Chip, Dot, MISSING, Paged, Pills, Sheet, useSub } from "./ui";

const TONE: Record<string, string> = { g: "ok", a: "warn", n: "n" };

function Payoff({ s, w, h, wide }: { s: J; w: number; h: number; wide?: boolean }) {
  if (arr(s.xs).length < 2) return null;
  const p = spark(s.xs, s.ys, w, h);
  return <svg className="spay" viewBox={`0 0 ${w} ${h}`} style={wide ? { width: "100%" } : { width: w, height: h }} aria-hidden="true"><polygon points={p.up} className="u" /><polygon points={p.down} className="d" /><path d={`M0,${p.zero} H${w}`} /><polyline points={p.line} /></svg>;
}

const VIEWS = ["plans", "cards"] as const;
/** The trade plans and the flashcards. A copy made before 1 Jan 2027 has neither: then the strategies as they were. */
export function Strategies({ d, wide }: { d: J; wide: boolean }) {
  const [v, set] = useSub("strategies", VIEWS);
  if (!arr(d.trade_plans?.rows).length) return <Old d={d} wide={wide} />;
  return <div className="col fill"><Pills value={v} on={set} options={[{ id: "plans", label: "Trade plans" }, { id: "cards", label: "Flashcards" }]} />{v === "cards" ? <PhoneCards d={d} wide={wide} /> : <PlanList d={d} wide={wide} />}</div>;
}

function Old({ d, wide }: { d: J; wide: boolean }) {
  const rows = arr(d.strategies), [open, setOpen] = useState<J | null>(null), o = open;
  const list = (title: string, xs: J[], cls: string) => <div className="cmp"><b className={`tiny ${cls}`}>{title}</b>{xs.map((x) => <p key={x.text}>{x.text}{x.video && <span className="dim tiny"> (video, not tested)</span>}</p>)}</div>;
  return (
    <div className="col fill">
      <Paged items={rows} rowH={64} cols={wide ? 2 : 1} render={(r) => (
        <div key={r.id} className="rulecard srow" onClick={() => setOpen(r)}><Payoff s={r} w={64} h={34} /><div><b>{r.name}</b><span className="dim tiny">{r.say}</span></div><Dot t={TONE[r.tone]} /></div>
      )} empty="The PC copy has no strategies yet: they come with its next hourly refresh." />
      <Sheet open={!!o} onClose={() => setOpen(null)} title={o?.name ?? ""}>
        {o && <>
          <div className="rowx"><Chip t={TONE[o.tone]}>{o.status_label}</Chip><Chip t="n">{o.edge?.label ?? MISSING}</Chip></div>
          <Payoff s={o} w={320} h={110} wide />
          <p className="tiny dim">One lot on {o.on}: {arr(o.legs).map((l) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${num(l.strike)}${l.right} ${l.dte}d`).join(", ")}. Can lose {isNum(o.max_loss) ? `$${num(Math.abs(o.max_loss))}` : "without limit"}, can make {isNum(o.max_gain) ? `${o.estimated ? "about " : ""}${`$${num(o.max_gain)}`}` : "without limit"}.</p>
          <div className="scols">{list("Put it on when", arr(o.good), "up")}{list("Leave it when", arr(o.bad), "dn")}
          <div className="cmp"><b className="tiny">Ways out, whichever comes first</b>{arr(o.exits).map((x: string) => <p key={x}>{x}</p>)}</div>
          <div className="cmp"><b className="tiny dn">How it goes wrong</b><p>{o.wrong}</p><b className="tiny up">What to do then</b><p>{o.fix}</p></div></div>
          <p className="tiny dim">{o.edge?.how}</p>
        </>}
      </Sheet>
    </div>
  );
}
