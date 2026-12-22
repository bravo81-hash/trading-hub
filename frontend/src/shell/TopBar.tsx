import { Badge } from "../ui/components";
import { TABS } from "./tabs";

export function TopBar({ tab, badges, onTab, onSearch, onTheme }: { tab: string; badges: Record<string, number>; onTab: (id: string) => void; onSearch: () => void; onTheme: () => void }) {
  return (
    <header className="top">
      <span className="brand">◆ Trading Hub</span>
      {TABS.map((t) => (
        <button key={t.id} className={tab === t.id ? "tab on" : "tab"} onClick={() => onTab(t.id)} title={`g then ${t.key}`}>
          {t.label}<Badge n={badges[t.id]} hot={t.id === "session"} />
        </button>
      ))}
      <span className="spacer" />
      <a className="desk-link" href="/desk" title="The standalone Desk page: planner, playbooks, Visual Lab">Desk HTML</a>
      <button className="search" onClick={onSearch}>⌕ Find a tab… <span className="kbd">Ctrl K</span></button>
      <button className={tab === "stage" ? "stage on" : "stage"} onClick={() => onTab("stage")}>▲ Stage</button>
      <button className="gear" onClick={() => onTab("system")} title="System: settings, data, sharing, guide">⚙</button>
      <button className="gear" onClick={onTheme} title="Dark / light">◐</button>
    </header>
  );
}
