// G9: roll / management monitor for held ITM-diagonal short calls (HOLD / ROLL SOON / ROLL NOW), plus held positions context.
import { Column, Info, Meter, Missing, Panel, Pill, Tag, Tile, V } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { num } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { Fresh, ok, rollTone, useGet } from "./data";
import { Err } from "./parts";
import type { RollRow } from "./types";

export function Rolls({ bump }: { bump: unknown }) {
  const { openDrawer } = useHub();
  const roll = useGet<{ status: string; at?: string; rows: RollRow[] }>("/api/stocks/roll", bump);
  const held = useGet<{ status?: string; note?: string; tickers?: string[]; agg?: Record<string, unknown> }>("/api/stocks/held", bump);
  const rank = (r: RollRow) => ["ROLL NOW", "ROLL SOON", "HOLD"].indexOf(r.monitor?.state ?? "") + 1 || 9;
  const rows = roll.data?.status === "ok" ? [...roll.data.rows].sort((a, b) => rank(a) - rank(b)) : null;
  const n = (s: string) => rows?.filter((r) => r.monitor?.state === s).length ?? 0;
  const heldN = (held.data?.tickers ?? Object.keys(held.data?.agg ?? {})).length;

  const cols: Column<RollRow>[] = [
    { key: "t", label: "Ticker", render: (r) => <b>{r.ticker}</b> },
    { key: "s", label: "State", render: (r) => r.monitor?.state && r.monitor.state !== "n/a" ? <Pill tone={rollTone(r.monitor.state)}>{r.monitor.state}</Pill> : <Missing why={String(r.monitor?.text ?? "the short call could not be priced")} /> },
    { key: "short", label: "Short call", render: (r) => <span className="num">{r.short ?? "—"}</span> },
    { key: "leaps", label: "Long leg", render: (r) => <span className="num">{r.leaps || "—"}</span> },
    { key: "left", label: "Time value left", render: (r) => {
      const pct = r.monitor?.pct;
      return ok(pct) ? <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}><span style={{ width: 70 }}><Meter fill={pct / 100} tone={pct <= 10 ? "r" : pct <= 20 ? "a" : "g"} limit={0.2} /></span><span className="num">{pct}%</span></span> : <V v={null} why={String(r.monitor?.text ?? "short call not in the fetched chain")} />;
    } },
    { key: "gate", label: "Roll pays?", render: (r) => {
      const g = r.roll_gate;
      if (!g || g.status === "missing") return <V v={null} why={g?.text ?? "only checked for real positions with a new short from the structurer"} />;
      return <span title={g.text}><Pill tone={g.status === "ok" ? "g" : "a"}>{g.status === "ok" ? "Pays" : "Doesn't pay"}</Pill> <span className="num">{num(g.pct_month, 2)}%/mo</span></span>;
    } },
    { key: "col", label: "Collected", align: "r", render: (r) => <V v={num(r.monitor?.collected, 2)} why="fill price not in the positions data" /> },
    { key: "dte", label: "DTE", align: "r", render: (r) => <V v={num(r.monitor?.dte, 0)} why="short call not in the chain" /> },
    { key: "src", label: "Source", render: (r) => <span className="muted">{r.source ?? "—"}</span> },
  ];

  return (
    <>
      <div className="tiles">
        <Tile label="Roll now" value={rows ? String(n("ROLL NOW")) : null} why="press Find ideas on Ideas, with positions loaded" valueClass={n("ROLL NOW") ? "dn" : ""} info="10% or less of the collected time value left, or 5 or fewer days to expiry." />
        <Tile label="Roll soon" value={rows ? String(n("ROLL SOON")) : null} why="press Find ideas on Ideas, with positions loaded" info="20% or less of the collected time value left, or 7 or fewer days." />
        <Tile label="Hold" value={rows ? String(n("HOLD")) : null} why="press Find ideas on Ideas, with positions loaded" valueClass={n("HOLD") ? "up" : ""} />
        <Tile label="Held tickers" value={heldN ? String(heldN) : null} why={held.data?.note ?? held.err ?? "positions not loaded"} sub={held.data?.status === "ok" ? "from the read-only positions service" : undefined} />
      </div>
      <Err e={roll.err} title="Roll monitor not loaded" />
      <Panel title="Short-call roll monitor" info="Re-prices each held ITM diagonal's short call: time value left (mid minus intrinsic) against what was collected. Roll at 10-20% left or 5-7 days. Roll pays? = the structurer's new short as the roll: credit ÷ capital at risk (LEAPS fill − short fill) ÷ months added must be at least 1% a month, else close or hold (judgement, warning only). Look-only: it never places the roll."
        right={<span style={{ display: "flex", gap: 6, alignItems: "center" }}><Tag kind="heuristic" /><Fresh src="ibkr_positions" label="Positions" /><Fresh src="yahoo_chains" label="Chains" /></span>}>
        <FitTable columns={cols} rows={rows} rowKey={(r) => r.ticker} missingWhy={roll.data?.status === "missing" ? "press Find ideas on Stocks → Ideas first" : (roll.err ?? "loading")}
          empty="No held ITM-diagonal short calls found in your positions." onRowClick={(r) => openDrawer({
            title: <>{r.ticker} <Pill tone={rollTone(r.monitor?.state)}>{r.monitor?.state ?? "n/a"}</Pill></>, sub: r.source,
            body: <>
              <div className="muted">{String(r.monitor?.text ?? "")}</div>
              <div className="note">Basis: {r.basis ?? "—"}</div>
              <div style={{ fontSize: 12.5 }}><b>Roll gate</b> <Tag kind="heuristic" /> {r.roll_gate?.proposal ? <span className="muted">({r.roll_gate.proposal})</span> : null}<div className={r.roll_gate?.status === "fail" ? "dn" : "muted"}>{r.roll_gate?.text ?? "Not checked: only real positions with a new short from the structurer."}</div></div>
              {Array.isArray(r.exit_flags) && r.exit_flags.length > 0 && (
                <div style={{ display: "grid", gap: 4 }}>{r.exit_flags.map(([c, t]) => <details key={c} style={{ background: "var(--panel2)", borderRadius: 8, padding: "5px 8px" }}><summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 12 }}>{c}</summary><div className="muted" style={{ fontSize: 12 }}>{t}</div></details>)}</div>
              )}
              <div className="note"><Info text="Check the fill, the chain and the Greeks in TWS before rolling." /> Read-only: nothing here places or changes an order.</div>
            </>,
          })} />
      </Panel>
    </>
  );
}
