import { createContext, useContext } from "react";
import type { Shell } from "./types";

export type HubCtx = {
  shell: Shell | null;
  account: string; // alias ("MGN", "SMSF") or "All"; never an account ID
  setAccount: (a: string) => void;
  openDrawer: (d: { title: React.ReactNode; sub?: React.ReactNode; body: React.ReactNode; wide?: boolean }) => void;
  closeDrawer: () => void;
  refreshTick: number; // bumps on "r"; tabs re-fetch when it changes
};

export const Hub = createContext<HubCtx>({ shell: null, account: "MGN", setAccount: () => {}, openDrawer: () => {}, closeDrawer: () => {}, refreshTick: 0 });
export const useHub = () => useContext(Hub);
/** SPX/RUT calendars are paused by default (Settings → Index). Until the shell answers, treat them as paused. */
export const useCalendarsOn = () => { const s = useHub().shell; return !!s && !(s.paused ?? []).includes("cal"); };
