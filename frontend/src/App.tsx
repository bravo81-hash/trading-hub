import { useEffect, useState } from "react";

// Tab order and names approved 2 Dec 2026 (docs/PROPOSALS.md).
const TABS = [
  { id: "desk", label: "Desk" },
  { id: "positions", label: "Positions" },
  { id: "risk", label: "Risk & P&L" },
  { id: "market", label: "Market" },
  { id: "index", label: "Index" },
  { id: "stocks", label: "Stocks" },
  { id: "review", label: "Review" },
] as const;

type Shell = {
  landing: string;
  et: string;
  melbourne: string;
  session: string;
  minutes_to_last_hour: number | null;
  account: string;
  tws: { port: number | null; connected: boolean };
  staging_enabled: boolean;
  configured: boolean;
};

const KNOWN = new Set<string>([...TABS.map((t) => t.id), "stage"]);
const fromHash = () => (KNOWN.has(location.hash.slice(1)) ? location.hash.slice(1) : "");

export default function App() {
  const [shell, setShell] = useState<Shell | null>(null);
  const [tab, setTab] = useState<string>(fromHash);

  useEffect(() => {
    // Refresh every 30 s so the clocks, session phase and last-hour countdown stay current.
    const load = () =>
      fetch("/api/shell")
        .then((r) => r.json())
        .then((s: Shell) => {
          setShell(s);
          setTab((t) => t || s.landing);
        })
        .catch(() => {
          setShell(null);
          setTab((t) => t || "desk");
        });
    load();
    const id = window.setInterval(load, 30_000);
    return () => window.clearInterval(id);
  }, []);

  const go = (id: string) => {
    setTab(id);
    location.hash = id;
  };

  return (
    <div className="app">
      <header className="top">
        <span className="brand">◆ Trading Hub</span>
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id ? "tab on" : "tab"} onClick={() => go(t.id)}>
            {t.label}
          </button>
        ))}
        <span className="spacer" />
        <button className={tab === "stage" ? "stage on" : "stage"} onClick={() => go("stage")}>
          ▲ Stage
        </button>
      </header>
      <div className="status">
        <span className="chip">{shell?.account ?? "MGN"} ▾</span>
        <span className="chip">
          <span className={shell?.tws.connected ? "dot g" : "dot r"} />
          TWS {shell?.tws.port === 7497 ? "PAPER" : shell?.tws.port === 7496 ? "LIVE" : "port unknown"} 🔒
          {shell?.tws.connected ? "" : " · not connected"}
        </span>
        {shell && !shell.configured && <span className="chip warn">Not configured: add settings.local.yaml</span>}
        <span className="spacer" />
        {shell ? (
          <span>
            <b>{shell.et} ET</b> · {shell.melbourne} MEL · {shell.session}
            {shell.minutes_to_last_hour !== null && ` · last hour in ${shell.minutes_to_last_hour} min`}
          </span>
        ) : (
          <span className="muted">backend not reachable</span>
        )}
      </div>
      <main className={tab === "stage" ? "page stage-page" : "page"}>
        {tab === "stage" ? (
          <p>
            ORDER STAGING: nothing transmits.{" "}
            {shell?.staging_enabled ? "" : "Staging is switched off until cutover."}
          </p>
        ) : (
          <p className="muted">{TABS.find((t) => t.id === tab)?.label} — built in Phase 3.</p>
        )}
      </main>
    </div>
  );
}
