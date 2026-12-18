import react from '@vitejs/plugin-react'
import { sumoToolkitPlugin } from './build/sumoToolkit.js'
import { defineConfig } from 'vite'
import { fileURLToPath, URL } from 'node:url'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), sumoToolkitPlugin()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    proxy: {
      '/api': {
        target: process.env.SSAS_API_URL || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});
