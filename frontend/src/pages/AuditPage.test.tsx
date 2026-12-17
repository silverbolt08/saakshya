import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { apiFetch } from '@/lib/api'
import type { AuditEvent, AuditVerify } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { AuditPage } from './AuditPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

const ev = (id: number, over: Partial<AuditEvent> = {}): AuditEvent => ({
  id, ts: '2026-12-10T06:30:00Z', actor: 'vikram.reviewer', action: 'override.created',
  entity_type: 'field', entity_id: 'financial.pat@FY2026', before: { value: '50.80' },
  after: { value: '50.88' }, reason: 'PAT per the audited statement', version: null,
  prev_hash: 'p', hash: 'h', ...over,
})

function mockApi(verify: AuditVerify, events: AuditEvent[] = [ev(1), ev(2, { action: 'output.submit' })]) {
  mocked.mockImplementation(async (path: string) => {
    if (path === '/cases/tonbo/audit?limit=50&offset=0') return events
    if (path === '/cases/tonbo/audit/verify') return verify
    if (path === '/cases/tonbo/outputs') return [
      { version: 3, analysis_id: 'a3', provider: 'replay', created_at: '2026-12-11T06:00:00Z',
        state: 'draft', files: ['Audit_v3.csv', 'Audit_v3.json', 'IC_Note_v3.pdf'] },
    ]
    throw new Error(`unexpected ${path}`)
  })
}

describe('AuditPage', () => {
  beforeEach(() => {
    mocked.mockReset()
  })

  it('lists events with IST time, actor, action, entity and reason, and expands before/after', async () => {
    mockApi({ ok: true, checked: 42, first_bad_event_id: null })
    renderCaseTab(<AuditPage />)
    const row = (await screen.findByText('output.submit')).closest('tr') as HTMLElement
    expect(row).toHaveTextContent('10 Dec 2026, 12:00 IST')
    expect(row).toHaveTextContent('vikram.reviewer')
    const first = screen.getByText('override.created').closest('tr') as HTMLElement
    await userEvent.click(within(first).getByRole('button', { name: /details/i }))
    expect(await screen.findByText(/"value": "50.88"/)).toBeInTheDocument()
  })

  it('verifies the chain on demand', async () => {
    mockApi({ ok: true, checked: 42, first_bad_event_id: null })
    renderCaseTab(<AuditPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Verify integrity' }))
    expect(await screen.findByText('Chain OK — 42 events checked')).toBeInTheDocument()
  })

  it('names the first broken event', async () => {
    mockApi({ ok: false, checked: 17, first_bad_event_id: 17 })
    renderCaseTab(<AuditPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Verify integrity' }))
    expect(await screen.findByText('Broken at event #17')).toBeInTheDocument()
  })

  it('offers the latest version’s audit exports', async () => {
    mockApi({ ok: true, checked: 42, first_bad_event_id: null })
    renderCaseTab(<AuditPage />)
    expect(await screen.findByRole('button', { name: /Audit_v3\.csv/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Audit_v3\.json/ })).toBeInTheDocument()
  })
})
