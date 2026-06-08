/// <reference types="vitest" />
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// FastAPI serves the built SPA from `frontend/dist/` mounted at `/app/`.
// During `npm run dev`, Vite proxies API calls to the FastAPI process at :7777.
export default defineConfig({
  plugins: [vue()],
  base: '/app/',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: true,
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:7777',
      '/static': 'http://127.0.0.1:7777',
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    include: ['src/**/*.test.js', 'src/**/*.test.ts'],
  },
})
