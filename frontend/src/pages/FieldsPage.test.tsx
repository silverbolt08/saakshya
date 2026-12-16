import { screen, within } from '@testing-library/react'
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
vi.mock('@/components/PdfPane', () => ({
  PdfPane: (props: unknown) => {
    pdfPane(props)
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
  fact({ field_id: 'offer.price_band_upper', label: 'Price band upper', category: 'offer',
         period: null, status: 'MISSING', value: null, gates: [], gates_passed: 0, citation: null }),
]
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
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/facts') return facts
      if (path === '/cases/tonbo/facts/fin.restated_pat?period=FY2026') return detail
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
})
