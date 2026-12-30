// The row of tabs above a place of the new layout (C32): its few pages, and beside them every older page the open one is made of.
import { useBackTo } from "../shell/backTo";
import { SLOT, useCounts } from "../shell/navSlot";
import { Badge } from "../ui/components";
import { pageAt, type PageOf } from "./bookLogic";

export function PlaceTabs({ name, pages, at, v, hide, onGo }: { name: string; pages: PageOf<string>[]; at: string; v?: string; hide?: ReadonlySet<string>; onGo: (at: string) => void }) {
  const cur = pageAt(pages, at, v), back = useBackTo(), counts = useCounts();
  if (!cur) return null;
  const own = cur.page.id === "trades";      // Book's fifth tab has no page of its own: Manage is the first of its details
  return (
    <nav className="bk-nav" aria-label={name}>
      <div className="dk-tabs" role="tablist">{pages.map((p) => <button key={p.id} role="tab" aria-selected={p === cur.page} className={p === cur.page ? "on" : ""} title={p.say} onClick={() => onGo(p.at)}>{p.label}</button>)}</div>
      {back && <button className="nav-back" onClick={() => onGo(back.at)} title={`Back to what you were doing: ${back.label}`}>← Back to <b>{back.label}</b></button>}
      <span id={SLOT} className="nav-slot" />
      <div className="bk-more"><span>{cur.more ? "" : "Details:"}</span>{cur.more && !own && <button title={`Back to ${cur.page.label}`} aria-label={`Back to ${cur.page.label}`} onClick={() => onGo(cur.page.at)}>←<i> {cur.page.label}</i></button>}
        {own && <button className={cur.more ? "" : "on"} onClick={() => onGo(cur.page.at)}>Manage</button>}
        {cur.page.more.filter((m) => !hide?.has(m.at)).map((m) => <button key={m.at} className={m.at === cur.more ? "on" : ""} onClick={() => onGo(m.at)}>{m.label}<Badge n={counts[m.at]} /></button>)}</div>
    </nav>
  );
}
