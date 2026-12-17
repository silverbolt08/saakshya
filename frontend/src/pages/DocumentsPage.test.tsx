import { screen } from '@testing-library/react'
import { apiFetch } from '@/lib/api'
import type { DocumentItem } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { DocumentsPage } from './DocumentsPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

const base: Omit<DocumentItem, 'id' | 'doc_type' | 'file_name' | 'confidentiality' | 'masked'> = {
  case_id: 1, version_label: null, doc_date: '2026-10-07', source_owner: 'SEBI',
  ingested_at: '2026-12-09T10:00:00Z', retrieved_at: '2026-12-09T09:00:00Z',
  parse_status: 'parsed', parse_error: null, hierarchy_rank: 1, page_count: 554,
  is_synthetic: false, duplicate_of: null, scanned_page_count: 0,
}
const docs: DocumentItem[] = [
  { ...base, id: 1, doc_type: 'rhp', file_name: 'rhp.pdf', confidentiality: 'public',
    sha256: 'abcdef0123456789aaaa', source_url: 'https://sebi.gov.in/x', masked: false },
  { ...base, id: 2, doc_type: 'cme_summary', file_name: 'cme.xlsx', confidentiality: 'confidential',
    is_synthetic: true, masked: true, page_count: 1, hierarchy_rank: 4 },
]

describe('DocumentsPage', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/1/documents') return docs
      throw new Error(`unexpected ${path}`)
    })
  })

  it('hides Upload from a viewer and masks DCM-only rows', async () => {
    renderCaseTab(<DocumentsPage />, 'viewer')
    expect(await screen.findByText('rhp.pdf')).toBeInTheDocument()
    expect(screen.getByText('abcdef012345')).toBeInTheDocument()
    expect(screen.getAllByText('Masked – DCM-only').length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: /upload/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add from a link' })).not.toBeInTheDocument()
  })

  it('shows Upload to an analyst', async () => {
    renderCaseTab(<DocumentsPage />, 'analyst')
    expect(await screen.findByText('rhp.pdf')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /upload document/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add from a link' })).toBeInTheDocument()
  })
})
