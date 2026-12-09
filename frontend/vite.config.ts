import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// The build lands inside the Python package so `offbeat web` can serve it without Node installed.
// When VITE_STATIC_DEMO=1, builds a zero-backend static demo bundle into `site/demo/`.
// During `npm run dev`, API calls are proxied to a running `offbeat web` (default port 8765).
const isStaticDemo = process.env.VITE_STATIC_DEMO === "1";

// Inject Vercel Web Analytics ONLY into the public hosted /demo build — never into local `offbeat web`.
const vercelAnalyticsPlugin: Plugin = {
  name: "vercel-web-analytics",
  transformIndexHtml(html) {
    if (!isStaticDemo) return html;
    const snippet =
      `<script>window.va = window.va || function () { (window.vaq = window.vaq || []).push(arguments); };</script>\n` +
      `    <script defer src="/_vercel/insights/script.js"></script>\n  </body>`;
    return html.replace("</body>", snippet);
  },
};

export default defineConfig({
  plugins: [react(), vercelAnalyticsPlugin],
  base: isStaticDemo ? "/demo/" : "/static/",
  build: {
    outDir: isStaticDemo ? "../site/demo" : "../src/offbeat/web/static",
    emptyOutDir: !isStaticDemo,
    assetsInlineLimit: 0,
  },
  server: {
    port: 5173,
    proxy: { "/api": `http://127.0.0.1:${process.env.OFFBEAT_PORT ?? 8765}` },
  },
});
