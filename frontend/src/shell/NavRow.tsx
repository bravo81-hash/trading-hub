// The one menu row: the groups of this area, the pages of the open group, and what the open page is for in one line.
// Every page's own header row went here (23 Dec 2026), so the menu is in the same place on every screen.
import { Badge } from "../ui/components";
import { AREAS, viewOf, type AreaId } from "./nav";
import { SLOT, useCounts } from "./navSlot";
import { useBackTo } from "./backTo";

const lastIn = (group: string) => { try { return localStorage.getItem(`hub.group.${group}`); } catch { return null; } };
const remember = (group: string, at: string) => { try { localStorage.setItem(`hub.group.${group}`, at); } catch { /* private window */ } };

export function NavRow({ at, hide, onGo }: { at: string; hide?: ReadonlySet<string>; onGo: (at: string) => void }) {
  const cur = viewOf(at), counts = useCounts(), back = useBackTo();
  const area = AREAS.find((a) => a.id === (cur?.area.id as AreaId));
  if (!cur || !area) return null;
  const shown = (views: (typeof area.groups)[number]["views"]) => views.filter((x) => !hide?.has(x.at));
  const open = (g: (typeof area.groups)[number]) => {
    const views = shown(g.views), last = lastIn(`${area.id}.${g.id}`);
    onGo(views.some((x) => x.at === last) ? last! : views[0].at);
  };
  return (
    <nav className="navrow" aria-label={area.label}>
      {back && <button className="nav-back" onClick={() => onGo(back.at)} title={`Back to what you were doing: ${back.label}`}>← Back to <b>{back.label}</b></button>}
      {area.groups.length > 1 && <div className="subtabs" role="tablist">
        {area.groups.map((g) => <button key={g.id} role="tab" aria-selected={g.id === cur.group.id} className={g.id === cur.group.id ? "on" : ""} onClick={() => open(g)}
          title={shown(g.views).map((x) => x.label).join(" · ")}>{g.label}<Badge n={shown(g.views).reduce((n, x) => n + (counts[x.at] ?? 0), 0)} /></button>)}
      </div>}
      {(shown(cur.group.views).length > 1 || area.groups.length === 1) && <div className="itabs" role="tablist">
        {shown(cur.group.views).map((x) => <button key={x.at} role="tab" aria-selected={x.at === cur.at} className={x.at === cur.at ? "on" : ""} title={x.say}
          onClick={() => { remember(`${area.id}.${cur.group.id}`, x.at); onGo(x.at); }}>{x.label}<Badge n={counts[x.at]} /></button>)}
      </div>}
      <span className="nav-say" title={cur.say}>{cur.say}</span>
      <span id={SLOT} className="nav-slot" />
    </nav>
  );
}
