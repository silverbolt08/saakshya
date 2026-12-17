import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { apiFetch } from '@/lib/api'
import type { MetricResult } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { MetricsPage } from './MetricsPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

const metric = (over: Partial<MetricResult>): MetricResult => ({
  metric_id: 'pat_margin', label: 'PAT margin', period: 'FY2026', status: 'OK',
  result: '16.0627433498', display: '16.06', unit: 'percent',
  formula: 'field:financial.pat / field:financial.revenue_from_operations * 100',
  excel_hint: '=PAT/Revenue*100',
  inputs: [
    { ref: 'field:financial.pat@FY2026', value: '92.41', status: 'OK', source: 'RHP p.312' },
    { ref: 'field:financial.revenue_from_operations@FY2026', value: '575.31', status: 'OK', source: 'RHP p.330' },
  ],
  refusal_code: null, reason: null, cross_check: null, ...over,
})
const metrics: MetricResult[] = [
  metric({}),
  metric({ metric_id: 'debt_to_equity', label: 'Debt to equity', status: 'REFUSED', result: null,
           display: 'N/M (NEGATIVE_DENOMINATOR)', unit: 'ratio', refusal_code: 'NEGATIVE_DENOMINATOR',
           reason: 'net worth is negative', inputs: [] }),
  metric({ metric_id: 'industry_exposure_after_bid', label: 'Industry exposure after bid', period: null,
           status: 'MASKED', result: null, display: 'Masked – DCM-only', unit: 'percent', inputs: [] }),
]

describe('MetricsPage', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/metrics') return metrics
      if (path.startsWith('/cases/tonbo/comments?')) return []
      throw new Error(`unexpected ${path}`)
    })
  })

  it('shows a refused metric as N/M with its code and reason, and a masked one as masked', async () => {
    renderCaseTab(<MetricsPage />)
    const row = (await screen.findByText('Debt to equity')).closest('tr') as HTMLElement
    expect(within(row).getByText('N/M (NEGATIVE_DENOMINATOR)')).toBeInTheDocument()
    expect(within(row).getByText('net worth is negative')).toBeInTheDocument()
    const masked = screen.getByText('Industry exposure after bid').closest('tr') as HTMLElement
    expect(within(masked).getByText('Masked – DCM-only')).toBeInTheDocument()
    expect(within(masked).getByTitle('Visible to the DCM desk only')).toBeInTheDocument()
  })

  it('expands a row into its lineage: formula, excel hint, exact result and input sources', async () => {
    renderCaseTab(<MetricsPage />)
    await userEvent.click(await screen.findByRole('button', { name: /PAT margin/ }))
    const tree = await screen.findByRole('region', { name: /lineage of PAT margin/i })
    expect(within(tree).getByText('=PAT/Revenue*100')).toBeInTheDocument()
    expect(within(tree).getByText('16.0627433498')).toBeInTheDocument()
    expect(within(tree).getByText(/field:financial\.pat \/ field:financial\.revenue_from_operations/)).toBeInTheDocument()
    expect(within(tree).getByText('RHP p.312')).toBeInTheDocument()
    expect(within(tree).getByText('RHP p.330')).toBeInTheDocument()
    const link = within(tree).getByRole('link', { name: /financial\.pat@FY2026/ })
    expect(link).toHaveAttribute('href', '/cases/tonbo/fields?field=financial.pat&period=FY2026')
  })
})
