import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./ui/theme.css";

// After an update the old build's files are gone: a page left open reloads itself instead of going blank.
window.addEventListener("vite:preloadError", (e) => {
  e.preventDefault();
  try {
    if (sessionStorage.getItem("hub:reloaded") === "1") return; // once, so a real outage can't loop
    sessionStorage.setItem("hub:reloaded", "1");
  } catch { /* storage blocked: still reload */ }
  window.location.reload();
});
window.setTimeout(() => { try { sessionStorage.removeItem("hub:reloaded"); } catch { /* ignore */ } }, 30_000);

// 22 Dec 2026: /markets, /index and /stocks were separate pages; they live in the hub's own tabs now. Old links and
// bookmarks land on the tab that has the same thing.
const old = window.location.pathname.replace(/\/+$/, "");
const q = new URLSearchParams(window.location.search);
const MOVED: Record<string, string> = {
  "/markets": "market", "/index": "index/board", "/index/new": "index/board", "/index/manage": "risk/graph",
  "/stocks": "stocks/screen", "/stocks/screen": "stocks/screen", "/stocks/manage": "risk/graph",
  "/stocks/profile": q.get("t") ? `stocks/ticker?${new URLSearchParams({ t: q.get("t") as string, ...(q.get("s") ? { s: q.get("s") as string } : {}), v: "desk" })}` : "stocks/screen",
};
if (MOVED[old]) window.history.replaceState(null, "", `/#${MOVED[old]}`);

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
