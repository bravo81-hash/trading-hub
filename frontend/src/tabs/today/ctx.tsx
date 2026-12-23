// What every task in Today shares: where "Next" goes, and the one row of buttons at the bottom of a task.
import { createContext, useContext, type ReactNode } from "react";
import type { J } from "../market/data";
import type { Item } from "./list";

export type Q = { data: J | null; err: string | null; loading: boolean; reload: () => void };
export type Today = { next: Item | null; goNext: () => void; go: (at: string) => void; changed: () => void; notes: J[]; clearFlags: (ref: string) => void; tickets: J[]; log: J[] };
export const TodayCtx = createContext<Today>({ next: null, goNext: () => undefined, go: () => undefined, changed: () => undefined, notes: [], clearFlags: () => undefined, tickets: [], log: [] });
export const useToday = () => useContext(TodayCtx);

/** "Next: SPX TimeEdge →", always bottom right, always the next thing that is still to do. */
export function NextButton() {
  const { next, goNext } = useToday();
  return <button className="go" onClick={goNext} title={next ? `${next.why}\nKey Enter` : "Nothing is left on the list"}>{next ? <>Next: {next.label} →</> : "All done ✓"}</button>;
}

/** The bottom row of a task: its own buttons on the left, Next on the right. */
export function Foot({ children }: { children?: ReactNode }) {
  return <div className="td-foot">{children}<span style={{ flex: 1 }} /><NextButton /></div>;
}
