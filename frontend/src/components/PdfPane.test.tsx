import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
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
  Page: ({ pageNumber, onRenderSuccess }: { pageNumber: number; onRenderSuccess?: () => void }) => {
    useEffect(() => {
      onRenderSuccess?.()
    }, [pageNumber, onRenderSuccess])
    return <div data-testid="pdf-page">{pageNumber}</div>
  },
}))

const client = new QueryClient()
function wrap(ui: ReactNode) {
  return <QueryClientProvider client={client}>{ui}</QueryClientProvider>
}

describe('PdfPane', () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn()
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

  const box = { x0: 70, y0: 200, x1: 320, y1: 212 }
  const page = { width_pt: 612, height_pt: 792 }

  it('pulses a new highlight once', async () => {
    render(wrap(<PdfPane documentId={7} pageNo={334} page={page} boxes={[box]} width={600} />))
    const marks = await screen.findAllByTestId('evidence-mark')
    expect(marks[0]).toHaveAttribute('data-pulse', 'true')
  })

  it('does not pulse when the reader asked for less motion', async () => {
    const original = window.matchMedia
    window.matchMedia = ((q: string) => ({ matches: q.includes('reduce'), media: q })) as typeof window.matchMedia
    try {
      render(wrap(<PdfPane documentId={7} pageNo={334} page={page} boxes={[box]} width={600} />))
      const marks = await screen.findAllByTestId('evidence-mark')
      expect(marks[0]).not.toHaveAttribute('data-pulse')
    } finally {
      window.matchMedia = original
    }
  })

  it('has a page chip that brings the highlight back into view', async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    render(wrap(<PdfPane documentId={7} pageNo={334} page={page} boxes={[box]} width={600} />))
    await screen.findAllByTestId('evidence-mark')
    scroll.mockClear()
    await userEvent.click(screen.getByRole('button', { name: /p\. 334/ }))
    expect(scroll).toHaveBeenCalled()
  })
})
