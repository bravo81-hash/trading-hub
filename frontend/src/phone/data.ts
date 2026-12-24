// Pairing, sync and encryption for the phone app. The phone talks only to GitHub (api.github.com), never to the PC.
// Pairing: the hub's QR code opens  <app>/#pair=<base64url {r: repo, t: token, k: key}>; we keep it in localStorage
// and wipe the fragment. Snapshot: branch `snapshot`, file snapshot.json, AES-256-GCM over gzipped JSON
// (additional data "hub-phone/1"), the same format as backend/trading_hub/phone/crypt.py.
/* eslint-disable @typescript-eslint/no-explicit-any */
export type J = any;
export type Pair = { r: string; t: string; k: string };
export type Note = { id: string; kind: "note" | "watch" | "flag" | "alerts"; text: string; ref?: string; tag?: string; created: string };

const CFG = "hubPhone.pair", SNAP = "hubPhone.snap", ETAG = "hubPhone.etag", QUEUE = "hubPhone.queue", SENT = "hubPhone.sent";
const AAD = new TextEncoder().encode("hub-phone/1");
const API = "https://api.github.com";

export function b64urlToBytes(s: string): Uint8Array {
  s = s.replace(/-/g, "+").replace(/_/g, "/");
  while (s.length % 4) s += "=";
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}
const b64ToBytes = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
function bytesToB64(b: Uint8Array): string {
  let s = "";
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return btoa(s);
}

/** Reads #pair=… once (then removes it from the address bar and history). */
export function takePairing(): Pair | null {
  const m = location.hash.match(/pair=([A-Za-z0-9_-]+)/);
  if (m) {
    try {
      const p = JSON.parse(new TextDecoder().decode(b64urlToBytes(m[1]))) as Pair;
      if (p.r && p.t && p.k) {
        localStorage.setItem(CFG, JSON.stringify(p));
        localStorage.removeItem(ETAG);
      }
    } catch { /* a damaged link: stay unpaired */ }
    history.replaceState(null, "", location.pathname + location.search);
  }
  try { return JSON.parse(localStorage.getItem(CFG) || "null"); } catch { return null; }
}

export function unpair(): void {
  [CFG, SNAP, ETAG, QUEUE, SENT].forEach((k) => localStorage.removeItem(k));
}

async function key(p: Pair, use: KeyUsage[]): Promise<CryptoKey> {
  return crypto.subtle.importKey("raw", b64urlToBytes(p.k), "AES-GCM", false, use);
}

async function gunzip(b: ArrayBuffer): Promise<string> {
  return new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream("gzip"))).text();
}
async function gzip(s: string): Promise<ArrayBuffer> {
  return new Response(new Blob([s]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer();
}

export async function decrypt(p: Pair, blob: J): Promise<J> {
  const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: b64ToBytes(blob.iv), additionalData: AAD }, await key(p, ["decrypt"]), b64ToBytes(blob.ct));
  return JSON.parse(await gunzip(pt));
}

export async function encrypt(p: Pair, obj: J): Promise<J> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: AAD }, await key(p, ["encrypt"]), await gzip(JSON.stringify(obj)));
  return { v: "hub-phone/1", built: new Date().toISOString(), iv: bytesToB64(iv), ct: bytesToB64(new Uint8Array(ct)) };
}

function gh(p: Pair, path: string, init: RequestInit = {}): Promise<Response> {
  const h = new Headers(init.headers);
  h.set("Authorization", `Bearer ${p.t}`);
  h.set("X-GitHub-Api-Version", "2022-11-28");
  if (!h.has("Accept")) h.set("Accept", "application/vnd.github+json");
  return fetch(`${API}/repos/${p.r}${path}`, { ...init, headers: h, cache: "no-store" });
}

export type Loaded = { data: J; from: "network" | "cache" | "demo"; error?: string };

/** The last copy we decrypted, for opening offline. */
export async function cached(p: Pair): Promise<J | null> {
  const s = localStorage.getItem(SNAP);
  if (!s) return null;
  try { return await decrypt(p, JSON.parse(s)); } catch { return null; }
}

export async function fetchSnapshot(p: Pair): Promise<Loaded> {
  const old = await cached(p);
  try {
    const h: Record<string, string> = { Accept: "application/vnd.github.raw+json" };
    const et = localStorage.getItem(ETAG);
    if (et && old) h["If-None-Match"] = et;
    const r = await gh(p, "/contents/snapshot.json?ref=snapshot", { headers: h });
    if (r.status === 304 && old) return { data: old, from: "network" };
    if (r.status === 401 || r.status === 403) throw new Error("GitHub refused the token (expired or no access): pair the phone again from the hub.");
    if (r.status === 404) throw new Error("No copy from the PC yet: switch on phone sync in the hub (System → Phone).");
    if (!r.ok) throw new Error(`GitHub answered ${r.status}`);
    const text = await r.text();
    const data = await decrypt(p, JSON.parse(text));
    localStorage.setItem(SNAP, text);
    const e = r.headers.get("ETag");
    if (e) localStorage.setItem(ETAG, e);
    return { data, from: "network" };
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    if (old) return { data: old, from: "cache", error: msg };
    throw new Error(msg.includes("decrypt") || msg.includes("operation") ? "Can't read the copy with this phone's key: pair again." : msg);
  }
}

// ---------------------------------------------------------------- notes (phone -> hub)
export function queued(): Note[] {
  try { return JSON.parse(localStorage.getItem(QUEUE) || "[]"); } catch { return []; }
}
export function sentLocal(): Note[] {
  try { return JSON.parse(localStorage.getItem(SENT) || "[]"); } catch { return []; }
}

export function newNote(kind: Note["kind"], text: string, ref?: string, tag?: string): Note {
  const id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
  return { id, kind, text: text.trim().slice(0, 2000), ref: ref || undefined, tag: tag || undefined, created: new Date().toISOString() };
}

export function enqueue(n: Note): void {
  localStorage.setItem(QUEUE, JSON.stringify([...queued(), n]));
}

/** Sends every queued note. A note that fails stays queued for the next try. Returns how many went. */
let flushing: Promise<number> | null = null;

export function flush(p: Pair | null): Promise<number> {
  if (!p) return Promise.resolve(0);
  // One flush at a time: overlapping runs would both read the queue and overwrite each other's result.
  const run = (flushing ?? Promise.resolve(0)).then(() => flushOnce(p));
  const mine = run.finally(() => { if (flushing === mine) flushing = null; });
  flushing = mine;
  return mine;
}

async function flushOnce(p: Pair): Promise<number> {
  let n = 0;
  const left: Note[] = [];
  const sent = sentLocal();
  const batch = queued();
  for (const note of batch) {
    try {
      const body = JSON.stringify(await encrypt(p, note));
      const r = await gh(p, `/contents/inbox/${note.id}.json`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: "phone note", content: btoa(body) }),
      });
      if (!r.ok && r.status !== 422) throw new Error(String(r.status)); // 422: already there
      sent.push(note);
      n++;
    } catch {
      left.push(note);
    }
  }
  // Keep notes queued while this ran (they were not in this batch).
  const later = queued().filter((q) => !batch.some((b) => b.id === q.id));
  localStorage.setItem(QUEUE, JSON.stringify([...left, ...later]));
  localStorage.setItem(SENT, JSON.stringify(sent.slice(-60)));
  return n;
}
