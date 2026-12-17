/** The demo path, shared by the smoke test and the screenshot capture (docs/demo-script.md).
 *
 * A maker-approver (meera.approver) corrects a REVIEW field with its own quote, regenerates and
 * submits; her own attempt to approve is refused by the server (409, maker-checker) and the UI
 * shows why; a second approver (kabir.approver) approves; the audit chain verifies; a viewer
 * sees the DCM-only numbers masked.
 *
 * It WRITES to the stack it runs against (an override, a new analysis and output version, a
 * submit, an approval, their audit events); playwright.config.ts refuses to run without an
 * explicit E2E_BASE_URL. */
import { expect } from '@playwright/test'
import type { Page } from '@playwright/test'

export type Snap = (name: string) => Promise<void>

const CASE = process.env.E2E_CASE ?? 'tonbo'
const MASKED = 'Masked – DCM-only'
const password = (username: string) => `${username.split('.')[0]}-demo-pass`

interface FactRow {
  field_id: string
  period: string | null
  status: string
  value: string | null
  unit: string
  citation: { quote: string | null } | null
}

export async function login(page: Page, username: string) {
  await page.goto('/login')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(password(username))
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible()
}

export async function logout(page: Page) {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
}

/** The workflow card of the latest version; Approve is clicked inside it only. */
const workflow = (page: Page) => page.getByRole('region', { name: 'Review workflow' })

async function tab(page: Page, label: string) {
  await page.getByRole('navigation', { name: 'Case sections' }).getByRole('link', { name: label, exact: true }).click()
}

/** A field whose value is written as-is in its own cited quote, so a correction to the same
 * value with that quote passes the server's checks. REVIEW first, then OK. */
async function correctableFact(page: Page): Promise<FactRow> {
  const token = await page.evaluate(() => sessionStorage.getItem('saakshya.token'))
  const res = await page.request.get(`/api/cases/${CASE}/facts`, { headers: { Authorization: `Bearer ${token}` } })
  expect(res.ok()).toBeTruthy()
  const facts = (await res.json()) as FactRow[]
  const usable = (f: FactRow) =>
    f.value !== null && f.unit !== 'text' && f.unit !== 'date' && !!f.citation?.quote?.includes(f.value)
  const pick = facts.find((f) => f.status === 'REVIEW' && usable(f)) ?? facts.find((f) => f.status === 'OK' && usable(f))
  if (!pick) throw new Error('no field has its value written as-is in its own quote')
  return pick
}

function fieldUrl(f: { field_id: string; period: string | null }) {
  const q = new URLSearchParams({ field: f.field_id })
  if (f.period) q.set('period', f.period)
  return `/cases/${CASE}/fields?${q.toString()}`
}

export async function runDemo(page: Page, snap: Snap) {
  // 1. Sign in as the maker-approver and open the case.
  await page.goto('/login')
  await snap('login')
  await login(page, 'meera.approver')
  await expect(page.locator('a[href^="/cases/"]').first()).toBeVisible()
  await snap('cases')
  await page.goto(`/cases/${CASE}/dashboard`)
  await expect(page.getByRole('region', { name: 'Verdict' })).toBeVisible()
  await expect(page.getByRole('region', { name: /Evaluation scorecard/ }).getByRole('table')).toBeVisible()
  await snap('dashboard')

  // 2. Fields: PAT FY2026 opens on its source page with the cited words highlighted.
  await page.goto(fieldUrl({ field_id: 'financial.pat', period: 'FY2026' }))
  await expect(page.getByTestId('evidence-mark').first()).toBeVisible({ timeout: 60_000 })
  await snap('fields-pat-highlight')

  // 3. Conflicts (none in the seeded data), then correct a REVIEW field with its own quote.
  await tab(page, 'Conflicts')
  await expect(page.getByRole('heading', { level: 2, name: 'Conflicts' })).toBeVisible()
  await snap('conflicts')
  const fact = await correctableFact(page)
  await page.goto(fieldUrl(fact))
  await page.getByRole('group', { name: 'Review actions' }).getByRole('button', { name: 'Correct' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(/^Value/).fill(fact.value as string)
  await dialog.getByLabel('Reason (required)').fill('Checked against the cited page; value confirmed with its own quote.')
  await snap('correction-dialog')
  await dialog.getByRole('button', { name: 'Save correction' }).click()
  await expect(page.getByText(/Regenerate to apply corrections/)).toBeVisible()
  await snap('correction-saved')

  // 4. Outputs: regenerate → v(N+1) → submit.
  await tab(page, 'Outputs')
  const rows = page.getByRole('row', { name: /^v\d+/ })
  await expect(rows.first()).toBeVisible()
  const before = await rows.count()
  await page.getByRole('button', { name: 'Regenerate' }).click()
  await expect(page.getByRole('status').filter({ hasText: /rendered from analysis/ })).toBeVisible({ timeout: 180_000 })
  await expect(rows).toHaveCount(before + 1)
  const version = before + 1
  const row = page.getByRole('row', { name: `v${version}`, exact: true })
  await expect(row).toContainText('Draft')
  const download = page.waitForEvent('download')
  await row.getByRole('button', { name: `IC_Note_v${version}.pdf` }).click()
  expect((await download).suggestedFilename()).toBe(`IC_Note_v${version}.pdf`)
  await snap('outputs-regenerated')
  await expect(workflow(page)).toHaveCount(1)
  await workflow(page).getByRole('button', { name: 'Submit' }).click()
  await expect(row).toContainText('In review')

  // 5. The maker cannot approve her own version: the server refuses and the UI says why.
  await workflow(page).getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByRole('alert')).toContainText(`meera.approver cannot approve v${version}`)
  await page.getByRole('alert').scrollIntoViewIfNeeded()
  await snap('approve-refused-maker-checker')

  // The note of the new version: a figure's page chip opens its source with the highlight.
  await tab(page, 'IC Note')
  await expect(page.getByRole('heading', { level: 3, name: 'Executive Summary' })).toBeVisible()
  const line = page.getByRole('listitem').filter({ hasText: 'Profit after tax (FY2026)' })
  await line.getByRole('button', { name: /^RHP p\.\d+$/ }).click()
  const pane = page.getByRole('dialog', { name: 'Source' })
  await expect(pane.getByTestId('evidence-mark').first()).toBeVisible({ timeout: 60_000 })
  await line.scrollIntoViewIfNeeded()
  await snap('note-click-to-source')

  // Compare the new version with the one before: the correction shows as the cause.
  await tab(page, 'Outputs')
  await page.getByRole('button', { name: 'Compare' }).click()
  await expect(page.getByTestId('diff')).toBeVisible()
  await page.getByTestId('diff').scrollIntoViewIfNeeded()
  await snap('outputs-diff')
  await logout(page)

  // 6. A second approver, who made no part of it, approves.
  await login(page, 'kabir.approver')
  await page.goto(`/cases/${CASE}/outputs`)
  await workflow(page).getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByRole('row', { name: `v${version}`, exact: true })).toContainText('Approved')
  await snap('approved-by-checker')

  // 7. Audit: the hash chain verifies.
  await tab(page, 'Audit')
  await page.getByRole('button', { name: 'Verify integrity' }).click()
  await expect(page.getByText(/^Chain OK — \d+ events checked$/)).toBeVisible()
  await snap('audit-chain-ok')
  await logout(page)

  // 8. A viewer sees the DCM-only numbers masked.
  await login(page, 'nina.viewer')
  await page.goto(`/cases/${CASE}/policy`)
  await expect(page.getByText(MASKED).first()).toBeVisible()
  await snap('viewer-policy-masked')
}
