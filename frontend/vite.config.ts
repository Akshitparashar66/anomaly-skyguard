// defineConfig must come from vitest/config, not vite -- the vite one has no
// `test` key in its type, so `npx tsc --noEmit` rejects this file.
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import pkg from './package.json'

export default defineConfig({
  plugins: [react()],
  define: { __APP_VERSION__: JSON.stringify(pkg.version) },
  server: {
    port: 5173,
    proxy: {
      '/api':  { target: 'http://localhost:8000', changeOrigin: true,
                 rewrite: (p) => p.replace(/^\/api/, '') },
      '/live': { target: 'ws://localhost:8000', ws: true },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/setupTests.ts'],
  },
})
