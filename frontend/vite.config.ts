import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";

export default defineConfig({
  plugins: [react()],
  base: "/static/dist/",
  build: {
    outDir: path.resolve(__dirname, "../static/dist"),
    emptyOutDir: true,
    sourcemap: false,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8900",
      "/ws": {
        target: "ws://127.0.0.1:8900",
        ws: true,
      },
    },
  },
});
