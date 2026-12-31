// Today › Fresh data: every reading the last hour stands on, how old it is, what uses it, and the button that reads it
// again. The same rows and the same ages as the data line on top (shell/line.ts), so the two can't disagree.
import { useHub } from "../../shell/context";
import { AREAS } from "../../shell/nav";
import { isBusy, refreshSteps, rowTone, rowWord, summary, type RowId } from "../../shell/line";
import { startRefresh, useRefresh } from "../../shell/Refresh";
import { useLine } from "../../shell/useLine";
import { Dot, Missing } from "../../ui/components";
import { Foot } from "./ctx";

const TODAY = AREAS[0].groups.flatMap((g) => g.views).filter((v) => v.at !== "today/data");
const NEEDS = AREAS[0].groups[0].views[0].needs;
const FROM: Partial<Record<RowId, string>> = { tws: "the link to IBKR", positions: "TWS", one: "the file you export from ONE", marks: "TWS, bid and ask of every leg you hold", greeks: "TWS and IBKR's account values", spx: "TWS option chain", rut: "TWS option chain", vix: "TWS, read with the SPX quotes",
  fly: "TWS option chain", closes: "daily closes: Yahoo, Cboe, Stooq", verdict: "worked out by the hub from the rows above" };

export function Fresh() {
  const { line, now, asked } = useLine();
  const { s: run } = useRefresh();
  const { account } = useHub();
  if (!line) return <div className="panel">{asked ? <><Missing why="no answer" /> The hub does not answer. Is it running? This page asks again every 20 seconds.</> : "Asking the hub…"}</div>;
  const sum = summary(line, NEEDS, now), { steps, fixes } = refreshSteps(line, NEEDS);
  const rows = line.rows.filter((r) => r.id === "tws" || NEEDS.includes(r.id));
  const reading = new Set((run?.running ? run.steps : []).filter((x) => x.state === "running").map((x) => x.key));
  const usedBy = (id: RowId) => TODAY.filter((v) => v.needs.includes(id)).map((v) => v.label);
  return (
    <div className="td-body" style={{ gridTemplateRows: "auto minmax(0, 1fr) auto" }}>
      <div className={`sx-verdict ${sum.tone === "b" || sum.tone === "n" ? "" : sum.tone}`}>
        <div className="l">Is this from today's session?</div>
        <div className="v" style={{ fontSize: 20 }}>{sum.bad.length ? sum.text.split(":")[0] : sum.text}</div>
        <div style={{ marginTop: 4 }}>{sum.bad.length && !fixes ? sum.bad.map((r) => r.why).filter(Boolean).join(" · ") : sum.bad.length ? "Refresh reads only the rows that are old. New trades wait for it; closing a trade never does." : sum.detail || " "}</div>
      </div>
      <div className="panel" style={{ minHeight: 0, overflow: "hidden" }}>
        <table className="frt">
          <thead><tr><th>Reading</th><th>Read</th><th>What to know</th><th>Used by</th><th>Comes from</th><th /></tr></thead>
          <tbody>{rows.map((r) => {
            const busy = isBusy(r, line, reading);
            return (
              <tr key={r.id}>
                <td style={{ whiteSpace: "nowrap" }}><Dot tone={busy ? "b" : rowTone(r)} /> <b>{r.label}</b></td>
                <td className={`num ${{ g: "up", a: "wa", r: "dn", b: "", n: "muted" }[rowTone(r)]}`} style={{ whiteSpace: "nowrap" }}>{busy ? "reading…" : rowWord(r, line, now)}</td>
                <td>{r.why ? <span className={`clip2${r.state === "ok" ? " muted" : ""}`} style={r.record ? { WebkitLineClamp: 4 } : undefined} title={r.why}>{r.why}</span> : <span className="muted">—</span>}</td>
                <td className="muted"><span className="clip2 one" title={usedBy(r.id).join(", ")}>{r.id === "tws" ? "everything marked TWS" : usedBy(r.id).join(", ")}</span></td>
                <td className="muted"><span className="clip2 one" title={FROM[r.id]}>{FROM[r.id] ?? ""}</span></td>
                <td className="r">{r.steps.length > 0 && <button className="btn" disabled={!!run?.running} onClick={() => startRefresh({ steps: r.steps, account })}>Read again</button>}</td>
              </tr>);
          })}</tbody>
        </table>
        <p className="note" style={{ marginTop: 8 }}>Option quotes count as current for {line.quote_max_min} minutes. {line.prep && <span className={line.prep.tone === "a" ? "wa" : ""}>{line.prep.text} </span>}{line.auto?.text ?? ""}</p>
      </div>
      <Foot>
        <button className={fixes ? "go grn" : "btn"} disabled={!!run?.running || !steps.length} onClick={() => startRefresh({ steps, account })}>⟳ {run?.running ? "Reading…" : fixes ? "Refresh what's old" : "Read everything again"} <span className="k">R</span></button>
      </Foot>
    </div>
  );
}
