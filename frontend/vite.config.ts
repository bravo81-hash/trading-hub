import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8800" } },
  // ECharts (~1 MB) in its own cached chunk, loaded once by whichever tab charts first (PR #5 review).
  build: { chunkSizeWarningLimit: 1100, rollupOptions: { output: { manualChunks: (id) => (/node_modules\/(echarts|zrender)\//.test(id) ? "echarts" : undefined) } } },
});
