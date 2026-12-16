import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'
import { apiFetch } from '@/lib/api'
import { AuthContext, makeAuthValue } from '@/lib/auth'
import { TONBO, USERS } from '@/test/render'
import { CaseLayout } from './CaseLayout'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

function Probe() {
  const [text, setText] = useState('')
  return <input aria-label="probe" value={text} onChange={(e) => setText(e.target.value)} />
}

function Go() {
  const navigate = useNavigate()
  return <button onClick={() => navigate('/cases/govindah/probe')}>other case</button>
}

describe('CaseLayout', () => {
  it('drops per-case page state when switching to another case', async () => {
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases') return [TONBO, { ...TONBO, id: 2, slug: 'govindah', issuer_name: 'Govindah' }]
      if (path.endsWith('/documents')) return []
      throw new Error(`unexpected ${path}`)
    })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <AuthContext.Provider value={makeAuthValue(USERS.reviewer, { login: vi.fn(), logout: vi.fn() })}>
          <MemoryRouter initialEntries={['/cases/tonbo/probe']}>
            <Go />
            <Routes>
              <Route path="/cases/:slug" element={<CaseLayout />}>
                <Route path="probe" element={<Probe />} />
              </Route>
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    )
    await userEvent.type(await screen.findByLabelText('probe'), 'what-if 15')
    expect(screen.getByLabelText('probe')).toHaveValue('what-if 15')
    await userEvent.click(screen.getByRole('button', { name: 'other case' }))
    expect(await screen.findByRole('heading', { name: 'Govindah' })).toBeInTheDocument()
    expect(screen.getByLabelText('probe')).toHaveValue('')
  })
})
