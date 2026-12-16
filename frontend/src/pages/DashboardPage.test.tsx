import { screen, within } from '@testing-library/react'
import { ApiError, apiFetch } from '@/lib/api'
import type { CaseSummary } from '@/lib/types'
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

describe('DashboardPage', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/summary') return summary
      if (path === '/cases/tonbo/exceptions') return []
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
