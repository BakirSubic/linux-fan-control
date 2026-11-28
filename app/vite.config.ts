import path from "node:path"
import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"

// In `npm run dev` (plain browser) /api is proxied to a daemon; inside Tauri the
// Rust side talks to the daemon directly, so no proxy/CORS is involved.
const DEV_API = process.env.FANCTL_DEV_API ?? "http://127.0.0.1:8765"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
  clearScreen: false,
  server: {
    host: "127.0.0.1",
    port: 1420,
    strictPort: true,
    proxy: { "/api": { target: DEV_API, changeOrigin: true } },
  },
})
