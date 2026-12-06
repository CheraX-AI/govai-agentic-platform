/// <reference types="vitest/config" />
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv, type ProxyOptions } from 'vite'

// Existing local certificates are server-only and never included in the bundle.
const certFile = fileURLToPath(new URL('../../infrastructure/keycloak/tls/api-cert.pem', import.meta.url))
const keyFile = fileURLToPath(new URL('../../infrastructure/keycloak/tls/api-key.pem', import.meta.url))
const hasCert = existsSync(certFile)
const hasKey = existsSync(keyFile)
if (hasCert !== hasKey) throw new Error('Local HTTPS requires both certificate and key files.')

// Optional dev proxy to a deployed auth-service; keeps the session cookie on localhost.
function apiProxy(mode: string): Record<string, ProxyOptions> | undefined {
  const env = loadEnv(mode, process.cwd(), 'GOVAI_DEV_')
  const target = env.GOVAI_DEV_API_TARGET
  if (!target) return undefined
  const origin = env.GOVAI_DEV_API_ORIGIN
  if (!origin) throw new Error('GOVAI_DEV_API_ORIGIN must match the deployed WEB_ORIGIN.')
  return {
    '/api/v1/web': {
      target,
      changeOrigin: true,
      // auth-service accepts writes only from its configured web origin.
      configure: (proxy) => proxy.on('proxyReq', (request) => { if (request.getHeader('origin')) request.setHeader('origin', origin) }),
    },
  }
}

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  server: {
    host: 'localhost',
    port: 5173,
    strictPort: true,
    // The two clients reuse only framework-independent chat contract helpers.
    // Tests also read the backend's golden block fixtures; the dev server never does.
    fs: { allow: [fileURLToPath(new URL('..', import.meta.url)), ...(process.env.VITEST ? [fileURLToPath(new URL('../../backend/pkg/chatcontract/testdata', import.meta.url))] : [])] },
    https: hasCert ? { cert: readFileSync(certFile), key: readFileSync(keyFile) } : undefined,
    // Docker on Windows does not pass file-change events into containers, so the
    // dev container polls for changes (VITE_WATCH_POLLING=true in docker-compose.yml)
    watch: process.env.VITE_WATCH_POLLING === 'true' ? { usePolling: true, interval: 300 } : undefined,
    proxy: apiProxy(mode),
  },
  // Shared chat tests sit outside this app, so vitest resolves from here.
  resolve: { dedupe: ['vitest'] },
  test: {
    environment: 'jsdom',
    dir: '..',
    include: ['web/src/**/*.test.{ts,tsx}', 'shared/**/*.test.ts'],
    setupFiles: ['./src/testing/setup.ts'],
  },
}))
