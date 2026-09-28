import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      // Só faz precache do shell estático do build. Dado de máquina (/api, /ws)
      // nunca é servido do cache — teria que ser sempre ao vivo.
      manifest: {
        name: "PCP",
        short_name: "PCP",
        start_url: "/app",
        scope: "/",
        display: "standalone",
        background_color: "#14213D",
        theme_color: "#14213D",
        icons: [
          { src: "/icons/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" },
          { src: "/icons/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "maskable" },
        ],
      },
      workbox: {
        // O bundle principal inclui three.js (gêmeo digital) e passa do limite
        // padrão de 2 MiB do workbox — é um único SPA, não tem como excluir.
        maximumFileSizeToCacheInBytes: 5 * 1024 * 1024,
      },
    }),
  ],
  server: {
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        ws: true, // os WS da API vivem sob /api/*/ws (overview, machines, twin)
      },
      "/ws": {
        target: "ws://localhost:8000",
        ws: true,
        changeOrigin: true,
      },
    },
  },
});