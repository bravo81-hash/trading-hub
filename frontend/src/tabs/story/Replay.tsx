// Review › Trade replay: any trade in ONE's report, open or closed, told step by step.
import { useEffect, useMemo, useState } from "react";
import { Banner, ITabs, Missing, useSorted, type Column } from "../../ui/components";
import { day, pnl0, signClass } from "../../ui/fmt";
import { Pager, useRows } from "../../ui/pagelist";
import { usePick } from "../../ui/pickbar";
import { goWith, useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet } from "../market/data";
import type { Overview, Row } from "./logic";
import { Story } from "./Story";

const COLS: Column<Row>[] = [{ key: "d", label: "Date", sort: (r) => r.to ?? r.from, render: () => null }, { key: "t", label: "Ticker", sort: (r) => r.ticker, render: () => null }, { key: "s", label: "Strategy", sort: (r) => r.strategy, render: () => null },
  { key: "p", label: "Result", sort: (r) => r.pnl, render: () => null }];

export default function Replay({ demo }: { demo: boolean }) {
  const { account } = useHub(), { params } = useRoute();
  const g = useGet(`/api/story${demo ? "?demo=true" : ""}`), d = g.data as Overview | null;
  const named = d?.trades.find((r) => r.key === params.key);
  const [show, setShow] = useState<"closed" | "open" | null>(null);
  const some = !!d?.trades.some((r) => !r.open), what = show ?? (named ? (named.open ? "open" : "closed") : some ? "closed" : "open");
  const mine = useMemo(() => d?.trades.filter((r) => r.open === (what === "open") && (account === "All" || r.account === account)) ?? null, [d, what, account]);
  const pick = usePick(mine, (r) => ({ name: r.name, ticker: r.ticker, strategy: r.strategy, expiries: r.expiries }), true);
  const s = useSorted(COLS, pick.rows), rows = s.rows ?? [];
  const cur = mine?.find((r) => r.key === params.key) ?? rows[0] ?? null;
  const { ref, n, page, setPage } = useRows(rows.length, 46, rows.findIndex((r) => r.key === cur?.key));
  useEffect(() => setPage(0), [s.at, pick.on, what]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!d || d.status !== "ok") return <Banner tone={g.err ? "r" : "n"} title={g.err ? "Couldn't load the trades" : d ? "No trades to replay" : "Reading ONE's report…"}>{g.err ?? d?.why}</Banner>;
  return (
    <div className="mgp fit">
      <aside className="panel mgp-list">
        <ITabs items={[{ id: "closed", label: "Closed" }, { id: "open", label: "Open" }]} value={what} onChange={setShow} />
        {pick.bar}
        <div className="mgp-sort">{COLS.map((c) => <button key={c.key} className={`th-sort ${s.at?.key === c.key ? "on" : ""}`} onClick={() => s.click(c.key)}>{c.label}<i>{s.at?.key === c.key ? (s.at.desc ? "▼" : "▲") : ""}</i></button>)}</div>
        <div className="mgp-rows" ref={ref}>
          {rows.slice(page * n, (page + 1) * n).map((r) => (
            <button key={r.key} className={`mgp-row ${r.key === cur?.key ? "on" : ""}`} aria-current={r.key === cur?.key} title={r.name} onClick={() => goWith("review", "replay", { key: r.key })}>
              <span className="l1"><b>{r.ticker}</b><span className="nm">{r.name}</span></span>
              <span className="l2 num"><span className="muted">{account === "All" ? `${r.account} · ` : ""}{day(r.to ?? r.from)?.replace(/^\w+\s/, "")} · {r.steps} step{r.steps > 1 ? "s" : ""}</span>
                <span className={signClass(r.pnl)}>{pnl0(r.pnl) ?? <Missing why={r.why ?? "not known"} />}</span></span>
            </button>))}
          {!rows.length && <p className="muted" style={{ padding: 6 }}>{pick.on ? "No trade matches the filter." : `No ${what} trades in this account.`}</p>}
        </div>
        <Pager total={rows.length} n={n} page={page} setPage={setPage} />
      </aside>
      {cur ? <div className="mgp-main one"><Story key={cur.key} k={cur.key} demo={demo} /></div> : <div className="panel muted">Pick a trade.</div>}
    </div>
  );
}
