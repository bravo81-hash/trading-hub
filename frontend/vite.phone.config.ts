// The phone companion (src/phone/), built on its own into dist-phone/ for GitHub Pages (relative paths).
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

// The app compares its own build with version.json and moves to a newer one by itself (src/phone/version.ts).
const BUILD = { at: new Date().toISOString(), sha: (process.env.GITHUB_SHA ?? "local").slice(0, 7) };

export default defineConfig({
  plugins: [react(), { name: "version", generateBundle() { this.emitFile({ type: "asset", fileName: "version.json", source: JSON.stringify(BUILD) }); } }],
  define: { __BUILD__: JSON.stringify(BUILD) },
  root: resolve(__dirname, "phone"),
  base: "./",
  publicDir: resolve(__dirname, "phone-public"),
  build: { outDir: resolve(__dirname, "dist-phone"), emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { port: 5180 },
});
