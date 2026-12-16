import { test } from '@playwright/test'
import { runDemo } from './demo'

test('demo path: correct, regenerate, submit, maker-checker refusal, approve, verify, masked viewer', async ({ page }) => {
  await runDemo(page, async () => {})
})
