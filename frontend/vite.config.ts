import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

export default defineConfig(({ mode }) => {
  const port = loadEnv(mode, process.cwd(), 'GATEWAY_PORT').GATEWAY_PORT ?? '8000'
  if (!/^[1-9]\d{0,4}$/.test(port) || Number(port) > 65535) {
    throw new Error('GATEWAY_PORT must be a port between 1 and 65535')
  }

  const local = {
    host: '127.0.0.1',
    cors: false,
    proxy: {
      '^/(health/(live|ready)|v1/(usage[?]limit=100|models))$': {
        target: 'http://127.0.0.1:' + port,
        changeOrigin: true,
        proxyTimeout: 5500,
      },
      '^/v1/chat/completions$': {
        target: 'http://127.0.0.1:' + port,
        changeOrigin: true,
        proxyTimeout: 65_000,
      },
    },
  }
  return {
    plugins: [react(), tailwindcss()],
    server: local,
    preview: local,
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.test.{ts,tsx}'],
      restoreMocks: true,
      unstubGlobals: true,
    },
  }
})
