import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ApiError, apiFetch } from '@/lib/api'
import type { CaseSummary, ExceptionItem, PolicyReport, Scorecard } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { DashboardPage } from './DashboardPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

const summary: CaseSummary = {
  id: 1, slug: 'tonbo', issuer_name: 'Tonbo Imaging India Limited', issue_profile: 'mainboard',
  lifecycle_stage: 'post_anchor', as_of: '2026-10-14T12:30:00Z', created_at: '2026-12-10T06:00:00Z',
  documents: { parsed: 5 }, facts: { MISSING: 68, OK: 101, REVIEW: 12 }, metrics: { OK: 36 },
  exceptions: { by_category: { missing_field: { high: 26 } }, open_hard_blocks: 26 },
  pipeline: {
    extraction_run_finished: { id: 266, ts: '2026-12-14T16:15:00Z' },
    analysis_finished: { id: 274, ts: '2026-12-16T13:48:00Z' },
    output_rendered: null,
  },
}

const rule = (id: string, pct: string | null, status: 'PASS' | 'MANUAL_REVIEW' = 'PASS') => ({
  rule_id: id, title: `Rule ${id}`, status, measure_display: null, threshold: null, comparator: '<=',
  reasons: [], inputs: [], near_limit: id === 'IP/EQ/4.3.1', kind: 'limit' as const, utilisation_pct: pct,
})

const policy: PolicyReport = {
  results: [rule('IP/EQ/4.2.1', null, 'MANUAL_REVIEW'), rule('IP/EQ/4.4.1', '40.00'), rule('IP/EQ/4.3.1', '96.00')],
  conclusion: 'BLOCKED', provisional: true,
  reasons: ['26 hard-block exceptions are open'], interim_loss: null,
}

const item = (id: string, label: string, value: string, target: string) => ({
  id, rubric: 'r', label, value, target, status: 'pass' as const, detail: '',
})
const card: Scorecard = {
  generated_at: '2026-12-17T10:00:00Z', gold_verified: { tonbo: false },
  cases: { tonbo: { items: [
    item('extraction', 'Extraction accuracy', '117/148 (79.1%)', '≥ 75%'),
    item('gate_calibration', 'Gate calibration (usable values correct)', '100.0% (99/99)', '≥ 99%'),
    item('recalc', 'Working recalculation mismatches', '133 formulas, 0 mismatches; masked 133, 0', '0'),
    item('traceability', 'Quotes traced to the page', '100.0% (117/117)', '100%'),
    item('audit_chain', 'Audit chain verifies', 'ok', 'ok'),
  ] } },
}

const exc = (id: number, category: string): ExceptionItem => ({
  id, category, severity: 'high', hard_block: true, entity_type: 'fact', entity_id: `f.${id}`,
  period: null, message: `message ${id}`, dismissal: null,
} as ExceptionItem)

describe('DashboardPage verdict', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/summary') return summary
      if (path === '/cases/tonbo/policy') return policy
      if (path === '/cases/tonbo/exceptions') return [exc(1, 'missing_field'), exc(2, 'missing_field')]
      if (path === '/eval/scorecard') return card
      throw new Error(`unexpected ${path}`)
    })
  })

  it('leads with the policy verdict and the IP/EQ/4.3.1 gauge', async () => {
    renderCaseTab(<DashboardPage />)
    const band = await screen.findByRole('region', { name: 'Verdict' })
    expect(within(band).getByText('BLOCKED')).toBeInTheDocument()
    expect(band).toHaveTextContent('provisional')
    expect(band).toHaveTextContent('26 hard-block exceptions are open')
    expect(await within(band).findByText('96.00%')).toBeInTheDocument()
  })

  it('shows four proof tiles with the scorecard strings as given', async () => {
    renderCaseTab(<DashboardPage />)
    const proof = await screen.findByRole('region', { name: 'Proof' })
    expect(within(proof).getByText('100.0% (99/99)')).toBeInTheDocument()
    expect(within(proof).getByText('133 formulas, 0 mismatches; masked 133, 0')).toBeInTheDocument()
    expect(within(proof).getByText('100.0% (117/117)')).toBeInTheDocument()
    expect(within(proof).getByText('117/148 (79.1%)')).toBeInTheDocument()
    expect(within(proof).queryByText('ok')).not.toBeInTheDocument()
  })

  it('collapses exception groups until opened', async () => {
    renderCaseTab(<DashboardPage />)
    const heading = await screen.findByRole('heading', { name: 'Missing field (2)' })
    const summaryEl = heading.closest('summary') as HTMLElement
    const details = summaryEl.closest('details') as HTMLDetailsElement
    expect(details.open).toBe(false)
    await userEvent.click(summaryEl)
    expect(details.open).toBe(true)
  })

  it('masks the gauge for a viewer', async () => {
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/summary') return summary
      if (path === '/cases/tonbo/policy')
        return { ...policy, results: [rule('IP/EQ/4.3.1', 'Masked – DCM-only')] }
      if (path === '/cases/tonbo/exceptions') return []
      if (path === '/eval/scorecard') return card
      throw new Error(`unexpected ${path}`)
    })
    renderCaseTab(<DashboardPage />, 'viewer')
    const band = await screen.findByRole('region', { name: 'Verdict' })
    expect(await within(band).findByText('Masked – DCM-only')).toBeInTheDocument()
  })
})

describe('DashboardPage', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/summary') return summary
      if (path === '/cases/tonbo/exceptions') return []
      if (path === '/cases/tonbo/policy') throw new ApiError(404, 'no analysis yet')
      if (path === '/eval/scorecard') throw new ApiError(404, 'no scorecard yet; run saakshya eval all')
      throw new Error(`unexpected ${path}`)
    })
  })

  it('shows the pipeline steps in IST, counts by status and the open hard blocks', async () => {
    renderCaseTab(<DashboardPage />)
    const pipeline = await screen.findByRole('region', { name: 'Pipeline' })
    expect(pipeline).toHaveTextContent('14 Dec 2026, 21:45 IST')
    expect(pipeline).toHaveTextContent('Not run yet')
    expect(screen.getByText('26 open hard blocks in the latest analysis.')).toBeInTheDocument()
    const facts = screen.getByRole('heading', { name: 'Facts by status' }).parentElement as HTMLElement
    expect(within(facts).getByText('101')).toBeInTheDocument()
  })

  it('says when no scorecard has been written yet', async () => {
    renderCaseTab(<DashboardPage />)
    expect(await screen.findByText('No scorecard yet. Run saakshya eval all.')).toBeInTheDocument()
    expect(screen.getByText('No exceptions in the latest analysis.')).toBeInTheDocument()
  })
})
