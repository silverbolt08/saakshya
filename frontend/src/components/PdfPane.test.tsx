import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { useEffect } from 'react'
import type { ReactNode } from 'react'
import { setToken } from '@/lib/api'
import { PdfPane } from './PdfPane'

const mounts = { document: 0 }
const files: unknown[] = []
vi.mock('react-pdf', () => ({
  pdfjs: { GlobalWorkerOptions: {} },
  Document: ({ file, children }: { file: unknown; children: ReactNode }) => {
    files.push(file)
    useEffect(() => {
      mounts.document += 1
    }, [])
    return <div data-testid="pdf-document">{children}</div>
  },
  Page: ({ pageNumber }: { pageNumber: number }) => <div data-testid="pdf-page">{pageNumber}</div>,
}))

const client = new QueryClient()
function wrap(ui: ReactNode) {
  return <QueryClientProvider client={client}>{ui}</QueryClientProvider>
}

describe('PdfPane', () => {
  beforeEach(() => {
    mounts.document = 0
    files.length = 0
    setToken('tok-1')
  })

  it('range-loads the file through the API with the token', () => {
    render(wrap(<PdfPane documentId={7} pageNo={312} page={{ width_pt: 612, height_pt: 792 }} boxes={[]} width={600} />))
    expect(files[0]).toMatchObject({
      url: '/api/documents/7/file',
      httpHeaders: { Authorization: 'Bearer tok-1' },
    })
  })

  it('keeps the same Document mounted when only the page changes', () => {
    const page = { width_pt: 612, height_pt: 792 }
    const { rerender, getByTestId } = render(
      wrap(<PdfPane documentId={7} pageNo={312} page={page} boxes={[{ x0: 1, y0: 2, x1: 3, y1: 4 }]} width={600} />),
    )
    rerender(wrap(<PdfPane documentId={7} pageNo={40} page={page} boxes={[]} width={600} />))
    expect(getByTestId('pdf-page')).toHaveTextContent('40')
    expect(mounts.document).toBe(1)
    expect(new Set(files).size).toBe(1)
  })
})
