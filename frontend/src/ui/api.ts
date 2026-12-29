// Fetch helpers. POSTs carry the per-start token from /api/shell (BUG-16).
let token = "";
export const setToken = (t: string) => { token = t; };
export const getToken = () => token;

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function handle<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = j.detail ?? msg;
      if (r.status === 503 && j.waiting) location.reload();   // the hub moved to his other computer: this address now has the page that says so
    } catch { /* body not JSON */ }
    throw new ApiError(r.status, msg);
  }
  return r.json() as Promise<T>;
}

export const getJSON = <T>(url: string, signal?: AbortSignal) => fetch(url, { signal }).then((r) => handle<T>(r));

const post = (url: string, body?: unknown) =>
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Hub-Token": token },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

/** Sends with the token. It changes each time the hub starts, so a page left open across a restart gets a 403
 *  "X-Hub-Token": fetch the new token from /api/shell and retry once. */
async function withToken(send: () => Promise<Response>): Promise<Response> {
  let r = await send();
  if (r.status === 403) {
    const detail = await r.clone().json().then((j) => String(j?.detail ?? "")).catch(() => "");
    if (detail.includes("X-Hub-Token")) {
      try { setToken((await getJSON<{ token: string }>("/api/shell")).token); } catch { /* hub still down: report the 403 */ }
      r = await send();
    }
  }
  return r;
}

export const postJSON = async <T>(url: string, body?: unknown): Promise<T> => handle<T>(await withToken(() => post(url, body)));

/** Hands a file to the hub as it is, with its name and time in the address. */
export const sendFile = async <T>(url: string, f: File): Promise<T> => handle<T>(await withToken(() =>
  fetch(`${url}?name=${encodeURIComponent(f.name)}&modified=${Math.floor(f.lastModified / 1000)}`,
    { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Hub-Token": token }, body: f })));

/** Saves a file of his fills from the hub. The hub gives it only to its own page, so a plain link can't fetch it. */
export async function download(url: string, name: string): Promise<void> {
  const r = await withToken(() => fetch(url, { headers: { "X-Hub-Token": token } }));
  if (!r.ok) { await handle(r); return; }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}
