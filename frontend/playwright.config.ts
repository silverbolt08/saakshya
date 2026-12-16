import { defineConfig, devices } from '@playwright/test'

/** Runs against an already running stack (no webServer here): the API behind the web app's
 * `/api` proxy, seeded with Tonbo. Default is the Docker demo on :8080; for a local
 * `vite preview` set E2E_BASE_URL=http://localhost:4173. */
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 300_000,
  expect: { timeout: 20_000 },
  reporter: [['list']],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:8080',
    viewport: { width: 1440, height: 900 },
    acceptDownloads: true,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }],
})
