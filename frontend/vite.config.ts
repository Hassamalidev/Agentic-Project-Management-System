import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

// The dev proxy mirrors what vercel.json does in production: the browser only
// ever talks to one origin, so the refresh cookie is first-party (SameSite=Lax)
// in development exactly as it is in production. Without this the cookie
// behaviour would differ between environments - the classic "works locally,
// breaks in Safari" failure.
const BACKEND = process.env.VITE_BACKEND_ORIGIN ?? "http://127.0.0.1:8010";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: BACKEND, changeOrigin: false },
    },
  },
  build: { outDir: "dist", sourcemap: true },
});
