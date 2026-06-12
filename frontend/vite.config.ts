import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'node:path'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
  server: {
    // dev-only: `npm run dev` (vite on :5173) reaches the FastAPI backend on :8000.
    // changeOrigin rewrites Host -> 127.0.0.1 (passes the Host allowlist); stripping
    // Origin lets POSTs (e.g. /watch) pass the cross-origin guard. Prod is same-origin
    // (FastAPI serves the built SPA) and never uses this proxy.
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on("proxyReq", (proxyReq) => proxyReq.removeHeader("origin"));
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    globals: true,
    exclude: ["e2e/**", "node_modules/**"],
  },
})
