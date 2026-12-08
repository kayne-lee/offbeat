import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The build lands inside the Python package so `offbeat web` can serve it without Node installed.
// During `npm run dev`, API calls are proxied to a running `offbeat web` (default port 8765).
export default defineConfig({
  plugins: [react()],
  base: "/static/",
  build: {
    outDir: "../src/offbeat/web/static",
    emptyOutDir: true,
    assetsInlineLimit: 0,
  },
  server: {
    port: 5173,
    proxy: { "/api": `http://127.0.0.1:${process.env.OFFBEAT_PORT ?? 8765}` },
  },
});
