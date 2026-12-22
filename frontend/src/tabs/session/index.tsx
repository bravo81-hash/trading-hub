// Session (5 Dec 2026, MOCK_SESSION.html): the guided workflow, one screen per step, in order: 0 Brief (the old Desk,
// 6 Dec, MOCK_LAYOUT_6DEC.html), 1 Check (go / no-go), 2 Manage (trades due today), 3 Enter (one best structure per
// strategy), 4 Stage & wrap. The hub opens here. Every screen fits the viewport; Enter moves on, 0-4 jump to a step.
import { useHub } from "../../shell/context";
import { go, useRoute } from "../../ui/route";
import { useGet, type J } from "../market/data";
import { Brief } from "./Brief";
import { Check } from "./Check";
import { Enter } from "./Enter";
import { Manage } from "./Manage";
import { Wrap } from "./Wrap";
import { acctQ, STEPS, type Step, useStepKeys } from "./common";

const NAMES: Record<Step, string> = { brief: "Brief", check: "Check", manage: "Manage", enter: "Enter", wrap: "Stage & wrap" };

export default function SessionTab() {
  const { sub } = useRoute();
  const { account } = useHub();
  const step: Step = (STEPS as readonly string[]).includes(sub) ? (sub as Step) : "brief";
  const chk = useGet(`/api/session/check${acctQ(account)}`);
  const man = useGet(`/api/session/manage${acctQ(account)}`);
  const wrap = useGet(`/api/session/wrap${acctQ(account)}`);
  useStepKeys({ "0": () => go("session", "brief"), "1": () => go("session", "check"), "2": () => go("session", "manage"), "3": () => go("session", "enter"), "4": () => go("session", "wrap") }, []);
  const c: J = chk.data, m: J = man.data, w: J = wrap.data;
  const due: J[] = m?.due ?? [];
  const handled = due.filter((d) => d.log && d.log.status !== "open").length;
  const entries: J[] = (w?.entries ?? []).filter((e: J) => e.kind === "entry");
  const subs: Record<Step, { s: string; tone: "" | "done" | "warn" }> = {
    brief: { s: m?.status === "ok" ? `book, ${due.length} due, events, alerts` : "book, due, events, alerts", tone: "" },
    check: c ? { s: c.verdict.label, tone: c.verdict.state === "go" ? "done" : "warn" } : { s: chk.err ?? "checking…", tone: "" },
    manage: m?.status === "ok" ? { s: `${due.length} due${handled ? ` · ${handled} handled` : ""} · ${m.hold.filter((r: J) => r.plan?.act !== "marks").length} hold${m.hold.some((r: J) => r.plan?.act === "marks") ? ` · ${m.hold.filter((r: J) => r.plan?.act === "marks").length} not judged` : ""}`, tone: due.length && handled === due.length ? "done" : "" }
      : { s: m?.why ?? man.err ?? "loading…", tone: "" },
    enter: { s: entries.length ? `${entries.filter((e) => e.status !== "passed").length} order(s) · ${entries.filter((e) => e.status === "passed").length} passed` : "one best structure per strategy", tone: "" },
    wrap: { s: w?.day?.finished ? `finished ${String(w.day.finished).slice(11, 16)} ET` : `${entries.filter((e) => e.status === "to_place").length} to place · log open`, tone: w?.day?.finished ? "done" : "" },
  };
  return (
    <div className="sx fit">
      <div className="sx-steps">
        {STEPS.map((s, i) => (
          <button key={s} className={`sx-step ${subs[s].tone} ${s === step ? "cur" : ""}`} onClick={() => go("session", s)} title={`Key ${i}`}>
            <span className="n">{subs[s].tone === "done" && s !== step ? "✓" : i}</span>
            <span style={{ minWidth: 0 }}><span className="t" style={{ display: "block" }}>{NAMES[s]}</span><span className="s" style={{ display: "block" }}>{subs[s].s}</span></span>
          </button>
        ))}
        <Clock w={c?.window} />
      </div>
      {step === "brief" && <Brief />}
      {step === "check" && <Check q={chk} />}
      {step === "manage" && <Manage q={man} onLogged={() => { man.reload(); wrap.reload(); }} />}
      {step === "enter" && <Enter onLogged={() => wrap.reload()} entries={entries} />}
      {step === "wrap" && <Wrap q={wrap} onChange={() => { wrap.reload(); man.reload(); }} />}
    </div>
  );
}

function Clock({ w }: { w: J | null }) {
  if (!w) return <div className="sx-clock"><span className="muted">Clock loading…</span></div>;
  const left = w.minutes_left, to = w.minutes_to_start;
  const hm = (m: number) => `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
  return (
    <div className="sx-clock" title={`The last-hour window runs from 90 minutes before the close${w.start ? ` (${w.start} ET)` : ""}.`}>
      <div className="row">
        {left != null && <span className="muted" style={{ fontSize: 11 }}>CLOSE IN</span>}
        <span className="big num" style={left == null ? { fontSize: 15 } : undefined}>{left != null ? hm(left) : w.phase === "pre" ? "pre-market" : w.phase === "closed" ? "closed" : "after close"}</span>
        <span className="muted num" style={{ fontSize: 11.5 }}>{w.close ? `${left == null ? "close " : ""}${w.close} ET · ${w.close_mel} MEL` : "no session today"}</span>
      </div>
      <div className="sx-bar"><i style={{ width: `${100 * (w.elapsed ?? (left == null && to == null ? 1 : 0))}%` }} /></div>
      <div className="row muted" style={{ fontSize: 11 }}><span>{w.start ? (w.last_hour ? "in the last-hour window" : to != null ? `last hour in ${hm(to)}` : "") : ""}</span><span>{w.et} ET · {w.melbourne} MEL</span></div>
    </div>
  );
}
