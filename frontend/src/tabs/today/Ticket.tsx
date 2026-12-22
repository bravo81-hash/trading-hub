// Today › one Stage ticket as a task: check it, tick, type the symbol, and it is created in TWS with transmit off.
import { Missing } from "../../ui/components";
import { Ticket } from "../stage";
import type { J } from "../market/data";
import { Foot, useToday, type Q } from "./ctx";

export function TicketTask({ id, q }: { id: string; q: Q }) {
  const { go } = useToday();
  const t: J = (q.data?.tickets ?? []).find((x: J) => String(x.id) === id);
  return (
    <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}>
      <div className="panel td-col" style={{ overflow: "auto" }}>
        {t ? <><div className="ph" style={{ marginBottom: 4 }}><h2 style={{ fontSize: 16 }}>{t.name}</h2><span className="note">ticket #{t.id}</span></div>
          <div className="td-ticket"><Ticket key={t.id} first={t} done={() => { q.reload(); window.dispatchEvent(new Event("hub:badges")); }} /></div></>
          : <span className="muted"><Missing why={q.err ?? "not found"} /> {q.data ? `Ticket #${id} is not on Stage.` : q.err ?? "Loading the ticket…"}</span>}
      </div>
      <Foot><button className="btn" onClick={() => go("today/stage")}>All tickets</button></Foot>
    </div>
  );
}
