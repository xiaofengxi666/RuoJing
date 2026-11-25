import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const CORE = process.env.RUOJING_CORE_URL ?? 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react()],
  base: '/',
  server: {
    port: 5173,
    strictPort: true,
    headers: { 'Content-Security-Policy': "frame-ancestors 'none'; object-src 'none'; base-uri 'self'" },
    proxy: {
      '/mcp-app-sandbox.html': { target: CORE, changeOrigin: true },
      '/community/play': { target: CORE, changeOrigin: true },
      '/api': { target: CORE, changeOrigin: true, ws: true },
      '/files': { target: CORE, changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    chunkSizeWarningLimit: 1500,
  },
})
