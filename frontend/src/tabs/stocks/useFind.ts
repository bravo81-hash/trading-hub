// The "Find ideas" run, for both layouts: one job on the hub (scan, then structures). A page only polls it, so a reload or a second press joins
// the running job instead of starting over, and the line says how far it has got (5 Dec 2026).
import { useEffect, useState } from "react";
import { getJSON, postJSON } from "../../ui/api";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
const errText = (e: unknown) => String((e as Error)?.message ?? e);
export const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}`;

export function useFind(account: string, demo: boolean, onDone: () => void, onErr: (e: string | null) => void): { job: J | null; busy: boolean; find: () => Promise<void> } {
  const [job, setJob] = useState<J | null>(null), busy = job?.state === "running";
  useEffect(() => {
    let live = true;
    let t: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const j = await getJSON<J>("/api/stocks/job");
        if (!live) return;
        setJob(j);
        if (j.state === "running") t = setTimeout(poll, 1500);
        else if (j.state === "done") onDone();
        else if (j.state === "error") onErr(j.error);
      } catch (e) { if (live) onErr(errText(e)); }
    };
    if (busy || job == null) poll();
    return () => { live = false; if (t) clearTimeout(t); };
  }, [busy]);      // eslint-disable-line react-hooks/exhaustive-deps
  const find = async () => {
    onErr(null);
    try { setJob(await postJSON<J>("/api/stocks/find", { account, demo })); } catch (e) { onErr(errText(e)); }
  };
  return { job, busy, find };
}
