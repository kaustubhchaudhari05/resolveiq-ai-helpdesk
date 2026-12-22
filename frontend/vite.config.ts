import { resolve } from "node:path";

import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

const DEFAULT_API_PROXY_TARGET = "http://127.0.0.1:8001";

export default defineConfig(({ mode }) => {
  // Reads frontend/.env* and the shell environment (shell wins). The "" prefix
  // loads all keys here, in Node only; nothing from it reaches the browser bundle.
  const env = loadEnv(mode, process.cwd(), "");
  // The dev server forwards /api to the backend, so the browser talks to one
  // origin (no CORS in development). 127.0.0.1, not localhost: see README.
  // `||` so an empty `API_PROXY_TARGET=` line also falls back to the default.
  const apiProxyTarget = env.API_PROXY_TARGET || DEFAULT_API_PROXY_TARGET;

  return {
    plugins: [react()],
    build: {
      rolldownOptions: {
        // silent-callback.html receives Keycloak's answer to a silent sign-in (iframe).
        input: {
          main: resolve(import.meta.dirname, "index.html"),
          silentCallback: resolve(import.meta.dirname, "silent-callback.html"),
        },
      },
    },
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        // ws: also forwards the realtime WebSocket (GET /api/v1/ws).
        "/api": { target: apiProxyTarget, changeOrigin: true, ws: true },
      },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      restoreMocks: true,
      unstubGlobals: true,
    },
  };
});
