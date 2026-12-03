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

export const postJSON = <T>(url: string, body?: unknown) =>
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Hub-Token": token },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).then((r) => handle<T>(r));
