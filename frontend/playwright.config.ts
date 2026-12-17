import { defineConfig, devices } from '@playwright/test'

/** Runs against an already running stack (no webServer here): the web app with the API behind
 * its `/api` proxy, seeded with Tonbo. The demo path WRITES to that stack: a reviewer override,
 * a new analysis and output version, a submit, a refused and an accepted approval, and audit
 * events. So there is no default target: set E2E_BASE_URL explicitly, to a stack whose data
 * may change (a scratch copy of the storage, or the Docker demo, e.g. http://localhost:8080;
 * a local `vite preview` is http://localhost:4173). */
const baseURL = process.env.E2E_BASE_URL
if (!baseURL) {
  throw new Error(
    'E2E_BASE_URL is not set. The smoke and capture runs write an override, a new output version ' +
      'and an approval to the stack they hit; point E2E_BASE_URL at a disposable stack, ' +
      'e.g. E2E_BASE_URL=http://localhost:4173 npm run e2e',
  )
}

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 300_000,
  expect: { timeout: 20_000 },
  reporter: [['list']],
  use: {
    baseURL,
    viewport: { width: 1440, height: 900 },
    acceptDownloads: true,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }],
})
