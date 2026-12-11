import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Dev server forwards /api to the backend, so the browser talks to one origin
// (no CORS in development). 127.0.0.1, not localhost: see README (Windows IPv6).
const apiProxyTarget = process.env.API_PROXY_TARGET ?? "http://127.0.0.1:8001";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: apiProxyTarget, changeOrigin: true },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    restoreMocks: true,
    unstubGlobals: true,
  },
});
