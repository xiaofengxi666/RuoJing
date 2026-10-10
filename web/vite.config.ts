import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const CORE = process.env.RUOJING_CORE_URL ?? 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react()],
  base: '/',
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: CORE, changeOrigin: true, ws: true },
      '/files': { target: CORE, changeOrigin: true },
      '/play': { target: CORE, changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    chunkSizeWarningLimit: 1500,
  },
})
