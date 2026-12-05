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
    try { msg = (await r.json()).detail ?? msg; } catch { /* body not JSON */ }
    throw new ApiError(r.status, msg);
  }
  return r.json() as Promise<T>;
}

export const getJSON = <T>(url: string) => fetch(url).then((r) => handle<T>(r));

const post = (url: string, body?: unknown) =>
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Hub-Token": token },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

/** POST with the token. The token changes each time the hub starts, so a page left open across a restart gets a
 *  403 "X-Hub-Token": fetch the new token from /api/shell and retry once. */
export async function postJSON<T>(url: string, body?: unknown): Promise<T> {
  let r = await post(url, body);
  if (r.status === 403) {
    const detail = await r.clone().json().then((j) => String(j?.detail ?? "")).catch(() => "");
    if (detail.includes("X-Hub-Token")) {
      try { setToken((await getJSON<{ token: string }>("/api/shell")).token); } catch { /* hub still down: report the 403 */ }
      r = await post(url, body);
    }
  }
  return handle<T>(r);
}
