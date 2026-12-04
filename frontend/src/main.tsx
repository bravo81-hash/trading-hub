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

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
