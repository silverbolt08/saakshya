import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { PdfPaneProps } from '@/components/PdfPane'
import { apiFetch } from '@/lib/api'
import type { FactDetail, NoteJson, NoteLine, OutputVersion } from '@/lib/types'
import { makeFact } from '@/test/fixtures'
import { renderCaseTab } from '@/test/render'
import { NotePage } from './NotePage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
vi.mock('@/components/PdfPane', () => ({
  PdfPane: (p: PdfPaneProps) => (
    <div data-testid="pdf-pane" data-doc={p.documentId} data-page={p.pageNo} data-boxes={p.boxes.length} />
  ),
}))
const mocked = vi.mocked(apiFetch)

const SECTIONS = [
  'Executive Summary', 'Company & Industry Profile', 'Issue Details', 'Financial Analysis',
  'Strengths', 'Risks', 'Valuation', 'Anchor Assessment', 'Compliance Status', 'Recommendation',
]
const line = (over: Partial<NoteLine>): NoteLine => ({
  tag: 'EXTRACTED', label: null, text: '', citations: [], refs: [], fact_ref: null,
  exception: false, grey: false, ...over,
})
const note: NoteJson = {
  case_name: 'Tonbo Imaging India Limited', as_of: '2026-10-14T12:30:00Z',
  as_of_display: '14 Oct 2026 18:00 IST', stage: 'post_anchor', analysis_id: 'a3', version: 3,
  synthetic: true, banner: 'SYNTHETIC – FOR PROTOTYPE – contains fictional bank data',
  header: 'Tonbo Imaging India Limited – as of 14 Oct 2026 18:00 IST – Draft v3',
  conclusion_line: 'Policy screen: BLOCKED (provisional – rules not signed off)',
  sections: SECTIONS.map((name) => ({
    name, narrative_status: name === 'Recommendation' ? null : 'ok', sources: [],
    lines:
      name === 'Financial Analysis'
        ? [
            line({ label: 'Profit after tax (FY2026)', text: '₹50.88 Cr', citations: ['RHP p.334'],
                   refs: [[1, 334]], fact_ref: 'field:financial.pat@FY2026' }),
            line({ tag: 'CALCULATED', label: 'PAT margin (FY2026)', text: '14.03%',
                   citations: ['Saakshya calculation (Profit after tax / Revenue * 100)'], refs: [null] }),
            // refs are parallel to citations: the ref at index 1 belongs to the second citation,
            // whatever its label says.
            line({ tag: 'AI_NARRATIVE', text: 'Margins narrowed. [cites under-review: financial.total_borrowings@FY2026]', citations: ['analysis input', 'Anchor filing p.2'],
                   refs: [null, [5, 2]] }),
            line({ label: 'Total borrowings (FY2026)', text: '₹116.06 Cr (under review)',
                   citations: ['RHP p.396'], refs: [[1, 396]], exception: true,
                   fact_ref: 'field:financial.total_borrowings@FY2026' }),
          ]
        : name === 'Executive Summary'
          ? [line({ tag: 'AI_NARRATIVE', text: 'Revenue fell in FY2026.', citations: ['RHP p.94', 'RHP p.95'],
                    refs: [[1, 94], [1, 95]] })]
          : name === 'Recommendation'
            ? [line({ tag: 'IC', text: 'IC decision: to be recorded by the Investment Committee' })]
            : [],
  })),
}
const outputs: OutputVersion[] = [
  { version: 2, analysis_id: 'a2', provider: 'replay', created_at: '2026-12-10T06:00:00Z', state: 'approved', files: [] },
  { version: 3, analysis_id: 'a3', provider: 'replay', created_at: '2026-12-11T06:00:00Z', state: 'draft', files: [] },
]
const pat: FactDetail = {
  ...makeFact({ field_id: 'financial.pat', label: 'Profit after tax', value: '50.88',
                citation: { document_id: 1, page_no: 334, doc_label: 'RHP', quote: 'Profit for the year 508.80' } }),
  page: { width_pt: 595, height_pt: 842 },
  highlight: [{ x0: 70, y0: 400, x1: 300, y1: 412 }],
  candidates: [],
}

describe('NotePage', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/outputs') return outputs
      if (path === '/cases/tonbo/outputs/3/note') return note
      if (path === '/cases/tonbo/facts/financial.pat?period=FY2026') return pat
      throw new Error(`unexpected ${path}`)
    })
  })

  it('shows the latest version’s 10 sections in order', async () => {
    renderCaseTab(<NotePage />)
    await screen.findByText('Executive Summary')
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual(SECTIONS)
    expect(screen.getByText(/Draft v3/)).toBeInTheDocument()
  })

  it('prefixes each line with its provenance tag and marks exceptions and IC lines', async () => {
    renderCaseTab(<NotePage />)
    const row = (await screen.findByText('Profit after tax (FY2026)')).closest('li') as HTMLElement
    expect(within(row).getByText('[EXTRACTED]')).toBeInTheDocument()
    expect(screen.getByText('[CALCULATED]')).toBeInTheDocument()
    expect(screen.getAllByText('[AI_NARRATIVE]').length).toBeGreaterThan(0)
    const exc = screen.getByText('Total borrowings (FY2026)').closest('li') as HTMLElement
    expect(exc).toHaveAttribute('data-exception', 'true')
    expect(screen.getByText('For the committee to decide')).toBeInTheDocument()
  })

  it('opens the source pane at the clicked citation with the fact’s highlight', async () => {
    renderCaseTab(<NotePage />)
    const row = (await screen.findByText('Profit after tax (FY2026)')).closest('li') as HTMLElement
    await userEvent.click(within(row).getByRole('button', { name: 'RHP p.334' }))
    await waitFor(() => expect(screen.getByTestId('pdf-pane')).toHaveAttribute('data-boxes', '1'))
    const pane = screen.getByTestId('pdf-pane')
    expect(pane).toHaveAttribute('data-doc', '1')
    expect(pane).toHaveAttribute('data-page', '334')
  })

  it('opens a narrative citation without highlight boxes', async () => {
    renderCaseTab(<NotePage />)
    await userEvent.click(await screen.findByRole('button', { name: 'RHP p.95' }))
    const pane = await screen.findByTestId('pdf-pane')
    expect(pane).toHaveAttribute('data-page', '95')
    expect(pane).toHaveAttribute('data-boxes', '0')
  })

  it('pairs citations with refs by index and leaves unpaired citations plain', async () => {
    renderCaseTab(<NotePage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Anchor filing p.2' }))
    const pane = await screen.findByTestId('pdf-pane')
    expect(pane).toHaveAttribute('data-doc', '5')
    expect(pane).toHaveAttribute('data-page', '2')
    expect(screen.queryByRole('button', { name: 'analysis input' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Saakshya calculation/ })).not.toBeInTheDocument()
  })

  it('makes no chip clickable when refs are not parallel to citations', async () => {
    const legacy: NoteJson = {
      ...note,
      sections: note.sections.map((s) =>
        s.name === 'Executive Summary'
          ? { ...s, lines: [line({ tag: 'AI_NARRATIVE', text: 'Old note.', citations: ['calc', 'RHP p.9'], refs: [[1, 9]] })] }
          : s,
      ),
    }
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/outputs') return outputs
      if (path === '/cases/tonbo/outputs/3/note') return legacy
      throw new Error(`unexpected ${path}`)
    })
    renderCaseTab(<NotePage />)
    expect(await screen.findByText('RHP p.9')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'RHP p.9' })).not.toBeInTheDocument()
  })

  it('never recommends', async () => {
    renderCaseTab(<NotePage />)
    await screen.findByText('Executive Summary')
    expect(document.body.textContent).not.toMatch(/\binvest in\b|recommend subscribing/i)
  })

  it('sets the note as one article named after its version', async () => {
    renderCaseTab(<NotePage />)
    const paper = await screen.findByRole('article', { name: 'IC note v3' })
    expect(within(paper).getAllByRole('heading', { level: 3 })).toHaveLength(10)
  })

  it('underlines figures in their provenance colour and rules narrative lines in violet', async () => {
    renderCaseTab(<NotePage />)
    const pat = await screen.findByText('₹50.88 Cr')
    expect(pat.className).toMatch(/prov-extracted/)
    expect(screen.getByText('14.03%').className).toMatch(/prov-calculated/)
    const narrative = screen.getByText('Revenue fell in FY2026.').closest('li') as HTMLElement
    expect(narrative.className).toMatch(/border-l-narrative/)
  })

  it('shows an under-review citation as an amber chip', async () => {
    renderCaseTab(<NotePage />)
    const chip = await screen.findByText('Under review: financial.total_borrowings@FY2026')
    expect(chip.className).toMatch(/bg-exception-fill/)
    expect(screen.queryByText(/\[cites under-review/)).not.toBeInTheDocument()
  })

  it('opens the source in a side drawer named Source', async () => {
    renderCaseTab(<NotePage />)
    const row = (await screen.findByText('Profit after tax (FY2026)')).closest('li') as HTMLElement
    await userEvent.click(within(row).getByRole('button', { name: 'RHP p.334' }))
    const drawer = await screen.findByRole('dialog', { name: 'Source' })
    expect(within(drawer).getByTestId('pdf-pane')).toHaveAttribute('data-page', '334')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: 'Source' })).not.toBeInTheDocument()
  })

  it('leaves the recommendation blank for the committee', async () => {
    renderCaseTab(<NotePage />)
    const heading = await screen.findByRole('heading', { name: 'Recommendation' })
    const section = heading.closest('section') as HTMLElement
    expect(within(section).getByText('For the committee to decide')).toBeInTheDocument()
    expect(within(section).getByLabelText('Left blank for the committee')).toBeEmptyDOMElement()
  })
})
