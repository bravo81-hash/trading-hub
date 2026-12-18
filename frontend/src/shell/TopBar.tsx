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
      {/* 18 Dec 2026: the three fast workspaces and the standalone Desk page (each opens as its own page) */}
      <span className="ws-links" style={{ display: "inline-flex", gap: 4, marginRight: 8 }}>
        {[["/markets", "Markets"], ["/index", "Index"], ["/stocks", "Stocks"], ["/desk", "Desk HTML"]].map(([href, label]) => (
          <a key={href} href={href} target="_blank" rel="noopener" title={label + " workspace (opens in a new tab)"}
            style={{ padding: "4px 9px", border: "1px solid var(--line)", borderRadius: 6, color: "var(--blue)", textDecoration: "none", fontWeight: 650, fontSize: 12, whiteSpace: "nowrap" }}>{label} ↗</a>
        ))}
      </span>
      <button className="search" onClick={onSearch}>⌕ Find a tab… <span className="kbd">Ctrl K</span></button>
      <button className={tab === "stage" ? "stage on" : "stage"} onClick={() => onTab("stage")}>▲ Stage</button>
      <button className="gear" onClick={() => onTab("system")} title="System: settings, data, sharing, guide">⚙</button>
      <button className="gear" onClick={onTheme} title="Dark / light">◐</button>
    </header>
  );
}
