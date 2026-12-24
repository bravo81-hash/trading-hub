// Every strategy on one page, in the same columns, so two can be weighed in a look. A row opens its page.
import { num, pnl0 } from "../../ui/fmt";
import { goWith } from "../../ui/route";
import { EdgeBar, Payoff, Wants } from "./draw";
import { edgeScale, shortPlan, type Strategy } from "./logic";

const ENDS = [["target", "--green", "target first"], ["time_win", "--teal", "date, in profit"], ["time_loss", "--amber", "date, at a loss"], ["stop", "--red", "stop first"]] as const;

export function SideBySide({ rows }: { rows: Strategy[] }) {
  return (
    <div className="panel st-side fit">
      <table className="num">
        <thead><tr><th>Strategy</th><th title="Which way the price may go for it to pay">Pays when</th><th title="Days to the first expiry, as the hub's card opens it">Days</th><th title="One lot of the example: a $100 stock, or SPX at 6,000">Can lose</th><th>Can make</th>
          <th>Take profit</th><th>Stop</th><th>Out by</th><th title="A simulation of the example under its own plan: 2,000 random paths with no trend. It shows how the plan tends to end, not an edge">How it ends</th>
          <th title="Average a trade after costs. Dot: the average. Bar: its 95% range. Ring: the same with every fill at the mid">Test, a trade</th></tr></thead>
        {(["index", "stocks"] as const).map((g) => {
          const mine = rows.filter((r) => r.group === g), scale = edgeScale(mine.filter((r) => r.id !== "bounce"));
          return (
            <tbody key={g}><tr className="grp"><th colSpan={9}>{g === "index" ? "Index: SPX, RUT" : "Stocks and ETFs"}</th><th className="axis"><span>{num(scale[0])}%</span><span>+{num(scale[1])}%</span></th></tr>
              {mine.map((r) => {
                const f = r.example.figures, p = shortPlan(r.example.plan), o = r.example.plan.odds;
                return (
                  <tr key={r.id} onClick={() => goWith("strategy", "how", { id: r.id })} title={r.say}>
                    <td className="nm"><Payoff s={r} w={52} h={24} /><span><b>{r.name}</b><i className={r.tone}>{r.status_label}</i></span></td>
                    <td><Wants w={r.wants} /></td><td>{f.dte}</td><td className="dn">{pnl0(f.max_loss) ?? "no limit"}</td><td className="up">{f.max_gain == null ? "no limit" : pnl0(f.max_gain)}</td>
                    <td>{p.target}</td><td>{p.stop}</td><td>{p.time}</td>
                    <td>{o ? <span className="st-ends" title={ENDS.map(([k, , t]) => `${t} ${Math.round(100 * (o[k] ?? 0))}%`).join("\n")}>{ENDS.map(([k, c]) => <i key={k} style={{ width: `${100 * (o[k] ?? 0)}%`, background: `var(${c})` }} />)}</span> : <span className="muted">a signal ends it</span>}</td>
                    <td><EdgeBar e={r.edge} scale={scale} /><b className="ev">{r.edge.value == null ? "" : `${r.edge.value > 0 ? "+" : r.edge.value < 0 ? "−" : ""}${Math.abs(r.edge.value)}%`}</b></td>
                  </tr>);
              })}</tbody>);
        })}
      </table>
      <p className="st-foot"><span>{ENDS.map(([k, c, t]) => <span key={k}><i style={{ background: `var(${c})` }} />{t}</span>)}</span><span className="muted">One lot of a made-up trade at model prices. Click a row for its page.</span></p>
    </div>
  );
}
