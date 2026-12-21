// The phone companion (src/phone/), built on its own into dist-phone/ for GitHub Pages (relative paths).
// It also ships the hub's Desk page (backend/trading_hub/static/desk.html) as desk.html, with desk-shim.js in front:
// inside the phone app the page's /api/... calls are answered from the phone copy instead of the PC.
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

function deskPage(): Plugin {
  return {
    name: "hub-desk-page",
    apply: "build",
    generateBundle() {
      const src = readFileSync(resolve(__dirname, "../backend/trading_hub/static/desk.html"), "utf8");
      if (!src.includes("<head>")) throw new Error("desk.html has no <head>: can't add the phone shim");
      this.emitFile({ type: "asset", fileName: "desk.html", source: src.replace("<head>", '<head>\n<script src="./desk-shim.js"></script>') });
    },
  };
}

export default defineConfig({
  plugins: [react(), deskPage()],
  root: resolve(__dirname, "phone"),
  base: "./",
  publicDir: resolve(__dirname, "phone-public"),
  build: { outDir: resolve(__dirname, "dist-phone"), emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { port: 5180 },
});
