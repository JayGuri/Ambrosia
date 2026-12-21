import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import fs from 'node:fs'

// Cesium static assets (workers, widgets) are served from /cesium; the library itself is a lazy chunk.
const src = 'node_modules/cesium/Build/Cesium'
if (!fs.existsSync('public/cesium/Workers')) {
  for (const d of ['Workers', 'ThirdParty', 'Assets', 'Widgets']) fs.cpSync(`${src}/${d}`, `public/cesium/${d}`, { recursive: true })
}

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': { target: 'http://localhost:8000', changeOrigin: false } },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          'react-vendor': ['react', 'react-dom', 'react-router-dom'],
          motion: ['framer-motion'],
          charts: ['recharts'],
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.js'],
    include: ['src/**/*.test.{js,jsx}'],
  },
})
