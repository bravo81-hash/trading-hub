// His own alerts on the phone (N17), to read: what came true, how far the others are, and the change he planned. Set and changed on the PC.
import { Cond } from "../ui/CondRail";
import { standing, type OwnAlert } from "../ui/ownalerts";
import { legText } from "../tabs/story/logic";
import type { J } from "./data";
import { ago, arr } from "./h";
import { Chip, Paged } from "./ui";

const LIST = "On the PC: Book, My alerts. Or press “Tell me when” on a trade or in the Modeler.";
export const ownOf = (d: J, trade?: string): OwnAlert[] => (arr(d?.own_alerts?.rows) as OwnAlert[]).filter((a) => !trade || a.trade === trade);
export const cameTrue = (d: J) => ownOf(d).filter((a) => a.status === "met").length;

function One({ a, d, onTrade }: { a: OwnAlert; d: J; onTrade?: (id: string) => void }) {
  const s = standing(a), met = a.status === "met", rest = a.rows.slice(2);
  return (
    <div className={`oap ${met ? "met" : ""}`}>
      <div className="h"><b>{a.trade_name ?? a.symbol}</b><Chip t={met ? "act" : s.tone === "a" ? "warn" : "n"}>{s.text}</Chip></div>
      {a.rows.slice(0, 2).map((r, i) => <Cond key={i} r={{ ...r, say: r.say ?? "" }} marks={arr(a.marks) as OwnAlert["marks"]} />)}
      <div className="f"><span className="clip1">{a.plan ? <>⇄ <b>{a.plan.name}</b> {arr(a.plan.legs).map((l) => legText(l)).join(", ")}</> : a.note ?? "No change planned"}</span>
        {onTrade && a.trade && <button className="plink" onClick={() => onTrade(a.trade!)}>Trade ›</button>}</div>
      <span className="dim tiny clip1">{rest.length > 0 && `and ${rest.map((r) => `${r.say} (${r.text})`).join(", ")} · `}{met && a.met_at ? `Came true ${ago(a.met_at)}` : `As the PC saw it ${ago(d.read_at?.["own-alerts"] ?? d.built)}`}</span>
    </div>
  );
}

export function OwnAlerts({ d, trade, onTrade }: { d: J; trade?: string; onTrade?: (id: string) => void }) {
  const xs = ownOf(d, trade);
  if (!d.own_alerts) return <p className="dim">{d.missing?.["own-alerts"] ? `Not in this copy: ${d.missing["own-alerts"]}.` : "The hub on your PC doesn't send your own alerts yet: it needs its next update."}</p>;
  return <div className="oaps"><Paged items={xs} rowH={150} gap={8} render={(a) => <One key={a.id} a={a} d={d} onTrade={onTrade} />} empty={`None set. ${LIST}`} /></div>;
}
