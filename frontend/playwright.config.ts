import { defineConfig } from '@playwright/test'

const ingress = process.env.CACHERELAY_TLS_TEST === '1'
const baseURL = ingress
  ? 'https://127.0.0.1:38443'
  : 'http://127.0.0.1:' + (process.env.PLAYWRIGHT_PORT ?? '5179')
export default defineConfig({
  testDir: './e2e',
  use: {
    baseURL,
    ignoreHTTPSErrors: ingress,
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
  },
  globalSetup: ingress ? undefined : './e2e/server.ts',
})
