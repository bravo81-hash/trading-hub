// Day or night colors on the phone (N19). Until he taps the button the app follows the phone's own setting.
const KEY = "hubPhone.theme";
export type Look = "light" | "dark";

/** What he chose, else what the phone is set to. Anything else that was saved counts as no choice. */
export const lookOf = (saved: string | null, phoneLight: boolean): Look => (saved === "light" || saved === "dark" ? saved : phoneLight ? "light" : "dark");

const media = () => matchMedia("(prefers-color-scheme: light)");
export const look = (): Look => lookOf(localStorage.getItem(KEY), media().matches);

/** Paint the page, and the phone's own bar above it. */
export function paint(): Look {
  const l = look();
  document.documentElement.dataset.theme = l;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", getComputedStyle(document.documentElement).getPropertyValue("--bar").trim() || "#0f141b");
  return l;
}

export function flip(): Look {
  localStorage.setItem(KEY, look() === "light" ? "dark" : "light");
  return paint();
}

/** Calls back when the phone itself goes from day to night, which counts only while he has chosen nothing. */
export function onPhoneLook(f: () => void): () => void {
  const m = media();
  m.addEventListener("change", f);
  return () => m.removeEventListener("change", f);
}
