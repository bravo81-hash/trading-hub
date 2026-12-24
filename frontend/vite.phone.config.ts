// The phone companion (src/phone/), built on its own into dist-phone/ for GitHub Pages (relative paths).
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

export default defineConfig({
  plugins: [react()],
  root: resolve(__dirname, "phone"),
  base: "./",
  publicDir: resolve(__dirname, "phone-public"),
  build: { outDir: resolve(__dirname, "dist-phone"), emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { port: 5180 },
});
