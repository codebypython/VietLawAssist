import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode, command }) => {
  const mock = command === "serve" && mode === "mock";
  const apiTarget = mock
    ? "http://127.0.0.1:18012"
    : process.env.VITE_API_TARGET || "http://127.0.0.1:8012";
  return {
    define: { __MOCK__: JSON.stringify(mock) },
    plugins: [react()],
    worker: { format: "es" },
    build: {
      // The authenticated gateway serves JS and fonts. Keep the reader in its own lazy chunk.
      assetsInlineLimit: (name) => name.endsWith("/VietLaw-on-tap.pdf") ? true : undefined,
    },
    resolve: {
      alias: {
        "@": path.resolve(__dirname, "./src"),
      },
    },
    server: {
      port: 15173,
      strictPort: true,
      host: "127.0.0.1",
      proxy: {
        "/api": {
          target: apiTarget,
          changeOrigin: true,
        },
        "/health": {
          target: apiTarget,
          changeOrigin: true,
        },
      },
    },
  };
});
