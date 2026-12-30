// Log, ONE check (C36): only what ONE and IBKR disagree about, each with what to do in ONE. IBKR is right. He records in ONE after the close, so before
// it the fills of today are said calmly and never count as an error. Every leg, names, cost basis and files are one click behind. Read-only.
import { useState } from "react";
import { useHub } from "../shell/context";
import { useNavCounts } from "../shell/navSlot";
import { postJSON } from "../ui/api";
import { Banner, FreshChip, Missing } from "../ui/components";
import { pnl0, timeET } from "../ui/fmt";
import { Pager, useRows } from "../ui/pagelist";
import { go } from "../ui/route";
import { useBooks } from "./After";
import { differences } from "./logLogic";

export default function OneCheck() {
  const { account, shell } = useHub(), b = useBooks(account), r = b.r, rows = differences(r, account), [busy, setBusy] = useState(false), [err, setErr] = useState<string | null>(null), { ref, n, page, setPage } = useRows(rows?.length ?? 0, 42);
  const after = shell?.session === "post" || shell?.session === "closed", todo = b.todo?.length ?? null, why = b.q.err ?? r?.one_error ?? (r ? "no ONE report" : b.q.data ? "open TWS and press Check now" : "reading"), legs = r ? r.legs.filter((l) => l.qty && (account === "All" || l.account === account)).length : null, cost = r?.recon?.pnl_divergence, split = account === "All" ? cost?.net : cost?.by_account[account];
  const files = b.files.filter((f) => f.rows), ready = files.every((f) => f.status === "COMPLETE");
  useNavCounts({ "positions/changes": todo ?? undefined, "positions/naming": b.names.length, "positions/import": files.filter((f) => f.status !== "COMPLETE").length });
  const check = () => { setBusy(true); setErr(null); postJSON("/api/positions/check").then(() => b.q.reload()).catch((e) => setErr(String(e.message ?? e))).finally(() => setBusy(false)); };
  const also: [string, string, React.ReactNode, string?][] = [["positions/changes", "Today's fills to record", todo == null ? <Missing why={why} /> : todo || "none", todo && after ? "wa" : ""], ["positions/import", "Import file for ONE", !r ? <Missing why={why} /> : !files.length ? "no fills today" : ready ? "ready" : "may be short", files.length ? (ready ? "up" : "wa") : ""],
    ["positions/naming", "Names that don't fit their legs", !r?.recon ? <Missing why={why} /> : b.names.length || "none", b.names.length ? "wa" : ""], ["positions/cost", "Cost basis difference", pnl0(split) ?? <Missing why={why} />], ["positions/legs", "Every leg as TWS has it", legs == null ? <Missing why={why} /> : `${legs} legs`], ["positions/held", "What you hold, by ticker", r ? "open" : <Missing why={why} />]];
  return (
    <div className="bk lg-two fit">
      <section className="panel lg-list lg-diff">
        <div className="ph"><h3>ONE against IBKR</h3><span className="muted">IBKR is right</span></div>
        {(err || (r && r.ibkr_errors.length > 0)) && <Banner tone="a" title={err ? "Couldn't check" : "IBKR answered with errors"}>{err ?? r!.ibkr_errors.join(" · ")}</Banner>}
        {rows && rows.length > 0 && <div className="lg-h"><span>Trade</span><span>IBKR</span><span>ONE</span><span>What to do</span></div>}
        <div className="lg-rows" ref={ref}>{rows?.slice(page * n, (page + 1) * n).map((d) => (
          <button key={d.id} onClick={() => go("positions/recon?v=full")}><span className="clip1" title={d.name}><b>{d.name}</b>{account === "All" && <em className="muted"> {d.account}</em>}</span><span className="num">{d.ibkr}</span><span className="num">{d.one}</span><span className={`clip1 ${after ? d.tone : ""}`} title={d.todo}>{d.todo}</span></button>))}
          {!rows?.length && <div className="lg-ok"><b className={rows ? "up" : ""}>{rows ? "All matched" : "Not checked"}</b><p className="muted">{rows ? "Every leg IBKR holds is in ONE at the same quantity." : `${why[0]?.toUpperCase()}${why.slice(1)}.`}</p></div>}</div>
        <Pager total={rows?.length ?? 0} n={n} page={page} setPage={setPage} />
        <p className="muted note">{after ? "Put these right in ONE, save its report, and this list empties by itself." : "Before the close a difference never blocks you: IBKR decides, and you record it in ONE after the close."}</p>
      </section>
      <section className="panel lg-side">
        <div className="ph"><h3>Also here</h3><FreshChip f={b.q.data?.freshness?.one_report} label="ONE report" /></div>
        <div className="lg-facts num">{also.map(([to, l, v, cls]) => <button key={to} onClick={() => go(to)}><span className="muted">{l}</span><b className={cls}>{v}</b></button>)}</div>
        <p className="muted note">{r?.one ? <>ONE's report of {timeET(r.one.modified_at, true) ?? "an unknown time"}, IBKR read {timeET(r.captured_at) ?? "at an unknown time"}.</> : ""}</p>
        <div className="dk-foot"><button className="btn wide" disabled={busy} onClick={check} title="Take a new IBKR snapshot and read the newest ONE report again">{busy ? "Checking…" : "Check now"}</button>{!!todo && <button className="btn go wide" onClick={() => go("today/record")}>Record today's fills</button>}</div>
      </section>
    </div>
  );
}
