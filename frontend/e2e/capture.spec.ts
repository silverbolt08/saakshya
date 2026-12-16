import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { test } from '@playwright/test'
import { runDemo } from './demo'

/** Saves a numbered full-page screenshot per demo step (the backup-video fallback) to
 * CAPTURE_DIR, by default docs/demo-screens at the repo root. */
const DIR = resolve(process.env.CAPTURE_DIR ?? '../docs/demo-screens')

test('capture the demo path', async ({ page }) => {
  mkdirSync(DIR, { recursive: true })
  let n = 0
  await runDemo(page, async (name) => {
    n += 1
    await page.screenshot({ path: resolve(DIR, `${String(n).padStart(2, '0')}-${name}.png`), fullPage: true })
  })
})
