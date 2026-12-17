import { screen, waitFor, within } from '@testing-library/react'
import { useEffect } from 'react'
import userEvent from '@testing-library/user-event'
import { apiFetch } from '@/lib/api'
import type { Fact, FactDetail, Gate } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { FieldsPage } from './FieldsPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const pdfPane = vi.fn()
const paneMounts = { n: 0 }
vi.mock('@/components/PdfPane', () => ({
  PdfPane: (props: unknown) => {
    pdfPane(props)
    useEffect(() => {
      paneMounts.n += 1
    }, [])
    return <div data-testid="pdf-pane" />
  },
}))
const mocked = vi.mocked(apiFetch)

const gates: Gate[] = [1, 2, 3, 4, 5].map((g) => ({ gate: g, result: 'pass', detail: `detail ${g}` }))
const fact = (over: Partial<Fact>): Fact => ({
  field_id: 'fin.restated_pat', label: 'Restated PAT', category: 'financials', period: 'FY2026',
  status: 'OK', value: '92.41', unit: 'INR_crore', basis: 'consolidated', gates, gates_passed: 5,
  citation: { document_id: 7, page_no: 312, doc_label: 'RHP', quote: 'Profit for the year 924.10' },
  alternatives: [], suggested_candidate_id: null, reasons: [], stale: false,
  retrieved_at: '2026-12-09T09:00:00Z', review_state: 'extracted', override_id: null, ...over,
})
const facts: Fact[] = [
  fact({}),
  fact({ field_id: 'fin.revenue', label: 'Revenue from operations', status: 'CONFLICT', value: null,
         gates: [], gates_passed: 0, citation: null }),
  fact({ field_id: 'fin.revenue_ok', label: 'Revenue', value: '575.31' }),
  fact({ field_id: 'fin.ebitda', label: 'EBITDA', value: '101.20', review_state: 'corrected', override_id: 4 }),
  fact({ field_id: 'fin.net_worth', label: 'Net worth', status: 'CONFLICT', value: null, gates: [],
         gates_passed: 0, citation: null }),
  fact({ field_id: 'offer.price_band_upper', label: 'Price band upper', category: 'offer',
         period: null, status: 'MISSING', value: null, gates: [], gates_passed: 0, citation: null }),
]
const revenue: FactDetail = {
  ...fact({ field_id: 'fin.revenue_ok', label: 'Revenue', value: '575.31' }),
  citation: { document_id: 7, page_no: 330, doc_label: 'RHP', quote: 'Revenue from operations 5,753.10' },
  page: { width_pt: 612, height_pt: 792 },
  highlight: [{ x0: 70, y0: 200, x1: 320, y1: 212 }],
  candidates: [],
}
const corrected: FactDetail = {
  ...fact({ field_id: 'fin.ebitda', label: 'EBITDA', value: '101.20', review_state: 'corrected', override_id: 4 }),
  page: { width_pt: 612, height_pt: 792 },
  highlight: [],
  candidates: [],
}
const masked: FactDetail = {
  ...fact({
    field_id: 'fin.net_worth', label: 'Net worth', status: 'CONFLICT', value: null, gates: [],
    gates_passed: 0, citation: null,
    alternatives: [
      { value: 'Masked – DCM-only', document_id: 9, doc_label: 'CME summary', page_no: 2, rank: 4, candidate_id: 31, quote: null, highlight: [] },
      { value: '410.00', document_id: 7, doc_label: 'RHP', page_no: 340, rank: 1, candidate_id: 32, quote: 'x', highlight: [] },
    ],
  }),
  page: null,
  highlight: [],
  candidates: [
    { id: 31, extractor: 'rules', value: 'Masked – DCM-only', document_id: 9, page_no: 2, quote: null, status: 'found', gates: [] },
  ],
}
const detail: FactDetail = {
  ...facts[0],
  page: { width_pt: 612, height_pt: 792, printed_page_no: '310' },
  highlight: [{ x0: 72, y0: 100, x1: 300, y1: 112 }],
  candidates: [
    { id: 11, extractor: 'rules', value: '92.41', document_id: 7, page_no: 312,
      quote: 'Profit for the year 924.10', status: 'found', gates },
  ],
}

describe('FieldsPage', () => {
  beforeEach(() => {
    mocked.mockReset()
    pdfPane.mockReset()
    paneMounts.n = 0
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/facts') return facts
      if (path === '/cases/tonbo/facts/fin.restated_pat?period=FY2026') return detail
      if (path === '/cases/tonbo/facts/fin.revenue_ok?period=FY2026') return revenue
      if (path === '/cases/tonbo/facts/fin.ebitda?period=FY2026') return corrected
      if (path === '/cases/tonbo/facts/fin.net_worth?period=FY2026') return masked
      if (path.startsWith('/cases/tonbo/comments?')) return []
      if (path === '/cases/1/documents') return []
      if (path === '/cases/tonbo/overrides') return { id: 5 }
      throw new Error(`unexpected ${path}`)
    })
  })

  it('filters the grid by status', async () => {
    renderCaseTab(<FieldsPage />)
    expect(await screen.findByText('Restated PAT')).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'CONFLICT')
    expect(screen.getByText('Revenue from operations')).toBeInTheDocument()
    expect(screen.queryByText('Restated PAT')).not.toBeInTheDocument()
    expect(screen.queryByText('Price band upper')).not.toBeInTheDocument()
  })

  it('opens a row with its gates and the cited page highlighted', async () => {
    renderCaseTab(<FieldsPage />)
    await userEvent.click(await screen.findByText('Restated PAT'))
    const panel = await screen.findByRole('region', { name: /evidence/i })
    expect(within(panel).getAllByText(/^Gate [1-5]$/)).toHaveLength(5)
    expect(within(panel).getByText('RHP p.312')).toBeInTheDocument()
    expect(await screen.findByTestId('pdf-pane')).toBeInTheDocument()
    expect(pdfPane).toHaveBeenLastCalledWith(
      expect.objectContaining({
        documentId: 7,
        pageNo: 312,
        page: expect.objectContaining({ width_pt: 612, height_pt: 792 }),
        boxes: detail.highlight,
      }),
    )
  })

  it('keeps the source pane mounted when moving to another row on the same document', async () => {
    renderCaseTab(<FieldsPage />)
    await userEvent.click(await screen.findByText('Restated PAT'))
    await screen.findByTestId('pdf-pane')
    await userEvent.click(screen.getByRole('button', { name: 'Revenue' }))
    await waitFor(() =>
      expect(pdfPane).toHaveBeenLastCalledWith(expect.objectContaining({ documentId: 7, pageNo: 330 })),
    )
    expect(paneMounts.n).toBe(1)
  })

  it('never puts a unit around a masked alternative or candidate value', async () => {
    renderCaseTab(<FieldsPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Net worth' }))
    const panel = await screen.findByRole('region', { name: /evidence/i })
    await within(panel).findByText('Alternatives')
    expect(within(panel).getAllByText('Masked – DCM-only').length).toBe(2)
    expect(panel.textContent).not.toMatch(/₹ Masked/)
    expect(within(panel).getByText('₹ 410.00 crore')).toBeInTheDocument()
  })

  it('tags a reviewer-corrected value as such, not as extracted', async () => {
    renderCaseTab(<FieldsPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'EBITDA' }))
    const panel = await screen.findByRole('region', { name: /evidence/i })
    expect(await within(panel).findByText('Reviewer-corrected')).toBeInTheDocument()
    expect(within(panel).queryByText('Extracted')).not.toBeInTheDocument()
    const value = within(panel).getByText('₹ 101.20 crore')
    expect(value.closest('[style*="color"]')?.getAttribute('style') ?? '').not.toMatch(/47, 94, 168|2F5EA8/i)
  })

  it('offers Verify, Correct and Reject to a reviewer', async () => {
    renderCaseTab(<FieldsPage />)
    await userEvent.click(await screen.findByText('Restated PAT'))
    const panel = await screen.findByRole('region', { name: /evidence/i })
    for (const name of ['Verify', 'Correct', 'Reject']) {
      expect(await within(panel).findByRole('button', { name })).toBeInTheDocument()
    }
  })

  it('shows a viewer the fact and its comments but no review actions', async () => {
    renderCaseTab(<FieldsPage />, 'viewer')
    await userEvent.click(await screen.findByText('Restated PAT'))
    const panel = await screen.findByRole('region', { name: /evidence/i })
    await within(panel).findByText('Five-gate check')
    expect(within(panel).queryByRole('button', { name: 'Verify' })).not.toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: 'Correct' })).not.toBeInTheDocument()
    expect(await within(panel).findByText(/read-only/i)).toBeInTheDocument()
  })

  it('verifies with a reason, refetches the facts and says outputs need a regenerate', async () => {
    renderCaseTab(<FieldsPage />)
    await userEvent.click(await screen.findByText('Restated PAT'))
    const panel = await screen.findByRole('region', { name: /evidence/i })
    await userEvent.click(await within(panel).findByRole('button', { name: 'Verify' }))
    await userEvent.type(await screen.findByLabelText(/reason/i), 'Ties to the audited statement')
    const before = mocked.mock.calls.filter(([p]) => p === '/cases/tonbo/facts').length
    await userEvent.click(screen.getByRole('button', { name: /verify value/i }))
    expect(await screen.findByText(/Regenerate to apply corrections to the outputs\./)).toBeInTheDocument()
    const call = mocked.mock.calls.find(([p]) => p === '/cases/tonbo/overrides')
    expect(JSON.parse(call?.[1]?.body as string)).toEqual({
      field_id: 'fin.restated_pat', period: 'FY2026', action: 'verify', reason: 'Ties to the audited statement',
    })
    await waitFor(() =>
      expect(mocked.mock.calls.filter(([p]) => p === '/cases/tonbo/facts').length).toBeGreaterThan(before),
    )
  })

  it('marks the panel as loading while the previous fact is still shown', async () => {
    let release: (v: FactDetail) => void = () => {}
    renderCaseTab(<FieldsPage />)
    await userEvent.click(await screen.findByText('Restated PAT'))
    const panel = await screen.findByRole('region', { name: /evidence/i })
    await within(panel).findByText('RHP p.312')
    const base = mocked.getMockImplementation()
    mocked.mockImplementation(async (path: string, init?: RequestInit) =>
      path === '/cases/tonbo/facts/fin.revenue_ok?period=FY2026'
        ? new Promise<FactDetail>((r) => (release = r))
        : base?.(path, init),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Revenue' }))
    await waitFor(() => expect(panel).toHaveAttribute('aria-busy', 'true'))
    release(revenue)
    await waitFor(() => expect(panel).toHaveAttribute('aria-busy', 'false'))
  })

  it('shows the value as a figure in the extracted colour with its tag', async () => {
    renderCaseTab(<FieldsPage />)
    await userEvent.click(await screen.findByText('Restated PAT'))
    const panel = await screen.findByRole('region', { name: /evidence/i })
    const values = await within(panel).findAllByText('₹ 92.41 crore')
    const fig = values.map((v) => v.closest('.figure')).find((f) => f !== null) as HTMLElement
    expect(fig).toBeTruthy()
    expect(fig.className).toMatch(/text-extracted/)
    expect(within(panel).getByText('Extracted')).toBeInTheDocument()
    const bars = within(panel).getAllByRole('img', { name: '5 of 5 gates passed, 0 failed, 0 not applicable' })
    const list = within(panel).getByText('Gate 1').closest('ol') as HTMLElement
    expect(bars[0].compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('puts a mini gate bar on each list row', async () => {
    renderCaseTab(<FieldsPage />)
    const row = (await screen.findByText('Restated PAT')).closest('tr') as HTMLElement
    expect(within(row).getByRole('img', { name: /5 of 5 gates passed/ })).toBeInTheDocument()
  })
})
