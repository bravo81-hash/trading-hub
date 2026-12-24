// Which build of the app this is, and moving to a newer one by itself (BUG-112). Android keeps an installed app in memory
// for days, so without this a new version was only seen after the app had been closed fully, and nothing said which one it was.
export type Build = { at: string; sha: string };
declare const __BUILD__: Build | undefined;
export const BUILD: Build | null = typeof __BUILD__ === "undefined" ? null : __BUILD__;
const TRIED = "hubPhone.moved";

/** Move to `now`? Only to a build made later than this one, and once per build, so a stale file can never make it loop. */
export const moves = (mine: Build | null, now: Partial<Build> | null, tried: string | null): boolean =>
  !!mine && !!now?.at && Date.parse(now.at) > Date.parse(mine.at) && tried !== now.at;

export async function published(): Promise<Build | null> {
  try {
    const r = await fetch("./version.json", { cache: "no-store" });
    return r.ok ? await r.json() : null;
  } catch { return null; }
}

/** Loads the newer build when there is one. `free` is asked last: never while he is typing or reading a sheet. */
export async function moveOn(free: () => boolean): Promise<void> {
  const now = await published();
  if (!moves(BUILD, now, sessionStorage.getItem(TRIED)) || !free()) return;
  sessionStorage.setItem(TRIED, now!.at);
  location.reload();
}
