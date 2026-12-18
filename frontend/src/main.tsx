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

// 18 Dec 2026: /markets, /index and /stocks are three separate workspaces (own bundle, no hub shell, no refresh-all).
const wsPath = window.location.pathname.replace(/\/+$/, "");
const isWorkspace = ["/markets", "/index", "/stocks"].some((p) => wsPath === p || wsPath.startsWith(p + "/"));
if (isWorkspace) {
  void Promise.all([import("./workspaces/Workspaces"), import("@fontsource-variable/inter")]).then(([m]) => {
    ReactDOM.createRoot(document.getElementById("root")!).render(<m.default path={wsPath} />);
  });
} else {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>,
  );
}
