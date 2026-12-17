import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { apiFetch } from '@/lib/api'
import { AuthContext, makeAuthValue } from '@/lib/auth'
import type { Role } from '@/lib/types'
import { TONBO, USERS } from '@/test/render'
import { CasesPage } from './CasesPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

function renderAs(role: Role) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={makeAuthValue(USERS[role], { login: vi.fn(), logout: vi.fn() })}>
        <MemoryRouter>
          <CasesPage />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}

const ACME = {
  ...TONBO, id: 3, slug: 'acme', issuer_name: 'Acme Widgets Limited', conclusion: null,
  provisional: null, latest_version: null, latest_state: null,
  pipeline: { job_id: 7, status: 'failed', failed_stage: 'extract' },
}

beforeEach(() => {
  mocked.mockImplementation(async (path: string) => {
    if (path === '/cases') return [{ ...TONBO, pipeline: null }, ACME]
    throw new Error(`unexpected ${path}`)
  })
})

describe('CasesPage', () => {
  it('offers New IPO to an analyst', async () => {
    renderAs('analyst')
    expect(await screen.findByRole('link', { name: /New IPO/ })).toHaveAttribute('href', '/cases/new')
  })

  it('hides New IPO from a viewer', async () => {
    renderAs('viewer')
    await screen.findByText('Tonbo Imaging India Limited')
    expect(screen.queryByRole('link', { name: /New IPO/ })).not.toBeInTheDocument()
  })

  it('shows where a pipeline run failed', async () => {
    renderAs('analyst')
    expect(await screen.findByText('Run failed at Extract and verify')).toBeInTheDocument()
  })
})
