// Asking for the hub's alerts on this phone (N16). The phone's browser makes an address that only the hub's key can write to; it goes to the PC
// the way a note does, encrypted in the private sync repository. Nothing here can trade.
import type { AlertCfg } from "../ui/hours";
import { b64urlToBytes, enqueue, newNote } from "./data.ts";

const ASKED = "hubPhone.alerts";
export type Asked = { cfg: AlertCfg; at: string; id: string | null };
export const asked = (): Asked | null => { try { return JSON.parse(localStorage.getItem(ASKED) || "null"); } catch { return null; } };

export type Can = "yes" | "ask" | "blocked" | "no";
export function can(): Can {
  if (!("Notification" in window) || !("serviceWorker" in navigator) || !("PushManager" in window)) return "no";
  return Notification.permission === "granted" ? "yes" : Notification.permission === "denied" ? "blocked" : "ask";
}

const hex = async (s: string) => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 16);

/** This phone's address for that hub key: the one it has, or a new one when the hub's key changed. */
async function address(key: string): Promise<PushSubscription> {
  const reg = await navigator.serviceWorker.ready, want = b64urlToBytes(key), old = await reg.pushManager.getSubscription();
  const mine = old?.options.applicationServerKey ? new Uint8Array(old.options.applicationServerKey) : null;
  if (old && mine && mine.length === want.length && mine.every((b, i) => b === want[i])) return old;
  if (old) await old.unsubscribe();
  return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: want as BufferSource });
}

/** Sends his switches to the PC, with this phone's address while alerts are on. Throws with words he can act on. */
export async function ask(cfg: AlertCfg, key: string): Promise<Asked> {
  let sub: PushSubscriptionJSON | null = null, id: string | null = null;
  if (cfg.on) {
    if (can() === "no") throw new Error("This browser can't take alerts. Open the app from its icon on the home screen, installed with Chrome or Samsung Internet.");
    if ((await Notification.requestPermission()) !== "granted") throw new Error("Notifications are blocked for this app. Allow them in the phone's settings: Apps, Hub, Notifications.");
    const s = await address(key);
    sub = s.toJSON(); id = await hex(s.endpoint);
  }
  const { on, from, to, target, stop, date } = cfg, clean = { on, from, to, target, stop, date };
  const n = newNote("alerts", JSON.stringify({ cfg: clean, sub: sub && { endpoint: sub.endpoint, keys: sub.keys } }));
  enqueue(n);
  const a = { cfg: clean, at: n.created, id };
  localStorage.setItem(ASKED, JSON.stringify(a));
  return a;
}

const secs = (iso?: string | null) => (iso ? Math.floor(Date.parse(iso) / 1000) : 0);
/** What to show: his last choice while the PC hasn't read it yet, else what the PC holds. */
export function standing(push: { cfg?: AlertCfg; known?: string[] } | null | undefined, a: Asked | null): { cfg: AlertCfg | null; pending: boolean } {
  const hub = push?.cfg ?? null;
  if (a && secs(a.at) > secs(hub?.changed)) return { cfg: a.cfg, pending: true };
  return { cfg: hub, pending: false };
}

/** The PC no longer knows this phone (a new address, or a new hub key): worth asking again by itself, at most every half hour. */
export function lost(push: { cfg?: AlertCfg; known?: string[] } | null | undefined, a: Asked | null, id: string | null, now: number): boolean {
  return !!push?.cfg?.on && !!a?.cfg.on && !!id && !(push.known ?? []).includes(id) && now - Date.parse(a.at) > 30 * 60_000;
}
export async function repair(push: { key?: string; cfg?: AlertCfg; known?: string[] } | null | undefined): Promise<boolean> {
  if (!push?.key || can() !== "yes") return false;
  const a = asked();
  if (!a?.cfg.on || !push.cfg?.on) return false;
  const s = await address(push.key);
  if (!lost(push, a, await hex(s.endpoint), Date.now())) return false;
  await ask(push.cfg, push.key);
  return true;
}
