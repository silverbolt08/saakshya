import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ApiError, apiFetch } from '@/lib/api'
import { FetchDialog } from './FetchDialog'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <FetchDialog caseId={1} />
    </QueryClientProvider>,
  )
}

async function open() {
  await userEvent.click(screen.getByRole('button', { name: 'Add from a link' }))
}

describe('FetchDialog', () => {
  beforeEach(() => {
    mocked.mockReset()
  })

  it('offers only public document types and says the file will be public', async () => {
    show()
    await open()
    const types = Array.from((screen.getByLabelText('Document type') as HTMLSelectElement).options).map((o) => o.value)
    expect(types).toEqual(['rhp', 'exchange_filing', 'price_band_ad', 'rating_rationale', 'anchor_filing', 'market_snapshot'])
    expect(screen.getByText(/recorded as Public/)).toBeInTheDocument()
  })

  it('needs a publication date except for a snapshot', async () => {
    show()
    await open()
    await userEvent.type(screen.getByLabelText('Link to the PDF'), 'https://www.bseindia.com/ad.pdf')
    await userEvent.type(screen.getByLabelText('Source owner'), 'BSE')
    const go = screen.getByRole('button', { name: 'Fetch and parse' })
    expect(go).toBeDisabled()
    await userEvent.selectOptions(screen.getByLabelText('Document type'), 'market_snapshot')
    expect(go).toBeEnabled()
    expect(screen.queryByLabelText('Publication date')).not.toBeInTheDocument()
  })

  it('posts the link and its details as JSON', async () => {
    mocked.mockResolvedValue({ id: 5 })
    show()
    await open()
    await userEvent.type(screen.getByLabelText('Link to the PDF'), ' https://www.bseindia.com/ad.pdf ')
    await userEvent.selectOptions(screen.getByLabelText('Document type'), 'price_band_ad')
    await userEvent.type(screen.getByLabelText('Source owner'), 'BSE')
    await userEvent.type(screen.getByLabelText('Publication date'), '2026-10-10')
    await userEvent.click(screen.getByRole('button', { name: 'Fetch and parse' }))
    await waitFor(() => expect(mocked).toHaveBeenCalled())
    const [path, init] = mocked.mock.calls[0]
    expect(path).toBe('/cases/1/documents/fetch')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(init?.body as string)).toEqual({
      url: 'https://www.bseindia.com/ad.pdf', doc_type: 'price_band_ad', source_owner: 'BSE',
      doc_date: '2026-10-10', version_label: null,
    })
  })

  it('shows the server’s refusal as written', async () => {
    mocked.mockRejectedValue(new ApiError(422, 'example.com is not on the allowlist (config/fetch_allowlist.yaml)'))
    show()
    await open()
    await userEvent.type(screen.getByLabelText('Link to the PDF'), 'https://example.com/a.pdf')
    await userEvent.selectOptions(screen.getByLabelText('Document type'), 'market_snapshot')
    await userEvent.type(screen.getByLabelText('Source owner'), 'X')
    await userEvent.click(screen.getByRole('button', { name: 'Fetch and parse' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('example.com is not on the allowlist')
  })
})
