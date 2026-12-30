// Trying limits before keeping them, shared by the Limits page and the new layout's Limits (C32): what he types is saved as he goes and judges nothing
// until he keeps it. The rules themselves are limitRules.ts and the hub's.
import { useEffect, useRef, useState } from "react";
import { postJSON } from "../../../ui/api";
import type { Tone } from "../../../ui/components";
import { day } from "../../../ui/fmt";
import type { LimitsConfig } from "./data";
import { changes, type Draft } from "./limitRules";

const SAVE_MS = 700;

export function useTry(cfg: LimitsConfig, labels: string[], onKept: () => void) {
  const [draft, setDraft] = useState<Draft>(cfg.trial?.values ?? {});
  const [msg, setMsg] = useState<{ tone: Tone; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<number>();
  const edit = (d: Draft) => {
    setDraft(d); setMsg(null);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => { postJSON("/api/risk/limits/trial", { values: d }).catch((e) => setMsg({ tone: "r", text: `Not saved for later: ${e.message}` })); }, SAVE_MS);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const ch = changes(cfg.values, draft, labels);
  const keep = () => {
    window.clearTimeout(timer.current); setBusy(true);
    postJSON<{ config: LimitsConfig }>("/api/risk/limits/keep", { values: draft }).then((r) => {
      const w = r.config.pending;
      setDraft({}); onKept();
      setMsg({ tone: "g", text: w.length ? `Kept. ${w.length} looser value${w.length > 1 ? "s apply" : " applies"} from ${day(w[0].effective)}, the next US session; the rest now.` : "Kept, and in force now." });
    }).catch((e) => setMsg({ tone: "r", text: `Not kept: ${e.message}` })).finally(() => setBusy(false));
  };
  return { draft, edit, msg, busy, ch, keep };
}
