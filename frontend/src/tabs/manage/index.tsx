// Book › Manage: every open trade on the left, sorted by what needs doing, and the chosen one's hold / roll / close board.
import { useEffect, useMemo } from "react";
import { Banner, ITabs, Missing, Pill, useSorted, type Column } from "../../ui/components";
import { day, pct, pnl0, signClass } from "../../ui/fmt";
import { usePick } from "../../ui/pickbar";
import { Pager, useRows } from "../../ui/pagelist";
import { goWith, useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useNavCounts } from "../../shell/navSlot";
import { useLive } from "../../shell/useLive";
import { useGet } from "../market/data";
import { AlertEditor } from "../alerts/Editor";
import { TradePlan } from "../plan/PlanView";
import { Story } from "../story/Story";
import { ManageBoard } from "./Board";
import type { Row } from "./logic";

const COLS: Column<Row>[] = [
  { key: "do", label: "To do", sort: (r) => r.do.rank, render: () => null }, { key: "t", label: "Ticker", sort: (r) => r.underlying, render: () => null }, { key: "n", label: "Name", sort: (r) => r.name, render: () => null },
  { key: "e", label: "Expiry", sort: (r) => r.expiry, render: () => null }, { key: "p", label: "P&L", sort: (r) => r.pnl, render: () => null }, { key: "pc", label: "%", sort: (r) => r.pnl_pct, render: () => null }];

export default function ManageView() {
  const { account, refreshTick, openDrawer } = useHub();
  const { params } = useRoute();
  const g = useGet("/api/manage", refreshTick);
  const live = useLive(), read: Row[] | null = g.data?.status === "ok" ? g.data.trades : null;
  const all = useMemo(() => read?.map((r) => { const x = live?.on ? live.trades[r.id] : undefined; return x?.pnl != null ? { ...r, pnl: x.pnl, pnl_pct: x.pct } : r; }) ?? null, [read, live]);      // the P&L as it streams (C30)
  const mine = useMemo(() => all?.filter((r) => account === "All" || r.account === account) ?? null, [all, account]);
  const pick = usePick(mine, (r) => ({ name: r.name, ticker: r.underlying, strategy: r.strategy ?? r.shape, expiries: r.expiries }), true);
  const s = useSorted(COLS, pick.rows), rows = s.rows ?? [];
  // ?t=PANW (a link from a stock) opens that name's most urgent trade
  const view = params.v === "plan" || params.v === "story" ? params.v : "do";
  const byTicker = params.t ? mine?.find((r) => r.underlying === params.t.toUpperCase()) : undefined;
  const cur = mine?.find((r) => r.id === params.id) ?? byTicker ?? rows[0] ?? null;
  const { ref, n, page, setPage } = useRows(rows.length, 46, rows.findIndex((r) => r.id === cur?.id));
  useEffect(() => setPage(0), [s.at, pick.on]);   // eslint-disable-line react-hooks/exhaustive-deps
  useNavCounts({ "risk/manage": all?.filter((r) => r.do.rank <= 1).length });
  if (!all) return <Banner tone={g.err ? "r" : "n"} title={g.err ? "Couldn't load your trades" : g.data ? "No trades to show" : "Loading your trades…"}>{g.err ?? g.data?.why}</Banner>;
  return (
    <div className="mgp fit">
      <aside className="panel mgp-list">
        {pick.bar}
        <div className="mgp-sort">{COLS.map((c) => <button key={c.key} className={`th-sort ${s.at?.key === c.key ? "on" : ""}`} onClick={() => s.click(c.key)}>{c.label}<i>{s.at?.key === c.key ? (s.at.desc ? "▼" : "▲") : ""}</i></button>)}</div>
        <div className="mgp-rows" ref={ref}>
          {rows.slice(page * n, (page + 1) * n).map((r) => (
            <button key={r.id} className={`mgp-row ${r.id === cur?.id ? "on" : ""}`} aria-current={r.id === cur?.id} title={`${r.name}\n${r.do.why}`} onClick={() => goWith("risk", "manage", { id: r.id, ...(view !== "do" && { v: view }) })}>
              <span className="l1"><b>{r.underlying}</b><span className="nm">{r.name}</span><Pill tone={r.do.tone}>{r.do.label}</Pill></span>
              <span className="l2 num"><span className="muted">{account === "All" ? `${r.account} · ` : ""}{day(r.expiry)?.replace(/^\w+\s/, "")} · {r.dte}d</span>
                <span className={signClass(r.pnl)}>{pnl0(r.pnl) ?? <Missing why={r.why_no_pnl ?? "not priced"} />}{r.pnl_pct != null && <span className="muted"> {pct(r.pnl_pct, true, 0)}</span>}</span></span>
            </button>))}
          {!rows.length && <p className="muted" style={{ padding: 6 }}>{pick.on ? "No trade matches the filter." : "No open trades in this account."}</p>}
        </div>
        <Pager total={rows.length} n={n} page={page} setPage={setPage} />
      </aside>
      {cur ? <div className="mgp-main">
        <div className="mgp-tabs"><ITabs items={[{ id: "do", label: "Hold, roll or close" }, { id: "plan", label: "Trade plan" }, { id: "story", label: "Story so far" }]} value={view} onChange={(v) => goWith("risk", "manage", { id: cur.id, ...(v !== "do" && { v }) })} />
          <span className="muted clip1">{cur.name} · {cur.account}</span><span className="spacer" />
          <button className="btn" onClick={() => openDrawer({ title: `Alert on ${cur.name}`, sub: cur.account, wide: true, body: <AlertEditor key={cur.id} start={{ ticker: cur.underlying, base: cur.id, name: cur.name }} /> })} title="Set a condition: a price, the P&L, a delta, days left. The hub and your phone tell you when it is true">Tell me when…</button>
          <button className="btn" onClick={() => goWith("model", "trade", { t: cur.underlying, base: cur.id })} title="Open it in the Modeler: change legs and see existing, modeled and combined on one graph">Model a change →</button></div>
        {view === "plan" ? <TradePlan key={cur.id} id={cur.id} /> : view === "story" ? <Story key={cur.id} id={cur.id} /> : <ManageBoard key={cur.id} id={cur.id} />}</div> : <div className="panel muted">Pick a trade.</div>}
    </div>
  );
}
