import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { ApiError, apiFetch } from '@/lib/api'
import { AuthContext, makeAuthValue } from '@/lib/auth'
import type { ProviderStatus, Role } from '@/lib/types'
import { USERS } from '@/test/render'
import { NewIpoPage, suggestSlug } from './NewIpoPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

const UP: ProviderStatus[] = [
  { name: 'ollama', available: true, reason: null },
  { name: 'gemini', available: false, reason: 'GEMINI_API_KEY is not set' },
]
const DOWN: ProviderStatus[] = [
  { name: 'ollama', available: false, reason: 'Ollama is not reachable at http://127.0.0.1:11434' },
  { name: 'gemini', available: false, reason: 'GEMINI_API_KEY is not set' },
]

function mockApi(providers = UP, start?: (init?: RequestInit) => unknown) {
  mocked.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === '/pipeline/providers') return providers
    if (path === '/pipeline/bank-industries') return { industries: ['Consumer', 'Energy'] }
    if (path === '/pipeline/runs' && init?.method === 'POST') return start ? start(init) : { job_id: 9, slug: 'acme' }
    throw new Error(`unexpected ${path}`)
  })
}

function renderAs(role: Role) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={makeAuthValue(USERS[role], { login: vi.fn(), logout: vi.fn() })}>
        <MemoryRouter initialEntries={['/cases/new']}>
          <Routes>
            <Route path="/cases/new" element={<NewIpoPage />} />
            <Route path="/runs/:jobId" element={<p>run page</p>} />
          </Routes>
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}

async function fill(bid = '10') {
  const pdf = new File(['%PDF-1.7 test'], 'acme-rhp.pdf', { type: 'application/pdf' })
  await userEvent.upload(screen.getByLabelText(/prospectus pdf/i), pdf)
  await userEvent.type(screen.getByLabelText('Issuer name'), 'Acme Widgets Ltd')
  await userEvent.selectOptions(await screen.findByLabelText('Bank industry'), 'Energy')
  await userEvent.clear(screen.getByLabelText(/bid/i))
  await userEvent.type(screen.getByLabelText(/bid/i), bid)
}

describe('NewIpoPage', () => {
  beforeEach(() => {
    mocked.mockReset()
  })

  it('suggests a slug from the issuer name', () => {
    expect(suggestSlug('Acme Widgets Ltd')).toBe('acme-widgets-ltd')
    expect(suggestSlug('  Ābc & Co. (India) Limited!! ')).toBe('bc-co-india-limited')
    expect(suggestSlug('x'.repeat(60))).toHaveLength(40)
  })

  it('tells a viewer they cannot start a pipeline', async () => {
    mockApi()
    renderAs('viewer')
    expect(await screen.findByText('Starting a pipeline needs the run permission')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /start/i })).not.toBeInTheDocument()
  })

  it('keeps Start disabled when no model is available, and says why', async () => {
    mockApi(DOWN)
    renderAs('analyst')
    expect(await screen.findByText(/Ollama is not reachable/)).toBeInTheDocument()
    await fill()
    expect(screen.getByRole('button', { name: 'Start the pipeline' })).toBeDisabled()
  })

  it('fills the slug from the name and blocks a bad bid', async () => {
    mockApi()
    renderAs('analyst')
    await screen.findByLabelText('Ollama (local)')
    await fill('abc')
    expect(screen.getByLabelText('Case ID')).toHaveValue('acme-widgets-ltd')
    expect(screen.getByRole('button', { name: 'Start the pipeline' })).toBeDisabled()
  })

  it('posts the prospectus with its request and opens the run', async () => {
    let sent: FormData | null = null
    mockApi(UP, (init) => {
      sent = init?.body as FormData
      return { job_id: 9, slug: 'acme-widgets-ltd' }
    })
    renderAs('analyst')
    await screen.findByLabelText('Ollama (local)')
    await fill('10')
    await userEvent.click(screen.getByRole('button', { name: 'Start the pipeline' }))
    expect(await screen.findByText('run page')).toBeInTheDocument()
    const form = sent as unknown as FormData
    const meta = JSON.parse(form.get('meta') as string)
    expect(meta).toMatchObject({ slug: 'acme-widgets-ltd', bid: '10', provider: 'ollama',
                                 bank_industry: 'Energy', lifecycle_stage: 'pre_anchor' })
    expect(typeof meta.bid).toBe('string')
    expect((form.get('rhp') as File).name).toBe('acme-rhp.pdf')
  })

  it('shows a conflict from the server as written', async () => {
    mockApi(UP, () => {
      throw new ApiError(409, "a case called 'acme-widgets-ltd' already exists")
    })
    renderAs('analyst')
    await screen.findByLabelText('Ollama (local)')
    await fill()
    await userEvent.click(screen.getByRole('button', { name: 'Start the pipeline' }))
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent("a case called 'acme-widgets-ltd' already exists"),
    )
  })

  it('can start from a link instead of a file', async () => {
    let sent: FormData | null = null
    mockApi(UP, (init) => {
      sent = init?.body as FormData
      return { job_id: 9, slug: 'acme-widgets-ltd' }
    })
    renderAs('analyst')
    await screen.findByLabelText('Ollama (local)')
    await userEvent.type(screen.getByLabelText('…or a link to it'), 'https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/1.pdf')
    await userEvent.type(screen.getByLabelText('Issuer name'), 'Acme Widgets Ltd')
    await userEvent.selectOptions(await screen.findByLabelText('Bank industry'), 'Energy')
    await userEvent.click(screen.getByRole('button', { name: 'Start the pipeline' }))
    expect(await screen.findByText('run page')).toBeInTheDocument()
    const form = sent as unknown as FormData
    expect(form.get('rhp')).toBeNull()
    expect(form.get('rhp_url')).toBe('https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/1.pdf')
  })
})
